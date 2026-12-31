# Hướng dẫn triển khai HTTPS Closed Beta (Hugging Face Spaces + Vercel Free)

Tài liệu này hướng dẫn từng bước triển khai **Chatbot RAG CTUT (`v1.1` Cụm 5B)** lên môi trường HTTPS miễn phí để chạy **Closed Beta (`>= 20` sinh viên CTUT)** qua nhóm Zalo và Facebook, đồng thời giữ nguyên ranh giới quyền riêng tư và đóng băng `eval/goldset.jsonl`.

## Kiến trúc triển khai

```mermaid
flowchart LR
    U["Sinh viên CTUT (Zalo/FB Browser)"] -->|"HTTPS"| V["Vercel Free — web/ (Next.js 15)"]
    V -->|"HTTPS SSE (/chat/stream) & REST"| S["HF Space Public — Gradio 6.34.0 / ZeroGPU Free (:7860)"]
    S -->|"GEMINI_TEMPERATURE=0.0"| G["Gemini API (gemini-3.5-flash-lite)"]
    S <-->|"HF_TOKEN (Private Dataset)"| D["Private HF Dataset (index/ + feedback/)"]
    U -.->|"Tùy chọn khảo sát"| F["Google / Microsoft Form (1–5 sao + câu hỏi)"]
```

> [!NOTE]
> Từ `12/2026`, trên tài khoản HF Free (đã kiểm chứng trên `duc16`), **Docker Spaces** và **CPU basic** yêu cầu billing/PRO. Do đó đường triển khai **0đ / 0 thẻ** sử dụng **Gradio `6.34.0` + ZeroGPU Free** (`deploy/hf_space_gradio/app.py`, bọc FastAPI + gắn trang trạng thái nhỏ ở `/gradio`). Đường **Docker SDK** (`Dockerfile`) vẫn được giữ nguyên nếu sau này dùng VPS / Oracle Cloud hoặc nâng HF PRO.

- **Quyền riêng tư (Cách A):** `LOG_CONSENT=false` mặc định, giao diện chat khóa `consent: false` (server **không** lưu câu hỏi chat). Chỉ những góp ý 👍/👎 mà sinh viên chủ động tích đồng ý mới được lọc PII và đồng bộ gom lô lên **Private HF Dataset**.
- **Giới hạn truy cập (Hướng 1):** Mở link trực tiếp (không cần mã mời), bảo vệ 2 tầng: `RATE_LIMIT_RPM=20` (mỗi IP/phút) **+** `DAILY_CHAT_LIMIT=400` (tổng lượt `/chat` và `/chat/stream` mỗi ngày theo `UTC+7`; biểu mẫu `/tools/*` không bị chặn bởi trần ngày).

---

## Bước 1 — Tạo Private HF Dataset & Fine-grained `HF_TOKEN`

1. Đăng nhập Hugging Face → **New Dataset**:
   - Tên gợi ý: `<hf-username>/ctut-rag-beta-data`
   - **Visibility: Private** *(bắt buộc — server kiểm tra `private=True` fail-closed lúc khởi động và khi chạy `push-index`)*.
2. Tạo token tối thiểu quyền (**Settings → Access Tokens → Create new token → Fine-grained**):
   - Chỉ cấp quyền **Read & Write** cho **đúng duy nhất 1 repo dataset** `<hf-username>/ctut-rag-beta-data`.
   - Không chia sẻ, không commit và không ghi token vào `.env.example`, GitHub hay báo cáo.

---

## Bước 2 — Đẩy chỉ mục gọn (`4` tệp) lên Private HF Dataset

Chạy trên máy dev (đã có `data/index/` cục bộ gồm `chunks.jsonl`, `index_meta.json`, `bm25_tokens.json`, `embed_cache/embeddings.sqlite3`; tổng `~71 MB`, không đẩy `qdrant_docker`):

```powershell
$env:PYTHONUTF8="1"
$env:HF_TOKEN="<fine-grained-token>"
uv run --no-sync python scripts/hf_beta_sync.py push-index --repo <hf-username>/ctut-rag-beta-data
Remove-Item Env:HF_TOKEN
```

Lệnh này tự động:
- Xác minh dataset ở chế độ **Private**.
- Tạo snapshot sạch cho `embed_cache/embeddings.sqlite3` bằng SQLite backup API (tránh mất trang chưa checkpoint ở chế độ WAL) kèm kiểm tra `PRAGMA integrity_check == "ok"`.
- Tải cả `4` tệp lên trong **1 commit nguyên tử** (`HfApi.create_commit`).

---

## Bước 3 — Chuẩn bị & Deploy Backend lên Hugging Face Spaces Free (`Gradio 6.34.0` + `ZeroGPU Free`)

1. Tạo thư mục staging sạch **nằm ngoài repo** (script tự bỏ `__pycache__`/`*.pyc`, chặn tệp cấm và quét secret bằng raw bytes):
   ```powershell
   $env:PYTHONUTF8="1"
   uv run --no-sync python scripts/hf_beta_sync.py prepare-space --sdk gradio --out-dir "$env:TEMP\ctut-rag-space-gradio" --force
   ```
   *(Cảnh báo: **KHÔNG** bao giờ trỏ `--out-dir ... --force` vào thư mục clone Git của Space vì `--force` sẽ xóa sạch cả thư mục `.git/`. Nếu dùng đường Docker SDK cho PRO/VPS, bỏ `--sdk gradio` để dùng mặc định `--sdk docker`.)*
2. Trên Hugging Face → **Create new Space**:
   - **Space SDK:** `Gradio` (`Blank`, `sdk_version: 6.34.0`, `python_version: "3.12"`)
   - **Hardware:** `ZeroGPU` (`Free`)
   - **Visibility:** `Public` *(gói Free cho phép HTTPS `*.hf.space` gọi từ Vercel; toàn bộ dữ liệu và bí mật được tách ra Private Dataset + Space Secrets)*.
3. Upload toàn bộ nội dung trong `"$env:TEMP\ctut-rag-space-gradio"` (`README.md`, `app.py`, `requirements.txt`, `src/`, `rules/`) vào repo của Space (`duc16/ctut-rag-api`).
   - **Quy tắc ZeroGPU:** `requirements.txt` cố ý **không** ghim `torch`, `torchvision`, `torchaudio`, `gradio` hay `spaces` để không xung đột với PyTorch CUDA cài sẵn trên ZeroGPU. Cả `Embedder` và `CrossEncoderReranker` đều khóa `device="cpu"` nên lưu lượng API thường không tiêu tốn quota ZeroGPU (`app.py` chỉ gắn 1 nút probe thủ công `@spaces.GPU` ở `/gradio` để thỏa kiểm tra khởi động).
   - **Cổng & đường dẫn:** `app.py` chạy `uvicorn` ở cổng `7860` (`GRADIO_SERVER_PORT` → `PORT` → `7860`); `/` trả JSON `200` (readiness probe), `/gradio` hiển thị trang trạng thái.
4. Cấu hình **Settings → Variables and secrets**:

   **Secrets (bắt buộc ẩn):**
   | Tên | Giá trị |
   |---|---|
   | `GEMINI_API_KEY` | Khóa Gemini API |
   | `HF_TOKEN` | Fine-grained token từ Bước 1 |
   | `HF_DATASET_REPO` | `duc16/ctut-rag-beta-data` *(đặt vào **Secrets** để ẩn luôn tên dataset)* |
   | `ADMIN_TOKEN` | Chuỗi ngẫu nhiên mạnh (`>= 32` ký tự) |

   **Variables (cấu hình vận hành):**
   | Tên | Giá trị khuyến nghị | Ghi chú |
   |---|---|---|
   | `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Tránh alias động `-latest` |
   | `GEMINI_TEMPERATURE` | `0.0` | Giảm dao động sampling |
   | `QDRANT_URL` | `:memory:` | Tránh chậm overlayfs & lỗi `.lock` (`~40 MB` RAM) |
   | `TORCH_THREADS` | `2` | Tránh oversubscription CPU |
   | `WARMUP_MODELS_ON_STARTUP` | `true` | Đặt `false` nếu cold start (`~71 MB` index + `~940 MB` models) tiệm cận timeout khởi động |
   | `TRUST_PROXY` | `true` | Bật đọc `X-Forwarded-For` sau ingress HF Spaces |
   | `TRUSTED_PROXY_HOPS` | `1` | Xác minh lại ở Bước 5 sau khi deploy |
   | `RATE_LIMIT_RPM` | `20` | Tăng lên `40–60` nếu Wi-Fi trường CTUT chung IP NAT gây `429` |
   | `DAILY_CHAT_LIMIT` | `400` | Trần tổng `/chat` & `/chat/stream` theo ngày `UTC+7` (`0` = tắt) |
   | `LOG_CONSENT` | `false` | Tuyệt đối giữ tắt |
   | `CORS_ORIGINS` | `https://<ten-app>.vercel.app` | **Không** dùng `*`; điền đúng origin Vercel Production |

5. Theo dõi **Build & Runtime Logs** tới khi Space chuyển sang **Running**:
   - Xác nhận build log **không** tải/ghi đè `torch` CPU lên bản PyTorch của ZeroGPU.
   - Xác nhận runtime log **không** xuất hiện `No @spaces.GPU function detected` hoặc `SIGTERM`.
   - Kiểm tra nhanh `<SPACE_URL>/` (JSON `200`) và `<SPACE_URL>/gradio` (trang trạng thái). *(Lần khởi động sau khi ngủ `48h` sẽ tải lại 4 tệp chỉ mục nội bộ + warm-up model.)*

---

## Bước 4 — Deploy Frontend (`web/`) lên Vercel Free

1. Đăng nhập Vercel → **Add New → Project** → chọn repo GitHub `ctut-rag-chatbot`.
2. Đặt **Root Directory:** `web` (Vercel tự dùng `web/next.config.ts` không `standalone` và `web/vercel.json` gắn security headers).
3. Khai báo **Environment Variables**:
   - `NEXT_PUBLIC_API_URL`: `https://<owner>-<space-name>.hf.space` (không có dấu `/` cuối).
   - `NEXT_PUBLIC_BETA_SURVEY_URL`: link Google Form / Microsoft Form (`https://...`; để trống nếu muốn ẩn hoàn toàn nút *Khảo sát Beta*).
4. Bấm **Deploy**. Quay lại HF Space Variables cập nhật `CORS_ORIGINS` đúng domain Production `https://<ten-app>.vercel.app` nếu cần.

> [!NOTE]
> - Các biến `NEXT_PUBLIC_*` được đóng gói **lúc build**; mỗi lần sửa giá trị trên Vercel cần bấm **Redeploy**.
> - Các URL Vercel **Preview** ngẫu nhiên sẽ không khớp `CORS_ORIGINS` Production — chỉ gửi URL Production cho sinh viên.

---

## Bước 5 — Danh sách kiểm tra sau Deploy (Smoke Checklist)

Thay `<SPACE_URL>`, `<WEB_URL>` và `<ADMIN_TOKEN>`:

```powershell
# 1. Readiness probe & index_chunks (kỳ vọng 7243)
curl.exe -sS "<SPACE_URL>/"
curl.exe -sS "<SPACE_URL>/health"

# 2. /stats phải fail-closed 401 khi thiếu token và 200 khi đủ token (chỉ 7 khóa)
curl.exe -sS -o NUL -w "STATS_NO_AUTH=%{http_code}`n" "<SPACE_URL>/stats"
curl.exe -sS -H "X-Admin-Token: <ADMIN_TOKEN>" "<SPACE_URL>/stats"

# 3. /admin/status kiểm daily limit & feedback_sync_enabled=true
curl.exe -sS -H "X-Admin-Token: <ADMIN_TOKEN>" "<SPACE_URL>/admin/status"

# 4. Kiểm chứng TRUSTED_PROXY_HOPS (30 giây):
#    Gửi thử header X-Forwarded-For giả mạo lặp 2 lần; xác nhận ingress HF Spaces ghi đè/nối đúng hop.
#    Nếu gặp 429 sớm do mạng Wi-Fi trường chung NAT, nâng RATE_LIMIT_RPM lên 40–60.

# 5. Kiểm tra từ trình duyệt trên <WEB_URL>:
#    - Tab Tính GPA & Học bổng (/tools/gpa) trả kết quả nhanh.
#    - Gửi 1 câu hỏi quy chế qua /chat/stream thấy stream từng token mượt (không bị đệm).
#    - Thử bấm nút "Dừng trả lời" hoạt động bình thường (không hiện nhầm thông báo lỗi mạng).
#    - Bấm 👍/👎 bật đồng ý → chạy lệnh flush thủ công:
curl.exe -sS -X POST -H "X-Admin-Token: <ADMIN_TOKEN>" "<SPACE_URL>/admin/flush-feedback"
#    - Xác nhận file feedback/YYYY-MM-DD/batch_*.jsonl xuất hiện trong Private HF Dataset.
```

---

## Bước 6 — Quy trình Closed Beta (`>= 20` sinh viên) & gom `split="beta"`

### Mẫu Google Form (5 câu, ẩn danh — không thu MSSV/email/SĐT)
1. Khóa tuyển sinh & ngành học *(tùy chọn, vd K2024 – CNTT)*.
2. Bạn đánh giá độ hữu ích và chính xác chung của trợ lý? *(thang điểm `1–5` — KPI: `>= 4/5`)*.
3. Bạn đã dùng tính năng nào? *(Hỏi đáp quy chế / Tính GPA & Học bổng / Cả hai)*.
4. Trích dẫn nguồn `[n]` có giúp bạn kiểm chứng nhanh hơn không? *(Có / Không / Chưa rõ)*.
5. Gợi ý 1–3 câu hỏi thực tế bạn từng thắc mắc hoặc lỗi bạn gặp *(nhắc: **không** nhập MSSV, điểm cá nhân, SĐT, email)*.

### Tin nhắn mời gửi nhóm Zalo / Facebook
> Chào mọi người, mình đang thử nghiệm **Trợ lý tra cứu quy chế CTUT** (hỏi đáp quy chế học vụ, học phí, học bổng có trích dẫn nguồn + công cụ tính GPA & học bổng riêng tư):
> 🔗 `<WEB_URL>`
> Lưu ý nhỏ: hệ thống chỉ dùng tài liệu công khai (không tra cứu điểm cá nhân, không lưu câu hỏi chat). Nếu lần đầu mở hơi chậm `15–30s` là do máy chủ miễn phí đang khởi động lại. Dùng thử xong mọi người cho mình xin `1` phút đánh giá tại `<FORM_URL>` để mình cải thiện nhé. Cảm ơn mọi người!

### Thu thập kết quả sau Beta (giữ đóng băng `eval/goldset.jsonl`)
```powershell
$env:PYTHONUTF8="1"
$env:HF_TOKEN="<fine-grained-token>"
uv run --no-sync python scripts/hf_beta_sync.py pull-feedback `
  --repo <hf-username>/ctut-rag-beta-data `
  --out eval/beta_feedback_raw.jsonl
Remove-Item Env:HF_TOKEN
```
*(Tệp `eval/beta_feedback_raw.jsonl` nằm ngoài git theo quy ước; kiểm tra thủ công không chứa PII trước khi tổng hợp báo cáo.)*

- Biên tập các câu hỏi thực tế ẩn danh từ Form thành tệp **riêng** (ví dụ `eval/beta_queries.jsonl` với `"split": "beta"`).
- **Tuyệt đối giữ nguyên `eval/goldset.jsonl` (`0` diff)** cho tới mốc đánh giá cuối cùng sau khi kết thúc Closed Beta.
