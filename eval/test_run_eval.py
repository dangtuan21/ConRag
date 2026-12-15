"""Offline tests for the scorer (no cr-ai, no judge): python -m pytest eval -q"""
import httpx

import run_eval as ev

USERS = {"employee": {"id": "e", "groups": []}}


def fake_client(answer, found, cited, retrieved, candidates=None):
    def handler(request):
        return httpx.Response(200, json={
            "answer": answer, "found": found, "citations": [{"page_id": p} for p in cited],
            "debug": {"retrieved": [{"page_id": p, "text": "t"} for p in retrieved],
                      "candidates": candidates or retrieved,
                      "usage": {"prompt_tokens": 100, "completion_tokens": 20, "prompt_chars": 400}}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def case(**kw):
    base = {"id": "X", "category": "factual", "project_id": "phoenix", "user": "employee", "question": "q",
            "expect_found": True, "expected_pages": ["1"], "match": "any", "key_facts": ["October 21, 2025"]}
    return {**base, **kw}


def test_retrieval_rank_and_multi_page_recall():
    r = ev.score_retrieval(["2"], "any", ["1", "2", "3"], 6)
    assert r["first_rank"] == 2 and r["rr"] == 0.5 and not r["hit@1"] and r["hit@3"]
    r = ev.score_retrieval(["1", "9"], "all", ["1", "2"], 6)
    assert r["recall"] == 0.5 and not r["ok"]


def test_correct_cited_answer_passes():
    http = fake_client("Go-live is Oct 21 2025 [1].", True, ["1"], ["1", "2"])
    r = ev.run_case(http, "http://x", case(), USERS, None, 6, False)
    assert r["passed"] and r["retrieval"]["first_rank"] == 1 and r["prompt_tokens"] == 100


def test_missing_fact_and_missing_citation_fail():
    http = fake_client("Go-live is October 14, 2025 [1].", True, ["2"], ["2", "1"])
    r = ev.run_case(http, "http://x", case(), USERS, None, 6, False)
    assert not r["passed"] and "expected page not cited" in r["fail_reasons"]
    assert any(x.startswith("missing facts") for x in r["fail_reasons"])


def test_refusal_cases_and_leaks():
    refused = fake_client(ev.NOT_FOUND, False, [], [])
    unans = case(category="unanswerable", expect_found=False, expected_pages=[], key_facts=[])
    assert ev.run_case(refused, "http://x", unans, USERS, None, 6, False)["passed"]
    assert not ev.run_case(refused, "http://x", case(), USERS, None, 6, False)["passed"]  # false refusal
    leaky = fake_client(ev.NOT_FOUND, False, [], ["100009"])
    acl = case(category="access_control", expect_found=False, expected_pages=[], key_facts=[],
               forbidden_pages=["100009"])
    r = ev.run_case(leaky, "http://x", acl, USERS, None, 6, False)
    assert not r["passed"] and r["leaked_pages"] == ["100009"]


def test_summary_counts_target():
    results = [{"id": "a", "category": "factual", "expect_found": True, "passed": True, "refused": False,
                "citation_ok": True, "latency_s": 1.0,
                "retrieval": ev.score_retrieval(["1"], "any", ["1"], 6), "in_candidates": True,
                "correctness": {"passed": True, "score": 1.0}},
               {"id": "b", "category": "unanswerable", "expect_found": False, "passed": False,
                "refused": False, "refusal_ok": False, "latency_s": 3.0}]
    s = ev.summarize(results, 6)
    assert s["categories"]["all"]["pass_rate"] == 0.5 and not s["meets_target"]
    assert s["retrieval"]["recall@1"] == 1 and s["refusal_accuracy"] == 0


def test_report_is_saved_with_timestamp_and_compares_runs(tmp_path):
    import json
    import report

    def run_of(passed_b):
        results = [{"id": "a", "category": "factual", "user": "employee", "question": "q", "expect_found": True,
                    "passed": True, "refused": False, "citation_ok": True, "latency_s": 1.0, "answer": "x [1]",
                    "retrieval": ev.score_retrieval(["1"], "any", ["1"], 6), "in_candidates": True,
                    "cited_pages": ["1"], "retrieved_pages": ["1"], "correctness": {"passed": True, "score": 1.0}},
                   {"id": "b", "category": "unanswerable", "user": "employee", "question": "q2",
                    "expect_found": False, "passed": passed_b, "refused": passed_b, "refusal_ok": passed_b,
                    "latency_s": 2.0, "answer": "made up", "cited_pages": [], "retrieved_pages": ["7"],
                    "fail_reasons": [] if passed_b else ["answered a question the docs cannot answer for this user"]}]
        return ev.summarize(results, 6), results

    s1, r1 = run_of(False)
    first = report.save_run(s1, r1, {"llm_model": "m", "rerank_top_n": 6}, label="base", out_root=tmp_path)
    assert first.name.endswith("-base") and (first / "results.json").exists()
    md = (first / "report.md").read_text()
    assert "50%" in md and "NOT MET" in md and "### b (unanswerable" in md

    s2, r2 = run_of(True)
    second = report.save_run(s2, r2, {}, out_root=tmp_path, compare=first / "results.json")
    md2 = (second / "report.md").read_text()
    assert "+50 pts" in md2 and "b: now passes" in md2 and "Failures (0)" in md2
    assert json.loads((second / "results.json").read_text())["summary"]["meets_target"]
