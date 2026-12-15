from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    cr_ai_url: str = "http://127.0.0.1:8000"
    users_file: Path = ROOT / "users.yaml"
    session_secret: str = field(default_factory=lambda: secrets.token_hex(32), repr=False)
    session_hours: float = 12.0
    demo_password: str = field(default="", repr=False)
    citation_url_rewrite: str = ""  # "from=to"
    cookie_secure: bool = False
    frontend_dist: Path = ROOT.parent / "cr-frontend" / "dist"

    @classmethod
    def from_env(cls) -> "Settings":
        d = cls()
        return cls(
            cr_ai_url=os.environ.get("CR_AI_URL", d.cr_ai_url).rstrip("/"),
            users_file=Path(os.environ.get("USERS_FILE", d.users_file)),
            session_secret=os.environ.get("SESSION_SECRET") or d.session_secret,
            session_hours=float(os.environ.get("SESSION_HOURS", d.session_hours)),
            demo_password=os.environ.get("DEMO_PASSWORD", ""),
            citation_url_rewrite=os.environ.get("CITATION_URL_REWRITE", ""),
            cookie_secure=_bool(os.environ.get("COOKIE_SECURE", "false")),
            frontend_dist=Path(os.environ.get("FRONTEND_DIST", d.frontend_dist)),
        )

    def rewrite_url(self, url: str) -> str:
        src, sep, dst = self.citation_url_rewrite.partition("=")
        if sep and src and url.startswith(src):
            return dst + url[len(src):]
        return url
