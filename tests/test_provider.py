"""Tests for the Yandex web-search Hermes plugin.

``httpx.post`` is monkeypatched, so no network leaves the machine.
"""

import base64
import json
import sys
from unittest.mock import Mock

import httpx
import pytest

provider = sys.modules["hermes_plugins.web__yandex.provider"]

SAMPLE_XML = """<response>
<doc id="1">
<url>https://example.com/1</url>
<title>Кофе</title>
<headline>Лучшая <hlword>2026</hlword> кофемашина</headline>
</doc>
<doc id="2">
<url>https://example.com/2</url>
<passage>про кофе каждый день</passage>
</doc>
<doc id="3">
<headline>без ссылки</headline>
</doc>
</response>"""


def response(status=200, **kwargs):
    return httpx.Response(
        status, request=httpx.Request("POST", provider._WEB_SEARCH_URL), **kwargs
    )


def _api_resp(xml):
    return response(json={"rawData": base64.b64encode(xml.encode()).decode()})


HTTP_POST = httpx.post


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("YANDEX_SEARCH_API_KEY", "test-secret")
    for name in ("YANDEX_SEARCH_FOLDER_ID", "FOLDER_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        httpx, "post", Mock(side_effect=AssertionError("Unexpected HTTP request"))
    )
    monkeypatch.setattr(provider.time, "sleep", Mock())


@pytest.fixture
def patch_post(monkeypatch):
    captured = {}

    def fake(url, **kw):
        captured["url"] = url
        captured["kwargs"] = kw
        return captured["result"]

    monkeypatch.setattr(httpx, "post", fake)
    return captured


def test_setup_schema_env_vars():
    schema = provider.YandexWebSearchProvider().get_setup_schema()
    assert [v["key"] for v in schema["env_vars"]] == [
        "YANDEX_SEARCH_API_KEY",
        "YANDEX_SEARCH_FOLDER_ID",
    ]


def test_provider_flags():
    p = provider.YandexWebSearchProvider()
    assert p.name == "yandex"
    assert p.display_name == p.get_setup_schema()["name"]
    assert p.supports_search() is True
    assert p.supports_extract() is False


def test_is_available_needs_key(monkeypatch):
    monkeypatch.delenv("YANDEX_SEARCH_API_KEY", raising=False)
    assert provider.YandexWebSearchProvider().is_available() is False
    monkeypatch.setenv("YANDEX_SEARCH_API_KEY", "k")
    assert provider.YandexWebSearchProvider().is_available() is True


def test_search_returns_error_without_key(monkeypatch):
    monkeypatch.delenv("YANDEX_SEARCH_API_KEY", raising=False)
    out = provider.YandexWebSearchProvider().search("кофе")
    assert out["success"] is False
    assert "API_KEY" in out["error"]


def test_search_success_parses_results(monkeypatch, patch_post):
    monkeypatch.setenv("YANDEX_SEARCH_API_KEY", "test-key")
    patch_post["result"] = _api_resp(SAMPLE_XML)
    out = provider.YandexWebSearchProvider().search("кофе")
    assert out["success"] is True
    web = out["data"]["web"]
    assert len(web) == 2  # doc without <url> is skipped
    assert web[0] == {
        "title": "Лучшая 2026 кофемашина",  # <hlword> stripped
        "url": "https://example.com/1",
        "description": "Лучшая 2026 кофемашина",
        "position": 1,
    }
    # RU defaults sent in the request body
    body = patch_post["kwargs"]["json"]
    assert body["query"]["searchType"] == "SEARCH_TYPE_RU"
    assert body["region"] == "225"
    assert "region" not in body["query"]
    assert body["query"]["queryText"] == "кофе"
    assert body["responseFormat"] == "FORMAT_XML"
    assert body["l10n"] == "LOCALIZATION_RU"
    assert patch_post["kwargs"]["headers"]["Authorization"] == "Api-Key test-key"
    assert patch_post["kwargs"]["timeout"] == 20
    assert patch_post["url"] == "https://searchapi.api.cloud.yandex.net/v2/web/search"


def test_search_limit_clamped_and_sliced(monkeypatch, patch_post):
    monkeypatch.setenv("YANDEX_SEARCH_API_KEY", "k")
    patch_post["result"] = _api_resp(SAMPLE_XML)
    provider.YandexWebSearchProvider().search("кофе", limit=50)
    assert patch_post["kwargs"]["json"]["groupSpec"]["groupsOnPage"] == "20"  # 50 -> 20
    out = provider.YandexWebSearchProvider().search("кофе", limit=1)
    assert len(out["data"]["web"]) == 1  # sliced to limit


def test_search_folder_id_optional(monkeypatch, patch_post):
    monkeypatch.setenv("YANDEX_SEARCH_API_KEY", "k")
    monkeypatch.delenv("YANDEX_SEARCH_FOLDER_ID", raising=False)
    monkeypatch.delenv(
        "FOLDER_ID", raising=False
    )  # provider also honours the generic FOLDER_ID
    patch_post["result"] = _api_resp(SAMPLE_XML)
    provider.YandexWebSearchProvider().search("кофе")
    assert "folderId" not in patch_post["kwargs"]["json"]

    monkeypatch.setenv("YANDEX_SEARCH_FOLDER_ID", "folder-1")
    provider.YandexWebSearchProvider().search("кофе")
    assert patch_post["kwargs"]["json"]["folderId"] == "folder-1"


def search(**kwargs):
    return provider.YandexWebSearchProvider().search("кофе", **kwargs)


@pytest.mark.parametrize(
    "limit,expected", [(-1, 1), (0, 1), ("2", 2), (20, 20), (50, 20)]
)
def test_limit(limit, expected, patch_post):
    docs = "".join(
        f"<doc><url>https://example.org/{i}</url><title>x</title></doc>"
        for i in range(25)
    )
    patch_post["result"] = _api_resp(f"<response>{docs}</response>")
    hits = search(limit=limit)["data"]["web"]
    assert [hit["position"] for hit in hits] == list(range(1, expected + 1))
    assert patch_post["kwargs"]["json"]["groupSpec"]["groupsOnPage"] == str(expected)


@pytest.mark.parametrize("limit", [None, "oops", False, 1.5])
def test_invalid_limit(limit):
    assert not search(limit=limit)["success"]


@pytest.mark.parametrize("query", ["", "  ", None])
def test_invalid_query(query):
    assert not provider.YandexWebSearchProvider().search(query)["success"]


def test_folder_precedence(monkeypatch, patch_post):
    patch_post["result"] = _api_resp(SAMPLE_XML)
    monkeypatch.setenv("FOLDER_ID", "fallback")
    search()
    assert patch_post["kwargs"]["json"]["folderId"] == "fallback"
    monkeypatch.setenv("YANDEX_SEARCH_FOLDER_ID", "preferred")
    search()
    assert patch_post["kwargs"]["json"]["folderId"] == "preferred"


@pytest.mark.parametrize("status", [400, 401, 403, 404, 501])
def test_permanent_failure(status, monkeypatch):
    post = Mock(return_value=response(status))
    monkeypatch.setattr(httpx, "post", post)
    assert search() == {
        "success": False,
        "error": f"Yandex Search returned HTTP {status}",
    }
    post.assert_called_once()


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_retry_recovery(status, monkeypatch):
    post = Mock(side_effect=[response(status), response(status), _api_resp(SAMPLE_XML)])
    monkeypatch.setattr(httpx, "post", post)
    assert len(search()["data"]["web"]) == 2
    assert post.call_count == 3
    assert [c.args[0] for c in provider.time.sleep.call_args_list] == [0.5, 1.0]


@pytest.mark.parametrize("retry_after,attempts", [("2", 3), ("120", 1), ("invalid", 1)])
def test_retry_bound(retry_after, attempts, monkeypatch):
    post = Mock(return_value=response(429, headers={"Retry-After": retry_after}))
    monkeypatch.setattr(httpx, "post", post)
    out = search()
    assert not out["success"] and "429" in out["error"]
    assert post.call_count == attempts
    assert [c.args[0] for c in provider.time.sleep.call_args_list] == [2] * (
        attempts - 1
    )


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError, httpx.ReadTimeout, httpx.ReadError, httpx.LocalProtocolError],
)
def test_transport_error(error, monkeypatch, caplog):
    post = Mock(side_effect=error("test-secret"))
    monkeypatch.setattr(httpx, "post", post)
    out = search()
    assert not out["success"]
    post.assert_called_once()
    assert "test-secret" not in str(out) + caplog.text


@pytest.mark.parametrize(
    "bad",
    [
        response(content=b"not json"),
        response(json={}),
        response(json=[]),
        response(json={"rawData": None}),
        response(json={"rawData": "!!!!"}),
        response(json={"rawData": "/w=="}),
        _api_resp("<response>"),
        _api_resp("<html/>"),
        _api_resp('<response><error code="31">test-secret</error></response>'),
        _api_resp("<!DOCTYPE response><response/>"),
    ],
)
def test_parse_error(bad, patch_post, caplog):
    patch_post["result"] = bad
    out = search()
    assert out == {"success": False, "error": "Could not parse Yandex Search response"}
    assert "test-secret" not in caplog.text


@pytest.mark.parametrize(
    "xml", ["<response/>", '<response><error code="15"/></response>']
)
def test_no_hits(xml, patch_post):
    patch_post["result"] = _api_resp(xml)
    assert search() == {"success": True, "data": {"web": []}}


def test_compact_xml(patch_post):
    patch_post["result"] = _api_resp(
        "<yandexsearch>" + SAMPLE_XML.replace("\n", "") + "</yandexsearch>"
    )
    assert [h["title"] for h in search()["data"]["web"]] == [
        "Лучшая 2026 кофемашина",
        "про кофе каждый день",
    ]


def test_nested_xml(patch_post):
    patch_post["result"] = (
        _api_resp("""<yandexsearch><response><results><grouping><group>
    <doc><url>https://example.org/?a=1&amp;b=2</url>
      <headline> </headline><title>Кофе &amp;
        <hlword>чай</hlword> ☕</title></doc>
    <doc><url>https://example.org/2</url><passages><passage>раз</passage>
        <passage>два</passage></passages></doc>
    <doc><url>https://example.org/3</url><extended-text><![CDATA[A < B]]></extended-text></doc>
    <doc><url>https://example.org/4</url><title> </title></doc>
    </group></grouping></results></response></yandexsearch>""")
    )
    hits = search()["data"]["web"]
    assert hits[0]["url"] == "https://example.org/?a=1&b=2"
    assert [h["title"] for h in hits] == ["Кофе & чай ☕", "раз два", "A < B"]


def test_httpx_serialization(monkeypatch):
    def handle_request(self, request):
        assert request.method == "POST"
        assert request.headers["Authorization"] == "Api-Key test-secret"
        assert json.loads(request.content)["query"]["queryText"] == "кофе"
        return httpx.Response(
            200, json={"rawData": base64.b64encode(SAMPLE_XML.encode()).decode()}
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    monkeypatch.setattr(httpx, "post", HTTP_POST)
    assert len(search()["data"]["web"]) == 2
