---
title: CTUT RAG Chatbot API
emoji: "\u26A1"
colorFrom: purple
colorTo: indigo
sdk: gradio
sdk_version: 6.34.0
python_version: "3.12"
app_file: app.py
pinned: false
---

# CTUT RAG Chatbot API (Gradio + ZeroGPU Free)

Backend FastAPI phục vụ hỏi đáp quy chế đào tạo, thủ tục học vụ và công cụ tính GPA / học bổng tất định cho sinh viên Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT).

- **API endpoints:** `/` (readiness probe), `/health`, `/chat`, `/chat/stream` (SSE), `/tools/gpa`, `/tools/scholarship`, `/feedback`, `/stats` (`X-Admin-Token`), `/admin/status`, `/admin/flush-feedback`.
- **Trang trạng thái Gradio:** `/gradio` (gắn kèm probe thủ công `@spaces.GPU` để tương thích ZeroGPU; toàn bộ suy luận embedding/rerank chạy trên CPU nên lưu lượng API thường không tiêu tốn quota GPU).
- **Quyền riêng tư:** Không lưu câu hỏi chat (`LOG_CONSENT=false`). Chỉ đồng bộ góp ý ẩn danh đã lọc PII lên **Private Hugging Face Dataset** khi người dùng chủ động bật đồng ý. Toàn bộ bí mật và chỉ mục được cấu hình qua Space Secrets (`GEMINI_API_KEY`, `HF_TOKEN`, `HF_DATASET_REPO`, `ADMIN_TOKEN`).
- **Lưu ý:** Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.
