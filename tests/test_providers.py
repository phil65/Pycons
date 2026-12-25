"""Offline tests of the mapping parsers, Iconify id mapping and the small helpers."""

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from pycons import functional, utils
from pycons.font_providers.models import Icon
from pycons.font_providers.providers import (
    PROVIDERS,
    CodiconsProvider,
    CommunityMaterialDesignProvider,
    ElusiveIconsProvider,
    FontAwesomeBrandsProvider,
    FontAwesomeSolidProvider,
    GoogleMaterialSymbolsOutlinedProvider,
    PhosphorProvider,
    RemixProvider,
)
from pycons.log import get_logger


if TYPE_CHECKING:
    from pathlib import Path


def test_phosphor_mapping() -> None:
    """Regression: every Phosphor icon was mapped to U+0000 (the IcoMoon grid size)."""
    data = {
        "IcoMoonType": "selection",
        "icons": [
            {
                "icon": {"grid": 0, "tags": ["acorn"]},
                "properties": {"name": "acorn", "code": 0xEB9A},
            },
            {
                "icon": {"grid": 0, "tags": ["folder"]},
                "properties": {"name": "folder,folder-notch", "code": 0xE24A},
            },
        ],
    }
    mapping = PhosphorProvider().process_mapping(json.dumps(data).encode())
    assert mapping == {"acorn": "0xeb9a", "folder": "0xe24a", "folder-notch": "0xe24a"}


def test_phosphor_files_come_from_the_regular_directory() -> None:
    ttf_url, mapping_url = PhosphorProvider().get_download_urls("master")
    assert ttf_url.endswith("/src/regular/Phosphor.ttf")
    assert mapping_url.endswith("/src/regular/selection.json")


def test_font_awesome_mapping_filters_by_style() -> None:
    data = {
        "github": {"unicode": "f09b", "styles": ["brands"]},
        "heart": {"unicode": "f004", "styles": ["solid", "regular"]},
    }
    mapping = FontAwesomeBrandsProvider().process_mapping(json.dumps(data).encode())
    assert mapping == {"github": "f09b"}


def test_font_awesome_alternative_names() -> None:
    """Regression: only the main names were found."""
    data = {
        "heart": {"unicode": "f004", "styles": ["regular"], "aliases": {"names": ["love"]}},
        "house": {
            "unicode": "f015",
            "styles": ["solid"],
            "aliases": {"names": ["home", "xmark"], "unicodes": {"secondary": ["10f015"]}},
        },
        "xmark": {"unicode": "f00d", "styles": ["solid"], "aliases": {"names": ["times"]}},
    }
    mapping = FontAwesomeSolidProvider().process_mapping(json.dumps(data).encode())
    assert mapping == {"house": "f015", "home": "f015", "xmark": "f00d", "times": "f00d"}


def test_material_design_mapping() -> None:
    """Regression: alternative names like "settings" were not found."""
    icons = [
        {"name": "alert", "codepoint": "F0026", "aliases": ["warning", "report"]},
        {"name": "cog", "codepoint": "F0493", "aliases": ["settings", "gear", "home"]},
        {"name": "home", "codepoint": "F02DC", "aliases": []},
        {"name": "poll", "codepoint": "F021F", "aliases": ["report"]},
    ]
    mapping = CommunityMaterialDesignProvider().process_mapping(json.dumps(icons).encode())
    assert mapping == {
        "alert": "0xf0026",
        "warning": "0xf0026",
        "report": "0xf0026",
        "cog": "0xf0493",
        "settings": "0xf0493",
        "gear": "0xf0493",
        "home": "0xf02dc",
        "poll": "0xf021f",
    }


def test_material_design_urls_use_version_tag() -> None:
    provider = CommunityMaterialDesignProvider()
    ttf_url, mapping_url = provider.get_download_urls("7.4.47")
    assert "/v7.4.47/fonts/materialdesignicons-webfont.ttf" in ttf_url
    assert "/MaterialDesign-SVG/v7.4.47/meta.json" in mapping_url
    assert provider.get_download_urls("v7.4.47") == (ttf_url, mapping_url)


def test_material_symbols_codepoints_mapping() -> None:
    data = b"10k e951\narrow_back e5c4\n\n"
    mapping = GoogleMaterialSymbolsOutlinedProvider().process_mapping(data)
    assert mapping == {"10k": "0xe951", "arrow-back": "0xe5c4"}


def test_codicons_mapping() -> None:
    css = (
        b'.codicon-Add:before { content: "\\ea60" }\n'
        b'.codicon-plus:before { content: "\\ea60" }\n'
        b'.codicon-home::before { content: "\\eb06"; }\n'
    )
    mapping = CodiconsProvider().process_mapping(css)
    assert mapping == {"add": "0xea60", "plus": "0xea60", "home": "0xeb06"}


def test_codicons_urls_use_jsdelivr_version() -> None:
    ttf_url, css_url = CodiconsProvider().get_download_urls("0.0.46-24")
    assert ttf_url == "https://cdn.jsdelivr.net/npm/@vscode/codicons@0.0.46-24/dist/codicon.ttf"
    assert css_url == "https://cdn.jsdelivr.net/npm/@vscode/codicons@0.0.46-24/dist/codicon.css"


async def test_codicons_latest_version(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycons.font_providers import providers as providers_module

    async def fake_fetch(url: str, use_cache: bool = True) -> bytes:
        assert url == CodiconsProvider.VERSION_URL
        return b'{"type": "npm", "name": "@vscode/codicons", "version": "0.0.46-24"}'

    monkeypatch.setattr(providers_module, "fetch_url", fake_fetch)
    assert await CodiconsProvider().get_latest_version() == "0.0.46-24"


def test_remix_css_mapping() -> None:
    css = (
        b'.ri-24-hours-fill:before { content: "\\ea01"; }\n'
        b'.ri-home-line:before { content: "\\ee2b"; }\n'
    )
    mapping = RemixProvider().process_mapping(css)
    assert mapping == {"24-hours-fill": "0xea01", "home-line": "0xee2b"}


def test_elusive_css_mapping() -> None:
    css = (
        b'.el-address-book:before {\n  content: "\\f102";\n}\n'
        b'.el-home:before { content: "\\f189"; }\n'
    )
    mapping = ElusiveIconsProvider().process_mapping(css)
    assert mapping == {"address-book": "0xf102", "home": "0xf189"}


def test_elusive_files_come_from_the_raw_host() -> None:
    """There a refused token can be left out (anyenv adds it itself for github.com)."""
    urls = ElusiveIconsProvider().get_download_urls("master")
    assert all(url.startswith("https://raw.githubusercontent.com/") for url in urls)


async def test_elusive_version_needs_no_network() -> None:
    assert await ElusiveIconsProvider().get_latest_version() == "master"


def test_provider_prefixes_are_unique() -> None:
    prefixes = [provider.PREFIX for provider in PROVIDERS.values()]
    assert len(prefixes) == len(set(prefixes))
    assert all(name == provider.NAME for name, provider in PROVIDERS.items())


@pytest.mark.parametrize(
    ("iconify_id", "spec"),
    [
        ("mdi:home", "mdi.home"),
        ("fa6-solid:heart", "fas.heart"),
        ("codicon:add", "msc.add"),
        ("material-symbols:home-outline", "mso.home"),
        ("material-symbols:home-rounded", "msr.home"),
        ("material-symbols:home-sharp", "mss.home"),
        ("material-symbols:home", "mso.home"),
        ("material-symbols:home-outline-rounded", "msr.home"),
        ("material-symbols:home-outline-sharp", "mss.home"),
        # Regression: "-rounded" was taken for the family
        ("material-symbols:error-circle-rounded", "mso.error-circle-rounded"),
        ("material-symbols:power-rounded", "msr.power-settings-new"),
        ("material-symbols:power-outline-rounded", "msr.power"),
    ],
)
async def test_iconify_id_mapping(
    iconify_id: str, spec: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pycons.font_providers.registry import FontRegistry

    async def fake_get_icon(self: FontRegistry, icon_spec: str) -> str:
        return icon_spec

    monkeypatch.setattr(FontRegistry, "get_icon", fake_get_icon)
    assert await functional.get_icon_from_iconify_id(iconify_id) == spec


@pytest.mark.parametrize(
    ("iconify_id", "match"), [("mdi-home", "Invalid Iconify"), ("tabler:home", "Unsupported")]
)
async def test_iconify_id_errors(iconify_id: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        await functional.get_icon_from_iconify_id(iconify_id)


def test_icon_properties(tmp_path: Path) -> None:
    icon = Icon("\uf004", "fontawesome-regular", "fa", "heart", tmp_path / "fa.ttf")
    assert icon.css_class == "icon-fa"
    assert icon.font_family == "fontawesome-regular"


def test_extract_unicode_from_css() -> None:
    css = b'.ri-home:before { content: "\\F101"; }\n.ri-ab:before { content: "\\e900"; }'
    mapping = utils.extract_unicode_from_css(css, RemixProvider.CSS_PATTERN)
    assert mapping == {"home": "0xf101", "ab": "0xe900"}


@pytest.mark.parametrize(
    ("url", "authorized"),
    [
        ("https://raw.githubusercontent.com/a/b/c.ttf", True),
        ("https://api.github.com/repos/a/b/tags", True),
        ("https://cdn.jsdelivr.net/npm/x", False),
    ],
)
async def test_fetch_url_token(url: str, authorized: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []

    async def fake_get_bytes(url: str, **kwargs: object) -> bytes:
        calls.append(kwargs)
        return b"data"

    monkeypatch.setattr(utils, "TOKEN", "secret")
    monkeypatch.setattr(utils.anyenv, "get_bytes", fake_get_bytes)
    assert await utils.fetch_url(url) == b"data"
    headers = calls[0]["headers"]
    assert isinstance(headers, dict)
    assert ("Authorization" in headers) is authorized


@pytest.mark.parametrize("status", [401, 403, 404, 500])
async def test_fetch_url_retries_without_refused_token(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: GitHub answers 404 for public files if the token is expired or foreign."""

    async def fake_get_bytes(url: str, *, headers: dict[str, str], **kwargs: object) -> bytes:
        if "Authorization" in headers:
            response: Any = SimpleNamespace(status_code=status)
            msg = f"HTTP Error {status}"
            raise utils.anyenv.ResponseError(msg, response)
        return b"data"

    monkeypatch.setattr(utils, "TOKEN", "expired")
    monkeypatch.setattr(utils.anyenv, "get_bytes", fake_get_bytes)
    url = "https://raw.githubusercontent.com/a/b/c.ttf"
    if status == 500:  # noqa: PLR2004
        with pytest.raises(utils.anyenv.ResponseError, match="500"):
            await utils.fetch_url(url)
    else:
        assert await utils.fetch_url(url) == b"data"


def test_get_logger() -> None:
    logger = get_logger("test", "DEBUG")
    assert logger.name == "pycons.test"
    assert logger.level == 10  # noqa: PLR2004


async def test_get_icon_entry_points(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycons.font_providers.registry import FontRegistry

    async def fake_get_icon(self: FontRegistry, icon_spec: str) -> str:
        return icon_spec

    monkeypatch.setattr(FontRegistry, "get_icon", fake_get_icon)
    assert await functional.get_icon("fa.heart") == "fa.heart"


def test_get_icon_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycons.font_providers.registry import FontRegistry

    async def fake_get_icon(self: FontRegistry, icon_spec: str) -> str:
        return icon_spec

    monkeypatch.setattr(FontRegistry, "get_icon", fake_get_icon)
    assert functional.get_icon_sync("fa.heart") == "fa.heart"


async def test_get_icon_sync_inside_running_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: asyncio.run raised RuntimeError when called from async code."""
    from pycons.font_providers.registry import FontRegistry

    async def fake_get_icon(self: FontRegistry, icon_spec: str) -> str:
        return icon_spec

    monkeypatch.setattr(FontRegistry, "get_icon", fake_get_icon)
    assert functional.get_icon_sync("fa.heart") == "fa.heart"
