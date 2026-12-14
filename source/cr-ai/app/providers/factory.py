from __future__ import annotations

from app.config import Settings
from app.providers.embedder import BedrockTitanEmbedder, Embedder, HashEmbedder
from app.providers.llm import LLM, BedrockClaudeLLM, ExtractiveLLM, OpenRouterLLM
from app.providers.reranker import BedrockCohereReranker, LexicalReranker, NoopReranker, Reranker


def make_embedder(s: Settings) -> Embedder:
    if s.embedder == "bedrock":
        return BedrockTitanEmbedder(s.titan_model_id, s.aws_region)
    if s.embedder == "hash":
        return HashEmbedder()
    raise ValueError(f"unknown EMBEDDER {s.embedder!r}")


def make_reranker(s: Settings) -> Reranker:
    if s.reranker == "bedrock":
        return BedrockCohereReranker(s.rerank_model_id, s.aws_region)
    if s.reranker == "lexical":
        return LexicalReranker()
    if s.reranker == "none":
        return NoopReranker()
    raise ValueError(f"unknown RERANKER {s.reranker!r}")


def make_llm(s: Settings) -> LLM:
    if s.llm == "bedrock":
        return BedrockClaudeLLM(s.llm_model_id, s.aws_region)
    if s.llm == "openrouter":
        if not s.openrouter_api_key:
            raise ValueError("LLM=openrouter needs the OPENROUTER_API_KEY environment variable")
        return OpenRouterLLM(s.openrouter_api_key, s.openrouter_model)
    if s.llm == "extractive":
        return ExtractiveLLM()
    raise ValueError(f"unknown LLM {s.llm!r}")
