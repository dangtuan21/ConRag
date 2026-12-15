from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Optional


@dataclass
class IndexedChunk:
    chunk_id: str
    page_id: str
    ordinal: int
    page_version: int
    title: str
    breadcrumb: list[str]
    space_key: str
    project_id: str
    project_name: str
    team_id: str
    author_id: str
    author_name: str
    last_modified: str
    labels: list[str]
    url: str
    acl_groups: list[str]
    acl_users: list[str]
    header: str
    section: str
    section_anchor: str
    text: str
    content_hash: str
    meta_hash: str
    embedding_model: str
    embedding: Optional[list[float]] = None
    ancestor_ids: list[str] = field(default_factory=list)  # root first; finds descendants to re-check

    def to_doc(self, with_embedding: bool = True) -> dict:
        doc = asdict(self)
        if not with_embedding:
            doc.pop("embedding")
        return doc

    @classmethod
    def from_doc(cls, doc: dict) -> "IndexedChunk":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in doc.items() if k in names})


@dataclass
class Hit:
    chunk: IndexedChunk
    score: float


@dataclass
class SearchFilter:
    """Project scope plus ACL. A chunk is visible if it shares a group with the user or lists the user."""
    acl_groups: list[str]
    acl_user: Optional[str] = None
    project_ids: Optional[list[str]] = None

    def allows(self, chunk: IndexedChunk) -> bool:
        if self.project_ids and chunk.project_id not in self.project_ids:
            return False
        if set(chunk.acl_groups) & set(self.acl_groups):
            return True
        return bool(self.acl_user and self.acl_user in chunk.acl_users)


@dataclass
class UserContext:
    id: Optional[str] = None
    groups: list[str] = field(default_factory=list)
