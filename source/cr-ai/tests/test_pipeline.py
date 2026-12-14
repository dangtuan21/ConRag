from app.ingestion.sync import job_from_event


def chunks_of(services, page_id):
    return services.store.get_page_chunks(page_id)


def apply_last_event(services, mock_http):
    event = mock_http.get("/sim/events").json()[-1]
    services.runner.submit(job_from_event(event))
    services.runner.drain()
    return services.runner.results[-1]["result"]


def test_crawl_indexes_all_pages_with_metadata_and_acl(crawled):
    assert crawled.stats["pages"] == 10 and crawled.stats["errors"] == []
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
