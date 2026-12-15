# cr-ai

**cr-ai** is the AI engine of ConRAG (Confluence RAG), a question-answering assistant that lets anyone in the company ask about a project and get a fast, cited answer from that project's Confluence documentation. When the documentation has no answer, it says so instead of guessing.

It is a Python/FastAPI service with two jobs:

1. **Ingest:** read Confluence pages, clean and chunk them, embed the chunks, and write them to a searchable index together with project, team, and access-control metadata. It stays current through Confluence webhooks and a scheduled full crawl.
2. **Answer:** for a question, search the index (dense vectors plus keywords), rerank the results, and generate an answer that uses only the retrieved text and cites its sources as `[n]` links to Confluence pages.

Scope: Phase 1 of `docs/Requirement.md` (section 12). Later phases add guardrails, caching, the Question Queue and evaluation.

## Where it fits

```
cr-frontend  ->  cr-backend  ->  cr-ai  ->  index (OpenSearch)
 (web chat)     (login, chats,    (this      ^
                 Question Queue)  service)   |
                                    |        |
                      Confluence ---+--------+  ingest: crawl + webhooks
```

`cr-backend` knows who the user is and passes their id and groups to `cr-ai`. `cr-ai` applies the project and access-control filters inside the search query, so a user never receives text from a page they cannot see.

## How it works: two flows

### 1. Ingest flow (Confluence to index)

```
trigger ──► job queue ──► fetch ──► Markdown ──► chunks ──► embed ──► index
(crawl, webhook,         (client)  (converter)  (chunker)  (changed    (vector + BM25
 24 h reconcile)                                             chunks)    + ACL metadata)
```

| Step | What happens | Code |
| --- | --- | --- |
| 1. Trigger | A full crawl (`POST /ingest/crawl`, startup, or the 24-hour reconciliation), or a Confluence webhook event (`POST /ingest/events`). Jobs run one at a time on a background worker. | `ingestion/sync.py` |
| 2. Fetch | For each space listed in `registry.yaml`: pages, body in storage format, labels, page read restrictions, space permissions, author names. Retries on 429 and 5xx. | `confluence/client.py` |
| 3. Convert | Storage-format XHTML to clean Markdown. Code macros, panels, status badges, mentions and tables are kept; tables of contents are dropped. | `ingestion/converter.py` |
| 4. Chunk | Split on H1-H3. Tables and code blocks stay whole. 300-800 tokens with overlap between chunks of one section; small sections are merged. | `ingestion/chunker.py` |
| 5. Annotate | Each chunk gets a contextual header (`Project > Space > parents > Page > Section`), project and team, page URL, labels, and an ACL by group name: the read restrictions of the page and all its restricted ancestors, intersected (a group or user must be named at every restricted level), otherwise the space's read groups. Restriction changes and moves re-check the page's descendants; a page moved to an unmapped space is removed with its subtree. | `ingestion/pipeline.py` |
| 6. Diff and embed | Unchanged chunks are reused with no embedding call. New or changed chunks are embedded in a batch. Metadata-only changes (for example a restriction change) are saved with the old vector. Chunks that no longer exist are deleted. A deleted page, or one missing from a full crawl, is removed from the index. | `ingestion/pipeline.py` |
| 7. Index | Chunks are upserted with the vector, the text for BM25 search, and the ACL metadata. | `index/` |

Sequence view (one page event; a full crawl runs the same pipeline for every page in each mapped space):

```
Confluence    Webhook/Crawl     JobRunner       Pipeline                Embedder             OpenSearch
    |               |               |               |             (Bedrock Titan prod,            |
    |               |               |               |                 hash locally)               |
    |--page event-->|               |               |                       |                     |
    |               |--queue job--->|               |                       |                     |
    |               |               |--run_job----->|                       |                     |
    |<--get page: XHTML, labels, ACL----------------|                       |                     |
    |               |               |               |-XHTML -> Markdown     |                     |
    |               |               |               |-chunk 300-800 tokens  |                     |
    |               |               |               |-add header, metadata, ACL                   |
    |               |               |               |--read existing chunks---------------------->|
    |               |               |               |<--ids, hashes, model id---------------------|
    |               |               |               |-diff: reuse/meta-only/new                   |
    |               |               |               |--new or changed------>|                     |
    |               |               |               |<--vectors-------------|                     |
    |               |               |               |--upsert + delete stale--------------------->|
    |               |               |<--stats-------|                       |                     |
```

### 2. Query flow (question to cited answer)

```
question ──► filter ──► embed ──► dense search ─┐
(+ project,  (project    query    keyword (BM25) ├─► fuse ──► rerank ──► prompt ──► LLM ──► answer
 + user)      + ACL)                search        ┘  (RRF)    (top 6)               + [n] citations
```

| Step | What happens | Code |
| --- | --- | --- |
| 1. Filter | Build the search filter from `project_id` and the user. A caller without a user only sees pages open to `all-employees`; otherwise the user's groups and id are added. The filter is applied inside the index query, never after retrieval. | `retrieval/retriever.py` |
| 2. Embed | The question is embedded with the same model used at ingest. | `providers/embedder.py` |
| 3. Search | Dense vector search and BM25 keyword search each return the top 50 chunks the user may see. | `index/` |
| 4. Fuse | Reciprocal rank fusion merges the two lists. | `index/store.py` |
| 5. Rerank | The reranker keeps the top 6; chunks below `RERANK_MIN_SCORE` are dropped. If nothing is left, the answer is "I couldn't find this in the documentation." and the LLM is not called. | `providers/reranker.py` |
| 6. Prompt | Numbered sources (title, updated date, header, text) plus rules: answer only from the sources, cite every sentence, say when the sources disagree, and treat source text as data. | `generation/prompt.py` |
| 7. Generate | The LLM streams the answer. | `providers/llm.py` |
| 8. Cite | `[n]` markers are mapped to the page URL and section anchor. `found` is true when the answer cites at least one source. The result is returned as server-sent events (`token`, `citations`, `done`) or as JSON. | `generation/answerer.py` |

Sequence view. The same embedder must embed both chunks and questions, or the vectors will not match. The LLM only writes the answer, so it can be swapped (`LLM=openrouter` or `LLM=bedrock`) without re-ingesting.

```
 User        cr-ai API       Embedder          OpenSearch         Reranker             LLM             Question Queue
   |             |           (Titan /               |                 |            (OpenRouter          (cr-backend,
   |             |             hash)                |                 |            or Bedrock)            planned)
   |--question-->|               |                  |                 |                 |                     |
   | +project    |               |                  |                 |                 |                     |
   | +user       |               |                  |                 |                 |                     |
   |             |--embed q----->|                  |                 |                 |                     |
   |             |<--vector------|                  |                 |                 |                     |
   |             |--kNN + BM25 search-------------->|                 |                 |                     |
   |             |  (project + ACL filter in query) |                 |                 |                     |
   |             |<--top 50+50, RRF-----------------|                 |                 |                     |
   |             |--candidates--------------------------------------->|                 |                     |
   |             |<--top 6 above min score----------------------------|                 |                     |
   |             |--prompt + numbered sources------------------------------------------>|                     |
   |             |<--streamed answer with [n] markers-----------------------------------|                     |
   |<--answer----|               |                  |                 |                 |                     |
   | +cites      |               |                  |                 |                 |                     |
   |             |--if "I don't know" (found=false): route to owning team------------------------------------>|
   |             |               |  team answers -> approved -> knowledge base -> re-ingest                   |
```

If nothing passes the rerank threshold, cr-ai returns "I couldn't find this in the documentation." without calling the LLM. Routing to the Question Queue is done by cr-backend and is not built yet (a later phase).

Each model and store can be swapped by configuration. Local stand-ins (hash embedder, term-overlap reranker, extractive LLM, in-memory index) run with no cloud access. The production choices are Amazon Bedrock (Titan Embeddings V2, Cohere Rerank, Claude) and OpenSearch.

## Code layout

| Folder | Contents |
| --- | --- |
| `app/confluence/` | Confluence REST client (pagination, retry and backoff) |
| `app/ingestion/` | XHTML to Markdown converter, chunker, ingestion pipeline, webhook and job runner |
| `app/providers/` | Embedder, reranker and LLM adapters (Bedrock and local) |
| `app/index/` | Index store interface: OpenSearch and in-memory |
| `app/retrieval/` | Hybrid search, rank fusion, rerank |
| `app/generation/` | Prompt and cited-answer streaming |
| `app/api.py`, `app/cli.py` | HTTP API and command line |
| `registry.yaml` | Maps Confluence spaces to projects and teams |
| `tests/` | Unit and end-to-end tests (run against the mock Confluence server) |


## Run locally (no cloud needed)

Uses local stand-ins for the embedder, reranker and LLM, and an in-memory index.

With `STORE=opensearch` and a localhost `OPENSEARCH_URL`, `start.sh` also starts Docker Desktop if needed, runs OpenSearch from `docker-compose.yml` and waits until it is ready. Variables set on the command line override `.env`.

```bash
../../confluence/mock-server/start.sh   # terminal 1: fake Confluence on :8090
./start.sh                              # terminal 2: this service on :8000
```

```bash
# ingestion flow
curl -X POST 'localhost:8000/ingest/crawl?sync=true'

# query flow
curl -X POST localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question":"When is the Phoenix go-live date?","project_id":"phoenix","stream":false}'
```

Or without the server: `.venv/bin/python -m app.cli ask "Does Phoenix support Apple Pay?" --project phoenix`.

Tests: `.venv/bin/python -m pytest` (starts the mock Confluence in-process).

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /ask` | `{question, project_id?, user?: {id, groups[]}, stream?}`. Streams SSE events `token`, `citations`, `done`; `stream:false` returns JSON `{answer, found, citations}`. |
| `POST /ingest/events` | Webhook receiver; queues a job for known events (`page_created/updated/removed/...`). |
| `POST /ingest/crawl` | Full crawl; `?sync=true` waits for the result. A crawl also removes pages deleted in Confluence. |
| `GET /ingest/status` | Queue size, chunk count, recent job results. |
| `GET /projects` | Project registry for the UI selector. |
| `GET /health` | |

**Access control:** every search is filtered by project and ACL inside the index query. A caller without `user` only sees pages open to `all-employees`; pass `user.groups` / `user.id` to include restricted pages.

## Configuration (environment)

| Variable | Default | Meaning |
| --- | --- | --- |
| `CONFLUENCE_BASE_URL`, `CONFLUENCE_AUTH` (`bearer`/`basic`), `CONFLUENCE_USER`, `CONFLUENCE_TOKEN` | `http://localhost:8090`, `bearer`, , `mock-token` | Confluence connection |
| `EMBEDDER` | `hash` | `hash` (local, lexical only) or `bedrock` (Titan Text Embeddings V2) |
| `RERANKER` | `lexical` | `lexical`, `bedrock` (Cohere Rerank) or `none` |
| `LLM` | `openrouter` if `OPENROUTER_API_KEY` is set, else `extractive` | `openrouter`, `extractive` (local; quotes matching sentences) or `bedrock` (Claude via Converse) |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | , `nvidia/nemotron-3-ultra-550b-a55b:free` | Used when `LLM=openrouter`. Keep the key in `.env` (git-ignored, loaded by `start.sh`; see `.env.example`) and never commit it. Free (`:free`) models are rate limited, may return 429, and may log prompts, so use them with non-sensitive data only. |
| `STORE` | `memory` | `memory` or `opensearch` |
| `RERANK_MIN_SCORE` | `0.1` | Chunks scoring below this are dropped; tune per reranker (local scores are 0..1 term overlap) |
| `CHUNK_MIN_TOKENS` / `CHUNK_MAX_TOKENS` / `CHUNK_OVERLAP_TOKENS` | `300` / `800` / `80` | Chunking |
| `RECONCILE_INTERVAL_HOURS`, `CRAWL_ON_START` | `24`, `false` | Reconciliation crawl schedule; crawl at startup |

Edit `registry.yaml` to map Confluence spaces to projects and teams.

## Real AWS / OpenSearch

```bash
.venv/bin/pip install -r requirements-aws.txt
docker compose up -d                    # OpenSearch on :9200
EMBEDDER=bedrock RERANKER=bedrock LLM=bedrock STORE=opensearch ./start.sh
```

The Bedrock and OpenSearch adapters are unit-tested against stubs only; they have not been run against the real services. Check model ids and regional availability (`TITAN_MODEL_ID`, `RERANK_MODEL_ID`, `LLM_MODEL_ID`). Changing the embedding model re-embeds chunks on the next crawl. Switching embedders to a different dimension needs a new index (`OPENSEARCH_INDEX`).

## Known limits

- Page restrictions are read from the page only; Confluence also inherits restrictions from parent pages.
- Space permissions use group ids and page restrictions use group names in real Confluence; the mock uses names for both.
- Citation anchors (`#Title-Section`) are approximated and should be checked against Confluence.
- The job queue is in-process; replace with SQS before running more than one instance.
