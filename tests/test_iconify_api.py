import email.utils
import time
from typing import Any

import anyenv
import pytest

from pycons.iconify import api
from pycons.iconify.errors import IconifyError, IconifyRateLimitError, IconNotFoundError


class FakeResponse:
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}


def _raise_status(status_code: int, headers: dict[str, str] | None = None) -> Any:
    def fail(*args: Any, **kwargs: Any) -> Any:
        response: Any = FakeResponse(status_code, headers)
        msg = f"HTTP Error {status_code}"
        raise anyenv.ResponseError(msg, response)

    return fail


def test_rate_limit_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anyenv, "get_bytes_sync", _raise_status(429, {"Retry-After": "42"}))
    with pytest.raises(IconifyRateLimitError) as exc_info:
        api.svg("mdi:file")
    assert exc_info.value.retry_after == 42  # noqa: PLR2004
    assert exc_info.value.url == f"{api.DEFAULT_API_ROOT}/mdi/file.svg"


def test_not_found_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anyenv, "get_bytes_sync", _raise_status(404))
    with pytest.raises(IconNotFoundError):
        api.svg("mdi:file")


def test_other_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(anyenv, "get_text_sync", _raise_status(500))
    with pytest.raises(IconifyError, match="HTTP 500"):
        api.iconify_version()


def test_retry_after_parsing() -> None:
    assert api._retry_after({"retry-after": "10"}) == 10  # noqa: PLR2004
    assert api._retry_after({}) is None
    assert api._retry_after({"retry-after": "garbage"}) is None
    date = email.utils.formatdate(time.time() + 120, usegmt=True)
    assert 100 < (api._retry_after({"Retry-After": date}) or 0) <= 120  # noqa: PLR2004


def test_roots_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(api.API_ROOT_ENV, "https://icons.example.com/")
    monkeypatch.setenv(api.CDN_ROOT_ENV, "https://a.example.com/, https://b.example.com")
    assert api.api_root() == "https://icons.example.com"
    assert api.cdn_roots() == ["https://a.example.com", "https://b.example.com"]
    monkeypatch.delenv(api.CDN_ROOT_ENV)
    assert api.cdn_roots() == list(api.DEFAULT_CDN_ROOTS)


@pytest.mark.network
def test_collections() -> None:
    assert len(api.collections()) > 100  # noqa: PLR2004
    assert set(api.collections("mdi", "fa6-")) == {"mdi", "fa6-solid", "fa6-regular", "fa6-brands"}


@pytest.mark.network
def test_collection() -> None:
    result = api.collection("mdi", info=True)
    assert result["prefix"] == "mdi"
    assert result["title"] == "Material Design Icons"
    assert result["info"]["name"] == "Material Design Icons"
    assert "file" in {name for names in result["categories"].values() for name in names}
    assert result["aliases"]
    assert result["total"] == len(
        set(result.get("uncategorized", [])).union(*result["categories"].values())
    )


@pytest.mark.network
def test_collection_not_found() -> None:
    with pytest.raises(IconNotFoundError):
        api.collection("this-set-does-not-exist")


@pytest.mark.network
def test_icon_set() -> None:
    data = api.icon_set("fa-brands")
    assert data["prefix"] == "fa-brands"
    assert "github" in data["icons"]


class Recorder:
    """Stand-in for an anyenv *_sync helper: records the calls, returns `result`."""

    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, url: str, **kwargs: Any) -> Any:
        self.calls.append((url, kwargs))
        return self.result


@pytest.fixture
def no_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    api._resolve_redirects.cache_clear()
    monkeypatch.setattr(anyenv, "request_sync", lambda *a, **kw: FakeResponse(200))


def test_svg_params(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder(b"<svg/>")
    monkeypatch.setattr(anyenv, "get_bytes_sync", fake)
    assert api.svg("mdi", "home", color="red", height=24, rotate=90, box=True) == b"<svg/>"
    url, kwargs = fake.calls[0]
    assert url == f"{api.DEFAULT_API_ROOT}/mdi/home.svg"
    assert kwargs["params"] == {"color": "red", "height": 24, "rotate": "90deg", "box": 1}
    api.svg("mdi:home", rotate=1, flip="horizontal")
    assert fake.calls[1][1]["params"] == {"rotate": 1, "flip": "horizontal"}


def test_css_params_and_missing_icons(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder(".icon--mdi {}\n/* Could not find icon: nope */\n")
    monkeypatch.setattr(anyenv, "get_text_sync", fake)
    with pytest.warns(UserWarning, match="nope"):
        api.css("mdi", "home", "nope", selector=".i-{name}", pseudo=True, square=True)
    url, kwargs = fake.calls[0]
    assert url == f"{api.DEFAULT_API_ROOT}/mdi.css"
    assert kwargs["params"] == {
        "icons": "home,nope",
        "selector": ".i-{name}",
        "pseudo": 1,
        "square": 1,
    }


def test_icon_data_url(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder({"prefix": "mdi", "icons": {}})
    monkeypatch.setattr(anyenv, "get_json_sync", fake)
    api.icon_data("mdi", "home", "file")
    assert fake.calls[0][0] == f"{api.DEFAULT_API_ROOT}/mdi.json?icons=home,file"


def test_search_params(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder({"icons": []})
    monkeypatch.setattr(anyenv, "get_json_sync", fake)
    api.search("home", limit=32, start=0, prefixes=["mdi", "fa6-"], category="General")
    assert fake.calls[0][1]["params"] == {
        "query": "home",
        "limit": 32,
        "start": 0,
        "prefixes": "mdi,fa6-",
        "category": "General",
    }
    api.search("home", prefixes="mdi")
    assert fake.calls[1][1]["params"] == {"query": "home", "prefix": "mdi"}


def test_keywords_params(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder({"matches": []})
    monkeypatch.setattr(anyenv, "get_json_sync", fake)
    with pytest.warns(UserWarning, match="Ignoring keyword"):
        api.keywords(prefix="hom", keyword="arrow")
    api.keywords(keyword="arrow")
    assert [kwargs["params"] for _, kwargs in fake.calls] == [
        {"prefix": "hom"},
        {"keyword": "arrow"},
    ]


def test_last_modified(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder({"lastModified": {"mdi": 1737398331}})
    monkeypatch.setattr(anyenv, "get_json_sync", fake)
    assert api.last_modified("mdi") == {"mdi": 1737398331}
    assert fake.calls[0][1]["params"] == {"prefixes": "mdi"}


@pytest.mark.parametrize(
    ("key", "match"),
    [((), "at least one"), (("mdi-home",), "prefix:name"), (("mdi", "a", "b"), "1 or 2")],
)
def test_split_prefix_name_errors(key: tuple[str, ...], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        api._split_prefix_name(key)


def test_split_prefix_name() -> None:
    assert api._split_prefix_name(("mdi:account",)) == ("mdi", "account")
    assert api._split_prefix_name(("mdi:a",), allow_many=True) == ("mdi", ("a",))
    assert api._split_prefix_name(("mdi", "a", "b"), allow_many=True) == ("mdi", ("a", "b"))


def test_cdn_fallback_on_server_error(monkeypatch: pytest.MonkeyPatch, no_redirects: None) -> None:
    monkeypatch.setenv(api.CDN_ROOT_ENV, "https://a.example.com,https://b.example.com")
    urls: list[str] = []

    def get_json(url: str, **kwargs: Any) -> Any:
        urls.append(url)
        if url.startswith("https://a."):
            return _raise_status(503)()
        return {"prefix": "mdi", "icons": {}}

    monkeypatch.setattr(anyenv, "get_json_sync", get_json)
    assert api.icon_set("mdi")["prefix"] == "mdi"
    assert urls == [
        "https://a.example.com/@iconify-json/mdi/icons.json",
        "https://b.example.com/@iconify-json/mdi/icons.json",
    ]


def test_cdn_not_found_is_final(monkeypatch: pytest.MonkeyPatch, no_redirects: None) -> None:
    monkeypatch.setenv(api.CDN_ROOT_ENV, "https://a.example.com,https://b.example.com")
    fail = _raise_status(404)
    urls: list[str] = []

    def get_json(url: str, **kwargs: Any) -> Any:
        urls.append(url)
        return fail()

    monkeypatch.setattr(anyenv, "get_json_sync", get_json)
    with pytest.raises(IconNotFoundError):
        api.icon_set("nope")
    assert len(urls) == 1


def test_resolve_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    api._resolve_redirects.cache_clear()
    responses = {
        "https://cdn.example.com/@iconify-json/mdi/info.json": FakeResponse(
            302, {"location": "/@iconify-json/mdi@1.2.3/info.json"}
        ),
        "https://cdn.example.com/@iconify-json/mdi@1.2.3/info.json": FakeResponse(200),
    }
    monkeypatch.setattr(anyenv, "request_sync", lambda method, url, **kw: responses[url])
    resolved = api._resolve_redirects("https://cdn.example.com/@iconify-json/mdi/info.json")
    assert resolved == "https://cdn.example.com/@iconify-json/mdi@1.2.3/info.json"


def test_resolve_redirects_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """A network error keeps the URL, so cached responses stay usable."""
    api._resolve_redirects.cache_clear()

    def offline(*args: Any, **kwargs: Any) -> Any:
        msg = "offline"
        raise anyenv.RequestError(msg)

    monkeypatch.setattr(anyenv, "request_sync", offline)
    assert api._resolve_redirects("https://cdn.example.com/x") == "https://cdn.example.com/x"
    api._resolve_redirects.cache_clear()


def test_collection_lists_transformed_aliases_as_icons(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a mirrored icon was listed as another name of its parent."""
    files = {
        "icons.json": {
            "prefix": "x",
            "icons": {"up": {"body": ""}},
            "aliases": {
                "arrow": {"parent": "up"},
                "down": {"parent": "up", "vFlip": True},
                "right": {"parent": "up", "rotate": 1},
                "bottom": {"parent": "down"},
                "old": {"parent": "up", "hFlip": True, "hidden": True},
            },
        },
        "info.json": {"name": "X Icons"},
        "metadata.json": {"categories": {"Cat": ["up", "down"]}},
    }
    monkeypatch.setattr(api, "_package_json", lambda package, file, return_type: files[file])
    assert api.collection("x") == {
        "prefix": "x",
        "total": 3,
        "title": "X Icons",
        "uncategorized": ["right"],
        "categories": {"Cat": ["up", "down"]},
        "hidden": ["old"],
        "aliases": {"arrow": "up", "bottom": "down"},
    }


def test_collection_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    files = {
        "icons.json": {
            "prefix": "x",
            "icons": {"a": {"body": ""}, "b": {"body": ""}, "old": {"body": "", "hidden": True}},
            "aliases": {"a2": {"parent": "a"}, "gone": {"parent": "b", "hidden": True}},
        },
        "info.json": {"name": "X Icons"},
        "metadata.json": {"categories": {"Cat": ["a", "old"]}, "prefixes": {"a": "A"}},
        "chars.json": {"f101": "a"},
    }
    monkeypatch.setattr(api, "_package_json", lambda package, file, return_type: files[file])
    result = api.collection("x", info=True, chars=True)
    assert result == {
        "prefix": "x",
        "total": 2,
        "title": "X Icons",
        "uncategorized": ["b"],
        "categories": {"Cat": ["a"]},
        "hidden": ["old", "gone"],
        "aliases": {"a2": "a"},
        "prefixes": {"a": "A"},
        "info": {"name": "X Icons"},
        "chars": {"f101": "a"},
    }
