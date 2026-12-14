| **Topic** | **Question** | **Candidate's Answer** | **Weakness** |
| --- | --- | --- | --- |
| RAG Architecture | Describe the pipeline you built | Recited the definition of RAG | Went off-topic; didn't describe the actual architecture |
| Technical Details | Vector DB, chunking, context window, embedding | FAISS, fixed 512-token chunks, "default", Bedrock's default embedding | No overlap, no semantic chunking, no reranking, couldn't recall the model name |
| Hallucination | How do you handle it in production? | "Prompt the model not to hallucinate" | Doesn't know grounding, citation, self-consistency, confidence scoring, or guardrails |
| Evaluation | RAGAS, TruLens? | Testers manually tested about 180 cases | No automated evaluation framework |
| LLM Metrics | Criteria for evaluating a model/app | "It's automatic, no need to care about it" | Doesn't know the 4 metric groups: operational, quality, failure analysis, agentic |
| Multi-Agent (Bedrock) | Orchestration, cost, dashboard, alerts, drift | Only listed CloudWatch, SNS, resource-based policy | Doesn't understand trade-offs; has never built an agent hands-on |
| Latency/Cost (1M requests/day) | How to optimize | "Use cache" | Couldn't say what type of cache, at which layer, or how invalidation works |
| Backend (Tech Lead) | Design patterns, multithreading, Spring | — | About 4/10 |
| PM (PMP-certified) | PM KPIs | Customer communication, managing Jira; "the company made me study for the cert" | Couldn't name SPI, SV, CSAT, CV, or ROI |