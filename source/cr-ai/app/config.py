from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    confluence_base_url: str = "http://localhost:8090"
    confluence_auth: str = "bearer"  # "bearer" or "basic"
    confluence_user: str = ""
    confluence_token: str = "mock-token"
    registry_path: Path = ROOT / "registry.yaml"

    embedder: str = "hash"  # "hash" (local) or "bedrock"
    reranker: str = "lexical"  # "lexical" (local), "bedrock" or "none"
    llm: str = "extractive"  # "extractive" (local), "openrouter" or "bedrock"
    store: str = "memory"  # "memory" or "opensearch"

    openrouter_api_key: str = field(default="", repr=False)
    openrouter_model: str = "nvidia/nemotron-3-ultra-550b-a55b:free"

    opensearch_url: str = "http://localhost:9200"
    opensearch_index: str = "conrag-chunks"
    aws_region: str = "us-east-1"
    titan_model_id: str = "amazon.titan-embed-text-v2:0"
    rerank_model_id: str = "cohere.rerank-v3-5:0"
    llm_model_id: str = "us.anthropic.claude-sonnet-5-5"

    chunk_min_tokens: int = 300
    chunk_max_tokens: int = 800
    chunk_overlap_tokens: int = 80
    retrieve_top_k: int = 50
    rerank_top_n: int = 6
    rerank_min_score: float = 0.1

    reconcile_interval_hours: float = 24.0
    crawl_on_start: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        return cls(
            confluence_base_url=_env("CONFLUENCE_BASE_URL", d.confluence_base_url),
            confluence_auth=_env("CONFLUENCE_AUTH", d.confluence_auth),
            confluence_user=_env("CONFLUENCE_USER", d.confluence_user),
            confluence_token=_env("CONFLUENCE_TOKEN", d.confluence_token),
            registry_path=Path(_env("REGISTRY_PATH", str(d.registry_path))),
            embedder=_env("EMBEDDER", d.embedder),
            reranker=_env("RERANKER", d.reranker),
            llm=_env("LLM", "openrouter" if os.environ.get("OPENROUTER_API_KEY") else d.llm),
            store=_env("STORE", d.store),
            openrouter_api_key=_env("OPENROUTER_API_KEY", d.openrouter_api_key),
            openrouter_model=_env("OPENROUTER_MODEL", d.openrouter_model),
            opensearch_url=_env("OPENSEARCH_URL", d.opensearch_url),
            opensearch_index=_env("OPENSEARCH_INDEX", d.opensearch_index),
            aws_region=_env("AWS_REGION", d.aws_region),
            titan_model_id=_env("TITAN_MODEL_ID", d.titan_model_id),
            rerank_model_id=_env("RERANK_MODEL_ID", d.rerank_model_id),
            llm_model_id=_env("LLM_MODEL_ID", d.llm_model_id),
            chunk_min_tokens=int(_env("CHUNK_MIN_TOKENS", str(d.chunk_min_tokens))),
            chunk_max_tokens=int(_env("CHUNK_MAX_TOKENS", str(d.chunk_max_tokens))),
            chunk_overlap_tokens=int(_env("CHUNK_OVERLAP_TOKENS", str(d.chunk_overlap_tokens))),
            retrieve_top_k=int(_env("RETRIEVE_TOP_K", str(d.retrieve_top_k))),
            rerank_top_n=int(_env("RERANK_TOP_N", str(d.rerank_top_n))),
            rerank_min_score=float(_env("RERANK_MIN_SCORE", str(d.rerank_min_score))),
            reconcile_interval_hours=float(_env("RECONCILE_INTERVAL_HOURS", str(d.reconcile_interval_hours))),
            crawl_on_start=_env("CRAWL_ON_START", "false").lower() == "true",
        )
