from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class SpaceMapping:
    space_key: str
    project_id: str
    project_name: str
    team_id: str
    aliases: list[str] = field(default_factory=list)


class Registry:
    """Maps a Confluence space to its project and owning team (FR-ING-3)."""

    def __init__(self, mappings: list[SpaceMapping]):
        self._by_space = {m.space_key: m for m in mappings}

    @classmethod
    def load(cls, path: Path) -> "Registry":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls([
            SpaceMapping(
                space_key=key,
                project_id=v["project_id"],
                project_name=v.get("project_name", v["project_id"]),
                team_id=v["team_id"],
                aliases=v.get("aliases", []),
            )
            for key, v in (data.get("spaces") or {}).items()
        ])

    def keys(self) -> list[str]:
        return list(self._by_space)

    def get(self, space_key: str) -> SpaceMapping | None:
        return self._by_space.get(space_key)

    def projects(self) -> list[dict]:
        return [
            {"project_id": m.project_id, "name": m.project_name, "team_id": m.team_id,
             "space_key": m.space_key, "aliases": m.aliases}
            for m in self._by_space.values()
        ]
