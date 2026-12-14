## **Diễn biến phỏng vấn**

| **Chủ đề** | **Câu hỏi** | **Ứng viên trả lời** | **Điểm yếu** |
| --- | --- | --- | --- |
| **Kiến trúc RAG** | Mô tả pipeline đã xây | Đọc định nghĩa RAG | Trả lời lạc đề, không nói về kiến trúc thực tế |
| **Chi tiết kỹ thuật** | Vector DB, chunking, context window, embedding | FAISS, chia đều 512 token, "mặc định", embedding mặc định của Bedrock | Không overlap, không semantic chunking, không reranking, không nhớ tên model |
| **Hallucination** | Xử lý thế nào trong production | "Prompt bảo model đừng hallucinate" | Không biết grounding, citation, self-consistency, confidence scoring, guardrails |
| **Evaluation** | RAGAS, TruLens? | Tester test tay khoảng 180 case | Không có framework đánh giá tự động |
| **Metrics LLM** | Tiêu chí đánh giá model/app | "Nó tự động, không cần quan tâm" | Không biết 4 nhóm metrics: operational, quality, failure analysis, agentic |
| **Multi-Agent (Bedrock)** | Orchestration, cost, dashboard, alert, drift | Chỉ liệt kê CloudWatch, SNS, resource-based policy | Không hiểu trade-off, chưa từng tự tay build agent |
| **Latency/cost (1M req/ngày)** | Tối ưu thế nào | "Dùng cache" | Không nói được loại cache, tầng nào, invalidation ra sao |
| **Backend (Tech Lead)** | Design pattern, multithread, Spring | — | Khoảng 4/10 |
| **PM (có PMP)** | KPI của PM | Giao tiếp khách, quản lý Jira; "cert cty bắt học thi" | Không kể được SPI, SV, CSAT, CV, ROI |