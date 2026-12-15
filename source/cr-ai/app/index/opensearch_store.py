from __future__ import annotations

from typing import Optional

from app.models import Hit, IndexedChunk, SearchFilter

KEYWORD_FIELDS = ["title^2", "header^2", "text"]


def filter_clause(filt: SearchFilter) -> list[dict]:
    """Project scope and ACL, applied inside the query (FR-RET-3)."""
    clauses: list[dict] = []
    if filt.project_ids:
        clauses.append({"terms": {"project_id": filt.project_ids}})
    acl: list[dict] = [{"terms": {"acl_groups": filt.acl_groups}}]
    if filt.acl_user:
        acl.append({"term": {"acl_users": filt.acl_user}})
    clauses.append({"bool": {"should": acl, "minimum_should_match": 1}})
    return clauses


def knn_body(vector: list[float], k: int, filt: SearchFilter) -> dict:
    return {
        "size": k,
        "_source": {"excludes": ["embedding"]},
        "query": {"knn": {"embedding": {"vector": vector, "k": k,
                                        "filter": {"bool": {"filter": filter_clause(filt)}}}}},
    }


def keyword_body(query: str, k: int, filt: SearchFilter) -> dict:
    return {
        "size": k,
        "_source": {"excludes": ["embedding"]},
        "query": {"bool": {"must": [{"multi_match": {"query": query, "fields": KEYWORD_FIELDS}}],
                           "filter": filter_clause(filt)}},
    }


def index_mapping(dimension: int) -> dict:
    keyword = {"type": "keyword"}
    return {
        "settings": {"index": {"knn": True}},
        "mappings": {"properties": {
            "chunk_id": keyword, "page_id": keyword, "space_key": keyword, "project_id": keyword,
            "team_id": keyword, "labels": keyword, "acl_groups": keyword, "acl_users": keyword,
            "ancestor_ids": keyword,
            "content_hash": keyword, "meta_hash": keyword, "embedding_model": keyword,
            "title": {"type": "text"}, "header": {"type": "text"}, "text": {"type": "text"},
            "embedding": {"type": "knn_vector", "dimension": dimension,
                          "method": {"name": "hnsw", "space_type": "cosinesimil", "engine": "lucene"}},
        }},
    }


class OpenSearchStore:
    """One index holding vectors and text: kNN for dense search, BM25 for keywords. Needs `opensearch-py`."""

    def __init__(self, url: str, index: str, client=None):
        if client is None:
            from opensearchpy import OpenSearch
            client = OpenSearch(hosts=[url], use_ssl=url.startswith("https"), verify_certs=False)
        self.client = client
        self.index = index

    def ensure_index(self, dimension: int) -> None:
        if not self.client.indices.exists(index=self.index):
            self.client.indices.create(index=self.index, body=index_mapping(dimension))
        else:  # indexes created before ancestor_ids existed: add the field so term queries match exactly
            self.client.indices.put_mapping(index=self.index, body={"properties": {"ancestor_ids": {"type": "keyword"}}})

    def upsert(self, chunks: list[IndexedChunk]) -> None:
        if not chunks:
            return
        actions: list[dict] = []
        for c in chunks:
            actions.append({"index": {"_index": self.index, "_id": c.chunk_id}})
            actions.append(c.to_doc())
        self.client.bulk(body=actions, refresh=True)

    def delete_chunks(self, chunk_ids: list[str]) -> None:
        if chunk_ids:
            self.client.bulk(body=[{"delete": {"_index": self.index, "_id": cid}} for cid in chunk_ids],
                             refresh=True)

    def delete_page(self, page_id: str) -> int:
        resp = self.client.delete_by_query(index=self.index, body={"query": {"term": {"page_id": page_id}}},
                                           refresh=True)
        return resp.get("deleted", 0)

    def get_page_chunks(self, page_id: str) -> list[IndexedChunk]:
        resp = self.client.search(index=self.index, body={"size": 1000, "query": {"term": {"page_id": page_id}}})
        return [IndexedChunk.from_doc(h["_source"]) for h in resp["hits"]["hits"]]

    def list_page_ids(self, space_key: str) -> set[str]:
        body = {"size": 0, "query": {"term": {"space_key": space_key}},
                "aggs": {"pages": {"terms": {"field": "page_id", "size": 100000}}}}
        resp = self.client.search(index=self.index, body=body)
        return {b["key"] for b in resp["aggregations"]["pages"]["buckets"]}

    def list_descendant_ids(self, page_id: str) -> set[str]:
        body = {"size": 0, "query": {"term": {"ancestor_ids": page_id}},
                "aggs": {"pages": {"terms": {"field": "page_id", "size": 100000}}}}
        resp = self.client.search(index=self.index, body=body)
        return {b["key"] for b in resp["aggregations"]["pages"]["buckets"]}

    def count(self) -> int:
        return self.client.count(index=self.index)["count"]

    def _hits(self, body: dict) -> list[Hit]:
        resp = self.client.search(index=self.index, body=body)
        return [Hit(IndexedChunk.from_doc(h["_source"]), h["_score"]) for h in resp["hits"]["hits"]]

    def vector_search(self, vector: list[float], k: int, filt: SearchFilter) -> list[Hit]:
        return self._hits(knn_body(vector, k, filt))

    def keyword_search(self, query: str, k: int, filt: SearchFilter) -> list[Hit]:
        return self._hits(keyword_body(query, k, filt))
