# cr-backend

**cr-backend** sits between the ConRAG web chat (`cr-frontend`) and the AI service (`cr-ai`). In Phase 1 it does three things:

1. **Login (allow-list).** Only emails listed in `users.yaml` can sign in. A signed, httpOnly session cookie keeps them signed in (12 hours by default). SSO replaces this in Phase 2.
2. **Identity for retrieval.** For every question it passes the user's Confluence account id and groups to `cr-ai`, which applies the project and ACL filters inside the search query. The browser never calls `cr-ai` directly, so a user cannot claim someone else's groups.
3. **Streaming proxy.** It relays `cr-ai`'s server-sent events (`token`, `citations`, `done`, `error`) to the browser as they arrive, and can rewrite citation links (used to point the mock Confluence's fake URLs at the mock page view).

It also serves the built web chat (`../cr-frontend/dist`) so the whole demo runs on one port.

```
 browser                 cr-backend :8001                     cr-ai :8000
    |                          |                                   |
    |--POST /api/auth/login--->| email on allow-list?              |
    |<--Set-Cookie (signed)----|                                   |
    |                          |                                   |
    |--POST /api/ask---------->| cookie -> user (id, groups)       |
    |  question + project      |--POST /ask + user---------------->|
    |                          |                                   |-- search (project + ACL filter),
    |                          |                                   |   rerank, LLM
    |<--token, token, ...------|<--SSE token events----------------|
    |<--citations (found)------|<--citations (links rewritten)-----|
    |<--done-------------------|<--done----------------------------|
    |                          |                                   |
    |   found = false  ------> later: Question Queue (FR-QQ) is added here
```

## Run

```bash
cp .env.example .env      # optional: change ports, password, session secret
./start.sh                # http://localhost:8001 (serves the web chat once it is built)
.venv/bin/python -m pytest
```

`cr-ai` must be running (`../cr-ai/start.sh`). To run everything for a demo, use `../start-all.sh`.

## API

| Endpoint | Auth | Notes |
| --- | --- | --- |
| `POST /api/auth/login` | - | `{email, password?}`; sets the session cookie |
| `POST /api/auth/logout` | - | clears the cookie |
| `GET /api/auth/me` | cookie | the signed-in user |
| `GET /api/config` | - | `{password_required}` for the login form |
| `GET /api/projects` | cookie | projects from `cr-ai` (`registry.yaml`) |
| `POST /api/ask` | cookie | `{question, project_id?}`; returns `text/event-stream` |
| `GET /api/health` | - | backend status and `cr-ai` reachability |

## Settings (`.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `8001` | |
| `CR_AI_URL` | `http://127.0.0.1:8000` | |
| `USERS_FILE` | `users.yaml` | the allow-list |
| `SESSION_SECRET` | random per start | signs the cookie; set it so restarts don't sign everyone out |
| `SESSION_HOURS` | `12` | |
| `DEMO_PASSWORD` | empty | optional shared password on top of the allow-list |
| `CITATION_URL_REWRITE` | empty | `from=to` prefix rewrite for citation links |
| `COOKIE_SECURE` | `false` | `true` when served over HTTPS |

## Allow-list

`users.yaml` lists each user's email, display name, Confluence `account_id` and groups. The demo file holds users from the mock Confluence (`confluence/index.json`): Sofia Alvarez (payments, pmo), Priya Nair (data-platform) and Rachel Kim (leads). Pages open to `all-employees` are visible to everyone; restricted pages need a matching group or account id.
