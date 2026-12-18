# ConRAG: Requirements

**ConRAG** (Confluence RAG) is a question-answering assistant that lets anyone in the company ask about a project and get a fast, accurate, cited answer drawn from that project's Confluence documentation, without waiting for a project member to be available. When the docs don't have the answer, ConRAG routes the question to the owning team's **Question Queue**, and the team's answer is added to ConRAG's knowledge base so the next similar question is answered automatically.

> Items marked **[A]** are assumptions. They should be confirmed with stakeholders before build.

---

## 1. Problem statement

- The company has many teams. Each team owns many projects. Each project is documented in Confluence (usually one or more spaces or page trees per project).
- Projects are often staffed by members from different teams, and people outside a project regularly need information about it (status, design decisions, APIs, owners, runbooks, release dates).
- Today, a question about a project can only be answered when a project member is available. This causes delays, interrupts project members, and produces inconsistent answers.

**Goal:** answer project questions in seconds, grounded only in the documentation the asker is allowed to see, with links to the source pages, and say "I don't know" rather than guess. Every "I don't know" becomes a tracked question for the right team, so the knowledge base grows from real questions.

### 1.1 Success criteria (business KPIs)

| KPI | Target **[A]** |
| --- | --- |
| Median time-to-answer | < 5 s (vs. hours today) |
| Questions answered without human escalation | ≥ 70% after 3 months |
| Answer faithfulness (automated eval) | ≥ 0.90 |
| User satisfaction (thumbs-up rate / CSAT) | ≥ 80% positive |
| Interruptions to project members (self-reported or Slack pings) | −50% |
| Cost per answered question | < $0.01 at steady state |
| Queued questions answered by a team within 1 business day | ≥ 90% |
| Repeat "I don't know" for a question already answered via the queue | < 5% |

---

## 2. Users and roles

| Role | Description | Needs |
| --- | --- | --- |
| **Asker** | Any employee, often from another team | Ask in natural language, get a cited answer, follow up |
| **Project member** | Belongs to a project | Same as Asker, plus see answers on restricted pages they can access; answer questions in their team's Question Queue |
| **Project owner / doc owner** | Maintains a project's Confluence space | See unanswered/poorly answered questions to fix doc gaps; mark pages as authoritative or deprecated |
| **Platform admin** | Runs the system | Configure sources, models, guardrails, quotas; view dashboards and alerts |

---

## 3. Scope

**In scope (v1):** Confluence Cloud pages, page attachments that are text-based (PDF, DOCX) **[A]**, comments on pages; web chat UI; Slack/Teams bot **[A]**; REST API.

**Out of scope (v1):** Jira, Git repos, Google Drive (planned as additional connectors in v2); write-back to Confluence; image/diagram understanding beyond alt text and captions.

---

## 4. Architecture overview

```
Confluence Cloud ──(REST API v2 + webhooks)──► Ingestion workers ──► Parser/cleaner
                                                                        │
                                       ┌────────────────────────────────┘
                                       ▼
                       Chunker (structure-aware + semantic, with overlap)
                                       │
                                       ▼
                 Embedding model ──► Vector + keyword index (hybrid) ◄── ACL metadata
                                                     ▲
User ─► API gateway ─► AuthN/AuthZ ─► Cache lookup ──┤
                                         │ miss      │
                                         ▼           │
                             Query rewrite / router ─┘
                                         │
                       Hybrid retrieve (top 50, ACL filtered)
                                         │
                               Reranker (top 5-8)
                                         │
                       LLM answer generation (grounded, cited)
                                         │
                      Guardrails + confidence check + citation verification
                                         │
                         Answer  /  "I don't know" ──► Team Question Queue
                                         │                       │ approved answer
                                         │                       ▼
                                         │          Q&A entries indexed into KB
                          Logs, traces, metrics, feedback ─► Eval & dashboards
```

**Reference stack [A]** (AWS, since the team already uses Bedrock):

| Layer | Choice | Alternative |
| --- | --- | --- |
| LLM (generation) | Claude on Amazon Bedrock (a Sonnet-class model for answers, a Haiku-class model for routing/query rewrite) | GPT-class model via Azure OpenAI |
| Embeddings | **Amazon Titan Text Embeddings V2** (1024 dims, normalized) | Cohere Embed v3 (multilingual, also on Bedrock) |
| Reranker | **Cohere Rerank 3.5** on Bedrock | bge-reranker-v2 self-hosted |
| Vector + keyword store | Amazon OpenSearch (k-NN + BM25 in one index, supports metadata filters) | PostgreSQL + pgvector + full-text |
| Cache | Amazon ElastiCache (Redis/Valkey) for exact and semantic cache; Bedrock prompt caching | |
| Orchestration | Python service (FastAPI) or Bedrock Agents for the agentic flow | LangGraph |
| Queue | SQS for ingestion jobs | |
| Observability | OpenTelemetry traces → CloudWatch / Langfuse; Grafana dashboards | Datadog |
| Evaluation | **RAGAS** in CI + nightly; LLM-as-judge for online sampling | TruLens, DeepEval |

The model choices must be configurable so they can be swapped after an eval comparison (FR-EVAL-5).

---

## 4.1 Flow diagrams

### Flow A: Ask a question

```
  +-------------+
  |   Asker     |  (web chat / Slack / API)
  +------+------+
         |  question (+ optional project)
         v
  +-------------+     no      +------------------+
  | SSO login / |-----------> | 401: sign in     |
  | permissions |             +------------------+
  +------+------+
         | user id + groups -> permission fingerprint
         v
  +-------------+    hit     +---------------------------+
  | Answer cache|----------> | Return cached answer      |
  | (exact +    |            | with citations            |
  |  semantic)  |            +---------------------------+
  +------+------+
         | miss
         v
  +--------------------+
  | Router: classify,  |---- out of scope ----> polite refusal
  | detect project,    |
  | rewrite follow-up  |
  +---------+----------+
            v
  +--------------------------------------+
  | Hybrid retrieval (vector + BM25)     |
  | over Confluence chunks AND           |
  | team-answered Q&A entries,           |
  | ACL-filtered, top 50                 |
  +------------------+-------------------+
                     v
  +--------------------------------------+
  | Rerank (Cohere Rerank 3.5) -> top 5-8|
  +------------------+-------------------+
                     v
            +-----------------+   below threshold
            | Retrieval gate  |-----------------------------+
            +--------+--------+                             |
                     | relevant context found               |
                     v                                      |
  +--------------------------------------+                  |
  | LLM: grounded answer + citations     |                  |
  +------------------+-------------------+                  |
                     v                                      |
  +--------------------------------------+                  |
  | Guardrails + citation verification   |                  |
  | + confidence score                   |                  |
  +------------------+-------------------+                  |
                     |                                      |
          +----------+-----------+                          |
          | confidence >= T ?    |---------- no ------------+
          +----------+-----------+                          |
                     | yes                                  v
                     v                        +---------------------------+
  +--------------------------------------+    | "I don't know" + closest  |
  | Return answer with citations         |    | pages; offer "Send to     |
  | -> write to cache, log trace         |    | team" -> Flow B           |
  +--------------------------------------+    +---------------------------+
```

#### Flow A sequence: who calls whom

The same flow as a sequence diagram across ConRAG's components. Ids in brackets point to sections 5, 7 and 9.

```
User      Frontend      Backend       cr-ai        Cache       Bedrock        LLM    KB (OpenSearch)
 |            |            |            |            |            |            |            |
 |--ask------>|            |            |            |            |            |            |
 |            |--POST----->|            |            |            |            |            |
 |            |            |--session? no: 401 sign in            |            |            | [FR-ACL-1]
 |            |            |--query---->|            |            |            |            |
 |            |            |  (+ user id, groups)    |            |            |            |
 |            |            |            |--permission fingerprint |            |            | [FR-ACL-4]
 |            |            |            |--lookup--->|            |            |            |
 |            |            |            |<-hit/miss--|            |            |            | [7.3]
 |            |            |            |  (hit: return it, skip the rest)     |            |
 |            |            |            |--router: classify, detect            |            | [FR-RET-1]
 |            |            |            |  project, rewrite follow-up          |            |
 |            |            |            |  (out of scope: polite refusal)      |            |
 |            |            |            |--embed query (Titan)--->|            |            |
 |            |            |            |--vector + BM25, ACL filter, top 50--------------->| [FR-RET-2,3]
 |            |            |            |<-chunks + Q&A entries-----------------------------|
 |            |            |            |--RRF fuse  |            |            |            |
 |            |            |            |--rerank (Cohere)------->|            |            | [FR-RET-4]
 |            |            |            |<-top 5-8----------------|            |            |
 |            |            |            |--retrieval gate: best < threshold?   |            | [FR-GRD-2]
 |            |            |            |  (yes: "I don't know" -> Flow B)     |            |
 |            |            |            |--grounded prompt + sources---------->|            | [FR-GEN-1]
 |            |            |            |<-answer with [n] citations-----------|            | [FR-GEN-2]
 |            |            |            |--guardrails check------>|            |            | [FR-GRD-4]
 |            |            |            |--verify citations, confidence        |            | [FR-GEN-3]
 |            |            |            |  (confidence < T: "I don't know"     |            | [FR-GRD-3]
 |            |            |            |   -> Flow B)            |            |            |
 |            |            |            |--store---->|            |            |            |
 |            |            |<-answer----|            |            |            |            |
 |<-cited answer (SSE)-----|            |            |            |            |            |
 |            |            |            |--log trace, metrics     |            |            | [9]
 |            |            |            |            |            |            |            |
```

Three branches end the flow early: a cache hit returns the cached answer, an out-of-scope question gets a polite refusal, and a failed retrieval gate or low confidence returns "I don't know" and continues in Flow B. Tokens stream to the user as soon as the checks allow (FR-UI-1).

### Flow B: "I don't know" -> Question Queue -> knowledge base

```
  +-------------------------------+
  | ConRAG answers "I don't know" |
  +---------------+---------------+
                  v
  +-------------------------------+   similar open question exists?
  | Find owning project + team    |-------------------- yes ----------+
  | (router / selector / registry)|                                   |
  +---------------+---------------+                                   v
                  | no duplicate                     +-----------------------------+
                  v                                  | Add asker as follower of    |
  +-------------------------------+                  | the existing ticket (+1)    |
  | Create ticket in team's       |                  +-----------------------------+
  | Question Queue (status: OPEN) |
  | question, asker, project,     |
  | retrieved pages, chat context |
  +---------------+---------------+
                  v
  +-------------------------------+
  | Notify team (Slack channel /  |
  | email); assign on-call or     |
  | project owner (round robin)   |
  +---------------+---------------+
                  v
  +-------------------------------+   no answer in SLA
  | Team member claims + answers  |---------------------> escalate to project
  | (status: ANSWERED)            |                       owner / team lead
  +---------------+---------------+
                  v
  +-------------------------------+
  | Notify asker + followers with |
  | the answer                    |
  +---------------+---------------+
                  v
  +-------------------------------+   rejected   +----------------------------+
  | Review: answerer or project   |------------> | Keep in queue history only |
  | owner approves for KB         |              | (not indexed)              |
  | (status: APPROVED)            |              +----------------------------+
  +---------------+---------------+
                  v
  +-------------------------------+
  | Write Q&A entry to knowledge  |
  | base: chunk + embed + index   |
  | with project ACL, author,     |
  | date, review/expiry date      |
  +---------------+---------------+
                  v
  +-------------------------------+
  | Purge "no answer" cache       |
  | entries for that project;     |
  | flag doc gap to doc owner     |
  | (optional: publish to the     |
  | project's Confluence FAQ page)|
  +---------------+---------------+
                  v
  +-------------------------------+
  | Next similar question ->      |
  | answered from Q&A entry,      |
  | cited as "Answered by <name>, |
  | <team>, <date>"               |
  +-------------------------------+
```

#### Flow B sequence: who calls whom

The same flow as a sequence diagram across ConRAG's components. Ids in brackets point to the requirements in section 5.10.

```
User      Frontend    Backend     cr-ai       Queue       Team member  KB (OpenSearch)
 |           |           |           |           |             |              |
 |--ask----->|           |           |           |             |              |
 |           |--POST---->|           |           |             |              |
 |           |           |--query--->|           |             |              |
 |           |           |           |--search (ACL filter)------------------>|
 |           |           |           |<---------------------- no good chunks -|
 |           |           |<-found=false          |             |              |
 |<-"I don't know" + [Send to team]  |           |             |   [FR-GEN-7] |
 |--confirm->|           |           |           |             |    [FR-QQ-1] |
 |           |--POST /questions----->|           |             |              |
 |           |           |           |--resolve owning team (registry)        |
 |           |           |           |  [FR-QQ-2]|             |              |
 |           |           |           |--similar open ticket?-->|  [FR-QQ-4]   |
 |           |           |           |<--none / existing-------|              |
 |           |           |           |--create ticket (OPEN)-->|  [FR-QQ-3]   |
 |<-"Sent to Payments team"          |           |--notify---->|  [FR-QQ-5]   |
 |           |           |           |           |<--claim-----|  CLAIMED     |
 |           |           |           |           |<--answer----|  ANSWERED    |
 |<---------------------- notify asker + followers |           |  [FR-QQ-8]   |
 |           |           |           |           |<--approve---|  APPROVED    |
 |           |           |           |           |             |  [FR-QQ-10]  |
 |           |           |           |<--approved Q&A entry----|              |
 |           |           |           |--chunk + embed + index (team_answer,   |
 |           |           |           |  project ACL, expiry) ---------------->|
 |           |           |           |  [FR-QQ-11]             |              |
 |           |           |           |--purge "I don't know" cache [FR-QQ-15] |
 |           |           |           |           |             |              |
 |  ...later, someone asks a similar question...  |             |              |
 |--ask----->|--POST---->|--query--->|--search (ACL filter)------------------>|
 |           |           |           |<-------------------- Q&A entry chunk --|
 |<-- cited answer: "Answered by <name>, Payments team, <date>" [FR-QQ-12]    |
```

If the approver rejects the answer, the ticket ends as REJECTED and nothing is written to the knowledge base (FR-QQ-6). If no one answers within the SLA, the ticket is escalated to the project owner or team lead (FR-QQ-7).

### Flow C: Ingestion and sync

```
  Confluence Cloud                      Question Queue (approved answers)
        |                                            |
        | webhooks (create/update/delete/            |
        | restriction change) + daily reconcile      |
        v                                            v
  +--------------------+                   +--------------------+
  | SQS ingestion queue|                   | Q&A entry builder  |
  +---------+----------+                   +---------+----------+
            v                                        |
  +--------------------+                             |
  | Fetch page + ACL   |                             |
  | XHTML -> Markdown  |                             |
  +---------+----------+                             |
            v                                        v
  +-----------------------------------------------------------+
  | Chunk (heading-aware + semantic, 10-15% overlap,          |
  | contextual header) -> hash -> skip unchanged chunks       |
  +-----------------------------+-----------------------------+
                                v
  +-----------------------------------------------------------+
  | Embed (Titan Text Embeddings V2) -> upsert to OpenSearch  |
  | with metadata: project, team, ACL, source type, version   |
  +-----------------------------+-----------------------------+
                                v
  +-----------------------------------------------------------+
  | Purge cache entries citing changed pages; bump index ver. |
  +-----------------------------------------------------------+
```

#### Flow C sequence: who calls whom

The same flow as a sequence diagram across ConRAG's components. It has three triggers: a webhook, the daily reconciliation crawl, and an approved team answer from Flow B. Ids in brackets point to sections 5 and 7.

```
Confluence  Webhook API      SQS        Worker       Bedrock  KB (OpenSearch)   Cache        Queue
    |            |            |            |            |            |            |            |
 --- 1. A page changes in Confluence ---
    |--event---->|            |            |            |            |            |            |
    |            |  (page id, type)        |            |            |            |            | [FR-ING-2]
    |<-202-------|            |            |            |            |            |            |
    |            |--enqueue-->|            |            |            |            |            |
    |            |            |  (dedupe per page)      |            |            |            |
    |            |            |--job------>|            |            |            |            |
    |<-GET page (v2)-----------------------|            |            |            |            | [FR-ING-1]
    |--page, version, labels-------------->|            |            |            |            |
    |<-GET restrictions--------------------|            |            |            |            | [FR-ING-6]
    |            |            |            |  (page + ancestors + space)          |            |
    |--groups, users---------------------->|            |            |            |            |
    |            |            |            |--registry: space -> project, team    |            | [FR-ING-3]
    |            |            |            |  (unmapped space or deleted page:    |            |
    |            |            |            |   delete its chunks, skip the rest)  |            | [FR-ING-7]
    |            |            |            |--XHTML -> Markdown      |            |            | [FR-ING-4]
    |            |            |            |--chunk on headings, overlap,         |            | [FR-CHK-1,3]
    |            |            |            |  contextual header      |            |            | [FR-CHK-4]
    |            |            |            |--get chunks------------>|            |            |
    |            |            |            |<-hashes-----------------|            |            |
    |            |            |            |--compare content hashes |            |            | [FR-ING-7]
    |            |            |            |--embed new>|            |            |            |
    |            |            |            |  (changed chunks only, batched)      |            | [FR-ING-9]
    |            |            |            |<-vectors---|            |            |            |
    |            |            |            |--upsert---------------->|            |            | [FR-ING-9]
    |            |            |            |  (with ACL; delete stale chunks)     |            |
    |            |            |            |--ACL / title / parent changed?       |            |
    |            |            |            |  yes: re-check every descendant      |            | [FR-ACL-3]
    |            |            |            |  (metadata only, no re-embed)        |            |
    |            |            |            |--purge entries citing page---------->|            | [7.3]
    |            |            |            |--bump index version     |            |            |
    |            |            |            |            |            |            |            |
 --- 2. Every 24 h: reconciliation crawl ---
    |            |            |--crawl---->|            |            |            |            |
    |            |            |  (scheduler)            |            |            |            |
    |<-list pages--------------------------|            |            |            |            | [FR-ING-2]
    |            |            |            |  (every mapped space)   |            |            |
    |--page ids--------------------------->|            |            |            |            |
    |            |            |            |--each page: same steps as 1          |            |
    |            |            |            |--delete gone----------->|            |            |
    |            |            |            |            |            |            |            |
 --- 3. A team answer is approved (from Flow B) ---
    |            |            |            |<-approved Q&A entry-------------------------------|
    |            |            |            |--chunk + contextual header           |            |
    |            |            |            |--embed---->|            |            |            |
    |            |            |            |<-vectors---|            |            |            |
    |            |            |            |--upsert---------------->|            |            | [FR-QQ-11]
    |            |            |            |  (team_answer, project ACL)          |            |
    |            |            |            |--purge "I don't know"--------------->|            | [FR-QQ-15]
    |            |            |            |            |            |            |            |
```

In Phase 1, an in-process job queue with one worker thread stands in for SQS, and there is no cache to purge yet. The job shapes are the same, so moving to SQS does not change the steps.

### Entity diagram (from Flows A, B and C)

The data the three flows read and write. Notation: `PK` = primary key, `FK` = foreign key, `1` / `N` / `0..1` = how many on each end of a line. Relationships that would cross the diagram are shown only as `FK` fields: PROJECT → QUESTION and TICKET, TEAM → TICKET, GROUP → PAGE_RESTRICTION, USER → TICKET_FOLLOWER and QA_ENTRY, PAGE → its parent PAGE.

```
+--------------------------+    +--------------------------+    +--------------------------+    +--------------------------+
| TEAM                     |    | INGEST_JOB               |    | USER                     |    | USER_GROUP               |
+--------------------------+    +--------------------------+    +--------------------------+    +--------------------------+
| PK team_id               |    | PK job_id                |    | PK user_id               |1  N| FK user_id               |
|    name                  |    | FK page_id (null = crawl)|    |    email, name           |----| FK group_name            |
|    queue settings        |    |    type, status          |    +--------------------------+    +--------------------------+
+--------------------------+    |    created_at, result    |                 | 1                             | N
             | 1                +--------------------------+                 |                               | 1
             | N                                                             | N                +--------------------------+
+--------------------------+                                    +--------------------------+    | GROUP                    |
| PROJECT                  |                                    | QUESTION                 |    +--------------------------+
+--------------------------+                                    +--------------------------+    | PK group_name            |
| PK project_id            |                                  1 | PK question_id           |    +--------------------------+
| FK team_id               |                                 +--| FK user_id               |    | TRACE                    |
|    name, aliases         |                                 |  | FK project_id (scope)    |    +--------------------------+
+--------------------------+                                 |  |    text, rewritten_text  |1  1| PK trace_id              |
             | 1                                             |  |    asked_at, found       |----| FK question_id           |
             | N                                             |  +--------------------------+    |    steps, cost, latency  |
+--------------------------+                                 |               | 1                +--------------------------+
| SPACE                    |                                 |               | 1
+--------------------------+                                 |  +--------------------------+
| PK space_key             |                                 |  | ANSWER                   |
| FK project_id            |                                 |  +--------------------------+    +--------------------------+
|    name, read groups     |                                 |  | PK answer_id             |    | CACHE_ENTRY              |
+--------------------------+                                 |  | FK question_id           |    +--------------------------+
             | 1                                             |  |    text, confidence      |1  N| PK cache_key = hash of   |
             | N                                             |  |    model, tokens, latency|----|    question + project +  |
+--------------------------+                                 |  +--------------------------+    |    perms + index version |
| PAGE                     |                                 |               | 1                | FK answer_id             |
+--------------------------+    +--------------------------+ |               | N                |    cited page_ids, ttl   |
| PK page_id               |    | CHUNK                    | |  +--------------------------+    +--------------------------+
| FK space_key             |    +--------------------------+ |  | CITATION                 |
| FK parent_id -> PAGE     |1  N| PK chunk_id              | |  +--------------------------+
|    title, version, url   |----| FK page_id (Confluence)  |1| N| FK answer_id             |
|    labels, author        |    | FK qa_id (team answer)   |-+--| FK chunk_id              |
|    last_modified         |    |    source_type           | |  |    n  (the [n] in text)  |
|    ancestor_ids          |    |    project_id, team_id   | |  +--------------------------+
+--------------------------+    |    header, text          | |
             | 1                |    embedding [1024]      | |
             |                  |    acl_groups, acl_users | |
             | N                |    content_hash, model   | |  +--------------------------+
+--------------------------+    +--------------------------+ |  | TICKET                   |
| PAGE_RESTRICTION         |                 | N             |  +--------------------------+    +--------------------------+
+--------------------------+                 | 1         0..1|  | PK ticket_id             |    | TICKET_FOLLOWER          |
| FK page_id               |    +--------------------------+ +--| FK question_id           |    +--------------------------+
| FK group_name / user_id  |    | QA_ENTRY                 |    | FK team_id, project_id   |1  N| FK ticket_id             |
|    operation = read      |    +--------------------------+    | FK assignee_id -> USER   |----| FK user_id               |
+--------------------------+    | PK qa_id                 |0..1|    status, sla_due_at    |    +--------------------------+
                                | FK ticket_id             |----|    retrieved_page_ids    |
                                |    question, answer      |    +--------------------------+
                                |    links                 |
                                | FK author_id -> USER     |
                                | FK approver_id -> USER   |
                                |    acl, expires_at       |
                                |    indexed_at            |
                                +--------------------------+
```

| Entity | Used in | Written by | Stored in |
| --- | --- | --- | --- |
| TEAM, PROJECT, SPACE | A (scope), B (routing), C (mapping) | admins | project registry (FR-ING-3) |
| PAGE, PAGE_RESTRICTION | C | Confluence (source of truth) | Confluence; copied onto each chunk |
| INGEST_JOB | C | webhook receiver, scheduler | SQS (Phase 1: in-process queue) |
| CHUNK | A (search), B (Q&A), C (index) | ingestion worker | OpenSearch: one index, vector + BM25 + ACL |
| USER, GROUP, USER_GROUP | A (permissions), B (asker, answerer) | SSO / IdP (Phase 1: allow-list) | IdP |
| QUESTION, ANSWER, CITATION, TRACE | A | cr-ai | logs and traces (Section 9) |
| CACHE_ENTRY | A (lookup), C (purge) | cr-ai | Redis / Valkey (Section 7.3) |
| TICKET, TICKET_FOLLOWER, QA_ENTRY | B | Question Queue | relational DB (Postgres) |

Two rules shape the model:

- **A CHUNK comes from exactly one source:** a Confluence PAGE (`source_type = page`) or an approved QA_ENTRY (`source_type = team_answer`). Either way it carries a copy of its project, team and ACL, so search can filter in one query (FR-RET-3).
- **The CACHE_ENTRY key includes the permission fingerprint,** so a cached answer is never served to a user with different access (FR-ACL-4). Its cited page ids let Flow C purge it when one of those pages changes.

---

## 5. Functional requirements

### 5.1 Ingestion (FR-ING)

| ID | Requirement |
| --- | --- |
| FR-ING-1 | Connect to Confluence Cloud via REST API v2 using a service account / OAuth app with read access. |
| FR-ING-2 | Full initial crawl of configured spaces; then **incremental sync** via Confluence webhooks (page created/updated/deleted/moved, restriction changed) plus a scheduled reconciliation crawl every 24 h **[A]** to catch missed events. |
| FR-ING-3 | Map each space or page tree to a **project** and owning **team** using a config registry (space key → project id → team id). |
| FR-ING-4 | Convert Confluence storage format (XHTML) to clean Markdown, preserving headings, lists, tables, code blocks, and links; strip navigation macros and boilerplate. |
| FR-ING-5 | Extract text from PDF/DOCX attachments. |
| FR-ING-6 | Store per document: page id, version, title, breadcrumb path, space key, project id, team id, author, last-modified date, labels, URL, and **ACL** (space permissions + page restrictions, resolved to user/group ids). |
| FR-ING-7 | Re-embed only changed chunks (content hash per chunk); delete chunks of deleted pages within 5 minutes. |
| FR-ING-8 | Pages labelled `deprecated` or `archived` **[A]** are indexed with a low-priority flag and shown with a warning if cited. |
| FR-ING-9 | **Embed and index:** embed every chunk (with its contextual header, FR-CHK-4) using the configured embedding model (Titan Text Embeddings V2, 1024 dims, normalized) and upsert it into the hybrid vector + BM25 index together with its project id, team id, page metadata, and ACL (FR-ING-6). Embed each user query with the same model and version at question time. Batch embedding calls during ingestion, and store the embedding model version on every chunk so a model change triggers a full re-embed. |

### 5.2 Chunking (FR-CHK)

Fixed 512-token chunks with no overlap were a known weakness: they cut tables and sections in half and lose context. Requirements:

| ID | Requirement |
| --- | --- |
| FR-CHK-1 | **Structure-aware split first:** split on Confluence heading hierarchy (H1–H3), keeping tables and code blocks intact as single units. |
| FR-CHK-2 | **Semantic split second:** within a long section, split where embedding similarity between consecutive sentences drops below a threshold (semantic chunking). |
| FR-CHK-3 | Target chunk size **300–800 tokens**, with **10–15% overlap** (about 64–100 tokens) between adjacent chunks of the same section. |
| FR-CHK-4 | Prepend contextual header to each chunk before embedding: `Project > Space > Page title > Section heading` (contextual chunk headers), so a chunk like "Deadline is March 3" still knows which project it belongs to. |
| FR-CHK-5 | Keep a parent-child link: retrieve small chunks, but can expand to the parent section when passing context to the LLM (small-to-big retrieval). |
| FR-CHK-6 | Chunking parameters are configurable and are chosen by eval results (FR-EVAL), not by default values. |

### 5.3 Retrieval (FR-RET)

| ID | Requirement |
| --- | --- |
| FR-RET-1 | **Query understanding:** detect project mentions ("Project Phoenix", aliases) and rewrite follow-up questions into standalone queries using chat history. |
| FR-RET-2 | **Hybrid search:** combine dense vector search (Titan V2) and BM25 keyword search (important for ticket ids, acronyms, API names) with reciprocal rank fusion. Retrieve top 50. |
| FR-RET-3 | **Access-control filter applied inside the search query** (pre-filter on allowed project ids / ACL groups), never after generation. |
| FR-RET-4 | **Rerank** the 50 candidates with a cross-encoder reranker (Cohere Rerank 3.5) and keep the top 5–8 above a relevance score threshold. |
| FR-RET-5 | Boost recency and pages marked authoritative; demote deprecated pages. |
| FR-RET-6 | If the user selected a project scope in the UI, restrict retrieval to that project. |

### 5.4 Answer generation and grounding (FR-GEN)

| ID | Requirement |
| --- | --- |
| FR-GEN-1 | The LLM answers **only from the retrieved context**. The system prompt instructs it to say it cannot find the answer when context is insufficient. |
| FR-GEN-2 | Every factual sentence carries an inline **citation** `[n]` that maps to a Confluence page URL + section anchor. The UI shows the source title, project, and last-updated date. |
| FR-GEN-3 | **Citation verification:** after generation, a check confirms that each cited chunk actually supports its sentence (NLI model or LLM judge). Unsupported sentences are removed or the answer is downgraded. |
| FR-GEN-4 | Support follow-up questions in a conversation (memory of last N turns). |
| FR-GEN-5 | When sources conflict (e.g., two pages with different dates), present both with citations and their last-updated dates instead of picking one silently. |
| FR-GEN-6 | Answer in the language of the question **[A]** (e.g., English or Vietnamese), even if docs are in English. |
| FR-GEN-7 | When the answer is "I don't know" or low confidence, offer **"Send to team"**, which creates a Question Queue ticket (FR-QQ), and show the project owners/contacts from page metadata. |

### 5.5 Hallucination control and guardrails (FR-GRD)

"Prompt the model not to hallucinate" is not a strategy. The system must use layered controls:

| ID | Control |
| --- | --- |
| FR-GRD-1 | **Grounding:** context-only prompting with retrieved chunks clearly delimited (FR-GEN-1). |
| FR-GRD-2 | **Retrieval gate:** if the best rerank score is below threshold, do not call the LLM for an answer; return "I couldn't find this in the documentation" plus the closest pages. |
| FR-GRD-3 | **Confidence score** per answer, combining rerank score, citation-verification pass rate, and (for high-stakes questions) **self-consistency** (generate 2–3 answers and measure agreement). Below threshold → "I don't know" + Question Queue (FR-GEN-7, FR-QQ). |
| FR-GRD-4 | **Bedrock Guardrails** (or equivalent) for: contextual grounding check, PII and secret redaction (API keys, passwords that appear in docs), denied topics, prompt-injection detection. |
| FR-GRD-5 | Treat document content as data: instructions inside Confluence pages must not change system behavior (indirect prompt injection defense). |
| FR-GRD-6 | Output never includes content from pages the user cannot access (see FR-ACL). |

### 5.6 Access control (FR-ACL)

| ID | Requirement |
| --- | --- |
| FR-ACL-1 | Users sign in with company SSO (OIDC/SAML). |
| FR-ACL-2 | A user can retrieve a chunk only if they can view the source page in Confluence (space permission + page restriction), mirrored from ingested ACL metadata. |
| FR-ACL-3 | ACL changes propagate to the index within 5 minutes via webhooks; group membership is refreshed from the identity provider at least hourly **[A]**. |
| FR-ACL-4 | Cache entries are keyed by permission scope so a cached answer is never served to someone without access (see Section 7). |
| FR-ACL-5 | Audit log of every question, retrieved page ids, and answer, retained 90 days **[A]**, accessible to admins only. |

### 5.7 User interface and channels (FR-UI)

| ID | Requirement |
| --- | --- |
| FR-UI-1 | Web chat with optional project selector, streaming answers, and clickable citations. |
| FR-UI-2 | Slack (or Teams) bot that answers in-thread with the same citations **[A]**. |
| FR-UI-3 | Thumbs up/down and "report wrong answer" on every answer, with optional comment. |
| FR-UI-4 | REST API for other internal tools. |

### 5.8 Doc-owner feedback loop (FR-FB)

| ID | Requirement |
| --- | --- |
| FR-FB-1 | Weekly report per project: top questions, unanswered questions ("doc gaps"), downvoted answers, and most-cited pages. |
| FR-FB-2 | Owners can mark a page authoritative or deprecated from the admin UI. |

### 5.10 Question Queue and knowledge-base learning (FR-QQ)

When ConRAG cannot answer, the question goes to the team that owns the project, and the team's answer becomes new knowledge. See Flow B in Section 4.1.

| ID | Requirement |
| --- | --- |
| FR-QQ-1 | Each team has a **Question Queue**. An "I don't know" or low-confidence answer offers "Send to team"; by default the asker confirms before a ticket is created **[A]** (auto-create can be enabled per team). |
| FR-QQ-2 | **Routing:** the target team is the team owning the project detected by the router or chosen in the project selector. If no project is detected, the asker picks one from a list of projects they can see; unresolved tickets go to a triage queue owned by platform admins. |
| FR-QQ-3 | A ticket stores: question, rewritten standalone question, asker, project, team, chat context, pages ConRAG retrieved (so the answerer sees what was missing), timestamps, status. |
| FR-QQ-4 | **De-duplication:** before creating a ticket, search open tickets of that team by semantic similarity; if a close match exists, add the asker as a follower instead of creating a new ticket. |
| FR-QQ-5 | **Notification and assignment:** post new tickets to the team's Slack/Teams channel and queue UI; assign to the team's on-call member or project owner (round robin configurable). |
| FR-QQ-6 | **Statuses:** OPEN → CLAIMED → ANSWERED → APPROVED (indexed) or REJECTED (not indexed) / CLOSED (duplicate, out of scope). |
| FR-QQ-7 | **SLA:** target first answer within 1 business day **[A]**; reminder at 50% of SLA, escalation to project owner / team lead when breached. |
| FR-QQ-8 | The asker and all followers are notified (chat thread, Slack DM, or email) when the question is answered. |
| FR-QQ-9 | **Answering UI:** answerer writes the answer, can attach links to Confluence pages, and sees a ConRAG-drafted answer from nearby docs as a starting point **[A]**. |
| FR-QQ-10 | **Quality gate before indexing:** an answer is added to the knowledge base only after approval by the answerer (self-approve) or the project owner, per team setting. The approver sets a **review/expiry date** (default 6 months **[A]**). |
| FR-QQ-11 | **Knowledge-base write:** approved answers are stored as Q&A entries (question + answer + links), chunked, embedded with the same model, and indexed with `source_type = team_answer`, project id, team id, author, approver, date, and the **project's ACL** (or a narrower ACL if the answerer restricts it). Indexed within 5 minutes. |
| FR-QQ-12 | **Citation:** when a Q&A entry is used, the answer cites it as "Answered by &lt;name&gt;, &lt;team&gt;, &lt;date&gt;" with a link to the ticket. If a Confluence page and a Q&A entry conflict, the newer one is preferred and both are shown (FR-GEN-5). |
| FR-QQ-13 | **Lifecycle:** Q&A entries past their expiry date are demoted in ranking and sent to the owner for re-confirmation; owners can edit, retire, or delete entries, which removes them from the index and purges related cache entries. |
| FR-QQ-14 | **Close the doc gap:** each approved Q&A entry is listed in the project's weekly doc-gap report (FR-FB-1) with a one-click option to publish it to the project's Confluence FAQ page **[A]** (v2, since Confluence write-back is out of scope for v1). |
| FR-QQ-15 | **Cache interaction:** "I don't know" responses are cached for at most 1 hour **[A]**, and are purged for that project as soon as a new Q&A entry is indexed. |
| FR-QQ-16 | **Abuse and privacy:** rate limit tickets per user; guardrails run on both questions and team answers (PII/secret redaction) before indexing. |

### 5.9 Agentic workflow (FR-AGT)

For complex questions, the system runs as a small set of cooperating agents **[A]** (Bedrock Agents multi-agent collaboration or LangGraph):

| Agent | Responsibility |
| --- | --- |
| Router / supervisor | Classify the question (single-project lookup, cross-project comparison, people/ownership, out of scope) and pick the flow. Uses a small, cheap model. |
| Retriever | Runs FR-RET; can issue multiple sub-queries for multi-part questions. |
| Answerer | Generates the grounded, cited answer. |
| Verifier | Runs citation verification and confidence scoring; can send the task back to the Retriever once. |

Requirements: maximum 2 retries and a hard **step and token budget per request**; every tool call and agent step traced; simple questions bypass the multi-agent path to save cost and latency.

---

## 6. Evaluation (FR-EVAL)

Manual testing of about 180 cases does not scale or catch regressions. Evaluation must be automated.

| ID | Requirement |
| --- | --- |
| FR-EVAL-1 | **Golden dataset:** at least 300 question/answer/source triples **[A]** across projects, built from real questions (Slack history), project owner input, and synthetic questions generated from pages and reviewed by humans. Includes unanswerable and no-access questions. |
| FR-EVAL-2 | **RAGAS metrics** on every change to prompts, chunking, models, or retrieval: faithfulness, answer relevancy, context precision, context recall, answer correctness. |
| FR-EVAL-3 | **Retrieval metrics:** Recall@k, MRR, nDCG@k on the golden set. |
| FR-EVAL-4 | **CI gate:** a pull request that drops faithfulness or context recall by more than 2 points fails. |
| FR-EVAL-5 | **Experiments:** compare chunk sizes, overlap, embedding models, reranker on/off, and LLMs on the same golden set; results stored and versioned. |
| FR-EVAL-6 | **Online eval:** sample 1–5% of production traffic, score with LLM-as-judge (faithfulness, relevance), and correlate with user feedback. |
| FR-EVAL-7 | **Safety tests:** prompt-injection, ACL-leak (ask about restricted projects as an outsider), PII leakage; must pass 100%. |
| FR-EVAL-8 | Approved Q&A entries (question + answer + source) are added to the golden dataset as new test cases, so the eval set grows with real questions. |

---

## 7. Performance, scale, and caching (NFR-PERF)

### 7.1 Load assumptions **[A]**

- 1M requests/day ≈ 12 requests/s average, peak ~5× → **60 requests/s**.
- About 50k Confluence pages, ~1M chunks; ~2% of pages change per day.

### 7.2 Latency targets

| Metric | Target |
| --- | --- |
| Time to first token (p50 / p95) | 1.0 s / 2.5 s |
| Full answer (p95) | 6 s |
| Cached answer (p95) | 200 ms |
| Retrieval + rerank (p95) | 400 ms |

### 7.3 Caching strategy

"Use a cache" must specify what is cached, at which layer, and how it is invalidated:

| Layer | What is cached | Key | Invalidation | Expected effect |
| --- | --- | --- | --- | --- |
| L1 Exact answer cache (Redis) | Final answer + citations | hash(normalized question + project scope + **user permission fingerprint** + index version) | TTL 24 h; purge entries whose cited page ids change (page-id → cache-key reverse index updated on webhook) | Repeated FAQs served in ms at ~zero LLM cost |
| L2 Semantic cache (Redis vector / OpenSearch) | Answer for semantically similar questions | Question embedding, similarity ≥ 0.95 **[A]**, same permission fingerprint and project | Same page-id based purge + TTL 24 h | Catches paraphrases; threshold tuned by eval to avoid wrong hits |
| L3 Retrieval cache | Reranked chunk ids for a rewritten query | hash(rewritten query + ACL scope) | Bumped index version on any ingest to that project | Skips vector search + rerank |
| L4 Embedding cache | Query embeddings | hash(query text + model version) | Model version change only | Saves embedding calls |
| L5 LLM prompt caching (Bedrock) | Static system prompt + instructions prefix | Provider-managed | Provider TTL | Lowers input-token cost and TTFT |
| CDN / client | Static UI assets only | — | Deploy | — |

Other cost and latency levers: route simple questions to a small model; cap context to top 5–8 chunks; stream responses; batch ingestion embeddings; autoscale stateless API pods; target cache hit rate ≥ 40% **[A]**.

---

## 8. Non-functional requirements

| ID | Category | Requirement |
| --- | --- | --- |
| NFR-1 | Availability | 99.9% monthly for the query API; ingestion can degrade without affecting answering. |
| NFR-2 | Freshness | Page edits searchable within 5 minutes (p95). |
| NFR-3 | Security | Data encrypted in transit (TLS 1.2+) and at rest (KMS). Model calls stay within the company's cloud account/region; no training on company data. Secrets in Secrets Manager. |
| NFR-4 | Privacy | PII redacted in logs; audit logs access-controlled; retention policy configurable. |
| NFR-5 | Scalability | Horizontally scalable stateless API; index supports 10× growth in pages. |
| NFR-6 | Cost | Monthly budget alarms; cost per request tracked per team and project. |
| NFR-7 | Maintainability | Models, prompts, chunking parameters, and thresholds are versioned config, not code. |
| NFR-8 | Resilience | Retries with backoff on Confluence and Bedrock throttling; fallback model if the primary LLM is unavailable; circuit breaker returns "search results only" mode. |
| NFR-9 | Accessibility & i18n | WCAG 2.1 AA web UI; English and Vietnamese UI **[A]**. |

---

## 9. Observability and LLM metrics

Every request produces one trace (OpenTelemetry) covering: auth, cache lookup, query rewrite, retrieval, rerank, each agent step and tool call, LLM call (model, tokens in/out, latency), guardrail results, and final confidence. Metrics are grouped into the four standard groups:

### 9.1 Operational metrics
- Request rate, error rate, p50/p95/p99 latency (overall and per stage), time to first token.
- Tokens in/out per request, cost per request / per team / per project / per day.
- Cache hit rate per layer; Bedrock throttling count; ingestion lag and queue depth.

### 9.2 Quality metrics
- Faithfulness, answer relevancy, context precision/recall (offline RAGAS + online sampled judge).
- Retrieval Recall@k, MRR; rerank score distribution.
- User feedback: thumbs-up rate, CSAT, escalation rate, follow-up rephrasing rate.

### 9.3 Failure-analysis metrics
- "I don't know" rate and its breakdown: no relevant docs (doc gap) vs. low confidence vs. no access.
- **Question Queue:** tickets created per team/project, time to first answer, SLA breach rate, approval rate, share of answers coming from Q&A entries, and "learning rate" (drop in repeat "I don't know" for the same topic).
- Guardrail trigger rates (PII, injection, grounding failure), citation-verification failure rate.
- Error taxonomy on downvoted answers (retrieval miss, wrong chunk, outdated doc, generation error, ACL), reviewed weekly.
- **Drift:** shifts in question topic distribution and embedding distribution; drop in retrieval scores over time; new projects with low coverage.

### 9.4 Agentic metrics
- Steps per request, tool-call success rate, retries and loops hit, budget exhaustion rate.
- Router accuracy (on labelled set), task completion rate, cost and latency per agent.

### 9.5 Dashboards and alerts
- Dashboards: operations (SRE), quality (ML), cost (FinOps), and per-project usage (doc owners).
- Alerts (CloudWatch → SNS/PagerDuty/Slack): p95 latency > target for 10 min; error rate > 2%; faithfulness (online) drops > 5 points week over week; cost per day > budget; ingestion lag > 15 min; any ACL-leak test failure; a team's Question Queue SLA breach rate > 20%.

---

## 10. Assumptions summary

1. Confluence Cloud (not Data Center); REST API v2 and webhooks available.
2. AWS is the target cloud and Bedrock is approved for company data.
3. Space/page-tree to project mapping can be maintained in a config registry.
4. Load: 1M requests/day, peak ~60 req/s; ~50k pages.
5. Users and Confluence permissions resolve to the same SSO identity and groups.
6. English and Vietnamese questions are expected.
7. Target numbers in this document are starting points to be validated in a pilot.

## 11. Open questions

- Which spaces are in scope for the pilot, and which projects/teams participate?
- Is there data that must never be indexed (HR, legal, security spaces)?
- Required audit-log retention and data-residency constraints?
- Slack or Microsoft Teams?
- Who owns the golden dataset per project?
- Should team answers be self-approved or require project-owner approval before entering the knowledge base?
- Does each team already have an on-call rotation to assign queue tickets?

## 12. Delivery plan: 4 phases (suggested)

Requirements are split into four phases. A requirement ID listed in a phase is first delivered in that phase; every ID in Sections 5–8 is assigned to a phase. Durations are **[A]**.

| Phase | Name | Duration | Outcome |
| --- | --- | --- | --- |
| 1 | Core RAG (MVP) | 4 weeks | Cited answers on 2–3 pilot projects for a small allow-listed group, reviewed manually |
| 2 | Secure and measurable | 4 weeks | SSO and access control, guardrails, automated evaluation, richer retrieval; safe to open to all pilot users |
| 3 | Learning, scale, and pilot | 7 weeks | Question Queue, Slack bot, caching, dashboards; real users on pilot projects |
| 4 | Rollout and expansion | ongoing | All teams onboarded; semantic chunking, agentic flows, and new connectors |

### Phase 1: Core RAG (MVP), 4 weeks

**Goal:** an Asker can ask a question about a pilot project and get a fast, cited answer drawn from its Confluence pages, or an answer that says the context is insufficient.

**Constraint:** because SSO, full access control, and guardrails arrive in Phase 2, Phase 1 runs only on non-restricted pilot projects and is available to a small allow-listed group. It is not opened to the wider company.

**Week 1 (discovery):** confirm scope and open questions (Section 11), collect 100 real questions with their expected source pages, and pick 2–3 pilot projects and their teams.

**Build scope**

| Area | Code | Requirement |
| --- | --- | --- |
| Ingestion | FR-ING-1 | Connect to Confluence Cloud via REST API v2 with a read-only service account / OAuth app |
| | FR-ING-2 | Full initial crawl, then incremental sync via webhooks plus a 24 h reconciliation crawl |
| | FR-ING-3 | Map space / page tree → project → team using a config registry |
| | FR-ING-4 | Convert Confluence storage format to clean Markdown (headings, lists, tables, code, links) |
| | FR-ING-6 | Store per-document metadata, including URL, labels, and resolved ACL |
| | FR-ING-7 | Re-embed only changed chunks; delete chunks of deleted pages within 5 minutes |
| | FR-ING-9 | Embed every chunk (and each user query) with the same model; upsert into the hybrid vector + BM25 index with project, team, and ACL metadata |
| Chunking | FR-CHK-1 | Structure-aware split on H1–H3; keep tables and code blocks intact |
| | FR-CHK-3 | 300–800 token chunks with 10–15% overlap |
| | FR-CHK-4 | Prepend contextual header (`Project > Space > Page > Section`) before embedding |
| Retrieval | FR-RET-2 | Hybrid search (vector + BM25, reciprocal rank fusion), top 50 |
| | FR-RET-3 | Access-control filter applied inside the search query |
| | FR-RET-4 | Cross-encoder rerank to the top 5–8 above a score threshold |
| | FR-RET-6 | Restrict retrieval to the project selected in the UI (single-turn questions) |
| Generation | FR-GEN-1 | Answer only from retrieved context; say so when context is insufficient |
| | FR-GEN-2 | Inline `[n]` citations linking to Confluence page and section |
| UI | FR-UI-1 | Web chat with project selector, streaming answers, clickable citations |

**Exit criteria**
- The pilot team manually reviews the 100 collected questions: ≥ 70% **[A]** get a correct, cited answer, and unanswerable ones are not answered with invented content.
- Edits and deletions of pilot pages are reflected in answers within 1 day (webhooks and the reconciliation crawl working).

### Phase 2: Secure and measurable, 4 weeks

**Goal:** make answers safe and measurable so the system can be opened to all users of the pilot projects, including restricted pages.

**Scope**

| Area | Requirements |
| --- | --- |
| Ingestion | FR-ING-5 (PDF/DOCX text), FR-ING-8 (deprecated/archived pages flagged) |
| Chunking | FR-CHK-5 (small-to-big retrieval), FR-CHK-6 (configurable chunking parameters, tuned by eval) |
| Retrieval | FR-RET-1 (project detection and follow-up rewrite), FR-RET-5 (recency and authority boost) |
| Generation | FR-GEN-3 (citation verification), FR-GEN-4 (follow-up questions), FR-GEN-5 (conflicting sources), FR-GEN-6 (answer in the asker's language) |
| Guardrails | FR-GRD-1 (delimited context-only prompting), FR-GRD-2 (retrieval gate), FR-GRD-4 (Bedrock Guardrails: grounding, PII and secret redaction, injection detection), FR-GRD-5 (indirect prompt-injection defense), FR-GRD-6 (never output inaccessible content) |
| Access control | FR-ACL-1 (SSO), FR-ACL-2 (per-user page access), FR-ACL-3 (5-minute ACL propagation, hourly group refresh), FR-ACL-5 (audit log) |
| UI and channels | FR-UI-3 (feedback buttons), FR-UI-4 (REST API for other tools) |
| Evaluation | FR-EVAL-1 (golden dataset), FR-EVAL-2 (RAGAS baseline), FR-EVAL-3 (retrieval metrics), FR-EVAL-4 (CI gate), FR-EVAL-5 (experiments), FR-EVAL-7 (safety tests, including ACL-leak) |
| Non-functional | NFR-2 (5-minute freshness), NFR-3 (encryption, in-account model calls, secrets), NFR-4 (privacy), NFR-7 (versioned config); latency targets in 7.2 measured |

**Exit criteria**
- Faithfulness ≥ 0.90 on the golden set; CI gate (FR-EVAL-4) active.
- Safety tests, including ACL-leak tests, pass 100%.
- p95 full answer ≤ 8 s (tightened to 6 s in Phase 3); page edits searchable within 5 minutes.

### Phase 3: Learning, scale, and pilot, 7 weeks

**Goal:** make the system learn from unanswered questions and meet latency and cost targets. Build for 3 weeks, then run a 4-week pilot with real users on the pilot projects, with weekly eval and doc-gap reports and threshold tuning.

**Scope**

| Area | Requirements |
| --- | --- |
| Generation | FR-GEN-7 (send "I don't know" to the team) |
| Guardrails | FR-GRD-3 (confidence score and self-consistency) |
| Access control | FR-ACL-4 (permission-scoped cache keys) |
| UI and channels | FR-UI-2 (Slack/Teams bot) |
| Doc-owner loop | FR-FB-1, FR-FB-2 |
| Question Queue | FR-QQ-1 to FR-QQ-13, FR-QQ-15, FR-QQ-16 |
| Evaluation | FR-EVAL-6 (online eval), FR-EVAL-8 (golden-set growth from approved answers) |
| Caching | All cache layers in 7.3 (L1 exact, L2 semantic, L3 retrieval, L4 embedding, L5 prompt caching); latency targets in 7.2 enforced |
| Observability | Section 9: traces, operational and quality metrics, Question Queue metrics, dashboards, alerts |
| Non-functional | NFR-1 (availability), NFR-6 (cost tracking), NFR-8 (resilience) |

**Exit criteria**
- p95 full answer ≤ 6 s; cache hit rate ≥ 40%.
- ≥ 70% of pilot questions answered without escalation; ≥ 90% of queued questions answered within 1 business day.
- Repeat "I don't know" for already-answered questions < 5%.

### Phase 4: Rollout and expansion, ongoing

**Goal:** scale to the whole company and extend what the system can answer.

**Scope**

| Area | Requirements |
| --- | --- |
| Onboarding | Onboard remaining teams and spaces through the project registry (FR-ING-3); per-team Question Queue settings (FR-QQ-1) |
| Chunking | FR-CHK-2 (semantic split), chosen by eval results (FR-CHK-6) |
| Agentic workflow | FR-AGT: router, retriever, answerer, verifier with step and token budgets; agentic metrics in 9.4 |
| Question Queue | FR-QQ-14 (publish approved Q&A to the Confluence FAQ page; first Confluence write-back, v2) |
| Connectors (v2) | Jira, Git repos, Google Drive |
| Non-functional | NFR-5 (10× growth), NFR-9 (accessibility and Vietnamese UI) |

**Exit criteria**
- KPIs in 1.1 met across all onboarded teams.
- Agentic path improves answer correctness on multi-part and cross-project questions in the golden set without breaking the latency and cost budgets.

Project KPIs tracked during delivery: schedule performance (SPI, SV), cost performance (CPI, CV), CSAT from pilot users, and ROI (hours of project-member time saved × cost rate vs. run cost).
