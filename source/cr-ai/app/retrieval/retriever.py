from __future__ import annotations

from typing import Optional

from app.config import Settings
from app.index.store import IndexStore, rrf
from app.models import Hit, SearchFilter, UserContext
from app.providers.embedder import Embedder
from app.providers.reranker import Reranker

OPEN_GROUP = "all-employees"


class Retriever:
    """Hybrid search (dense + BM25, reciprocal rank fusion), rerank, score threshold (FR-RET-2, 3, 4, 6)."""

    def __init__(self, embedder: Embedder, store: IndexStore, reranker: Reranker, settings: Settings):
        self.embedder = embedder
        self.store = store
        self.reranker = reranker
        self.settings = settings

    @staticmethod
    def build_filter(project_id: Optional[str], user: Optional[UserContext]) -> SearchFilter:
        """Callers without a user only see pages open to every employee."""
        user = user or UserContext()
        return SearchFilter(acl_groups=[OPEN_GROUP, *user.groups], acl_user=user.id,
                            project_ids=[project_id] if project_id else None)

    def retrieve(self, question: str, project_id: Optional[str] = None,
                 user: Optional[UserContext] = None, trace: Optional[dict] = None) -> list[Hit]:
        """`trace`, when given, receives the page ids of the fused candidates (before rerank)."""
        filt = self.build_filter(project_id, user)
        k = self.settings.retrieve_top_k
        dense = self.store.vector_search(self.embedder.embed_query(question), k, filt)
        sparse = self.store.keyword_search(question, k, filt)
        fused = rrf([dense, sparse], limit=k)
        if trace is not None:
            trace["candidates"] = [h.chunk.page_id for h in fused]
        ranked = self.reranker.rerank(question, fused, self.settings.rerank_top_n)
        return [h for h in ranked if h.score >= self.settings.rerank_min_score]
