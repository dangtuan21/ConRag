from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field

from app.config import Settings
from app.confluence.client import ConfluenceClient, ConfluenceError, NotFound
from app.index.store import IndexStore
from app.ingestion.chunker import chunk_markdown
from app.ingestion.converter import MarkdownConverter
from app.models import IndexedChunk
from app.providers.embedder import Embedder
from app.registry import Registry, SpaceMapping


@dataclass
class Stats:
    pages: int = 0
    chunks_embedded: int = 0
    chunks_reused: int = 0
    chunks_metadata_updated: int = 0
    chunks_deleted: int = 0
    pages_deleted: int = 0
    pages_skipped: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class IngestionPipeline:
    """Confluence -> Markdown -> chunks -> embeddings -> index (FR-ING-1 to 4, 6, 7, 9; FR-CHK-1, 3, 4)."""

    def __init__(self, client: ConfluenceClient, registry: Registry, embedder: Embedder,
                 store: IndexStore, settings: Settings):
        self.client = client
        self.registry = registry
        self.embedder = embedder
        self.store = store
        self.settings = settings

    # ---- entry points ----

    def crawl(self) -> dict:
        """Full crawl of every mapped space; also removes indexed pages that no longer exist."""
        stats = Stats()
        self.store.ensure_index(self.embedder.dimension)
        for space in self.client.list_spaces(self.registry.keys()):
            mapping = self.registry.get(space["key"])
            if not mapping:
                continue
            pages = list(self.client.iter_pages(space["id"]))
            tree = {p["id"]: (p["title"], p.get("parentId")) for p in pages}
            space_acl = self.client.get_space_read_acl(space["id"])
            for p in pages:
                try:
                    page = self.client.get_page(p["id"])
                    self._index_page(page, space, mapping, space_acl, tree, stats)
                except ConfluenceError as exc:
                    stats.errors.append(f"page {p['id']}: {exc}")
            for page_id in self.store.list_page_ids(space["key"]) - set(tree):
                stats.chunks_deleted += self.store.delete_page(page_id)
                stats.pages_deleted += 1
        return stats.as_dict()

    def ingest_page(self, page_id: str) -> dict:
        """Index one page (used for webhook events). A page that no longer exists is removed."""
        stats = Stats()
        self.store.ensure_index(self.embedder.dimension)
        try:
            page = self.client.get_page(page_id)
        except NotFound:
            return self.delete_page(page_id)
        space = next((s for s in self.client.list_spaces(self.registry.keys())
                      if s["id"] == page["spaceId"]), None)
        mapping = self.registry.get(space["key"]) if space else None
        if not mapping:
            stats.pages_skipped += 1
            return stats.as_dict()
        space_acl = self.client.get_space_read_acl(space["id"])
        self._index_page(page, space, mapping, space_acl, {}, stats)
        return stats.as_dict()

    def delete_page(self, page_id: str) -> dict:
        stats = Stats()
        deleted = self.store.delete_page(page_id)
        if deleted:
            stats.pages_deleted = 1
            stats.chunks_deleted = deleted
        return stats.as_dict()

    # ---- internals ----

    def _ancestors(self, page: dict, tree: dict) -> list[str]:
        names: list[str] = []
        parent = page.get("parentId")
        while parent and len(names) < 10:
            if parent not in tree:
                try:
                    p = self.client.get_page(parent, body=False, labels=False)
                except NotFound:
                    break
                tree[parent] = (p["title"], p.get("parentId"))
            title, parent = tree[parent]
            names.insert(0, title)
        return names

    def _index_page(self, page: dict, space: dict, mapping: SpaceMapping, space_acl: dict,
                    tree: dict, stats: Stats) -> None:
        page_id = page["id"]
        title = page["title"]
        markdown = MarkdownConverter(self.client.get_user_name).convert(page["body"]["storage"]["value"])
        raw_chunks = chunk_markdown(markdown, self.settings.chunk_min_tokens,
                                    self.settings.chunk_max_tokens, self.settings.chunk_overlap_tokens)

        restrictions = self.client.get_page_read_restrictions(page_id)
        acl = restrictions if restrictions["groups"] or restrictions["users"] else space_acl
        ancestors = self._ancestors(page, tree)
        base_meta = {
            "page_id": page_id,
            "page_version": page["version"]["number"],
            "title": title,
            "breadcrumb": ancestors,
            "space_key": space["key"],
            "project_id": mapping.project_id,
            "project_name": mapping.project_name,
            "team_id": mapping.team_id,
            "author_id": page["authorId"],
            "author_name": self.client.get_user_name(page["authorId"]),
            "last_modified": page["version"]["createdAt"],
            "labels": [label["name"] for label in page.get("labels", {}).get("results", [])],
            "url": f"{self.client.web_base}{page['_links']['webui']}",
            "acl_groups": sorted(acl["groups"]),
            "acl_users": sorted(acl["users"]),
        }

        existing = {c.chunk_id: c for c in self.store.get_page_chunks(page_id)}
        wanted: list[IndexedChunk] = []
        used_ids: set[str] = set()
        for ordinal, raw in enumerate(raw_chunks):
            parts = [mapping.project_name]
            if space["name"] != mapping.project_name:
                parts.append(space["name"])
            parts += ancestors + [title]
            if raw.section and raw.section != title:
                parts.append(raw.section)
            header = " > ".join(parts)
            content_hash = _sha(f"{header}\n{raw.text}")
            chunk_id = f"{page_id}:{content_hash[:12]}"
            if chunk_id in used_ids:
                chunk_id = f"{chunk_id}-{ordinal}"
            used_ids.add(chunk_id)
            anchor = re.sub(r"[^\w-]", "", f"{title.replace(' ', '')}-{raw.section.replace(' ', '')}") \
                if raw.section else ""
            meta_hash = _sha(json.dumps([base_meta, ordinal, raw.section], sort_keys=True))
            wanted.append(IndexedChunk(
                chunk_id=chunk_id, ordinal=ordinal, header=header, section=raw.section,
                section_anchor=anchor, text=raw.text, content_hash=content_hash, meta_hash=meta_hash,
                embedding_model=self.embedder.model_id, **base_meta))

        to_embed: list[IndexedChunk] = []
        to_upsert: list[IndexedChunk] = []
        for chunk in wanted:
            prev = existing.get(chunk.chunk_id)
            if prev and prev.embedding and prev.embedding_model == self.embedder.model_id:
                chunk.embedding = prev.embedding
                if prev.meta_hash == chunk.meta_hash:
                    stats.chunks_reused += 1
                else:
                    to_upsert.append(chunk)
                    stats.chunks_metadata_updated += 1
            else:
                to_embed.append(chunk)
        if to_embed:
            vectors = self.embedder.embed_documents([f"{c.header}\n{c.text}" for c in to_embed])
            for chunk, vector in zip(to_embed, vectors):
                chunk.embedding = vector
            stats.chunks_embedded += len(to_embed)
            to_upsert += to_embed
        self.store.upsert(to_upsert)

        stale = [cid for cid in existing if cid not in used_ids]
        self.store.delete_chunks(stale)
        stats.chunks_deleted += len(stale)
        stats.pages += 1
