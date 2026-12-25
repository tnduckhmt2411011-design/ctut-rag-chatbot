---
title: CTUT RAG Chatbot API
emoji: "\U0001F393"
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 8000
pinned: false
---

# CTUT RAG Chatbot API

Backend FastAPI phục vụ hỏi đáp quy chế đào tạo, thủ tục học vụ và công cụ tính GPA / học bổng tất định cho sinh viên Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT).

- **Quyền riêng tư:** Không lưu câu hỏi chat (`LOG_CONSENT=false`). Chỉ đồng bộ góp ý ẩn danh đã lọc PII lên Private Hugging Face Dataset khi người dùng chủ động bật đồng ý.
- **Chỉ mục & bí mật:** Toàn bộ chỉ mục (`data/index/`) được kéo từ **Private Hugging Face Dataset** lúc khởi động qua Space Secrets (`HF_TOKEN`, `HF_DATASET_REPO`). Không chứa dữ liệu người dùng hay khóa API trong repository này.
- **Lưu ý:** Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.
