from __future__ import annotations

import re
from dataclasses import dataclass

from app.textutil import count_tokens

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass
class Block:
    kind: str  # heading | code | table | text
    text: str
    level: int = 0


@dataclass
class RawChunk:
    text: str
    tokens: int
    path: list[str]
    first_of_section: bool

    @property
    def section(self) -> str:
        return self.path[-1] if self.path else ""


def parse_blocks(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    buf: list[str] = []
    in_fence = False

    def flush() -> None:
        text = "\n".join(buf).strip("\n")
        buf.clear()
        if text.strip():
            kind = "code" if text.startswith("```") else "table" if text.startswith("|") else "text"
            blocks.append(Block(kind, text))

    for line in markdown.splitlines():
        stripped = line.strip()
        if in_fence:
            buf.append(line)
            if stripped.startswith("```"):
                in_fence = False
                flush()
            continue
        if stripped.startswith("```"):
            flush()
            buf.append(line)
            in_fence = True
            continue
        match = HEADING_RE.match(line)
        if match:
            flush()
            blocks.append(Block("heading", line.strip(), len(match.group(1))))
        elif not stripped:
            flush()
        else:
            buf.append(line)
    flush()
    return blocks


def build_sections(blocks: list[Block]) -> list[tuple[list[str], list[Block]]]:
    """Split on H1-H3. Deeper headings stay inside their section."""
    sections: list[tuple[list[str], list[Block]]] = []
    stack: list[tuple[int, str]] = []
    current: tuple[list[str], list[Block]] | None = None
    for block in blocks:
        if block.kind == "heading" and block.level <= 3:
            title = HEADING_RE.match(block.text).group(2)
            stack = [(lvl, t) for lvl, t in stack if lvl < block.level] + [(block.level, title)]
            current = ([t for _, t in stack], [block])
            sections.append(current)
        else:
            if current is None:
                current = ([], [])
                sections.append(current)
            current[1].append(block)
    return sections


def split_text(text: str, max_tokens: int) -> list[str]:
    parts: list[str] = []
    cur = ""
    for sentence in SENTENCE_RE.split(text):
        while count_tokens(sentence) > max_tokens:
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(sentence[: max_tokens * 4])
            sentence = sentence[max_tokens * 4:]
        if cur and count_tokens(cur) + count_tokens(sentence) > max_tokens:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {sentence}".strip()
    if cur:
        parts.append(cur)
    return parts


def _overlap_tail(pieces: list[tuple[str, int, str]], overlap_tokens: int) -> str:
    for text, _, kind in reversed(pieces):
        if kind != "text":
            continue
        tail: list[str] = []
        total = 0
        for sentence in reversed(SENTENCE_RE.split(text)):
            total += count_tokens(sentence)
            if tail and total > overlap_tokens:
                break
            tail.insert(0, sentence)
        return " ".join(tail)
    return ""


def _pack_section(path: list[str], blocks: list[Block], max_tokens: int,
                  overlap_tokens: int) -> list[RawChunk]:
    pieces: list[tuple[str, int, str]] = []
    for block in blocks:
        tokens = count_tokens(block.text)
        if block.kind == "text" and tokens > max_tokens:
            pieces += [(part, count_tokens(part), "text") for part in split_text(block.text, max_tokens)]
        else:
            pieces.append((block.text, tokens, block.kind))

    chunks: list[list[tuple[str, int, str]]] = []
    cur: list[tuple[str, int, str]] = []
    cur_tokens = 0
    for piece in pieces:
        if cur and cur_tokens + piece[1] > max_tokens:
            carry: list[tuple[str, int, str]] = []
            while len(cur) > 1 and cur[-1][2] == "heading":
                carry.insert(0, cur.pop())
            chunks.append(cur)
            tail = _overlap_tail(cur, overlap_tokens) if piece[1] <= max_tokens else ""
            cur = ([(tail, count_tokens(tail), "text")] if tail else []) + carry
            cur_tokens = sum(p[1] for p in cur)
        cur.append(piece)
        cur_tokens += piece[1]
    if cur:
        chunks.append(cur)

    return [
        RawChunk("\n\n".join(p[0] for p in c), sum(p[1] for p in c), path, i == 0)
        for i, c in enumerate(chunks)
    ]


def chunk_markdown(markdown: str, min_tokens: int = 300, max_tokens: int = 800,
                   overlap_tokens: int = 80) -> list[RawChunk]:
    """Structure-aware chunking (FR-CHK-1, FR-CHK-3).

    Splits on H1-H3 headings, keeps tables and code blocks whole, adds overlap between chunks of
    the same section, and merges undersized sections forward up to max_tokens.
    """
    raw: list[RawChunk] = []
    for path, blocks in build_sections(parse_blocks(markdown)):
        raw += _pack_section(path, blocks, max_tokens, overlap_tokens)

    merged: list[RawChunk] = []
    i = 0
    while i < len(raw):
        chunk = raw[i]
        i += 1
        while (chunk.tokens < min_tokens and i < len(raw) and raw[i].first_of_section
               and chunk.tokens + raw[i].tokens <= max_tokens):
            heading_only = all(line.startswith("#") for line in chunk.text.splitlines() if line.strip())
            chunk = RawChunk(f"{chunk.text}\n\n{raw[i].text}", chunk.tokens + raw[i].tokens,
                             raw[i].path if heading_only else chunk.path, chunk.first_of_section)
            i += 1
        merged.append(chunk)
    return merged
