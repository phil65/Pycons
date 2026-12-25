import re
from typing import Literal
import unicodedata
import warnings


IconProvider = Literal[
    "google",
    "duckduckgo",
    "iconhorse",
    "yandex",
    "favicon_io",
    "favicon_ninja",
]


def get_favicon(
    url: str,
    provider: IconProvider = "duckduckgo",
    size: int = 32,
) -> str:
    """Return a favicon URL for the given URL.

    Args:
        url: The URL (or bare domain, like "github.com") to get the favicon for.
        provider: The provider to use for the favicon. `favicon_io` and `favicon_ninja`
            are deprecated (both services stopped serving favicons) and will be removed
            in pycons 2.0.
        size: Size of the favicon in pixels (not supported by all providers)

    Raises:
        ValueError: If the URL contains no host name or the provider is unknown
    """
    from urllib.parse import urlsplit

    # Only the host name goes to the provider: no path, port or credentials
    url = url.strip()
    has_authority = re.match(r"([a-z][a-z0-9+.-]*:)?//", url, re.IGNORECASE)
    domain = urlsplit(url if has_authority else f"//{url}").hostname
    if not domain:
        msg = f"No host name in URL: {url!r}"
        raise ValueError(msg)
    domain = _to_ascii(domain)

    match provider:
        case "google":
            return f"https://www.google.com/s2/favicons?domain={domain}&sz={size}"
        case "duckduckgo":
            return f"https://icons.duckduckgo.com/ip3/{domain}.ico"
        case "iconhorse":
            return f"https://icon.horse/icon/{domain}?size={size}"
        case "yandex":
            # Yandex answers other sizes with HTTP 400
            valid_sizes = [16, 32, 120]
            closest_size = min(valid_sizes, key=lambda x: abs(x - size))
            return f"https://favicon.yandex.net/favicon/{domain}?size={closest_size}"
        case "favicon_io":
            _warn_dead_provider(provider)
            return f"https://favicon.io/favicon/{domain}"
        case "favicon_ninja":
            _warn_dead_provider(provider)
            return f"https://favicon.ninja/icon?url={domain}&size={size}"
        case _:
            msg = f"Invalid provider: {provider}"
            raise ValueError(msg)


def _to_ascii(host: str) -> str:
    """Return the ASCII form of a host name ("münchen.de" -> "xn--mnchen-3ya.de").

    Like browsers do it. Python's "idna" codec follows the older standard, which turns
    "straße.de" into the different domain "strasse.de".
    """
    host = unicodedata.normalize("NFKC", host).lower().replace("\u3002", ".")
    labels = host.split(".")
    return ".".join(x if x.isascii() else f"xn--{x.encode('punycode').decode()}" for x in labels)


def _warn_dead_provider(provider: str) -> None:
    msg = (
        f"The {provider!r} favicon provider no longer serves favicons and will be removed "
        "in pycons 2.0; use 'duckduckgo' (the default), 'google', 'iconhorse' or 'yandex'."
    )
    warnings.warn(msg, DeprecationWarning, stacklevel=3)
