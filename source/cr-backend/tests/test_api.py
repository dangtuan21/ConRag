import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth import make_token, read_token
from app.config import Settings
from app.main import create_app

PROJECTS = [{"project_id": "phoenix", "name": "Project Phoenix", "team_id": "team-payments",
             "space_key": "PHX", "aliases": []}]


def fake_cr_ai(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/projects":
            return httpx.Response(200, json=PROJECTS)
        if request.url.path == "/ask":
            seen.append(json.loads(request.content))
            events = [
                {"type": "token", "text": "Refunds are supported "},
                {"type": "token", "text": "for 180 days [1]."},
                {"type": "citations", "found": True, "citations": [
                    {"n": 1, "title": "Phoenix FAQ",
                     "url": "https://acme.atlassian.net/wiki/spaces/PHX/pages/100007/Phoenix+FAQ#x"}]},
                {"type": "done"},
            ]
            body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
            return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


@pytest.fixture
def seen():
    return []


@pytest.fixture
def client(seen, tmp_path):
    users = tmp_path / "users.yaml"
    users.write_text("users:\n  - email: Sofia@acme.example.com\n    name: Sofia\n"
                     "    account_id: '712020:sofia'\n    groups: [payments]\n")
    settings = Settings(users_file=users, session_secret="s" * 32,
                        citation_url_rewrite="https://acme.atlassian.net/wiki=http://localhost:8090/wiki",
                        frontend_dist=tmp_path / "missing")
    with TestClient(create_app(settings, transport=fake_cr_ai(seen))) as c:
        yield c


def login(client):
    return client.post("/api/auth/login", json={"email": "sofia@ACME.example.com"})


def parse_sse(text):
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


def test_requires_login(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/ask", json={"question": "hi"}).status_code == 401


def test_rejects_email_not_on_allow_list(client):
    assert client.post("/api/auth/login", json={"email": "eve@evil.example"}).status_code == 401


def test_login_me_logout(client):
    assert login(client).json()["name"] == "Sofia"
    assert client.get("/api/auth/me").json()["groups"] == ["payments"]
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_projects_proxied(client):
    login(client)
    assert client.get("/api/projects").json() == PROJECTS


def test_ask_streams_and_passes_user_and_rewrites_citations(client, seen):
    login(client)
    resp = client.post("/api/ask", json={"question": "Refunds?", "project_id": "phoenix"})
    events = parse_sse(resp.text)
    assert [e["type"] for e in events] == ["token", "token", "citations", "done"]
    assert events[2]["citations"][0]["url"] == \
        "http://localhost:8090/wiki/spaces/PHX/pages/100007/Phoenix+FAQ#x"
    assert seen[0]["user"] == {"id": "712020:sofia", "groups": ["payments"]}
    assert seen[0]["project_id"] == "phoenix"


def test_ask_reports_unreachable_ai(tmp_path):
    users = tmp_path / "users.yaml"
    users.write_text("users:\n  - email: a@b.c\n")

    def down(request):
        raise httpx.ConnectError("refused")

    settings = Settings(users_file=users, frontend_dist=tmp_path / "missing")
    with TestClient(create_app(settings, transport=httpx.MockTransport(down))) as c:
        c.post("/api/auth/login", json={"email": "a@b.c"})
        events = parse_sse(c.post("/api/ask", json={"question": "x"}).text)
        assert events == [{"type": "error", "message": "The ConRAG AI service is not reachable."}]


def test_demo_password(tmp_path):
    users = tmp_path / "users.yaml"
    users.write_text("users:\n  - email: a@b.c\n")
    settings = Settings(users_file=users, demo_password="pw", frontend_dist=tmp_path / "missing")
    with TestClient(create_app(settings)) as c:
        assert c.post("/api/auth/login", json={"email": "a@b.c"}).status_code == 401
        assert c.post("/api/auth/login", json={"email": "a@b.c", "password": "pw"}).status_code == 200


def test_token_signature_and_expiry():
    token = make_token("k", "a@b.c", hours=1, now=1000)
    assert read_token("k", token, now=1001) == "a@b.c"
    assert read_token("other", token, now=1001) is None
    assert read_token("k", token, now=1000 + 3601) is None
    assert read_token("k", token[:-2] + "xx", now=1001) is None
