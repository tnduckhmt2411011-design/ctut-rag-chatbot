# v1.1 (Cụm 1) OpenAICompatibleClient & Colab Pro Qwen4-35B-A3B Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bổ sung adapter `OpenAICompatibleClient` không thêm phụ thuộc mới, tích hợp vào `Settings`/`api`/`docker-compose.yml`/`eval`, chuẩn hóa notebook Colab Pro `llama.cpp` cho `Qwen4-35B-A3B`, và chạy benchmark đối sánh 3 chiều trên `dev-60` (`seed=42`).

**Architecture:** Mở rộng hợp đồng dùng chung (`ToolCall.call_id`, `Message.tool_call_id`, `sanitize_error_detail` đa secret + `Bearer`, `CachingLLM.cache_params`) rồi xây `OpenAICompatibleClient` trên `httpx` (`follow_redirects=False`, máy trạng thái `_ThinkTagStreamFilter`), nối vào `Settings`/`api`/`eval/run_eval.py` (kèm chốt bảo vệ chấm cùng họ & resume lười), chuẩn hóa notebook Colab Pro `llama.cpp`, rồi kiểm thử live trên Colab Pro `L4`.

**Tech Stack:** Python 3.12, `httpx`, `pydantic-settings`, FastAPI, `pytest`, `ruff`, `llama.cpp` (`llama-server` CUDA), Cloudflare Quick Tunnel, `colab-mcp`.

**Spec:** `docs/superpowers/specs/2026-12-19-v1-1-openai-compat-colab-design.md`

## Global Constraints

- Python `>=3.12,<3.13`; **0 gói mới** và **0 gói GPU (`nvidia-`/`triton`/`cuda-`)** trong `uv.lock`; giữ tương thích Windows PowerShell 5.1 (`;`, `$env:PYTHONUTF8="1"`).
- Toàn bộ unit/integration test mới chạy **100% offline** bằng `httpx.MockTransport`; giữ nguyên **359 passed** của `v1.0.0` và **100% mã băm SHA-256 cache JSONL cũ** của Gemini/Ollama.
- Tuyệt đối không chạm `split="test"` (`48` câu), `data/manifest.csv`, retriever (`e5-small`/`BM25`/`mmarco-mMiniLMv2`), `min_score=0.05`, `rules/*.yaml`, prompt hệ thống/prompt judge, hay `eval/compare.py`.
- Không đọc, in, stage hoặc commit `.env`, `GEMINI_API_KEY`, `OPENAI_COMPAT_API_KEY`, `LLAMA_API_KEY`, `HANDOFF.md`, `eval/{contexts,answers_,cache}*.jsonl`; không mở tunnel công khai thiếu `LLAMA_API_KEY` (`len >= 16`) hoặc bật WebUI.
- Tên gọi chuẩn trong báo cáo: **Self-hosted Open-weight LLM trên GPU đám mây Colab Pro** (không gọi là "local offline 100% nội bộ"); chạy tách tiến trình trên máy dev 16 GB RAM, kiểm tra `PORT_3000/6333/8000 = 0` trước khi chạy test/eval.
- Nhánh làm việc khi triển khai: `feat/v1-1-openai-compat-colab` (tạo từ `main` @ `becde78`).

## Review Focus

1. Thẻ `<think>...</think>` bị cắt từng 1 ký tự qua SSE, chứa `<` nội bộ (`3.2 < 3.6`), thẻ `</think>\n\n` lẻ, hoặc kết thúc bằng `"GPA < t"` — phải xả trọn `"GPA < t"` tại EOF, xóa khoảng trắng đầu sau `<think>` ở đầu, không lọt suy luận, và khởi tạo filter mới khi retry trước token đầu (Task 3: `test_openai_compat_stream_think_filter_edge_cases_and_retry_reset`).
2. Lộ `OPENAI_COMPAT_API_KEY` hoặc `Authorization: Bearer ...` qua URL có userinfo/query/fragment, HTTP `302` redirect, log lỗi không truyền `secret` (`pipeline.py:365`), hoặc `_log_llm_error()` — phải từ chối URL ngay lúc khởi tạo, đặt `follow_redirects=False`, và che đa secret dài nhất trước + regex `(?i)\bBearer\s+\S+` trước khi cắt `max_len` (Task 1: `test_sanitize_error_detail_redacts_bearer_and_multiple_secrets_longest_first`; Task 2: `test_chat_logs_redact_openai_compat_api_key_and_bearer_token`; Task 3: `test_openai_compat_rejects_url_credentials_disables_redirects_and_redacts_errors`).
3. Ép kiểu `bool` ngầm của Pydantic v2 (`True`/`False` → `1`/`0`) hoặc chuỗi `"none"`/`"   "` trên `OPENAI_COMPAT_*` — phải từ chối `bool` trên `temperature`/`max_tokens`/`timeout`, từ chối `openai_compat_model` rỗng/khoảng trắng, và chuẩn hóa `"none"`/rỗng → `None` cho `temperature` và `max_tokens` (Task 2: `test_openai_compat_settings_reject_booleans_and_normalize_none`).
4. Va chạm `call_id` dự phòng `call_1` với `call_id` thật qua nhiều vòng tool, `role="tool"` mồ côi, hoặc lịch sử chứa tool turn khi gọi `generate(..., tools=None)` / `stream()` — phải sinh ID không trùng, gửi `"content": None` khi assistant có `tool_calls` và text rỗng, ném `LLMError` cho `role="tool"` mồ côi, và làm phẳng lịch sử tool khi `tools` rỗng (Task 3: `test_openai_compat_tool_call_id_collision_orphan_and_flattening`).
5. Bỏ lọt chấm cùng họ (`qwen`↔`qwen`, `gemini`↔`gemini`), trộn nhiều `generator` khi score, lệch `generator` khi resume file đã đủ 100% câu, hoặc lệch mã băm cache trên `_LazyJudgeClient("openai_compat")` khi hit cache 100% — phải ném `ValueError` mà không gọi `make_client()`, và khớp `cache_params={"temperature": 0.0, "max_tokens": 64}` (Task 1: `test_cache_key_backward_compatible_and_sensitive_to_cache_params`; Task 4: `test_eval_openai_compat_cross_family_guard_resume_and_lazy_judge_cache_parity`).

## File Map

| File | Action | Responsibility |
|---|---|---|
| `src/ctut_rag/llm/base.py` | Modify | Mở rộng `ToolCall.call_id`, `Message.tool_call_id`, `sanitize_error_detail`, `validate_http_url`, `build_http_client`, `make_client` |
| `src/ctut_rag/generation/pipeline.py` | Modify | Truyền `tool_call_id=call.call_id` trong `_generate_with_tools` |
| `eval/cache.py` | Modify | Serialize có điều kiện `call_id`/`tool_call_id`/`cache_params`, giữ nguyên SHA-256 cũ |
| `src/ctut_rag/config.py` | Modify | Thêm 6 trường `openai_compat_*`, mở rộng `llm_backend`, validator `mode="before"` |
| `src/ctut_rag/api/main.py` | Modify | Che cả `gemini_api_key` & `openai_compat_api_key`; đặt `openai_compat_api_key=None` mặc định trong `create_app()` |
| `.env.example`, `docker-compose.yml` | Modify | Khai báo 6 biến `OPENAI_COMPAT_*` (giữ mặc định `LLM_BACKEND=gemini`) |
| `src/ctut_rag/llm/openai_compat.py` | Create | `OpenAICompatibleClient` + `_ThinkTagStreamFilter` dựa trên `httpx` |
| `src/ctut_rag/llm/__init__.py` | Modify | Export `OpenAICompatibleClient` |
| `eval/run_eval.py` | Modify | Hỗ trợ `openai_compat` ở CLI/stage, sửa `_detect_backend`, resume lười, `_LazyJudgeClient.cache_params`, chặn chấm cùng họ |
| `notebooks/colab_qwen4_35b_a3b_rag.ipynb` | Create | Notebook Colab Pro `llama.cpp` chuẩn hóa RAG & bảo mật |
| `tests/llm/test_openai_compat.py`, `tests/test_colab_notebook.py` | Create | Test offline `OpenAICompatibleClient` và test cấu trúc/bảo mật notebook |
| `tests/llm/test_clients.py`, `tests/generation/test_tool_calling.py`, `tests/eval/test_cache.py`, `tests/test_config.py`, `tests/api/test_chat_endpoint.py`, `tests/test_deploy_config.py`, `tests/eval/test_run_eval_stages.py` | Modify | Bổ sung test hồi quy & khóa chặt 5 điểm `Review Focus` |
| `eval/reports/api_vs_colab_qwen4.md`, `docs/report.md` | Create / Modify | Báo cáo đối sánh 3 chiều và mục §19 sau pha live Colab Pro `L4` |

---

### Task 1: Shared LLM Contracts, Redaction & Cache Parity

**Files:**
- Modify: `src/ctut_rag/llm/base.py:32-122`
- Modify: `src/ctut_rag/generation/pipeline.py:515-521`
- Modify: `eval/cache.py:12-144`
- Test: `tests/llm/test_clients.py`, `tests/generation/test_tool_calling.py`, `tests/eval/test_cache.py`

**Interfaces:**
- Consumes: chữ ký hiện tại của `ToolCall`, `Message`, `sanitize_error_detail`, `validate_http_url`, `build_http_client`, `RagPipeline._generate_with_tools`, `CachingLLM`.
- Produces:
  - `ToolCall(name: str, arguments: dict[str, Any], thought_signature: str | None = None, call_id: str | None = None)`
  - `Message(role: Role, content: str, name: str | None = None, tool_calls: list[ToolCall] = ..., tool_call_id: str | None = None)`
  - `validate_http_url(url: str, *, name: str = "base_url", forbid_credentials_or_query: bool = False) -> str`
  - `sanitize_error_detail(text: str, *, secret: str | None = None, secrets: Sequence[str | None] | None = None, max_len: int = 300) -> str`
  - `build_http_client(*, timeout: float, transport: httpx.BaseTransport | None, client: httpx.Client | None, follow_redirects: bool = False) -> tuple[httpx.Client, bool]`
  - `CachingLLM.cache_key(...)`: thêm `"cache_params"` vào dict hash **chỉ khi** `getattr(self.inner, "cache_params", None)` là `Mapping` không rỗng.

- [ ] **Step 1: Tạo nhánh làm việc và viết các bài test thất bại**

Tạo nhánh:
```powershell
git checkout -b feat/v1-1-openai-compat-colab
```

Thêm các test sau:
- `tests/llm/test_clients.py`:
  - `test_sanitize_error_detail_redacts_bearer_and_multiple_secrets_longest_first()`:
    ```python
    raw = "err Authorization: Bearer " + ("x" * 20) + " key=sk-short-plus-long key=sk-short"
    out = sanitize_error_detail(
        raw,
        secret="sk-short",
        secrets=["sk-short-plus-long", None, ""],
        max_len=45,
    )
    assert "x" * 10 not in out
    assert "Bearer [REDACTED]" in out
    assert "sk-short-plus-long" not in out
    assert "sk-short" not in out
    assert "-plus-long" not in out
    ```
    (Chạy thêm case không truyền `secret` để khóa chặt caller kiểu `pipeline.py:365`, và assert regex `(?i)\bBearer\s+\S+` bắt cả chữ thường `"bearer tok-123"` trước khi cắt `max_len`.)
  - `test_validate_http_url_forbids_credentials_and_query()`:
    - Với `forbid_credentials_or_query=True`: assert `pytest.raises(ValueError)` cho `https://u:p@host.example/v1`, `https://host.example/v1?api_key=abc`, `https://host.example/v1#frag`, `https://@host.example/v1`, `https://host.example/v1?`; assert chấp nhận `https://demo.trycloudflare.com/v1/` → `"https://demo.trycloudflare.com/v1"`.
    - Mặc định `forbid_credentials_or_query=False` giữ nguyên hành vi cũ.
- `tests/generation/test_tool_calling.py`:
  - `test_pipeline_propagates_tool_call_id_into_tool_message()`: mock `llm.generate` trả `ToolCall(name="compute_gpa", arguments=..., call_id="call_abc")` ở lượt 1, bắt `messages` ở lượt 2 và assert `tool_msg.role == "tool"` có `tool_msg.tool_call_id == "call_abc"`.
- `tests/eval/test_cache.py`:
  - `test_cache_key_backward_compatible_and_sensitive_to_cache_params(tmp_path)`:
    - Assert `CachingLLM.cache_key([Message(role="user", content="Hi")])` trên `RecordingLLM("gemini/m")` (không có `call_id`, `tool_call_id`, `cache_params`) bằng đúng `hashlib.sha256(json.dumps({"model_id": "gemini/m", "messages": [{"role": "user", "content": "Hi", "name": None, "tool_calls": []}], "tools": []}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()`.
    - Assert key đổi khi `ToolCall.call_id` hoặc `Message.tool_call_id` khác `None`, và đổi khi `inner.cache_params` là `{"temperature": 0.2, "max_tokens": 1536}` vs `{"temperature": 0.0, "max_tokens": 64}` (nhưng không đổi khi `cache_params` là `None` hoặc `{}`).
    - Assert round-trip `_serialize_response`/`_deserialize_response`: `call_id=" call_9 "` → `"call_9"`; `call_id=""`, `"   "`, `123` → `None`; không ghi khóa `"call_id"` khi `None`.

- [ ] **Step 2: Chạy test xác nhận FAIL**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/llm/test_clients.py::test_sanitize_error_detail_redacts_bearer_and_multiple_secrets_longest_first tests/llm/test_clients.py::test_validate_http_url_forbids_credentials_and_query tests/generation/test_tool_calling.py::test_pipeline_propagates_tool_call_id_into_tool_message tests/eval/test_cache.py::test_cache_key_backward_compatible_and_sensitive_to_cache_params -v
```
Expected: FAIL (`TypeError` / `AssertionError` do thiếu tham số `secrets`, `forbid_credentials_or_query`, `call_id`, `tool_call_id`, `cache_params`).

- [ ] **Step 3: Cài đặt tối thiểu ở `base.py`, `pipeline.py`, `eval/cache.py`**

- `src/ctut_rag/llm/base.py`:
  - Thêm `call_id: str | None = None` ở cuối `ToolCall`, `tool_call_id: str | None = None` ở cuối `Message`.
  - Mở rộng `validate_http_url(..., forbid_credentials_or_query: bool = False)` kiểm tra `parsed.username`, `parsed.password`, `parsed.query`, `parsed.fragment`, và ký tự `?`, `#`, `@` trong `parsed.netloc` / URL thô sau `strip()` (tránh trường hợp query/fragment rỗng).
  - Mở rộng `sanitize_error_detail(text, *, secret=None, secrets=None, max_len=300)`: gom `secret` và `secrets` khác rỗng, loại trùng, sắp xếp giảm dần theo `len`, thay bằng `"[REDACTED]"`, áp regex `re.compile(r"(?i)\bBearer\s+\S+")` → `"Bearer [REDACTED]"`, **rồi mới** cắt `max_len`.
  - Mở rộng `build_http_client(..., follow_redirects: bool = False)` truyền `follow_redirects=follow_redirects` vào `httpx.Client(...)`.
- `src/ctut_rag/generation/pipeline.py:515-521`: truyền `tool_call_id=call.call_id` khi tạo `Message(role="tool", ...)`.
- `eval/cache.py`:
  - Helper `_clean_call_id(value: Any) -> str | None` chỉ trả `value.strip()` nếu `isinstance(value, str) and value.strip()`.
  - `_serialize_message`: chỉ thêm `"call_id"` vào tool call dict khi `tc.call_id is not None`; chỉ thêm `"tool_call_id"` vào message dict khi `msg.tool_call_id is not None`.
  - `_serialize_response`: chỉ thêm `"call_id"` khi `tc.call_id is not None`; `_deserialize_response`: gán `call_id=_clean_call_id(tc.get("call_id"))`.
  - `CachingLLM.cache_key`: nếu `isinstance(cache_params, Mapping) and cache_params`, gán `payload["cache_params"] = dict(cache_params)`.

- [ ] **Step 4: Chạy test xác nhận PASS**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/llm/test_clients.py tests/generation/test_tool_calling.py tests/eval/test_cache.py -v
```
Expected: PASS (toàn bộ test cũ + 4 test mới xanh).

- [ ] **Step 5: Commit**

```powershell
git add src/ctut_rag/llm/base.py src/ctut_rag/generation/pipeline.py eval/cache.py tests/llm/test_clients.py tests/generation/test_tool_calling.py tests/eval/test_cache.py; git commit -m "feat(llm): add call_id, multi-secret bearer redaction, and cache_params parity"
```

---

### Task 2: `Settings`, API Secret Redaction & Deploy Config Wiring

**Files:**
- Modify: `src/ctut_rag/config.py:29-67`
- Modify: `src/ctut_rag/api/main.py:224-237,269-273`
- Modify: `.env.example:17-24`
- Modify: `docker-compose.yml:29-43`
- Test: `tests/test_config.py`, `tests/api/test_chat_endpoint.py`, `tests/test_deploy_config.py`

**Interfaces:**
- Consumes: `sanitize_error_detail(text, *, secrets=...)` từ Task 1.
- Produces:
  - `Settings.llm_backend: Literal["gemini", "ollama", "openai_compat"] = "gemini"`
  - `Settings.openai_compat_url: str | None = None`
  - `Settings.openai_compat_api_key: str | None = None`
  - `Settings.openai_compat_model: str = "qwen4-35b-a3b-ud-iq4_xs"`
  - `Settings.openai_compat_temperature: float | None = Field(default=0.2, ge=0.0, le=2.0, allow_inf_nan=False)`
  - `Settings.openai_compat_max_tokens: int | None = Field(default=1536, ge=1)`
  - `Settings.openai_compat_timeout: float = Field(default=95.0, gt=0.0, allow_inf_nan=False)`

- [ ] **Step 1: Viết các test thất bại**

- `tests/test_config.py`:
  - Thêm 6 khóa `OPENAI_COMPAT_URL`, `OPENAI_COMPAT_API_KEY`, `OPENAI_COMPAT_MODEL`, `OPENAI_COMPAT_TEMPERATURE`, `OPENAI_COMPAT_MAX_TOKENS`, `OPENAI_COMPAT_TIMEOUT` vào `ENV_KEYS`.
  - `test_openai_compat_settings_defaults_env_override_and_env_example(monkeypatch)`: kiểm tra mặc định khớp spec §5.2 (`llm_backend="gemini"`, `openai_compat_url=None`, `openai_compat_api_key=None`, `openai_compat_model="qwen4-35b-a3b-ud-iq4_xs"`, `openai_compat_temperature=0.2`, `openai_compat_max_tokens=1536`, `openai_compat_timeout=95.0`), override từ env (`LLM_BACKEND=openai_compat`, `OPENAI_COMPAT_URL`, ...), và `Settings(_env_file=Path(".env.example"))` nạp sạch 6 khóa với `llm_backend="gemini"` và `openai_compat_url is None` / `openai_compat_api_key is None`.
  - `test_openai_compat_settings_reject_booleans_and_normalize_none(monkeypatch)`:
    - Assert `pytest.raises(ValidationError)` với `openai_compat_temperature=True`, `openai_compat_max_tokens=False`, `openai_compat_timeout=True`, `openai_compat_temperature=2.5`, `openai_compat_temperature=float("nan")`, `openai_compat_max_tokens=0`, `openai_compat_timeout=0.0`, `openai_compat_model="   "`.
    - Assert chuẩn hóa về `None` cho `openai_compat_max_tokens` với `""`, `"   "`, `"none"`, `"NONE"`; cho `openai_compat_temperature` với `"none"`, `"NONE"`; cho `openai_compat_url` / `openai_compat_api_key` với `"   "`.
    - Assert `openai_compat_model="  my-model  "` → `"my-model"`.
- `tests/api/test_chat_endpoint.py`:
  - `test_chat_logs_redact_openai_compat_api_key_and_bearer_token(caplog)`: cấu hình `Settings(_env_file=None, gemini_api_key="AIza-GEM-111", openai_compat_api_key="oc-secret-222222")`, cho `FakeLLM` ném `LLMError("fail oc-secret-222222 AIza-GEM-111 Authorization: Bearer tok-leak-333", status_code=503)`, assert HTTP `503` và cả 3 bí mật đều không xuất hiện trong `caplog.text`.
  - `test_create_app_default_settings_do_not_inherit_host_openai_compat_key(monkeypatch)`: đặt `OPENAI_COMPAT_API_KEY="host-secret-999"`, gọi `create_app(pipeline=...)`, kiểm tra lỗi log từ `_log_llm_error` hay settings mặc định không giữ key host (kiểm tra `settings` truyền vào hoặc assert `Settings(_env_file=None, ..., openai_compat_api_key=None)` qua spy trên `ctut_rag.api.main.Settings`).
- `tests/test_deploy_config.py`:
  - Mở rộng `test_dockerfiles_and_compose_meet_task16_requirements()` assert `services["api"]["environment"]` chứa đủ 6 khóa `OPENAI_COMPAT_URL`, `OPENAI_COMPAT_API_KEY`, `OPENAI_COMPAT_MODEL`, `OPENAI_COMPAT_TEMPERATURE`, `OPENAI_COMPAT_MAX_TOKENS`, `OPENAI_COMPAT_TIMEOUT`.

- [ ] **Step 2: Chạy test xác nhận FAIL**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/test_config.py tests/api/test_chat_endpoint.py::test_chat_logs_redact_openai_compat_api_key_and_bearer_token tests/api/test_chat_endpoint.py::test_create_app_default_settings_do_not_inherit_host_openai_compat_key tests/test_deploy_config.py -v
```
Expected: FAIL (`AttributeError`/`ValidationError`/`AssertionError` do chưa có trường `openai_compat_*` và khóa compose).

- [ ] **Step 3: Cài đặt `Settings`, `_log_llm_error`, `create_app`, `.env.example`, `docker-compose.yml`**

- `src/ctut_rag/config.py`:
  - Đổi `llm_backend: Literal["gemini", "ollama", "openai_compat"] = "gemini"`.
  - Thêm 6 trường `openai_compat_*` theo exact defaults ở block `Produces`.
  - Mở rộng `_blank_str_to_none` cho `openai_compat_url`, `openai_compat_api_key`.
  - Thêm validator `mode="before"`: từ chối `isinstance(value, bool)` trên `openai_compat_temperature`, `openai_compat_max_tokens`, `openai_compat_timeout`; chuẩn hóa `""`/`"none"` (case-insensitive) → `None` cho `openai_compat_max_tokens`, và `"none"` (case-insensitive) → `None` cho `openai_compat_temperature`; strip và ném `ValueError` nếu `openai_compat_model` rỗng/chỉ khoảng trắng.
- `src/ctut_rag/api/main.py`:
  - `_log_llm_error`: truyền `secrets=(settings.gemini_api_key, settings.openai_compat_api_key)` (nếu `settings is not None`) vào `sanitize_error_detail(...)`.
  - `create_app` dòng 272: thêm `openai_compat_api_key=None`.
- `.env.example`: thêm block chú thích `OPENAI_COMPAT_*` (giữ `LLM_BACKEND=gemini`, ghi cảnh báo `LLAMA_API_KEY` qua env và không gửi key qua `http://` không phải loopback).
- `docker-compose.yml`: truyền 6 biến `OPENAI_COMPAT_*` vào `services.api.environment` (mặc định rỗng cho URL/KEY, `qwen4-35b-a3b-ud-iq4_xs`, `0.2`, `1536`, `95.0`).

- [ ] **Step 4: Chạy test xác nhận PASS**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/test_config.py tests/api/test_chat_endpoint.py tests/test_deploy_config.py -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/ctut_rag/config.py src/ctut_rag/api/main.py .env.example docker-compose.yml tests/test_config.py tests/api/test_chat_endpoint.py tests/test_deploy_config.py; git commit -m "feat(config): add openai_compat settings, compose env wiring, and API key redaction"
```

---

### Task 3: `OpenAICompatibleClient`, `_ThinkTagStreamFilter` & `make_client("openai_compat")`

**Files:**
- Create: `src/ctut_rag/llm/openai_compat.py`
- Modify: `src/ctut_rag/llm/base.py:124-137`
- Modify: `src/ctut_rag/llm/__init__.py:1-25`
- Test: Create `tests/llm/test_openai_compat.py`

**Interfaces:**
- Consumes: Task 1 (`ToolCall.call_id`, `Message.tool_call_id`, `validate_http_url(..., forbid_credentials_or_query=True)`, `build_http_client(..., follow_redirects=False)`, `sanitize_error_detail`, `optional_int`) và Task 2 (`Settings.openai_compat_*`).
- Produces:
  - `OpenAICompatibleClient(base_url: str, model: str = "qwen4-35b-a3b-ud-iq4_xs", *, api_key: str | None = None, timeout: float = 95.0, temperature: float | None = 0.2, max_tokens: int | None = 1536, max_retries: int = 2, backoff_base_s: float = 1.0, max_retry_delay_s: float = 30.0, strip_thinking: bool = True, sleep_fn: Callable[[float], None] = time.sleep, transport: httpx.BaseTransport | None = None, client: httpx.Client | None = None)`
    - `.model_id -> str`: `f"openai_compat/{self._model}"`
    - `.cache_params -> dict[str, int | float]`: các khóa không-`None` trong `{"temperature": ..., "max_tokens": ...}`
    - `.generate(messages: list[Message], tools: list[ToolSpec] | None = None) -> LLMResponse`
    - `.stream(messages: list[Message]) -> Iterator[str]`
    - `.close()`, `__enter__`, `__exit__`
  - `_ThinkTagStreamFilter(strip_thinking: bool = True)` với `feed(text: str) -> str` và `finish() -> str`
  - Export `OpenAICompatibleClient` tại `ctut_rag.llm.__all__`
  - `make_client(settings, backend="openai_compat") -> OpenAICompatibleClient` (fail-fast `LLMError` khi thiếu `openai_compat_url` hoặc `openai_compat_model.strip()` rỗng)

- [ ] **Step 1: Viết `tests/llm/test_openai_compat.py` (tất cả test thất bại)**

Phủ 8 test bắt buộc với `httpx.MockTransport`:
1. `test_openai_compat_url_normalization_and_headers()`:
   - `https://demo.trycloudflare.com` → `/v1/chat/completions`
   - `https://demo.trycloudflare.com/v1/` → `/v1/chat/completions`
   - `https://custom.example/v1beta/openai/chat/completions` → giữ nguyên
   - Có `api_key` gửi `Authorization: Bearer <key>`; không có `api_key` thì không có header `Authorization`.
   - Kiểm tra `isinstance(client, LLMClient)` và `client.cache_params == {"temperature": 0.2, "max_tokens": 1536}` (và `{}` khi cả 2 là `None`).
2. `test_openai_compat_rejects_url_credentials_disables_redirects_and_redacts_errors(caplog)`:
   - Từ chối URL có userinfo/query/fragment (`ValueError`).
   - Ghi warning (không chứa key) khi `api_key` gửi qua `http://remote.example` (không cảnh báo với `127.0.0.1`/`localhost`/`::1`).
   - Phản hồi HTTP `302` → `LLMError` (không follow redirect sang host thứ hai).
   - Lỗi HTTP & `httpx.ConnectError` chứa `api_key` và `Bearer ...` → `LLMError` với `exc.__cause__ is None` và đã che bí mật.
3. `test_openai_compat_generate_text_usage_null_content_and_think_strip()`:
   - `content: null` → `text == ""`; `reasoning_content` / `reasoning` bị bỏ qua; `<think>nội bộ</think>\n\nTrả lời [1].` → `"Trả lời [1]."`; `<think>` không đóng bị cắt bỏ; `</think>` lẻ bị loại bỏ; `usage` không phải dict bỏ qua an toàn; `completion_tokens_details.reasoning_tokens` → `thinking_tokens` (bỏ qua `bool`); `finish_reason=" CONTENT_FILTER "` / `"error"` → `LLMError`.
   - Cả `text == ""` lẫn `tool_calls == []` vẫn trả `LLMResponse(text="", ...)`.
4. `test_openai_compat_tool_call_id_collision_orphan_and_flattening()`:
   - Lượt assistant có 1 `tool_call` thật `id="call_1"` và 1 `tool_call` thiếu `id` → ID dự phòng không được trùng `"call_1"` (kiểm tra trên toàn bộ hội thoại nhiều vòng).
   - `assistant` có `tool_calls` và `content=""` gửi JSON `"content": None`; `role="tool"` không truyền `tool_call_id` khớp theo hàng đợi FIFO; `role="tool"` mồ côi → `LLMError`.
   - `function.arguments` chấp nhận chuỗi JSON, dict, `null`/`""` → `{}`; sai JSON hoặc list → `LLMError`.
   - Khi `tools=None` hoặc `[]`: lịch sử `assistant.tool_calls` và `role="tool"` được làm phẳng thành văn bản thuần.
5. `test_openai_compat_stream_sse_usage_only_inline_error_and_truncation()`:
   - Chấp nhận `data:` không khoảng trắng và sự kiện nhiều dòng `data:`; bỏ qua comment `: ping` và frame `"choices": []` usage-only; kiểm tra `{"error": ...}` **trước** `choices` → `LLMError`; `delta.content: null` → bỏ qua; `finish_reason="content_filter"` → `LLMError`; stream kết thúc thiếu cả `[DONE]` lẫn `finish_reason` hợp lệ → `LLMError`; chỉ thấy `finish_reason="stop"` vẫn kết thúc sạch.
6. `test_openai_compat_stream_think_filter_edge_cases_and_retry_reset()`:
   - Phủ đủ từng ca: `"GPA < 2.0"`, `"<table"`, kết thúc `"GPA < t"` (không mất ký tự tại EOF), `"<think>3.2 < 3.6</think>\n\nTheo Điều 9"`, thẻ tách từng **1 ký tự** qua SSE, `"</think>\n\nTheo Điều 9"` (thẻ đóng lẻ), `<think>chỉ suy luận</think>` (trả về rỗng, không yield khoảng trắng), và giả lập lỗi transport giữa khối `<think>` chưa đóng ở lần thử 1 (chưa yield token hiển thị) → lần thử 2 dùng `_ThinkTagStreamFilter` mới và xuất sạch `"Kết quả đúng [1]."`.
7. `test_openai_compat_retry_policy_skips_524_and_honors_retry_after()`:
   - Retry cho `{429, 502, 503, 504}` và `(TimeoutException, NetworkError, RemoteProtocolError)`; **KHÔNG** retry HTTP `524` (đúng 1 request, ném `LLMError` với `status_code=524`); tuân thủ `Retry-After` (số giây và HTTP-date) trong giới hạn `max_retry_delay_s=30.0`, vượt trần ném lỗi ngay.
8. `test_make_client_openai_compat_and_missing_config_fail_fast()`:
   - `make_client(cfg, backend="openai_compat")` trả `OpenAICompatibleClient` với đúng `model_id`, `cache_params`.
   - Thiếu `openai_compat_url` hoặc `openai_compat_model="   "` → ném `LLMError`.

- [ ] **Step 2: Chạy test xác nhận FAIL**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/llm/test_openai_compat.py -v
```
Expected: FAIL (`ModuleNotFoundError: No module named 'ctut_rag.llm.openai_compat'`).

- [ ] **Step 3: Cài đặt `openai_compat.py`, cập nhật `base.py` và `__init__.py`**

- `src/ctut_rag/llm/openai_compat.py`:
  - Khởi tạo kiểm tra `validate_http_url(base_url, forbid_credentials_or_query=True)`, chuẩn hóa 3 dạng path URL (`/chat/completions`, `/v1`, gốc), `build_http_client(..., follow_redirects=False)`, cảnh báo log (không chứa key) khi `api_key` gửi qua `http://` không phải loopback (`localhost`/`127.0.0.1`/`::1`).
  - Tham khảo `_retry_delay` từ `src/ctut_rag/llm/gemini.py:118-145`; validate `model.strip()` khác rỗng, `max_retries >= 0`, `backoff_base_s`/`max_retry_delay_s` hữu hạn; hằng `_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})`, `_BLOCKING_FINISH_REASONS = frozenset({"content_filter", "error"})`.
  - `_build_payload`: làm phẳng tool history khi `not tools`; quét trước `used_ids` gồm mọi `tc.call_id` đã chuẩn hóa trong `messages`, sinh ID dự phòng `call_{n}` không đụng `used_ids`, đưa mọi ID của lượt `assistant.tool_calls` vào hàng đợi FIFO; ném `LLMError` nếu `role="tool"` mồ côi; `"content": msg.content if msg.content else None` cho `assistant` có `tool_calls`.
  - `generate`: kiểm tra `isinstance(usage, dict)` và `isinstance(details, dict)` trước khi đọc `optional_int(...)`; `stream`: validate eager (`_ensure_open()`, `_build_payload(..., tools=None, stream=True)`) trước khi trả generator.
  - `_ThinkTagStreamFilter`:
    - `not in_think`: giữ hậu tố từ vị trí `<` cuối cùng nếu còn là tiền tố (case-insensitive) của `<think>` hoặc `</think>`; khi `emitted_visible == False` sau khi cắt thẻ think thì bỏ qua whitespace đầu; tại `finish()` xả toàn bộ buffer còn lại.
    - `in_think`: bỏ qua nội dung cho tới `</think>` (chỉ giữ tối đa `len("</think>") - 1` ký tự cuối để `<` / `</` nội bộ không làm lệch trạng thái); tại `finish()` hủy bỏ buffer.
    - Khởi tạo instance `_ThinkTagStreamFilter` mới trong từng vòng retry của `_iter_stream()`.
  - Tái dùng logic `_strip_think_text` (cùng filter cho `generate()` để đồng nhất 100% giữa non-stream và stream).
  - Mọi `except httpx.HTTPError` đều `raise LLMError(...) from None` sau khi `sanitize_error_detail(..., secret=self._api_key)`.
- `src/ctut_rag/llm/base.py:124-137`: thêm nhánh `selected == "openai_compat"` kiểm tra fail-fast `settings.openai_compat_url` & `settings.openai_compat_model.strip()`, khởi tạo `OpenAICompatibleClient`.
- `src/ctut_rag/llm/__init__.py`: import và đưa `"OpenAICompatibleClient"` vào `__all__`.

- [ ] **Step 4: Chạy toàn bộ test LLM xác nhận PASS**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/llm/ -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/ctut_rag/llm/openai_compat.py src/ctut_rag/llm/base.py src/ctut_rag/llm/__init__.py tests/llm/test_openai_compat.py; git commit -m "feat(llm): implement OpenAICompatibleClient with streaming think-tag filter and security guards"
```

---

### Task 4: `eval/run_eval.py` Integration, Lazy Resume & Cross-Family Judge Guard

**Files:**
- Modify: `eval/run_eval.py:49-53,349-447,490-492,806-808,903-1035,1274-1407,1556-1557,1648-1662`
- Test: `tests/eval/test_run_eval_stages.py`

**Interfaces:**
- Consumes: Task 1 (`CachingLLM.cache_params`), Task 2 (`Settings.openai_compat_*`), Task 3 (`OpenAICompatibleClient`, `make_client`).
- Produces:
  - `_VALID_BACKENDS = ("gemini", "ollama", "openai_compat")`
  - `_detect_backend(generator: str, explicit_backend: str | None = None) -> str`
  - `_expected_model_id(backend: str, cfg: Settings) -> str`
  - `_model_family(model_id: str) -> str | None` (`"qwen"`, `"gemini"`, hoặc `None`)
  - `_base_model_name(model_id: str) -> str` (bỏ prefix `backend/` và `models/`, lower/strip)
  - `_LazyJudgeClient.cache_params -> dict[str, int | float] | None` (`{"temperature": 0.0, "max_tokens": 64}` cho `"openai_compat"`, `None` cho `"gemini"`/`"ollama"`)

- [ ] **Step 1: Viết các test thất bại trong `tests/eval/test_run_eval_stages.py`**

- `test_detect_backend_distinguishes_openai_compat_qwen_from_ollama()`:
  - `_detect_backend("openai_compat/qwen4-35b-a3b-ud-iq4_xs") == "openai_compat"`
  - `_detect_backend("ollama/qwen2.5:7b-instruct") == "ollama"`
  - `_detect_backend("gemini/gemini-3.5-flash-lite") == "gemini"`
  - `_detect_backend("custom-model", "openai_compat") == "openai_compat"`
- `test_eval_openai_compat_cross_family_guard_resume_and_lazy_judge_cache_parity(tmp_path, monkeypatch)`:
  1. `run_score_stage` từ chối `openai_compat/qwen4-35b-a3b-ud-iq4_xs` chấm bởi `ollama/qwen2.5:7b-instruct` (khác backend nhưng cùng họ `qwen` → `ValueError`); từ chối `gemini/...` chấm bởi `openai_compat/gemini-2.5-flash` (cùng họ `gemini`); từ chối 2 backend khác nhau cùng base model name.
  2. `run_score_stage` từ chối file answers trộn 2 `generator` khác nhau cùng `generator_backend` (`ValueError`, không âm thầm lấy `most_common(1)`).
  3. `run_generate_stage` trên file answers đã hoàn tất 100% (`pending == []`) nhưng `row["generator"]` khác `expected_model_id` → ném `ValueError` mà **không gọi `make_client()`** (monkeypatch fail if called).
  4. `_LazyJudgeClient("openai_compat", cfg)` với `openai_compat_model="   "` fail-fast `LLMError`; với `openai_compat_url=None` và `openai_compat_model="qwen4-35b-a3b-ud-iq4_xs"`:
     - Khi cache miss → `_get_inner()` ném `LLMError`.
     - Khi cache JSONL đã có bản ghi từ `CachingLLM` bọc `OpenAICompatibleClient(..., temperature=0.0, max_tokens=64)` → gọi `run_score_stage(..., settings=cfg)` đạt **100% cache hit** mà không khởi tạo HTTP client (`monkeypatch` cấm tạo `OpenAICompatibleClient`).
  5. `build_arg_parser()` chấp nhận `"openai_compat"` cho `--backend`, `--judge`, và `--rewrite-backend`.

- [ ] **Step 2: Chạy test xác nhận FAIL**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/eval/test_run_eval_stages.py::test_detect_backend_distinguishes_openai_compat_qwen_from_ollama tests/eval/test_run_eval_stages.py::test_eval_openai_compat_cross_family_guard_resume_and_lazy_judge_cache_parity -v
```
Expected: FAIL (`AssertionError` `"ollama" != "openai_compat"`, `ValueError` backend không hợp lệ).

- [ ] **Step 3: Cài đặt thay đổi trong `eval/run_eval.py`**

- Thêm `_VALID_BACKENDS = ("gemini", "ollama", "openai_compat")` và thay toàn bộ `("gemini", "ollama")` trong stage checks & `build_arg_parser()`.
- `_detect_backend`: kiểm tra `explicit_backend` trước, rồi `openai_compat/`, `gemini/`/`gemini-`, `ollama/`/`"qwen" in lower`.
- `_expected_model_id(backend, cfg)`: trả `llm.model_id` nếu được tiêm, còn lại trả theo `cfg` (`gemini/...`, `ollama/...`, `openai_compat/...` — ném `LLMError` nếu `openai_compat_model.strip()` rỗng).
- `run_generate_stage`: khi `existing_rows` không rỗng, tính `expected_model_id` **trước `if pending:`** và ném `ValueError` nếu `row["generator"]` khác `expected_model_id`.
- `_LazyJudgeClient`:
  - Kiểm tra `openai_compat_model.strip()` khác rỗng (`LLMError` nếu rỗng).
  - `model_id` trả `f"openai_compat/{self._cfg.openai_compat_model.strip()}"` khi `_backend == "openai_compat"`.
  - `@property def cache_params`: trả `{"temperature": 0.0, "max_tokens": 64}` khi `_backend == "openai_compat"`, ngược lại `None`.
  - `_get_inner()`: nếu `_backend == "openai_compat"`, fail-fast `LLMError` khi thiếu `openai_compat_url`, khởi tạo `OpenAICompatibleClient(base_url=..., model=..., api_key=..., timeout=self._cfg.openai_compat_timeout, temperature=0.0, max_tokens=64)`.
- `run_score_stage`:
  - Khởi tạo `cfg = settings or Settings()` trước vòng kiểm tra metadata.
  - Thu thập `unique_generators = {g for g in generator_names if g}`; nếu `len(unique_generators) > 1` → ném `ValueError`.
  - Lấy `judge_model_id = judge_llm.model_id if judge_llm is not None else _expected_model_id(selected_judge, cfg)`; kiểm tra `gen_backend != selected_judge`, chặn cùng họ (`qwen`↔`qwen`, `gemini`↔`gemini`), và chặn trùng `_base_model_name(...)`.

- [ ] **Step 4: Chạy toàn bộ test eval xác nhận PASS**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/eval/ -v
```
Expected: PASS (giữ nguyên `eval/compare.py` và toàn bộ `tests/eval/test_compare.py`).

- [ ] **Step 5: Commit**

```powershell
git add eval/run_eval.py tests/eval/test_run_eval_stages.py; git commit -m "feat(eval): support openai_compat backend with cross-family judge guard and lazy resume"
```

---

### Task 5: Hardened Colab Pro `llama.cpp` Notebook & Structural Security Tests

**Files:**
- Create: `notebooks/colab_qwen4_35b_a3b_rag.ipynb`
- Create: `tests/test_colab_notebook.py`

**Interfaces:**
- Consumes: `MODEL_ALIAS = "qwen4-35b-a3b-ud-iq4_xs"` (khớp `Settings.openai_compat_model` ở Task 2) và tham chiếu `c:\Users\LENOVO\Downloads\DEVKIT_AI_Qwen4_35B_A3B_LlamaCpp_Cloudflare.ipynb`.
- Produces: Notebook `nbformat=4, nbformat_minor=5` gồm đúng 12 cell code/markdown được đánh số rõ ràng (0 saved outputs, 0 secret hardcode) sẵn sàng chạy trên Google Colab Pro `L4` + High-RAM.

- [ ] **Step 1: Viết `tests/test_colab_notebook.py` (thất bại)**

- `test_colab_notebook_schema_syntax_and_clean_outputs()`:
  - Parse JSON `notebooks/colab_qwen4_35b_a3b_rag.ipynb`, kiểm tra `nbformat == 4`, `nbformat_minor == 5`, mọi code cell có `outputs == []` và `execution_count is None`, mọi dòng không bắt đầu bằng `!` đều biên dịch sạch qua `ast.parse(...)`.
- `test_colab_notebook_security_and_rag_flags_enforced()`:
  - Gom toàn bộ source code cells và assert **bắt buộc có**:
    - `resp.status_code == 200` và `isinstance(releases, list)` (guard GitHub API `403`)
    - `CUDA\d+\s*:` (`--list-devices`) và nhánh fallback `cmake` `-DGGML_CUDA=ON`
    - `QUANT = "UD-IQ4_XS"`, `MODEL_ALIAS = f"qwen4-35b-a3b-{QUANT.lower()}"`
    - `USE_DRIVE_CACHE = False`, `.tmp`, `os.replace`, kiểm tra dung lượng `>= 35` GB
    - `LLAMA_API_KEY`, `len(API_KEY) < 16`, `env["LLAMA_API_KEY"] = API_KEY`
    - `pkill`, `"-x"`, `"llama-server"`, `"cloudflared"`
    - Các cờ `llama-server`: `--model`, `--alias`, `--host`, `"127.0.0.1"`, `--port`, `"11434"`, `--ctx-size`, `CTX_SIZE = 16384`, `--parallel`, `PARALLEL_SLOTS = 1`, `--flash-attn`, `"on"`, `--cache-type-k`, `KV_CACHE_TYPE = "q8_0"`, `--cache-type-v`, `--fit`, `off`, `--load-mode`, `mmap`, `--lazy-mode`, `on`, `-ot`, `per_layer_token_embd=CPU`, `--no-webui`, `--jinja`, `-n`, `2048`, `--reasoning`, `off`, `--temp`, `0.2`, `--top-p`, `0.8`, `--top-k`, `20`, `--min-p`, `0.0`, `--presence-penalty`, `1.5`
    - Smoke test nội bộ & qua tunnel có `Authorization`, `/props`, `compute_gpa`, kiểm tra `GET /` trả `401`/`404`, unauth `/props` và `/v1/chat/completions` trả `401`, auth trả `200`.
  - Assert **tuyệt đối vắng mặt**: `--api-key`, `pkill", "-9", "-f"`, `Bearer local`, `AIza`, `print(API_KEY`, `print("API_KEY:", API_KEY`, `print(f"{API_KEY}`.

- [ ] **Step 2: Chạy test xác nhận FAIL**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest tests/test_colab_notebook.py -v
```
Expected: FAIL (`FileNotFoundError`).

- [ ] **Step 3: Tạo `notebooks/colab_qwen4_35b_a3b_rag.ipynb`**

Dựng từ notebook tham chiếu theo đúng Spec §5.5 (dùng script Python tạm trong thư mục scratch để sinh JSON hợp lệ không lỗi escape, không để lại file tạm trong repo):
- 12 cell rõ ràng: kiểm tra GPU/RAM/ổ đĩa → cài `llama.cpp` CUDA (guard GitHub `403`, fallback build) → tải `unsloth/Qwen4-35B-A3B-GGUF` (`QUANT = "UD-IQ4_XS"`, `MODEL_ALIAS = f"qwen4-35b-a3b-{QUANT.lower()}"`, `USE_DRIVE_CACHE = False` + nhánh chép nguyên tử `.tmp`/`os.replace`/đối chiếu byte khi `True`) → thiết lập `LLAMA_API_KEY` (`userdata.get` / `getpass` / `secrets.token_urlsafe(24)`, chặn `< 16`, không in raw key) → khởi động `llama-server` (`env["LLAMA_API_KEY"]`, đủ toàn bộ cờ mục 5.5, `pkill -9 -x`) → smoke nội bộ có Bearer auth (`/props`, quy chế TV, `compute_gpa` tool calling) → cài `cloudflared` → mở Quick Tunnel (`pkill -9 -x cloudflared`) → kiểm tra bảo mật qua tunnel (`/` `401`/`404`, unauth `/props` `401`, unauth `/v1/chat/completions` `401`, auth `200`) → bảng thông số kết nối (không chứa key) → xử lý sự cố OOM/fallback (`q4_0` → `8192` → `UD-IQ3_XXS`) → dừng sạch cả 2 tiến trình & nhắc Disconnect and delete runtime trên Colab UI.

- [ ] **Step 4: Chạy toàn bộ bộ kiểm thử offline, lint và kiểm tra lockfile**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest -q; python -m uv run --no-sync ruff check .; git diff --stat uv.lock pyproject.toml
```
Expected:
- `pytest -q`: toàn bộ `359` test cũ + tất cả test mới đều PASSED.
- `ruff check .`: `All checks passed!`.
- `git diff --stat uv.lock pyproject.toml`: rỗng (0 gói mới). Kiểm tra thêm `Select-String -Path uv.lock -Pattern 'name = "(nvidia-|triton|cuda-)'` trả 0 dòng.

- [ ] **Step 5: Commit**

```powershell
git add notebooks/colab_qwen4_35b_a3b_rag.ipynb tests/test_colab_notebook.py; git commit -m "feat(colab): add hardened llama.cpp Qwen4-35B-A3B notebook and security tests"
```

---

### Task 6: Live Colab Pro `L4` Benchmark (`dev-60`), Reports & PR Gate

**Files:**
- Create: `eval/reports/api_vs_colab_qwen4.md`
- Modify: `docs/report.md` (bổ sung §19)
- *(KHÔNG stage/commit `eval/answers_compare_dev60_qwen4.jsonl`, `eval/cache_*.jsonl`, `.env`, hoặc file scratch.)*

**Interfaces:**
- Consumes: Tasks 1–5 xanh 100%, `eval/contexts_compare_dev60.jsonl` (60 câu `dev`, `0` câu `test`), và runtime Colab Pro `L4` + High-RAM do chủ dự án mở.
- Produces: `eval/reports/api_vs_colab_qwen4.md`, `docs/report.md` §19, và PR từ `feat/v1-1-openai-compat-colab` vào `main`.

- [ ] **Step 1: Xác minh tiền điều kiện cục bộ (không chạm `split="test"`)**

Run:
```powershell
$p3000 = @(Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue).Count
$p6333 = @(Get-NetTCPConnection -LocalPort 6333 -State Listen -ErrorAction SilentlyContinue).Count
$p8000 = @(Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue).Count
"PORTS: 3000=$p3000 6333=$p6333 8000=$p8000"
$env:PYTHONUTF8="1"; python -c "import json; rows=[json.loads(l) for l in open('eval/contexts_compare_dev60.jsonl',encoding='utf-8') if l.strip()]; print('N=', len(rows), 'TEST=', sum(r.get('split')=='test' for r in rows))"
```
Expected: `PORTS: 3000=0 6333=0 8000=0`, `N= 60 TEST= 0`.

- [ ] **Step 2: Bật `Qwen4-35B-A3B` trên Colab Pro `L4` + High-RAM và xác nhận bảo mật tunnel**

- Chủ dự án mở `notebooks/colab_qwen4_35b_a3b_rag.ipynb` trên Google Colab Pro, chọn `L4` + High-RAM (có thể phối hợp qua `colab-mcp` `open_colab_browser_connection`).
- Chạy hết các cell tới bước kiểm tra bảo mật tunnel xác nhận: `n_ctx >= 16384`, `total_slots == 1`, `compute_gpa` tool calling OK, `GET /` `401`/`404`, unauth `/props` & `/v1/chat/completions` `401`, auth `200`.
- Đặt biến môi trường trong phiên PowerShell (không ghi vào file tracked): `$env:OPENAI_COMPAT_URL`, `$env:OPENAI_COMPAT_API_KEY`, `$env:OPENAI_COMPAT_MODEL` (mặc định `qwen4-35b-a3b-ud-iq4_xs`).
- Bậc fallback VRAM nếu OOM: `UD-IQ4_XS` + `CTX_SIZE=16384` + `KV q8_0` → `KV q4_0` → `CTX_SIZE=8192` → `UD-IQ3_XXS` (đổi tên `--cache`/`--out` nếu đổi `QUANT`). Ngừng và hỏi ý kiến nếu tổng thời gian GPU vượt **`60` phút** hoặc **`10` Compute Units**.

- [ ] **Step 3: Chạy `--stage generate` cho `openai_compat` trên `dev-60`**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync python -m eval.run_eval --stage generate --backend openai_compat --contexts eval/contexts_compare_dev60.jsonl --min-score 0.05 --enable-tools --cache eval/cache_generate_dev60_qwen4.jsonl --out eval/answers_compare_dev60_qwen4.jsonl
```
Expected: hoàn tất `60/60` dòng (`0` lỗi), `generator == "openai_compat/qwen4-35b-a3b-ud-iq4_xs"`.

- [ ] **Step 4: (Tùy chọn khi `L4` còn bật) Chấm phụ `answers_compare_gemini.jsonl` bằng `qwen4`, rồi tắt GPU**

- Nếu còn ngân sách thời gian/CU: chạy `--stage score --answers eval/answers_compare_gemini.jsonl --judge openai_compat --cache eval/cache_judge_gemini_qwen4.jsonl --out <scratch>\gemini_by_qwen4.md` để đo độ nhạy judge.
- **Chủ dự án chạy cell cuối & chọn Disconnect and delete runtime ngay trên Colab**; ghi lại số Compute Units thực tiêu thụ.

- [ ] **Step 5: Chạy `--stage score` (`judge=gemini`) và hậu kiểm thủ công**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync python -m eval.run_eval --stage score --answers eval/answers_compare_dev60_qwen4.jsonl --judge gemini --max-rpm 8 --cache eval/cache_judge_dev60_qwen4_gemini.jsonl --chunk-max-tokens 300 --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 --out <scratch>\qwen4_dev60.md --summary-out <scratch>\summary_dev60_qwen4.json --scored-items-out <scratch>\scored_dev60_qwen4.jsonl
```
- Hậu kiểm ngữ nghĩa thủ công cả **`12/12` câu `calc`**, tỷ lệ trích dẫn `[n]` trên `32` câu tri thức, và tỷ lệ từ chối OOS kết hợp (`n=12`) để so ngang hàng Task 15 (`eval/reports/api_vs_local.md`).

- [ ] **Step 6: Xuất `eval/reports/api_vs_colab_qwen4.md` và cập nhật `docs/report.md` §19**

- `eval/reports/api_vs_colab_qwen4.md`: bảng 3 chiều ghép minh bạch giữa `gemini/gemini-3.5-flash-lite`, `ollama/qwen2.5:7b-instruct` (CPU), và `openai_compat/qwen4-35b-a3b-ud-iq4_xs` (**Self-hosted Open-weight LLM trên GPU đám mây Colab Pro**); nêu rõ **2 lưu ý phương pháp**: (1) không so trực tiếp latency giữa cloud API, Colab GPU + Cloudflare Tunnel, và CPU laptop; (2) bất đối xứng judge ở Faithfulness (`ollama` & `qwen4` dùng chung `gemini`, còn `gemini` ở Task 15 do `ollama` chấm); ghi số Compute Units thực tiêu thụ (chỉ quy đổi USD nếu chủ dự án cấp `$/CU`).
- `docs/report.md` §19: tóm tắt kết luận sử dụng `Qwen4-35B-A3B` cho `v1.1`.

- [ ] **Step 7: Kiểm chứng cuối, review độc lập `0/0/0` và mở PR**

Run:
```powershell
$env:PYTHONUTF8="1"; python -m uv run --no-sync ruff check .; python -m uv run --no-sync pytest -q; git status --short; git diff --stat uv.lock pyproject.toml
```
Expected: `ruff` sạch, `pytest` xanh 100%, `uv.lock`/`pyproject.toml` không đổi, `git status` không có `.env`/`.jsonl`/`HANDOFF.md`. Dispatch reviewer độc lập kiểm tra toàn bộ diff đạt `APPROVE 0/0/0`, commit báo cáo, push nhánh và mở PR vào `main` bằng `& "C:\Program Files\GitHub CLI\gh.exe" pr create --body-file ...`.
