# Thiết kế Cụm 5B.1 — Wrapper Hugging Face Spaces `Gradio 6.34.0` + `ZeroGPU Free` & `prepare-space --sdk gradio`

- **Ngày:** `2026-12-31`
- **Nhánh:** `feat/v1-1-cum5b1-gradio-zerogpu` (từ `main` @ `dc530e9`, sau PR #24 Cụm 5B)
- **Trạng thái:** Đã kiểm toán lỗ hổng thiết kế độc lập (`3 Critical / 4 Important / 4 Minor`) và chốt toàn bộ vá lỗi

## 1. Bối cảnh & Mục tiêu
- Trên tài khoản Hugging Face `duc16`, **Docker Spaces** và **CPU basic** hiện gắn nhãn **`Paid`** (đòi billing/PRO). Tài khoản Free vẫn cho tạo **Gradio Space** trên **ZeroGPU Free**.
- Hai tài nguyên đã tạo sẵn trên `duc16`:
  - **Private dataset:** `duc16/ctut-rag-beta-data`
  - **Public Gradio Space (ZeroGPU Free):** `duc16/ctut-rag-api` (`sdk: gradio`, `sdk_version: 6.34.0`, `python_version: '3.12'`, `app_file: app.py`, `pinned: false`)
- Mục tiêu Cụm 5B.1: thêm wrapper `deploy/hf_space_gradio/` bọc nguyên vẹn FastAPI (`create_app()`), giữ suy luận embedding/rerank trên **CPU** (`0s` quota ZeroGPU cho lưu lượng API thường), mở rộng `scripts/hf_beta_sync.py prepare-space --sdk gradio` (mặc định giữ `docker`), và cập nhật `docs/deploy-beta.md`.

## 2. Ràng buộc cứng
- `0` diff trên `pyproject.toml`, `uv.lock` (`GPU_PKG_COUNT=0`), `Dockerfile`, `docker-compose.yml`, `eval/goldset.jsonl`, `data/manifest.csv`, `rules/grading.yaml`.
- Không cài `gradio` hay `spaces` vào `.venv` local.
- Không đọc, in, hay commit `.env`, API keys, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `split="test"`.
- Giữ xanh cả 3 job CI (`backend-ci`, `frontend-ci`, `docker-validate`) và `ruff check .` (không `E402`, `I001`, `E501`).

## 3. Vá lỗi kiểm toán (`3C / 4I / 4M`)
1. **C1 (ZeroGPU startup contract):** `try: import spaces except ImportError: spaces = None` đặt ở đầu module (ngay sau stdlib imports, trước mọi import `gradio`/`ctut_rag`/`torch`); hàm `zerogpu_status_probe()` dùng cú pháp literal `@spaces.GPU` ở module scope và được gắn vào nút bấm thủ công trong `gr.Blocks` (không tự chạy khi tải trang); gọi `demo.queue()` trước `gr.mount_gradio_app()`; gọi phòng vệ `spaces.zero.client.startup_report()` khi `SPACES_ZERO_GPU == "true"`.
2. **C2 (Chống rò env/path khi import trong pytest):** Không chạy `os.environ.setdefault()` hay `sys.path.insert()` ở module scope. Đóng gói vào `apply_default_env()` và `ensure_src_on_path()` chỉ gọi trong `build_gradio_space_app()` / `main()`.
3. **C3 (Tránh đóng băng `CORS_ORIGINS` & mutate singleton):** `build_gradio_space_app()` gọi `create_app(feedback_path=...)` mới sau `apply_default_env()` thay vì mount lên singleton `ctut_rag.api.main.app`.
4. **I1 (`requirements.txt` ZeroGPU):** Ghim đủ các gói runtime trực tiếp không xung đột (`fastapi>=0.115,<1.0`, `httpx>=0.27,<1.0`, `huggingface-hub>=1.3.0,<3.0`, `pydantic>=2.7,<3.0`, `pydantic-settings>=2.3`, `pyyaml>=6.0`, `qdrant-client>=1.20.0`, `rank-bm25>=0.2.2`, `sentence-transformers>=6.3.0`, `underthesea>=9.0` tránh compile `python-crfsuite` trên Python 3.12, `uvicorn>=0.32`). Loại bỏ hoàn toàn `torch`, `torchvision`, `torchaudio`, `gradio`, `spaces`.
5. **I2 (Đường dẫn tuyệt đối cho `INDEX_DIR` & `feedback.jsonl`):** `apply_default_env()` đặt mặc định `INDEX_DIR` tuyệt đối có quyền ghi (`app_dir/data/index` hoặc fallback `tempfile.gettempdir()/ctut-rag/index`), truyền `feedback_path=Path(INDEX_DIR).parent / "feedback.jsonl"` vào `create_app()`. Không ghi đè `HF_HOME`.
6. **I3 (`ruff check .`):** Stdlib imports đã sắp xếp ở đầu file, import `gradio`/`ctut_rag`/`uvicorn` trong hàm để tránh `E402`, mọi dòng `<= 100` ký tự.
7. **I4 (`prepare_space` & `ensure_src_on_path`):** `prepare_space(..., sdk="docker"|"gradio")` kiểm tra `sdk in {"docker", "gradio"}`, cảnh báo rõ trong runbook không trỏ `--out-dir ... --force` vào thư mục clone git; `ensure_src_on_path()` chỉ thêm `<base_dir>/src` khi thư mục tồn tại.
8. **M1–M4:** Ưu tiên `GRADIO_SERVER_PORT` trước `PORT` (mặc định `7860`); kiểm YAML chặt bằng `yaml.safe_load` & parse package names `requirements.txt` trong test; chỉ truyền `ssr_mode=False` khi tham số `ssr_mode` có mặt rõ ràng trong chữ ký `gr.mount_gradio_app`; phủ test import sạch, `CORS_ORIGINS` động, có/không `spaces`, có/không `ssr_mode`.
