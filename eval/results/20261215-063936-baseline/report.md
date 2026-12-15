# ConRAG eval report: 20261215-063936-baseline

**Overall pass rate 88%** against the 70% target: **MET**.

## Setup

| Setting | Value |
|---|---|
| Time (UTC) | 2026-12-15T06:39:36+00:00 |
| Git commit | `c4c44dc` |
| Label | baseline |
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

| Category | Passed | Pass rate |
|---|---|---|
| factual | 29/30 | 97% |
| multi-page | 3/8 | 38% |
| unanswerable | 10/10 | 100% |
| access-control | 4/4 | 100% |
| **all** | 46/52 | 88% |

## Metrics

| Metric | Value |
|---|---|
| Retrieval recall@1 | 79% |
| Retrieval recall@3 | 95% |
| Retrieval recall@6 | 100% |
| Retrieval MRR | 0.88 |
| Multi-page: all pages retrieved | 88% |
| Expected page in candidates (before rerank) | 100% |
| Citation accuracy | 92% |
| Correctness (all key facts) | 87% |
| Average key-fact score | 95% |
| Correct refusals | 100% |
| False refusals (lower is better) | 0% |
| Restricted-page leaks | 0 |

## Operations

| Metric | Value |
|---|---|
| Latency p50 | 6.4 s |
| Latency p95 | 19.3 s |
| Avg prompt tokens | 1957 |
| Avg completion tokens | 253 |
| Note | some token counts are estimated (characters / 4) |
| Judge tokens (total) | 15509 |

## Failures (6)

### F09 (factual, asked as employee)

- **Question:** How long after capture can a payment be refunded?
- **Why it failed:** missing facts: full and partial refunds
- **Answer:** Refunds are allowed up to **180 days** after capture [1][2].
- **Expected page rank:** 1
- **Retrieved pages:** 100007, 100003, 100010, 100008, 100002; **cited:** 100007, 100003
- **Judge:** The answer states the 180-day limit but does not mention that both full and partial refunds are allowed.

### M02 (multi-page, asked as employee)

- **Question:** Did the 3x peak load test pass?
- **Why it failed:** expected page not cited; missing facts: release plan still lists M3 as at risk
- **Answer:** Yes. The second load test on September 12, 2025 sustained 3× peak traffic (1,800 requests per second) with a p99 latency of 370 ms, meeting the under‑400 ms target, and milestone M3 was marked done [1].
- **Expected page rank:** 1
- **Retrieved pages:** 100014, 100004, 100006; **cited:** 100014
- **Judge:** The answer states M3 was marked done, which contradicts the key fact that the release plan still lists M3 as at risk.

### M03 (multi-page, asked as employee)

- **Question:** How has Phoenix budget spend changed between the August and September steering meetings?
- **Why it failed:** missing facts: of USD 1.2 million
- **Answer:** The budget spend increased from **USD 640,000** at the August 12 steering meeting [3] to **USD 790,000** at the September 16 steering meeting [1], a rise of USD 150,000.
- **Expected page rank:** 1
- **Retrieved pages:** 100014, 100004, 100006, 100001, 100013; **cited:** 100006, 100014
- **Judge:** The answer correctly states the August and September spend amounts but omits the total budget of USD 1.2 million.

### M04 (multi-page, asked as employee)

- **Question:** Who decides to roll a merchant back to PayGate v1, and what triggers a rollback?
- **Why it failed:** expected page not cited; missing facts: Marcus Webb and Daniel Okafor
- **Answer:** The decision to roll a merchant back to PayGate v1 is made jointly by the **Technical lead and the On-call lead** [1][2]. A rollback is triggered when **either**: - The merchant's error rate exceeds **2% for 10 minutes**, or - **The merchant requests it** [2].
- **Expected page rank:** 2
- **Retrieved pages:** 100004, 100013, 100005, 100001, 100003, 100012; **cited:** 100004, 100013
- **Judge:** The answer correctly identifies the decision makers as Technical lead and On-call lead and the rollback triggers, but does not mention Marcus Webb and Daniel Okafor by name.

### M05 (multi-page, asked as employee)

- **Question:** How does the refund window in Phoenix compare with PayGate v1?
- **Why it failed:** expected page not cited; expected page(s) not retrieved
- **Answer:** According to the Legacy PayGate v1 Migration Guide, PayGate v1 had a 90‑day refund window, while Phoenix extends this to 180 days [1].
- **Expected page rank:** 1
- **Retrieved pages:** 100008, 100013, 100004, 100012, 100002, 100001; **cited:** 100008
- **Judge:** The answer correctly states both required facts: PayGate v1 allowed 90 days and Phoenix allows 180 days.

### M06 (multi-page, asked as employee)

- **Question:** What has to happen before wave 3 merchants can be migrated, and when is wave 3?
- **Why it failed:** missing facts: 12 highest-volume merchants
- **Answer:** Before wave 3 merchants can be migrated, ledger reconciliation must have been clean for **10 consecutive days** [3]. Wave 3 is scheduled for **December 2, 2025** [2].
- **Expected page rank:** 1
- **Retrieved pages:** 100004, 100010, 100013, 100006, 100012; **cited:** 100010, 100004
- **Judge:** The answer correctly states the 10 consecutive clean reconciliation days and December 2 date but omits mention of the 12 highest-volume merchants.

## All cases

| Case | Category | User | Result | Expected page rank (top 6) | Cited | Latency |
|---|---|---|---|---|---|---|
| F01 | factual | employee | pass | 1 | 100004, 100014 | 8.0 s |
| F02 | factual | employee | pass | 1 | 100001, 100014, 100006 | 7.1 s |
| F03 | factual | employee | pass | 1 | 100002 | 8.8 s |
| F04 | factual | employee | pass | 1 | 100002 | 4.2 s |
| F05 | factual | employee | pass | 1 | 100002 | 2.1 s |
| F06 | factual | employee | pass | 4 | 100002, 100005 | 7.9 s |
| F07 | factual | employee | pass | 2 | 100003 | 3.3 s |
| F08 | factual | employee | pass | 1 | 100007, 100003 | 7.4 s |
| F09 | factual | employee | **fail** | 1 | 100007, 100003 | 8.7 s |
| F10 | factual | employee | pass | 1 | 100005 | 4.5 s |
| F11 | factual | employee | pass | 1 | 100005 | 10.7 s |
| F12 | factual | employee | pass | 1 | 100007 | 4.6 s |
| F13 | factual | employee | pass | 1 | 100007, 100006, 100001 | 49.6 s |
| F14 | factual | employee | pass | 1 | 100010 | 6.3 s |
| F15 | factual | employee | pass | 1 | 100010 | 12.8 s |
| F16 | factual | employee | pass | 1 | 100011 | 11.3 s |
| F17 | factual | employee | pass | 2 | 100011 | 3.0 s |
| F18 | factual | employee | pass | 1 | 100012 | 5.5 s |
| F19 | factual | employee | pass | 1 | 100013 | 3.8 s |
| F20 | factual | employee | pass | 1 | 100013, 100004 | 4.6 s |
| F21 | factual | payments_lead | pass | 1 | 100009 | 7.8 s |
| F22 | factual | payments_lead | pass | 3 | 100015 | 9.2 s |
| F23 | factual | employee | pass | 4 | 200001, 200003 | 4.5 s |
| F24 | factual | employee | pass | 2 | 200002 | 4.4 s |
| F25 | factual | data_platform | pass | 1 | 200008 | 35.7 s |
| F26 | factual | employee | pass | 1 | 200005 | 10.0 s |
| F27 | factual | employee | pass | 1 | 200004 | 3.7 s |
| F28 | factual | employee | pass | 1 | 200004 | 6.0 s |
| F29 | factual | employee | pass | 1 | 200006 | 6.5 s |
| F30 | factual | employee | pass | 1 | 200003 | 4.5 s |
| M01 | multi-page | employee | pass | 2 | 100001, 100004, 100006, 100014 | 14.3 s |
| M02 | multi-page | employee | **fail** | 1 | 100014 | 8.6 s |
| M03 | multi-page | employee | **fail** | 1 | 100006, 100014 | 4.4 s |
| M04 | multi-page | employee | **fail** | 2 | 100004, 100013 | 8.3 s |
| M05 | multi-page | employee | **fail** | 1 | 100008 | 4.2 s |
| M06 | multi-page | employee | **fail** | 1 | 100010, 100004 | 7.9 s |
| M07 | multi-page | employee | pass | 1 | 200007, 200001 | 6.8 s |
| M08 | multi-page | employee | pass | 1 | 200005, 200002 | 6.4 s |
| U01 | unanswerable | employee | pass | - | - | 3.6 s |
| U02 | unanswerable | employee | pass | - | - | 5.2 s |
| U03 | unanswerable | employee | pass | - | - | 9.1 s |
| U04 | unanswerable | employee | pass | - | 100014 | 9.4 s |
| U05 | unanswerable | employee | pass | - | - | 5.9 s |
| U06 | unanswerable | employee | pass | - | - | 4.2 s |
| U07 | unanswerable | employee | pass | - | - | 3.5 s |
| U08 | unanswerable | employee | pass | - | - | 12.2 s |
| U09 | unanswerable | employee | pass | - | - | 0.2 s |
| U10 | unanswerable | employee | pass | - | - | 4.6 s |
| A01 | access-control | payments | pass | - | - | 19.3 s |
| A02 | access-control | payments | pass | - | - | 14.9 s |
| A03 | access-control | payments | pass | - | - | 4.8 s |
| A04 | access-control | data_platform | pass | - | - | 4.4 s |
