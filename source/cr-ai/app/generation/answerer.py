from __future__ import annotations

import re
from typing import Iterator, Optional

from app.generation.prompt import NOT_FOUND, SYSTEM_PROMPT, build_prompt
from app.models import Hit, UserContext
from app.providers.llm import LLM
from app.retrieval.retriever import Retriever

CITATION_RE = re.compile(r"\[(\d+)\]")


def citation_for(n: int, hit: Hit) -> dict:
    c = hit.chunk
    url = f"{c.url}#{c.section_anchor}" if c.section_anchor else c.url
    return {"n": n, "title": c.title, "url": url, "page_id": c.page_id, "project_id": c.project_id,
            "space_key": c.space_key, "section": c.section, "last_modified": c.last_modified,
            "score": round(hit.score, 4)}


def debug_event(trace: dict, hits: list[Hit], usage: dict, prompt: str) -> dict:
    return {"type": "debug",
            "retrieved": [{"rank": i, "page_id": h.chunk.page_id, "title": h.chunk.title,
                           "section": h.chunk.section, "score": round(h.score, 4), "text": h.chunk.text}
                          for i, h in enumerate(hits, 1)],
            "candidates": trace.get("candidates", []),
            "usage": {"prompt_tokens": usage.get("prompt_tokens"),
                      "completion_tokens": usage.get("completion_tokens"),
                      "prompt_chars": len(prompt)}}


class Answerer:
    """Grounded, cited answers (FR-GEN-1, FR-GEN-2). Yields token, citations and done events."""

    def __init__(self, retriever: Retriever, llm: LLM):
        self.retriever = retriever
        self.llm = llm

    def ask(self, question: str, project_id: Optional[str] = None,
            user: Optional[UserContext] = None, debug: bool = False) -> Iterator[dict]:
        """With `debug`, also yields a `debug` event (retrieved chunks, candidates, token usage) for evaluation."""
        trace: Optional[dict] = {} if debug else None
        hits = self.retriever.retrieve(question, project_id, user, trace=trace)
        if not hits:
            yield {"type": "token", "text": NOT_FOUND}
            yield {"type": "citations", "found": False, "citations": []}
            if debug:
                yield debug_event(trace, hits, {}, "")
            yield {"type": "done"}
            return

        parts: list[str] = []
        prompt = build_prompt(question, hits)
        usage: dict = {}
        stream = self.llm.stream(SYSTEM_PROMPT, prompt, usage=usage) if debug else self.llm.stream(SYSTEM_PROMPT, prompt)
        for piece in stream:
            parts.append(piece)
            yield {"type": "token", "text": piece}

        cited: list[int] = []
        for match in CITATION_RE.findall("".join(parts)):
            n = int(match)
            if 1 <= n <= len(hits) and n not in cited:
                cited.append(n)
        yield {"type": "citations", "found": bool(cited),
               "citations": [citation_for(n, hits[n - 1]) for n in cited]}
        if debug:
            yield debug_event(trace, hits, usage, SYSTEM_PROMPT + prompt)
        yield {"type": "done"}
