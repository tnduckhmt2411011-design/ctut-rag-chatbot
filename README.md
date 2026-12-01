# CTUT RAG Chatbot

Chatbot RAG tiếng Việt hỏi đáp tài liệu công khai cho sinh viên Trường Đại học Kỹ thuật – Công nghệ Cần Thơ (CTUT), kèm công cụ tính GPA/học bổng tất định trong phiên chat và nghiên cứu đối sánh giữa Gemini API với Ollama local.

> [!NOTE]
> Dự án đang được triển khai theo mô hình Solo Scrum / Agile (6 Sprints × 2 tuần). Hiện đã hoàn thành **Sprint 1 – Task 1** (khung dự án, cấu hình và bộ tải manifest).

## Tài liệu quy hoạch & thiết kế
- Yêu cầu sản phẩm: [docs/prd.md](docs/prd.md)
- Thiết kế kỹ thuật: [docs/superpowers/specs/2026-12-01-rag-ctut-design.md](docs/superpowers/specs/2026-12-01-rag-ctut-design.md)
- Kế hoạch triển khai 17 Task (TDD): [docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md](docs/superpowers/plans/2026-12-01-rag-ctut-implementation.md)
- Roadmap Scrum 12 tuần: [docs/roadmap-scrum-12-weeks.md](docs/roadmap-scrum-12-weeks.md)

## Cấu trúc thư mục hiện tại
```text
.
├─ pyproject.toml         # Cấu hình Python >=3.12,<3.13, pytest, ruff
├─ uv.lock                # Khóa phiên bản dependency
├─ .env.example           # Mẫu biến môi trường
├─ data/
│  └─ README.md           # Quy ước manifest & tái tạo kho tài liệu công khai
├─ docs/
│  ├─ prd.md
│  ├─ roadmap-scrum-12-weeks.md
│  └─ superpowers/{specs,plans}/
├─ src/ctut_rag/
│  ├─ config.py           # Settings (pydantic-settings)
│  └─ ingest/
│     ├─ models.py        # Dataclass Document, Chunk
│     └─ manifest.py      # load_manifest(), ManifestError
└─ tests/
   ├─ test_config.py
   └─ ingest/
      └─ test_manifest.py
```

## Yêu cầu môi trường & Cài đặt cục bộ
- **Python 3.12** (đã xác minh trên `Python 3.12.7`, Windows 16 GB RAM, không cần GPU rời hoặc Docker/WSL2 trong giai đoạn phát triển sớm)
- **`uv`** để quản lý môi trường ảo và lockfile

Cài đặt phụ thuộc phát triển:
```powershell
python -m pip install uv
python -m uv sync
```

## Chạy kiểm thử và kiểm tra mã nguồn (Offline)
Toàn bộ unit test chạy hoàn toàn offline, không gọi mạng và không tải model lớn:
```powershell
python -m uv run pytest -v
python -m uv run ruff check .
```

## Nguyên tắc Quyền riêng tư & Độ tin cậy
- Chỉ thu thập và sử dụng tài liệu công khai chính thức của CTUT (quản lý nguồn và hiệu lực tại `data/manifest.csv`, xem [data/README.md](data/README.md)).
- Dữ liệu điểm hoặc tín chỉ sinh viên nhập chỉ nằm trong bộ nhớ tạm của request/phiên, **không ghi vào log, file hay cơ sở dữ liệu**.
- Mọi quy tắc tính toán trong `rules/*.yaml` (sẽ bổ sung ở Sprint 4–5) chỉ được áp dụng khi đã đối chiếu nguồn thật trong `data/raw/`; không tự suy đoán giá trị chưa có trong tài liệu.
