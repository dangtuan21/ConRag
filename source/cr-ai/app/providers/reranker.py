from __future__ import annotations

import json
import math
from typing import Protocol

from app.models import Hit
from app.textutil import content_tokens


class Reranker(Protocol):
    def rerank(self, query: str, hits: list[Hit], top_n: int) -> list[Hit]: ...


def _document_text(hit: Hit) -> str:
    return f"{hit.chunk.header}\n{hit.chunk.text}"


class NoopReranker:
    """Keeps the fused order and score."""

    def rerank(self, query: str, hits: list[Hit], top_n: int) -> list[Hit]:
        return hits[:top_n]


class LexicalReranker:
    """Local stand-in: scores the share of query-term weight found in the chunk (0..1).

    Terms are weighted by how rare they are among the candidates, so a word that appears in
    nearly every chunk (like "project") counts for little and an unknown name counts for a lot.
    """

    def rerank(self, query: str, hits: list[Hit], top_n: int) -> list[Hit]:
        terms = set(content_tokens(query))
        if not terms or not hits:
            return []
        docs = [set(content_tokens(_document_text(h))) for h in hits]
        weight = {t: max(0.0, math.log((len(docs) + 1) / (sum(t in d for d in docs) + 0.5))) for t in terms}
        total = sum(weight.values()) or 1.0
        scored = [(sum(weight[t] for t in terms & doc) / total, -position, hit)
                  for position, (doc, hit) in enumerate(zip(docs, hits))]
        scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
        return [Hit(h.chunk, score) for score, _, h in scored[:top_n]]


class BedrockCohereReranker:
    """Cohere Rerank on Bedrock. Needs `boto3` and AWS credentials; model access varies by region."""

    def __init__(self, model_id: str = "cohere.rerank-v3-5:0", region: str = "us-east-1", client=None):
        if client is None:
            import boto3
            client = boto3.client("bedrock-runtime", region_name=region)
        self.client = client
        self.model_id = model_id

    def rerank(self, query: str, hits: list[Hit], top_n: int) -> list[Hit]:
        if not hits:
            return []
        body = json.dumps({"api_version": 2, "query": query, "top_n": min(top_n, len(hits)),
                           "documents": [_document_text(h) for h in hits]})
        resp = self.client.invoke_model(modelId=self.model_id, body=body,
                                        accept="application/json", contentType="application/json")
        results = json.loads(resp["body"].read())["results"]
        return [Hit(hits[r["index"]].chunk, r["relevance_score"]) for r in results]
