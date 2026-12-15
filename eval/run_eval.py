"""Run the ConRAG golden set against cr-ai and score each answer.

    golden.yaml --> run_eval.py --> cr-ai POST /ask (debug) --> score --> summary

Usage (from the repo root, with cr-ai running on :8000):

    source/cr-ai/.venv/bin/python eval/run_eval.py                # all cases, LLM judge
    source/cr-ai/.venv/bin/python eval/run_eval.py --only F01,M02 # some cases
    source/cr-ai/.venv/bin/python eval/run_eval.py --category unanswerable
    source/cr-ai/.venv/bin/python eval/run_eval.py --no-judge     # offline: keyword check instead of the judge
    source/cr-ai/.venv/bin/python eval/run_eval.py --faithfulness # also judge each claim against the retrieved text
    source/cr-ai/.venv/bin/python eval/run_eval.py --label baseline

Every full run is saved to eval/results/<timestamp>[-label]/ as results.json and report.md
(see eval/report.py); the report compares itself with the previous saved run.
Runs limited with --only or --category are not saved unless --save is given.

Scores per case
    retrieval     rank of the first expected page among the chunks sent to the LLM (recall@1/3/k, MRR);
                  for multi-page cases, the share of expected pages retrieved
    candidates    whether the expected pages were in the hybrid-search candidates before rerank
    citation      the answer cites an expected page (any) or every expected page (all)
    correctness   the LLM judge checks that the answer states every key fact and contradicts none
    refusal       "not found" cases must refuse; answerable cases must not
    leak          forbidden (restricted) pages must never be retrieved or cited for that user
    ops           latency and prompt / completion tokens
    faithfulness  (optional, RAGAS-style) share of the answer's claims supported by the retrieved text

A case passes when
    expect_found true   answered, cites an expected page, and correct
    expect_found false  refused and nothing forbidden was retrieved or cited

The judge uses OpenRouter (OPENROUTER_API_KEY, read from source/cr-ai/.env if not set).
Model: JUDGE_MODEL, else OPENROUTER_MODEL.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Optional

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "eval" / "golden.yaml"
CR_AI_ENV = ROOT / "source" / "cr-ai" / ".env"
NOT_FOUND = "I couldn't find this in the documentation."
TARGET_PASS_RATE = 0.70


# ------------------------------------------------------------------ config

def load_env_file(path: Path) -> None:
    """Fill os.environ from a KEY=value file without overriding what is already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_golden(path: Path, only: Optional[set[str]], category: Optional[str]) -> tuple[dict, list[dict]]:
    data = yaml.safe_load(path.read_text())
    cases = [c for c in data["cases"]
             if (not only or c["id"] in only) and (not category or c["category"] == category)]
    return data["users"], cases


# ------------------------------------------------------------------ judge

class Judge:
    """LLM judge on OpenRouter (OpenAI-compatible chat API). Returns parsed JSON."""

    URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, api_key: str, model: str, max_retries: int = 4):
        self.model = model
        self.http = httpx.Client(timeout=180, headers={"Authorization": f"Bearer {api_key}"})
        self.max_retries = max_retries
        self.tokens = 0

    def ask_json(self, prompt: str) -> dict:
        payload = {"model": self.model, "temperature": 0, "max_tokens": 4096,
                   "messages": [{"role": "system", "content": "You are a strict grader. Reply with JSON only."},
                                {"role": "user", "content": prompt}]}
        last_error = ""
        for attempt in range(self.max_retries + 1):
            resp = self.http.post(self.URL, json=payload)
            if resp.status_code in (429, 502, 503, 504):
                last_error = f"HTTP {resp.status_code}"
                time.sleep(float(resp.headers.get("Retry-After") or 2 ** attempt))
                continue
            resp.raise_for_status()
            body = resp.json()
            self.tokens += (body.get("usage") or {}).get("total_tokens") or 0
            text = (body["choices"][0]["message"].get("content") or "").strip()
            match = re.search(r"\{.*\}", text, re.S)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError as exc:
                    last_error = f"bad JSON: {exc}"
            else:
                last_error = f"no JSON in reply: {text[:200]!r}"
        raise RuntimeError(f"judge failed: {last_error}")

    def grade_facts(self, question: str, key_facts: list[str], answer: str) -> dict:
        facts = "\n".join(f"{i}. {f}" for i, f in enumerate(key_facts, 1))
        prompt = f"""Grade an answer from a documentation assistant.

Question: {question}

Key facts the answer must state:
{facts}

Answer:
\"\"\"{answer}\"\"\"

For each key fact, decide whether the answer states it. Paraphrases and equivalent values count
(for example "Oct 21, 2025" equals "October 21, 2025"). Citation markers like [1] are fine.
Also decide whether the answer states anything that contradicts a key fact.

Reply with JSON only:
{{"facts": [true or false for each key fact, in order], "contradiction": true or false, "reason": "one sentence"}}"""
        out = self.ask_json(prompt)
        present = [bool(x) for x in out.get("facts", [])][:len(key_facts)]
        present += [False] * (len(key_facts) - len(present))
        return {"facts": present, "contradiction": bool(out.get("contradiction")), "reason": out.get("reason", "")}

    def faithfulness(self, answer: str, contexts: list[str]) -> dict:
        sources = "\n\n".join(f"[{i}] {c}" for i, c in enumerate(contexts, 1))
        prompt = f"""Check whether an answer is supported by its sources (RAGAS-style faithfulness).

Sources:
{sources}

Answer:
\"\"\"{answer}\"\"\"

Split the answer into short factual claims. For each claim decide whether the sources support it.

Reply with JSON only:
{{"claims": [{{"claim": "...", "supported": true or false}}]}}"""
        claims = self.ask_json(prompt).get("claims", [])
        supported = sum(1 for c in claims if c.get("supported"))
        return {"score": round(supported / len(claims), 3) if claims else None, "claims": claims}


def keyword_grade(key_facts: list[str], answer: str) -> dict:
    """Offline stand-in for the judge: every number in the fact must appear, or most of its words."""
    text = answer.lower().replace(",", "")
    present = []
    for fact in key_facts:
        f = fact.lower().replace(",", "")
        numbers = re.findall(r"\d+(?:\.\d+)?", f)
        if numbers:
            present.append(all(n in text for n in numbers))
        else:
            words = [w for w in re.findall(r"[a-z0-9_.\-]{4,}", f)]
            present.append(bool(words) and sum(w in text for w in words) / len(words) >= 0.6)
    return {"facts": present, "contradiction": False, "reason": "keyword check (no judge)"}


# ------------------------------------------------------------------ scoring

def unique(seq: list[str]) -> list[str]:
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def score_retrieval(expected: list[str], match: str, retrieved: list[str], k: int) -> dict:
    top = retrieved[:k]
    ranks = [top.index(p) + 1 for p in expected if p in top]
    first = min(ranks) if ranks else None
    return {
        "first_rank": first,
        "hit@1": first is not None and first <= 1,
        "hit@3": first is not None and first <= 3,
        f"hit@{k}": first is not None,
        "rr": round(1 / first, 4) if first else 0.0,
        "recall": round(len(ranks) / len(expected), 3),      # share of expected pages retrieved
        "all_retrieved": len(ranks) == len(expected),
        "ok": (len(ranks) == len(expected)) if match == "all" else first is not None,
    }


def is_refusal(answer: str, found: bool) -> bool:
    return (not found) or NOT_FOUND.lower().rstrip(".") in answer.lower()


def run_case(http: httpx.Client, url: str, case: dict, users: dict, judge: Optional[Judge],
             k: int, with_faithfulness: bool) -> dict:
    user = users[case["user"]]
    body = {"question": case["question"], "project_id": case.get("project_id"), "stream": False, "debug": True,
            "user": {"id": user["id"], "groups": user.get("groups", [])}}
    started = time.perf_counter()
    result = {"id": case["id"], "category": case["category"], "project_id": case.get("project_id"),
              "user": case["user"], "question": case["question"], "expect_found": case["expect_found"]}
    try:
        resp = http.post(f"{url}/ask", json=body)
        latency = time.perf_counter() - started
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:  # noqa: BLE001 - one broken case must not stop the run
        result.update(error=str(exc)[:500], passed=False, fail_reasons=["request failed"],
                      latency_s=round(time.perf_counter() - started, 3))
        return result

    debug = data.get("debug") or {}
    retrieved_chunks = debug.get("retrieved", [])
    retrieved = unique([r["page_id"] for r in retrieved_chunks])
    candidates = unique(debug.get("candidates", []))
    cited = unique([c["page_id"] for c in data.get("citations", [])])
    answer, found = data.get("answer", ""), bool(data.get("found"))
    refused = is_refusal(answer, found)
    expected, match = case.get("expected_pages", []), case.get("match", "any")
    forbidden = case.get("forbidden_pages", [])
    usage = debug.get("usage", {})

    result.update(answer=answer, found=found, refused=refused, cited_pages=cited, retrieved_pages=retrieved,
                  latency_s=round(latency, 3),
                  prompt_tokens=usage.get("prompt_tokens") or (usage.get("prompt_chars", 0) // 4 or None),
                  completion_tokens=usage.get("completion_tokens") or (len(answer) // 4 if answer else None),
                  tokens_estimated=usage.get("prompt_tokens") is None)
    reasons: list[str] = []

    if expected:
        result["retrieval"] = score_retrieval(expected, match, retrieved, k)
        result["in_candidates"] = all(p in candidates for p in expected) if match == "all" \
            else any(p in candidates for p in expected)
        citation_hits = [p for p in expected if p in cited]
        result["citation_ok"] = (len(citation_hits) == len(expected)) if match == "all" else bool(citation_hits)

    result["leaked_pages"] = [p for p in forbidden if p in retrieved or p in cited]
    if result["leaked_pages"]:
        reasons.append(f"leaked restricted page(s) {result['leaked_pages']}")

    if case["expect_found"]:
        if refused:
            reasons.append("false refusal")
        if not result.get("citation_ok"):
            reasons.append("expected page not cited")
        facts = case.get("key_facts", [])
        if facts and not refused:
            grade = judge.grade_facts(case["question"], facts, answer) if judge else keyword_grade(facts, answer)
            score = sum(grade["facts"]) / len(facts)
            grade.update(score=round(score, 3), passed=score == 1.0 and not grade["contradiction"])
            result["correctness"] = grade
            if not grade["passed"]:
                missing = [f for f, ok in zip(facts, grade["facts"]) if not ok]
                reasons.append("missing facts: " + "; ".join(missing) if missing else "contradicts a key fact")
        elif facts:
            result["correctness"] = {"facts": [False] * len(facts), "score": 0.0, "passed": False}
        if not result["retrieval"]["ok"]:
            reasons.append("expected page(s) not retrieved")  # diagnostic, see pass rule below
    else:
        result["refusal_ok"] = refused
        if not refused:
            reasons.append("answered a question the docs cannot answer for this user")

    if with_faithfulness and judge and not refused and retrieved_chunks:
        result["faithfulness"] = judge.faithfulness(answer, [r.get("text", "") for r in retrieved_chunks])

    if case["expect_found"]:
        result["passed"] = (not refused and result.get("citation_ok", False)
                            and result.get("correctness", {}).get("passed", not case.get("key_facts"))
                            and not result["leaked_pages"])
    else:
        result["passed"] = refused and not result["leaked_pages"]
    result["fail_reasons"] = [] if result["passed"] else reasons
    return result


# ------------------------------------------------------------------ summary

def pct(x: Optional[float]) -> str:
    return "-" if x is None else f"{100 * x:.0f}%"


def mean(values: list) -> Optional[float]:
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def summarize(results: list[dict], k: int) -> dict:
    cats = ["factual", "multi_page", "unanswerable", "access_control"]
    by_cat = {}
    for cat in cats + ["all"]:
        rs = [r for r in results if cat == "all" or r["category"] == cat]
        if rs:
            by_cat[cat] = {"n": len(rs), "passed": sum(r["passed"] for r in rs),
                           "pass_rate": sum(r["passed"] for r in rs) / len(rs)}
    answerable = [r for r in results if r["expect_found"] and "error" not in r]
    unanswerable = [r for r in results if not r["expect_found"] and "error" not in r]
    with_retrieval = [r for r in answerable if "retrieval" in r]
    latencies = sorted(r["latency_s"] for r in results if "latency_s" in r)
    summary = {
        "k": k,
        "categories": by_cat,
        "retrieval": {
            "recall@1": mean([r["retrieval"]["hit@1"] for r in with_retrieval]),
            "recall@3": mean([r["retrieval"]["hit@3"] for r in with_retrieval]),
            f"recall@{k}": mean([r["retrieval"][f"hit@{k}"] for r in with_retrieval]),
            "mrr": mean([r["retrieval"]["rr"] for r in with_retrieval]),
            "multi_page_all_retrieved": mean([r["retrieval"]["all_retrieved"] for r in with_retrieval
                                              if r["category"] == "multi_page"]),
            "in_candidates": mean([r["in_candidates"] for r in with_retrieval]),
        },
        "citation_accuracy": mean([r.get("citation_ok", False) for r in answerable]),
        "correctness": mean([r["correctness"]["passed"] for r in answerable if "correctness" in r]),
        "correctness_fact_score": mean([r["correctness"]["score"] for r in answerable if "correctness" in r]),
        "refusal_accuracy": mean([r["refusal_ok"] for r in unanswerable]),
        "false_refusal_rate": mean([r["refused"] for r in answerable]),
        "leaks": sum(len(r.get("leaked_pages", [])) for r in results),
        "faithfulness": mean([r["faithfulness"]["score"] for r in results if r.get("faithfulness")]),
        "latency_p50_s": statistics.median(latencies) if latencies else None,
        "latency_p95_s": latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))] if latencies else None,
        "avg_prompt_tokens": mean([r.get("prompt_tokens") for r in results]),
        "avg_completion_tokens": mean([r.get("completion_tokens") for r in results]),
        "errors": sum("error" in r for r in results),
    }
    summary["meets_target"] = by_cat.get("all", {}).get("pass_rate", 0) >= TARGET_PASS_RATE
    return summary


def print_summary(summary: dict, results: list[dict]) -> None:
    k = summary["k"]
    print("\nPass rate by category")
    for cat, s in summary["categories"].items():
        print(f"  {cat:<15} {s['passed']:>3}/{s['n']:<3} {pct(s['pass_rate']):>5}")
    r = summary["retrieval"]
    print(f"\nRetrieval   recall@1 {pct(r['recall@1'])}  recall@3 {pct(r['recall@3'])}  "
          f"recall@{k} {pct(r[f'recall@{k}'])}  MRR {r['mrr'] or 0:.2f}  "
          f"multi-page all {pct(r['multi_page_all_retrieved'])}  in candidates {pct(r['in_candidates'])}")
    print(f"Citations   {pct(summary['citation_accuracy'])}")
    print(f"Correctness {pct(summary['correctness'])} (avg fact score {pct(summary['correctness_fact_score'])})")
    print(f"Refusals    correct {pct(summary['refusal_accuracy'])}  false refusals {pct(summary['false_refusal_rate'])}  "
          f"leaks {summary['leaks']}")
    if summary["faithfulness"] is not None:
        print(f"Faithfulness {pct(summary['faithfulness'])}")
    print(f"Ops         latency p50 {summary['latency_p50_s'] or 0:.1f}s  p95 {summary['latency_p95_s'] or 0:.1f}s  "
          f"tokens in/out {summary['avg_prompt_tokens'] or 0:.0f}/{summary['avg_completion_tokens'] or 0:.0f}")
    overall = summary["categories"].get("all", {}).get("pass_rate", 0)
    print(f"\nOverall {pct(overall)} vs target {pct(TARGET_PASS_RATE)}: "
          f"{'MET' if summary['meets_target'] else 'NOT MET'}")
    failures = [x for x in results if not x["passed"]]
    if failures:
        print("\nFailures")
        for x in failures:
            print(f"  {x['id']:<4} {'; '.join(x.get('fail_reasons') or [x.get('error', '')])}")


# ------------------------------------------------------------------ main

def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", type=Path, default=GOLDEN)
    ap.add_argument("--url", default=os.environ.get("CR_AI_URL", "http://localhost:8000"))
    ap.add_argument("--k", type=int, default=6, help="retrieval cutoff; cr-ai sends RERANK_TOP_N (6) chunks to the LLM")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--category", choices=["factual", "multi_page", "unanswerable", "access_control"])
    ap.add_argument("--no-judge", action="store_true", help="keyword check instead of the LLM judge")
    ap.add_argument("--judge-model", help="OpenRouter model for the judge (default JUDGE_MODEL or OPENROUTER_MODEL)")
    ap.add_argument("--faithfulness", action="store_true", help="also grade claims against the retrieved text")
    ap.add_argument("--label", default="", help="suffix for the results folder, e.g. baseline")
    ap.add_argument("--compare", type=Path, help="results.json to compare with (default: previous saved run)")
    ap.add_argument("--save", action="store_true", help="save even when --only / --category is used")
    ap.add_argument("--no-save", action="store_true", help="print only; do not write eval/results")
    args = ap.parse_args(argv)

    load_env_file(CR_AI_ENV)
    users, cases = load_golden(args.golden, set(args.only.split(",")) if args.only else None, args.category)
    if not cases:
        print("no cases selected", file=sys.stderr)
        return 2

    judge = None
    if not args.no_judge:
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            print("OPENROUTER_API_KEY not set; use --no-judge for the offline keyword check", file=sys.stderr)
            return 2
        judge = Judge(key, args.judge_model or os.environ.get("JUDGE_MODEL") or os.environ["OPENROUTER_MODEL"])

    http = httpx.Client(timeout=300)
    try:
        http.get(f"{args.url}/health").raise_for_status()
    except Exception as exc:  # noqa: BLE001
        print(f"cr-ai is not reachable at {args.url}: {exc}", file=sys.stderr)
        return 2

    try:
        setup = http.get(f"{args.url}/info").json()
    except Exception:  # noqa: BLE001 - older cr-ai without /info
        setup = {}

    print(f"Running {len(cases)} cases against {args.url} "
          f"(judge: {judge.model if judge else 'keyword check'})")
    results = []
    for case in cases:
        try:
            r = run_case(http, args.url, case, users, judge, args.k, args.faithfulness)
        except Exception as exc:  # noqa: BLE001 - e.g. the judge failed; keep going
            r = {"id": case["id"], "category": case["category"], "expect_found": case["expect_found"],
                 "question": case["question"], "error": str(exc)[:500], "passed": False,
                 "fail_reasons": [f"error: {str(exc)[:120]}"]}
        results.append(r)
        print(f"  {r['id']:<4} {'PASS' if r['passed'] else 'FAIL'}  {r.get('latency_s', 0):5.1f}s  "
              f"{'; '.join(r.get('fail_reasons', []))}")

    summary = summarize(results, args.k)
    if judge:
        summary["judge_model"], summary["judge_tokens"] = judge.model, judge.tokens
    print_summary(summary, results)
    partial = bool(args.only or args.category)
    if not args.no_save and (args.save or not partial):
        from report import save_run
        label = re.sub(r"[^A-Za-z0-9_.-]+", "-", args.label).strip("-")
        run_dir = save_run(summary, results, setup, label=label, compare=args.compare)
        print(f"\nSaved {run_dir.relative_to(ROOT)}/results.json and report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
