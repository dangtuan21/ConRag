from __future__ import annotations

import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from app.textutil import content_tokens


class Embedder(Protocol):
    model_id: str
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashEmbedder:
    """Deterministic local embedder using hashed unigrams and bigrams.

    Captures lexical overlap only, not meaning. For development and tests without cloud access.
    """

    model_id = "local-hash-v1"

    def __init__(self, dimension: int = 512):
        self.dimension = dimension

    def _embed(self, text: str) -> list[float]:
        tokens = content_tokens(text)
        features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        vec = [0.0] * self.dimension
        for feature in features:
            h = int.from_bytes(hashlib.md5(feature.encode()).digest()[:8], "big")
            vec[h % self.dimension] += 1.0 if (h >> 63) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class BedrockTitanEmbedder:
    """Amazon Titan Text Embeddings V2 on Bedrock (1024 dims, normalized). Needs `boto3` and AWS credentials."""

    dimension = 1024

    def __init__(self, model_id: str = "amazon.titan-embed-text-v2:0", region: str = "us-east-1",
                 client=None, workers: int = 8):
        if client is None:
            import boto3
            client = boto3.client("bedrock-runtime", region_name=region)
        self.client = client
        self.model_id = model_id
        self.workers = workers

    def embed_query(self, text: str) -> list[float]:
        body = json.dumps({"inputText": text, "dimensions": self.dimension, "normalize": True})
        resp = self.client.invoke_model(modelId=self.model_id, body=body,
                                        accept="application/json", contentType="application/json")
        return json.loads(resp["body"].read())["embedding"]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        # Titan accepts one input per call, so batch with a small thread pool.
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            return list(pool.map(self.embed_query, texts))
