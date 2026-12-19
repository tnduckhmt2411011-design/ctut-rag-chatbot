# Thiết kế `v1.1` (Cụm 1): `OpenAICompatibleClient` & Tích hợp `Qwen4-35B-A3B` (`llama.cpp` trên Colab Pro)

Trạng thái: **đã duyệt (2026-12-19)** (sau `v1.0.0` @ `becde78`).

---

## 1. Mục đích & Động lực (Intent & Why)

Ở bản `v1.0.0`, đối sánh Task 15 (`eval/reports/api_vs_local.md`, `split="dev"`, `n=60`) cho thấy model mã nguồn mở chạy trên CPU laptop (`ollama/qwen2.5:7b-instruct`, `Q4_K_M`, `16 GB` RAM) còn 3 nút thắt lớn:
- **Độ trễ rất cao:** `p50 = 114.727s`, `p95 = 171.009s` (chiếm `~5.0–5.2 GiB` Working Set riêng `llama-server`).
- **Tuân thủ trích dẫn thấp:** chỉ `53.1%` (`17/32`) câu tri thức gắn ít nhất 1 trích dẫn `[n]` (so với `100.0%` của Gemini).
- **Sai nhiều khi gọi công cụ tính toán:** đúng `75.00%` (`9/12`) theo tên hàm tự động nhưng chỉ `50.0%` (`6/12`) đúng ngữ nghĩa sau hậu kiểm.

Chủ dự án hiện có **Google Colab Pro** (`L4` 24 GB VRAM, High-RAM, kèm Google Drive dung lượng lớn từ gói Google AI Pro) và đã cài **`googlecolab/colab-mcp`** (`colab-mcp.exe` trên Windows) để hỗ trợ điều phối runtime từ xa. Mục tiêu của **Cụm 1 (`v1.1`)** là:
1. Bổ sung adapter chuẩn OpenAI `/v1/chat/completions` (`openai_compat`) **không thêm thư viện mới**, dùng được trực tiếp cho **`llama.cpp` (`llama-server`)** trên Colab Pro (cũng như `vLLM`, `LM Studio`, `OpenRouter` sau này).
2. Chuẩn hóa notebook Colab Pro (`notebooks/colab_qwen4_35b_a3b_rag.ipynb`) khắc phục các lỗ hổng bảo mật/RAG của notebook gốc (`--jinja`, `--no-webui`, `LLAMA_API_KEY` qua env, `-n 2048`, tắt thinking mặc định kèm `--presence-penalty 1.5`, hạ `CTX_SIZE` phù hợp `L4`, tùy chọn cache Drive an toàn).
3. Chạy benchmark đối chứng công bằng **3 chiều** trên `dev-60` (`seed=42`) giữa `gemini/gemini-3.5-flash-lite`, `ollama/qwen2.5:7b-instruct` (CPU), và `openai_compat/qwen4-35b-a3b-ud-iq4_xs` (Colab Pro `L4`) **trước khi** chuyển sang Cụm 2 (làm mới corpus & khử nhiễu xếp hạng), Cụm 3 (sửa judge) và Cụm 4 (deploy HTTPS công khai & Closed Beta).

---

## 2. Mục tiêu / Không mục tiêu / Phản mục tiêu

### Mục tiêu (Goals)
- Cài đặt `OpenAICompatibleClient` dựa trên `httpx` (**0 gói phụ thuộc mới**), tuân thủ chặt Protocol `LLMClient` (`model_id`, `generate`, `stream`, `close`, context manager).
- Mở rộng `ToolCall.call_id` và `Message.tool_call_id` (tùy chọn, mặc định `None`) để hỗ trợ vòng lặp function calling chuẩn OpenAI mà **giữ nguyên 100% mã băm cache SHA-256 cũ** của Gemini và Ollama.
- Loại bỏ sạch nội dung suy luận (`reasoning_content` và thẻ `<think>...</think>`, kể cả bị cắt đôi giữa các chunk SSE) trước khi trả về UI hoặc LLM-judge.
- Tích hợp đầy đủ vào `Settings`, `make_client()`, `_log_llm_error()` (che bí mật), `.env.example`, `docker-compose.yml`, và `eval/run_eval.py` (`--backend`, `--judge`, `--rewrite-backend`, sửa `_detect_backend()`).
- Version-control notebook `notebooks/colab_qwen4_35b_a3b_rag.ipynb` chạy đúng **`llama.cpp` (`llama-server` bản CUDA)** với `unsloth/Qwen4-35B-A3B-GGUF` (`UD-IQ4_XS` mặc định cho `L4`).
- Xuất báo cáo đối sánh 3 chiều `eval/reports/api_vs_colab_qwen4.md` và cập nhật `docs/report.md` §19 trên **`dev-60` (`seed=42`)**.

### Không mục tiêu (Non-Goals)
- **Không** chạy, tinh chỉnh hay đụng tới tập niêm phong **`split="test"`** (`48` câu).
- **Không** thay đổi dữ liệu corpus (`data/manifest.csv`), retriever (`e5-small`/`BM25`/`mmarco-mMiniLMv2`), ngưỡng `min_score=0.05`, `rules/*.yaml` hay prompt hệ thống/prompt judge (các mục đó thuộc Cụm 2 và Cụm 3).
- **Không** dùng Cloudflare Quick Tunnel trên Colab Pro làm máy chủ phục vụ sinh viên 24/7 (chỉ dùng cho dev, eval và demo ngắn phiên).
- **Không** bổ sung SDK `openai` vào `pyproject.toml`/`uv.lock`.

### Phản mục tiêu (Anti-Goals — thất bại dù chạy được)
- Mở URL `*.trycloudflare.com` công khai không có xác thực `LLAMA_API_KEY` (hoặc truyền `--api-key` lộ trên dòng lệnh `ps` / `/proc/<pid>/cmdline` hay để lộ WebUI `/` chưa khóa).
- Làm lộ `OPENAI_COMPAT_API_KEY` (hoặc header `Authorization: Bearer ...` / credentials trong URL) trong log, thông báo lỗi API, output notebook, hoặc traceback `httpx`.
- Làm vỡ bất kỳ bài test offline nào trong bộ **`359 passed`** của `v1.0.0`, hoặc làm vô hiệu cache JSONL cũ của Gemini/Ollama.
- Gọi nhầm mô hình chạy trên Colab Pro + Cloudflare Tunnel là *"local offline 100% nội bộ"* trong báo cáo (tên đúng: **Self-hosted Open-weight LLM trên GPU đám mây Colab Pro**).
- Để lọt `reasoning_content` / `<think>...</think>` vào văn bản hiển thị cho sinh viên hoặc chấm Faithfulness.

---

## 3. Ràng buộc (Constraints)
- **Môi trường & phụ thuộc:** Python `>=3.12,<3.13`; **`0` gói mới** và **`0` gói GPU (`nvidia-`/`triton`/`cuda-`)** trong `uv.lock`; giữ tương thích Windows PowerShell 5.1.
- **Kiểm thử TDD offline:** Toàn bộ unit/integration test mới chạy 100% offline bằng `httpx.MockTransport` (không gọi mạng, không cần Colab sống).
- **Bảo mật & quyền riêng tư:** Giữ nguyên kiến trúc 2 luồng (`/tools/gpa`, `/tools/scholarship` chạy Python `Decimal` `0` LLM; khung chat có thông báo gửi tới dịch vụ LLM cấu hình bên ngoài). Không đọc/in/commit `.env`, API key hoặc `HANDOFF.md`.
- **Tài nguyên máy dev (16 GB RAM CPU-only):** Chạy tách tiến trình khi eval; nếu dùng lại `eval/contexts_compare_dev60.jsonl` không được nạp đồng thời Embedder/Reranker với Ollama.
- **Nguyên tắc chấm chéo:** Judge phải khác `backend` với generator (và khác họ mô hình — cấu hình benchmark dùng `judge=gemini` cho `qwen4-35b-a3b`).

---

## 4. Các phương án đã cân nhắc (Approaches)

| Phương án | Ưu điểm | Nhược điểm / Đánh đổi | Quyết định |
|---|---|---|---|
| **A. Tự viết `OpenAICompatibleClient` trên `httpx` + notebook `llama.cpp` chuẩn hóa trong repo** | **0 gói mới** trong `uv.lock`; đồng nhất 100% kiến trúc & `httpx.MockTransport` test offline với `GeminiClient`/`OllamaClient`; kiểm soát chặt `tool_call_id`, SSE, lọc `<think>`, redaction `Bearer` token; dùng chung cho `llama-server`, `vLLM`, `LM Studio`, `OpenRouter` | Viết thêm ~250–300 dòng adapter + suite unit test riêng | **Chọn** |
| **B. Cài SDK chính thức `openai`** | Bớt ít dòng parse JSON/SSE | Kéo thêm nhiều dependency vào `uv.lock`; vẫn phải tự bọc `LLMClient`, `tool_call_id`, lọc `<think>`, che secret, sửa `eval/run_eval.py`; lệch cơ chế test `httpx.MockTransport` | Loại |
| **C. Vá lại `OllamaClient`** | Tưởng như ít file mới | Lệch hẳn giao thức (`/api/chat` NDJSON vs `/v1/chat/completions` SSE + `tool_call_id` + `arguments` JSON string), dễ gây hồi quy Ollama hiện có | Loại |

---

## 5. Thiết kế chi tiết (Detailed Design)

### 5.1. Hợp đồng LLM dùng chung (`src/ctut_rag/llm/base.py`, `src/ctut_rag/generation/pipeline.py`, `eval/cache.py`)
1. **`src/ctut_rag/llm/base.py`:**
   - `ToolCall`: thêm trường tùy chọn `call_id: str | None = None` ở cuối (giữ nguyên tương thích vị trí đối với mọi lời gọi cũ).
   - `Message`: thêm trường tùy chọn `tool_call_id: str | None = None` ở cuối.
   - `sanitize_error_detail(text, *, secret=None, max_len=300)` (mở rộng hỗ trợ che **nhiều** secret theo thứ tự dài nhất trước — *longest-first*, hoặc thêm helper `sanitize_error_secrets()`): **bắt buộc áp dụng regex che `(?i)\bBearer\s+\S+` → `Bearer [REDACTED]` trước khi cắt `max_len`** (bảo vệ cả các lời gọi log không truyền `secret` như `src/ctut_rag/generation/pipeline.py:365`).
   - `make_client(settings, backend=None)`: thêm nhánh `"openai_compat"`:
     - Fail-fast `LLMError` nếu `settings.openai_compat_url` rỗng hoặc `settings.openai_compat_model.strip()` rỗng.
     - Truyền `base_url`, `model`, `api_key`, `timeout`, `temperature`, `max_tokens` từ `Settings`.
2. **`src/ctut_rag/generation/pipeline.py` (`_generate_with_tools`):**
   - Khi tạo `Message(role="tool", ...)`, truyền thêm `tool_call_id=call.call_id`. Không đổi bất kỳ logic nào khác của vòng lặp `max_tool_rounds` hoặc fallback tổng hợp văn bản.
3. **`eval/cache.py`:**
   - `_serialize_message(msg)`: **chỉ thêm** khóa `"call_id"` vào dict tool call khi `tc.call_id is not None`, và **chỉ thêm** khóa `"tool_call_id"` vào dict message khi `msg.tool_call_id is not None`.
   - **`CachingLLM.cache_key()`:** đọc tùy chọn `cache_params = getattr(self.inner, "cache_params", None)`; **chỉ thêm khóa `"cache_params"` vào dict hash khi `cache_params` là mapping không rỗng** (ví dụ `{"temperature": ..., "max_tokens": ...}` từ `OpenAICompatibleClient`). Nhờ đó: (a) **giữ nguyên 100% mã băm SHA-256 cũ** của Gemini/Ollama; (b) tránh trả nhầm cache cũ khi đổi `OPENAI_COMPAT_TEMPERATURE` hoặc `OPENAI_COMPAT_MAX_TOKENS`.
   - `_serialize_response()` / `_deserialize_response()`: giữ lại `call_id` (ghi khi không `None`; khi đọc phải chuẩn hóa chỉ nhận `str` khác rỗng đã `.strip()`, kiểu khác hoặc rỗng quy về `None`).

### 5.2. Cấu hình & kết nối API/Deploy (`src/ctut_rag/config.py`, `src/ctut_rag/api/main.py`, `tests/test_config.py`, `.env.example`, `docker-compose.yml`)
1. **`Settings` (`src/ctut_rag/config.py`):**
   - `llm_backend: Literal["gemini", "ollama", "openai_compat"] = "gemini"`
   - `openai_compat_url: str | None = None` *(chấp nhận dạng `https://xxxx.trycloudflare.com` hoặc `https://xxxx.trycloudflare.com/v1`, không chứa userinfo/query/fragment)*
   - `openai_compat_api_key: str | None = None` *(tùy chọn cho server nội bộ loopback, bắt buộc khuyến nghị cho tunnel công khai)*
   - `openai_compat_model: str = "qwen4-35b-a3b-ud-iq4_xs"` *(khớp `MODEL_ALIAS` mặc định trong notebook)*
   - `openai_compat_temperature: float | None = Field(default=0.2, ge=0.0, le=2.0, allow_inf_nan=False)`
   - `openai_compat_max_tokens: int | None = Field(default=1536, ge=1)` *(chặn vòng lặp vô hạn làm chạm timeout `100s` của Cloudflare)*
   - `openai_compat_timeout: float = Field(default=95.0, gt=0.0, allow_inf_nan=False)` *(nhỏ hơn trần `100s` `HTTP 524` của Cloudflare Quick Tunnel)*
   - **Validators (`mode="before"`):**
     - `_blank_str_to_none` áp dụng thêm cho `openai_compat_url` và `openai_compat_api_key`.
     - Từ chối tường minh `isinstance(value, bool)` trên `openai_compat_temperature`, `openai_compat_max_tokens`, và `openai_compat_timeout` (**không ép kiểu `bool` ngầm** thành `1`/`1.0`).
     - Chuẩn hóa chuỗi rỗng hoặc `"none"` (không phân biệt hoa/thường) → `None` cho `openai_compat_max_tokens`, và `"none"` (không phân biệt hoa/thường) → `None` cho `openai_compat_temperature` (nhất quán với `_normalize_rerank_model`).
     - Strip và từ chối chuỗi chỉ gồm khoảng trắng cho `openai_compat_model`.
2. **`src/ctut_rag/api/main.py` & `tests/test_config.py`:**
   - `_log_llm_error()`: che **cả** `settings.gemini_api_key` lẫn `settings.openai_compat_api_key` (dài nhất trước, kèm regex `Bearer` và `redact_for_log(...)`) trước khi ghi log warning.
   - `create_app()` (`api/main.py:272`): bổ sung `openai_compat_api_key=None` trong `active_settings` mặc định (tránh rò biến môi trường máy host vào test app, đồng nhất với `gemini_api_key=None`).
   - `tests/test_config.py`: thêm đủ 6 khóa `OPENAI_COMPAT_*` vào `ENV_KEYS` để cô lập biến môi trường khi test.
3. **`.env.example` & `docker-compose.yml`:**
   - Thêm block chú thích `OPENAI_COMPAT_*` trong `.env.example` (giữ mặc định `LLM_BACKEND=gemini`; ghi rõ cảnh báo dùng `LLAMA_API_KEY` qua env khi mở Cloudflare Tunnel và không gửi key qua `http://` không phải loopback).
   - Truyền `OPENAI_COMPAT_URL`, `OPENAI_COMPAT_API_KEY`, `OPENAI_COMPAT_MODEL`, `OPENAI_COMPAT_TEMPERATURE`, `OPENAI_COMPAT_MAX_TOKENS`, `OPENAI_COMPAT_TIMEOUT` vào `services.api.environment` trong `docker-compose.yml`.

### 5.3. `OpenAICompatibleClient` (`src/ctut_rag/llm/openai_compat.py` + `src/ctut_rag/llm/__init__.py`)
1. **Khởi tạo, `model_id` & `cache_params`:**
   - Tham số chính: `base_url: str`, `model: str = "qwen4-35b-a3b-ud-iq4_xs"`, `api_key: str | None = None`, `timeout: float = 95.0`, `temperature: float | None = 0.2`, `max_tokens: int | None = 1536`, `max_retries: int = 2`, `backoff_base_s: float = 1.0`, `max_retry_delay_s: float = 30.0`, `strip_thinking: bool = True`, `sleep_fn`, `transport`, `client`.
   - `model_id` trả về `f"openai_compat/{self._model}"`.
   - `cache_params` trả về dict gồm các tham số sinh không-`None` (`temperature`, `max_tokens`) để `CachingLLM.cache_key()` phân biệt khi đổi cấu hình sinh.
   - Hỗ trợ `close()`, `__enter__`, `__exit__`, `_ensure_open()`.
   - Export `OpenAICompatibleClient` trong `src/ctut_rag/llm/__init__.py`.
2. **Chuẩn hóa URL & bảo mật kết nối:**
   - Dùng `validate_http_url(base_url)` bỏ `/` cuối; **từ chối (`ValueError`)** nếu URL chứa `username`, `password`, `query`, hoặc `fragment` (chống nối path hỏng và lộ credentials trong log lỗi).
   - Nếu path kết thúc bằng `/chat/completions` → dùng nguyên URL đó *(các endpoint chuẩn không theo `/v1`, ví dụ `/v1beta/openai`, phải truyền full URL `.../chat/completions`)*.
   - Else nếu path kết thúc bằng `/v1` → nối `/chat/completions`.
   - Else → nối `/v1/chat/completions`.
   - Khởi tạo `httpx.Client` tự quản lý với **`follow_redirects=False`** (chống rò `Authorization: Bearer` qua HTTP 3xx redirect, có unit test khóa chặt). Ghi log warning (không chứa key) và tài liệu hóa cấm gửi `api_key` qua `http://` tới host không phải loopback (`localhost`/`127.0.0.1`/`::1`).
3. **Headers & Payload (`_build_payload`):**
   - `Content-Type: application/json`; chỉ thêm `Authorization: Bearer <api_key>` khi `api_key` không rỗng.
   - **Làm phẳng lịch sử tool khi `tools` là `None`/rỗng:** tương tự `GeminiClient`, chuyển các `Message(role="assistant", tool_calls=[...])` và `Message(role="tool", ...)` lịch sử thành văn bản thuần để tránh HTTP `400` trên server OpenAI-compat / `--jinja` nghiêm ngặt khi gọi `generate(..., tools=None)` hoặc `stream()`.
   - `messages` (khi có `tools`):
     - `system` / `user`: `{"role": ..., "content": msg.content}`.
     - `assistant`: nếu có `tool_calls`, đặt **`"content": msg.content if msg.content else None`** (không gửi `""` kèm `tool_calls` để khớp schema OpenAI và tránh lỗi Jinja trên `llama-server`); map `tool_calls` thành `[{"id": call_id, "type": "function", "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)}}]`.
     - `tool`: `{"role": "tool", "tool_call_id": resolved_id, "content": msg.content}`.
     - **Khớp `call_id` duy nhất & chặn orphan `role="tool"`:** duy trì tập `used_ids: set[str]` xuyên suốt hội thoại khi sinh ID dự phòng `call_{n}` (bỏ qua các ID đã tồn tại để không va chạm giữa ID thật và ID tổng hợp qua nhiều vòng). Đưa **mọi** `call_id` của lượt `assistant.tool_calls` vừa qua vào hàng đợi FIFO cho lượt `role="tool"` ngay sau: nếu `msg.tool_call_id` có giá trị thì dùng và loại khỏi hàng đợi; nếu `None` thì pop FIFO. Nếu gặp `Message(role="tool")` mồ côi không thể giải quyết `tool_call_id` → ném **`LLMError`**.
   - `tools`: map `ToolSpec` sang `[{"type": "function", "function": {"name": ..., "description": ..., "parameters": ...}}]`.
   - `temperature` và `max_tokens` chỉ gửi khi không phải `None`.
4. **Phân tích phản hồi & usage (`generate`):**
   - Validate phản hồi là dict, `choices` là list không rỗng chứa dict ở phần tử đầu; `model` rơi về `self._model` nếu thiếu/rỗng/sai kiểu.
   - Chuẩn hóa `finish_reason` bằng `.strip().lower()`: nếu thuộc **`{"content_filter", "error"}`** → ném `LLMError`.
   - **`content: null`:** coi `message.content is None` là `""` (chỉ từ chối kiểu khác `str`/`None`).
   - Parse `message.tool_calls`: `function.arguments` chấp nhận cả chuỗi JSON lẫn dict (null/rỗng → `{}`); sai định dạng → `LLMError`; chuẩn hóa `id` khác rỗng đã `.strip()` vào `ToolCall.call_id`.
   - Bỏ qua hoàn toàn `message.reasoning_content` / `message.reasoning`; nếu `strip_thinking=True`, loại bỏ mọi khối `<think>...</think>` khỏi `message.content` (kể cả thẻ `<think>` không đóng bị cắt cụt ở cuối hoặc thẻ `</think>` lẻ), và `.lstrip()` phần khoảng trắng thừa do khối `<think>` ở đầu để lại.
   - `usage`: kiểm tra an toàn `isinstance(usage, dict)` và `isinstance(details, dict)` trước khi đọc `prompt_tokens` → `input_tokens`, `completion_tokens` → `output_tokens`, `completion_tokens_details.reasoning_tokens` → `thinking_tokens` (chỉ nhận `int` không phải `bool`).
   - Khi `generate()` hoàn tất với cả `text == ""` lẫn `tool_calls == []`, vẫn trả `LLMResponse(text="", ...)` (để `RagPipeline` xử lý ném `LLMError("LLM trả về phản hồi rỗng.")` thống nhất với `GeminiClient`/`OllamaClient`).
5. **Streaming SSE (`stream`) & máy trạng thái `_ThinkTagStreamFilter`:**
   - Validate eager (`_ensure_open()`, `_build_payload(..., tools=None, stream=True)`) trước khi trả generator.
   - Parser SSE chuẩn (tương tự `GeminiClient._iter_stream`): chấp nhận cả `data: ` lẫn `data:` (không có khoảng trắng sau dấu hai chấm), gom nhiều dòng `data:` liên tiếp thành 1 event và flush event cuối tại EOF; bỏ qua dòng rỗng, comment `: ...`, event non-data. Kiểm tra lỗi JSON nội tuyến `{"error": ...}` **trước** khi kiểm tra `choices`. Bỏ qua các chunk usage-only có **`"choices": []`** (không crash `choices[0]`). Coi `delta.content is None` là `""` và bỏ qua `delta.reasoning_content` / `delta.reasoning`. Chuẩn hóa `finish_reason` `.strip().lower()`, ném `LLMError` với `{"content_filter", "error"}`.
   - **Máy trạng thái `_ThinkTagStreamFilter` (khởi tạo instance MỚI cho mỗi lần retry trong `_iter_stream()`):**
     - `not in_think`: xuất mọi ký tự trước ký tự `<` cuối cùng còn có thể là tiền tố của `<think>` (hoặc `</think>` lẻ, không phân biệt hoa/thường); nếu `strip_thinking=True` vừa cắt xong khối `<think>` ở đầu mà chưa phát ra bất kỳ ký tự hiển thị nào (`emitted_visible == False`), tiếp tục bỏ qua khoảng trắng ngay sau `</think>` (tránh dòng trống đầu khung chat và tránh kích hoạt `yielded_any=True` sớm làm tắt retry trước token). Khi gặp `</think>` lẻ (không mở `<think>` trước đó, do một số template `llama.cpp` đặt `<think>` trong prompt), loại bỏ chính thẻ `</think>` (hoặc quy ước rõ bằng test). Trên `finish()` khi `not in_think`: **bắt buộc xả (flush)** toàn bộ văn bản còn đệm (tránh mất `"<"` / `"<t"` ở cuối câu trả lời như `"GPA < t"`).
     - `in_think`: chỉ chuyển về `not in_think` khi khớp chính xác `</think>` (giữ tối đa `len("</think>") - 1` ký tự cuối trong buffer để các ký tự `<` / `</` bên trong suy luận như `3.2 < 3.6` không làm lệch trạng thái). Trên `finish()` khi `in_think`: **hủy bỏ** toàn bộ nội dung suy luận chưa đóng.
     - Test đơn vị bắt buộc phủ: `"GPA < 2.0"`, `"<table"`, kết thúc bằng `"<t"`, `<` bên trong `<think>`, thẻ tách từng 1 ký tự, `</think>\n\nTheo Điều 9`, `</think>` lẻ, và đầu ra hiển thị rỗng sau khi cắt `<think>`.
   - Phát hiện stream đứt gãy: nếu kết thúc mà chưa thấy `data: [DONE]` lẫn `finish_reason` hợp lệ (`"stop"`, `"length"`, `"tool_calls"`...) → ném `LLMError`.
6. **Retry & bảo mật lỗi:**
   - Retry có giới hạn trên HTTP **`{429, 502, 503, 504}`** (không tự động retry `HTTP 524` của Cloudflare trên `--parallel 1` để tránh dồn hàng đợi vào slot đơn đang bận — trả `LLMError` rõ nguyên nhân timeout) và lỗi transport `(httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)`, tuân thủ `Retry-After` (số giây hoặc HTTP-date) với trần `max_retry_delay_s=30.0`.
   - Với `stream()`, chỉ retry **trước khi** yield token hiển thị đầu tiên (sleep ngoài context HTTP stream, reset `_ThinkTagStreamFilter` mới ở mỗi lần thử).
   - Mọi lỗi `httpx.HTTPError` đều dùng **`raise LLMError(...) from None`** và che sạch `api_key` + `Bearer <token>` khỏi message lỗi.

### 5.4. Tích hợp `eval/run_eval.py` (& cách xuất báo cáo 3 chiều)
1. Mở rộng `_VALID_BACKENDS = ("gemini", "ollama", "openai_compat")` cho `--backend`, `--judge`, và `--rewrite-backend` (giữ nguyên mặc định `"gemini"`).
2. **Sửa lỗi nhận diện trong `_detect_backend()`:** kiểm tra tiền tố **`openai_compat/`** (và `explicit_backend`) **TRƯỚC** điều kiện `"qwen" in lower`, tránh nhận nhầm `openai_compat/qwen4-35b-a3b-*` thành `"ollama"`.
3. **Bảo vệ resume & không trộn model:** trong `run_generate_stage()`, ngoài kiểm tra `generator_backend`, bắt buộc kiểm tra **`row["generator"] == expected_model_id`** khi resume (tính lười `expected_model_id` từ `llm.model_id` nếu được tiêm hoặc từ `(selected_backend, cfg)` **trước `if pending:`** để không phải gọi `make_client()` khi file đã hoàn tất 100%); trong `run_score_stage()`, từ chối nếu có > 1 giá trị `generator` khác nhau trong file answers (không âm thầm dùng `most_common(1)`).
4. **Mở rộng `_LazyJudgeClient`:**
   - Kiểm tra fail-fast `LLMError` nếu `cfg.openai_compat_url` rỗng hoặc `cfg.openai_compat_model.strip()` rỗng (không ném `AttributeError` hay sinh `"openai_compat/"`).
   - `model_id` trả `f"openai_compat/{self._cfg.openai_compat_model.strip()}"`.
   - Expose `@property def cache_params(self)` trả `{"temperature": 0.0, "max_tokens": 64}` khi `self._backend == "openai_compat"` (và `None` cho `"gemini"`/`"ollama"`) để khớp 100% mã băm `CachingLLM.cache_key()` ngay cả khi `_inner` chưa được khởi tạo (100% cache hit).
   - Khởi tạo `OpenAICompatibleClient(..., temperature=0.0, max_tokens=64, timeout=self._cfg.openai_compat_timeout)` *(ghi rõ: endpoint judge `openai_compat` bắt buộc tắt thinking để không đốt hết `64` token trong `<think>`)*.
5. **Chặn chấm cùng họ mô hình (`run_score_stage()`):** ngoài ràng buộc `gen_backend != selected_judge`, bổ sung kiểm tra chặn cùng họ (`qwen` chấm `qwen`, `gemini` chấm `gemini`) và chặn trùng tên model chuẩn hóa giữa hai backend khác nhau.
6. **Xuất báo cáo 3 chiều *(quyết định đề xuất)*:** giữ nguyên `eval/compare.py` (chỉ hỗ trợ 2 chiều `--a`/`--b`, **không sửa** để tránh hồi quy `tests/eval/test_compare.py`). Báo cáo 3 chiều `eval/reports/api_vs_colab_qwen4.md` được ghép minh bạch từ các chỉ số đã kiểm chứng của Task 15 trong `eval/reports/api_vs_local.md` (`gemini` & `ollama` trên cùng `dev-60`) cùng `summary_dev60_qwen4.json` + hậu kiểm thủ công `12/12 calc` / trích dẫn / OOS của `qwen4-35b-a3b`.

### 5.5. Notebook Colab Pro (`notebooks/colab_qwen4_35b_a3b_rag.ipynb`) & `colab-mcp`
1. **Nguồn gốc & chi tiết dựng từ `llama.cpp` (`llama-server` bản CUDA):** xây dựng từ notebook tham chiếu `c:\Users\LENOVO\Downloads\DEVKIT_AI_Qwen4_35B_A3B_LlamaCpp_Cloudflare.ipynb` (đưa bản chuẩn hóa vào repo tại `notebooks/colab_qwen4_35b_a3b_rag.ipynb`).
   - Tải GGUF: `snapshot_download(repo_id="unsloth/Qwen4-35B-A3B-GGUF", local_dir=MODEL_DIR, allow_patterns=[f"{QUANT}/*.gguf"])`; lấy shard đầu bằng `sorted(glob.glob(f"{MODEL_DIR}/{QUANT}/*-00001-of-*.gguf"))[0]`.
   - Cài đặt `llama.cpp`: truy vấn `https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10` và **kiểm tra `resp.status_code == 200 and isinstance(releases, list)`** trước khi duyệt (tránh crash `AttributeError` khi IP Colab dính GitHub `403` rate-limit và bảo đảm fallback biên dịch luôn chạy được); ưu tiên asset `^llama-b\d+-bin-ubuntu-cuda-12\..*-x64\.tar\.gz$` (kèm `cudart-llama-...`), đặt đầy đủ `LD_LIBRARY_PATH` và kiểm tra regex `CUDA\d+\s*:` qua `llama-server --list-devices`. Nếu không có binary khớp hoặc không nhận GPU CUDA, tự động clone `https://github.com/ggml-org/llama.cpp.git` (`--depth 1`) và biên dịch `cmake -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES={sm_cap} -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF`.
2. **Cấu hình mặc định tối ưu & bảo mật cho Colab Pro `L4` (24 GB VRAM) + High-RAM:**
   - `QUANT = "UD-IQ4_XS"` (`19.11 GB` lõi + `10.73 GB` Engram offload CPU qua `mmap`; dự phòng `UD-IQ3_XXS` ~`26.8 GB` tổng hoặc `UD-IQ2_XXS` ~`21.8 GB` tổng).
   - `MODEL_ALIAS = f"qwen4-35b-a3b-{QUANT.lower()}"` (mặc định **`qwen4-35b-a3b-ud-iq4_xs`** — tự phân biệt quant nếu phải fallback, tránh trộn cache/answers).
   - `CTX_SIZE = 16384`, `PARALLEL_SLOTS = 1`, `KV_CACHE_TYPE = "q8_0"`, `N_GPU_LAYERS = 99`, `OFFLOAD_ENGRAM_TO_CPU = True`, `AUTO_FIT = False`, `THINKING_MODE = False`, `MAX_PREDICT = 2048`.
   - **API key qua biến môi trường (KHÔNG đặt trong CLI argv):** lấy từ Colab Secret (`userdata.get("LLAMA_API_KEY")`) hoặc `getpass` / `secrets.token_urlsafe(24)`, **từ chối khởi chạy `cloudflared` nếu `len(API_KEY) < 16`**, truyền vào tiến trình con qua `env["LLAMA_API_KEY"] = API_KEY` (không lộ trong `ps` / `/proc/<pid>/cmdline` / `llama_server.log`), và **tuyệt đối không in raw `API_KEY` vào cell output đã lưu**.
   - **Lệnh `llama-server` chính xác:**
     `--model <MODEL_PATH> --alias <MODEL_ALIAS> --host 127.0.0.1 --port 11434 --ctx-size 16384 --parallel 1 -ngl 99 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU --fit off --no-webui --jinja -n 2048 --reasoning off --temp 0.2 --top-p 0.8 --top-k 20 --min-p 0.0 --presence-penalty 1.5`
     *(Tắt đúng tên tiến trình bằng `pkill -9 -x llama-server` và `pkill -9 -x cloudflared` trước khi khởi chạy lại; giữ `--presence-penalty 1.5` để chống lặp vô hạn ở chế độ non-thinking của Qwen4 — nếu smoke tiếng Việt còn lặp hoặc lệch chất lượng thì nâng `--temp` lên `0.5–0.7` và ghi rõ vào báo cáo.)*
3. **Cache Google Drive *(quyết định đề xuất — mặc định tắt, chép nguyên tử khi bật)*:** mặc định **`USE_DRIVE_CACHE = False`** (tải trực tiếp từ Hugging Face vào SSD cục bộ của Colab `L4` thường nhanh hơn đọc FUSE). Khi chủ dự án bật `USE_DRIVE_CACHE = True`, lưu bản sao gốc tại `/content/drive/MyDrive/ctut-rag-models/qwen4/<QUANT>/` và **chép nguyên tử (`.tmp` → `os.replace`, đối chiếu đúng kích thước byte từng shard)** sang `/content/models/qwen4/<QUANT>/` (sau khi kiểm tra `>= 35 GB` trống trên `/`), tuyệt đối **không `mmap` bảng Engram `10.73 GB` trực tiếp qua Google Drive FUSE**.
4. **Kiểm tra trước & sau khi mở tunnel:**
   - Cell smoke nội bộ (gửi **`Authorization: Bearer {API_KEY}`** cho mọi request): kiểm tra `/props` xác nhận `n_ctx >= 16384`, `total_slots == 1`, `nvidia-smi`, hỏi 1 câu quy chế tiếng Việt ngắn (kiểm tra không lặp chữ) **và** 1 lệnh **`compute_gpa` tool calling** xác nhận trả về JSON `tool_calls` hợp lệ (chứng minh `--jinja` hoạt động).
   - Cell Cloudflare Quick Tunnel (`pkill -9 -x cloudflared`, rồi `cloudflared tunnel --url http://127.0.0.1:11434`) trích URL `https://[a-zA-Z0-9-]+\.trycloudflare\.com`.
   - Cell kiểm tra bảo mật qua tunnel: xác nhận `GET /` trả `404`/`401` (đã tắt WebUI), `GET /props` **không auth** trả `401`, `POST /v1/chat/completions` **không auth** trả `401`, và `POST /v1/chat/completions` **có `Authorization: Bearer`** trả `200`.
   - Cell dừng sạch `cloudflared_process` và `llama_process` khi dùng xong (tiết kiệm Compute Units).
5. **Khả năng thực tế của `colab-mcp`:** công cụ `open_colab_browser_connection` đã kích hoạt trong Antigravity kết nối qua localhost WebSocket tới phiên Colab đang mở trên trình duyệt Chrome (mở khóa các tool sửa/chạy cell trên notebook), **không** tự cấp phát GPU `L4` headless hay tự xóa VM. Do đó trong pha live, **chủ dự án chọn runtime `L4` + High-RAM trên giao diện Colab và chủ động Disconnect & delete runtime sau khi eval xong** để dừng đốt Compute Units.

### 5.6. Giao thức Benchmark đối chứng 3 chiều (`dev-60`, `seed=42`)
1. **Dữ liệu đầu vào chung (tuyệt đối không chạm `split="test"`):**
   - Dùng trực tiếp file **`eval/contexts_compare_dev60.jsonl`** đã có sẵn trên đĩa (đã kiểm chứng khớp `60` câu: `12/12 calc`, `16 policy`, `14 procedure`, `12 out_of_scope`, `6 multi_turn`; `Recall@5 = 70.83%`, `MRR = 0.5587`, `0` thay đổi pipeline/prompt/rules kể từ `9a677cf`). Không tái tạo lại để tránh lệch ngẫu nhiên từ Gemini query rewrite trên `multi_turn`.
2. **Chạy sinh & chấm cho `openai_compat/qwen4-35b-a3b-ud-iq4_xs`:**
   - `--stage generate --backend openai_compat --contexts eval/contexts_compare_dev60.jsonl --min-score 0.05 --enable-tools --cache eval/cache_generate_dev60_qwen4.jsonl --out eval/answers_compare_dev60_qwen4.jsonl`.
   - `--stage score --answers eval/answers_compare_dev60_qwen4.jsonl --judge gemini --max-rpm 8 --cache eval/cache_judge_dev60_qwen4_gemini.jsonl --chunk-max-tokens 300 --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 --out eval/reports/qwen4_dev60.md` *(truyền `--summary-out` / `--scored-items-out` vào thư mục scratch)*.
   - *(Tùy chọn chi phí thấp khi `L4` còn bật)*: chạy thêm 1 lượt chấm phụ trên `eval/answers_compare_gemini.jsonl` bằng `--judge openai_compat` (tắt thinking) để đo độ nhạy của LLM-judge.
   - Thực hiện hậu kiểm ngữ nghĩa thủ công cả **`12/12` câu `calc`**, tỷ lệ trích dẫn `[n]` trên `32` câu tri thức, và tỷ lệ từ chối OOS kết hợp (`n=12`) để so ngang hàng với Task 15 (`api_vs_local.md`).
3. **Thứ tự fallback VRAM & giới hạn Compute Units *(quyết định đề xuất)*:**
   - Nếu Colab Pro `L4` báo OOM: `UD-IQ4_XS` + `CTX_SIZE=16384` + `KV q8_0` → `KV q4_0` → `CTX_SIZE=8192` → `UD-IQ3_XXS` (khi đổi `QUANT`, `MODEL_ALIAS` tự đổi và **bắt buộc dùng tên file `--cache`/`--out` mới**).
   - **Ngân sách an toàn:** dừng và trao đổi lại nếu tổng thời gian bật GPU `L4` vượt **`60` phút** (hoặc vượt **`10` Compute Units**) mà chưa hoàn tất `dev-60`. Báo cáo ghi **số Compute Units thực tiêu thụ** quan sát trên Colab (chỉ quy đổi USD khi chủ dự án cung cấp đơn giá `$/CU`, không tự suy đoán).
4. **Đầu ra báo cáo & lưu ý bất đối xứng judge:**
   - Tạo **`eval/reports/api_vs_colab_qwen4.md`** (bảng 3 chiều: `gemini/gemini-3.5-flash-lite` vs `ollama/qwen2.5:7b-instruct` CPU vs `openai_compat/qwen4-35b-a3b-ud-iq4_xs` Colab Pro `L4`). **Nêu rõ 2 lưu ý phương pháp:** (1) *không so trực tiếp latency* giữa cloud API, Colab GPU + Cloudflare Tunnel, và CPU laptop; (2) **bất đối xứng judge ở Faithfulness** — `ollama` và `qwen4` dùng chung judge `gemini/gemini-3.5-flash-lite` (so ngang hàng trực tiếp), còn `gemini` ở Task 15 do `ollama/qwen2.5:7b-instruct` (7B Q4, chấm nghiêm khắc hơn) chấm.
   - Bổ sung **`docs/report.md` §19** tổng kết khả năng sử dụng `Qwen4-35B-A3B` cho `v1.1` (phục vụ dev/eval/judge nhanh hay demo GPU).
   - **Quy tắc dữ liệu Git:** Không commit `eval/contexts*.jsonl`, `eval/answers_*.jsonl`, `eval/cache*.jsonl`.

---

## 6. Phần để lại cho người triển khai (Left to the Builder)
- Cấu trúc tách hàm nội bộ bên trong `src/ctut_rag/llm/openai_compat.py` (miễn giữ đúng interface công khai và toàn bộ hành vi mục 5.3).
- Thiết kế các fixture mock JSON/SSE chi tiết trong `tests/llm/test_openai_compat.py` và các test tích hợp cho `eval/run_eval.py`, `eval/cache.py`, `src/ctut_rag/api/`.
- Văn phong trình bày chi tiết trong `eval/reports/api_vs_colab_qwen4.md` và `docs/report.md` §19 (giữ đúng mọi con số thực đo và lưu ý latency/chi phí).
