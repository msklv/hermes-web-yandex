"""Yandex Search API (v2, web) — Hermes web-search provider plugin.

Search-only provider implementing :class:`agent.web_search_provider.WebSearchProvider`.
Yandex Search API has no free content-extraction endpoint, so pair this with a
content provider (Firecrawl / Tavily / Exa) for ``web_extract``.

Config keys::

    web:
      search_backend: "yandex"     # explicit per-capability override
      backend: "yandex"             # shared fallback

Auth env vars (put in ``~/.hermes/.env``)::

    YANDEX_SEARCH_API_KEY=...        # https://aistudio.yandex.ru/ru/docs/search-api/
    YANDEX_SEARCH_FOLDER_ID=...      # optional — service-account keys work without it
"""

from __future__ import annotations

import base64
import logging
import time
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from agent.web_search_provider import WebSearchProvider

logger = logging.getLogger(__name__)

_WEB_SEARCH_URL = "https://searchapi.api.cloud.yandex.net/v2/web/search"
_DEFAULT_TIMEOUT = 20

# Default region 225 = Russia; 213 = Moscow. The v2 API biases ranking toward it.
_DEFAULT_REGION_RU = "225"
_SEARCH_TYPE_RU = "SEARCH_TYPE_RU"
_LOCALIZATION_RU = "LOCALIZATION_RU"


def _env(name: str) -> str:
    from agent.web_search_provider import get_provider_env

    return get_provider_env(name)


# ---------------------------------------------------------------------------
# XML response helpers
# ---------------------------------------------------------------------------


def _text(element: Optional[ET.Element]) -> str:
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _parse_docs(xml_content: str) -> List[Dict[str, Any]]:
    if "<!DOCTYPE" in xml_content:
        raise ValueError("Unexpected XML document type")
    root = ET.fromstring(xml_content)
    response = root if root.tag == "response" else root.find("response")
    if response is None:
        raise ValueError("Missing search response")
    error = response.find("error")
    if error is not None:
        if error.get("code") == "15":
            return []
        raise ValueError("Search API error")

    results = []
    for doc in response.iter("doc"):
        url = _text(doc.find("url"))
        title = (
            _text(doc.find("headline"))
            or _text(doc.find("title"))
            or " ".join(filter(None, map(_text, doc.iter("passage"))))
            or _text(doc.find("extended-text"))
        )
        if url and title:
            results.append(
                {
                    "url": url,
                    "title": title,
                    "description": title,
                    "position": len(results) + 1,
                }
            )
    return results


def _request(httpx, body, api_key):
    # Retry explicit temporary HTTP failures only. A timed-out POST may already be billed.
    for delay in (0.5, 1.0, None):
        response = httpx.post(
            _WEB_SEARCH_URL,
            json=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Api-Key {api_key}",
            },
            timeout=_DEFAULT_TIMEOUT,
        )
        if delay is None or response.status_code not in (429, 500, 502, 503, 504):
            break
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            # Do not retry early when the server requests a long wait or gives a date.
            if (
                not retry_after.isdecimal()
                or len(retry_after) > 2
                or int(retry_after) > 5
            ):
                break
            delay = max(delay, int(retry_after))
        time.sleep(delay)
    response.raise_for_status()
    return response


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------


class YandexWebSearchProvider(WebSearchProvider):
    """Search-only Yandex provider using the Yandex Cloud Search API v2.

    Russian is the default search language (SEARCH_TYPE_RU, region 225).
    """

    @property
    def name(self) -> str:
        # Stable id for web.search_backend / web.backend config keys.
        return "yandex"

    @property
    def display_name(self) -> str:
        return "Yandex Search API (v2 web)"

    def is_available(self) -> bool:
        # Cheap check — no network. Runs on every `hermes tools` paint.
        return bool(_env("YANDEX_SEARCH_API_KEY"))

    def supports_search(self) -> bool:
        return True

    def supports_extract(self) -> bool:
        return False

    def get_setup_schema(self) -> Dict[str, Any]:
        # Drives the API-key fields in the desktop `hermes tools` / Settings → Web
        # Search panel. Without this override the UI inherits an empty `env_vars` list
        # and shows "No API key required" with nowhere to paste the key.
        return {
            "name": "Yandex Search API (v2 web)",
            "badge": "ru",
            "tag": "Yandex Cloud Search API v2 — RU-native search. Requires an AI Studio API key.",
            "env_vars": [
                {
                    "key": "YANDEX_SEARCH_API_KEY",
                    "prompt": "Yandex AI Studio API key",
                    "url": "https://aistudio.yandex.ru/ru/docs/search-api/",
                },
                {
                    "key": "YANDEX_SEARCH_FOLDER_ID",
                    "prompt": "Yandex Cloud folder id (optional)",
                    "url": "https://aistudio.yandex.ru/ru/docs/search-api/concepts/web-search",
                },
            ],
        }

    def search(self, query: str, limit: int = 5) -> Dict[str, Any]:
        api_key = _env("YANDEX_SEARCH_API_KEY")
        if not api_key:
            return {"success": False, "error": "YANDEX_SEARCH_API_KEY is not set"}

        folder_id = _env("YANDEX_SEARCH_FOLDER_ID") or _env("FOLDER_ID") or ""

        if not isinstance(query, str) or not query.strip():
            return {
                "success": False,
                "error": "Search query must be a non-empty string",
            }
        try:
            if isinstance(limit, bool) or not isinstance(limit, (str, int)):
                raise ValueError
            limit = max(1, min(int(limit), 20))
        except ValueError:
            return {"success": False, "error": "Search limit must be an integer"}

        body: Dict[str, Any] = {
            "query": {
                "searchType": _SEARCH_TYPE_RU,
                "queryText": query,
                "fixTypoMode": "FIX_TYPO_MODE_ON",  # helps Russian queries a lot
                "familyMode": "FAMILY_MODE_NONE",
            },
            "region": _DEFAULT_REGION_RU,
            "groupSpec": {"groupsOnPage": str(limit)},
            "l10n": _LOCALIZATION_RU,
            "responseFormat": "FORMAT_XML",  # cheapest format; rawData is base64 XML
        }
        if folder_id:
            body["folderId"] = folder_id

        try:
            import httpx
        except ImportError as exc:  # pragma: no cover
            return {"success": False, "error": f"httpx is required: {exc}"}

        try:
            resp = _request(httpx, body, api_key)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            logger.warning("Yandex Search returned HTTP %d", status)
            return {"success": False, "error": f"Yandex Search returned HTTP {status}"}
        except (httpx.RequestError, UnicodeError) as exc:
            logger.warning("Yandex Search request failed (%s)", type(exc).__name__)
            return {"success": False, "error": "Could not reach Yandex Search"}

        try:
            raw = resp.json()["rawData"]
            xml_content = base64.b64decode(raw, validate=True).decode("utf-8")
            web_results = _parse_docs(xml_content)[:limit]
        except (KeyError, TypeError, ValueError, ET.ParseError) as exc:
            logger.warning("Yandex Search parse error (%s)", type(exc).__name__)
            return {"success": False, "error": "Could not parse Yandex Search response"}

        logger.info("Yandex Search returned %d results", len(web_results))
        return {"success": True, "data": {"web": web_results}}
