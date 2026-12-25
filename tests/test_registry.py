"""Offline tests of the font cache (downloads are faked)."""

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING

import anyenv
import pytest

from pycons.font_providers import registry as registry_module
from pycons.font_providers.models import Icon
from pycons.font_providers.providers import PROVIDERS
from pycons.font_providers.registry import FontRegistry
from pycons.functional import get_icon


if TYPE_CHECKING:
    from collections.abc import Callable


FA_ICONS = {"heart": {"unicode": "f004", "styles": ["regular", "solid"]}}
MDI_ICONS = [{"name": "home", "codepoint": "F02DC", "aliases": ["house"]}]
TTF_DATA = b"\x00\x01\x00\x00" + b"glyphs" * 100
OLD_TTF_DATA = TTF_DATA + b"old"


@pytest.fixture
def downloads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Use an empty cache dir and serve fake font files; returns the fetched URLs."""
    monkeypatch.setattr(registry_module, "_CACHE_DIR", tmp_path)
    fetched: list[str] = []

    async def fake_fetch(url: str, use_cache: bool = True) -> bytes:
        fetched.append(url)
        if url.endswith(".ttf"):
            return TTF_DATA
        if url.endswith("icons.json"):  # Font Awesome metadata
            return json.dumps(FA_ICONS).encode()
        if url.endswith("meta.json"):  # Material Design Icons
            return json.dumps(MDI_ICONS).encode()
        raise AssertionError(url)

    monkeypatch.setattr(registry_module, "fetch_url", fake_fetch)
    return fetched


def _offline(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    async def fail() -> str:
        msg = "offline"
        raise anyenv.RequestError(msg)

    monkeypatch.setattr(PROVIDERS[name], "get_latest_version", fail)


def _fail_writes_halfway(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make file writes stop halfway with "disk full"."""

    def failing(original: Callable) -> Callable:
        def write(self: Path, data, *args, **kwargs):
            original(self, data[: len(data) // 2], *args, **kwargs)
            msg = "No space left on device"
            raise OSError(28, msg)

        return write

    monkeypatch.setattr(Path, "write_bytes", failing(Path.write_bytes))
    monkeypatch.setattr(Path, "write_text", failing(Path.write_text))


async def test_get_icon_downloads_once(downloads: list[str]) -> None:
    icon = await FontRegistry().get_icon("fa.heart")
    assert icon.character == "\uf004"
    assert icon.ttf_path.read_bytes() == TTF_DATA
    assert len(downloads) == 2  # noqa: PLR2004
    await FontRegistry().get_icon("fa.heart")
    assert len(downloads) == 2  # noqa: PLR2004


@pytest.fixture
def slow_downloads(downloads: list[str], monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    """Let the fake downloads wait until the returned event is set."""
    fetch = registry_module.fetch_url
    release = asyncio.Event()

    async def slow_fetch(url: str, use_cache: bool = True) -> bytes:
        data = await fetch(url, use_cache)
        await release.wait()
        return data

    monkeypatch.setattr(registry_module, "fetch_url", slow_fetch)
    return release


async def _start(*icon_names: str) -> list[asyncio.Task[Icon]]:
    """Request icons in parallel and wait until all of them wait for the download."""
    tasks = [asyncio.create_task(get_icon(name)) for name in icon_names]
    for _ in range(10):
        await asyncio.sleep(0)
    return tasks


async def test_parallel_icons_share_the_download(
    downloads: list[str], slow_downloads: asyncio.Event
) -> None:
    """Regression: every icon requested before the font was there downloaded it again."""
    tasks = await _start("fa.heart", "fa.heart", "fa.unknown", "fas.heart")
    slow_downloads.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert [type(result) for result in results] == [Icon, Icon, ValueError, Icon]
    assert len(downloads) == 4  # two fonts, two files each  # noqa: PLR2004
    assert not registry_module._downloads


async def test_cancelled_icon_does_not_stop_the_others(
    downloads: list[str], slow_downloads: asyncio.Event
) -> None:
    first, second = await _start("fa.heart", "fa.heart")
    first.cancel()
    await asyncio.wait([first])
    slow_downloads.set()
    assert first.cancelled()
    assert (await second).character == "\uf004"
    assert len(downloads) == 2  # noqa: PLR2004


async def test_download_is_cancelled_with_its_last_icon(
    downloads: list[str], slow_downloads: asyncio.Event
) -> None:
    tasks = await _start("fa.heart", "fa.heart")
    ((download, _),) = registry_module._downloads.values()
    for task in tasks:
        task.cancel()
    await asyncio.wait([*tasks, download])
    assert download.cancelled()
    slow_downloads.set()
    assert (await get_icon("fa.heart")).character == "\uf004"


async def test_failed_download_is_tried_again(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(PROVIDERS["material"], "get_latest_version", _async_value("7.4.47"))
    with monkeypatch.context() as m:
        _offline(m, "material")
        results = await asyncio.gather(
            *(get_icon("mdi.home") for _ in "ab"), return_exceptions=True
        )
        assert [type(result) for result in results] == [anyenv.RequestError] * 2
    assert (await get_icon("mdi.home")).character == "\U000f02dc"


async def test_cached_font_needs_no_network(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: every lookup asked GitHub for the latest version, even when cached."""
    monkeypatch.setattr(PROVIDERS["material"], "get_latest_version", _async_value("7.4.47"))
    await FontRegistry().get_icon("mdi.home")
    _offline(monkeypatch, "material")
    icon = await FontRegistry().get_icon("mdi.home")
    assert icon.character == "\U000f02dc"
    font = await FontRegistry().get_font("material")
    assert font.current_version == "7.4.47"


async def test_failed_write_leaves_no_truncated_cache(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a write that failed halfway left a truncated font, used from then on."""
    with monkeypatch.context() as m:
        _fail_writes_halfway(m)
        with pytest.raises(OSError, match="No space left"):
            await FontRegistry().get_icon("fa.heart")
    icon = await FontRegistry().get_icon("fa.heart")
    assert icon.ttf_path.read_bytes() == TTF_DATA
    assert not [p for p in icon.ttf_path.parent.iterdir() if p.name.endswith(".tmp")]


async def test_legacy_cache_is_kept(
    downloads: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Files cached by pycons <= 1.2 (no versions.json) are used without a download."""
    monkeypatch.setattr(type(PROVIDERS["fontawesome-regular"]), "CACHE_REVISION", 1)
    (tmp_path / "fonts").mkdir()
    (tmp_path / "mappings").mkdir()
    (tmp_path / "fonts" / "fontawesome-regular.ttf").write_bytes(OLD_TTF_DATA)
    (tmp_path / "mappings" / "fontawesome-regular.json").write_text('{"heart": "f004"}')
    icon = await FontRegistry().get_icon("fa.heart")
    assert icon.ttf_path.read_bytes() == OLD_TTF_DATA
    assert downloads == []
    record = json.loads((tmp_path / "versions" / "fontawesome-regular.json").read_text())
    assert record == {"version": "6.7.2", "revision": 1}


async def test_versions_file_of_older_pycons_is_read(downloads: list[str], tmp_path: Path) -> None:
    """Fonts recorded in the shared versions.json (pycons <= 1.4) stay cached."""
    (tmp_path / "fonts").mkdir()
    (tmp_path / "mappings").mkdir()
    (tmp_path / "fonts" / "material.ttf").write_bytes(OLD_TTF_DATA)
    (tmp_path / "mappings" / "material.json").write_text('{"home": "0xf02dc"}')
    (tmp_path / "versions.json").write_text('{"material": {"version": "7.4.47", "revision": 3}}')
    font = await FontRegistry().get_font("material")
    assert font.current_version == "7.4.47"
    assert downloads == []


async def test_parallel_downloads_keep_each_others_record(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the later write of versions.json dropped the other process' entry."""
    monkeypatch.setattr(PROVIDERS["material"], "get_latest_version", _async_value("7.4.47"))
    original = registry_module._write_atomic
    recorded: list[Path] = []

    def write(path: Path, data: bytes) -> None:
        if "versions" in str(path.relative_to(registry_module._CACHE_DIR)) and not recorded:
            # Another process finishes between our read and our write
            recorded.append(path)
            FontRegistry()._record_version("codicons", "1.0", 2)
        original(path, data)

    monkeypatch.setattr(registry_module, "_write_atomic", write)
    await FontRegistry().get_font("material")
    (registry_module._CACHE_DIR / "fonts" / "codicons.ttf").write_bytes(TTF_DATA)
    (registry_module._CACHE_DIR / "mappings" / "codicons.json").write_text('{"add": "0xea60"}')
    _offline(monkeypatch, "codicons")
    assert (await FontRegistry().get_icon("msc.add")).character == "\uea60"


@pytest.mark.parametrize("wrong", [".ttf", ".json"])
async def test_wrong_download_is_not_stored(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch, wrong: str
) -> None:
    """Regression: an HTML page sent with status 200 was stored as the font for good."""
    monkeypatch.setattr(PROVIDERS["material"], "get_latest_version", _async_value("7.4.47"))
    fetch = registry_module.fetch_url

    async def fetch_html(url: str, use_cache: bool = True) -> bytes:
        assert not use_cache  # or the wrong answer would be used again
        return b"<html>log in</html>" if url.endswith(wrong) else await fetch(url, use_cache)

    with monkeypatch.context() as m:
        m.setattr(registry_module, "fetch_url", fetch_html)
        with pytest.raises(RuntimeError, match=rf"https://.*\{wrong}"):
            await FontRegistry().get_icon("mdi.home")
    assert (await FontRegistry().get_icon("mdi.home")).character == "\U000f02dc"


@pytest.mark.parametrize("prefix", ["fa", "msc", "ph", "ri", "el", "mso"])
async def test_wrong_mapping_is_an_error_for_every_provider(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    async def fetch_html(url: str, use_cache: bool = True) -> bytes:
        return TTF_DATA if url.endswith(".ttf") else b"<html>\n<p>Please log in</p>\n</html>"

    monkeypatch.setattr(PROVIDERS["codicons"], "get_latest_version", _async_value("1.0"))
    monkeypatch.setattr(registry_module, "fetch_url", fetch_html)
    with pytest.raises(RuntimeError, match="https://"):
        await FontRegistry().get_mapping(prefix)


@pytest.mark.parametrize(
    ("ttf", "mapping"), [(TTF_DATA, "{}"), (b"<html></html>", '{"<html>": "0xlog in"}')]
)
async def test_broken_cache_is_replaced(
    downloads: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ttf: bytes,
    mapping: str,
) -> None:
    """Wrong downloads stored by pycons <= 1.4 are downloaded again."""
    (tmp_path / "fonts").mkdir()
    (tmp_path / "mappings").mkdir()
    (tmp_path / "fonts" / "material.ttf").write_bytes(ttf)
    (tmp_path / "mappings" / "material.json").write_text(mapping)
    (tmp_path / "versions.json").write_text('{"material": {"version": "7.4.47", "revision": 3}}')
    monkeypatch.setattr(PROVIDERS["material"], "get_latest_version", _async_value("7.4.47"))
    assert (await FontRegistry().get_icon("mdi.home")).character == "\U000f02dc"


async def test_cache_revision_change_downloads_again(
    downloads: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider with a newer CACHE_REVISION replaces files cached before."""
    (tmp_path / "fonts").mkdir()
    (tmp_path / "mappings").mkdir()
    (tmp_path / "fonts" / "fontawesome-regular.ttf").write_bytes(b"old")
    (tmp_path / "mappings" / "fontawesome-regular.json").write_text('{"heart": "0"}')
    monkeypatch.setattr(type(PROVIDERS["fontawesome-regular"]), "CACHE_REVISION", 3)
    icon = await FontRegistry().get_icon("fa.heart")
    assert icon.character == "\uf004"
    assert icon.ttf_path.read_bytes() == TTF_DATA


async def test_get_mapping_and_character(downloads: list[str]) -> None:
    """Regression: get_mapping looked for mappings/<prefix>.json, which never exists."""
    registry = FontRegistry()
    assert await registry.get_mapping("fa") == {"heart": "f004"}
    assert await registry.get_character("fa.heart") == "\uf004"
    with pytest.raises(ValueError, match="not found"):
        await registry.get_character("fa.nonexistent")
    with pytest.raises(ValueError, match="No provider"):
        await registry.get_mapping("unknown")


async def test_get_fonts_leaves_out_failures(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _offline(monkeypatch, "material")
    fonts = await FontRegistry().get_fonts(["fontawesome-regular", "material"])
    assert [font.name for font in fonts] == ["fontawesome-regular"]
    assert "Could not load font material" in caplog.text


async def test_invalid_icon_spec(downloads: list[str]) -> None:
    registry = FontRegistry()
    with pytest.raises(ValueError, match="Invalid icon spec"):
        await registry.get_icon("fa-heart")
    with pytest.raises(ValueError, match="No provider"):
        await registry.get_icon("xx.heart")
    with pytest.raises(ValueError, match="not found"):
        await registry.get_icon("fa.nonexistent")


def _async_value(value: str) -> Callable:
    async def get() -> str:
        return value

    return get


def _refuse_renames(monkeypatch: pytest.MonkeyPatch, times: int) -> list[Path]:
    """Make `Path.replace` fail `times` times like Windows does for an open target."""
    original = Path.replace
    refused: list[Path] = []

    def replace(self: Path, target):
        if len(refused) < times:
            refused.append(Path(target))
            msg = "Access is denied"
            raise PermissionError(13, msg)
        return original(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(registry_module.time, "sleep", lambda _: None)
    return refused


async def test_rename_is_retried_while_windows_refuses_it(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a parallel reader made the rename fail on Windows."""
    refused = _refuse_renames(monkeypatch, times=3)
    icon = await FontRegistry().get_icon("fa.heart")
    assert icon.character == "\uf004"
    assert len(refused) == 3  # noqa: PLR2004
    assert not [p for p in icon.ttf_path.parent.iterdir() if p.name.endswith(".tmp")]


async def test_unrecordable_version_does_not_fail_the_lookup(
    downloads: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Recording the version is an optimization: a failure is logged, the icon is served."""
    original = registry_module._write_atomic

    def write(path: Path, data: bytes) -> None:
        if path.parent.name == "versions":
            msg = "Access is denied"
            raise PermissionError(13, msg)
        original(path, data)

    monkeypatch.setattr(registry_module, "_write_atomic", write)
    icon = await FontRegistry().get_icon("fa.heart")
    assert icon.character == "\uf004"
    assert not list((tmp_path / "versions").iterdir())
