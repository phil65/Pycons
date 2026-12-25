"""Tests of the favicon URL builder (no network)."""

import pytest

from pycons.favicon import get_favicon


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/phil65", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        ("github.com", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        # Regression: without a scheme the path went to the provider as part of the domain
        ("github.com/phil65", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        # Regression: credentials and port went to the provider
        (
            "https://user:secret@example.com:8080/x",
            "https://icons.duckduckgo.com/ip3/example.com.ico",
        ),
        # Regression: everything went to the provider if a "//" followed later
        (
            "github.com/login?next=https://intern.example/x&token=abc",
            "https://icons.duckduckgo.com/ip3/github.com.ico",
        ),
        ("github.com//foo", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        ("user:secret@github.com//x", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        ("//github.com/x", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        (" HTTPS://github.com/x", "https://icons.duckduckgo.com/ip3/github.com.ico"),
        # Regression: the services don't find names that are not in their ASCII form
        ("https://München.de/x", "https://icons.duckduckgo.com/ip3/xn--mnchen-3ya.de.ico"),
        ("mu\u0308nchen.de", "https://icons.duckduckgo.com/ip3/xn--mnchen-3ya.de.ico"),
        ("straße.de", "https://icons.duckduckgo.com/ip3/xn--strae-oqa.de.ico"),
        ("例え。テスト", "https://icons.duckduckgo.com/ip3/xn--r8jz45g.xn--zckzah.ico"),
        ("xn--mnchen-3ya.de", "https://icons.duckduckgo.com/ip3/xn--mnchen-3ya.de.ico"),
        ("http://[::1]:80/", "https://icons.duckduckgo.com/ip3/::1.ico"),
    ],
)
def test_favicon_domain(url: str, expected: str) -> None:
    assert get_favicon(url) == expected


@pytest.mark.parametrize("url", ["", "https:///x?token=abc", "/path?token=abc"])
def test_favicon_without_host(url: str) -> None:
    """Regression: the whole input went to the provider."""
    with pytest.raises(ValueError, match="No host name"):
        get_favicon(url)


def test_favicon_providers() -> None:
    assert get_favicon("github.com", "google", 64) == (
        "https://www.google.com/s2/favicons?domain=github.com&sz=64"
    )
    assert get_favicon("github.com", "iconhorse", 64) == (
        "https://icon.horse/icon/github.com?size=64"
    )
    with pytest.raises(ValueError, match="Invalid provider"):
        get_favicon("github.com", "nope")  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("size", "expected"), [(16, 16), (64, 32), (76, 32), (100, 120), (256, 120)]
)
def test_favicon_yandex_sizes(size: int, expected: int) -> None:
    """Regression: Yandex answers sizes other than 16, 32 and 120 with HTTP 400."""
    url = get_favicon("github.com", "yandex", size)
    assert url == f"https://favicon.yandex.net/favicon/github.com?size={expected}"


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("favicon_io", "https://favicon.io/favicon/github.com"),
        ("favicon_ninja", "https://favicon.ninja/icon?url=github.com&size=32"),
    ],
)
def test_dead_providers_are_deprecated(provider: str, expected: str) -> None:
    with pytest.warns(DeprecationWarning, match="removed in pycons 2.0") as record:
        assert get_favicon("github.com", provider) == expected  # ty: ignore[invalid-argument-type]
    assert record[0].filename == __file__  # points at the caller
