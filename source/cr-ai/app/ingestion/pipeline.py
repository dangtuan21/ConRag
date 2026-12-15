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
            restrictions: dict[str, dict] = {}
            for p in pages:
                try:
                    page = self.client.get_page(p["id"])
                    self._index_page(page, space, mapping, space_acl, tree, restrictions, stats)
                except ConfluenceError as exc:
                    stats.errors.append(f"page {p['id']}: {exc}")
            for page_id in self.store.list_page_ids(space["key"]) - set(tree):
                stats.chunks_deleted += self.store.delete_page(page_id)
                stats.pages_deleted += 1
        return stats.as_dict()

    def ingest_page(self, page_id: str) -> dict:
        """Index one page (used for webhook events). A page that no longer exists is removed.

        If the page's restrictions, title or position changed, its indexed descendants are
        re-checked too: they inherit its read restrictions and carry its title in their breadcrumb.
        """
        stats = Stats()
        self.store.ensure_index(self.embedder.dimension)
        tree: dict = {}
        restrictions: dict[str, dict] = {}
        if self._ingest_one(page_id, tree, restrictions, stats):
            for child_id in sorted(self._descendant_ids(page_id)):
                self._ingest_one(child_id, tree, restrictions, stats)
        return stats.as_dict()

    def _descendant_ids(self, page_id: str) -> set[str]:
        """Descendants we hold in the index plus those Confluence has now (e.g. a subtree that was
        just moved back into a mapped space, which the index no longer has)."""
        ids = self.store.list_descendant_ids(page_id)
        try:
            ids |= set(self.client.iter_descendant_ids(page_id))
        except NotFound:
            pass
        return ids

    def _ingest_one(self, page_id: str, tree: dict, restrictions: dict, stats: Stats) -> bool:
        """Indexes or removes one page; returns True if what its descendants inherit may have changed."""
        try:
            page = self.client.get_page(page_id)
        except NotFound:
            deleted = self.store.delete_page(page_id)
            stats.chunks_deleted += deleted
            stats.pages_deleted += 1 if deleted else 0
            return False
        space = next((s for s in self.client.list_spaces(self.registry.keys())
                      if s["id"] == page["spaceId"]), None)
        mapping = self.registry.get(space["key"]) if space else None
        if not mapping:
            # Not (or no longer) in a mapped space, e.g. moved to an unmapped one: drop what we hold.
            # Its subtree moved with it, so returning True makes ingest_page re-check the descendants.
            deleted = self.store.delete_page(page_id)
            stats.chunks_deleted += deleted
            stats.pages_deleted += 1 if deleted else 0
            stats.pages_skipped += 0 if deleted else 1
            return bool(deleted)
        space_acl = self.client.get_space_read_acl(space["id"])
        return self._index_page(page, space, mapping, space_acl, tree, restrictions, stats)

    def delete_page(self, page_id: str) -> dict:
        stats = Stats()
        deleted = self.store.delete_page(page_id)
        if deleted:
            stats.pages_deleted = 1
            stats.chunks_deleted = deleted
        return stats.as_dict()

    # ---- internals ----

    def _ancestors(self, page: dict, tree: dict) -> list[tuple[str, str]]:
        """(id, title) of each ancestor, root first."""
        chain: list[tuple[str, str]] = []
        parent = page.get("parentId")
        while parent and len(chain) < 10:
            if parent not in tree:
                try:
                    p = self.client.get_page(parent, body=False, labels=False)
                except NotFound:
                    break
                tree[parent] = (p["title"], p.get("parentId"))
            title, next_parent = tree[parent]
            chain.insert(0, (parent, title))
            parent = next_parent
        return chain

    def _read_restrictions(self, page_id: str, cache: dict) -> dict:
        if page_id not in cache:
            cache[page_id] = self.client.get_page_read_restrictions(page_id)
        return cache[page_id]

    def _effective_acl(self, page_id: str, ancestor_ids: list[str], space_acl: dict, cache: dict) -> dict:
        """Who can read a page: Confluence requires passing the read restriction of the page AND of
        every restricted ancestor. Each level is "any of these groups or users", and the index stores
        one such list, so the levels are intersected: a group or user is kept only if it is named at
        every restricted level. This never grants more than Confluence does; it can deny a user who
        passes different levels by different routes (e.g. by group at one, by name at another)."""
        levels = [r for r in (self._read_restrictions(pid, cache) for pid in [*ancestor_ids, page_id])
                  if r["groups"] or r["users"]]
        if not levels:
            return space_acl
        groups = set(levels[0]["groups"])
        users = set(levels[0]["users"])
        for level in levels[1:]:
            groups &= set(level["groups"])
            users &= set(level["users"])
        return {"groups": groups, "users": users}

    def _index_page(self, page: dict, space: dict, mapping: SpaceMapping, space_acl: dict,
                    tree: dict, restrictions: dict, stats: Stats) -> bool:
        page_id = page["id"]
        title = page["title"]
        markdown = MarkdownConverter(self.client.get_user_name).convert(page["body"]["storage"]["value"])
        raw_chunks = chunk_markdown(markdown, self.settings.chunk_min_tokens,
                                    self.settings.chunk_max_tokens, self.settings.chunk_overlap_tokens)

        chain = self._ancestors(page, tree)
        ancestor_ids = [pid for pid, _ in chain]
        ancestors = [t for _, t in chain]
        acl = self._effective_acl(page_id, ancestor_ids, space_acl, restrictions)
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
            "ancestor_ids": ancestor_ids,
        }

        existing = {c.chunk_id: c for c in self.store.get_page_chunks(page_id)}
        old = next(iter(existing.values()), None)
        inherited_changed = old is None or (
            (old.title, old.ancestor_ids, old.acl_groups, old.acl_users)
            != (title, ancestor_ids, base_meta["acl_groups"], base_meta["acl_users"]))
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
        return inherited_changed
