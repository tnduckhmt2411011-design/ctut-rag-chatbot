## Liên kết Scrum & Kế hoạch
- **Sprint:** `Sprint ...` (Tuần `...`)
- **PBI / Story Points:** `PBI-...` (`... SP`)
- **Task kỹ thuật:** `Task ...` trong `docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md`

## Tóm tắt thay đổi
- Mục tiêu (đúng phạm vi PBI/Task — YAGNI):
- Các file chính tạo/sửa:

## Bằng chứng TDD & Kiểm chứng (RED → GREEN)
- `python -m uv run pytest -v`:
- `python -m uv run ruff check .`:
- Kiểm chứng bổ sung (nếu có — ghi rõ `split="dev"` và git SHA):

## Checklist Definition of Done (DoD) & Ràng buộc Dự án
- [ ] `pytest -q` xanh (100% offline, không gọi mạng, không tải model lớn) và `ruff check .` sạch.
- [ ] **YAGNI:** Không thêm tính năng ngoài phạm vi PBI/Task hiện tại.
- [ ] **Không bịa quy chế CTUT:** Mọi mục trong `rules/*.yaml` (nếu có) đều truy về `(source_doc_id, article, cohort_applicable)` trong `data/raw/`, hoặc ghi `"chưa có trong tài liệu"`.
- [ ] **Bảo vệ tập `test`:** Không chạy hay tinh chỉnh trên `split="test"` trước Sprint 6 (`Task 17`); số đo thực nghiệm (nếu có) chỉ đo trên `split="dev"` kèm git SHA.
- [ ] **Ngân sách 16 GB RAM & CPU-only:** Không yêu cầu GPU hay Docker/WSL2 khi dev; tách tiến trình giữa embedder/reranker và Ollama.
- [ ] **Quyền riêng tư:** Không commit `.env`, `data/raw/`, `data/processed/`, `data/index/`; 0% log hoặc payload lỗi `422` chứa điểm/tín chỉ/`tool_arguments`.
- [ ] **Trung thực số liệu:** Mọi ước lượng hiệu năng/tên model chưa đo thực tế đều đánh dấu *(gợi ý cần kiểm chứng)*.

## Rulings / Ghi chú kỹ thuật
- (Ghi các quyết định phát sinh từ ledger nếu có, hoặc "Không có")
