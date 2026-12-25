"""Font providers."""

import re
from typing import ClassVar

from anyenv import load_json

from pycons.font_providers.base import FontProvider
from pycons.utils import extract_unicode_from_css, fetch_url


class FontAwesomeBase(FontProvider):
    """Base class for all FontAwesome providers."""

    STYLE: ClassVar[str]  # as in the "styles" of icons.json
    # 2: the mapping contains the alternative names
    CACHE_REVISION: ClassVar[int] = 2

    GITHUB_API = "https://api.github.com/repos/FortAwesome/Font-Awesome/releases/latest"
    BASE_URL = "https://raw.githubusercontent.com/FortAwesome/Font-Awesome"

    async def get_latest_version(self) -> str:
        # data = await fetch_url(self.GITHUB_API, use_cache=self.use_cache)
        # release_info = load_json(data, return_type=dict)
        # return release_info["tag_name"].lstrip("v")
        # Pinned to 6.7.2 - FA 7.x changed repo structure (no TTF files)
        return "6.7.2"

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        """Process `icons.json`: each icon has a main name and maybe alternative names."""
        data = load_json(mapping_data, return_type=dict)
        icons = {name: info for name, info in data.items() if self.STYLE in info["styles"]}
        mapping = {
            alias: info["unicode"]
            for info in icons.values()
            for alias in info.get("aliases", {}).get("names", [])
        }
        return mapping | {name: info["unicode"] for name, info in icons.items()}


class FontAwesomeRegularProvider(FontAwesomeBase):
    NAME: ClassVar[str] = "fontawesome-regular"
    PREFIX: ClassVar[str] = "fa"
    DISPLAY_NAME: ClassVar[str] = "Font Awesome 6 Free Regular"
    STYLE: ClassVar[str] = "regular"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        return (
            f"{self.BASE_URL}/{version}/webfonts/fa-regular-400.ttf",
            f"{self.BASE_URL}/{version}/metadata/icons.json",
        )


class FontAwesomeSolidProvider(FontAwesomeBase):
    NAME: ClassVar[str] = "fontawesome-solid"
    PREFIX: ClassVar[str] = "fas"
    DISPLAY_NAME: ClassVar[str] = "Font Awesome 6 Free Solid"
    STYLE: ClassVar[str] = "solid"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        return (
            f"{self.BASE_URL}/{version}/webfonts/fa-solid-900.ttf",
            f"{self.BASE_URL}/{version}/metadata/icons.json",
        )


class FontAwesomeBrandsProvider(FontAwesomeBase):
    NAME: ClassVar[str] = "fontawesome-brands"
    PREFIX: ClassVar[str] = "fab"
    DISPLAY_NAME: ClassVar[str] = "Font Awesome 6 Brands"
    STYLE: ClassVar[str] = "brands"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        return (
            f"{self.BASE_URL}/{version}/webfonts/fa-brands-400.ttf",
            f"{self.BASE_URL}/{version}/metadata/icons.json",
        )


class CommunityMaterialDesignProvider(FontProvider):
    """Provider for Material Design icons."""

    NAME: ClassVar[str] = "material"
    PREFIX: ClassVar[str] = "mdi"
    DISPLAY_NAME: ClassVar[str] = "Material Design Icons"
    # 2: download from the resolved v{version} tag instead of moving master
    CACHE_REVISION: ClassVar[int] = 2

    VERSION_URL = "https://api.github.com/repos/Templarian/MaterialDesign-Webfont/tags"
    BASE_URL = "https://raw.githubusercontent.com/Templarian/MaterialDesign-Webfont"
    CSS_PATTERN = r'\.mdi-([^:]+):before\s*{\s*content:\s*"(.+)"\s*}'

    async def get_latest_version(self) -> str:
        """Get latest version from GitHub tags."""
        data = await fetch_url(self.VERSION_URL, use_cache=self.use_cache)
        tags = load_json(data, return_type=list)
        # Tags API returns list of tags, first one is most recent
        return tags[0]["name"].lstrip("v")

    def get_download_urls(self, version: str) -> tuple[str, str]:
        ref = version if version.startswith("v") else f"v{version}"
        return (
            f"{self.BASE_URL}/{ref}/fonts/materialdesignicons-webfont.ttf",
            f"{self.BASE_URL}/{ref}/css/materialdesignicons.css",
        )

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        """Process Material Design Icons CSS with a custom parser."""
        content = mapping_data.decode("utf-8")
        icons = {}

        # Parse the CSS using the correct double-colon syntax
        current_icon = None
        for line in content.splitlines():
            if ".mdi-" in line and "::before" in line:
                # Extract the icon name
                current_icon = line.split(".mdi-")[1].split("::before")[0]
            elif current_icon and "content:" in line:
                # Extract the Unicode value - format is: content: "\F01C9";
                if "\\F" in line.upper() or "\\f" in line:
                    unicode_value = (
                        line
                        .split("content:")[1]
                        .split('"\\')[1]  # Get part after the backslash
                        .split('"')[0]  # Get part before the closing quote
                    )
                    icons[current_icon] = f"0x{unicode_value.lower()}"
                current_icon = None

        return icons


class CodiconsProvider(FontProvider):
    """Provider for Microsoft's Codicons."""

    NAME: ClassVar[str] = "codicons"
    PREFIX: ClassVar[str] = "msc"
    DISPLAY_NAME: ClassVar[str] = "VS Code Codicons"
    # 2: unpinned from 0.0.36; tracks @vscode/codicons via jsDelivr (TTF + CSS)
    CACHE_REVISION: ClassVar[int] = 2

    VERSION_URL = "https://data.jsdelivr.com/v1/packages/npm/@vscode/codicons/resolved"
    BASE_URL = "https://cdn.jsdelivr.net/npm/@vscode/codicons"
    CSS_PATTERN = r'^\.codicon-([^:]+)::?before\s*\{\s*content:\s*"(.+?)";?\s*\}$'

    async def get_latest_version(self) -> str:
        """Get latest published `@vscode/codicons` version from jsDelivr."""
        data = await fetch_url(self.VERSION_URL, use_cache=self.use_cache)
        info = load_json(data, return_type=dict)
        return info["version"]

    def get_download_urls(self, version: str) -> tuple[str, str]:
        base = f"{self.BASE_URL}@{version}/dist"
        return (f"{base}/codicon.ttf", f"{base}/codicon.css")

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        return extract_unicode_from_css(mapping_data, self.CSS_PATTERN)


class PhosphorProvider(FontProvider):
    """Provider for Phosphor icons (regular weight)."""

    NAME: ClassVar[str] = "phosphor"
    PREFIX: ClassVar[str] = "ph"
    DISPLAY_NAME: ClassVar[str] = "Phosphor Icons"
    # 2: the mapping comes from regular/selection.json (pycons <= 1.2 cached U+0000 for all)
    CACHE_REVISION: ClassVar[int] = 2

    VERSION_URL = "https://api.github.com/repos/phosphor-icons/web/tags"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        base = f"https://raw.githubusercontent.com/phosphor-icons/web/{version}/src/regular"
        return (f"{base}/Phosphor.ttf", f"{base}/selection.json")

    async def get_latest_version(self) -> str:
        # data = await fetch_url(self.VERSION_URL, use_cache=self.use_cache)
        # tags = load_json(data)
        # # Tags endpoint returns a list, first one is most recent
        # return tags[0]["name"].lstrip("v")
        return "master"

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        """Process the IcoMoon `selection.json` that the regular font is built from.

        Each icon is reachable by its tags and its name; a name can hold several
        comma-separated aliases (e.g. "folder,folder-notch").
        """
        data = load_json(mapping_data, return_type=dict)
        mapping: dict[str, str] = {}
        for entry in data["icons"]:
            code = hex(entry["properties"]["code"])
            mapping.update(dict.fromkeys(entry.get("icon", {}).get("tags", []), code))
        for entry in data["icons"]:
            code = hex(entry["properties"]["code"])
            names = entry["properties"]["name"].split(",")
            mapping.update(dict.fromkeys((n.strip() for n in names if n.strip()), code))
        return mapping


class RemixProvider(FontProvider):
    """Provider for Remix icons."""

    NAME: ClassVar[str] = "remix"
    PREFIX: ClassVar[str] = "ri"
    DISPLAY_NAME: ClassVar[str] = "Remix Icon"

    # VERSION_URL = "https://api.github.com/repos/Remix-Design/RemixIcon/tags"
    CSS_PATTERN = r'^\.ri-(.+):before {\s*content: "(.+)";\s*}$'

    def get_download_urls(self, version: str) -> tuple[str, str]:
        base = "https://raw.githubusercontent.com/Remix-Design/RemixIcon/master"
        return (f"{base}/fonts/remixicon.ttf", f"{base}/fonts/remixicon.css")

    async def get_latest_version(self) -> str:
        # data = await fetch_url(self.VERSION_URL, use_cache=self.use_cache)
        # tags = load_json(data)
        # # Tags endpoint returns a list, first one is most recent
        # return tags[0]["name"].lstrip("v")
        return "master"

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        return extract_unicode_from_css(mapping_data, self.CSS_PATTERN)


class ElusiveIconsProvider(FontProvider):
    """Provider for Elusive Icons."""

    NAME: ClassVar[str] = "elusive"
    PREFIX: ClassVar[str] = "el"
    DISPLAY_NAME: ClassVar[str] = "Elusive Icons"

    VERSION_URL = "https://api.github.com/repos/dovy/elusive-icons/tags"
    BASE_URL = "https://raw.githubusercontent.com/dovy/elusive-icons/master"
    CSS_PATTERN = r'\.el-([^:]+):before\s*{\s*content:\s*"\\([^"]+)"\s*;\s*}'

    async def get_latest_version(self) -> str:
        """Return "master": the repository has no tags, the files come from master."""
        return "master"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        """Get URLs for font file and CSS."""
        return (
            "https://github.com/dovy/elusive-icons/raw/master/fonts/elusiveicons-webfont.ttf",
            f"{self.BASE_URL}/css/elusive-icons.css",
        )

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        """Process Elusive Icons CSS to extract icon names and unicode points."""
        content = mapping_data.decode("utf-8")
        icons = {}

        # Parse CSS looking for patterns like: .el-home:before { content: "\f189"; }
        for line in content.splitlines():
            if ".el-" in line and ":before" in line:
                # Extract icon name
                icon_name = line.split(".el-")[1].split(":before")[0]

                # Look for the content property in the same or next line
                content_search = line
                if "{" in line and "content:" not in line:
                    # Content might be on next line
                    idx = content.find(line) + len(line)
                    next_brace = content.find("}", idx)
                    if next_brace > idx:
                        content_search = content[idx:next_brace]

                # Extract unicode value if available
                if "content:" in content_search:
                    # Format is: content: "\f189";
                    match = re.search(r'content:\s*"\\([^"]+)"', content_search)
                    if match:
                        unicode_value = match.group(1)
                        icons[icon_name] = f"0x{unicode_value.lower()}"

        return icons


class BaseGoogleMaterialSymbolsProvider(FontProvider):
    """Base provider for Google's official Material Symbols."""

    VERSION_URL = "https://api.github.com/repos/google/material-design-icons/releases/latest"
    BASE_URL = "https://github.com/google/material-design-icons/raw"

    async def get_latest_version(self) -> str:
        """Get latest version from GitHub releases."""
        return "master"

    def process_mapping(self, mapping_data: bytes) -> dict[str, str]:
        """Process the .codepoints file format."""
        content = mapping_data.decode("utf-8")
        icons = {}

        # Parse the codepoints file - format is name[space]codepoint
        for line in content.splitlines():
            if line.strip() and " " in line:
                name, codepoint = line.strip().split(" ", 1)
                # Convert name to kebab-case if it contains underscores
                name = name.replace("_", "-").lower()
                # Convert codepoint to 0xXXXX format
                icons[name] = f"0x{codepoint}"

        return icons


class GoogleMaterialSymbolsOutlinedProvider(BaseGoogleMaterialSymbolsProvider):
    """Provider for Google Material Symbols Outlined style."""

    NAME: ClassVar[str] = "material-symbols-outlined"
    PREFIX: ClassVar[str] = "mso"
    DISPLAY_NAME: ClassVar[str] = "Google Material Symbols Outlined"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        base_url = (
            "https://raw.githubusercontent.com/google/material-design-icons/master/variablefont"
        )
        return (
            f"{base_url}/MaterialSymbolsOutlined[FILL,GRAD,opsz,wght].ttf",
            f"{base_url}/MaterialSymbolsOutlined[FILL,GRAD,opsz,wght].codepoints",
        )


class GoogleMaterialSymbolsRoundedProvider(BaseGoogleMaterialSymbolsProvider):
    """Provider for Google Material Symbols Rounded style."""

    NAME: ClassVar[str] = "material-symbols-rounded"
    PREFIX: ClassVar[str] = "msr"
    DISPLAY_NAME: ClassVar[str] = "Google Material Symbols Rounded"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        base_url = (
            "https://raw.githubusercontent.com/google/material-design-icons/master/variablefont"
        )
        return (
            f"{base_url}/MaterialSymbolsRounded[FILL,GRAD,opsz,wght].ttf",
            f"{base_url}/MaterialSymbolsRounded[FILL,GRAD,opsz,wght].codepoints",
        )


class GoogleMaterialSymbolsSharpProvider(BaseGoogleMaterialSymbolsProvider):
    """Provider for Google Material Symbols Sharp style."""

    NAME: ClassVar[str] = "material-symbols-sharp"
    PREFIX: ClassVar[str] = "mss"
    DISPLAY_NAME: ClassVar[str] = "Google Material Symbols Sharp"

    def get_download_urls(self, version: str) -> tuple[str, str]:
        base_url = (
            "https://raw.githubusercontent.com/google/material-design-icons/master/variablefont"
        )
        return (
            f"{base_url}/MaterialSymbolsSharp[FILL,GRAD,opsz,wght].ttf",
            f"{base_url}/MaterialSymbolsSharp[FILL,GRAD,opsz,wght].codepoints",
        )


PROVIDERS = {
    FontAwesomeRegularProvider.NAME: FontAwesomeRegularProvider(),
    FontAwesomeSolidProvider.NAME: FontAwesomeSolidProvider(),
    FontAwesomeBrandsProvider.NAME: FontAwesomeBrandsProvider(),
    CommunityMaterialDesignProvider.NAME: CommunityMaterialDesignProvider(),
    GoogleMaterialSymbolsOutlinedProvider.NAME: GoogleMaterialSymbolsOutlinedProvider(),
    GoogleMaterialSymbolsRoundedProvider.NAME: GoogleMaterialSymbolsRoundedProvider(),
    GoogleMaterialSymbolsSharpProvider.NAME: GoogleMaterialSymbolsSharpProvider(),
    CodiconsProvider.NAME: CodiconsProvider(),
    PhosphorProvider.NAME: PhosphorProvider(),
    RemixProvider.NAME: RemixProvider(),
    ElusiveIconsProvider.NAME: ElusiveIconsProvider(),
}
