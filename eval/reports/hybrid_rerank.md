# Báo cáo Đánh giá RAG (`split=dev`)

## Cấu hình & Siêu dữ liệu tái lập
- **git_sha:** `9b47c3b`
- **split:** `dev`
- **retriever_mode:** `hybrid`
- **embed_model:** `intfloat/multilingual-e5-small`
- **rerank_model:** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`
- **generator:** `gemini/gemini-3.5-flash-lite`
- **judge:** `ollama/qwen2.5:7b-instruct`
- **max_tokens (chunk):** `300`
- **top_k:** `5`
- **rerank_candidates:** `15`
- **min_score:** `0.05`

## Tổng hợp chỉ số chính

| Chỉ số | Giá trị | Ghi chú |
|---|---:|---|
| Recall@5 | **65.52%** | `n=87` câu hợp lệ (bỏ `25` câu ngoài phạm vi) |
| MRR | **0.4874** | Mean Reciprocal Rank trên tập hợp lệ |
| Faithfulness (Judge: `ollama/qwen2.5:7b-instruct`) | **73.20%** | `71/97` câu trả lời không từ chối |
| Refusal Accuracy | **78.57%** | `n=112` (TP=8/25 câu cần từ chối, FP=7 từ chối nhầm) |
| Tool Call Correct | **0.00%** | `n=12` câu `calc` |
| Latency trung bình / p50 / p95 | `2.004s` / `1.520s` / `4.712s` | Tổng lượt gọi: `112` |
| Token tổng (in / out / thinking) | `235,492` / `22,503` / `0` | Từ metadata của generator |

## Chi tiết theo nhóm câu hỏi (`category`)

| Nhóm | Số câu | Recall@k | MRR | Từ chối thực tế | Faithfulness |
|---|---:|---:|---:|---:|---:|
| `calc` | 12 | 41.7% | 0.333 | 0 | 33.3% |
| `multi_turn` | 12 | 83.3% | 0.514 | 0 | 66.7% |
| `out_of_scope` | 25 | – | – | 8 | 76.5% |
| `policy` | 33 | 72.7% | 0.587 | 3 | 76.7% |
| `procedure` | 30 | 60.0% | 0.429 | 4 | 88.5% |

## So sánh Baseline (`eval/reports/baseline.md`) vs Hybrid + Rerank (`split=dev`, `n=112`)

| Chỉ số (`split=dev`) | Baseline Dense (`500` tok, `none`, `27f0082`) | Hybrid + Rerank (`300` tok, `mmarco-mMiniLMv2`, `k=15`, `min_score=0.05`) | Chênh lệch |
|---|---:|---:|---:|
| **Recall@5 (`n=87` hợp lệ)** | 47.13% (`41/87`) | **65.52%** (`57/87`) | **+18.39 pp** |
| **MRR (`n=87` hợp lệ)** | 0.3580 | **0.4874** | **+0.1294** |
| **Faithfulness (Judge `qwen2.5:7b-instruct`)** | 27.68% (`31/112`, judge cũ trước PR #8) | **73.20%** (`71/97`, `judge_errors=0`, judge đã vá PR #8) | **+45.52 pp** |
| **Refusal Accuracy (cổng cứng `min_score`)** | 77.68% (`TP=0/25`, `FP=0`) | **78.57%** (`TP=8/25`, `FP=7/87 = 8.0%`) | **+0.89 pp** (`+8` OOS cứng) |
| **Từ chối OOS tổng hợp (cổng cứng + LLM mềm)** | 24/25 (`96.0%`, `0` cứng + `24` mềm) | **22/25** (`88.0%`, `8` cứng + `14` mềm; `3` câu trả lời tham chiếu cổng/đơn vị) | Cổng cứng chặn sớm `32.0%` OOS |
| **Latency sinh Gemini (`avg / p50 / p95`)** | `1.122s / 1.058s / 1.907s` | `2.004s / 1.520s / 4.712s` *(cộng ~1.96s retrieval/rerank CPU ≈ 3.96s avg)* | Đạt KPI `< 6.0s` avg / `< 10.0s` p95 |
| **Token tổng (in / out / thinking)** | `361,870 / 19,936 / 0` | `235,492 / 22,503 / 0` | **-34.9% input token** |
| **Nhiễu báo cáo CTĐT trên câu trượt Recall@5** | `37/46` (`80.4%`) | **`20/30` (`66.7%`)** | Giảm `16` câu trượt |

> [!NOTE]
> - `git_sha: 9b47c3b` ghi nhận base commit `main` tại thời điểm chạy đánh giá trên nhánh làm việc `feat/pbi-09-hybrid-rerank` trước khi tạo commit Task 9.

## Phân rã theo nhóm con (tách riêng `variant` không dấu, `n=87` hợp lệ)

| Nhóm con (`dev`) | Số câu | Recall@5 | MRR | Faithfulness (không từ chối cứng) | So với Baseline Recall@5 |
|---|---:|---:|---:|---:|---:|
| `policy` (có dấu) | 26 | **73.1%** (`19/26`) | **0.607** | 73.1% (`19/26`) | `+3.9 pp` (`MRR +0.058`) |
| `procedure` (có dấu) | 18 | **72.2%** (`13/18`) | **0.630** | **87.5%** (`14/16`) | `0.0 pp` (`MRR +0.137`) |
| `multi_turn` | 12 | **83.3%** (`10/12`) | **0.514** | 66.7% (`8/12`) | **`+25.0 pp`** (chưa có rewrite Task 10) |
| `calc` | 12 | **41.7%** (`5/12`) | **0.333** | 33.3% (`4/12`) | **`+16.7 pp`** (chưa có tool Task 11–12) |
| `variant` (không dấu) | 19 | **52.6%** (`10/19`) | **0.269** | **92.9%** (`13/14`) | **`+52.6 pp`** (từ `0.0%`) |
| `out_of_scope` | 25 | – | – | 76.5% (`13/17`) | Cổng cứng chặn `8/25`, LLM từ chối mềm `14/25` |

## Đo hiệu năng CPU & RAM (máy dev Windows 11, 16 GB RAM, CPU-only, `torch_threads=4`, `max_length=512`)

| Thành phần / Model (đo trên `4,283` chunk `500` tok, `n=10` câu `dev`) | Latency `avg` | Latency `p95` | RSS / Peak RAM tiến trình | Ghi chú quyết định |
|---|---:|---:|---:|---|
| `BM25Index` build lạnh (`underthesea` + bỏ dấu) | `54.467s` (build) | – | `728.0 / 850.1 MB` | Ghi cache đĩa `bm25_tokens.json` |
| `BM25Index` nạp ấm từ `bm25_tokens.json` | **`1.559s`** (load) | – | `712.2 / 737.6 MB` | Nhanh hơn **~35×** khi khởi động API/eval |
| `Embedder.embed_query` (`intfloat/multilingual-e5-small`) | `13.1 ms` | `22.5 ms` | `1,756.3 / 1,777.5 MB` *(gồm BM25)* | Rất nhẹ trên CPU |
| `HybridRetriever.retrieve(k=30)` (gồm embed + BM25 + RRF) | `122.6 ms` | `197.4 ms` | `1,756.3 / 1,777.5 MB` | Dưới `0.2s` |
| `BAAI/bge-reranker-v2-m3` (`k=15` / `k=30`) | `22.299s` / `42.509s` | `30.054s` / `56.543s` | `4,496.0 / 4,635.3 MB` | **Loại trên CPU:** vượt xa ngưỡng `3s` và KPI API `< 6s` |
| **`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (`k=15`)** | **`1.833s`** | **`2.212s`** | **`2,680.8 / 2,739.2 MB`** | **Chọn mặc định:** nhanh hơn **12.2×**, nhẹ hơn `1.9 GB` RAM |
| `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (`k=30`) | `3.608s` | `4.455s` | `2,680.8 / 2,739.2 MB` | `> 3.0s` → hạ `rerank_candidates=15` theo Step 5 |

## Ablation 6 cấu hình trên `split=dev` (`{300, 500, 800} × {no-rerank, mmarco-mMiniLMv2}`) + đối chứng `k=30`

| Cấu hình (`max_tokens`, `reranker`, `k`) | Số chunk | Thời gian `--stage retrieve` | Recall@5 (`n=87`) | MRR | `policy` (26) | `procedure` (18) | `multi_turn` (12) | `calc` (12) | `variant` (19) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `300`, `none` | 7,191 | `99.06s` *(gồm BM25 lạnh)* | 54.02% (`47/87`) | 0.4136 | 69.2% | 61.1% | 75.0% | 33.3% | 26.3% |
| `500`, `none` | 4,283 | `31.76s` *(BM25 ấm)* | 56.32% (`49/87`) | 0.4096 | 76.9% | 66.7% | 66.7% | 33.3% | 26.3% |
| `800`, `none` | 2,877 | `76.37s` *(gồm BM25 lạnh)* | 55.17% (`48/87`) | 0.4046 | 73.1% | 66.7% | 50.0% | 33.3% | 36.8% |
| **`300`, `mmarco-mMiniLMv2`, `k=15` (CHỌN)** | **7,191** | **`240.31s`** | **65.52%** (`57/87`) | **0.4874** | **73.1%** | **72.2%** | 83.3% | **41.7%** | **52.6%** |
| `500`, `mmarco-mMiniLMv2`, `k=15` | 4,283 | `264.90s` | 64.37% (`56/87`) | 0.4883 | 65.4% | 72.2% | 91.7% | 33.3% | 57.9% |
| `800`, `mmarco-mMiniLMv2`, `k=15` | 2,877 | `262.62s` | 59.77% (`52/87`) | 0.4335 | 73.1% | 66.7% | 58.3% | 33.3% | 52.6% |
| *Đối chứng:* `300`, `mmarco-mMiniLMv2`, `k=30` | 7,191 | `436.91s` (`+81.8%`) | 66.67% (`58/87`) | 0.4692 | 76.9% | 77.8% | 91.7% | 41.7% | 42.1% |

- **Lý do chọn `max_tokens=300`, `k=15`:** Đạt `Recall@5` cao nhất trong 6 cấu hình (`65.52%`), tránh hiện tượng cắt ngắn `512` subword ở cả `e5-small` lẫn `mmarco-mMiniLMv2`, chạy nhanh hơn `500` token (`240.3s` vs `264.9s`). Đối chứng `k=30` chỉ tăng `1` câu Recall@5 (`+1.15 pp`) nhưng chậm gấp `1.8×` (`3.61s/câu > 3s`), làm tụt `MRR` (`0.4692`) và tụt mạnh `variant` không dấu (`42.1%` vs `52.6%`).

## Đường cong hiệu chuẩn ngưỡng từ chối `min_score` (`300` tok, `mmarco-mMiniLMv2`, `k=15`)

- **Phân bố điểm sigmoid top-1 trên `split=dev`:**
  - `out_of_scope` (`n=25`): `min=0.0022`, `p50=0.1323`, `p90=0.7298`, `max=0.9755`
  - Trong phạm vi có dấu (`n=68`): `min=0.0068`, `p10=0.1142`, `p50=0.6789`, `max=1.0000`
  - Biến thể không dấu `variant` (`n=19`): `min=0.0029`, `p50=0.0895`, `max=0.8751`

| Ngưỡng `min_score` | Refusal Acc (cổng cứng, `n=112`) | OOS `TP` (`n=25`) | In-scope `FP` (`n=87`) | Precision | F1 | Nhóm bị `FP` |
|---:|---:|---:|---:|---:|---:|---|
| `0.02` | 79.46% | 4/25 (16.0%) | 2/87 (2.3%) | 66.7% | 0.258 | `procedure: 1, variant: 1` |
| `0.04` | 79.46% | 7/25 (28.0%) | 5/87 (5.7%) | 58.3% | 0.378 | `procedure: 2, variant: 3` |
| **`0.05` (CHỌN)** | **78.57%** | **8/25 (32.0%)** | **7/87 (8.0%)** | **53.3%** | **0.400** | `procedure: 2, variant: 5` |
| `0.10` | 74.11% | 10/25 (40.0%) | 14/87 (16.1%) | 41.7% | 0.408 | `procedure: 3, policy: 1, variant: 10` |
| `0.20` | 65.18% | 16/25 (64.0%) | 30/87 (34.5%) | 34.8% | 0.451 | `variant: 15, procedure: 6, calc: 4, ...` |
| `0.35` | 59.82% | 18/25 (72.0%) | 38/87 (43.7%) | 32.1% | 0.444 | `variant: 18, procedure: 8, calc: 6, ...` |
| `0.50` | 58.04% | 20/25 (80.0%) | 42/87 (48.3%) | 32.3% | 0.460 | `variant: 18, procedure: 8, calc: 7, ...` |

- **Phân tích nguyên nhân giới hạn ngưỡng cứng & hướng xử lý ở Task 10 / Task 13:**
  1. Các câu OOS tra cứu cá nhân (`dev-oos-04` điểm CSDL `0.8260`, `dev-oos-05` khóa tài khoản `0.7650`, `dev-oos-06` tra ĐRL `0.7298`, `dev-oos-08` danh sách nhận học bổng KKHT) và câu hỏi tuyển sinh ngoài kho tài liệu (`dev-oos-12` điểm chuẩn THPT 2024 `0.9755`) trùng từ vựng chủ đề với quy chế/báo cáo CTĐT công khai → cross-encoder đánh giá độ liên quan chủ đề cao, nên phải kết hợp tầng 2 (prompt từ chối của LLM đạt tổng `22/25 = 88.0%` OOS từ chối) và tách riêng guardrail tra cứu cá nhân (`personal_lookup`) ở Task 13 cho nhóm `dev-oos-04/05/06/08`.
  2. Biến thể không dấu `variant` (`p50=0.0895`) bị kéo điểm xuống khi cross-encoder so khớp truy vấn không dấu với đoạn văn có dấu; đặt `min_score=0.05` giữ `FP = 8.0% ≤ 10%` và sẽ tiếp tục cải thiện sau Task 10 (viết lại câu hỏi + mở rộng viết tắt).

## Quyết định Sprint 3 Pivot Gate

- **Kết quả:** `Recall@5 (dev) = 65.52%` **`≥ 60%`** (`+18.39 pp` so với baseline `47.13%`) → **ĐÃ VƯỢT QUA Pivot Gate Tuần 6!**
- **Lộ trình tiếp theo:** Tiếp tục **Task 10** (mở rộng viết tắt + viết lại câu hỏi đa lượt / tối ưu truy vấn không dấu & `multi_turn`) và **mở khóa triển khai Task 11–12** (động cơ tính GPA và xét học bổng tất định) ngay sau Task 10.

