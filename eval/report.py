"""Write an eval run to disk and render it as Markdown.

Each run gets its own folder, so runs can be compared over time:

    eval/results/<YYYYMMDD-HHMMSS>[-label]/results.json   summary, setup and every case
    eval/results/<YYYYMMDD-HHMMSS>[-label]/report.md      pass rates, metrics, failures, per-case table

The report compares itself with the previous run in eval/results (or --compare PATH).

Re-render an old run:  python eval/report.py eval/results/<run>/results.json
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "eval" / "results"
CATEGORIES = ["factual", "multi_page", "unanswerable", "access_control", "all"]


def git_commit() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "source", "eval"], cwd=ROOT,
                               capture_output=True, text=True).stdout.strip()
        return sha + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def previous_run(before: Path) -> Optional[Path]:
    runs = sorted(p for p in RESULTS_DIR.glob("*/results.json") if p.parent != before)
    runs = [p for p in runs if p.parent.name < before.name]
    return runs[-1] if runs else None


def save_run(summary: dict, results: list[dict], setup: dict, label: str = "",
             compare: Optional[Path] = None, out_root: Path = RESULTS_DIR) -> Path:
    now = datetime.now(timezone.utc)
    name = now.strftime("%Y%m%d-%H%M%S") + (f"-{label}" if label else "")
    run_dir = out_root / name
    run_dir.mkdir(parents=True, exist_ok=True)
    run = {"run_id": name, "timestamp": now.isoformat(timespec="seconds"), "label": label,
           "git_commit": git_commit(), "setup": setup, "summary": summary, "results": results}
    (run_dir / "results.json").write_text(json.dumps(run, indent=2, ensure_ascii=False))
    base = compare or (previous_run(run_dir) if out_root == RESULTS_DIR else None)
    baseline = json.loads(base.read_text()) if base and base.exists() else None
    (run_dir / "report.md").write_text(render(run, baseline))
    return run_dir


# ------------------------------------------------------------------ rendering

def pct(x: Optional[float]) -> str:
    return "-" if x is None else f"{100 * x:.0f}%"


def delta(now: Optional[float], before: Optional[float], points: bool = True) -> str:
    if now is None or before is None:
        return ""
    d = (now - before) * (100 if points else 1)
    if abs(d) < 0.5:
        return "±0"
    return f"{d:+.0f}{' pts' if points else ''}"


def cell(text: str, limit: int = 160) -> str:
    text = " ".join(str(text).split()).replace("|", "\\|")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def render(run: dict, baseline: Optional[dict] = None) -> str:
    s, results, setup = run["summary"], run["results"], run.get("setup", {})
    b = baseline["summary"] if baseline else None
    k = s["k"]
    overall = s["categories"].get("all", {}).get("pass_rate")
    lines = [f"# ConRAG eval report: {run['run_id']}", ""]
    verdict = "MET" if s.get("meets_target") else "NOT MET"
    lines += [f"**Overall pass rate {pct(overall)}** against the 70% target: **{verdict}**."
              + (f" Previous run `{baseline['run_id']}`: {pct(b['categories'].get('all', {}).get('pass_rate'))}."
                 if baseline else ""), ""]

    lines += ["## Setup", "", "| Setting | Value |", "|---|---|",
              f"| Time (UTC) | {run['timestamp']} |", f"| Git commit | `{run.get('git_commit', '?')}` |"]
    if run.get("label"):
        lines.append(f"| Label | {run['label']} |")
    for key in ["embedding_model", "store", "reranker", "rerank_model", "llm", "llm_model",
                "retrieve_top_k", "rerank_top_n", "rerank_min_score", "chunk_tokens", "chunks"]:
        if key in setup and not (key == "rerank_model" and setup.get(key) == setup.get("reranker")):
            lines.append(f"| {key.replace('_', ' ').capitalize()} | {cell(setup[key])} |")
    lines.append(f"| Judge | {s.get('judge_model', 'keyword check (no LLM judge)')} |")
    lines.append(f"| Cases | {s['categories'].get('all', {}).get('n', 0)} |")
    lines.append("")

    lines += ["## Pass rate by category", "",
              "| Category | Passed | Pass rate |" + (" Change |" if b else ""),
              "|---|---|---|" + ("---|" if b else "")]
    for cat in CATEGORIES:
        c = s["categories"].get(cat)
        if not c:
            continue
        row = f"| {'**all**' if cat == 'all' else cat.replace('_', '-')} | {c['passed']}/{c['n']} | {pct(c['pass_rate'])} |"
        if b:
            row += f" {delta(c['pass_rate'], b['categories'].get(cat, {}).get('pass_rate'))} |"
        lines.append(row)
    lines.append("")

    r, br = s["retrieval"], (b or {}).get("retrieval", {})
    metrics = [
        ("Retrieval recall@1", r.get("recall@1"), br.get("recall@1"), True),
        ("Retrieval recall@3", r.get("recall@3"), br.get("recall@3"), True),
        (f"Retrieval recall@{k}", r.get(f"recall@{k}"), br.get(f"recall@{k}"), True),
        ("Retrieval MRR", r.get("mrr"), br.get("mrr"), False),
        ("Multi-page: all pages retrieved", r.get("multi_page_all_retrieved"), br.get("multi_page_all_retrieved"), True),
        ("Expected page in candidates (before rerank)", r.get("in_candidates"), br.get("in_candidates"), True),
        ("Citation accuracy", s.get("citation_accuracy"), (b or {}).get("citation_accuracy"), True),
        ("Correctness (all key facts)", s.get("correctness"), (b or {}).get("correctness"), True),
        ("Average key-fact score", s.get("correctness_fact_score"), (b or {}).get("correctness_fact_score"), True),
        ("Correct refusals", s.get("refusal_accuracy"), (b or {}).get("refusal_accuracy"), True),
        ("False refusals (lower is better)", s.get("false_refusal_rate"), (b or {}).get("false_refusal_rate"), True),
        ("Faithfulness", s.get("faithfulness"), (b or {}).get("faithfulness"), True),
    ]
    lines += ["## Metrics", "", "| Metric | Value |" + (" Change |" if b else ""), "|---|---|" + ("---|" if b else "")]
    for name, value, before, is_rate in metrics:
        if value is None and before is None:
            continue
        shown = pct(value) if is_rate else ("-" if value is None else f"{value:.2f}")
        change = (delta(value, before) if is_rate else
                  ("" if value is None or before is None else f"{value - before:+.2f}"))
        lines.append(f"| {name} | {shown} |" + (f" {change} |" if b else ""))
    lines.append(f"| Restricted-page leaks | {s.get('leaks', 0)} |" + (f" {delta(s.get('leaks'), (b or {}).get('leaks'), False)} |" if b else ""))
    lines.append("")

    lines += ["## Operations", "", "| Metric | Value |", "|---|---|",
              f"| Latency p50 | {s.get('latency_p50_s') or 0:.1f} s |",
              f"| Latency p95 | {s.get('latency_p95_s') or 0:.1f} s |",
              f"| Avg prompt tokens | {s.get('avg_prompt_tokens') or 0:.0f} |",
              f"| Avg completion tokens | {s.get('avg_completion_tokens') or 0:.0f} |"]
    if any(x.get("tokens_estimated") for x in results):
        lines.append("| Note | some token counts are estimated (characters / 4) |")
    if s.get("judge_tokens"):
        lines.append(f"| Judge tokens (total) | {s['judge_tokens']} |")
    if s.get("errors"):
        lines.append(f"| Errors | {s['errors']} |")
    lines.append("")

    failures = [x for x in results if not x.get("passed")]
    lines += [f"## Failures ({len(failures)})", ""]
    if not failures:
        lines += ["None.", ""]
    for x in failures:
        lines += [f"### {x['id']} ({x['category'].replace('_', '-')}, asked as {x.get('user', '?')})", "",
                  f"- **Question:** {cell(x['question'], 300)}",
                  f"- **Why it failed:** {cell('; '.join(x.get('fail_reasons') or [x.get('error', '')]), 400)}"]
        if "answer" in x:
            lines.append(f"- **Answer:** {cell(x['answer'], 400)}")
        if x.get("retrieval"):
            lines.append(f"- **Expected page rank:** {x['retrieval'].get('first_rank') or 'not retrieved'}")
        lines.append(f"- **Retrieved pages:** {', '.join(x.get('retrieved_pages', [])) or 'none'}; "
                     f"**cited:** {', '.join(x.get('cited_pages', [])) or 'none'}")
        if x.get("correctness", {}).get("reason"):
            lines.append(f"- **Judge:** {cell(x['correctness']['reason'], 300)}")
        prev = _previous_case(baseline, x["id"])
        if prev is not None:
            lines.append(f"- **Previous run:** {'passed' if prev.get('passed') else 'failed'}")
        lines.append("")

    if baseline:
        changed = [(x["id"], _previous_case(baseline, x["id"]), x) for x in results]
        flips = [(cid, p, x) for cid, p, x in changed if p is not None and bool(p.get("passed")) != bool(x.get("passed"))]
        lines += ["## Changes since the previous run", ""]
        if flips:
            lines += [f"- {cid}: {'now passes' if x.get('passed') else '**now fails**'}" for cid, _, x in flips]
        else:
            lines.append("No case changed result.")
        lines.append("")

    lines += ["## All cases", "",
              f"| Case | Category | User | Result | Expected page rank (top {k}) | Cited | Latency |",
              "|---|---|---|---|---|---|---|"]
    for x in results:
        rank = x.get("retrieval", {}).get("first_rank") if x.get("retrieval") else None
        rank_text = "-" if not x.get("retrieval") else (str(rank) if rank else "missed")
        lines.append(f"| {x['id']} | {x['category'].replace('_', '-')} | {x.get('user', '')} | "
                     f"{'pass' if x.get('passed') else '**fail**'} | {rank_text} | "
                     f"{', '.join(x.get('cited_pages', [])) or '-'} | {x.get('latency_s', 0):.1f} s |")
    lines.append("")
    return "\n".join(lines)


def _previous_case(baseline: Optional[dict], case_id: str) -> Optional[dict]:
    if not baseline:
        return None
    return next((r for r in baseline.get("results", []) if r["id"] == case_id), None)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    path = Path(sys.argv[1])
    run = json.loads(path.read_text())
    base = Path(sys.argv[2]) if len(sys.argv) > 2 else previous_run(path.parent)
    out = path.parent / "report.md"
    out.write_text(render(run, json.loads(base.read_text()) if base else None))
    print(f"Wrote {out}")
