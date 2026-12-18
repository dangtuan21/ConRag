# ConRAG: Phase 1 design

The diagrams here are drawn from the flows in [Requirement.md](./Requirement.md), section 4.1 "Flow diagrams". Each flow gets its own section.

Every element is tagged with the phase that delivers it ([Requirement.md](./Requirement.md), section 12):

```
  [P1]  Phase 1, Core RAG (MVP): built in the repo today
  [P2]  Phase 2, Secure and measurable
  [P3]  Phase 3, Learning, scale and pilot
```

So a diagram shows the whole flow, and the [P1] parts are what Phase 1 delivers.

---

## Flow A: Ask a question

Source: Requirement.md 4.1, Flow A. The flow runs: sign in → answer cache → router → hybrid retrieval → rerank → retrieval gate → LLM → guardrails and confidence → answer, or "I don't know" → Flow B.

### A.1 Use case diagram

Notation: stick figure = actor; `╭ ╮` = use case; `──►` = association; `─ ─ ►` with «include» = a step A1 always runs; «extend» = an outcome that replaces the normal answer when its condition holds; boxes outside the system edge = external actors.

```
                 ┌──────────────────────── «system» ConRAG: Flow A, Ask a question ─────────────────────────┐
                 │                                                                                          │
                 │                                ╭───────────────────────────────╮                         │
                 │                    «include»   │ A2 Sign in and resolve        │                         │   ┌─────────────┐
                 │               ┌─ ─ ─ ─ ─ ─ ─ ─►│ permissions         [P1 / P2] │─────────────────────────┼──►│ «actor»     │
                 │               ┆                ╰───────────────────────────────╯                         │   │ Identity    │
                 │               ┆                ╭───────────────────────────────╮                         │   │ (allow-list │
                 │               ├─ ─ ─ ─ ─ ─ ─ ─►│ A3 Look up answer cache  [P3] │                         │   │  → SSO)     │
                 │               ┆  «include»     ╰───────────────────────────────╯                         │   └─────────────┘
                 │               ┆                ╭───────────────────────────────╮                         │
                 │               ├─ ─ ─ ─ ─ ─ ─ ─►│ A4 Route: classify, detect    │                         │
     O           │               ┆  «include»     │ project, rewrite query   [P2] │                         │
    /|\          │  ╭────────────┴──────────╮     ╰───────────────────────────────╯                         │
    / \ ─────────┼─►│ A1 Ask a question     │     ╭───────────────────────────────╮                         │   ┌─────────────┐
   Asker         │  │ (web chat / Slack /   │─ ─ ►│ A5 Retrieve context: hybrid,  │─────────────────────────┼──►│ «actor»     │
  (web chat,     │  │  API)       [P1 / P3] │     │ ACL-filtered, top 50     [P1] │                         │   │ Embedding + │
   Slack, API)   │  ╰────────────┬──────────╯     ╰───────────────────────────────╯                         │   │ rerank      │
     │           │               ┆  «include»     ╭───────────────────────────────╮                         │   │ models      │
     │           │               ├─ ─ ─ ─ ─ ─ ─ ─►│ A6 Rerank to top 5–8 and      │─────────────────────────┼──►│ (Bedrock)   │
     │           │               ┆                │ apply retrieval gate     [P1] │                         │   └─────────────┘
     │           │               ┆                ╰───────────────────────────────╯                         │
     │           │               ┆  «include»     ╭───────────────────────────────╮                         │   ┌─────────────┐
     │           │               ├─ ─ ─ ─ ─ ─ ─ ─►│ A7 Generate grounded answer   │─────────────────────────┼──►│ «actor»     │
     │           │               ┆                │ with [n] citations       [P1] │                         │   │ LLM         │
     │           │               ┆                ╰───────────────────────────────╯                         │   │ (Claude on  │
     │           │               ┆  «include»     ╭───────────────────────────────╮                         │   │  Bedrock)   │
     │           │               └─ ─ ─ ─ ─ ─ ─ ─►│ A8 Verify: guardrails,        │                         │   └─────────────┘
     │           │                                │ citations, confidence    [P2] │                         │
     │           │                                ╰───────────────────────────────╯                         │
     │           │   «extend» A1, each with its condition:                                                  │
     │           │   ╭─────────────────────────╮ ╭─────────────────────────╮ ╭─────────────────────────╮    │
     │           │   │ A9 Get cached answer    │ │ A10 Get polite refusal  │ │ A11 Get "I don't know"  │    │
     │           │   │ [cache hit]         [P3]│ │ [out of scope]      [P2]│ │ + closest pages         │    │
     │           │   ╰─────────────────────────╯ ╰─────────────────────────╯ │ [below threshold or     │    │
     │           │                                                           │ confidence < T]    [P1] │    │
     │           │                                                           ╰─────────────────────────╯    │
     │           │                                                                                          │
     │           │   ╭─────────────────────────╮                             ╭─────────────────────────╮    │
     └───────────┼──►│ A12 Open a cited        │                             │ A13 Send to team        │    │
                 │   │ Confluence page     [P1]│                             │ → Flow B                │    │
                 │   ╰─────────────────────────╯                             │  «extend» A11       [P3]│    │
                 │                                                           ╰─────────────────────────╯    │
                 └──────────────────────────────────────────────────────────────────────────────────────────┘
```

### A.2 Component diagram

Notation: `┌ ┐` with «component» = a replaceable part; `«subsystem»` frame = a deployable service; `(` = required interface; `○` = provided interface; `──(○──►` = the component on the left needs the interface that the box on the right provides; `▼` = the order the orchestrator calls the steps.

```
┌─ «subsystem» Channels ───────────────────────────────────────────────────────────────┐
│ ┌─────────────────────────┐  ┌─────────────────────────┐  ┌────────────────────────┐ │
│ │ «component»        [P1] │  │ «component»        [P3] │  │ «component»       [P2] │ │
│ │ Web chat UI             │  │ Slack / Teams bot       │  │ REST API client        │ │
│ │ cr-frontend (React)     │  │                         │  │ (other tools)          │ │
│ └────────────┬────────────┘  └──────────┬──────────────┘  └────────────┬───────────┘ │
└──────────────┼──────────────────────────┼──────────────────────────────┼─────────────┘
               └──────────────────────────┬──────────────────────────────┘
                                          (   IChat required by every channel
                                          ○   IChat provided: HTTPS, session cookie (SSO token in P2), SSE stream
                                          │
┌─ «subsystem» cr-backend ─────────────────────────────────────────────────────────────┐
│                   ┌─────────────────────┴─────────────────────┐  IIdentity           │      ┌─────────────────────────┐
│                   │ «component» Auth + permissions     [P1]   │──(○──────────────────┼─────►│ «external»              │
│                   │ allow-list now, SSO in [P2]               │                      │      │ Identity source         │
│                   │ → user id, groups, permission fingerprint │                      │      │ allow-list → IdP (SSO)  │
│                   └─────────────────────┬─────────────────────┘                      │      └─────────────────────────┘
└─────────────────────────────────────────┼────────────────────────────────────────────┘
                                          (   IAsk required by cr-backend
                                          ○   IAsk provided: POST /ask {question, project, user{id, groups}}
                                          │
┌─ «subsystem» cr-ai ─────────────────────┼────────────────────────────────────────────┐
│                                         │                                            │
│                   ┌─────────────────────┴─────────────────────┐                      │
│                   │ «component» Ask orchestrator        [P1]  │                      │
│                   │ api.py, generation/answerer.py            │                      │
│                   │ runs the steps below in order             │                      │
│                   └─────────────────────┬─────────────────────┘                      │
│                                         ▼                                            │
│                   ┌───────────────────────────────────────────┐  ICache              │      ┌─────────────────────────┐
│                   │ «component» Answer cache            [P3]  │──(○──────────────────┼─────►│ «external» Valkey       │
│                   │ exact + semantic; key has fingerprint     │                      │      │ (ElastiCache)      [P3] │
│                   │ hit → return cached answer (A9)           │                      │      └─────────────────────────┘
│                   └─────────────────────┬─────────────────────┘                      │
│                                         ▼                                            │
│                   ┌───────────────────────────────────────────┐  ILLM                │      ┌─────────────────────────┐
│                   │ «component» Router                  [P2]  │──(○──────────────────┼─────►│ «external» small LLM    │
│                   │ classify, detect project, rewrite         │                      │      │ (Haiku-class)      [P2] │
│                   │ out of scope → refusal (A10)              │                      │      └─────────────────────────┘
│                   └─────────────────────┬─────────────────────┘                      │
│                                         ▼                                            │
│                   ┌───────────────────────────────────────────┐  IEmbed              │      ┌─────────────────────────┐
│                   │ «component» Retriever               [P1]  │──(○──────────────────┼─────►│ «external» Bedrock      │
│                   │ retrieval/retriever.py                    │                      │      │ Titan Embed v2     [P1] │
│                   │ ACL filter → kNN + BM25 → RRF top 50      │                      │      └─────────────────────────┘
│                   │ searches Confluence chunks, and           │  ISearch             │      ┌─────────────────────────┐
│                   │ team Q&A entries in [P3]                  │──(○──────────────────┼─────►│ «external» OpenSearch   │
│                   └─────────────────────┬─────────────────────┘                      │      │ kNN + BM25 index   [P1] │
│                                         ▼                                            │      └─────────────────────────┘
│                   ┌───────────────────────────────────────────┐  IRerank             │      ┌─────────────────────────┐
│                   │ «component» Reranker + gate         [P1]  │──(○──────────────────┼─────►│ «external» Cohere Rerank│
│                   │ providers/reranker.py                     │                      │      │ 3.5 on Bedrock     [P2] │
│                   │ top 6; below 0.1 → "I don't know"         │                      │      │ (lexical one in P1)     │
│                   └─────────────────────┬─────────────────────┘                      │      └─────────────────────────┘
│                                         ▼                                            │
│                   ┌───────────────────────────────────────────┐  ILLM                │      ┌─────────────────────────┐
│                   │ «component» Generator               [P1]  │──(○──────────────────┼─────►│ «external» LLM          │
│                   │ generation/prompt.py, providers/llm.py    │                      │      │ Claude on Bedrock       │
│                   │ grounded prompt, [n] citations            │                      │      │ (OpenRouter in dev) [P1]│
│                   └─────────────────────┬─────────────────────┘                      │      └─────────────────────────┘
│                                         ▼                                            │
│                   ┌───────────────────────────────────────────┐  IGuard              │      ┌─────────────────────────┐
│                   │ «component» Verifier             [P2/P3]  │──(○──────────────────┼─────►│ «external» Bedrock      │
│                   │ guardrails, citation check,               │                      │      │ Guardrails         [P2] │
│                   │ confidence < T → "I don't know"           │                      │      └─────────────────────────┘
│                   └─────────────────────┬─────────────────────┘                      │
│                                         ▼                                            │
│                   ┌───────────────────────────────────────────┐  ITrace              │      ┌─────────────────────────┐
│                   │ «component» Trace logger            [P3]  │──(○──────────────────┼─────►│ «external» CloudWatch   │
│                   │ one trace per question,                   │                      │      │ + Langfuse         [P3] │
│                   │ answer written to cache                   │                      │      └─────────────────────────┘
│                   └───────────────────────────────────────────┘                      │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

### A.3 Sequence diagram

Notation: boxes on top = lifelines (Bedrock covers Titan, Cohere Rerank and Guardrails; LLM is Claude on Bedrock, OpenRouter in dev); `█` = active; `──►` = call; `┄┄►` = reply or stream; `──┐ ◄─┘` = internal step; `alt` frames = the branches of Flow A, in the same order as the flow.

```
      ┌───────┐     ┌──────────┐       ┌─────┐        ┌──────┐          ┌───┐         ┌───────┐     ┌──────────┐
      │Channel│     │cr-backend│       │cr-ai│        │Valkey│          │LLM│         │Bedrock│     │OpenSearch│
      └───┬───┘     └─────┬────┘       └──┬──┘        └───┬──┘          └─┬─┘         └───┬───┘     └─────┬────┘
          │ POST /api/ask {q, project}    │               │               │               │               │
          │──────────────►│               │               │               │               │               │
          │               █──┐ check session → user, groups [P1 allow-list, P2 SSO]       │               │
          │               █◄─┘            │               │               │               │               │
┌─ alt [no valid session] ───────────────────────────────────────────────────────────────────────────────────────┐
│         │ 401: sign in  █               │               │               │               │               │      │
│         │◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │               │      │
├─ [signed in] ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┤
│         │               █ POST /ask {q, project, user}  [P1]            │               │               │      │
│         │               █──────────────►│               │               │               │               │      │
│         │               █               █──┐ permission fingerprint = hash(groups)  [P3]│               │      │
│         │               █               █◄─┘            │               │               │               │      │
│         │               █               █ GET exact / semantic key  [P3]│               │               │      │
│         │               █               █──────────────►│               │               │               │      │
│         │               █               █ cached answer or miss         │               │               │      │
│         │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│               │               │               │      │
│┌─ alt [cache hit  [P3]] ──────────────────────────────────────────────────────────────────────────────────────┐│
││        │               █ SSE cached answer + citations │               │               │               │     ││
││        │               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │     ││
│├─ [cache miss] ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┤│
││        │               █               █ route: classify, project, rewrite [P2]        │               │     ││
││        │               █               █──────────────────────────────►│               │               │     ││
││        │               █               █ in scope? project, query      │               │               │     ││
││        │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│               │               │     ││
││┌─ alt [out of scope  [P2]] ─────────────────────────────────────────────────────────────────────────────────┐││
│││       │               █ SSE polite refusal            │               │               │               │    │││
│││       │               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │    │││
││├─ [in scope] ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┤││
│││       │               █               █ Titan v2: embed(query)  [P1]  │               │               │    │││
│││       │               █               █──────────────────────────────────────────────►│               │    │││
│││       │               █               █ vector[1024]  │               │               │               │    │││
│││       │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│               │    │││
│││       │               █               █ kNN + BM25, ACL filter, top 50 [P1]           │               │    │││
│││       │               █               █──────────────────────────────────────────────────────────────►│    │││
│││       │               █               █ hits (2 lists)│               │               │               │    │││
│││       │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│    │││
│││       │               █               █──┐ RRF fuse → top 50  [P1]    │               │               │    │││
│││       │               █               █◄─┘            │               │               │               │    │││
│││       │               █               █ Cohere rerank → top 6  [P2]   │               │               │    │││
│││       │               █               █──────────────────────────────────────────────►│               │    │││
│││       │               █               █ scores (P1: lexical, in-process)              │               │    │││
│││       │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│               │    │││
│││┌─ alt [best score ≥ threshold  [P1]] ─────────────────────────────────────────────────────────────────────┐│││
││││      │               █               █ grounded prompt + sources  [P1]               │               │   ││││
││││      │               █               █──────────────────────────────►│               │               │   ││││
││││      │               █               █ answer tokens (stream)        │               │               │   ││││
││││      │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│               │               │   ││││
││││      │               █               █ Guardrails: grounding, PII  [P2]              │               │   ││││
││││      │               █               █──────────────────────────────────────────────►│               │   ││││
││││      │               █               █ pass / block  │               │               │               │   ││││
││││      │               █               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄│               │   ││││
││││      │               █               █──┐ verify [n] citations, confidence  [P2/P3]  │               │   ││││
││││      │               █               █◄─┘            │               │               │               │   ││││
││││┌─ alt [confidence ≥ T] ─────────────────────────────────────────────────────────────────────────────────┐││││
│││││     │               █ SSE tokens + citations, done  [P1]            │               │               │  │││││
│││││     │               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │  │││││
│││││     │               █               █ SET answer, page ids  [P3]    │               │               │  │││││
│││││     │               █               █──────────────►│               │               │               │  │││││
││││├─ [confidence < T  [P3]] ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┤││││
│││││     │               █ SSE "I don't know" + closest pages            │               │               │  │││││
│││││     │               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │  │││││
││││└────────────────────────────────────────────────────────────────────────────────────────────────────────┘││││
│││├─ [below threshold  [P1]] ┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┤│││
││││      │               █ SSE "I couldn't find this", found=false       │               │               │   ││││
││││      │               █◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │   ││││
│││└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘│││
││└────────────────────────────────────────────────────────────────────────────────────────────────────────────┘││
│└──────────────────────────────────────────────────────────────────────────────────────────────────────────────┘│
│         │               █               █──┐ log one trace per question  [P3]           │               │      │
│         │               █               █◄─┘            │               │               │               │      │
│         │ SSE relay, as it arrives (URLs rewritten)     │               │               │               │      │
│         │◄┄┄┄┄┄┄┄┄┄┄┄┄┄┄█               │               │               │               │               │      │
└────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
          │ found=false → offer "Send to team" → Flow B  [P3]             │               │               │
          │               │               │               │               │               │               │
```

Notes:

- In Phase 1, the steps tagged [P2] and [P3] are skipped: no cache, no router, lexical rerank inside cr-ai, and no guardrails. Tokens stream straight to the user, and `found` is true only if the answer cites at least one source.
- From Phase 2, the verifier must pass before the user sees the answer. cr-ai holds the tokens and sends each sentence once it passes, so the user still sees text early.
- The cache key includes the permission fingerprint, so a cached answer never goes to a user with different access.

### A.4 Deployment diagram: target for the whole flow

Notation: «device» = user machine; «node» = infrastructure that runs our software; «ECS Fargate service» = container service; «artifact» = the image we ship; «service» / «external» = managed or third-party service; lines = communication paths with protocol.

```
 ┌───────────────────────┐        ┌───────────────────────┐        ┌───────────────────────┐
 │ «device» Laptop       │        │ «device» Teams client │        │ «device» Other tool   │
 │ browser: web chat [P1]│        │ chat app         [P3] │        │ REST client      [P2] │
 └───────────┬───────────┘        └───────────┬───────────┘        └───────────┬───────────┘
             │ HTTPS                          │ HTTPS                          │ HTTPS + API key
             │                    ┌───────────┴───────────┐                    │
             │                    │ «external» Azure Bot  │                    │
             │                    │ Service          [P3] │                    │
             │                    └───────────┬───────────┘                    │
 ┌───────────┼────────────────────────────────┼────────────────────────────────┼──────── «cloud» AWS account, one region ─┐
 │           ▼                                ▼                                ▼                                          │
 │ ┌──────────────────────────────────────────────────────────────────────────────────────┐   ┌─────────────────────────┐ │
 │ │ «node» Application Load Balancer: TLS termination, WAF                         [P2]  │   │ «node» CloudFront + S3  │ │
 │ └──────────────────────────────────────────┬───────────────────────────────────────────┘   │ web chat static files   │ │
 │                                            │                                               │ (cr-frontend dist)  [P2]│ │
 │ ┌──────────────────────────────────────────┼─── «node» VPC, private subnets, 2 AZ ─────┐   └─────────────────────────┘ │
 │ │                                          ▼                                          │                                │
 │ │ ┌──────────────────────────────────────────────┐                                    │   ┌──────────────────────────┐ │
 │ │ │ «ECS Fargate service» cr-backend       [P1]  │ OIDC                               │   │ «external» Identity      │ │
 │ │ │ «artifact» cr-backend image                  │────────────────────────────────────┼──►│ provider: Entra / Okta   │ │
 │ │ │ auth, permissions, SSE relay; 2..N tasks     │                                    │   │ SSO [P2]; P1: users.yaml │ │
 │ │ └──────────────────────┬───────────────────────┘                                    │   └──────────────────────────┘ │
 │ │                        │ HTTP POST /ask, SSE back                                   │                                │
 │ │                        ▼                                                            │                                │
 │ │ ┌──────────────────────────────────────────────┐                                    │                                │
 │ │ │ «ECS Fargate service» cr-ai (query)    [P1]  │                                    │                                │
 │ │ │ «artifact» cr-ai image, role = query         │                                    │                                │
 │ │ │ orchestrator, router, retriever, reranker,   │                                    │                                │
 │ │ │ generator, verifier; 2..N tasks              │                                    │                                │
 │ │ └───┬──────────────────┬───────────────────┬───┘                                    │                                │
 │ │     │ RESP (TLS)       │ HTTPS :443        │ VPC endpoint (PrivateLink)             │                                │
 │ │     ▼                  ▼                   ▼                                        │                                │
 │ │ ┌──────────────┐ ┌──────────────────┐ ┌─────────────────────────────────────────┐   │                                │
 │ │ │ «node»       │ │ «node» OpenSearch│ │ «service» Amazon Bedrock                │   │                                │
 │ │ │ ElastiCache  │ │ managed, 2-3 data│ │ Titan Embed v2 (query vectors)    [P1]  │   │                                │
 │ │ │ Valkey       │ │ nodes, multi-AZ  │ │ Claude (answers)                  [P1]  │   │                                │
 │ │ │ answer cache │ │ index            │ │ Haiku-class (router)              [P2]  │   │                                │
 │ │ │ L1/L2   [P3] │ │ conrag-chunks[P1]│ │ Cohere Rerank 3.5                 [P2]  │   │                                │
 │ │ └──────────────┘ └──────────────────┘ │ Guardrails                        [P2]  │   │                                │
 │ │                                       └─────────────────────────────────────────┘   │                                │
 │ └─────────────────────────────────────────────────────────────────────────────────────┘                                │
 │   ┌───────────────────────────────────────────────┐  ┌──────────────────────────────────────┐                          │
 │   │ «service» CloudWatch + X-Ray (OTel) traces,   │  │ «service» Secrets Manager, KMS       │                          │
 │   │ metrics, alarms; Langfuse for LLM traces [P3] │  │ API keys, session secret         [P2]│                          │
 │   └───────────────────────────────────────────────┘  └──────────────────────────────────────┘                          │
 └────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- cr-backend and cr-ai are stateless, so they scale out by adding tasks. All state lives in OpenSearch, Valkey and Bedrock.
- cr-ai reaches Bedrock through a VPC endpoint, so question and document text never cross the public internet.
- The ingestion worker (Flow C) and the Question Queue (Flow B) also run in this VPC. They are left out here because Flow A doesn't use them.

### A.5 Deployment diagram: Phase 1 as built today

Phase 1 runs on one developer Mac. Mock Confluence is there for ingestion (Flow C); Flow A uses only the browser, cr-backend, cr-ai, OpenSearch, Bedrock Titan and the LLM.

```
 ┌──────────────────────────────────── «device» Developer Mac (macOS) ──────────────────────────────────────┐
 │                                                                                                          │
 │  ┌─ «execution env» Web browser ─┐                                                                       │
 │  │  «artifact» cr-frontend SPA   │                                                                       │
 │  │  (React build in dist/)       │                                                                       │
 │  └──────────────┬────────────────┘                                                                       │
 │                 │ HTTP :8001  (session cookie, SSE)                                                      │
 │  ┌──────────────┴─────────────── «execution env» Python venvs (start-all.sh) ─────────────────────────┐  │
 │  │                                                                                                    │  │
 │  │  ┌────────────────────────┐  HTTP :8000   ┌────────────────────────┐  HTTP :8090   ┌─────────────┐ │  │
 │  │  │ «artifact» cr-backend  │──────────────►│ «artifact» cr-ai       │──────────────►│ «artifact»  │ │  │
 │  │  │ uvicorn app.main       │  /ask (SSE)   │ uvicorn app.main       │  REST v2      │ mock        │ │  │
 │  │  │ users.yaml             │               │ registry.yaml, .env    │◄──────────────│ Confluence  │ │  │
 │  │  └────────────────────────┘               └───────────┬────────────┘  webhooks     └─────────────┘ │  │
 │  └───────────────────────────────────────────────────────┼────────────────────────────────────────────┘  │
 │                                                          │ HTTP :9200                                    │
 │  ┌──────────────────── «execution env» Docker Desktop ───┴──────────────┐                                │
 │  │  «container» opensearch 2.17.1 (single node)                         │                                │
 │  │  «artifact» index conrag-chunks      volume cr-ai_opensearch-data    │                                │
 │  └──────────────────────────────────────────────────────────────────────┘                                │
 └──────────────────────────────────────────────────────────────┬───────────────────────────────────────────┘
                                                                │ HTTPS (internet)
                          ┌─────────────────────────────────────┴───────────────────────┐
                          ▼                                                             ▼
          ┌──────────────────────────────────┐                        ┌──────────────────────────────────┐
          │ «cloud node» AWS us-east-1       │                        │ «cloud node» OpenRouter          │
          │ Bedrock: amazon.titan-embed-     │                        │ LLM for answers + eval judge     │
          │ text-v2:0 (embeddings)           │                        │ (free model, dev only)           │
          └──────────────────────────────────┘                        └──────────────────────────────────┘
```

### A.6 Trace: Flow A box → use case → component

| Flow A box (Requirement 4.1) | Use case | Component | Code today | Phase |
| --- | --- | --- | --- | --- |
| Asker (web chat / Slack / API) | A1 | Channels: Web chat UI, Slack / Teams bot, REST API client | `source/cr-frontend` | P1 web, P2 API, P3 bot |
| SSO login / permissions → 401 | A2 | cr-backend: Auth + permissions | `cr-backend/app/auth.py` (allow-list) | P1 allow-list, P2 SSO |
| Answer cache (exact + semantic) → hit | A3, A9 | Answer cache | — | P3 |
| Router: classify, detect project, rewrite → out of scope | A4, A10 | Router | — | P2 |
| Hybrid retrieval, ACL-filtered, top 50 | A5 | Retriever | `retrieval/retriever.py`, `index/opensearch_store.py` | P1 (Q&A entries P3) |
| Rerank → top 5–8 | A6 | Reranker + gate | `providers/reranker.py` | P1 lexical, P2 Cohere |
| Retrieval gate → below threshold | A6, A11 | Reranker + gate | `Retriever.retrieve()` threshold 0.1 | P1 |
| LLM: grounded answer + citations | A7 | Generator | `generation/prompt.py`, `generation/answerer.py`, `providers/llm.py` | P1 |
| Guardrails + citation verification + confidence | A8, A11 | Verifier | only "answer must cite something" today | P2 / P3 |
| Return answer, write to cache, log trace | A1, A12 | Ask orchestrator, Trace logger | SSE events: token, citations, done | P1 answer, P3 cache + trace |
| "I don't know" + closest pages; "Send to team" | A11, A13 | → Flow B | `NOT_FOUND` text; button disabled | P1 text, P3 queue |
