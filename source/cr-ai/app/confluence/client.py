from __future__ import annotations

import time
from typing import Callable, Iterator, Optional

import httpx

RETRY_STATUS = {429, 500, 502, 503, 504}


class ConfluenceError(Exception):
    pass


class NotFound(ConfluenceError):
    pass


class ConfluenceClient:
    """Reads Confluence Cloud (REST API v2, plus v1 for restrictions and users)."""

    def __init__(self, base_url: str, auth: str = "bearer", user: str = "", token: str = "",
                 http: Optional[httpx.Client] = None, max_retries: int = 4,
                 sleep: Callable[[float], None] = time.sleep):
        self.base_url = base_url.rstrip("/")
        self.http = http or httpx.Client(base_url=self.base_url, timeout=30)
        self.max_retries = max_retries
        self._sleep = sleep
        if auth == "basic":
            self._auth = httpx.BasicAuth(user, token)
            self._headers: dict = {}
        else:
            self._auth = None
            self._headers = {"Authorization": f"Bearer {token}"}
        self._web_base: Optional[str] = None
        self._user_names: dict[str, str] = {}

    def _get(self, path: str, params=None) -> dict:
        for attempt in range(self.max_retries + 1):
            resp = self.http.get(path, params=params, headers=self._headers, auth=self._auth)
            if resp.status_code in RETRY_STATUS and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After")
                self._sleep(float(retry_after) if retry_after else 0.5 * 2 ** attempt)
                continue
            if resp.status_code == 404:
                raise NotFound(path)
            if resp.status_code >= 400:
                raise ConfluenceError(f"{resp.status_code} for {path}")
            return resp.json()
        raise ConfluenceError(f"retries exhausted for {path}")

    def _paginate(self, path: str, params=None) -> Iterator[dict]:
        data = self._get(path, params)
        while True:
            base = data.get("_links", {}).get("base")
            if base:
                self._web_base = base
            yield from data["results"]
            next_path = data.get("_links", {}).get("next")
            if not next_path:
                return
            data = self._get(next_path)

    @property
    def web_base(self) -> str:
        """Public base URL used for citation links, e.g. https://site.atlassian.net/wiki."""
        if self._web_base is None:
            for _ in self._paginate("/wiki/api/v2/spaces", {"limit": 1}):
                break
        return self._web_base or f"{self.base_url}/wiki"

    def list_spaces(self, keys: Optional[list[str]] = None) -> list[dict]:
        params: list[tuple] = [("limit", 250)] + [("keys", k) for k in keys or []]
        return list(self._paginate("/wiki/api/v2/spaces", params))

    def iter_pages(self, space_id: str) -> Iterator[dict]:
        yield from self._paginate(f"/wiki/api/v2/spaces/{space_id}/pages", {"limit": 100})

    def get_page(self, page_id: str, body: bool = True, labels: bool = True) -> dict:
        params = {}
        if body:
            params["body-format"] = "storage"
        if labels:
            params["include-labels"] = "true"
        return self._get(f"/wiki/api/v2/pages/{page_id}", params)

    def get_space_read_acl(self, space_id: str) -> dict:
        groups, users = [], []
        for perm in self._paginate(f"/wiki/api/v2/spaces/{space_id}/permissions", {"limit": 250}):
            if perm["operation"]["key"] != "read":
                continue
            principal = perm["principal"]
            (groups if principal["type"] == "group" else users).append(principal["id"])
        return {"groups": groups, "users": users}

    def get_page_read_restrictions(self, page_id: str) -> dict:
        data = self._get(f"/wiki/rest/api/content/{page_id}/restriction/byOperation")
        block = data.get("read", {}).get("restrictions", {})
        return {
            "groups": [g["name"] for g in block.get("group", {}).get("results", [])],
            "users": [u["accountId"] for u in block.get("user", {}).get("results", [])],
        }

    def get_user_name(self, account_id: str) -> str:
        if account_id not in self._user_names:
            try:
                user = self._get("/wiki/rest/api/user", {"accountId": account_id})
                self._user_names[account_id] = user.get("displayName") or account_id
            except NotFound:
                self._user_names[account_id] = account_id
        return self._user_names[account_id]
