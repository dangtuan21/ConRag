"""cr-backend: login, and a thin proxy from the web chat to cr-ai.

The browser never calls cr-ai directly. The backend decides who the user is (allow-list +
session cookie) and passes their Confluence account id and groups to cr-ai, which applies
the project and ACL filters inside the search query.

Later steps plug in here: chat history, feedback (FR-UI-3) and the Question Queue (FR-QQ),
which picks up answers whose `citations` event has `found: false`.
"""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import COOKIE_NAME, AllowList, User, make_token, read_token
from app.config import Settings

log = logging.getLogger("cr-backend")


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = ""


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    project_id: Optional[str] = None


def sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def create_app(settings: Optional[Settings] = None,
               transport: Optional[httpx.AsyncBaseTransport] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    allow_list = AllowList.load(settings.users_file)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # No read timeout: an answer streams for as long as the LLM takes.
        app.state.cr_ai = httpx.AsyncClient(base_url=settings.cr_ai_url, transport=transport,
                                            timeout=httpx.Timeout(10.0, read=None))
        log.info("cr-backend: %d allow-listed users, cr-ai at %s", len(allow_list), settings.cr_ai_url)
        yield
        await app.state.cr_ai.aclose()

    app = FastAPI(title="ConRAG backend", lifespan=lifespan)

    def current_user(request: Request) -> User:
        email = read_token(settings.session_secret, request.cookies.get(COOKIE_NAME, ""))
        user = allow_list.get(email) if email else None
        if not user:  # also signs out anyone removed from the allow-list
            raise HTTPException(401, detail="Not signed in")
        return user

    # ---- auth ----

    @app.post("/api/auth/login")
    def login(body: LoginRequest, response: Response):
        user = allow_list.get(body.email)
        if not user or (settings.demo_password and body.password != settings.demo_password):
            raise HTTPException(401, detail="This email is not on the ConRAG pilot allow-list, "
                                            "or the password is wrong.")
        token = make_token(settings.session_secret, user.email, settings.session_hours)
        response.set_cookie(COOKIE_NAME, token, max_age=int(settings.session_hours * 3600),
                            httponly=True, samesite="lax", secure=settings.cookie_secure)
        return user.public()

    @app.post("/api/auth/logout")
    def logout(response: Response):
        response.delete_cookie(COOKIE_NAME)
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(user: User = Depends(current_user)):
        return user.public()

    @app.get("/api/config")
    def config():
        return {"password_required": bool(settings.demo_password)}

    # ---- chat ----

    @app.get("/api/health")
    async def health():
        try:
            resp = await app.state.cr_ai.get("/health")
            resp.raise_for_status()
            return {"status": "ok", "cr_ai": resp.json()}
        except httpx.HTTPError as exc:
            return {"status": "degraded", "cr_ai": f"unreachable: {exc.__class__.__name__}"}

    @app.get("/api/projects")
    async def projects(user: User = Depends(current_user)):
        try:
            resp = await app.state.cr_ai.get("/projects")
            resp.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(502, detail="The ConRAG AI service is not reachable.")
        return resp.json()

    async def relay(body: AskRequest, user: User) -> AsyncIterator[str]:
        payload = {"question": body.question, "project_id": body.project_id or None,
                   "user": user.for_cr_ai(), "stream": True}
        try:
            async with app.state.cr_ai.stream("POST", "/ask", json=payload) as resp:
                if resp.status_code != 200:
                    await resp.aread()
                    yield sse({"type": "error", "message": f"AI service error ({resp.status_code})."})
                    return
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:].strip())
                    if event.get("type") == "citations":
                        for c in event.get("citations", []):
                            c["url"] = settings.rewrite_url(c.get("url", ""))
                    yield sse(event)
        except httpx.HTTPError as exc:
            log.warning("cr-ai stream failed: %r", exc)
            yield sse({"type": "error", "message": "The ConRAG AI service is not reachable."})

    @app.post("/api/ask")
    async def ask(body: AskRequest, user: User = Depends(current_user)):
        log.info("ask user=%s project=%s", user.email, body.project_id or "all")
        return StreamingResponse(relay(body, user), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---- built web chat (cr-frontend/dist), if present ----

    dist = settings.frontend_dist
    if (dist / "index.html").is_file():
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            file = (dist / path).resolve()
            if path and file.is_file() and file.is_relative_to(dist.resolve()):
                return FileResponse(file)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
