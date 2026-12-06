# Thiết kế: Chatbot RAG hỏi đáp tài liệu tiếng Việt cho sinh viên CTUT

Trạng thái: **bản nháp, chờ chủ dự án duyệt**. Mục "Quyết định của chủ dự án" là điều bạn đã nói; mục "Quyết định của tôi" là giả định, bạn có thể bác bỏ.

## 1. Mục đích (why)
Dự án để **học, nghiên cứu và đưa vào CV**. Sau 12 tuần cần có **sản phẩm thật** (chạy online, có demo, có số liệu đánh giá) để đưa vào portfolio. Một người làm, khoảng 10–15 giờ/tuần.

Hệ quả: ưu tiên (1) có số liệu đánh giá minh bạch, (2) sản phẩm chạy thật trên URL công khai, (3) mã nguồn sạch, có test, có README tốt. Không ưu tiên số lượng tính năng.

## 2. Mục tiêu / Không mục tiêu / Phản mục tiêu
**Mục tiêu**
- Hỏi đáp tiếng Việt về quy chế, học phí, học bổng, thủ tục, chương trình đào tạo của CTUT, **kèm trích dẫn** (tên văn bản, Điều/Khoản, trang).
- Công cụ tính toán trong phiên chat: GPA tích lũy theo công thức quy chế, kiểm tra điều kiện xét học bổng.
- So sánh hai bản LLM (API và local) trên cùng bộ test.

**Không mục tiêu (v1)**: tra điểm/thông tin cá nhân qua cổng sinh viên, tài khoản người dùng, app mobile, đa phương thức, fine-tuning.

**Phản mục tiêu** (thất bại dù chạy được): chatbot trả lời tự tin nhưng sai quy chế; làm lộ hoặc lưu điểm sinh viên nhập vào; demo đẹp nhưng không có số liệu.

## 3. Quyết định của chủ dự án
- Làm một mình, 12 tuần.
- LLM qua **API là bản chính**; thêm một **bản local** để so sánh.
- Chỉ dùng **tài liệu công khai**. Đã có kênh thu thập, chưa thu thập.
- Không tra điểm cá nhân. Sinh viên **tự nhập số liệu** (điểm các môn…) để chatbot tính GPA hoặc kiểm tra điều kiện học bổng theo quy chế. **Dữ liệu chỉ nằm trong phiên chat, không lưu lại.**

## 4. Các hướng tiếp cận đã cân nhắc
| Hướng | Ưu | Nhược |
|---|---|---|
| A. Framework (LlamaIndex/LangChain) làm hầu hết | Nhanh dựng bản đầu | Khó giải thích từng khâu khi phỏng vấn; khó kiểm soát metadata, trích dẫn, bảo mật |
| **B. Pipeline mỏng tự viết, thư viện cho từng khâu (chọn)** | Hiểu và đo được từng khâu, dễ đổi LLM, hợp mục tiêu học và CV | Nhiều code hơn khoảng 1 tuần |
| C. Dùng dịch vụ RAG đóng gói sẵn | Rất nhanh | Không học được gì, không có giá trị portfolio |

Chọn **B**: lý do là mục đích học và CV. Hướng A vẫn dùng được cho riêng khâu nào bạn muốn.

## 5. Quyết định của tôi (có thể đổi)
- Backend Python 3.12 (theo môi trường máy hiện tại 3.12.7) + FastAPI; frontend Next.js (TypeScript) giao diện chat tối giản.
- Embedding `BAAI/bge-m3` *(gợi ý cần kiểm chứng)*; reranker `BAAI/bge-reranker-v2-m3` *(gợi ý cần kiểm chứng)*; Qdrant cho vector (khi phát triển trên máy dev dùng `QdrantClient(path="data/index/qdrant")` lưu đĩa để tránh hao RAM Docker/WSL2 ước ~2–4 GB *(gợi ý cần kiểm chứng)* và lưu ý khóa file 1 tiến trình trên Windows, khi triển khai dùng Qdrant container qua Docker); BM25 trong bộ nhớ (`rank_bm25` + tách từ `underthesea`); hợp nhất bằng RRF.
- LLM chính: Gemini API (model flash, *tên model cụ thể kiểm chứng lúc triển khai*). Bản local: Qwen2.5-7B-Instruct *(gợi ý cần kiểm chứng)* qua **Ollama trên CPU máy dev** (không có GPU rời). Nếu đo được <3 token/giây *(ngưỡng gợi ý cần kiểm chứng)* thì dùng bản 3B và nói rõ; eval local chạy trên tập con, chạy qua đêm, có chế độ resume.
- **Hai đường nhập số liệu:** biểu mẫu tính toán gọi thẳng endpoint tất định (`/tools/*`, không qua LLM); số liệu gõ trong khung chat đi qua function calling nên có thể tới nhà cung cấp LLM. UI phải nói đúng điều này, không hứa "không rời máy chủ".
- Gold set gắn nhãn theo `(doc_id, Điều/Khoản)` hoặc đoạn trích ngắn, map sang chunk lúc chạy eval. Chia `dev` (~70%, để chỉnh cấu hình), `test` (~30%, niêm phong hoàn toàn tới Sprint 6 / Tuần 12) và `beta` (câu hỏi thật ở tuần 11). Toàn bộ câu hỏi mồi đã dùng ở Sprint 2–3 (`questions_seed.txt`) bắt buộc gán `split: "dev"`, không đưa sang `test`.
- Judge chấm chéo: bản Gemini được Ollama chấm và ngược lại; chấm tay 40 mẫu để đo độ lệch.
- Văn bản có thể chỉ áp dụng cho một số khóa: manifest có `cohort_from/cohort_to`, người dùng chọn khóa (tuỳ chọn), truy xuất lọc theo khóa. Công cụ tính điểm chỉ hỗ trợ khóa/ngành mà quy chế đã đối chiếu.
- Chỉ mục lưu ra `data/index` (chunk + cache embedding) để deploy khôi phục mà không phải embed lại.
- Session lưu trong bộ nhớ, chạy một worker; ghi vào README là giới hạn đã biết.
- UI luôn có dòng "Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường".
- Phần tính toán là **hàm Python tất định**, LLM gọi qua function calling. LLM không tự làm toán.
- Quy tắc quy chế (thang điểm, ngưỡng học bổng, từ viết tắt) nằm trong `rules/*.yaml`, không hard-code và **không dùng giá trị mặc định suy đoán**. Mọi mục trong `rules/*.yaml` bắt buộc ghi rõ `source_doc_id`, `article` (Điều/Khoản) và `cohort_applicable` truy về file trong `data/raw/`; mục nào chưa có văn bản phải ghi `"chưa có trong tài liệu"` và hàm tính toán từ chối tính mục đó (`RuleNotVerifiedError`).
- Quyền riêng tư: dữ liệu nhập vào chỉ ở bộ nhớ của request/phiên (có TTL), không ghi log, không ghi DB (kể cả payload `input` khi Pydantic trả lỗi 422); log chỉ giữ câu hỏi đã lọc và chỉ khi người dùng đồng ý.
- Đánh giá: bộ test tự xây ≥150 câu; metric Recall@k, MRR, faithfulness (LLM-judge), tỉ lệ từ chối đúng, độ trễ, chi phí.
- Quản lý dự án theo mô hình **Agile/Scrum (6 Sprints × 2 tuần)** được tài liệu hóa chi tiết tại `docs/roadmap-scrum-12-weeks.md`.

## 6. Ràng buộc
- Chỉ nguồn công khai, ghi rõ nguồn và ngày ban hành trong metadata.
- Chi phí ≈ 0: free-tier API, model local, hosting miễn phí hoặc rẻ.
- Máy dev Windows, **16 GB RAM**, không có GPU rời: embedding, reranker và Ollama đều chạy trên CPU. Các bước nặng (`retrieve`, `generate`, `score`) chạy tách tiến trình để không nạp đồng thời `bge-m3` + reranker + Ollama 7B gây tràn RAM. Bản local chỉ dùng cho đánh giá và so sánh, không phục vụ người dùng thật; latency local không so trực tiếp với API.
- Host triển khai phải chạy được `bge-m3` + reranker cùng lúc; đo RAM/latency trước khi chọn host.

## 7. Tiêu chí thành công cuối tuần 12
> Các chỉ số dưới đây được **chốt lại sau khi có baseline thực đo cuối tuần 6 trên tập `dev`** (`git_sha: 27f0082`, `n=112`, `Recall@5=47.13%`, chi tiết trong `eval/reports/baseline.md`). Mốc tuần 6 (`Recall@5 < 60%`) đã **kích hoạt Pivot Gate**: hoãn Task 11–12 và dồn ưu tiên Sprint 4 cho Task 9–10 đến khi re-eval `split="dev"` đạt `Recall@5 ≥ 60%`.

| Chỉ số | Mục tiêu chốt (đo trên `test` ở Task 17) | Cơ sở thực đo Baseline Tuần 6 (`dev`, `n=112`) |
|---|---|---|
| Gold set | **≥ 150 câu**, **≥ 20%** ngoài phạm vi/cần từ chối | **Đạt:** `160` câu (`112 dev` + `48 test`), `23.1%` (`37/160`) ngoài phạm vi |
| Recall@5 | **≥ 75%** toàn tập hợp lệ (`≥ 80%` câu có dấu `policy`/`procedure`; `≥ 65%` biến thể không dấu) | Baseline: **`47.13%`** (`69.2%` policy, `72.2%` procedure, `58.3%` multi_turn, `25.0%` calc, `0.0%` không dấu) |
| Faithfulness | **≥ 85%** (sau khi hiệu chuẩn judge đạt `judge_agreement ≥ 80%`, cộng hậu kiểm mẫu tay) | Chấm tay `n=40`: **`92.5%`** (`83.3%` câu có nội dung); auto judge cũ `27.68%` (`agreement=27.5%`) |
| Từ chối đúng câu ngoài phạm vi | **Refusal Accuracy ≥ 85%** (`OOS hard-refusal TP ≥ 80%`, `FP ≤ 10%` trên điểm reranker) | Baseline cosine (`min_score=0.35`): `77.68%` (`TP=0/25`, `FP=0`; LLM từ chối mềm `24/25`) |
| Hàm tính GPA/học bổng | **100% test đúng** với ví dụ đối chiếu quy chế (chỉ đối với mục đã có văn bản trong `data/raw/`) | Hoãn triển khai đến khi `Recall@5 (dev) ≥ 60%` theo Pivot Gate |
| Độ trễ trung bình (bản API) | **avg < 6.0 giây**, **p95 < 10.0 giây** | Baseline API (`gemini-3.5-flash-lite`, chưa rerank): `avg=1.122s`, `p95=1.907s` |
| Người dùng thử | **≥ 20 sinh viên, điểm hài lòng ≥ 4/5** *(mục tiêu Sprint 6 — cần kiểm chứng ở Task 16–17)* | Đánh giá ở Sprint 6 |
| Sản phẩm | URL công khai, README, báo cáo so sánh API vs local, video demo 3–5 phút | Đánh giá ở Sprint 6 |

## 8. Việc để lại cho người xây
Chi tiết prompt, ngưỡng retrieval, kích thước chunk (xuất phát 300–600 token *(gợi ý cần kiểm chứng)*), giao diện cụ thể, chọn host. Mọi giá trị chọn phải được đo trên tập `dev` của gold set, không chọn theo cảm tính.
