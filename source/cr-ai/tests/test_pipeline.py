from app.ingestion.sync import job_from_event


def chunks_of(services, page_id):
    return services.store.get_page_chunks(page_id)


def apply_last_event(services, mock_http):
    event = mock_http.get("/sim/events").json()[-1]
    services.runner.submit(job_from_event(event))
    services.runner.drain()
    return services.runner.results[-1]["result"]


def test_crawl_indexes_all_pages_with_metadata_and_acl(crawled):
    assert crawled.stats["pages"] == 23 and crawled.stats["errors"] == []
    overview = chunks_of(crawled, "100001")[0]
    assert (overview.project_id, overview.team_id, overview.space_key) == ("phoenix", "team-payments", "PHX")
    assert overview.acl_groups == ["all-employees"]
    assert overview.header.startswith("Project Phoenix > ")
    assert "@Linh Tran" in " ".join(c.text for c in chunks_of(crawled, "100001"))
    assert all(c.acl_groups == ["payments-leads"] for c in chunks_of(crawled, "100009"))
    assert "deprecated" in chunks_of(crawled, "100008")[0].labels
    assert chunks_of(crawled, "200001")[0].project_id == "atlas"
    assert all(len(c.embedding) == 512 for c in crawled.store._chunks.values())


def test_second_crawl_reuses_every_embedding(crawled):
    before = crawled.store.count()
    again = crawled.pipeline.crawl()
    assert again["chunks_embedded"] == 0 and again["chunks_reused"] == before and again["chunks_deleted"] == 0


def test_edit_event_reindexes_only_that_page(crawled, mock_http):
    other = {c.chunk_id: c.content_hash for c in chunks_of(crawled, "100002")}
    mock_http.post("/sim/pages/100007/edit", json={"body": "<h1>Phoenix FAQ</h1><p>The sandbox is reset every Sunday.</p>"})
    result = apply_last_event(crawled, mock_http)
    chunks = chunks_of(crawled, "100007")
    assert result["chunks_embedded"] == len(chunks) and result["chunks_deleted"] > 0
    assert all("reset every Sunday" in c.text and c.page_version == 7 for c in chunks)
    assert {c.chunk_id: c.content_hash for c in chunks_of(crawled, "100002")} == other


def test_delete_event_removes_chunks_and_crawl_cleans_up(crawled, mock_http):
    mock_http.post("/sim/pages/100008/delete")
    result = apply_last_event(crawled, mock_http)
    assert result["pages_deleted"] == 1 and chunks_of(crawled, "100008") == []

    mock_http.post("/sim/pages/100006/delete")
    assert crawled.pipeline.crawl()["pages_deleted"] == 1
    assert chunks_of(crawled, "100006") == []


def test_restriction_change_updates_acl_without_re_embedding(crawled, mock_http):
    mock_http.post("/sim/pages/100003/restrictions", json={"groups": ["payments-leads"]})
    result = apply_last_event(crawled, mock_http)
    assert result["chunks_embedded"] == 0 and result["chunks_metadata_updated"] > 0
    assert all(c.acl_groups == ["payments-leads"] for c in chunks_of(crawled, "100003"))


def test_new_page_event_is_indexed(crawled, mock_http):
    mock_http.post("/sim/pages", json={"title": "Postmortem", "spaceKey": "PHX", "parentId": "100001",
                                       "body": "<h1>Postmortem</h1><p>Ledger lag caused the incident.</p>"})
    result = apply_last_event(crawled, mock_http)
    assert result["pages"] == 1 and any("Ledger lag" in c.text for c in crawled.store._chunks.values())


def test_child_of_restricted_page_inherits_its_restriction(crawled, mock_http):
    mock_http.post("/sim/pages", json={"title": "Pen-test Findings", "spaceKey": "PHX", "parentId": "100009",
                                       "body": "<h1>Pen-test Findings</h1><p>Token replay is possible.</p>"})
    apply_last_event(crawled, mock_http)
    child = next(c for c in crawled.store._chunks.values() if "Token replay" in c.text)
    assert child.acl_groups == ["payments-leads"] and child.ancestor_ids == ["100001", "100009"]
    # A full crawl resolves the same ACL.
    crawled.pipeline.crawl()
    assert all(c.acl_groups == ["payments-leads"] for c in chunks_of(crawled, child.page_id))


def test_restricting_a_parent_cascades_to_indexed_descendants(crawled, mock_http):
    mock_http.post("/sim/pages/100002/restrictions", json={"groups": ["engineering-leads"]})
    result = apply_last_event(crawled, mock_http)
    assert result["chunks_embedded"] == 0
    for page_id in ("100002", "100005", "100010", "100011", "100012"):
        assert all(c.acl_groups == ["engineering-leads"] for c in chunks_of(crawled, page_id)), page_id
    # Siblings outside that subtree keep the space ACL.
    assert all(c.acl_groups == ["all-employees"] for c in chunks_of(crawled, "100003"))

    mock_http.post("/sim/pages/100002/restrictions", json={})
    apply_last_event(crawled, mock_http)
    assert all(c.acl_groups == ["all-employees"] for c in chunks_of(crawled, "100005"))


def test_nested_restrictions_are_intersected(crawled, mock_http):
    mock_http.post("/sim/pages", json={"title": "Leads Only Subpage", "spaceKey": "PHX", "parentId": "100009",
                                       "body": "<h1>Leads Only Subpage</h1><p>Nested secret.</p>"})
    apply_last_event(crawled, mock_http)
    child_id = next(c.page_id for c in crawled.store._chunks.values() if "Nested secret" in c.text)
    # Parent allows payments-leads, child allows payments-leads or engineering-leads: only payments-leads passes both.
    mock_http.post(f"/sim/pages/{child_id}/restrictions", json={"groups": ["payments-leads", "engineering-leads"]})
    apply_last_event(crawled, mock_http)
    assert all(c.acl_groups == ["payments-leads"] for c in chunks_of(crawled, child_id))


def test_restricted_child_is_not_retrieved_for_other_users(crawled, mock_http):
    from app.models import SearchFilter
    mock_http.post("/sim/pages", json={"title": "Pen-test Findings", "spaceKey": "PHX", "parentId": "100009",
                                       "body": "<h1>Pen-test Findings</h1><p>Token replay is possible.</p>"})
    apply_last_event(crawled, mock_http)
    outsider = SearchFilter(acl_groups=["all-employees", "payments"], acl_user="712020:sofia-alvarez")
    lead = SearchFilter(acl_groups=["all-employees", "payments-leads"])
    assert not any("Token replay" in h.chunk.text for h in crawled.store.keyword_search("token replay", 20, outsider))
    assert any("Token replay" in h.chunk.text for h in crawled.store.keyword_search("token replay", 20, lead))


def test_group_ids_are_resolved_to_names_in_the_acl(services, mock_http):
    client = services.pipeline.client
    space = client.list_spaces(["PHX"])[0]
    perm = next(client._paginate(f"/wiki/api/v2/spaces/{space['id']}/permissions"))
    assert perm["principal"]["id"] != "all-employees"  # the mock uses distinct ids, like real Confluence
    assert client.get_space_read_acl(space["id"]) == {"groups": ["all-employees"], "users": []}
    assert client.get_page_read_restrictions("100009")["groups"] == ["payments-leads"]
    assert client.get_group_name("no-such-group") is None


def test_move_to_unmapped_space_removes_page_and_its_subtree(crawled, mock_http):
    # 100002 Architecture has children 100005, 100010, 100011, 100012.
    subtree = ["100002", "100005", "100010", "100011", "100012"]
    assert all(chunks_of(crawled, pid) for pid in subtree)
    assert mock_http.post("/sim/pages/100002/move", json={"spaceKey": "ARC"}).status_code == 200
    result = apply_last_event(crawled, mock_http)
    assert result["pages_deleted"] == len(subtree)
    assert all(chunks_of(crawled, pid) == [] for pid in subtree)
    assert chunks_of(crawled, "100003")  # siblings untouched
    # A later crawl doesn't bring them back, and moving back in re-indexes them.
    crawled.pipeline.crawl()
    assert all(chunks_of(crawled, pid) == [] for pid in subtree)
    mock_http.post("/sim/pages/100002/move", json={"spaceKey": "PHX", "parentId": "100001"})
    apply_last_event(crawled, mock_http)
    assert all(chunks_of(crawled, pid) for pid in subtree)


def test_move_between_mapped_spaces_updates_project_and_breadcrumb(crawled, mock_http):
    mock_http.post("/sim/pages/100007/move", json={"spaceKey": "ATL", "parentId": "200001"})
    apply_last_event(crawled, mock_http)
    chunks = chunks_of(crawled, "100007")
    assert chunks and all(c.project_id == "atlas" and c.ancestor_ids == ["200001"] for c in chunks)
    assert crawled.pipeline.crawl()["pages_deleted"] == 0
