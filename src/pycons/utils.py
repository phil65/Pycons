import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import anyenv
from platformdirs import user_cache_dir


_CACHE_TIMEOUT = 30 * 24 * 60 * 60
_CACHE_DIR = Path(user_cache_dir("Pycons", False))
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")


async def fetch_url(url: str, use_cache: bool = True) -> bytes:
    """Fetch data from URL using httpx2 with optional hishel caching (on by default).

    Requests to GitHub use the token from the environment, if there is one.
    """
    host = urlsplit(url).hostname or ""
    if TOKEN and (host == "github.com" or host.endswith((".github.com", ".githubusercontent.com"))):
        headers = {"Authorization": f"token {TOKEN}"}
        try:
            return await anyenv.get_bytes(url, headers=headers, cache=use_cache, cache_ttl="1w")
        except anyenv.ResponseError as e:
            # GitHub refuses public files too (often with 404) if the token is expired or foreign
            if e.status_code not in {401, 403, 404}:
                raise
    return await anyenv.get_bytes(url, headers={}, cache=use_cache, cache_ttl="1w")


def extract_unicode_from_css(css_data: bytes, pattern: str) -> dict[str, str]:
    """Extract unicode points from CSS content."""
    content = css_data.decode("utf-8")
    matches = re.findall(pattern, content, re.MULTILINE)

    charmap: dict[str, str] = {}
    for name, key in matches:
        # Convert CSS unicode escapes to hex
        key = key.replace("\\F", "0xf").lower()
        key = key.replace("\\", "0x")
        name = name.rstrip(":").lower()
        charmap[name] = key

    return charmap
