from __future__ import annotations

from app.config import Settings
from app.index.store import InMemoryStore, IndexStore


def make_store(s: Settings) -> IndexStore:
    if s.store == "opensearch":
        from app.index.opensearch_store import OpenSearchStore
        return OpenSearchStore(s.opensearch_url, s.opensearch_index)
    if s.store == "memory":
        return InMemoryStore()
    raise ValueError(f"unknown STORE {s.store!r}")
