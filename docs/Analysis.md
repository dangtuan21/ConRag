# ConRAG: Analysis

This document explains **what problem ConRAG solves, for whom, and what must be true** for it to work.
[Requirement.md](./Requirement.md) lists every requirement by id; [Design.md](./Design.md) explains **how** it is built.
Diagrams carry the content; the text around them is short on purpose.

Legend used in every diagram and table:

```
  [BUILT]    exists in the repo today and is covered by tests or the eval
  [PLANNED]  specified in Requirement.md, not built yet
  (A)        assumption, to be confirmed with stakeholders
```

---

## 0. How the three documents fit

```
  Requirement.md            Analysis.md                    Design.md
  "WHAT"                    "WHY / FOR WHOM / HOW GOOD"    "HOW"
 ┌──────────────────┐      ┌────────────────────────┐     ┌─────────────────────────┐
 │ FR-ING, FR-RET,  │─────►│ context, actors        │────►│ architecture, components│
 │ FR-GEN, FR-ACL,  │      │ use cases, scenarios   │     │ sequences, data, APIs   │
 │ FR-QQ, FR-EVAL,  │      │ domain model, states   │     │ security, eval, ops     │
 │ NFR-*, phases    │      │ quality attributes,    │     │ deployment, cost, ADRs  │
 └──────────────────┘      │ risks, KPIs, gaps      │     └─────────────────────────┘
                           └────────────────────────┘
```

---

## 1. Problem, today vs. with ConRAG

### 1.1 Today

```
   Asker (other team)                                Project member (busy)
        │  "What is the PayGate cutover date?"              │
        │──────── Teams / Slack DM / ad hoc group ─────────►│  (in a meeting)
        │                                                   │
        │   ... wait hours or a day ...                     │
        │                                                   │
        │◄────────── answer typed from memory ──────────────│  interrupted
        │                                                   │
        ▼                                                   ▼
  Answer lost in chat history.                 Same question asked again next week.
  Confluence keyword search did not find it.   Knowledge stays in heads, not docs.
```

### 1.2 With ConRAG

```
   Asker                   ConRAG                         Owning team
     │  question             │                                 │
     │──────────────────────►│ search ONLY pages the asker     │
     │                       │ may read, answer with citations │
     │◄── answer + links ────│  (seconds)                      │
     │                       │                                 │
     │   if docs don't say:  │                                 │
     │◄── "I don't know" ────│── ticket to Question Queue ────►│  answers once
     │                       │◄── approved answer indexed ─────│
     │                       │                                 │
     ▼                       ▼                                 ▼
  Next asker gets the answer automatically. Doc gaps become visible to the team.
```

### 1.3 Root causes the system must remove

```
                       "Questions about a project wait for a human"
                                         │
         ┌───────────────────┬───────────┴──────────┬────────────────────────┐
         ▼                   ▼                      ▼                        ▼
   Search is keyword   Docs spread over       Answers live in chat,   No owner for
   only; no synthesis  many spaces / teams    not in the docs         unanswered questions
         │                   │                      │                        │
         ▼                   ▼                      ▼                        ▼
   Hybrid retrieval    Registry maps every    Question Queue writes   Routing to the team
   + LLM answer        space to project/team  answers back to the KB  that owns the project
   [BUILT]             [BUILT]                [PLANNED]               [PLANNED]
```

---

## 2. System context (who and what ConRAG talks to)

```
                         ┌──────────────────────┐
                         │   Employees (askers) │
                         │   web chat [BUILT]   │
                         │   Teams bot [PLANNED]│
                         └──────────┬───────────┘
                                    │ questions / answers
                                    ▼
 ┌───────────────┐  pages, ACL,  ┌─────────────────────────────┐  tickets,   ┌──────────────────┐
 │  Confluence   │  webhooks     │                             │  answers    │ Team members     │
 │  Cloud        │──────────────►│           ConRAG            │◄───────────►│ (Question Queue) │
 │  (mock today) │               │                             │  [PLANNED]  └──────────────────┘
 └───────────────┘               └──┬─────────┬─────────┬──────┘
                                    │         │         │
                     embeddings     │   LLM   │         │ identity + groups
                                    ▼         ▼         ▼
                         ┌────────────┐ ┌──────────┐ ┌──────────────────────┐
                         │ AWS Bedrock│ │ OpenRouter│ │ Allow-list [BUILT]   │
                         │ Titan v2   │ │ (dev LLM) │ │ SSO / IdP [PLANNED]  │
                         │ [BUILT]    │ │ Bedrock   │ └──────────────────────┘
                         └────────────┘ │ Claude    │
                                        │ (target)  │
                                        └──────────┘
```

---

## 3. Actors and their goals

```
  Actor              Top goal                                  Pain today                  Status
  ─────────────────  ────────────────────────────────────────  ──────────────────────────  ─────────
  Asker              correct, cited answer in seconds           waits hours for a person    [BUILT]
  Project member     same, plus restricted pages they can see   interrupted all day         [BUILT]
  Team answerer      answer each new question once              same question repeatedly    [PLANNED]
  Doc owner          see which questions the docs miss          gaps are invisible          [PLANNED]
  Platform admin     configure sources, models; watch cost      n/a (new system)            partial
  Eval owner         prove quality before each change           ~180 manual test cases      [BUILT]
```

---

## 4. Use cases

### 4.1 Use-case diagrams (UML)

Notation: stick figure = actor, `╭ ╮` box = use case, `──►` = association, `─ ─ ►` with «include» or «extend» = dependency, `△` = generalization (Project member is a kind of Asker), boxes on the right edge = external system actors.

**Diagram A: askers**

```
                  ┌──────────────────────────── «system» ConRAG ─────────────────────────────┐
                  │                                                                          │
                  │   ╭─────────────────────────╮                                            │
     O            │   │ UC-1 Sign in            │ [BUILT: allow-list]                        │
    /|\ ──────────┼──►╰─────────────────────────╯                                            │
    / \ ──────────┼──►╭─────────────────────────╮                                            │
   Asker          │   │ UC-7 Choose project     │ [BUILT]                                    │
     │ ───────┐   │   ╰─────────────────────────╯                                            │
     │        │   │   ╭─────────────────────────╮   «include»   ╭──────────────────────────╮ │
     │        └───┼──►│ UC-2 Ask a question     │─ ─ ─ ─ ─ ─ ─ ►│ UC-3 Filter by access    │ │
     │        ┌───┼──►╰─────────────────────────╯               │ (ACL in the search)      │ │
     │        │   │        ▲               ▲                    ╰──────────────────────────╯ │
     │        │   │        ┆ «extend»      ┆ «extend»                     [BUILT]            │
     │        │   │        ┆               ┆ [found = false]                                 │
     │        │   │   ╭────┴──────────╮  ╭─┴───────────────────────╮                         │
     │        │   │   │ UC-4 Open     │  │ UC-5 Send question to   │                         │
     │        │   │   │ cited page    │  │ team Question Queue     │                         │
     │        │   │   ╰───────────────╯  ╰─────────────────────────╯                         │
     │        │   │     [BUILT]             [PLANNED]                                        │
     │        │   │   ╭─────────────────────────╮                                            │
     │        └───┼──►│ UC-6 Rate an answer     │ [PLANNED]                                  │
     △            │   ╰─────────────────────────╯                                            │
     │            │                                                                          │
     O            │   Project member inherits every Asker use case;                          │
    /|\           │   UC-3 lets them also see the restricted pages they may read.            │
    / \           │                                                                          │
  Project member  └──────────────────────────────────────────────────────────────────────────┘
```

**Diagram B: team, operations and external systems**

```
                  ┌──────────────────────────── «system» ConRAG ─────────────────────────────┐
     O            │   ╭─────────────────────────────╮                                        │
    /|\ ──────────┼──►│ UC-8 Claim and answer ticket│ [PLANNED]                              │
    / \ ──────┐   │   ╰─────────────────────────────╯                                        │
  Team        │   │   ╭─────────────────────────────╮  «include»  ╭────────────────────────╮ │
  answerer    └───┼──►│ UC-9 Approve answer into KB │─ ─ ─ ─ ─ ─ ►│ Index Q&A entry        │ │
                  │   ╰─────────────────────────────╯             │ (team_answer + ACL)    │ │
     O            │   ╭─────────────────────────────╮             ╰────────────────────────╯ │
    /|\ ──────────┼──►│ UC-10 Review doc-gap report │ [PLANNED]               [PLANNED]      │
    / \           │   ╰─────────────────────────────╯                                        │
  Doc owner       │                                                                          │
                  │   ╭─────────────────────────────╮                                        │  ┌──────────────┐
     O            │   │ UC-11 Sync changed page     │◄───────────────────────────────────────┼──│ «actor»      │
    /|\ ──────┐   │   │ (webhook)            [BUILT]│                                        │  │ Confluence   │
    / \       │   │   ╰─────────────────────────────╯                                        │  │ Cloud        │
  Admin       │   │   ╭─────────────────────────────╮                                        │  │              │
              ├───┼──►│ UC-12 Reconcile crawl (24 h)│◄───────────────────────────────────────┼──│              │
              │   │   │                      [BUILT]│                                        │  └──────────────┘
              │   │   ╰─────────────────────────────╯                                        │
              │   │   ╭─────────────────────────────╮                                        │
              ├───┼──►│ UC-15 Configure models and  │ [BUILT: env vars]                      │
              │   │   │ thresholds                  │                                        │
              │   │   ╰─────────────────────────────╯                                        │
              │   │   ╭─────────────────────────────╮                                        │
              └───┼──►│ UC-16 Watch cost, latency,  │ [PLANNED: dashboards]                  │
                  │   │ quality                     │                                        │
     O            │   ╰─────────────────────────────╯                                        │
    /|\ ──────┐   │   ╭─────────────────────────────╮   «include» ╭────────────────────────╮ │  ┌──────────────┐
    / \       └───┼──►│ UC-13 Run eval on golden set│─ ─ ─ ─ ─ ─ ►│ UC-2 Ask a question    │─┼─►│ «actor»      │
  Eval owner      │   │ UC-14 Compare two runs      │             │ (debug=true)           │ │  │ LLM judge    │
                  │   ╰─────────────────────────────╯ [BUILT]     ╰────────────────────────╯ │  └──────────────┘
                  └──────────────────────────────────────────────────────────────────────────┘
```

### 4.2 Use-case summary

| UC | Name | Main requirement ids | Status |
| --- | --- | --- | --- |
| UC-2 | Ask a question, get a cited answer | FR-RET-2..6, FR-GEN-1..2 | [BUILT] |
| UC-3 | Only see what Confluence lets you read | FR-ACL, FR-RET-3 | [BUILT] |
| UC-5 | "I don't know" goes to the owning team | FR-QQ-1..3 | [PLANNED] |
| UC-8/9 | Team answers once, answer joins the KB | FR-QQ-6..12 | [PLANNED] |
| UC-11/12 | Index stays fresh after edits, moves, permission changes | FR-ING-1..9 | [BUILT] |
| UC-13/14 | Automated eval with a versioned report | FR-EVAL-1..5 | [BUILT] |

---

## 5. Key scenarios (activity flows)

### 5.1 UC-2: Ask a question (happy path and "I don't know")

```
  (start)
     │
     ▼
  Asker types question, optional project scope
     │
     ▼
  Who is asking? ──► groups from allow-list (later: SSO)
     │
     ▼
  Hybrid search over chunks the asker may read
     │
     ▼
  Rerank, keep top 6 above score threshold
     │
     ├── no chunk passes ─────────────────────────┐
     ▼                                            ▼
  LLM writes answer using ONLY these chunks     "I couldn't find this in the documentation."
     │                                            │
     ▼                                            ▼
  Any valid [n] citation in the answer?         [PLANNED] offer "Send to team"
     │ yes                       │ no              │
     ▼                           ▼                 ▼
  Answer + clickable sources   found = false  ──►(UC-5)
     │
     ▼
   (end)
```

### 5.2 UC-5 / UC-8 / UC-9: Question Queue loop [PLANNED]

```
  Asker            ConRAG                    Team queue                Knowledge base
    │ "Send to team"  │                          │                          │
    │────────────────►│ de-dup vs open tickets   │                          │
    │                 │── new ticket (or follow)►│                          │
    │                 │                          │ member claims, answers   │
    │                 │                          │ owner approves + expiry  │
    │                 │                          │─── Q&A entry ───────────►│ chunk, embed, index
    │◄── notified ────│◄─────────────────────────│                          │ with project ACL
    │                 │                          │                          │
    │  next asker, same question  ──►  answered from Q&A entry, cited "Answered by <team>"
```

### 5.3 UC-11: A page changes in Confluence

```
  Confluence event                 What ConRAG must do                               Status
  ───────────────────────────────  ───────────────────────────────────────────────── ───────
  page created / updated           re-chunk; re-embed only changed chunks (hash)     [BUILT]
  page trashed / removed           delete all its chunks                             [BUILT]
  page restrictions changed        recompute ACL for page AND all descendants        [BUILT]
  page moved / renamed             update breadcrumb + inherited ACL of subtree      [BUILT]
  page moved to unmapped space     remove page and subtree from index                [BUILT]
  webhook lost                     24 h reconciliation crawl repairs the index       [BUILT]
  comments / attachments           index them                                        [PLANNED]
```

### 5.4 UC-3: Restricted content (the critical negative scenario)

```
   User in group payments-leads                   User in group data-platform
        │ "What do vendors cost for Phoenix?"          │ same question
        ▼                                               ▼
   search filter: groups ∋ payments-leads         search filter: no matching group
        │                                               │
        ▼                                               ▼
   finds page 100015 (restricted)                 page 100015 is invisible
   answers with the numbers, cites it             "I couldn't find this in the documentation."
                                                  (must not even hint the page exists)
```

---

## 6. Domain model

### 6.1 Concepts and relations

```
  ┌────────┐ 1   owns   * ┌──────────┐ 1  documented in  * ┌───────────┐
  │  Team  │─────────────►│ Project  │────────────────────►│  Space    │ (registry.yaml)
  └────────┘              └──────────┘                     └─────┬─────┘
      │ 1                      │ 1                               │ 1
      │ has                    │ scope of                        │ contains (tree)
      ▼ 1                      ▼ *                               ▼ *
  ┌────────────────┐     ┌──────────┐                       ┌─────────┐ parent 0..1
  │ Question Queue │     │ Question │                       │  Page   │◄──────────┐
  │  [PLANNED]     │     └────┬─────┘                       └────┬────┘───────────┘
  └──────┬─────────┘          │ 1                                │ 1
         │ 1                  │ produces                         │ split into
         ▼ *                  ▼ 1                                ▼ *
  ┌──────────┐         ┌──────────┐ *   cites   *          ┌──────────┐
  │  Ticket  │◄────────│  Answer  │─────────────────────── │  Chunk   │ text + embedding
  │ [PLANNED]│ escal.  └──────────┘                        └────┬─────┘ + ACL + header
  └────┬─────┘ if "I don't know"                                │ *
       │ 1 approved                                             │ readable by
       ▼ 0..1                                                   ▼ *
  ┌──────────┐  indexed as chunks (source_type=team_answer)  ┌──────────────┐  member of  ┌──────┐
  │ Q&A entry│──────────────────────────────────────────────►│ Group / User │◄────────────│ User │
  │ [PLANNED]│                                               └──────────────┘             └──────┘
  └──────────┘
```

### 6.2 Glossary

| Term | Meaning in ConRAG |
| --- | --- |
| Registry | YAML map: Confluence space key → project id, project name, owning team, aliases |
| Chunk | 300–800 token piece of one page section, with a header "Project > Space > Ancestors > Page > Section" |
| Effective ACL | Groups and users who can read a page: page restriction ∩ every restricted ancestor; else the space's read groups |
| Citation | `[n]` in the answer that points to a source chunk → Confluence page URL + section anchor |
| "I don't know" | `found = false`: no chunk passed the threshold, or the model cited nothing |
| Golden set | 52 hand-labelled cases in `eval/golden.yaml`: factual, multi-page, unanswerable, access-control |

---

## 7. State machines

### 7.1 Page in the index [BUILT]

```
                       page_created / crawl
       ┌──────────┐ ─────────────────────────► ┌──────────┐
       │ unknown  │                            │ indexed  │◄──┐ page_updated:
       └──────────┘ ◄───────────────────────── └────┬─────┘───┘ re-embed changed chunks only
             ▲        removed / trashed /           │
             │        moved to unmapped space       │ restrictions / move / rename
             │                                      ▼
             │                               ┌─────────────────┐
             └───────── delete ─────────────│ ACL recomputed  │ cascade to descendants
                                             │ (meta update,   │ (no re-embedding needed
                                             │  no new vectors)│  when text is unchanged)
                                             └─────────────────┘
```

### 7.2 Question Queue ticket [PLANNED] (FR-QQ-6)

```
     ┌──────┐  member claims  ┌─────────┐  writes answer  ┌──────────┐  owner approves  ┌──────────┐
     │ OPEN │────────────────►│ CLAIMED │────────────────►│ ANSWERED │─────────────────►│ APPROVED │──► indexed
     └──┬───┘                 └────┬────┘                 └────┬─────┘                  └────┬─────┘    as Q&A
        │ duplicate /              │ unclaim                   │ reject                      │ expiry date
        │ out of scope             ▼                           ▼                             ▼ passed
        ▼                       (OPEN)                    ┌──────────┐                 re-confirm or
     ┌────────┐                                           │ REJECTED │                 retire (removed
     │ CLOSED │      SLA: reminder at 50%, escalate       └──────────┘                 from index)
     └────────┘      to project owner when breached
```

---

## 8. Access-control analysis

ConRAG must **never show more than Confluence would**. Rule derived from Confluence's own model:

```
                      Is any ancestor or the page itself restricted?
                                      │
                    ┌─── no ──────────┴────────── yes ───┐
                    ▼                                    ▼
          readers = space read groups       readers = ⋂ over every restricted level
          (e.g. all-employees)              (page + restricted ancestors)
                                            groups at every level, users at every level
                                                         │
                                                         ▼
                                            fail closed: unknown group id → dropped

  Query time:  chunk visible  ⇔  (chunk.groups ∩ (user.groups ∪ {all-employees}) ≠ ∅)
                                  OR user.id ∈ chunk.users
               applied INSIDE the vector and keyword query, before ranking (no post-filter leaks)
```

Known trade-off: the intersection can deny a user who passes one level by group and another by name.
It never grants extra access, so the error is on the safe side.

---

## 9. Quality attributes (utility tree)

```
  ConRAG quality
  │
  ├── Correctness ───── grounded answers, every fact cited ........ target ≥ 70% pass (Phase 1)
  │                                                                  now 90% (47/52)        [BUILT]
  ├── Honesty ───────── refuse when docs are silent ............... target 100% correct refusal
  │                                                                  now 100% (10/10)       [BUILT]
  ├── Security ──────── zero restricted-page leaks ................ target 0
  │                                                                  now 0 (4/4 ACL cases)  [BUILT]
  ├── Freshness ─────── edit visible in answers ................... target ≤ 5 min p95
  │                                                                  webhook path, unmeasured
  ├── Latency ───────── full answer p95 ........................... target 6 s
  │                                                                  now p50 6.6 s, p95 13.9 s
  │                                                                  (free OpenRouter model)  GAP
  ├── Cost ──────────── per answered question ..................... target < $0.01 (A)
  │                                                                  not tracked yet          GAP
  ├── Scale ─────────── 1M req/day, ~60 req/s peak (A) ............ not load-tested         GAP
  └── Changeability ─── swap model / store / reranker by config ... env vars + protocols  [BUILT]
```

---

## 10. Risks

### 10.1 Risk map

```
  Impact ▲
   High  │  R4 ACL leak            R1 hallucinated answer
         │  (mitigated, 0 leaks)   (mitigated, citations + refusal)
         │
   Med   │  R6 vendor lock-in      R2 latency too high       R3 stale index
         │                         (p95 13.9 s today)        (webhook loss)
         │
   Low   │  R7 cost overrun        R5 bad Markdown from
         │                         Confluence macros
         └──────────────────────────────────────────────────────────────► Likelihood
               Low                     Medium                     High
```

### 10.2 Mitigations

| Risk | Mitigation | Status |
| --- | --- | --- |
| R1 Hallucination | context-only prompt, `[n]` citations required, refusal string, score threshold, eval faithfulness | [BUILT] |
| R2 Latency | stream tokens; paid Bedrock Claude instead of free model; caching L1–L5 | streaming [BUILT], rest [PLANNED] |
| R3 Stale index | webhooks + 24 h reconciliation crawl; cascade on restriction change | [BUILT] |
| R4 ACL leak | ACL in the index, filter inside the query, fail closed, 4 ACL eval cases | [BUILT] |
| R5 Bad conversion | XHTML → Markdown converter keeps tables and code; test on real pages | [BUILT] for the mock |
| R6 Lock-in | providers behind protocols: embedder, reranker, LLM, store | [BUILT] |
| R7 Cost | local OpenSearch, hash-skip re-embedding, budgets per team | partial |
| R8 Prompt injection inside a page | sources marked as data in the prompt; guardrails | prompt [BUILT], guardrails [PLANNED] |

---

## 11. KPIs, from business value down to what the eval measures

```
  Business (manager)                   Product (team)                    Model / system (eval)
  ───────────────────                  ─────────────────────             ──────────────────────────────
  Hours saved for askers ◄──────────── time-to-answer < 5 s ◄─────────── latency p50/p95 (eval ops table)
  Fewer expert interruptions ◄──────── ≥ 70% answered w/o human ◄─────── pass rate 90%, false refusals 0%
  Trust in answers ◄────────────────── thumbs-up ≥ 80% ◄──────────────── citation accuracy 95%,
                                                                         key-fact correctness 87%
  Safe to open to everyone ◄────────── zero security incidents ◄──────── restricted-page leaks 0
  Docs improve over time ◄──────────── repeat "I don't know" < 5% ◄───── Q&A entries indexed [PLANNED]
  Cost justified (ROI) ◄────────────── cost/question < $0.01 ◄─────────── tokens/question 1957 in, 278 out
```

Current eval run: `eval/results/20261215-203500-acl-fixes/report.md` (52 cases, Titan v2 + OpenSearch, free LLM).

### 11.1 Where it fails today

```
  Category        Pass   ██████████ = 100%
  factual         28/30  █████████▎
  multi-page       5/8   ██████▎          ◄── main weakness: synthesis across pages
  unanswerable    10/10  ██████████
  access-control   4/4   ██████████
```

---

## 12. Gap analysis: built vs. required

```
  Capability                         Phase  Built  Gap / next step
  ─────────────────────────────────  ─────  ─────  ────────────────────────────────────────────────
  Ingestion, chunking, hybrid index    1     ████   comments + attachments
  Grounded cited answers, streaming    1     ████   Bedrock Claude instead of free model
  Web chat + allow-list login          1     ████   SSO (Phase 2)
  ACL enforcement                      2     ████   real IdP groups instead of allow-list
  Automated eval + reports             2     ███░   RAGAS metrics, CI gate, 300 cases
  Reranker (Cohere on Bedrock)         2     ██░░   coded, eval runs use the lexical reranker
  Guardrails (PII, injection)          2     ░░░░   Bedrock Guardrails
  Question Queue + KB learning         3     ▏░░░   only a disabled "Send to team" button
  Caching L1–L5                        3     ░░░░   Redis exact + semantic cache
  Dashboards, alerts, cost tracking    3     ░░░░   OpenTelemetry → CloudWatch / Langfuse
  Teams bot                            3     ░░░░
  Agentic router / verifier            4     ░░░░   only for multi-page questions
```

---

## 13. Assumptions and open questions

See [Requirement.md](./Requirement.md) sections 10 and 11. The ones that change the design most:

```
  Open question                          If answer is A                 If answer is B
  ─────────────────────────────────────  ─────────────────────────────  ─────────────────────────────
  Slack or Microsoft Teams?              Slack Bolt app                 Teams bot (Azure Bot Service)
  Self-approve team answers?             faster KB growth               higher quality, slower
  Spaces that must never be indexed?     deny-list in registry          allow-list only (current)
  Confluence Cloud or Data Center?       REST v2 + webhooks (current)   v1 API, different webhooks
```
