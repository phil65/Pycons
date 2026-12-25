import asyncio
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from typing import TYPE_CHECKING, Any

from anyenv import load_json

from pycons.font_providers.models import FontInfo, Icon
from pycons.font_providers.providers import PROVIDERS
from pycons.utils import _CACHE_DIR, fetch_url


if TYPE_CHECKING:
    from pycons.font_providers.base import FontProvider


logger = logging.getLogger(__name__)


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


def _provider_for_prefix(prefix: str) -> FontProvider:
    provider = next((p for p in PROVIDERS.values() if prefix == p.PREFIX), None)
    if not provider:
        msg = f"No provider found for prefix {prefix!r}"
        raise ValueError(msg)
    return provider


class FontRegistry:
    """Manages font downloads and access."""

    def __init__(self) -> None:
        self.fonts_dir = _CACHE_DIR / "fonts"
        self.mappings_dir = _CACHE_DIR / "mappings"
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
        `versions.json` when it is downloaded.
        """
        provider = PROVIDERS[name]
        ttf_path = self.fonts_dir / f"{name}.ttf"
        mapping_path = self.mappings_dir / f"{name}.json"
        cached = ttf_path.exists() and mapping_path.exists()
        record = self._read_versions().get(name) if cached else None
        if (
            isinstance(record, dict)
            and record.get("revision") == provider.CACHE_REVISION
            and isinstance(record.get("version"), str)
        ):
            version = record["version"]
        else:
            version = await provider.get_latest_version()
            # pycons <= 1.2 kept no record: keep its files unless the provider changed since
            legacy = cached and record is None and provider.CACHE_REVISION == 1
            if not legacy:
                await self._download_font(name, version)
            self._record_version(name, version, provider.CACHE_REVISION)
        return FontInfo(
            name=name,
            prefix=provider.PREFIX,
            display_name=provider.DISPLAY_NAME,
            current_version=version,
            ttf_path=ttf_path,
            mapping_path=mapping_path,
        )

    async def _download_font(self, name: str, version: str) -> None:
        """Download and save font files."""
        provider = PROVIDERS[name]
        ttf_url, mapping_url = provider.get_download_urls(version)
        # Download files in parallel
        ttf_data, mapping_data = await asyncio.gather(fetch_url(ttf_url), fetch_url(mapping_url))
        # Process mapping while writing TTF
        await asyncio.gather(
            asyncio.to_thread(self._write_ttf, name, ttf_data),
            self._process_and_write_mapping(name, provider, mapping_data),
        )

    def _read_versions(self) -> dict[str, Any]:
        """Return the recorded versions of the cached fonts (name -> record)."""
        try:
            data = json.loads(self.versions_file.read_text("utf-8"))
        except OSError, ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _record_version(self, name: str, version: str, revision: int) -> None:
        """Record the version of a cached font (no await: safe within one event loop)."""
        versions = self._read_versions()
        versions[name] = {"version": version, "revision": revision}
        try:
            _write_atomic(self.versions_file, json.dumps(versions, indent=2).encode())
        except OSError as exc:  # only an optimization: the next use checks the version again
            logger.warning("Could not record the version of font %s: %s", name, exc)

    def _write_ttf(self, name: str, data: bytes) -> None:
        """Write TTF file to disk."""
        _write_atomic(self.fonts_dir / f"{name}.ttf", data)

    async def _process_and_write_mapping(
        self, name: str, provider: FontProvider, data: bytes
    ) -> None:
        """Process and write mapping file."""
        mapping = provider.process_mapping(data)
        mapping_path = self.mappings_dir / f"{name}.json"
        await asyncio.to_thread(self._write_json, mapping_path, mapping)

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
