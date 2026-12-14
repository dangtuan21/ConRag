# ConRAG Phase 1 Plan: Core RAG (MVP)

Scope and exit criteria are defined in [Requirement.md](./Requirement.md), section 12, Phase 1.

## Prerequisites

- Settle the open questions in Requirement.md section 11 that affect Phase 1.
- Pick 2–3 non-restricted pilot projects and their teams.
- Collect 100 real questions with their expected source pages.
- Get a Confluence service account or OAuth app with read access.
- Enable Bedrock models (Claude, Titan Text Embeddings V2, Cohere Rerank) in the target region.
- Create the OpenSearch index:
  - 1024-dimension vector field and a BM25 text field.
  - Keyword metadata fields: project id, team id, page id, version, ACL groups, chunk hash, embedding model version.
- Set up the FastAPI service skeleton and a YAML project registry (space → project → team) for FR-ING-3.
- Spike: fetch one pilot space through Confluence API v2, including pagination and rate limits.

## Workstream 1: Ingestion pipeline

Requirements: FR-ING-1, 2, 3, 4, 6, 7, 9; FR-CHK-1, 3, 4.

- Full crawl through SQS workers.
- Convert storage format to Markdown; extract metadata and ACL.
- Chunk on headings, keep tables and code intact, 300–800 tokens with overlap, prepend the contextual header.
- Embed in batches and upsert to the index; skip unchanged chunks by hash; delete chunks of deleted pages.
- Webhook receiver and the 24 h reconciliation crawl.
- **Milestone:** all pilot spaces indexed; an edit or delete is reflected in the index.

## Workstream 2: Query path and UI

Requirements: FR-RET-2, 3, 4, 6; FR-GEN-1, 2; FR-UI-1.

- Embed the query and run hybrid search with reciprocal rank fusion (top 50).
- Filter by project and ACL metadata inside the query; rerank to the top 5–8 with a score threshold.
- Grounded prompt and Claude generation with streamed, cited answers; the prompt must say so when context is insufficient.
- Web chat with project selector and clickable citations; simple allow-list login (SSO is Phase 2).
- **Milestone:** end-to-end demo on one pilot project.

## Workstream 3: Validation and tuning

- Run the 100 collected questions; the pilot team rates each answer, including that unanswerable questions are not answered with invented content.
- Tune chunk size, top-k, and the rerank threshold from the failures.
- Test edit, delete, and permission-change scenarios against the 1-day freshness criterion.
- Fix the top defects, write a short runbook, hold a go/no-go review for Phase 2.

## Exit criteria

- ≥ 70% **[A]** of the 100 reviewed questions get a correct, cited answer; unanswerable ones are not answered with invented content.
- Edits and deletions of pilot pages are reflected in answers within 1 day.

## Decisions needed before starting

- Which projects are the pilot, and who is on the allow-list?
- OpenSearch Serverless or a managed domain?
- Is Bedrock approved for company data, with Claude, Titan V2, and Cohere Rerank available in the chosen region?
- How does FR-RET-3 work without SSO? Suggested: filter by project only, with ACL metadata stored but not enforced per user until Phase 2.

## Main risks

- **Markdown conversion:** Confluence macros and tables may convert badly and hurt answers. Test on real pages early.
- **Rate limits:** Confluence and Bedrock throttling can slow the full crawl. Use backoff and a smaller first crawl.
- **Reviewer time:** the manual review depends on the pilot team's time. Book it up front.
