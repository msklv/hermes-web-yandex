# Yandex Search for Hermes Agent

[![Tests](https://github.com/msklv/hermes-web-yandex/actions/workflows/tests.yml/badge.svg)](https://github.com/msklv/hermes-web-yandex/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Find Russian-language sources directly from [Hermes Agent](https://hermes-agent.nousresearch.com).**
This plugin connects the familiar `web_search` tool to [Yandex Search API v2](https://aistudio.yandex.ru/ru/docs/search-api/concepts/).
Keep your existing prompts and page extractor.

![Illustrative search for «художественные музеи Москвы» returning ranked links to the Tretyakov Gallery and the Pushkin Museum](docs/search-example.svg)

[Quick start](#quick-start) · [Get an API key](#get-an-api-key) · [Try a search](#try-a-search) · [Developer guide](#developer-guide)

| What you get | How it works |
| --- | --- |
| **Russian search out of the box** | Yandex uses Russian localization, the Russia region and automatic typo correction. |
| **Ranked sources for your agent** | Hermes gets titles, URLs and positions. The default is 5 results, with a maximum of 20. |
| **Independent page extraction** | Set only `web.search_backend`. Firecrawl, Tavily or Exa can still read full pages through `web_extract`. |

## Quick start

You'll need the Hermes CLI, Git and a [Yandex API key](#get-an-api-key).
The plugin uses `httpx` from the Hermes Python environment.

### 1. Install the plugin

```bash
git clone https://github.com/msklv/hermes-web-yandex.git
cd hermes-web-yandex
mkdir -p ~/.hermes/plugins/web/yandex
cp provider.py __init__.py plugin.yaml ~/.hermes/plugins/web/yandex/
hermes plugins enable web-yandex
```

### 2. Connect Yandex

In **Hermes Desktop → Settings → Web Search**, open **Yandex Search API (v2 web)**
and paste your key. You can also use `hermes tools` or add the key directly to
`~/.hermes/.env`.

```dotenv
YANDEX_SEARCH_API_KEY=your-api-key
# Optional, to select a specific Yandex Cloud folder
# YANDEX_SEARCH_FOLDER_ID=your-folder-id
```

### 3. Select Yandex for search

```bash
hermes config set web.search_backend yandex
```

This plugin handles **search only**. If you already have a page extractor, you're done.
To use a configured Firecrawl account for full pages, run `hermes config set web.extract_backend firecrawl`.

## Try a search

Start a new Hermes session and ask:

> Используй web_search, чтобы найти официальные сайты трёх художественных музеев Москвы. Для каждого укажи название и ссылку.

To check the setup, run `hermes plugins list` and look for **web-yandex** marked
**enabled**. Then run `hermes config get web` and check for `search_backend: yandex`.

<details>
<summary>Test the provider directly before switching backends</summary>

Run this from the cloned repository with the Hermes Python environment active
and `YANDEX_SEARCH_API_KEY` exported in your shell. This sends a real, potentially
billable search request without changing your Hermes configuration.

```bash
python - <<'PYTHON'
import json
from provider import YandexWebSearchProvider

result = YandexWebSearchProvider().search("художественные музеи Москвы", limit=3)
print(json.dumps(result, ensure_ascii=False, indent=2))
PYTHON
```

</details>

## Get an API key

1. Open [Yandex AI Studio](https://aistudio.yandex.cloud/platform/) and select **Создать API-ключ**.
2. Choose a lifetime and optionally add a description such as `Hermes`.
3. Click **Создать** and **copy the key immediately**. It is shown only once.
4. [Add the key to Hermes](#2-connect-yandex).

<details>
<summary>Existing service accounts and optional folder ID</summary>

To reuse a service account, go to **Доступ → API-ключи → Создать API-ключ**.
The account needs the `search-api.webSearch.user` role for web search.

Service account keys use the account's folder by default. To select a folder
explicitly, hover over its name at the top of AI Studio and click the copy icon.
Set `YANDEX_SEARCH_FOLDER_ID` to the copied ID. If it is unset or empty, the
plugin checks `FOLDER_ID` before omitting the folder from the request.

</details>

## Developer guide

The [plugin manifest](plugin.yaml) names the plugin `web-yandex`.
[Registration](__init__.py) exposes [`YandexWebSearchProvider`](provider.py)
to Hermes as `yandex`.

On success, `search()` returns ranked hits in `data.web`. Each hit has a
`url`, `title`, `description` (currently the same as `title`) and a 1-based
`position`.

<details>
<summary>API request, response parsing and retries</summary>

| Setting | Value |
|---|---|
| Endpoint | `POST https://searchapi.api.cloud.yandex.net/v2/web/search` |
| Auth | `Authorization: Api-Key <key>` |
| Format | `responseFormat: FORMAT_XML` → base64 in `rawData`, `<doc>` blocks parsed |
| Region | `225` (Россия), `SEARCH_TYPE_RU` / `LOCALIZATION_RU`, `fixTypoMode` on |
| Limit | `limit` clamped to `groupsOnPage` [1..20] |

### Reliability

The provider sends the region at the top level of the [REST request](https://aistudio.yandex.ru/ru/docs/search-api/api-ref/WebSearch/search).
It accepts integer limits and integer strings, clamping both the request and the
returned hits to 1–20. Blank queries and invalid limits fail before any HTTP call.

The XML parser handles compact and multiline documents, entities and nested
highlights. Empty responses and [search code 15](https://aistudio.yandex.ru/ru/docs/search-api/reference/error-codes)
return an empty list. Invalid JSON, Base64, UTF-8, XML and other API errors
return `success: false`.

HTTP 429, 500, 502, 503 and 504 allow two retries after 0.5 and 1 second.
A numeric Retry-After of up to 5 seconds increases the delay if needed.
Longer or unsupported values stop retries. Transport errors and timeouts
are returned immediately to avoid repeating a possibly billed POST.

</details>

### Offline tests

In a separate virtual environment, run the offline tests from the repository root.

```sh
python -m pip install -r requirements.txt -r requirements-dev.txt
ruff check .
ruff format --check .
python -m pytest --cov=. --cov-report=term-missing --cov-fail-under=90
```

CI checks Python 3.10–3.14 with the pinned HTTPX version and runs an additional
compatibility check with HTTPX 0.29.0 on Python 3.14. Tests use a stub Hermes
interface and intercepted HTTP requests. They require no API key.

### Yandex documentation

[Create a key](https://aistudio.yandex.ru/ru/docs/ai-studio/operations/get-api-key) ·
[Authentication](https://aistudio.yandex.ru/ru/docs/search-api/api-ref/authentication) ·
[Web search parameters](https://aistudio.yandex.ru/ru/docs/search-api/concepts/web-search) ·
[Regions](https://aistudio.yandex.ru/ru/docs/search-api/reference/regions)

## License

[MIT](LICENSE)
