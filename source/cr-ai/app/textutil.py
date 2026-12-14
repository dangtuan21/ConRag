from __future__ import annotations

import re

TOKEN_RE = re.compile(r"\w+", re.UNICODE)

STOPWORDS = frozenset(
    "a an and are as at be but by do does for from had has have how i if in is it its of on or "
    "our that the their there these they this to was were what when where which who why will with "
    "you your can could should would about into than then so not no".split()
)


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def content_tokens(text: str) -> list[str]:
    return [t for t in tokenize(text) if t not in STOPWORDS]


def count_tokens(text: str) -> int:
    """Rough estimate (~4 characters per token); avoids a tokenizer dependency."""
    return max(1, round(len(text) / 4)) if text else 0
