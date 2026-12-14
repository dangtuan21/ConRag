"""Command line helper: `python -m app.cli crawl` or `python -m app.cli ask "question"`.

With the in-memory store the index is empty at start, so `ask` crawls first.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.config import Settings
from app.models import UserContext
from app.providers.llm import LLMError
from app.services import build_services


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("crawl")
    ask = sub.add_parser("ask")
    ask.add_argument("question")
    ask.add_argument("--project")
    ask.add_argument("--group", action="append", default=[], help="user group; repeatable")
    args = parser.parse_args(argv)

    services = build_services(Settings.from_env())
    if args.command == "crawl" or services.store.count() == 0:
        print(json.dumps(services.pipeline.crawl(), indent=2), file=sys.stderr)
    if args.command == "ask":
        user = UserContext(groups=args.group) if args.group else None
        try:
            for event in services.answerer.ask(args.question, args.project, user):
                if event["type"] == "token":
                    print(event["text"], end="", flush=True)
                elif event["type"] == "citations":
                    print()
                    for c in event["citations"]:
                        print(f"  [{c['n']}] {c['title']} - {c['url']}")
        except LLMError as exc:
            print(f"\nmodel call failed: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
