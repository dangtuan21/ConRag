from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import httpx

from app.config import Settings
from app.confluence.client import ConfluenceClient
from app.generation.answerer import Answerer
from app.index.factory import make_store
from app.index.store import IndexStore
from app.ingestion.pipeline import IngestionPipeline
from app.ingestion.sync import JobRunner
from app.providers.factory import make_embedder, make_llm, make_reranker
from app.registry import Registry
from app.retrieval.retriever import Retriever


@dataclass
class Services:
    settings: Settings
    registry: Registry
    client: ConfluenceClient
    store: IndexStore
    pipeline: IngestionPipeline
    retriever: Retriever
    answerer: Answerer
    runner: JobRunner


def build_services(settings: Settings, http: Optional[httpx.Client] = None,
                   store: Optional[IndexStore] = None) -> Services:
    registry = Registry.load(settings.registry_path)
    client = ConfluenceClient(settings.confluence_base_url, settings.confluence_auth,
                              settings.confluence_user, settings.confluence_token, http=http)
    embedder = make_embedder(settings)
    store = store or make_store(settings)
    store.ensure_index(embedder.dimension)
    pipeline = IngestionPipeline(client, registry, embedder, store, settings)
    retriever = Retriever(embedder, store, make_reranker(settings), settings)
    return Services(
        settings=settings, registry=registry, client=client, store=store, pipeline=pipeline,
        retriever=retriever, answerer=Answerer(retriever, make_llm(settings)),
        runner=JobRunner(pipeline, settings.reconcile_interval_hours),
    )
