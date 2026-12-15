"""Phase 1 login: an allow-list of emails (users.yaml) and a signed session cookie.

SSO (OIDC) replaces the allow-list in Phase 2; the rest of the backend only uses `User`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import yaml

COOKIE_NAME = "conrag_session"


@dataclass(frozen=True)
class User:
    email: str
    name: str
    account_id: str = ""
    groups: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return asdict(self)

    def for_cr_ai(self) -> dict:
        """The identity cr-ai filters on: Confluence account id (falls back to email) and groups."""
        return {"id": self.account_id or self.email, "groups": list(self.groups)}


class AllowList:
    def __init__(self, users: list[User]):
        self._by_email = {u.email.lower(): u for u in users}

    @classmethod
    def load(cls, path: Path) -> "AllowList":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls([
            User(email=u["email"].strip(), name=u.get("name") or u["email"],
                 account_id=str(u.get("account_id") or ""), groups=list(u.get("groups") or []))
            for u in data.get("users") or []
        ])

    def get(self, email: str) -> Optional[User]:
        return self._by_email.get(email.strip().lower())

    def __len__(self) -> int:
        return len(self._by_email)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(secret: str, payload: str) -> str:
    return _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())


def make_token(secret: str, email: str, hours: float, now: Optional[float] = None) -> str:
    payload = _b64(json.dumps({"email": email, "exp": int((now or time.time()) + hours * 3600)}).encode())
    return f"{payload}.{_sign(secret, payload)}"


def read_token(secret: str, token: str, now: Optional[float] = None) -> Optional[str]:
    """Returns the email in a valid, unexpired token, else None."""
    payload, _, signature = (token or "").partition(".")
    if not payload or not hmac.compare_digest(signature, _sign(secret, payload)):
        return None
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if data.get("exp", 0) < (now or time.time()):
        return None
    return data.get("email")
