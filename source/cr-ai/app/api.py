from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import Settings
from app.ingestion.sync import job_from_event
from app.models import UserContext
from app.providers.llm import LLMError
from app.services import Services, build_services


class User(BaseModel):
    id: Optional[str] = None
    groups: list[str] = Field(default_factory=list)


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    project_id: Optional[str] = None
    user: Optional[User] = None
    stream: bool = True
    debug: bool = False  # adds a `debug` event / field (retrieved chunks, token usage) for eval


def sse(event: dict) -> str:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def guarded(events):
    """Turns a failing model call into an `error` event instead of a dropped connection."""
    try:
        yield from events
    except LLMError as exc:
        yield {"type": "error", "message": str(exc)}


def create_app(services: Optional[Services] = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc = services or build_services(Settings.from_env())
        app.state.services = svc
        svc.runner.start()
        if svc.settings.crawl_on_start:
            svc.runner.submit({"type": "crawl"})
        yield
        svc.runner.stop()

    app = FastAPI(title="ConRAG AI service", lifespan=lifespan)

    def svc() -> Services:
        return app.state.services

    @app.get("/health")
    def health():
        return {"status": "ok", "chunks": svc().store.count()}

    @app.get("/info")
    def info():
        """Non-secret pipeline settings, so eval reports can record what was measured."""
        s = svc().settings
        model = {"openrouter": s.openrouter_model, "bedrock": s.llm_model_id}.get(s.llm, s.llm)
        return {"embedder": s.embedder, "embedding_model": s.titan_model_id if s.embedder == "bedrock" else s.embedder,
                "store": s.store, "reranker": s.reranker,
                "rerank_model": s.rerank_model_id if s.reranker == "bedrock" else s.reranker,
                "llm": s.llm, "llm_model": model, "retrieve_top_k": s.retrieve_top_k,
                "rerank_top_n": s.rerank_top_n, "rerank_min_score": s.rerank_min_score,
                "chunk_tokens": [s.chunk_min_tokens, s.chunk_max_tokens, s.chunk_overlap_tokens],
                "chunks": svc().store.count()}

    @app.get("/projects")
    def projects():
        return svc().registry.projects()

    @app.post("/ask")
    def ask(req: AskRequest):
        user = UserContext(req.user.id, req.user.groups) if req.user else None
        events = guarded(svc().answerer.ask(req.question, req.project_id, user, debug=req.debug))
        if req.stream:
            return StreamingResponse((sse(e) for e in events), media_type="text/event-stream")
        answer, final, debug = [], {}, None
        for event in events:
            if event["type"] == "token":
                answer.append(event["text"])
            elif event["type"] == "citations":
                final = event
            elif event["type"] == "debug":
                debug = event
            elif event["type"] == "error":
                raise HTTPException(502, detail=event["message"])
        body = {"answer": "".join(answer).strip(), "found": final["found"], "citations": final["citations"]}
        if debug is not None:
            body["debug"] = {k: v for k, v in debug.items() if k != "type"}
        return body

    @app.post("/ingest/events", status_code=202)
    def ingest_event(payload: dict = Body(...)):
        job = job_from_event(payload)
        if not job:
            return {"ignored": True}
        svc().runner.submit(job)
        return {"queued": job}

    @app.post("/ingest/crawl")
    def ingest_crawl(sync: bool = False):
        job = {"type": "crawl"}
        if sync:
            return svc().runner.run_job(job)
        svc().runner.submit(job)
        return {"queued": job}

    @app.get("/ingest/status")
    def ingest_status():
        runner = svc().runner
        return {"queue_size": runner.queue.qsize(), "chunks": svc().store.count(),
                "recent": list(runner.results)}

    return app
