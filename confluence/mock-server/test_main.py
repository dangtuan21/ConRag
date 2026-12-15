import pytest
from fastapi.testclient import TestClient

from main import app, group_id

AUTH = {"Authorization": "Bearer test"}
PHX = "5001"


@pytest.fixture(autouse=True)
def client():
    with TestClient(app) as c:
        c.post("/sim/reset")
        yield c


def get(client, path, **params):
    return client.get(path, headers=AUTH, params=params)


def test_requires_authorization(client):
    assert client.get("/wiki/api/v2/spaces").status_code == 401
    assert get(client, "/wiki/api/v2/spaces").status_code == 200


def test_cursor_pagination_walks_all_pages(client):
    seen, url = [], f"/wiki/api/v2/spaces/{PHX}/pages?limit=4&body-format=storage"
    while url:
        data = client.get(url, headers=AUTH).json()
        seen += [p["id"] for p in data["results"]]
        assert all("body" in p for p in data["results"])
        url = data["_links"].get("next")
    assert len(seen) == 15 and len(set(seen)) == 15


def test_page_detail_and_labels(client):
    page = get(client, "/wiki/api/v2/pages/100004", **{"body-format": "storage", "include-labels": "true"}).json()
    assert page["version"]["number"] == 12
    assert "October 21, 2025" in page["body"]["storage"]["value"]
    assert [l["name"] for l in page["labels"]["results"]] == ["release", "schedule", "authoritative"]


def test_restrictions_and_membership(client):
    restricted = get(client, "/wiki/rest/api/content/100009/restriction/byOperation").json()
    assert restricted["read"]["restrictions"]["group"]["results"][0]["name"] == "payments-leads"
    open_page = get(client, "/wiki/rest/api/content/100001/restriction/byOperation").json()
    assert open_page["read"]["restrictions"]["group"]["size"] == 0
    members = get(client, "/wiki/rest/api/group/payments-leads/membership").json()["results"]
    assert {m["displayName"] for m in members} == {"Rachel Kim", "Linh Tran", "Marcus Webb", "Daniel Okafor"}


def test_edit_bumps_version_and_records_event(client):
    client.post("/sim/pages/100007/edit", json={"body": "<p>new</p>"})
    page = get(client, "/wiki/api/v2/pages/100007", **{"body-format": "storage"}).json()
    assert page["version"]["number"] == 7
    assert page["body"]["storage"]["value"] == "<p>new</p>"
    assert client.get("/sim/events").json()[-1]["eventType"] == "page_updated"


def test_delete_hides_page(client):
    client.post("/sim/pages/100008/delete")
    assert get(client, "/wiki/api/v2/pages/100008").status_code == 404
    ids = [p["id"] for p in get(client, f"/wiki/api/v2/spaces/{PHX}/pages", limit=50).json()["results"]]
    assert "100008" not in ids
    assert client.get("/sim/events").json()[-1]["eventType"] == "page_removed"


def test_fault_injection_expires(client):
    client.post("/sim/faults", json={"mode": "429", "count": 1})
    first = get(client, "/wiki/api/v2/spaces")
    assert first.status_code == 429 and first.headers["Retry-After"] == "1"
    assert get(client, "/wiki/api/v2/spaces").status_code == 200


def test_browser_view_renders_page_without_token(client):
    resp = client.get("/wiki/spaces/PHX/pages/100007/Phoenix+FAQ")
    assert resp.status_code == 200
    assert resp.text.count("Phoenix FAQ</h1>") == 1
    assert 'id="PhoenixFAQ-HowdoIgetsandboxaccess"' in resp.text
    assert "@Daniel Okafor" in resp.text
    assert "ac:" not in resp.text
    assert client.get("/wiki/spaces/PHX/pages/999999").status_code == 404


def test_group_ids_differ_from_names_and_resolve_by_id(client):
    group = get(client, "/wiki/rest/api/group").json()["results"][0]
    assert group["id"] != group["name"]
    assert get(client, "/wiki/rest/api/group/by-id", id=group["id"]).json()["name"] == group["name"]
    assert get(client, "/wiki/rest/api/group/by-id", id="nope").status_code == 404
    perms = get(client, f"/wiki/api/v2/spaces/{PHX}/permissions").json()["results"]
    assert {p["principal"]["id"] for p in perms} == {group_id("all-employees")}


def test_move_carries_subtree_and_fires_one_event(client):
    assert client.post("/sim/pages/100002/move", json={"spaceKey": "ARC"}).status_code == 200
    archived = [p["id"] for p in get(client, "/wiki/api/v2/spaces/5003/pages", limit=50).json()["results"]]
    assert set(archived) == {"100002", "100005", "100010", "100011", "100012"}
    assert [e["eventType"] for e in client.get("/sim/events").json()] == ["page_moved"]
    assert client.post("/sim/pages/100001/move", json={"parentId": "100002"}).status_code == 400


def test_descendants_lists_the_whole_subtree(client):
    items = get(client, "/wiki/api/v2/pages/100001/descendants", limit=100).json()["results"]
    assert "100013" in {i["id"] for i in items}  # grandchild via 100004
    assert {i["depth"] for i in items} == {1, 2}
