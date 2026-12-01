# Roadmap 12 tuần (Agile & Scrum) – Chatbot RAG hỏi đáp tài liệu tiếng Việt cho sinh viên CTUT

> [!NOTE]
> Roadmap này tổ chức toàn bộ 17 Task kỹ thuật trong [kế hoạch triển khai](docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md) theo khung **Solo Scrum / Agile (6 Sprints × 2 tuần)**, gắn chặt với cấu hình máy thật của bạn (**Windows, Python 3.12.7, 16 GB RAM, không GPU rời**) và mục tiêu đưa sản phẩm chạy thật vào CV/Portfolio. Mọi số liệu hiệu năng, tên model và ngưỡng chưa đo thực tế đều đánh dấu *(gợi ý cần kiểm chứng)*.

---

## 1. Tổng quan & Khung Solo Scrum / Agile

### 1.1 Mục tiêu & Nguyên tắc Agile
- **Mục tiêu cốt lõi:** Xây dựng chatbot RAG tiếng Việt cho sinh viên CTUT từ tài liệu công khai (có trích dẫn Chương/Điều/trang), kèm công cụ tính GPA/học bổng tất định, chạy online cuối tuần 12, và có báo cáo đối sánh thực nghiệm giữa Gemini API với Ollama local.
- **Tài liệu nguồn chân lý (Single Source of Truth):**
  - Thiết kế kỹ thuật: `docs/superpowers/specs/2026-12-01-rag-ctut-design.md`
  - Đặc tả Task & TDD: `docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md`
- **4 giá trị Agile áp dụng cho dự án 1 người:**
  1. **Tăng trưởng theo lát cắt (Vertical Slicing):** Hết Sprint 3 đã có hệ thống hỏi đáp + bộ đo baseline chạy thật, không chờ tuần 10 mới ghép lại.
  2. **Kiểm định thực nghiệm (Empirical Process Control):** Mọi cải tiến retrieval/prompt đều phải đo bằng số trên tập `dev` trước khi giữ lại; giữ kín tập `test` hoàn toàn tới Sprint 6.
  3. **Kiến trúc tối giản (YAGNI) & Pipeline mỏng:** Tự viết phần điều phối pipeline để hiểu sâu và dễ giải thích khi phỏng vấn CV.
  4. **Thích ứng phạm vi (Scope Buffer):** Cố định thời hạn 12 tuần và chất lượng cốt lõi; kích hoạt cắt giảm theo quy tắc định lượng ở mục 5.1 nếu tốc độ thực tế bị hụt.

### 1.2 Môi trường & Tech Stack đã xác minh
| Thành phần | Lựa chọn thực tế | Ghi chú tương thích & RAM (16 GB, CPU-only) |
|---|---|---|
| Ngôn ngữ & Runtime | **Python 3.12 (3.12.7)** + `uv` | `pip` cài `uv` ở Sprint 1; `requires-python = ">=3.12,<3.13"` |
| Backend & API | FastAPI + Pydantic v2 + `uvicorn --workers 1` | Một worker do `SessionStore` lưu trong bộ nhớ |
| Parse & OCR | PyMuPDF, `python-docx`, BeautifulSoup, PaddleOCR / Tesseract (`vie`) | Hỗ trợ Python 3.12 Windows; OCR fallback có test giả |
| Tiếng Việt & BM25 | `underthesea` + `rank_bm25` | `underthesea` hỗ trợ native Python 3.12; index thêm bản không dấu |
| Embedding & Reranker | `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` *(gợi ý cần kiểm chứng)* | Có disk cache theo `sha256` để chạy ablation nhanh trên CPU |
| Vector DB | Qdrant | **Dev:** `QdrantClient(path="data/index/qdrant")` (tránh tốn ~2–4 GB RAM Docker/WSL2 *(gợi ý cần kiểm chứng)*; trên Windows chỉ 1 tiến trình giữ khóa file → tắt `uvicorn` trước khi index/eval). **Deploy:** Docker container |
| LLM API (chính) | Gemini API (model flash, *tên cụ thể kiểm chứng lúc triển khai*) | Dùng qua `LLMClient`, có rate-limit & cache khi chạy eval |
| LLM Local (đối sánh) | Ollama (`qwen2.5:7b-instruct` hoặc `3b` — *gợi ý cần kiểm chứng*) | Chạy tách tiến trình với embedder/reranker; đo tok/s ở Sprint 3 để chốt 7B/3B |
| Frontend & E2E | Next.js (TypeScript, Node v24.19) + Playwright | 2 đường tính điểm: `/tools/*` (không qua LLM) và chat function calling |
| CI/CD & Quản lý | GitHub Actions (`ruff`, `pytest`, eval giả) + GitHub Projects | Đóng gói `Dockerfile` (`python:3.12-slim`) ở Sprint 6 |

### 1.3 Vai trò trong Solo Scrum ("3 Chiếc mũ")
Vì bạn làm 1 mình (~10–15 giờ/tuần, tức **20–30 giờ/Sprint**), tách rõ 3 góc nhìn khi ra quyết định ở các mốc chuyển pha:
- **Mũ Product Owner (PO):** Quản lý thứ tự `Product Backlog`, giữ chặt phạm vi tài liệu công khai, đảm bảo mọi quy tắc `rules/*.yaml` truy xuất được về `data/raw/` (cấm suy đoán), bảo vệ tính trung thực quyền riêng tư, và kích hoạt cắt giảm MoSCoW khi SP hụt ngưỡng.
- **Mũ Developer:** Thực hiện TDD (`test đỏ → code tối thiểu → test xanh → commit`), giữ `ruff check .` sạch, chạy benchmark & viết báo cáo thí nghiệm.
- **Mũ Scrum Master (SM):** Bảo vệ giới hạn công việc đang làm (**WIP ≤ 2**), phát hiện sớm nghẽn cổ chai (thiếu tài liệu CTUT, CPU chậm, khóa file Windows, tràn RAM 16 GB), điều hành buổi Sprint Review & Retro cuối mỗi 2 tuần.
- **Stakeholders:** Sinh viên CTUT (thử nghiệm & phản hồi ở Sprint 6) và Nhà tuyển dụng (đánh giá qua sản phẩm live, README, bảng thí nghiệm, video demo).

### 1.4 Nhịp độ Sprint & Velocity
- **Tổng thời gian:** 12 tuần = **6 Sprints**, mỗi Sprint **2 tuần** (10–15 giờ/tuần).
- **Quy ước Story Points (SP):** Theo dãy Fibonacci (`1, 2, 3, 5, 8`), quy đổi tương đối độ phức tạp + thời gian kiểm chứng (`1 SP ≈ 1.5–2 giờ` — *ước lượng gợi ý cần kiểm chứng sau Sprint 1*).
- **Tổng khối lượng quy hoạch:** **89 SP** (trung bình **13–16 SP/Sprint**).

---

## 2. Nghi thức Scrum, Bảng Kanban & Chuẩn Chất lượng

### 2.1 Năm nghi thức Solo Scrum (tổng ~1.5 giờ / Sprint 2 tuần)
| Nghi thức | Thời điểm | Thời lượng | Đầu ra cụ thể |
|---|---|---|---|
| **Sprint Planning** | Đầu Tuần lẻ (Thứ 2) | 30 phút | Chọn PBI từ Product Backlog vào Sprint Backlog; chốt Sprint Goal; cắt scope nếu Sprint trước `< 80%` SP |
| **Daily / Session Check-in** | Đầu mỗi buổi ngồi code | 5 phút | Tự trả lời 3 câu: Hôm qua xong gì? Hôm nay làm Task/Step nào? Có kẹt dữ liệu/RAM/khóa file không? |
| **Backlog Refinement** | Cuối Tuần lẻ | 20 phút | Kiểm tra tài liệu còn thiếu, tách nhỏ PBI cho tuần chẵn, cập nhật nhãn `gold_refs` trên tập `dev` |
| **Sprint Review & Demo** | Cuối Tuần chẵn | 30 phút | Chạy demo thật sản phẩm tăng trưởng của Sprint + rà bảng số liệu `dev` + đếm SP hoàn thành |
| **Sprint Retrospective** | Ngay sau Review | 15 phút | Ghi 3 dòng: Điều làm tốt / Điểm nghẽn (RAM, tốc độ, dữ liệu) / 1 thay đổi cho Sprint sau |

### 2.2 Bảng Kanban trên GitHub Projects
```text
[Product Backlog] ──► [Sprint Backlog] ──► [In Progress (WIP ≤ 2)] ──► [Eval / Verification] ──► [Done]
```
- **Giới hạn WIP ≤ 2:** Tại một thời điểm chỉ tối đa 2 PBI được phép ở cột `In Progress` (ví dụ: không nhảy sang viết Web UI khi API & Guardrails chưa xong kiểm thử).

### 2.3 Definition of Ready (DoR) & Definition of Done (DoD)
- **Definition of Ready (trước khi kéo PBI vào Sprint):**
  - PBI đã ánh xạ rõ vào `Task N` với file tạo/sửa, chữ ký hàm (Interfaces) và danh sách unit test dự kiến.
  - Tài liệu/quy chế đầu vào (nếu PBI đụng dữ liệu hoặc công thức CTUT) đã có sẵn trong `data/raw/`, hoặc đã xác nhận ghi `"chưa có trong tài liệu"`.
- **Definition of Done (trước khi kéo PBI sang `Done`):**
  1. `pytest -q` chạy offline **100% xanh** (không gọi mạng, không tải model lớn, dùng embedder/LLM giả và Qdrant `:memory:`).
  2. `ruff check .` không có lỗi lint/format.
  3. Mọi thay đổi pipeline retrieval/generation có báo cáo eval trên tập `dev` ghi kèm **git SHA** và tham số cấu hình (`docs/report.md` hoặc `eval/reports/`).
  4. **Bảo mật, Riêng tư & Trung thực:** 0% dữ liệu điểm/tín chỉ sinh viên lọt vào log, file, DB hay payload `input` của lỗi 422; mọi quy tắc trong `rules/*.yaml` truy xuất được về `data/raw/` hoặc đánh dấu `"chưa có trong tài liệu"`; tập `test` tuyệt đối không bị chạy trước Sprint 6.
  5. Mỗi PBI/Task làm trên một nhánh riêng (`feat/pbi-XX-...`), commit sạch theo từng Task (không commit `.env`, `data/raw`, `data/processed`, `data/index`) và mở Pull Request vào `main` theo mẫu `.github/pull_request_template.md`.

---

## 3. Epics & Product Backlog (Ánh xạ 1–1 với Kế hoạch Triển khai)

### 3.1 Lộ trình 6 Sprint & Cổng kiểm định
```mermaid
flowchart LR
    S1["Sprint 1 (T1-T2): Nền tảng & Kho tài liệu"] --> S2["Sprint 2 (T3-T4): Parse, OCR & Index Vector"]
    S2 --> S3["Sprint 3 (T5-T6): RAG MVP & Eval Baseline"]
    S3 --> GATE{"Pivot Gate cuối S3: Recall@5 dev >= 60%?"}
    GATE -- "Đạt" --> S4["Sprint 4 (T7-T8): Hybrid, Rerank, Đa lượt & GPA"]
    GATE -- "Chưa đạt (Adapt)" --> FIX["Hoãn GPA/Học bổng, dồn T7-T8 sửa Retrieval"]
    S4 --> S5["Sprint 5 (T9-T10): Học bổng, Guardrails & Web UI"]
    S5 --> S6["Sprint 6 (T11-T12): Gemini vs Ollama, Beta & Release"]
```

### 3.2 Danh mục 6 Epics
| Epic | Tên Epic | Sprint chính | Giá trị mang lại cho người dùng / Portfolio |
|---|---|---|---|
| **E1** | Data Acquisition, Ingestion & Vector Indexing | Sprint 1–2 | Kho tài liệu CTUT sạch đủ nhóm chính, có metadata hiệu lực/khóa, truy xuất vector bền vững trên đĩa |
| **E2** | Core RAG Pipeline & Dual-LLM Abstraction | Sprint 3 | Chatbot MVP trả lời có trích dẫn chuẩn `[n]` và hỗ trợ đổi Gemini ↔ Ollama linh hoạt |
| **E3** | Evaluation Harness & Hybrid/Rerank Optimization | Sprint 3–4 | Hệ thống đo 3 giai đoạn tách biệt tiến trình (chống tràn RAM & không rò `test`), nâng Recall@5 trên `dev` |
| **E4** | Multi-turn Context & Deterministic Academic Tools | Sprint 4–5 | Hiểu hội thoại nhiều lượt + tính GPA/học bổng dựa trên quy chế đối chiếu thật trong `data/raw/` |
| **E5** | Guardrails, Privacy Compliance & Web Experience | Sprint 5 | Chống prompt injection, tách bạch quyền riêng tư `/tools/*` vs chat, lọc payload 422, UI Next.js mượt |
| **E6** | Local Benchmark, Cloud Deployment & Beta v1.0 | Sprint 6 | Báo cáo đối sánh Gemini vs Ollama CPU, deploy online, thử nghiệm ≥ 20 SV & video demo |

### 3.3 Product Backlog chi tiết (`PBI-01` → `PBI-17`)
| PBI | Epic | User Story / Technical Enabler (Tóm tắt giá trị) | Task | SP | MoSCoW | Sprint |
|---|---|---|---|---|---|---|
| **PBI-01** | E1 | Là Dev, tôi cần khung repo Python 3.12 (`uv`), schema `Document/Chunk`, `Settings` & PRD để phát triển chuẩn ngay từ đầu | Task 1 | 5 | Must | Sprint 1 |
| **PBI-02** | E1 | Là PO, tôi cần ≥ 40 tài liệu CTUT công khai (đủ 4 nhóm chính) kèm `manifest.csv` kiểm tự động & 50 câu hỏi thật | Task 2 | 8 | Must | Sprint 1 |
| **PBI-03** | E1 | Là Dev, tôi cần bộ parser PDF/DOCX/HTML giữ bảng Markdown, làm sạch NFC và OCR fallback có test để trích văn bản sạch | Task 3 | 5 | Must | Sprint 2 |
| **PBI-04** | E1 | Là Dev, tôi cần chunker tách đúng ranh giới `Chương/Điều/Khoản` và lặp tiêu đề bảng dài để không mất ngữ cảnh quy chế | Task 4 | 3 | Must | Sprint 2 |
| **PBI-05** | E1 | Là Dev, tôi cần `Embedder` có cache đĩa & `VectorStore` hỗ trợ lưu cục bộ `data/index/qdrant` (lọc `effective`/`cohort`) | Task 5 | 5 | Must | Sprint 2 |
| **PBI-06** | E2 | Là Dev, tôi cần `LLMClient` trừu tượng hóa Gemini & Ollama và đo tốc độ CPU thật để chọn bản 7B hay 3B | Task 6 | 3 | Must | Sprint 3 |
| **PBI-07** | E2 | Là SV, tôi muốn hỏi quy chế qua API `POST /chat` và nhận câu trả lời có trích dẫn nguồn, từ chối khi dưới ngưỡng | Task 7 | 5 | Must | Sprint 3 |
| **PBI-08** | E3 | Là Researcher, tôi cần gold set ≥ 150 câu (`gold_refs` ổn định, `questions_seed.txt` khóa ở `dev`, tách `test`), cache & eval 3 giai đoạn | Task 8 | 8 | Must | Sprint 3 |
| **PBI-09** | E3 | Là SV, tôi muốn câu hỏi không dấu hay từ khóa chính xác vẫn tìm đúng quy chế nhờ Hybrid RRF + Reranker & ablation trên `dev` | Task 9 | 8 | Must | Sprint 4 |
| **PBI-10** | E4 | Là SV, tôi muốn hỏi nối tiếp ("còn học phí thì sao?") và dùng viết tắt có nguồn (`rules/abbreviations.yaml`) trong phiên | Task 10 | 3 | Must / Should* | Sprint 4 |
| **PBI-11** | E4 | Là SV, tôi muốn tính GPA theo `rules/grading.yaml` truy nguồn `data/raw/` (mục thiếu ghi `"chưa có trong tài liệu"`, `RuleNotVerifiedError`) | Task 11 | 5 | Must (Gate S3) | Sprint 4 |
| **PBI-12** | E4 | Là SV, tôi muốn kiểm tra học bổng theo tài liệu CTUT (hoặc báo chưa có tài liệu) qua chat & endpoint `/tools/*` không qua LLM | Task 12 | 5 | Must / Could* | Sprint 5 |
| **PBI-13** | E5 | Là SV/PO, tôi cần bot từ chối tra điểm cá nhân, chống prompt injection và 0% log/lỗi 422 chứa điểm nhập vào | Task 13 | 5 | Must | Sprint 5 |
| **PBI-14** | E5 | Là SV, tôi cần giao diện web Next.js responsive (streaming, xem đoạn gốc, form tính điểm riêng tư, thông báo rõ ràng) | Task 14 | 5 | Must / Could* | Sprint 5 |
| **PBI-15** | E6 | Là Researcher, tôi cần bảng so sánh khách quan Gemini vs Ollama (chấm chéo bằng judge khác model sinh) | Task 15 | 3 | Should | Sprint 6 |
| **PBI-16** | E6 | Là PO, tôi cần đóng gói Docker (`--workers 1`), CI GitHub, endpoint `/stats`, deploy online và chạy Beta ≥ 20 SV | Task 16 | 8 | Must | Sprint 6 |
| **PBI-17** | E6 | Là Ứng viên CV, tôi cần sửa lỗi từ Beta, chốt eval một lần duy nhất trên tập `test`, hoàn thiện README, báo cáo & video demo | Task 17 | 5 | Must | Sprint 6 |

*\*Lưu ý MoSCoW: phần cốt lõi là Must; các phần phụ trợ như từ điển viết tắt, `check_scholarship`, modal đoạn gốc hoặc `/stats` là Should/Could theo mục 5.1.*

---

## 4. Kế hoạch Chi tiết từng Sprint (Tuần 1–12)

### Sprint 1 – Khởi tạo nền tảng & Kho dữ liệu chuẩn CTUT (Tuần 1–2)
- **Sprint Goal:** Hoàn thành khung dự án Python 3.12.7 chạy test tự động sạch sẽ và thu thập đủ ≥ 40 tài liệu công khai CTUT phủ đủ các nhóm học vụ chính thức.
- **Cam kết:** 13 SP (`PBI-01`, `PBI-02`) | **Ánh xạ:** Task 1–2.
- **Tuần 1 (`PBI-01` / Task 1 – 5 SP):**
  - Cài `uv` (`python -m pip install uv`), khởi tạo Git + `pyproject.toml` (`requires-python = ">=3.12,<3.13"`, `ruff`, `pytest`), `uv.lock`, `.gitignore`.
  - Viết PRD 1–2 trang (`docs/prd.md`), `data/README.md`, `Settings`, schema `Document`/`Chunk` và `load_manifest` theo TDD.
- **Tuần 2 (`PBI-02` / Task 2 – 8 SP):**
  - Implement `validate_manifest.py` (kiểm file tồn tại, số lượng ≥ 40, đủ 4 nhóm bắt buộc `quy_che_dao_tao`, `hoc_phi`, `thu_tuc_hoc_vu`, `ctdt`, `effective=true` phải có `issued_date`, `cohort_from <= cohort_to`).
  - Thu thập tay ≥ 40 tài liệu công khai của CTUT vào `data/raw/`, điền `data/manifest.csv`. Nếu chưa có tài liệu công khai cho nhóm `hoc_bong`, ghi rõ ngay vào `docs/report.md` để Sprint 5 đánh dấu `"chưa có trong tài liệu"`.
  - Thu thập 50 câu hỏi thật từ sinh viên/fanpage vào `eval/questions_seed.txt`.
- **Potentially Shippable Increment:** Công cụ CLI kiểm tra dữ liệu đầu vào + kho tri thức thô ≥ 40 văn bản CTUT có nguồn gốc hợp lệ.
- **Sprint Review & Retro:** Chạy `pytest -q`, `ruff check .` và `python scripts/validate_manifest.py` exit 0. Rà xem tỷ lệ PDF scan có nhiều không để chuẩn bị OCR cho Sprint 2, và kiểm tra ngưỡng `< 80%` SP (`< 10 SP`) cho kế hoạch Sprint 2.

---

### Sprint 2 – Pipeline Ingestion, OCR & Chỉ mục Vector bền vững (Tuần 3–4)
- **Sprint Goal:** Chuyển toàn bộ tài liệu thô thành văn bản sạch có cấu trúc `Chương/Điều/Khoản` và dựng được Vector Index bền vững trên đĩa không cần Docker.
- **Cam kết:** 13 SP (`PBI-03`, `PBI-04`, `PBI-05`) | **Ánh xạ:** Task 3–5.
- **Tuần 3 (`PBI-03` / Task 3 – 5 SP):**
  - Xây parser PDF (PyMuPDF), DOCX (`python-docx`), HTML (BeautifulSoup), chuyển bảng học phí/CTĐT thành Markdown table.
  - Tích hợp `normalize_text` (Unicode NFC, nối từ ngắt dòng), `strip_headers_footers`, và `ocr.py` (adapter mỏng chạy CPU với unit test dùng engine giả).
  - Chạy parse toàn bộ corpus sang `data/processed/*.jsonl`; đọc kiểm tra thủ công 10% mẫu (ưu tiên bản scan & bảng).
- **Tuần 4 (`PBI-04`, `PBI-05` / Task 4–5 – 8 SP):**
  - Viết chunker nhận diện `Chương/Điều/Khoản`, kèm dòng ngữ cảnh đầu chunk và lặp header cho bảng dài.
  - Viết `Embedder` có disk cache (`sha256`) và `VectorStore` hỗ trợ `:memory:`, `path="data/index/qdrant"` (tiết kiệm ~2–4 GB RAM *(gợi ý cần kiểm chứng)*) hoặc HTTP URL; thêm `restore_index`.
  - **Tắt `uvicorn` và `ollama` trước khi chạy** `scripts/build_index.py` (tránh khóa file Qdrant trên Windows và trống RAM), đo thời gian CPU, so sánh 2 model (`bge-m3` vs `multilingual-e5-large` — *gợi ý cần kiểm chứng*) trên 30 câu từ `questions_seed.txt` (cố định thuộc `dev` ở Sprint 3).
- **Potentially Shippable Increment:** Kho vector CTUT hoàn chỉnh lưu trên `data/index/`, truy vấn trả về top-k chunk lọc đúng hiệu lực và khóa học.
- **Sprint Review & Retro:** Kiểm tra chất lượng parse bảng/OCR và tốc độ embed CPU; chốt `Settings.embed_model`.

---

### Sprint 3 – RAG End-to-End & Hệ thống Đánh giá Baseline (Tuần 5–6)
- **Sprint Goal:** Hoàn thành chatbot MVP (API `POST /chat` trả lời có trích dẫn) và đo được điểm chuẩn Baseline minh bạch trên tập `dev` làm cơ sở quyết định kiến trúc.
- **Cam kết:** 16 SP (`PBI-06`, `PBI-07`, `PBI-08`) | **Ánh xạ:** Task 6–8.
- **Tuần 5 (`PBI-06`, `PBI-07` / Task 6–7 – 8 SP):**
  - Xây `LLMClient` thống nhất cho `Gemini` (API chính) và `Ollama` (local). Cài Ollama trên Windows (`winget install Ollama.Ollama`), kéo `qwen2.5:7b-instruct` *(gợi ý cần kiểm chứng)* và đo RAM + token/giây với prompt ~2000 token: **nếu < 3 tok/s *(ngưỡng gợi ý cần kiểm chứng)* hoặc thiếu RAM thì chốt fallback sang `qwen2.5:3b-instruct`**.
  - Xây `RagPipeline` (dense retriever, kiểm tra ngưỡng từ chối, trích dẫn `[n]`, lỗi 503 tiếng Việt) và FastAPI (`POST /chat`, `GET /health`); chạy thử 20 câu từ `questions_seed.txt` qua `curl`, **tắt `uvicorn` sau khi kiểm tra** để mở khóa file Qdrant.
- **Tuần 6 (`PBI-08` / Task 8 – 8 SP):**
  - Hoàn thiện `eval/goldset.jsonl` ≥ 150 câu dùng `gold_refs` (≥ 40% câu hỏi thật, ≥ 20% `out_of_scope`, ≥ 15 `calc`, ≥ 15 `multi_turn`, ≥ 10 câu không dấu). Toàn bộ câu từ `questions_seed.txt` đã chạm ở Sprint 2–3 **bắt buộc gán `split: "dev"`**; `split: "test"` (~30%) chỉ lấy từ câu mới hoàn toàn.
  - Implement `metrics.py` (`--stage retrieve` xuất ngay `Recall@5`, `MRR` từ `contexts.jsonl`), `judge.py` (chấm chéo model khác nhau), `CachingLLM` (rate-limit) và `run_eval.py` 3 giai đoạn chạy tách tiến trình để tránh tràn 16 GB RAM.
  - Chạy baseline trên tập `dev` (`--stage retrieve` [đã tắt `ollama`/`uvicorn`] → kết thúc → `--stage generate` → `--stage score`), chấm tay 40 mẫu kiểm `judge_agreement`, phân loại 20 lỗi đầu tiên.
- **Potentially Shippable Increment:** Chatbot RAG MVP chạy cục bộ qua API + Báo cáo Baseline khoa học (`eval/reports/baseline.md`).
- **Sprint Review & PIVOT GATE (Cuối Tuần 6):**
  - Chốt lại bảng KPI mục tiêu thực tế trong Spec dựa trên số đo baseline.
  - **Cổng quyết định Agile:** Nếu `Recall@5 (dev) < 60%` *(ngưỡng gợi ý cần kiểm chứng)* hoặc pipeline còn lỗi chặn → **kích hoạt thích ứng: tạm hoãn `PBI-11`, `PBI-12` (GPA/Học bổng)**, dành trọn Sprint 4 sửa chất lượng dữ liệu/OCR/retrieval trước.

---

### Sprint 4 – Truy xuất Hybrid/Rerank, Đa lượt & Động cơ Tính GPA (Tuần 7–8)
- **Sprint Goal:** Nâng độ chính xác truy xuất trên tập `dev` (hỗ trợ cả tiếng Việt không dấu), nhớ ngữ cảnh hội thoại nhiều lượt và hoàn thiện động cơ tính GPA đối chiếu quy chế thật.
- **Cam kết:** 16 SP (`PBI-09`, `PBI-10`, `PBI-11`) | **Ánh xạ:** Task 9–11.
- **Tuần 7 (`PBI-09` / Task 9 – 8 SP):**
  - Xây `Bm25Index` (tách từ `underthesea` + bản không dấu), `rrf_fuse`, `HybridRetriever` và `Reranker` (`bge-reranker-v2-m3` — *gợi ý cần kiểm chứng*).
  - **Đo RAM & độ trễ trên CPU máy dev** khi chạy 30 ứng viên vs 15 ứng viên (nếu rerank > 3s *(ngưỡng gợi ý cần kiểm chứng)*, giảm mặc định `rerank_candidates = 15`).
  - **Ablation tiết kiệm CPU trên tập `dev`:** chạy 6 cấu hình (`max_tokens` ∈ {300, 500, 800} × có/không reranker; nhớ tắt `uvicorn` và `ollama` trước mỗi lần `build_index` + `--stage retrieve`), **chỉ chạy `--stage retrieve`** để so ngay `Recall@5` & `MRR`. Chỉ cấu hình thắng mới chạy tiếp `generate → score` ra `eval/reports/hybrid_rerank.md`, sau đó hiệu chỉnh ngưỡng từ chối `min_score` trên `dev`.
- **Tuần 8 (`PBI-10`, `PBI-11` / Task 10–11 – 8 SP):**
  - Implement `expand_abbreviations` (`rules/abbreviations.yaml` ghi kèm `source_doc_id` hoặc `"chưa có trong tài liệu"`), `rewrite_query` (khi eval `retrieve` cố định dùng `gemini` API để 0 tốn RAM local) và `SessionStore` in-memory cấp `session_id` từ server (TTL 30p, trần 1000 session).
  - Nếu qua Pivot Gate Sprint 3: đối chiếu quy chế CTUT trong `data/raw/` điền `rules/grading.yaml` (bắt buộc ghi `source_doc_id`, `article`, `cohort_applicable`; mục thiếu ghi `"chưa có trong tài liệu"` và `compute_gpa` raise `RuleNotVerifiedError`, không dùng số mặc định suy đoán). Viết unit test bằng fixture giả lập trong `tests/` (kèm ví dụ quy chế nếu tài liệu có).
- **Potentially Shippable Increment:** Động cơ truy xuất Hybrid + Rerank đã hiệu chỉnh, chat nhiều lượt có trí nhớ phiên, và thư viện tính GPA truy nguồn quy chế CTUT.
- **Sprint Review & Retro:** So sánh bảng số liệu trước/sau trên tập `dev` (Baseline vs Hybrid+Rerank); kiểm tra 100% test tính GPA và kiểm tra trigger `< 80%` SP (`< 12 SP`).

---

### Sprint 5 – Học bổng, Guardrails Riêng tư & Giao diện Web (Tuần 9–10)
- **Sprint Goal:** Đưa công cụ tính toán vào chatbot (cả 2 đường chat & biểu mẫu không qua LLM), khóa chặt an toàn/riêng tư và hoàn thiện giao diện Web responsive.
- **Cam kết:** 15 SP (`PBI-12`, `PBI-13`, `PBI-14`) | **Ánh xạ:** Task 12–14.
- **Tuần 9 (`PBI-12`, `PBI-13` / Task 12–13 – 10 SP):**
  - Điền mục học bổng từ tài liệu CTUT trong `data/raw/` vào `rules/grading.yaml` (nếu chưa có công khai → `"chưa có trong tài liệu"` + `RuleNotVerifiedError`, không bịa ngưỡng). Thêm `check_scholarship`, `run_tool`, tool-calling tối đa 3 lượt, và endpoint trực tiếp `POST /tools/gpa`, `POST /tools/scholarship` (**không gọi LLM**). Chạy eval nhóm `calc` trên `dev` cho cả Gemini và Ollama.
  - Xây `guardrails.py` (`classify_intent`, từ chối tra điểm cá nhân, `sanitize_context`), `safe_logging.py` (`redact_for_log`, cấm log `tool_arguments`, custom `RequestValidationError` handler lọc bỏ trường `input` của lỗi 422), rate-limit 20 req/phút/IP.
- **Tuần 10 (`PBI-14` / Task 14 – 5 SP):**
  - Dựng UI Next.js (`ChatWindow`, `SourceList` kèm modal trích dẫn gốc, `CohortSelect`, `CalcForm` gọi thẳng `/tools/*`, nút 👍/👎 + `POST /feedback`).
  - Hiển thị đủ 3 thông báo bắt buộc: (1) cảnh báo "chỉ mang tính tham khảo", (2) biểu mẫu chỉ xử lý trên máy chủ dự án & không lưu, (3) chat có thể gửi tới dịch vụ AI bên thứ ba.
  - Chạy E2E Playwright mock API và kiểm tra responsive trên điện thoại qua mạng LAN.
- **Potentially Shippable Increment:** Ứng dụng Web full-stack hoàn chỉnh chạy cục bộ, an toàn trước prompt injection và tách bạch rõ luồng dữ liệu nhạy cảm.
- **Sprint Review & Retro:** Demo luồng chat streaming + biểu mẫu tính GPA trên điện thoại; rà lại kiểm thử rò rỉ log & lỗi 422.

---

### Sprint 6 – Đối sánh Gemini vs Ollama, Beta & Phát hành v1.0 (Tuần 11–12)
- **Sprint Goal:** Hoàn thành nghiên cứu so sánh Gemini vs Ollama, đưa sản phẩm lên Internet cho ≥ 20 sinh viên dùng thử, chốt số liệu lần đầu & duy nhất trên tập `test`, và đóng gói hồ sơ Portfolio.
- **Cam kết:** 16 SP (`PBI-15`, `PBI-16`, `PBI-17`) | **Ánh xạ:** Task 15–17.
- **Tuần 11 (`PBI-15`, `PBI-16` / Task 15–16 – 11 SP):**
  - **Đối sánh API vs Local:** Chạy `--stage generate` của Ollama trên cùng `contexts.jsonl` tập `dev` (nếu CPU < 3 tok/s *(ngưỡng gợi ý cần kiểm chứng)*, dùng `--limit 60` phân tầng + toàn bộ `calc`, chạy qua đêm có resume), chấm chéo model và xuất `eval/reports/api_vs_local.md`.
  - **Đóng gói & Deploy:** Cài Docker Desktop nếu test container trên máy dev; viết `Dockerfile` (`python:3.12-slim`, `uvicorn --workers 1`), `docker-compose.yml` (`qdrant`, `api`, `web`), `.github/workflows/ci.yml`, `/stats` ẩn danh. Đo RAM thực tế của `bge-m3` + reranker + Qdrant (ước ~5–6 GB *(gợi ý cần kiểm chứng)*) để chọn host phù hợp hoặc giảm `rerank_candidates`.
  - **Closed Beta:** Mở cho ≥ 20 sinh viên CTUT dùng thử 3–5 ngày, thu điểm hài lòng (1–5) và nhập ≥ 10 câu hỏi lỗi thực tế vào `goldset.jsonl` (`split: "beta"`).
- **Tuần 12 (`PBI-17` / Task 17 – 5 SP):**
  - Sửa 3–5 lỗi ưu tiên nhất từ Beta (mỗi lỗi kèm test hồi quy).
  - **Lần đầu và duy nhất chạy đánh giá trên tập `test`** với cấu hình đã đóng băng → `eval/reports/final.md` (kèm split `beta`), đối chiếu trung thực với bảng KPI.
  - Hoàn thiện `README.md` (kiến trúc, hướng dẫn cập nhật tài liệu, giới hạn đã biết: 1 worker/session in-memory/độ phủ khóa học), `docs/report.md` (toàn bộ bảng thí nghiệm), quay video demo 3–5 phút và gắn tag `v1.0.0`.
- **Potentially Shippable Increment (Final Release):** Phiên bản **v1.0.0** chạy live HTTPS, trọn bộ mã nguồn sạch trên GitHub, báo cáo thực nghiệm và video demo cho CV.
- **Final Review & Retro:** Nghiệm thu cuối cùng toàn bộ DoD; chốt danh sách đưa vào Backlog v2.0.

---

## 5. Chiến lược Thích ứng Phạm vi, KPI & Quản trị Rủi ro

### 5.1 Thứ tự cắt giảm Agile (MoSCoW Scope Buffer)
**Quy tắc kích hoạt định lượng:** Cuối Sprint nào có số SP hoàn thành **`< 80%` cam kết** (`< 10 SP` ở Sprint 1–2 hoặc `< 12 SP` ở Sprint 3–5), ngay trong buổi Sprint Planning kế tiếp bắt buộc cắt hạng mục đầu tiên chưa làm từ trên xuống dưới đây:
1. Cắt phần `check_scholarship` ở `PBI-12` (giữ `compute_gpa` + function calling + `/tools/gpa`).
2. Cắt `rules/abbreviations.yaml` ở `PBI-10` (giữ query rewrite + `SessionStore`).
3. Thu gọn `PBI-15` (chỉ so sánh Faithfulness, `tool_call_correct`, Latency trên tập con nhỏ hơn).
4. Thu gọn `PBI-14` (bỏ modal xem đoạn gốc và `CohortSelect`, giữ danh sách nguồn có link).
5. Cắt `/stats` ở `PBI-16` (giữ `/health`).
6. **Không bao giờ cắt:** Hệ thống đánh giá tách `dev`/`test` (`PBI-08`), Guardrails & Riêng tư (`PBI-13`), Deploy online (`PBI-16`). Riêng `PBI-11` (GPA tất định) chỉ hoãn nếu **Pivot Gate cuối Sprint 3** không đạt.

### 5.2 Chỉ số thành công mục tiêu *(gợi ý cần kiểm chứng — chốt lại sau Baseline Sprint 3 trên `dev`)*
| Chỉ số | Mục tiêu tạm *(gợi ý cần kiểm chứng)* | Ghi chú kiểm chứng |
|---|---|---|
| Gold set | ≥ 150 câu (≥ 40% câu thật, ≥ 20% ngoài phạm vi) | Chia `dev` 70% / `test` 30% + `beta`; câu mồi `questions_seed.txt` khóa ở `dev` |
| Recall@5 | ≥ 85% *(gợi ý cần kiểm chứng)* | Đo bằng `gold_refs`, ổn định khi đổi cỡ chunk |
| Faithfulness | ≥ 90% *(gợi ý cần kiểm chứng)* | Judge khác model sinh + chấm tay 40 mẫu kiểm lệch |
| Từ chối đúng câu ngoài phạm vi | ≥ 90% *(gợi ý cần kiểm chứng)* | Gồm câu hỏi đòi tra điểm cá nhân |
| Công cụ tính GPA / Học bổng | 100% unit test khớp ví dụ quy chế (hoặc fixture giả lập nếu chưa có ví dụ) | Chỉ tính mục đã đối chiếu `data/raw/`; mục thiếu raise `RuleNotVerifiedError` |
| Độ trễ trung bình (bản API) | < 6 giây *(gợi ý cần kiểm chứng)* | Đo trên cấu hình deploy thật; local đo riêng |
| Thử nghiệm Beta | ≥ 20 SV, hài lòng ≥ 4/5 *(gợi ý cần kiểm chứng)* | Kèm URL công khai, README, video demo 3–5 phút |

### 5.3 Bảng Quản trị Rủi ro
| Rủi ro | Mức | Sprint phát hiện | Biện pháp giảm thiểu |
|---|---|---|---|
| **Tràn 16 GB RAM hoặc khóa file Qdrant trên Windows** | Cao | Sprint 2–3 | Dùng `QdrantClient(path=...)` thay Docker khi dev; tắt `uvicorn` và `ollama` trước `build_index`/`--stage retrieve`; tách 3 tiến trình CLI; fallback `qwen2.5:3b` nếu cần |
| **Chậm tiến độ do thu thập & OCR tiếng Việt lỗi** | Cao | Sprint 1–2 | Thu thập đủ 4 nhóm bắt buộc từ Tuần 1; đưa OCR vào pipeline có unit test; ưu tiên DOCX/HTML gốc; kiểm tay mẫu scan & bảng |
| **Văn bản hết hiệu lực, sai khóa (`cohort`) hoặc thiếu nguồn `rules/*.yaml`** | Cao | Sprint 1–4 | Metadata `effective` + `cohort_from/to` lọc ngay ở retrieval; mọi dòng `rules/*.yaml` bắt buộc ghi `source_doc_id`, `article`, `cohort_applicable` hoặc `"chưa có trong tài liệu"` |
| **LLM tự tính sai hoặc bịa quy chế** | Cao | Sprint 3–5 | Hàm Python tất định cho mọi phép tính; ngưỡng điểm reranker + `sanitize_context` + bắt buộc trích dẫn `[n]` |
| **Hiểu nhầm quyền riêng tư hoặc lọt PII vào log / lỗi 422** | Trung bình | Sprint 5 | Biểu mẫu `/tools/*` không qua LLM; chat ghi rõ có thể gửi tới Gemini; `redact_for_log` + cấm log `tool_arguments` + lọc bỏ `input` trong lỗi 422 |
| **Host deploy thiếu RAM cho BGE-M3 + Reranker** | Trung bình | Sprint 4–6 | Đo RAM/latency trước ở Sprint 4; tham số hóa `rerank_candidates` (30 → 15) để giảm tải mà vẫn đo lại Recall@5 |

---

## 6. Product Backlog v2.0 (Sau Sprint 6 / Sau Tuần 12)
- Tích hợp tra cứu cá nhân có xác thực OAuth/SSO từ cổng thông tin sinh viên CTUT (nếu được nhà trường cấp phép).
- Kết nối kênh phổ biến với sinh viên: Zalo OA / Messenger / Telegram Bot.
- Tự động crawl & cập nhật thông báo mới hàng ngày từ website trường/phòng Đào tạo.
- Fine-tune embedding hoặc reranker trên tập cặp câu hỏi–điều khoản đặc thù của CTUT.
- Hỗ trợ bảng biểu phức tạp dạng ảnh (Vision/Multimodal) và bảng phân tích khoảng trống tri thức.
