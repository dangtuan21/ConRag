import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.generation.prompt import NOT_FOUND
from app.models import UserContext


@pytest.fixture
def api(crawled):
    with TestClient(create_app(crawled)) as client:
        yield client


def pages(hits):
    return {h.chunk.page_id for h in hits}


def test_conflicting_release_dates_both_retrieved(crawled):
    hits = crawled.retriever.retrieve("When is the Phoenix go-live date?", "phoenix")
    assert {"100001", "100004"} <= pages(hits)


def test_project_scope_is_applied_in_search(crawled):
    hits = crawled.retriever.retrieve("What is the data freshness target?", "atlas")
    assert hits and "200001" in pages(hits) and all(p.startswith("2") for p in pages(hits))
    phoenix_hits = crawled.retriever.retrieve("What is the data freshness target?", "phoenix")
    assert "200001" not in pages(phoenix_hits)


def test_restricted_pages_need_the_right_group(crawled):
    question = "Which OAuth signing key rotation finding is open in the security review?"
    assert "100009" not in pages(crawled.retriever.retrieve(question, "phoenix"))
    assert "100009" not in pages(crawled.retriever.retrieve(question, "phoenix", UserContext("x", ["payments"])))
    assert "100009" in pages(crawled.retriever.retrieve(question, "phoenix", UserContext("x", ["payments-leads"])))


def test_ask_returns_cited_answer(api):
    body = api.post("/ask", json={"question": "How long are refunds allowed after capture?",
                                  "project_id": "phoenix", "stream": False}).json()
    assert body["found"] and "180 days" in body["answer"]
    assert any(c["page_id"] in ("100003", "100007") for c in body["citations"])
    assert all(c["url"].startswith("https://acme.atlassian.net/wiki/spaces/PHX/pages/") for c in body["citations"])


def test_unanswerable_question_is_not_answered(api):
    body = api.post("/ask", json={"question": "What is on the cafeteria menu on Friday?", "stream": False}).json()
    assert body == {"answer": NOT_FOUND, "found": False, "citations": []}


@pytest.mark.parametrize("project_id", [None, "phoenix", "atlas"])
def test_unknown_project_name_is_not_matched_by_generic_words(api, project_id):
    body = api.post("/ask", json={"question": "Where is Falcon project?", "project_id": project_id,
                                  "stream": False}).json()
    assert body == {"answer": NOT_FOUND, "found": False, "citations": []}


def test_ask_streams_server_sent_events(api):
    resp = api.post("/ask", json={"question": "Which currencies are supported?", "project_id": "phoenix"})
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert "event: token" in resp.text and "event: citations" in resp.text and resp.text.rstrip().endswith("{\"type\": \"done\"}")


def test_webhook_endpoint_queues_known_events_only(api):
    assert api.post("/ingest/events", json={"eventType": "page_updated", "page": {"id": "100007"}}).status_code == 202
    assert api.post("/ingest/events", json={"eventType": "space_created"}).json() == {"ignored": True}
    assert api.get("/projects").json()[0]["project_id"] == "phoenix"


def test_debug_returns_retrieved_pages_and_candidates(api):
    body = api.post("/ask", json={"question": "How many times does Phoenix retry a failed webhook?",
                                  "project_id": "phoenix", "stream": False, "debug": True}).json()
    debug = body["debug"]
    assert debug["retrieved"][0]["rank"] == 1 and "100012" in {r["page_id"] for r in debug["retrieved"]}
    assert "100012" in debug["candidates"] and debug["usage"]["prompt_chars"] > 0
    plain = api.post("/ask", json={"question": "How many times does Phoenix retry a failed webhook?",
                                   "project_id": "phoenix", "stream": False}).json()
    assert "debug" not in plain


def test_info_reports_settings_without_secrets(api):
    info = api.get("/info").json()
    assert info["rerank_top_n"] == 6 and info["chunks"] > 0
    assert not any("key" in k or "token" in k.replace("_tokens", "") for k in info)
