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


class Answerer:
    """Grounded, cited answers (FR-GEN-1, FR-GEN-2). Yields token, citations and done events."""

    def __init__(self, retriever: Retriever, llm: LLM):
        self.retriever = retriever
        self.llm = llm

    def ask(self, question: str, project_id: Optional[str] = None,
            user: Optional[UserContext] = None) -> Iterator[dict]:
        hits = self.retriever.retrieve(question, project_id, user)
        if not hits:
            yield {"type": "token", "text": NOT_FOUND}
            yield {"type": "citations", "found": False, "citations": []}
            yield {"type": "done"}
            return

        parts: list[str] = []
        for piece in self.llm.stream(SYSTEM_PROMPT, build_prompt(question, hits)):
            parts.append(piece)
            yield {"type": "token", "text": piece}

        cited: list[int] = []
        for match in CITATION_RE.findall("".join(parts)):
            n = int(match)
            if 1 <= n <= len(hits) and n not in cited:
                cited.append(n)
        yield {"type": "citations", "found": bool(cited),
               "citations": [citation_for(n, hits[n - 1]) for n in cited]}
        yield {"type": "done"}
