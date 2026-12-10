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
    ],
)
def test_favicon_domain(url: str, expected: str) -> None:
    assert get_favicon(url) == expected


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
