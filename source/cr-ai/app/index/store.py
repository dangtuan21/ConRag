from __future__ import annotations

import math
import threading
from collections import Counter
from typing import Optional, Protocol

from app.models import Hit, IndexedChunk, SearchFilter
from app.textutil import content_tokens


class IndexStore(Protocol):
    def ensure_index(self, dimension: int) -> None: ...

    def upsert(self, chunks: list[IndexedChunk]) -> None: ...

    def delete_chunks(self, chunk_ids: list[str]) -> None: ...

    def delete_page(self, page_id: str) -> int: ...

    def get_page_chunks(self, page_id: str) -> list[IndexedChunk]: ...

    def list_page_ids(self, space_key: str) -> set[str]: ...

    def list_descendant_ids(self, page_id: str) -> set[str]: ...

    def count(self) -> int: ...

    def vector_search(self, vector: list[float], k: int, filt: SearchFilter) -> list[Hit]: ...

    def keyword_search(self, query: str, k: int, filt: SearchFilter) -> list[Hit]: ...


class InMemoryStore:
    """Dict-backed store with cosine vector search and BM25 keyword search. Used for tests and local runs."""

    K1 = 1.5
    B = 0.75

    def __init__(self) -> None:
        self._chunks: dict[str, IndexedChunk] = {}
        self._tokens: dict[str, list[str]] = {}
        self._lock = threading.RLock()

    def ensure_index(self, dimension: int) -> None:
        pass

    def upsert(self, chunks: list[IndexedChunk]) -> None:
        with self._lock:
            for c in chunks:
                self._chunks[c.chunk_id] = c
                self._tokens[c.chunk_id] = content_tokens(f"{c.title} {c.header} {c.text}")

    def delete_chunks(self, chunk_ids: list[str]) -> None:
        with self._lock:
            for cid in chunk_ids:
                self._chunks.pop(cid, None)
                self._tokens.pop(cid, None)

    def delete_page(self, page_id: str) -> int:
        with self._lock:
            ids = [c.chunk_id for c in self._chunks.values() if c.page_id == page_id]
            self.delete_chunks(ids)
            return len(ids)

    def get_page_chunks(self, page_id: str) -> list[IndexedChunk]:
        with self._lock:
            return [c for c in self._chunks.values() if c.page_id == page_id]

    def list_page_ids(self, space_key: str) -> set[str]:
        with self._lock:
            return {c.page_id for c in self._chunks.values() if c.space_key == space_key}

    def list_descendant_ids(self, page_id: str) -> set[str]:
        with self._lock:
            return {c.page_id for c in self._chunks.values() if page_id in c.ancestor_ids}

    def count(self) -> int:
        return len(self._chunks)

    def _visible(self, filt: SearchFilter) -> list[IndexedChunk]:
        return [c for c in self._chunks.values() if filt.allows(c)]

    def vector_search(self, vector: list[float], k: int, filt: SearchFilter) -> list[Hit]:
        with self._lock:
            scored = [Hit(c, sum(a * b for a, b in zip(vector, c.embedding)))
                      for c in self._visible(filt) if c.embedding]
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:k]

    def keyword_search(self, query: str, k: int, filt: SearchFilter) -> list[Hit]:
        terms = content_tokens(query)
        with self._lock:
            docs = [(c, self._tokens[c.chunk_id]) for c in self._visible(filt)]
        if not terms or not docs:
            return []
        avg_len = sum(len(t) for _, t in docs) / len(docs) or 1.0
        doc_freq: Counter = Counter()
        for _, tokens in docs:
            doc_freq.update(set(tokens))
        hits = []
        for chunk, tokens in docs:
            tf = Counter(tokens)
            score = 0.0
            for term in set(terms):
                if tf[term]:
                    idf = math.log(1 + (len(docs) - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
                    norm = tf[term] * (self.K1 + 1) / (tf[term] + self.K1 * (1 - self.B + self.B * len(tokens) / avg_len))
                    score += idf * norm
            if score > 0:
                hits.append(Hit(chunk, score))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]


def rrf(rankings: list[list[Hit]], limit: int, k: int = 60) -> list[Hit]:
    """Reciprocal rank fusion of several ranked hit lists."""
    scores: dict[str, float] = {}
    chunks: dict[str, IndexedChunk] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, 1):
            scores[hit.chunk.chunk_id] = scores.get(hit.chunk.chunk_id, 0.0) + 1.0 / (k + rank)
            chunks[hit.chunk.chunk_id] = hit.chunk
    ordered = sorted(scores, key=scores.get, reverse=True)[:limit]
    return [Hit(chunks[cid], scores[cid]) for cid in ordered]
