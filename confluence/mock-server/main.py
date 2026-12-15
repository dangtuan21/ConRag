"""Mock Confluence Cloud server for local ingestion testing.

Serves the pages in ../index.json using the shapes of the Confluence Cloud REST API v2
(spaces, pages, labels, space permissions) and the v1 endpoints that v2 lacks
(page restrictions, users, group membership). A /sim API changes data, fires webhooks,
and injects faults. State is in memory only; the data files are never modified.
"""
import asyncio
import base64
import binascii
import html
import json
import os
import re
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal, Optional
from urllib.parse import quote_plus, urlencode

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

DATA_DIR = Path(os.environ.get("CONFLUENCE_DATA_DIR", Path(__file__).resolve().parent.parent))
API_TOKEN = os.environ.get("MOCK_API_TOKEN")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self) -> None:
        self.load()

    def load(self) -> None:
        index = json.loads((DATA_DIR / "index.json").read_text(encoding="utf-8"))
        self.base_url = index["baseUrl"]
        self.users = {u["accountId"]: u for u in index["users"]}
        self.spaces = {s["id"]: s for s in index["spaces"]}
        self.pages = {}
        for p in index["pages"]:
            page = deepcopy(p)
            page["body"] = (DATA_DIR / p["bodyFile"]).read_text(encoding="utf-8")
            self.pages[page["id"]] = page
        self.next_id = max(int(i) for i in self.pages) + 1
        self.events: list = []
        self.faults: list = []

    def space_by_key(self, key: str) -> dict:
        return next(s for s in self.spaces.values() if s["key"] == key)

    def live_pages(self, space_id: Optional[str] = None) -> list:
        pages = [p for p in self.pages.values() if p["status"] == "current"]
        if space_id:
            key = self.spaces[space_id]["key"]
            pages = [p for p in pages if p["spaceKey"] == key]
        return sorted(pages, key=lambda p: int(p["id"]))

    def get_page(self, page_id: str) -> dict:
        page = self.pages.get(page_id)
        if not page or page["status"] != "current":
            raise not_found()
        return page

    def take_fault(self, path: str) -> Optional[dict]:
        for fault in self.faults:
            if fault["remaining"] > 0 and path.startswith(fault["path_prefix"]):
                fault["remaining"] -= 1
                return fault
        return None


store = Store()
app = FastAPI(title="Mock Confluence")


def not_found() -> HTTPException:
    return HTTPException(404, detail={"errors": [{"status": 404, "code": "NOT_FOUND", "title": "Not Found"}]})


def authorized(request: Request) -> bool:
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    scheme = scheme.lower()
    if scheme not in ("basic", "bearer") or not credential:
        return False
    if not API_TOKEN:
        return True
    if scheme == "bearer":
        return credential == API_TOKEN
    try:
        return base64.b64decode(credential).decode().partition(":")[2] == API_TOKEN
    except (binascii.Error, UnicodeDecodeError):
        return False


@app.middleware("http")
async def auth_and_faults(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/wiki") or path.startswith("/wiki/spaces/"):
        # /wiki/spaces/... is the browser view of a page (what citation links open): no API token.
        return await call_next(request)
    if not authorized(request):
        return JSONResponse({"statusCode": 401, "message": "Unauthorized"}, status_code=401)
    fault = store.take_fault(path)
    if fault:
        if fault["mode"] == "slow":
            await asyncio.sleep(fault["delay_ms"] / 1000)
        elif fault["mode"] == "429":
            return JSONResponse({"message": "Rate limit exceeded"}, status_code=429, headers={"Retry-After": "1"})
        else:
            return JSONResponse({"message": "Internal server error"}, status_code=500)
    return await call_next(request)


def paginate(request: Request, items: list, limit: int, cursor: Optional[str]) -> dict:
    try:
        start = int(base64.urlsafe_b64decode(cursor.encode()).decode()) if cursor else 0
    except (binascii.Error, ValueError):
        raise HTTPException(400, detail={"errors": [{"status": 400, "code": "INVALID_CURSOR", "title": "Invalid cursor"}]})
    links = {"base": store.base_url}
    if start + limit < len(items):
        params = dict(request.query_params)
        params["cursor"] = base64.urlsafe_b64encode(str(start + limit).encode()).decode()
        params["limit"] = str(limit)
        links["next"] = f"{request.url.path}?{urlencode(params)}"
    return {"results": items[start:start + limit], "_links": links}


def label_objects(page: dict) -> list:
    return [{"id": f"{page['id']}{i}", "name": name, "prefix": "global"} for i, name in enumerate(page["labels"], 1)]


def page_json(page: dict, body_format: Optional[str] = None, include_labels: bool = False) -> dict:
    space = store.space_by_key(page["spaceKey"])
    out = {
        "id": page["id"],
        "status": page["status"],
        "title": page["title"],
        "spaceId": space["id"],
        "parentId": page["parentId"],
        "parentType": "page" if page["parentId"] else None,
        "authorId": page["authorId"],
        "ownerId": page["authorId"],
        "createdAt": page["createdAt"],
        "version": {
            "createdAt": page["lastModified"],
            "message": "",
            "number": page["version"],
            "minorEdit": False,
            "authorId": page["authorId"],
        },
        "_links": {
            "webui": f"/spaces/{page['spaceKey']}/pages/{page['id']}/{quote_plus(page['title'])}",
            "tinyui": f"/x/{page['id']}",
        },
    }
    if body_format == "storage":
        out["body"] = {"storage": {"representation": "storage", "value": page["body"]}}
    if include_labels:
        out["labels"] = {"results": label_objects(page), "meta": {"hasMore": False}}
    return out


def space_json(space: dict) -> dict:
    roots = [p for p in store.live_pages(space["id"]) if p["parentId"] is None]
    return {
        "id": space["id"],
        "key": space["key"],
        "name": space["name"],
        "type": "global",
        "status": "current",
        "homepageId": roots[0]["id"] if roots else None,
        "_links": {"webui": f"/spaces/{space['key']}"},
    }


def user_json(user: dict) -> dict:
    return {
        "type": "known",
        "accountId": user["accountId"],
        "displayName": user["displayName"],
        "publicName": user["displayName"],
        "email": user["email"],
    }


GROUP_NAMESPACE = uuid.UUID("6f1c2a52-6c0e-4a8e-9a43-3c5d1f0b9e21")


def group_id(name: str) -> str:
    """Stable id for a group. Like real Confluence it differs from the name, which can be renamed."""
    return str(uuid.uuid5(GROUP_NAMESPACE, name))


def all_group_names() -> list:
    return sorted({g for u in store.users.values() for g in u["groups"]} | {"all-employees"})


def group_json(name: str) -> dict:
    return {"type": "group", "name": name, "id": group_id(name)}


# ---- Browser view of a page (the target of ConRAG citation links) ----

MACRO_RE = re.compile(r'<ac:structured-macro ac:name="(\w+)"[^>]*>(.*?)</ac:structured-macro>', re.S)
PARAM_RE = re.compile(r'<ac:parameter ac:name="(\w+)">(.*?)</ac:parameter>', re.S)
HEADING_RE = re.compile(r"<h([1-3])>(.*?)</h\1>", re.S)
VIEW_CSS = """
body{font:15px/1.6 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;color:#172b4d;margin:0;background:#fff}
header{background:#0747a6;color:#fff;padding:10px 24px;font-weight:600}
main{max-width:860px;margin:0 auto;padding:24px}
.crumbs{color:#6b778c;font-size:13px}.meta{color:#6b778c;font-size:13px;margin-bottom:16px}
pre{background:#f4f5f7;padding:12px;overflow:auto;border-radius:4px}
table{border-collapse:collapse}td,th{border:1px solid #dfe1e6;padding:6px 10px}
.status{font-size:11px;font-weight:700;text-transform:uppercase;padding:2px 6px;border-radius:3px;background:#dfe1e6}
.panel{border-left:4px solid #0065ff;background:#deebff;padding:8px 14px;margin:12px 0}
.panel.warning{border-color:#ff8b00;background:#fffae6}.panel.note{border-color:#6554c0;background:#eae6ff}
:target{background:#fff0b3}
"""


def view_url(page: dict) -> str:
    return f"/wiki/spaces/{page['spaceKey']}/pages/{page['id']}/{quote_plus(page['title'])}"


def heading_anchor(title: str, heading: str) -> str:
    """Same anchor format as the ingester (Confluence style: Title-Heading without spaces)."""
    return re.sub(r"[^\w-]", "", f"{title.replace(' ', '')}-{heading.replace(' ', '')}")


def storage_to_html(page: dict) -> str:
    """Best-effort rendering of storage-format XHTML for a browser. Not a full Confluence renderer."""
    def macro(m: re.Match) -> str:
        name, inner = m.group(1), m.group(2)
        params = dict(PARAM_RE.findall(inner))
        if name == "code":
            code = re.search(r"<!\[CDATA\[(.*?)\]\]>", inner, re.S)
            return f"<pre><code>{html.escape(code.group(1) if code else '')}</code></pre>"
        if name == "status":
            return f'<span class="status">{params.get("title", "")}</span>'
        if name in ("info", "warning", "note", "tip"):
            body = re.search(r"<ac:rich-text-body>(.*?)</ac:rich-text-body>", inner, re.S)
            return f'<div class="panel {name}">{body.group(1) if body else ""}</div>'
        return ""  # toc and anything else

    def user_link(m: re.Match) -> str:
        user = store.users.get(m.group(1))
        return f"@{html.escape(user['displayName'])}" if user else "@unknown"

    def page_link(m: re.Match) -> str:
        title = html.unescape(m.group(1))
        target = next((p for p in store.live_pages() if p["title"] == title), None)
        return f'<a href="{view_url(target)}">{html.escape(title)}</a>' if target else html.escape(title)

    def heading(m: re.Match) -> str:
        text = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        return f'<h{m.group(1)} id="{heading_anchor(page["title"], text)}">{m.group(2)}</h{m.group(1)}>'

    body = MACRO_RE.sub(macro, page["body"])
    body = re.sub(r'<ac:link>\s*<ri:user ri:account-id="([^"]+)"\s*/>\s*</ac:link>', user_link, body)
    body = re.sub(r'<ac:link>\s*<ri:page ri:content-title="([^"]+)"\s*/>.*?</ac:link>', page_link, body, flags=re.S)
    body = re.sub(r"</?(ac|ri):[^>]*>", "", body)
    return HEADING_RE.sub(heading, body)


@app.get("/wiki/spaces/{space_key}/pages/{page_id}", response_class=HTMLResponse)
@app.get("/wiki/spaces/{space_key}/pages/{page_id}/{slug}", response_class=HTMLResponse)
def view_page(space_key: str, page_id: str, slug: str = ""):
    page = store.pages.get(page_id)
    if not page or page["status"] != "current" or page["spaceKey"] != space_key:
        return HTMLResponse("<h1>Page not found</h1><p>It may have been deleted or moved.</p>", status_code=404)
    space = store.space_by_key(space_key)
    crumbs, parent = [], page["parentId"]
    while parent and parent in store.pages:
        crumbs.insert(0, store.pages[parent])
        parent = store.pages[parent]["parentId"]
    trail = " / ".join([html.escape(space["name"])] +
                       [f'<a href="{view_url(p)}">{html.escape(p["title"])}</a>' for p in crumbs])
    author = store.users.get(page["authorId"], {}).get("displayName", "unknown")
    body = storage_to_html(page)
    # Pages often repeat their title as a leading <h1>: show it once, as the page heading (keeps its anchor).
    lead = re.match(r"\s*(<h1[^>]*>.*?</h1>)", body, re.S)
    title = lead.group(1) if lead else f"<h1>{html.escape(page['title'])}</h1>"
    body = body[lead.end():] if lead else body
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(page['title'])}</title>
<style>{VIEW_CSS}</style></head><body><header>Confluence (mock)</header><main>
<div class="crumbs">{trail}</div>{title}
<div class="meta">By {html.escape(author)} · version {page['version']} · updated {page['lastModified']}</div>
{body}</main></body></html>"""


# ---- Confluence API v2 ----

@app.get("/wiki/api/v2/spaces")
def list_spaces(request: Request, limit: int = Query(25, ge=1, le=250), cursor: Optional[str] = None):
    keys = request.query_params.getlist("keys")
    spaces = [s for s in store.spaces.values() if not keys or s["key"] in keys]
    return paginate(request, [space_json(s) for s in spaces], limit, cursor)


@app.get("/wiki/api/v2/spaces/{space_id}/pages")
def list_space_pages(space_id: str, request: Request, limit: int = Query(25, ge=1, le=250),
                     cursor: Optional[str] = None):
    if space_id not in store.spaces:
        raise not_found()
    body_format = request.query_params.get("body-format")
    pages = [page_json(p, body_format) for p in store.live_pages(space_id)]
    return paginate(request, pages, limit, cursor)


@app.get("/wiki/api/v2/pages")
def list_pages(request: Request, limit: int = Query(25, ge=1, le=250), cursor: Optional[str] = None):
    space_ids = request.query_params.getlist("space-id")
    body_format = request.query_params.get("body-format")
    pages = [p for p in store.live_pages()
             if not space_ids or store.space_by_key(p["spaceKey"])["id"] in space_ids]
    return paginate(request, [page_json(p, body_format) for p in pages], limit, cursor)


@app.get("/wiki/api/v2/pages/{page_id}")
def get_page(page_id: str, request: Request):
    include_labels = request.query_params.get("include-labels") == "true"
    return page_json(store.get_page(page_id), request.query_params.get("body-format"), include_labels)


@app.get("/wiki/api/v2/pages/{page_id}/descendants")
def get_page_descendants(page_id: str, request: Request, limit: int = Query(25, ge=1, le=250),
                         depth: int = Query(5, ge=1, le=5), cursor: Optional[str] = None):
    store.get_page(page_id)
    items, frontier = [], [(page_id, 0)]
    while frontier:
        parent, level = frontier.pop(0)
        if level >= depth:
            continue
        for p in store.live_pages():
            if p["parentId"] == parent:
                items.append({"id": p["id"], "status": p["status"], "title": p["title"], "type": "page",
                              "parentId": parent, "depth": level + 1})
                frontier.append((p["id"], level + 1))
    return paginate(request, items, limit, cursor)


@app.get("/wiki/api/v2/pages/{page_id}/labels")
def get_page_labels(page_id: str, request: Request, limit: int = Query(25, ge=1, le=250),
                    cursor: Optional[str] = None):
    return paginate(request, label_objects(store.get_page(page_id)), limit, cursor)


@app.get("/wiki/api/v2/spaces/{space_id}/permissions")
def get_space_permissions(space_id: str, request: Request, limit: int = Query(25, ge=1, le=250),
                          cursor: Optional[str] = None):
    space = store.spaces.get(space_id)
    if not space:
        raise not_found()
    items = [
        {"id": f"{space_id}-{op}-{group}", "principal": {"type": "group", "id": group_id(group)},
         "operation": {"key": op, "targetType": "space"}}
        for op, rule in space["permissions"].items() for group in rule["groups"]
    ]
    return paginate(request, items, limit, cursor)


# ---- Confluence API v1 (not available in v2) ----

def restriction_block(rule: Optional[dict]) -> dict:
    users = [user_json(store.users[a]) for a in (rule or {}).get("users", []) if a in store.users]
    groups = [group_json(g) for g in (rule or {}).get("groups", [])]
    return {
        "user": {"results": users, "size": len(users)},
        "group": {"results": groups, "size": len(groups)},
    }


@app.get("/wiki/rest/api/content/{page_id}/restriction/byOperation")
def get_restrictions(page_id: str):
    page = store.get_page(page_id)
    restrictions = page["restrictions"] or {}
    return {
        op: {"operation": op, "restrictions": restriction_block(restrictions.get(op))}
        for op in ("read", "update")
    }


@app.get("/wiki/rest/api/user")
def get_user(accountId: str):
    user = store.users.get(accountId)
    if not user:
        raise not_found()
    return user_json(user)


@app.get("/wiki/rest/api/group")
def list_groups(request: Request, limit: int = Query(25, ge=1, le=250), cursor: Optional[str] = None):
    return paginate(request, [group_json(n) for n in all_group_names()], limit, cursor)


@app.get("/wiki/rest/api/group/by-id")
def get_group_by_id(id: str):
    name = next((n for n in all_group_names() if group_id(n) == id), None)
    if not name:
        raise not_found()
    return group_json(name)


@app.get("/wiki/rest/api/group/{name}/membership")
def get_group_members(name: str, request: Request, limit: int = Query(25, ge=1, le=250),
                      cursor: Optional[str] = None):
    members = [user_json(u) for u in store.users.values() if name == "all-employees" or name in u["groups"]]
    return paginate(request, members, limit, cursor)


# ---- Simulator ----

class CreatePage(BaseModel):
    title: str
    spaceKey: str
    body: str
    parentId: Optional[str] = None
    labels: List[str] = []
    authorId: Optional[str] = None


class EditPage(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    authorId: Optional[str] = None


class MovePage(BaseModel):
    spaceKey: Optional[str] = None
    parentId: Optional[str] = None


class Restrictions(BaseModel):
    groups: List[str] = []
    users: List[str] = []


class Fault(BaseModel):
    mode: Literal["429", "500", "slow"]
    count: int = 1
    path_prefix: str = "/wiki"
    delay_ms: int = 2000


def record_event(event: str, page: dict, tasks: BackgroundTasks) -> dict:
    payload = {
        "eventType": event,
        "timestamp": int(datetime.now(timezone.utc).timestamp() * 1000),
        "userAccountId": page["authorId"],
        "page": {
            "id": page["id"],
            "spaceKey": page["spaceKey"],
            "title": page["title"],
            "version": page["version"],
            "modificationDate": page["lastModified"],
        },
    }
    store.events.append(payload)
    if WEBHOOK_URL:
        tasks.add_task(deliver, payload)
    return payload


async def deliver(payload: dict) -> None:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            await client.post(WEBHOOK_URL, json=payload)
    except httpx.HTTPError as exc:
        print(f"webhook delivery failed: {exc}")


def require_user(account_id: Optional[str]) -> str:
    account_id = account_id or next(iter(store.users))
    if account_id not in store.users:
        raise HTTPException(400, detail=f"unknown user {account_id}")
    return account_id


@app.post("/sim/reset")
def sim_reset():
    store.load()
    return {"status": "reset", "pages": len(store.pages)}


@app.get("/sim/events")
def sim_events():
    return store.events


@app.post("/sim/pages", status_code=201)
def sim_create_page(data: CreatePage, tasks: BackgroundTasks):
    space = next((s for s in store.spaces.values() if s["key"] == data.spaceKey), None)
    if not space:
        raise HTTPException(400, detail=f"unknown space {data.spaceKey}")
    if data.parentId and data.parentId not in store.pages:
        raise HTTPException(400, detail=f"unknown parent {data.parentId}")
    page_id = str(store.next_id)
    store.next_id += 1
    stamp = now_iso()
    page = {
        "id": page_id, "title": data.title, "spaceKey": data.spaceKey, "parentId": data.parentId,
        "status": "current", "version": 1, "authorId": require_user(data.authorId),
        "createdAt": stamp, "lastModified": stamp, "labels": data.labels,
        "restrictions": None, "body": data.body,
    }
    store.pages[page_id] = page
    record_event("page_created", page, tasks)
    return page_json(page, "storage")


@app.post("/sim/pages/{page_id}/edit")
def sim_edit_page(page_id: str, data: EditPage, tasks: BackgroundTasks):
    page = store.get_page(page_id)
    if data.title is not None:
        page["title"] = data.title
    if data.body is not None:
        page["body"] = data.body
    page["authorId"] = require_user(data.authorId or page["authorId"])
    page["version"] += 1
    page["lastModified"] = now_iso()
    record_event("page_updated", page, tasks)
    return page_json(page)


@app.post("/sim/pages/{page_id}/delete")
def sim_delete_page(page_id: str, tasks: BackgroundTasks):
    page = store.get_page(page_id)
    page["status"] = "deleted"
    page["lastModified"] = now_iso()
    record_event("page_removed", page, tasks)
    return {"id": page_id, "status": "deleted"}


@app.post("/sim/pages/{page_id}/move")
def sim_move_page(page_id: str, data: MovePage, tasks: BackgroundTasks):
    """Moves a page (and, like Confluence, its whole subtree) under a new parent and/or to another space.
    Fires one page_moved event, for the moved page only."""
    page = store.get_page(page_id)
    space_key = data.spaceKey or page["spaceKey"]
    if not any(s["key"] == space_key for s in store.spaces.values()):
        raise HTTPException(400, detail=f"unknown space {space_key}")
    if data.parentId:
        parent = store.get_page(data.parentId)
        if parent["spaceKey"] != space_key:
            raise HTTPException(400, detail="parent is in another space")
        node = parent
        while node:
            if node["id"] == page_id:
                raise HTTPException(400, detail="cannot move a page under itself")
            node = store.pages.get(node["parentId"]) if node["parentId"] else None
    page["parentId"] = data.parentId
    subtree, frontier = [page], [page_id]
    while frontier:
        children = [p for p in store.pages.values() if p["parentId"] in frontier]
        subtree += children
        frontier = [p["id"] for p in children]
    for p in subtree:
        p["spaceKey"] = space_key
    page["lastModified"] = now_iso()
    record_event("page_moved", page, tasks)
    return page_json(page)


@app.post("/sim/pages/{page_id}/restrictions")
def sim_set_restrictions(page_id: str, data: Restrictions, tasks: BackgroundTasks):
    page = store.get_page(page_id)
    unknown = [a for a in data.users if a not in store.users]
    if unknown:
        raise HTTPException(400, detail=f"unknown users {unknown}")
    page["restrictions"] = {"read": {"users": data.users, "groups": data.groups}} if data.users or data.groups else None
    page["lastModified"] = now_iso()
    record_event("page_restrictions_updated", page, tasks)
    return {"id": page_id, "restrictions": page["restrictions"]}


@app.get("/sim/faults")
def sim_list_faults():
    return store.faults


@app.post("/sim/faults", status_code=201)
def sim_add_fault(fault: Fault):
    entry = {"mode": fault.mode, "remaining": fault.count, "path_prefix": fault.path_prefix,
             "delay_ms": fault.delay_ms}
    store.faults.append(entry)
    return entry


@app.delete("/sim/faults")
def sim_clear_faults():
    store.faults.clear()
    return {"status": "cleared"}
