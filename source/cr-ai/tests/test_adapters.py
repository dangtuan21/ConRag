import json

import httpx
import pytest

from app.index.opensearch_store import filter_clause, keyword_body, knn_body
from app.models import Hit, IndexedChunk, SearchFilter
from app.providers.embedder import BedrockTitanEmbedder, HashEmbedder
from app.providers.llm import BedrockClaudeLLM, LLMError, OpenRouterLLM
from app.providers.reranker import BedrockCohereReranker


class Body:
    def __init__(self, data):
        self._data = json.dumps(data).encode()

    def read(self):
        return self._data


class FakeBedrock:
    def __init__(self, response=None, stream=None):
        self.calls, self.response, self.stream = [], response, stream

    def invoke_model(self, **kwargs):
        self.calls.append(kwargs)
        return {"body": Body(self.response)}

    def converse_stream(self, **kwargs):
        self.calls.append(kwargs)
        return {"stream": self.stream}


def chunk(cid):
    return IndexedChunk(cid, "1", 0, 1, "T", [], "PHX", "phoenix", "P", "t", "a", "A", "2025-01-01", [],
                        "u", ["all-employees"], [], "h", "s", "", "text", "c", "m", "x")


def test_opensearch_filters_apply_project_and_acl_inside_the_query():
    filt = SearchFilter(acl_groups=["all-employees", "payments"], acl_user="u1", project_ids=["phoenix"])
    clauses = filter_clause(filt)
    assert {"terms": {"project_id": ["phoenix"]}} in clauses
    acl = clauses[-1]["bool"]["should"]
    assert {"terms": {"acl_groups": ["all-employees", "payments"]}} in acl and {"term": {"acl_users": "u1"}} in acl
    assert knn_body([0.1], 5, filt)["query"]["knn"]["embedding"]["filter"]["bool"]["filter"] == clauses
    assert keyword_body("go live", 5, filt)["query"]["bool"]["filter"] == clauses


def test_titan_embedder_request_and_batching():
    client = FakeBedrock(response={"embedding": [0.5, 0.5]})
    embedder = BedrockTitanEmbedder(client=client)
    assert embedder.embed_documents(["a", "b", "c"]) == [[0.5, 0.5]] * 3
    body = json.loads(client.calls[0]["body"])
    assert body["dimensions"] == 1024 and body["normalize"] is True and client.calls[0]["modelId"].startswith("amazon.titan")


def test_cohere_reranker_maps_indexes_to_hits():
    client = FakeBedrock(response={"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.2}]})
    hits = [Hit(chunk("a"), 0.1), Hit(chunk("b"), 0.1)]
    ranked = BedrockCohereReranker(client=client).rerank("q", hits, 2)
    assert [(h.chunk.chunk_id, h.score) for h in ranked] == [("b", 0.9), ("a", 0.2)]
    assert json.loads(client.calls[0]["body"])["api_version"] == 2


def test_claude_converse_stream_yields_text_deltas():
    events = [{"contentBlockDelta": {"delta": {"text": "Hello "}}}, {"messageStop": {}},
              {"contentBlockDelta": {"delta": {"text": "world"}}}]
    client = FakeBedrock(stream=events)
    assert "".join(BedrockClaudeLLM("model", client=client).stream("sys", "prompt")) == "Hello world"
    assert client.calls[0]["system"] == [{"text": "sys"}]


def sse_body(*texts):
    events = [f'data: {json.dumps({"choices": [{"delta": {"content": t}}]})}\n\n' for t in texts]
    return "".join(events + ["data: [DONE]\n\n"]).encode()


def openrouter(handler, **kwargs):
    return OpenRouterLLM("sk-or-test", "some/model:free", http=httpx.Client(transport=httpx.MockTransport(handler)),
                         sleep=lambda s: None, **kwargs)


def test_openrouter_streams_deltas_and_sends_key_and_model():
    seen = {}

    def handler(request):
        seen["auth"], seen["body"] = request.headers["authorization"], json.loads(request.content)
        return httpx.Response(200, content=sse_body("Hello ", "world"))

    assert "".join(openrouter(handler).stream("sys", "prompt")) == "Hello world"
    assert seen["auth"] == "Bearer sk-or-test"
    assert seen["body"]["model"] == "some/model:free" and seen["body"]["stream"] is True
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}


def test_openrouter_retries_rate_limits_then_gives_up_with_a_clear_error():
    calls = []

    def flaky(request):
        calls.append(1)
        return httpx.Response(429) if len(calls) < 3 else httpx.Response(200, content=sse_body("ok"))

    assert "".join(openrouter(flaky).stream("s", "p")) == "ok" and len(calls) == 3

    with pytest.raises(LLMError, match="402"):
        list(openrouter(lambda r: httpx.Response(402, json={"error": "no credits"})).stream("s", "p"))


def test_openrouter_reports_reasoning_only_streams_clearly():
    reasoning_only = "".join(
        f'data: {json.dumps({"choices": [{"delta": {"content": "", "reasoning": "hmm"}}]})}\n\n' for _ in range(3)
    ) + "data: [DONE]\n\n"
    with pytest.raises(LLMError, match="no answer text"):
        list(openrouter(lambda r: httpx.Response(200, content=reasoning_only.encode())).stream("s", "p"))


def test_hash_embedder_is_normalized_and_prefers_overlapping_text():
    e = HashEmbedder()
    q, close, far = e.embed_query("kafka consumer lag"), e.embed_query("kafka consumer lag alert"), e.embed_query("vacation policy")
    assert abs(sum(v * v for v in q) - 1) < 1e-9
    assert sum(a * b for a, b in zip(q, close)) > sum(a * b for a, b in zip(q, far))
