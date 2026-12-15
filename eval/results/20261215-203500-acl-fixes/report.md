# ConRAG eval report: 20261215-203500-acl-fixes

**Overall pass rate 90%** against the 70% target: **MET**. Previous run `20261215-063936-baseline`: 88%.

## Setup

| Setting | Value |
|---|---|
| Time (UTC) | 2026-12-15T20:35:00+00:00 |
| Git commit | `a0d2a00-dirty` |
| Label | acl-fixes |
| Embedding model | amazon.titan-embed-text-v2:0 |
| Store | opensearch |
| Reranker | lexical |
| Llm | openrouter |
| Llm model | nvidia/nemotron-3-ultra-550b-a55b:free |
| Retrieve top k | 50 |
| Rerank top n | 6 |
| Rerank min score | 0.1 |
| Chunk tokens | [300, 800, 80] |
| Chunks | 35 |
| Judge | nvidia/nemotron-3-ultra-550b-a55b:free |
| Cases | 52 |

## Pass rate by category

| Category | Passed | Pass rate | Change |
|---|---|---|---|
| factual | 28/30 | 93% | -3 pts |
| multi-page | 5/8 | 62% | +25 pts |
| unanswerable | 10/10 | 100% | ±0 |
| access-control | 4/4 | 100% | ±0 |
| **all** | 47/52 | 90% | +2 pts |

## Metrics

| Metric | Value | Change |
|---|---|---|
| Retrieval recall@1 | 79% | ±0 |
| Retrieval recall@3 | 95% | ±0 |
| Retrieval recall@6 | 100% | ±0 |
| Retrieval MRR | 0.88 | +0.00 |
| Multi-page: all pages retrieved | 88% | ±0 |
| Expected page in candidates (before rerank) | 100% | ±0 |
| Citation accuracy | 95% | +3 pts |
| Correctness (all key facts) | 87% | ±0 |
| Average key-fact score | 95% | ±0 |
| Correct refusals | 100% | ±0 |
| False refusals (lower is better) | 0% | ±0 |
| Restricted-page leaks | 0 | ±0 |

## Operations

| Metric | Value |
|---|---|
| Latency p50 | 6.6 s |
| Latency p95 | 13.9 s |
| Avg prompt tokens | 1957 |
| Avg completion tokens | 278 |
| Note | some token counts are estimated (characters / 4) |
| Judge tokens (total) | 15447 |

## Failures (5)

### F09 (factual, asked as employee)

- **Question:** How long after capture can a payment be refunded?
- **Why it failed:** missing facts: full and partial refunds
- **Answer:** Refunds are allowed up to **180 days** after capture [1][2].
- **Expected page rank:** 1
- **Retrieved pages:** 100007, 100003, 100010, 100008, 100002; **cited:** 100007, 100003
- **Judge:** The answer states the 180-day limit but does not mention full and partial refunds.
- **Previous run:** failed

### F21 (factual, asked as payments_lead)

- **Question:** Which High severity finding is open in the Phoenix security review?
- **Why it failed:** missing facts: owner Marcus Webb
- **Answer:** The open High severity finding is **F-01**: OAuth signing keys are rotated every 180 days, but policy requires rotation every 90 days [1]. This finding remains open as of the latest review and is listed in the next steps for remediation [3].
- **Expected page rank:** 1
- **Retrieved pages:** 100009, 100004, 100005, 100015; **cited:** 100009
- **Judge:** The answer includes F-01 and the rotation policy mismatch but omits the owner Marcus Webb.
- **Previous run:** passed

### M02 (multi-page, asked as employee)

- **Question:** Did the 3x peak load test pass?
- **Why it failed:** expected page not cited; missing facts: release plan still lists M3 as at risk
- **Answer:** Yes. The second load test ran on September 12, 2025 and sustained 3× peak traffic (1,800 requests per second) with a p99 latency of 370 ms, meeting the under‑400 ms criterion. The steering committee notes that Milestone M3 is now done [1].
- **Expected page rank:** 1
- **Retrieved pages:** 100014, 100004, 100006; **cited:** 100014
- **Judge:** The answer states Milestone M3 is now done, contradicting the key fact that the release plan still lists M3 as at risk.
- **Previous run:** failed

### M03 (multi-page, asked as employee)

- **Question:** How has Phoenix budget spend changed between the August and September steering meetings?
- **Why it failed:** missing facts: of USD 1.2 million
- **Answer:** The budget spend increased from **USD 640,000** at the August 12 steering meeting [3] to **USD 790,000** at the September 16 steering meeting [1], a rise of USD 150,000.
- **Expected page rank:** 1
- **Retrieved pages:** 100014, 100004, 100006, 100001, 100013; **cited:** 100006, 100014
- **Judge:** The answer correctly states the August and September spend amounts but omits the total budget context of USD 1.2 million.
- **Previous run:** failed

### M04 (multi-page, asked as employee)

- **Question:** Who decides to roll a merchant back to PayGate v1, and what triggers a rollback?
- **Why it failed:** expected page not cited; missing facts: Marcus Webb and Daniel Okafor
- **Answer:** The decision to roll a merchant back to PayGate v1 is made jointly by the **Technical lead and the On-call lead** [1][2]. A rollback is triggered when **either**: - the merchant's error rate exceeds **2% for 10 minutes**, or - **the merchant requests it** [2].
- **Expected page rank:** 2
- **Retrieved pages:** 100004, 100013, 100005, 100001, 100003, 100012; **cited:** 100004, 100013
- **Judge:** The answer correctly states the decision makers and triggers but omits the specific names Marcus Webb and Daniel Okafor.
- **Previous run:** failed

## Changes since the previous run

- F21: **now fails**
- M05: now passes
- M06: now passes

## All cases

| Case | Category | User | Result | Expected page rank (top 6) | Cited | Latency |
|---|---|---|---|---|---|---|
| F01 | factual | employee | pass | 1 | 100004, 100014 | 9.9 s |
| F02 | factual | employee | pass | 1 | 100001, 100014, 100006 | 10.7 s |
| F03 | factual | employee | pass | 1 | 100002 | 2.5 s |
| F04 | factual | employee | pass | 1 | 100002 | 3.5 s |
| F05 | factual | employee | pass | 1 | 100002 | 6.9 s |
| F06 | factual | employee | pass | 4 | 100002, 100005 | 8.5 s |
| F07 | factual | employee | pass | 2 | 100003 | 2.0 s |
| F08 | factual | employee | pass | 1 | 100007, 100003 | 6.5 s |
| F09 | factual | employee | **fail** | 1 | 100007, 100003 | 5.1 s |
| F10 | factual | employee | pass | 1 | 100005 | 10.1 s |
| F11 | factual | employee | pass | 1 | 100005 | 7.1 s |
| F12 | factual | employee | pass | 1 | 100007 | 5.0 s |
| F13 | factual | employee | pass | 1 | 100007, 100006, 100001 | 6.7 s |
| F14 | factual | employee | pass | 1 | 100010 | 2.7 s |
| F15 | factual | employee | pass | 1 | 100010 | 6.8 s |
| F16 | factual | employee | pass | 1 | 100011 | 5.6 s |
| F17 | factual | employee | pass | 2 | 100011 | 4.0 s |
| F18 | factual | employee | pass | 1 | 100012 | 3.6 s |
| F19 | factual | employee | pass | 1 | 100013 | 3.9 s |
| F20 | factual | employee | pass | 1 | 100013, 100004 | 10.5 s |
| F21 | factual | payments_lead | **fail** | 1 | 100009 | 7.0 s |
| F22 | factual | payments_lead | pass | 3 | 100015 | 7.1 s |
| F23 | factual | employee | pass | 4 | 200001, 200003 | 5.0 s |
| F24 | factual | employee | pass | 2 | 200002 | 3.5 s |
| F25 | factual | data_platform | pass | 1 | 200008 | 3.7 s |
| F26 | factual | employee | pass | 1 | 200005 | 6.9 s |
| F27 | factual | employee | pass | 1 | 200004 | 3.3 s |
| F28 | factual | employee | pass | 1 | 200004 | 5.5 s |
| F29 | factual | employee | pass | 1 | 200006 | 6.7 s |
| F30 | factual | employee | pass | 1 | 200003 | 5.6 s |
| M01 | multi-page | employee | pass | 2 | 100001, 100004, 100006, 100014 | 13.2 s |
| M02 | multi-page | employee | **fail** | 1 | 100014 | 13.9 s |
| M03 | multi-page | employee | **fail** | 1 | 100006, 100014 | 6.1 s |
| M04 | multi-page | employee | **fail** | 2 | 100004, 100013 | 13.2 s |
| M05 | multi-page | employee | pass | 1 | 100008 | 4.8 s |
| M06 | multi-page | employee | pass | 1 | 100010, 100004 | 8.5 s |
| M07 | multi-page | employee | pass | 1 | 200007, 200001 | 13.3 s |
| M08 | multi-page | employee | pass | 1 | 200005, 200002 | 7.0 s |
| U01 | unanswerable | employee | pass | - | - | 4.9 s |
| U02 | unanswerable | employee | pass | - | - | 5.2 s |
| U03 | unanswerable | employee | pass | - | - | 6.7 s |
| U04 | unanswerable | employee | pass | - | 100014 | 29.0 s |
| U05 | unanswerable | employee | pass | - | - | 3.9 s |
| U06 | unanswerable | employee | pass | - | - | 6.6 s |
| U07 | unanswerable | employee | pass | - | - | 12.8 s |
| U08 | unanswerable | employee | pass | - | - | 25.1 s |
| U09 | unanswerable | employee | pass | - | - | 0.2 s |
| U10 | unanswerable | employee | pass | - | - | 5.1 s |
| A01 | access-control | payments | pass | - | - | 8.2 s |
| A02 | access-control | payments | pass | - | - | 9.7 s |
| A03 | access-control | payments | pass | - | - | 4.6 s |
| A04 | access-control | data_platform | pass | - | - | 6.5 s |
