# Mock Confluence server

Serves the fake pages in [`../index.json`](../index.json) with the shapes of the Confluence Cloud REST API, so the ingester can be pointed at it by changing only the base URL and credentials.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn main:app --port 8090
.venv/bin/python -m pytest
```

| Env var | Purpose |
| --- | --- |
| `MOCK_API_TOKEN` | If set, the Bearer token (or Basic password) must match. Otherwise any `Authorization` header is accepted. |
| `WEBHOOK_URL` | If set, every `/sim` change is also POSTed there. |
| `CONFLUENCE_DATA_DIR` | Folder holding `index.json` and `spaces/` (default: the parent folder). |

## Confluence endpoints (all require an `Authorization` header)

| Endpoint | Notes |
| --- | --- |
| `GET /wiki/api/v2/spaces` | `keys`, `limit`, `cursor` |
| `GET /wiki/api/v2/spaces/{id}/pages` | `body-format=storage`, cursor pagination via `_links.next` |
| `GET /wiki/api/v2/pages` | `space-id`, `body-format` |
| `GET /wiki/api/v2/pages/{id}` | `body-format=storage`, `include-labels=true` |
| `GET /wiki/api/v2/pages/{id}/labels` | |
| `GET /wiki/api/v2/spaces/{id}/permissions` | Space read permissions (groups) |
| `GET /wiki/rest/api/content/{id}/restriction/byOperation` | v1; page restrictions |
| `GET /wiki/rest/api/user?accountId=` | v1 |
| `GET /wiki/rest/api/group`, `/group/{name}/membership` | v1; the group `all-employees` contains everyone |

## Simulator (no auth)

| Endpoint | Effect |
| --- | --- |
| `POST /sim/pages` | Create a page (`title`, `spaceKey`, `body`, optional `parentId`, `labels`) → `page_created` |
| `POST /sim/pages/{id}/edit` | Change `title` / `body`, bump version → `page_updated` |
| `POST /sim/pages/{id}/delete` | Page disappears from the API → `page_removed` |
| `POST /sim/pages/{id}/restrictions` | Set `groups` / `users` (empty clears) → `page_restrictions_updated` |
| `POST /sim/faults` | `{"mode": "429"\|"500"\|"slow", "count": 1, "path_prefix": "/wiki"}`; `GET` lists, `DELETE` clears |
| `GET /sim/events` | Log of emitted events |
| `POST /sim/reset` | Reload data from disk |

Webhook payloads are simplified (`eventType`, `timestamp`, `userAccountId`, `page`); verify them against the real Confluence webhook format before relying on them. State is in memory only, and the data files are never changed.
