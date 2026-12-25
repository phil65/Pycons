import asyncio
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from typing import TYPE_CHECKING, Any

from anyenv import JsonLoadError, load_json

from pycons.font_providers.models import FontInfo, Icon
from pycons.font_providers.providers import PROVIDERS
from pycons.utils import _CACHE_DIR, fetch_url


if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from pycons.font_providers.base import FontProvider


logger = logging.getLogger(__name__)

# Downloads in progress and how many calls wait for them
_downloads: dict[tuple[asyncio.AbstractEventLoop, Path], tuple[asyncio.Task[str], int]] = {}

# First bytes of a TTF / OTF file
_FONT_SIGNATURES = {b"\x00\x01\x00\x00", b"OTTO", b"true"}


def _write_atomic(path: Path, data: bytes) -> None:
    """Write via a temporary file in the same directory, then rename it onto `path`.

    Readers (also other processes) see the old file or the complete new one, and an
    interrupted write leaves no truncated file behind that would be taken for cached.
    """
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(name)
    try:
        tmp.write_bytes(data)
        _replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _replace(src: Path, dst: Path, attempts: int = 10) -> None:
    """Rename `src` onto `dst`, retrying briefly while Windows refuses it.

    Windows does not replace a file that another process (or thread) has open or is
    replacing at the same moment (PermissionError); that lasts only as long as the
    other side's read or rename.
    """
    for attempt in range(attempts):
        try:
            src.replace(dst)
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.02 * (attempt + 1))
        else:
            return


def _read_dict(path: Path) -> dict[str, Any] | None:
    """Return the object of a JSON file, None if there is no valid one."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except OSError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def _provider_for_prefix(prefix: str) -> FontProvider:
    provider = next((p for p in PROVIDERS.values() if prefix == p.PREFIX), None)
    if not provider:
        msg = f"No provider found for prefix {prefix!r}"
        raise ValueError(msg)
    return provider


async def _share_download(path: Path, download: Callable[[], Coroutine[Any, Any, str]]) -> str:
    """Run `download`, or wait for the one that is already running for `path`.

    It is cancelled when no call waits for it anymore.
    """
    key = (asyncio.get_running_loop(), path)
    task, waiting = _downloads.get(key) or (asyncio.create_task(download()), 0)
    _downloads[key] = (task, waiting + 1)
    try:
        return await asyncio.shield(task)
    finally:
        _, waiting = _downloads[key]
        if waiting > 1:
            _downloads[key] = (task, waiting - 1)
        else:
            del _downloads[key]
            task.cancel()


def _is_cached(ttf_path: Path, mapping_path: Path) -> bool:
    """Check for usable files: pycons <= 1.4 also stored error pages and empty mappings."""
    try:
        with ttf_path.open("rb") as file:
            is_font = file.read(4) in _FONT_SIGNATURES
        return is_font and mapping_path.stat().st_size > len("{}")
    except OSError:
        return False


def _parse_mapping(provider: FontProvider, data: bytes, url: str) -> dict[str, str]:
    """Return the name -> hex codepoint mapping, raise if `data` is something else."""
    try:
        mapping = provider.process_mapping(data)
        valid = bool(mapping) and all(chr(int(code, 16)) for code in mapping.values())
    except (JsonLoadError, ValueError, OverflowError, LookupError, TypeError, AttributeError) as e:
        msg = f"Unexpected content instead of the icon names of {provider.DISPLAY_NAME}: {url}"
        raise RuntimeError(msg) from e
    if not valid:
        msg = f"No icon names of {provider.DISPLAY_NAME} found: {url}"
        raise RuntimeError(msg)
    return mapping


class FontRegistry:
    """Manages font downloads and access."""

    def __init__(self) -> None:
        self.fonts_dir = _CACHE_DIR / "fonts"
        self.mappings_dir = _CACHE_DIR / "mappings"
        # One file per font: parallel processes can't drop each other's records
        self.versions_dir = _CACHE_DIR / "versions"
        # pycons <= 1.4 kept all records in this file, still read for its fonts
        self.versions_file = _CACHE_DIR / "versions.json"
        # Create cache directories
        self.fonts_dir.mkdir(parents=True, exist_ok=True)
        self.mappings_dir.mkdir(parents=True, exist_ok=True)
        self._mapping_cache: dict[str, dict[str, str]] = {}

    async def get_fonts(self, names: list[str]) -> list[FontInfo]:
        """Get multiple fonts in parallel.

        Returns the FontInfo objects of the fonts that loaded; failures are logged
        and left out.
        """
        results = await asyncio.gather(
            *(self.get_font(name) for name in names), return_exceptions=True
        )
        for name, result in zip(names, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning("Could not load font %s: %s", name, result)
        return [result for result in results if isinstance(result, FontInfo)]

    async def get_font(self, name: str) -> FontInfo:
        """Get font info, downloading the font if it is not cached yet.

        A cached font needs no network access: its version is recorded in
        `versions/<name>.json` when it is downloaded.

        Raises:
            RuntimeError: The server sent something else than the font.
        """
        provider = PROVIDERS[name]
        ttf_path = self.fonts_dir / f"{name}.ttf"
        mapping_path = self.mappings_dir / f"{name}.json"
        cached = _is_cached(ttf_path, mapping_path)
        record = self._read_record(name) if cached else None
        if (
            record is not None
            and record.get("revision") == provider.CACHE_REVISION
            and isinstance(record.get("version"), str)
        ):
            version = record["version"]
        else:
            # pycons <= 1.2 kept no record: keep its files unless the provider changed since
            legacy = cached and record is None and provider.CACHE_REVISION == 1
            version = await _share_download(ttf_path, lambda: self._update_font(name, legacy))
        return FontInfo(
            name=name,
            prefix=provider.PREFIX,
            display_name=provider.DISPLAY_NAME,
            current_version=version,
            ttf_path=ttf_path,
            mapping_path=mapping_path,
        )

    async def _update_font(self, name: str, keep_files: bool) -> str:
        """Download the latest version of a font and record it, return the version."""
        provider = PROVIDERS[name]
        version = await provider.get_latest_version()
        if not keep_files:
            await self._download_font(name, version)
        self._record_version(name, version, provider.CACHE_REVISION)
        return version

    async def _download_font(self, name: str, version: str) -> None:
        """Download and save font files, after checking that they are what we expect."""
        provider = PROVIDERS[name]
        ttf_url, mapping_url = provider.get_download_urls(version)
        # Download files in parallel. Not from the HTTP cache: the files are kept here, and
        # a wrong answer in it would be used again for a week.
        ttf_data, mapping_data = await asyncio.gather(
            fetch_url(ttf_url, use_cache=False), fetch_url(mapping_url, use_cache=False)
        )
        if ttf_data[:4] not in _FONT_SIGNATURES:
            msg = f"Unexpected content instead of the font {provider.DISPLAY_NAME}: {ttf_url}"
            raise RuntimeError(msg)
        mapping = _parse_mapping(provider, mapping_data, mapping_url)
        await asyncio.gather(
            asyncio.to_thread(self._write_ttf, name, ttf_data),
            asyncio.to_thread(self._write_json, self.mappings_dir / f"{name}.json", mapping),
        )

    def _read_record(self, name: str) -> dict[str, Any] | None:
        """Return the recorded version and revision of a cached font."""
        record = _read_dict(self.versions_dir / f"{name}.json")
        if record is None:
            record = (_read_dict(self.versions_file) or {}).get(name)
        return record if isinstance(record, dict) else None

    def _record_version(self, name: str, version: str, revision: int) -> None:
        """Record the version of a cached font."""
        record = {"version": version, "revision": revision}
        try:
            self.versions_dir.mkdir(exist_ok=True)
            self._write_json(self.versions_dir / f"{name}.json", record)
        except OSError as exc:  # only an optimization: the next use checks the version again
            logger.warning("Could not record the version of font %s: %s", name, exc)

    def _write_ttf(self, name: str, data: bytes) -> None:
        """Write TTF file to disk."""
        _write_atomic(self.fonts_dir / f"{name}.ttf", data)

    def _write_json(self, path: Path, data: dict) -> None:
        """Write JSON file to disk."""
        _write_atomic(path, json.dumps(data, indent=2).encode())

    async def get_icon(self, icon_spec: str) -> Icon:
        """Get an icon by its specification (e.g. 'fas.house')."""
        try:
            prefix, name = icon_spec.split(".")
        except ValueError as err:
            msg = f"Invalid icon spec {icon_spec!r}. Expected format: 'prefix.name'"
            raise ValueError(msg) from err

        provider = _provider_for_prefix(prefix)
        # Get font info which ensures font is downloaded
        font_info = await self.get_font(provider.NAME)
        text = font_info.mapping_path.read_text("utf-8")
        mapping = load_json(text, return_type=dict)

        if name not in mapping:
            msg = f"Icon '{name}' not found in {provider.DISPLAY_NAME}"
            raise ValueError(msg)
        return Icon(
            character=chr(int(mapping[name], 16)),
            provider=provider.NAME,
            prefix=prefix,
            name=name,
            ttf_path=font_info.ttf_path,
        )

    async def get_mapping(self, prefix: str) -> dict[str, str]:
        """Get the character mapping (name -> hex codepoint) for a font prefix (e.g. "fa").

        Downloads the font if it is not cached yet.
        """
        if prefix not in self._mapping_cache:
            provider = _provider_for_prefix(prefix)
            font_info = await self.get_font(provider.NAME)
            text = font_info.mapping_path.read_text("utf-8")
            self._mapping_cache[prefix] = load_json(text, return_type=dict)
        return self._mapping_cache[prefix]

    async def get_character(self, icon_name: str) -> str:
        """Get the Unicode character for an icon name."""
        prefix, name = icon_name.split(".", 1)
        mapping = await self.get_mapping(prefix)

        try:
            char_code = mapping[name]
            return chr(int(char_code, 16))
        except (KeyError, ValueError) as e:
            msg = f"Icon '{name}' not found in font {prefix}"
            raise ValueError(msg) from e


if __name__ == "__main__":

    async def main():
        registry = FontRegistry()

        font_infos = await registry.get_fonts([
            "fontawesome-regular",
            "material",
            "codicons",
            "remix",
            "phosphor",
        ])
        print(font_infos)
        icon = await registry.get_icon("fa.building")
        print(icon)

    asyncio.run(main())
