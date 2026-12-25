import email.utils
import time
from typing import TYPE_CHECKING, Any

import anyenv
import pytest

from pycons.iconify import api
from pycons.iconify.errors import IconifyError, IconifyRateLimitError, IconNotFoundError


if TYPE_CHECKING:
    from collections.abc import Callable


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
    # Regression: an empty variable gave an empty API root
    monkeypatch.setenv(api.API_ROOT_ENV, "")
    monkeypatch.setenv(api.CDN_ROOT_ENV, "")
    assert api.api_root() == api.DEFAULT_API_ROOT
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


@pytest.mark.parametrize(
    "name", ["../version", "a/b", "a?b", "a#b", "a&b", "a%2fb", "a,b", "a b", "a\n", "a.b", ""]
)
def test_invalid_names_are_rejected(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Recorder({})
    for helper in ("get_json_sync", "get_text_sync", "get_bytes_sync", "request_sync"):
        monkeypatch.setattr(anyenv, helper, fake)
    calls: list[Callable[[], Any]] = [
        lambda: api.icon_set(name),
        lambda: api.collection(name),
        lambda: api.svg("mdi", name),
        lambda: api.svg(f"mdi:{name}"),
        lambda: api.svg(name, "home"),
        lambda: api.css("mdi", "home", name),
        lambda: api.css(name, "home"),
        lambda: api.icon_data("mdi", "home", name),
        lambda: api.icon_data(name, "home"),
    ]
    for call in calls:
        with pytest.raises(ValueError, match="Invalid icon set or icon name"):
            call()
    assert fake.calls == []


def test_split_prefix_name() -> None:
    assert api._split_prefix_name(("mdi:account",)) == ("mdi", "account")
    assert api._split_prefix_name(("mdi:a",), allow_many=True) == ("mdi", ("a",))
    assert api._split_prefix_name(("mdi", "a", "b"), allow_many=True) == ("mdi", ("a", "b"))


def test_cdn_fallback_on_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_cdn_not_found_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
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


@pytest.mark.parametrize(
    ("call", "helper"),
    [
        (lambda: api.svg("mdi:home"), "get_bytes_sync"),
        (api.iconify_version, "get_text_sync"),
        (lambda: api.search("home"), "get_json_sync"),
        (lambda: api.icon_set("mdi"), "get_json_sync"),
    ],
)
def test_network_error(
    call: Callable[[], Any], helper: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: network errors were raised as anyenv.RequestError."""

    def offline(*args: Any, **kwargs: Any) -> Any:
        msg = "Request failed: offline"
        raise anyenv.RequestError(msg)

    monkeypatch.setattr(anyenv, helper, offline)
    with pytest.raises(IconifyError, match="offline: https://") as exc_info:
        call()
    assert isinstance(exc_info.value.__cause__, anyenv.RequestError)


def test_unknown_icon_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: the API answers with status 200 and the body `404`, which was returned."""
    monkeypatch.setattr(anyenv, "get_json_sync", Recorder(404))
    with pytest.raises(IconNotFoundError):
        api.icon_data("nosuch", "home")


def _json_error() -> Any:
    msg = "Invalid JSON"
    raise anyenv.JsonLoadError(msg)


def test_cdn_fallback_on_html_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: an answer that is not JSON stopped the fallback."""
    monkeypatch.setenv(api.CDN_ROOT_ENV, "https://a.example.com,https://b.example.com")

    def get_json(url: str, **kwargs: Any) -> Any:
        return _json_error() if url.startswith("https://a.") else {"prefix": "mdi", "icons": {}}

    monkeypatch.setattr(anyenv, "get_json_sync", get_json)
    assert api.icon_set("mdi")["prefix"] == "mdi"
    monkeypatch.setenv(api.CDN_ROOT_ENV, "https://a.example.com")
    with pytest.raises(IconifyError, match="not JSON"):
        api.icon_set("mdi")


def test_cached_html_answer_is_requested_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a cached answer that is not JSON failed until it expired."""

    def get_json(url: str, *, cache: bool, **kwargs: Any) -> Any:
        return _json_error() if cache else {"prefix": "mdi", "icons": {}}

    monkeypatch.setattr(anyenv, "get_json_sync", get_json)
    assert api.icon_set("mdi")["prefix"] == "mdi"


def test_icon_set_needs_one_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: an extra HEAD request failed the call, even if the data was cached."""
    monkeypatch.setenv(api.CDN_ROOT_ENV, "https://no-head.example.com")
    fake = Recorder({"prefix": "mdi", "icons": {}})
    monkeypatch.setattr(anyenv, "get_json_sync", fake)
    monkeypatch.setattr(anyenv, "request_sync", _raise_status(405))
    assert api.icon_set("mdi")["prefix"] == "mdi"
    assert len(fake.calls) == 1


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
                "left": {"parent": "bottom", "rotate": 1},
            },
        },
        "info.json": {"name": "X Icons"},
        "metadata.json": {"categories": {"Cat": ["up"], "Other": ["down"], "Both": ["up", "down"]}},
    }
    monkeypatch.setattr(api, "_package_json", lambda package, file, return_type: files[file])
    assert api.collection("x") == {
        "prefix": "x",
        "total": 4,
        "title": "X Icons",
        # Regression: icons without own categories were not in those of their parent
        "categories": {
            "Cat": ["up", "right"],
            "Other": ["down", "left"],
            "Both": ["up", "down", "right", "left"],
        },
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
