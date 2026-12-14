from __future__ import annotations

import html
import re
from typing import Callable, Optional

from bs4 import BeautifulSoup, NavigableString, Tag

HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
CONTAINERS = {"div", "span", "section", "ac:rich-text-body", "ac:layout", "ac:layout-section",
              "ac:layout-cell", "ac:task-list", "body"}
ADMONITIONS = {"info": "Info", "note": "Note", "warning": "Warning", "tip": "Tip"}
BLOCK_TAGS = set(HEADINGS) | CONTAINERS | {"p", "ul", "ol", "table", "pre", "blockquote", "hr",
                                           "ac:structured-macro"}
CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)


class MarkdownConverter:
    """Converts Confluence storage format (XHTML with ac:/ri: macros) to clean Markdown (FR-ING-4)."""

    def __init__(self, resolve_user: Optional[Callable[[str], str]] = None):
        self.resolve_user = resolve_user or (lambda account_id: account_id)

    def convert(self, xhtml: str) -> str:
        # Turn CDATA into escaped text so every HTML parser version reads code macros the same way.
        xhtml = CDATA_RE.sub(lambda m: html.escape(m.group(1), quote=False), xhtml)
        soup = BeautifulSoup(xhtml, "html.parser")
        blocks = [b for b in self._blocks(soup) if b.strip()]
        return "\n\n".join(blocks) + "\n"

    def _blocks(self, node: Tag) -> list[str]:
        blocks: list[str] = []
        inline: list[str] = []

        def flush() -> None:
            text = self._clean("".join(inline))
            if text:
                blocks.append(text)
            inline.clear()

        for child in node.children:
            if isinstance(child, Tag) and child.name in BLOCK_TAGS:
                flush()
                blocks.extend(self._block(child))
            else:
                inline.append(self._inline(child))
        flush()
        return blocks

    def _block(self, tag: Tag) -> list[str]:
        name = tag.name
        if name in HEADINGS:
            return [f"{'#' * HEADINGS[name]} {self._clean(self._inline_children(tag))}"]
        if name == "p":
            text = self._clean(self._inline_children(tag))
            return [text] if text else []
        if name in ("ul", "ol"):
            return ["\n".join(self._list(tag, 0))]
        if name == "table":
            return [self._table(tag)]
        if name == "pre":
            return [self._fence(tag.get_text(), "")]
        if name == "blockquote":
            inner = "\n\n".join(self._blocks(tag))
            return ["\n".join(f"> {line}" if line else ">" for line in inner.splitlines())]
        if name == "hr":
            return ["---"]
        if name == "ac:structured-macro":
            return self._macro_block(tag)
        return self._blocks(tag)

    def _macro_block(self, tag: Tag) -> list[str]:
        macro = tag.get("ac:name", "")
        if macro == "code":
            lang = self._param(tag, "language")
            title = self._param(tag, "title")
            body = tag.find("ac:plain-text-body")
            blocks = [f"**{title}**"] if title else []
            blocks.append(self._fence(body.get_text() if body else "", lang))
            return blocks
        body = tag.find("ac:rich-text-body")
        inner = self._blocks(body) if body else []
        if macro in ADMONITIONS and inner:
            text = "\n\n".join(inner)
            lines = [f"> **{ADMONITIONS[macro]}:** {text.splitlines()[0]}"] + [
                f"> {line}" if line else ">" for line in text.splitlines()[1:]]
            return ["\n".join(lines)]
        if macro in ("toc", "children", "pagetree"):
            return []
        if macro == "status":
            return [self._inline(tag)]
        return inner

    @staticmethod
    def _param(tag: Tag, name: str) -> str:
        param = tag.find("ac:parameter", attrs={"ac:name": name})
        return param.get_text().strip() if param else ""

    @staticmethod
    def _fence(code: str, lang: str) -> str:
        return f"```{lang}\n{code.strip(chr(10))}\n```"

    def _list(self, tag: Tag, depth: int) -> list[str]:
        lines: list[str] = []
        ordered = tag.name == "ol"
        index = 0
        for li in tag.find_all("li", recursive=False):
            index += 1
            marker = f"{index}." if ordered else "-"
            text_parts, nested = [], []
            for child in li.children:
                if isinstance(child, Tag) and child.name in ("ul", "ol"):
                    nested.append(child)
                else:
                    text_parts.append(self._inline(child))
            lines.append(f"{'  ' * depth}{marker} {self._clean(''.join(text_parts))}")
            for sub in nested:
                lines.extend(self._list(sub, depth + 1))
        return lines

    def _table(self, tag: Tag) -> str:
        rows = []
        for tr in tag.find_all("tr"):
            cells = [self._clean(self._inline_children(c)).replace("|", "\\|")
                     for c in tr.find_all(["th", "td"], recursive=False)]
            if cells:
                rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)

    def _inline_children(self, tag: Tag) -> str:
        return "".join(self._inline(c) for c in tag.children)

    def _inline(self, node) -> str:
        if isinstance(node, NavigableString):
            return str(node)
        name = node.name
        if name in ("strong", "b"):
            return self._wrap("**", node)
        if name in ("em", "i"):
            return self._wrap("*", node)
        if name == "code":
            return f"`{node.get_text()}`"
        if name in ("s", "del", "strike"):
            return self._wrap("~~", node)
        if name == "br":
            return " "
        if name == "a":
            text = self._clean(self._inline_children(node))
            href = node.get("href", "")
            return f"[{text}]({href})" if href and text else text
        if name == "time":
            return node.get("datetime", "")
        if name == "ac:link":
            return self._link(node)
        if name == "ac:structured-macro":
            if node.get("ac:name") == "status":
                title = self._param(node, "title")
                return f"[{title}]" if title else ""
            body = node.find("ac:rich-text-body")
            return self._inline_children(body) if body else ""
        if name in ("ac:emoticon", "ac:image", "ac:parameter", "ri:user", "ri:page"):
            return ""
        return self._inline_children(node)

    def _wrap(self, mark: str, node: Tag) -> str:
        text = self._clean(self._inline_children(node))
        return f"{mark}{text}{mark}" if text else ""

    def _link(self, node: Tag) -> str:
        user = node.find("ri:user")
        if user:
            return "@" + self.resolve_user(user.get("ri:account-id", ""))
        label = node.find(["ac:plain-text-link-body", "ac:link-body"])
        if label and label.get_text().strip():
            return label.get_text().strip()
        page = node.find("ri:page")
        if page:
            return page.get("ri:content-title", "")
        attachment = node.find("ri:attachment")
        return attachment.get("ri:filename", "") if attachment else ""

    @staticmethod
    def _clean(text: str) -> str:
        return re.sub(r"[ \t\r\n\xa0]+", " ", text).strip()
