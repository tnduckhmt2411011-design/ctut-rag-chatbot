# Thiết kế `v1.1` (Cụm 2): Làm mới Corpus 2026, Phân tầng `doc_tier` Khử nhiễu 2 Lớp & Nhãn Độ tươi UI

Trạng thái: **đã duyệt (2026-12-20)** (sau `v1.1` Cụm 1 @ `03e9beb`).

---

## 1. Mục đích & Động lực (Intent & Why)

Ở bản `v1.0.0`, đánh giá retrieval trên tập `dev-112` (`87` câu đủ điều kiện retrieval) ghi nhận `Recall@5 = 72.4%` (`63/87`, `MRR = 0.549`), trong đó hai nhóm cốt lõi bị kéo xuống thấp nhất là **`policy = 69.7%`** và **`procedure = 66.7%`** (`24` câu trượt).

Phân tích gốc rễ trên `data/index/chunks.jsonl` (`7,191` chunk tổng / `6,927` chunk hiệu lực) và `eval/contexts_compare_dev.jsonl` chỉ ra **3 nguyên nhân thực chứng**:

1. **Mất cân đối corpus nghiêm trọng (10 báo cáo lấn át quy chế):**
   - **10 báo cáo tự đánh giá CTĐT (`ctdt-bao-cao-tu-danh-gia-*`) chiếm `5,632` chunks (`81.3%` toàn bộ chunk hiệu lực)**, áp đảo tuyệt đối các văn bản quy phạm chính thức như `QĐ 336/2025` (`58` chunks / `0.8%`), `QĐ 422/2025` (`142` chunks / `2.0%`), `Sổ tay sinh viên 2023` (`87` chunks / `1.3%`), và `QC CTSV` (`54` chunks).
   - Trên `dev-112`, **`15/24` câu trượt** có `ctdt-bao-cao-tu-danh-gia-*` chen vào Top-5/Top-15 **trước khi** tới `CrossEncoderReranker`. Lý do kỹ thuật: `HybridRetriever` mặc định `candidate_multiplier=2` (tức `pool_k=30` khi `k=15`), khiến các báo cáo lặp lại thuật ngữ chiếm hết suất vào bể hợp nhất RRF và chặn luôn quy chế 2025–2026 khỏi bước rerank.
   - Không thể giải quyết bằng cách xóa hoặc chuyển `effective=false` đồng loạt: trên tập `dev`, `qc-so-tay-sinh-vien-ctut-2023` có **`20` `gold_refs`** (`2` tham chiếu **duy nhất** về bảng điểm cá nhân và đồng phục sinh viên) và `ctdt-bao-cao-tu-danh-gia-*` có **`3` `gold_refs`**.

2. **Kết quả thí nghiệm ablation pre-rerank (chỉ đọc trên `dev-112`, `0` chạm `split="test"`):**

   | Cấu hình RRF pre-rerank (đưa vào `top_n=15`) | `R@5` | `R@15` | `policy@15` | `procedure@15` | `MRR@15` |
   |---|---:|---:|---:|---:|---:|
   | Baseline (`pool=30`, raw RRF) | `64.4%` | `79.3%` | `75.8%` | `70.0%` | `0.4676` |
   | `pool=60`, raw RRF | `67.8%` | `82.8%` | `78.8%` | `76.7%` | `0.4823` |
   | `pool=60`, weights `(1.0, 0.85, 0.40)`, không cap | `73.6%` | `83.9%` | `81.8%` | `73.3%` | `0.5389` |
   | `pool=60`, weights `(1.0, 0.85, 0.40)`, `cap_rep=2`, `doc=4` | `74.7%` | `83.9%` | `78.8%` | `76.7%` | `0.5400` |
   | `pool=60`, weights `(1.0, 0.90, 0.35)`, `cap_rep=2`, `doc=3` | `74.7%` | `86.2%` | `81.8%` | `80.0%` | `0.5422` |
   | **`pool=80`, weights `(1.0, 0.85, 0.35)`, `cap_rep=2`, `doc=4`** | **`77.0%` (+12.6%)** | **`88.5%` (+9.2%)** | **`90.9%` (+15.1%)** | **`76.7%` (+6.7%)** | **`0.5488`** |

   *(Ghi chú: bảng trên đo thuần tầng hợp nhất pre-rerank chưa qua `CrossEncoderReranker`; kỳ vọng sau khi kết hợp cross-encoder và 10 tài liệu 2026 sẽ vượt rõ rệt baseline `72.4%`.)*

3. **Khoảng trống độ mới corpus & minh bạch trích dẫn UI:**
   - Thiếu 10 văn bản chính thức 2026 đã xác minh (Sổ tay sinh viên 2026 trên Canva 25 trang, `TB 777/TB-ĐHKTCN` ngày `2026-07-09` về giấy xác nhận NVQS & vay vốn theo `QĐ 29/2025/QĐ-TTg`, trang đăng ký xác nhận online `2026-11-12`, `CV 468/LH` học bổng Saigonchildren 30 suất cho nữ sinh, biểu mẫu đơn đề nghị xóa tên, `TB 1034` Quỹ Tiếp sức Tài năng An Giang 2026–2027, Kế hoạch Tuần SHCD 2026–2027, Hướng dẫn tra cứu BHYT, Kế hoạch năm học 2026–2027, Đăng ký cấp bảng điểm/giấy chứng nhận online).
   - Giao diện `SourceList` và `CitationDrawer` chưa hiển thị ngày ban hành, phân tầng tài liệu hay cảnh báo văn bản tham khảo cũ (`superseded_by` / `< 2025`), khiến sinh viên khó phân biệt văn bản hiện hành với tài liệu cũ được giữ lại để đối chiếu.

---

## 2. Mục tiêu / Không mục tiêu / Phản mục tiêu

### Mục tiêu (Goals)
1. **Mở rộng schema tương thích ngược** (`doc_tier`, `superseded_by`) xuyên suốt `data/manifest.csv` → `Document` → `Chunk` → JSONL/Qdrant → header prompt (`format_chunk_block`) → `Source` → `SourceResponse` → UI (`SourceItem`). Riêng cột `source_note` được lưu **chỉ ở mức manifest (`data/manifest.csv` → `Document`)** để ghi nhận xuất xứ/kiểm toán (không đẩy sang `Chunk`, Qdrant, prompt, API hay UI nhằm giữ schema runtime gọn nhẹ).
2. **Làm mới corpus có kiểm soát (`0` PII):** nạp 10 tài liệu 2026 sạch đã chốt (3 tệp từ `C:\Users\LENOVO\Downloads\RAG CTUT`, 1 `Sổ tay sinh viên 2026` 25 trang từ Canva, 6 trang/tài liệu công khai từ `phongctct.ctuet.edu.vn` & `pdaotao.ctuet.edu.vn`), loại bỏ PII/ngoài phạm vi/trùng SHA-256, chuyển `effective=false` cho 2 tài liệu `0` `dev` ref đã hết hiệu lực, và giữ nguyên `effective=true` kèm `superseded_by` cho các văn bản cũ cần tham khảo (`QĐ 731`/`QĐ 46` học phí 2025–2026 theo quyết định người dùng, `Sổ tay 2023`, `NĐ 81/2021`, quy trình xác nhận 2020, Quỹ An Giang 2025).
3. **Khử nhiễu xếp hạng 2 lớp:**
   - Lớp 1 (pre-rerank): `HybridRetriever` dùng weighted RRF theo `doc_tier` + hệ số `superseded_weight` + trần đa dạng (`max_report_chunks`, `max_chunks_per_doc`) có backfill từ `overflow` + mở rộng bể ứng viên (`min_pool_k=80`).
   - Lớp 2 (post-rerank): tùy chọn tie-break thứ tự nhẹ trên `CrossEncoderReranker` **giữ nguyên điểm sigmoid thô** để bảo toàn hiệu chuẩn `min_score=0.05`, chỉ bật mặc định sau khi qua cổng A/B trên `dev-112`.
4. **Dựng lại index tái sử dụng `data/index/embed_cache`** và xuất báo cáo A/B minh bạch trên `dev-112` đóng băng (`eval/reports/corpus_refresh_ab.md` & `docs/report.md` §20).
5. **Nhãn độ tươi UI** trên `SourceList.tsx` và `CitationDrawer.tsx`, dùng **100% biến CSS sẵn có trong `web/src/app/tokens.css`** (`0` mã màu cứng ngoài `tokens.css`), tương thích ngược với lịch sử `sessionStorage` cũ và mock Playwright hiện có.

### Không mục tiêu (Non-Goals)
- **Không** đọc, chạy, tinh chỉnh hay đối sánh trên tập niêm phong **`split="test"`** (`48` câu).
- **Không** sửa `eval/goldset.jsonl` (giữ `dev-112` đóng băng để so sánh A/B công bằng trước/sau).
- **Không** sửa LLM-judge (`eval/judge.py` — thuộc Cụm 3), deploy VPS công khai (thuộc Cụm 4), hay `rules/*.yaml` (không có tài liệu mới nào làm thay đổi quy tắc GPA/KKHT).
- **Không** thêm gói Python hay npm mới (`0` gói GPU trong `uv.lock`).
- **Không** chạy lại sinh câu trả lời LLM/judge trên cả 112 câu trong Cụm 2 (việc nâng cấp judge thuộc Cụm 3; Cụm 2 nghiệm thu retrieval, ngưỡng từ chối `min_score=0.05`, smoke check chủ đề 2026 và e2e API/UI).

### Phản mục tiêu (Anti-Goals — thất bại dù chạy được)
- Nạp PII sinh viên (`Danh Sach Vinh danh - In bảng.pdf` hoặc danh sách khen thưởng/tốt nghiệp có tên/MSSV trên `phongctct.ctuet.edu.vn`).
- Nhân hệ số trực tiếp vào `RetrievedChunk.score` sau `CrossEncoderReranker` (làm lệch ngưỡng `min_score=0.05` và tăng đột biến False Refusal / bỏ sót câu ngoài phạm vi).
- Bịa `source_url` không tồn tại cho tài liệu nhóm lớp.
- Ghi cứng bất kỳ mã màu nào ngoài `web/src/app/tokens.css`, làm hỏng scroll-containment của `.sr-only`, hoặc chạy `npx playwright test` sau `npm run build` (bắt buộc luôn chạy `npm run build` **SAU** `npx playwright test`).
- Làm gãy bộ `383` Python tests hoặc web tests hiện có (trừ việc cập nhật có chủ đích khẳng định khóa JSON trong `tests/api/test_chat_endpoint.py::test_chat_endpoint_returns_schema`, và — chỉ nếu Lớp 2 đạt cổng A/B để nối mặc định vào `api/main.py` & `eval/run_eval.py` — cập nhật chữ ký `_StubReranker.__init__` trong `tests/api/test_chat_endpoint.py`, `tests/api/test_health.py` và `tests/eval/test_run_eval_stages.py`).

---

## 3. Ràng buộc (Constraints)

- **Môi trường & tài nguyên:** Laptop `16 GB` RAM CPU-only, Windows PowerShell 5.1 (dùng `;`, `$env:PYTHONUTF8="1"`, here-string `@' ... '@ | python -m uv run --no-sync python -`). Đảm bảo `PORT_3000/6333/8000 = 0` và không tiến trình nào khóa `data/index/qdrant` trước khi rebuild index / chạy eval / chạy `pytest`. Giữ `0` gói `nvidia-`/`triton`/`cuda-` trong `uv.lock`.
- **Bảo mật & dữ liệu:** `0` PII trong `data/{raw,processed,index}` và git repo. Không đọc, in, stage hay commit `.env`, API key, `HANDOFF.md`, `data/{raw,processed,index,logs}`, `eval/{contexts,answers_,cache}*.jsonl`, `.superpowers/`, `web/.next`.
- **Tương thích ngược:**
  - `manifest.csv` 7 cột cũ (thiếu `doc_tier`, `superseded_by`, `source_note`) vẫn nạp hợp lệ.
  - `chunks.jsonl` / Qdrant payload cũ (thiếu `doc_type`, `doc_tier`, `superseded_by`) vẫn deserialize hợp lệ qua `infer_doc_tier()`.
  - Các object `Source` tối giản trong test/mock hoặc `SourceItem` cũ trong `sessionStorage` (`ctut.conversations.v1`, không dùng `localStorage`) không có các trường mới vẫn render sạch trên UI.
- **Frontend & CSS:** `0` mã màu cứng ngoài `web/src/app/tokens.css`; giữ tap target `>= 45px` trên mobile; luôn chạy `npm run build` **SAU** `npx playwright test`.

---

## 4. Các phương án đã cân nhắc (Approaches)

| Phương án | Ưu điểm | Nhược điểm / Đánh đổi | Quyết định |
|---|---|---|---|
| **A. Phân tầng `doc_tier` 2 lớp + Làm mới corpus có kiểm soát (10 tài liệu 2026 sạch) + Nhãn độ tươi UI** | Giải quyết tận gốc tình trạng 10 báo cáo lấn át Top-30 (`+12.6%` R@5 ngay ở pre-rerank), bảo toàn 100% `dev` `gold_refs` hiện hữu, minh bạch ngày ban hành & văn bản tham khảo cũ cho sinh viên | Chạm đồng bộ schema nhỏ từ ingest → retrieval → API → UI (tất cả đều tương thích ngược) | **Chọn** |
| **B. Chuyển thẳng `effective=false` cho 10 báo cáo tự đánh giá và `Sổ tay 2023`** | Sửa ít code | Phá vỡ `20+` `dev` `gold_refs`, mất dữ liệu chuẩn đầu ra CNTT/KTPM và thông tin đồng phục/bảng điểm cá nhân | Loại |
| **C. Chỉ nạp tài liệu mới mà không khử nhiễu RRF** | Không phải đụng `hybrid.py`/`reranker.py` | 10 báo cáo chiếm `81.3%` chunks tiếp tục chặn quy chế 2025–2026 khỏi Top-15 trước cross-encoder | Loại |

---

## 5. Thiết kế chi tiết (Detailed Design)

### 5.1. Schema dữ liệu, Manifest & Validation

Các tệp chạm tới:
- `src/ctut_rag/ingest/models.py`
- `src/ctut_rag/ingest/manifest.py`
- `src/ctut_rag/ingest/chunker.py`
- `src/ctut_rag/retrieval/_serde.py`
- `src/ctut_rag/retrieval/store.py`
- `src/ctut_rag/retrieval/index_io.py`
- `scripts/validate_manifest.py`
- `scripts/build_index.py`
- `scripts/crawl_ctut.py` *(mở rộng `_MANIFEST_FIELDS` & `write_manifest_csv` sang 12 cột có quote RFC-4180 để không làm rơi 3 cột mới)*

#### Kiểu dữ liệu & hàm thuần dùng chung (`src/ctut_rag/ingest/models.py`)
```python
DocTier = Literal["primary", "handbook", "report"]
VALID_DOC_TIERS: frozenset[str] = frozenset({"primary", "handbook", "report"})
FreshnessTag = Literal["current", "handbook", "reference", "aging"]
```

- `infer_doc_tier(doc_id: str, title: str = "", doc_type: str | None = None) -> DocTier`:
  - Chuẩn hóa `doc_id` và `title` về chữ thường, gộp khoảng trắng; chuẩn hóa cả dạng bỏ dấu (`-`/khoảng trắng) để khớp an toàn cả slug lẫn tiêu đề tiếng Việt có dấu (`doc_type` được giữ trong chữ ký để mở rộng tương lai nếu cần).
  - Nếu chứa `"bao-cao-tu-danh-gia"` hoặc `"bao-cao-thuong-nien"` (hoặc `"bao cao tu danh gia"` / `"bao cao thuong nien"` trong `title` đã bỏ dấu) → `"report"`.
  - Nếu chứa `"so-tay-sinh-vien"` (hoặc `"so tay sinh vien"` trong `title` đã bỏ dấu) → `"handbook"`.
  - Ngược lại → `"primary"`.
- `is_superseded(superseded_by: str | None) -> bool`: trả `bool(superseded_by and superseded_by.strip())` — dùng chung nhất quán giữa `compute_freshness`, `rrf_fuse`, `CrossEncoderReranker`, và `format_chunk_block`.
- `compute_freshness(doc_tier: DocTier, issued_date: date | None, superseded_by: str | None = None, *, current_min_year: int = 2025) -> FreshnessTag`:
  1. `doc_tier == "report"` → `"reference"`
  2. `is_superseded(superseded_by)` → `"aging"`
  3. `doc_tier == "handbook"` → `"handbook"`
  4. `issued_date is not None and issued_date.year < current_min_year` → `"aging"`
  5. Ngược lại → `"current"`

*(Chú ý thứ tự ưu tiên: `report` luôn hiển thị là `reference` bất kể năm ban hành; văn bản bị thay thế có `superseded_by` luôn là `aging` kể cả `Sổ tay 2023` — nhờ vậy `Sổ tay 2023` mang `doc_tier="handbook"` ở tầng xếp hạng nhưng vẫn gắn nhãn cảnh báo `Tham khảo cũ (2023)` trên UI khi người dùng xem trích dẫn!)*

#### Trường mở rộng ở cuối dataclass (giữ nguyên thứ tự tham số vị trí)
- **`Document`:**
  - `doc_tier: DocTier = "primary"`
  - `superseded_by: str | None = None`
  - `source_note: str | None = None`
- **`Chunk`:**
  - `doc_type: str | None = None`
  - `doc_tier: DocTier = "primary"`
  - `superseded_by: str | None = None`

#### Phân tích cú pháp & kiểm tra tính hợp lệ
- **`src/ctut_rag/ingest/manifest.py`:**
  - Giữ nguyên `REQUIRED_COLUMNS` (7 cột cũ) để mọi fixture CSV hiện hữu không bị vỡ.
  - Cột tùy chọn `doc_tier`: nếu vắng mặt hoặc ô trống → gọi `infer_doc_tier(doc_id, title, doc_type)`; nếu có giá trị → `.strip().lower()`, kiểm tra nằm trong `VALID_DOC_TIERS`, sai thì `raise ManifestError(...)` kèm số dòng `row_num`.
  - Cột tùy chọn `superseded_by`: `.strip() or None`.
  - Cột tùy chọn `source_note`: `.strip() or None`.
- **`src/ctut_rag/ingest/chunker.py`:**
  - Khi tạo `Chunk`, sao chép thêm `doc_type=doc.doc_type`, `doc_tier=doc.doc_tier`, `superseded_by=doc.superseded_by`.
- **`src/ctut_rag/retrieval/_serde.py`:**
  - `chunk_to_record(chunk)`: ghi thêm `"doc_type"`, `"doc_tier"`, `"superseded_by"`.
  - `record_to_chunk(record)`:
    - Đọc `"doc_type"` và `"superseded_by"` qua `_optional_str`.
    - Đọc `"doc_tier"`: nếu khóa không tồn tại hoặc giá trị `None` → gọi `infer_doc_tier(doc_id, title, doc_type)`. Nếu có giá trị nhưng không phải `str` hoặc không thuộc `VALID_DOC_TIERS` → `raise ValueError(...)`.
- **`src/ctut_rag/retrieval/store.py`:**
  - Thêm `VectorStore.sample_payload() -> dict[str, Any] | None` dùng `scroll(collection_name=self.collection_name, limit=1, with_payload=True, with_vectors=False)` để kiểm tra schema payload thực tế đang lưu trong Qdrant.
- **`scripts/build_index.py` & `src/ctut_rag/retrieval/index_io.py`:**
  - `PAYLOAD_SCHEMA_VERSION = 2` và helper `compute_file_sha256(path: Path) -> str` (băm `chunks.jsonl`).
  - `scripts/build_index.py` ghi thêm `"payload_schema_version": 2` và `"chunks_sha256": <sha256>` vào `index_meta.json`, đồng thời ghi marker đồng bộ `index_dir / ".qdrant_sync.json"` (`{"chunks_sha256": ..., "payload_schema_version": 2}`) sau khi `store.upsert(...)` thành công.
  - `restore_index(store, index_dir, embedder)`: khi `existing == len(chunks) and dim_matches`, **kiểm tra thêm**: (a) `store.sample_payload()` chứa đủ 3 khóa `v1.1` `("doc_type", "doc_tier", "superseded_by")`, và (b) nếu `store.url_or_path != ":memory:"`, tệp `index_dir / ".qdrant_sync.json"` tồn tại và khớp cả `chunks_sha256` lẫn `payload_schema_version == 2`. Nếu lệch bất kỳ điều kiện nào → `store.reset()`, re-upsert từ `embed_cache` (`0` re-encode với các chunk không đổi text), và cập nhật lại `.qdrant_sync.json`. *(Ngăn chặn triệt để payload Qdrant cũ ghi đè metadata mới từ `chunks.jsonl` do `rrf_fuse` ưu tiên `dense_hits` đứng trước.)*
- **`scripts/validate_manifest.py`:**
  - Kiểm tra `doc.doc_tier in VALID_DOC_TIERS`.
  - Bảo vệ `docs_by_id` không bị ghi đè khi có `doc_id` trùng.
  - Kiểm tra `doc.superseded_by` (khi khác `None`):
    0. Không được là chuỗi trắng/có khoảng trắng thừa (từ chối đầu vào `Document` tạo bằng code có `superseded_by="  "` hoặc `" doc "`).
    1. Không được trỏ về chính nó (`doc.superseded_by == doc.doc_id`).
    2. Phải tồn tại trong manifest (`doc.superseded_by in docs_by_id`).
    3. Không được tạo chu trình (`A -> B -> ... -> A`, duyệt đồ thị có ghi nhận `visiting`/`visited`; đảm bảo DAG chung đích như `QĐ 731 -> QĐ 425` và `QĐ 46 -> QĐ 425` không bị báo nhầm).
    4. Nếu `doc.effective is True`, thì tài liệu đích `docs_by_id[doc.superseded_by].effective` **phải là `True`** (không cho phép tài liệu tham khảo còn hiệu lực trỏ tới văn bản đã hết hiệu lực).
  - Giữ nguyên kiểm tra `http`/`https` cho `source_url`, kiểm tra đường dẫn tương đối không vượt root, file tồn tại và `size > 0`, trùng `doc_id`/path.
- **`scripts/crawl_ctut.py`:**
  - Mở rộng `_MANIFEST_FIELDS` và `write_manifest_csv` ghi đủ 12 cột (gồm `doc_tier`, `superseded_by`, `source_note`) bằng `csv.DictWriter` chuẩn RFC-4180 để không làm mất dữ liệu khi `source_note` có dấu phẩy.

---

### 5.2. Kế hoạch Làm mới Corpus & Rà soát `data/manifest.csv`

#### A. Kết quả phân loại 12 tệp tại `C:\Users\LENOVO\Downloads\RAG CTUT`

| Nhóm | Tệp gốc | Lý do / Kết quả kiểm tra | Hành động |
|---|---|---|---|
| **Nạp mới (3)** | `TB về việc cấp giấy xác nhận cho sinh viên.pdf` | `TB 777/TB-ĐHKTCN` (`2026-07-09`), quy trình & lịch 4 đợt tạm hoãn NVQS, vay vốn `QĐ 29/2025/QĐ-TTg` & `QĐ 157/2007/QĐ-TTg`, học bổng (2 trang scan, `0` PII) | **Nạp** (`thu_tuc_hoc_vu`, `primary`) |
| | `468_LH-_cungcapdanhsach_nusinh_nhanhocbong.pdf` | `CV 468/LH` (`2026-10-16`, dấu đến CTUT số 2345 ngày `19/10/2026`) + TB Học bổng Saigonchildren 30 suất cho nữ sinh CTUT 2026–2027 (6 trang scan, `0` PII) | **Nạp** (`hoc_bong`, `primary`) |
| | `Biểu mẫu_Đơn đề nghị xóa tên.docx` | Biểu mẫu trống chính thức của CTUT (CVHT / Khoa / Phòng CTCT-SV-KN / Phòng QLĐT), `0` PII | **Nạp** (`thu_tuc_hoc_vu`, `primary`) |
| **Bỏ qua (1)** | `8284-bgddt-huongdanquanly-dienthoai-thongminh-20261121031642-e.pdf` | Văn bản khung cấp Bộ GD&ĐT (`18/11/2026`) về điện thoại thông minh/MXH, dễ làm loãng quy chế nội bộ CTUT (đã chốt với người dùng) | **Bỏ qua** |
| **Trùng SHA-256 (5)** | `1374-2026-tb-tcxh-hk12026-2027-20261126034211-e.pdf` | Trùng `hp-thong-bao-nop-ho-so-tro-cap-xa-hoi-hoc-ky-1-nam.pdf` | **Bỏ qua** |
| | `1375-2026-tb-mghp-hk22026-2027-20261126034316-e.pdf` | Trùng `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026.pdf` | **Bỏ qua** |
| | `BÁO CÁO_HỆ THỐNG KHUYẾN NGHỊ GIA SƯ...pdf` | Trùng SHA-256 tuyệt đối với tệp `1375-2026-tb-mghp-hk22026-2027` (lưu nhầm tên) | **Bỏ qua** |
| | `614-tb-dhktcn-thongbao-nophocphi-namhoc-2026-2027.pdf` | Trùng `hp-thong-bao-614-tb-dhktcn-ve-viec-nop-hoc-phi-nam.pdf` | **Bỏ qua** |
| | `mau don xin MGHP.doc` | Trùng `tt-mau-1-don-de-nghi-mien-giam-hoc-phi-nd-238-2025.doc` | **Bỏ qua** |
| **Loại bỏ (3)** | `Danh Sach Vinh danh - In bảng.pdf` | **Chứa PII sinh viên** (8 trang: Mã SV, ngày sinh, giới tính, lớp, điểm HT/RL) | **Loại bỏ bắt buộc** |
| | `332-cv-btgtu-tuyentruyen-chiendich-30ngaydem-...pdf.pdf` | Công văn tuyên truyền chiến dịch môi trường của Thành ủy Cần Thơ (ngoài phạm vi) | **Loại bỏ** |
| | `thungo-20261119113400-e.pdf` | Thư ngỏ tuyển thực tập sinh thương mại của doanh nghiệp tư nhân (ngoài phạm vi) | **Loại bỏ** |

#### B. Danh mục 10 tài liệu mới 2026 cần nạp

| # | `doc_id` | `doc_type` | `doc_tier` | `issued_date` | `source_url` | `path` | Cách lấy & quy tắc fallback |
|---:|---|---|---|---|---|---|---|
| 1 | `qc-so-tay-sinh-vien-ctut-2026` | `quy_che_dao_tao` | `handbook` | `2026-06-12` | `https://phongctct.ctuet.edu.vn/so-tay-sinh-vien-2026/` | `data/raw/quy_che_dao_tao/qc-so-tay-sinh-vien-ctut-2026.html` | Dùng `browser` subagent duyệt 25 trang Canva viewer công khai, chỉ lấy DOM của **active slide** (không lẫn text slide kế cận), giữ cấu trúc `<h1>/<h2>/<p>/<li>` và ghi URL đích thành chữ hiển thị (xem quy tắc HTML bên dưới). Gắn `source_note="Trích xuất DOM từ liên kết Canva công khai trên trang Sổ tay sinh viên 2026 (25 trang)."`. **Fallback/skip:** nếu gặp tường đăng nhập/CAPTCHA, không thể trích xuất sạch `>= 20/25` trang, hoặc nội dung lỗi/đứt đoạn → **bỏ qua tạm thời** (không cố vượt rào), để trống `qc-so-tay-sinh-vien-ctut-2023.superseded_by`, ghi nhận rõ vào `docs/report.md` §20 và đề nghị người dùng xuất PDF thủ công ở lượt bổ sung sau. |
| 2 | `tt-thong-bao-777-tb-dhktcn-cap-giay-xac-nhan-sv-2026` | `thu_tuc_hoc_vu` | `primary` | `2026-07-09` | `https://phongctct.ctuet.edu.vn/dang-ky-xac-nhan-online/` | `data/raw/thu_tuc_hoc_vu/tt-thong-bao-777-tb-dhktcn-cap-giay-xac-nhan-sv-2026.pdf` | Copy từ `Downloads\RAG CTUT`, OCR bằng `parse_corpus.py`. `source_note="Nguồn: tệp PDF nhóm lớp (TB 777/TB-ĐHKTCN 09/07/2026), đối chiếu cổng đăng ký xác nhận online Phòng CTCT-SV-KN."`. |
| 3 | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` | `thu_tuc_hoc_vu` | `primary` | `2026-11-12` | `https://phongctct.ctuet.edu.vn/dang-ky-xac-nhan-online/` | `data/raw/thu_tuc_hoc_vu/tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026.html` | Lưu HTML sạch (`<main>`) từ WP REST API `wp-json/wp/v2/pages?slug=dang-ky-xac-nhan-online` (`3,140` ký tự hướng dẫn + 4 liên kết biểu mẫu / TB 125 đã ghi kèm URL thành chữ hiển thị). |
| 4 | `hb-cong-van-468-lh-hoc-bong-saigonchildren-nu-sinh-2026` | `hoc_bong` | `primary` | `2026-10-16` | `https://phongctct.ctuet.edu.vn/category/khen-thuong-ky-luat/hoc-bong/` | `data/raw/hoc_bong/hb-cong-van-468-lh-hoc-bong-saigonchildren-nu-sinh-2026.pdf` | Copy từ `Downloads\RAG CTUT` (6 trang, OCR qua `parse_corpus.py`). `source_note="Nguồn: tệp PDF nhóm lớp (CV 468/LH ngày 16/10/2026, dấu đến CTUT số 2345 ngày 19/10/2026); trỏ chuyên mục Học bổng Phòng CTCT-SV-KN vì chưa có link tải trực tiếp."`. |
| 5 | `tt-bieu-mau-don-de-nghi-xoa-ten-sinh-vien-ctut` | `thu_tuc_hoc_vu` | `primary` | `2026-05-20` *(dùng ngày cập nhật xác minh trên `/bieu-mau/`, KHÔNG tin `core_properties.created` cũ của template Word)* | `https://phongctct.ctuet.edu.vn/bieu-mau/` | `data/raw/thu_tuc_hoc_vu/tt-bieu-mau-don-de-nghi-xoa-ten-sinh-vien-ctut.docx` | Copy từ `Downloads\RAG CTUT`. `source_note="Nguồn: biểu mẫu nhóm lớp; trỏ trang Biểu mẫu Phòng CTCT-SV-KN (cập nhật 20/05/2026)."`. |
| 6 | `hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027` | `hoc_bong` | `primary` | `2026-09-19` | `https://phongctct.ctuet.edu.vn/thong-bao-tiep-nhan-ho-so-quy-tiep-suc-tai-nang-an-giang-nam-hoc-2026-2027/` | `data/raw/hoc_bong/hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027.pdf` | Tải trực tiếp `https://phongctct.ctuet.edu.vn/wp-content/uploads/2026/09/2026-1034-tb-tiepnhan-hoso-quytainang-an.pdf` (kiểm tra Magic bytes `%PDF-` và `size > 0`). |
| 7 | `qc-ke-hoach-tuan-sinh-hoat-cong-dan-sinh-vien-2026-2027` | `quy_che_dao_tao` | `primary` | `2026-08-11` | `https://phongctct.ctuet.edu.vn/ke-hoach-to-chuc-tuan-sinh-hoat-cong-dan-sinh-vien-nam-hoc-2026-2027/` | `data/raw/quy_che_dao_tao/qc-ke-hoach-tuan-sinh-hoat-cong-dan-sinh-vien-2026-2027.pdf` | Tải PDF từ Google Drive `1u0QdXKB7vVWQr6eXZ-x6bhkDf8n62WFN`; nếu Drive chặn tải tự động thì tải 9 ảnh `lh3.googleusercontent.com` từ bài đăng WP REST API, ghép thành PDF 9 trang bằng `pymupdf` để `parse_corpus.py` OCR. |
| 8 | `hp-huong-dan-tra-cuu-ma-so-bhyt-2026` | `hoc_phi` | `primary` | `2026-08-11` | `https://phongctct.ctuet.edu.vn/huong-dan-tra-cuu-ma-so-bhyt/` | `data/raw/hoc_phi/hp-huong-dan-tra-cuu-ma-so-bhyt-2026.pdf` | Tải 2 ảnh hướng dẫn từ bài đăng WP REST API, ghép thành PDF 2 trang bằng `pymupdf` và OCR. **Cổng chất lượng OCR:** nếu văn bản trích xuất `< 80` ký tự có nghĩa hoặc quá nhiễu (chữ rời/vô nghĩa), loại khỏi manifest và ghi nhận lý do vào báo cáo Cụm 2. |
| 9 | `qc-ke-hoach-nam-hoc-2026-2027-ctut` | `quy_che_dao_tao` | `primary` | *Đọc ngày ban hành trên trang 1 PDF; fallback `2026-06-01`* | `https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1683` | `data/raw/quy_che_dao_tao/qc-ke-hoach-nam-hoc-2026-2027-ctut.pdf` | Tải PDF từ Google Drive `1gZCJSCl6xq7t37ucpHKv_BPhuFz07Vnd` (kiểm tra Magic bytes `%PDF-`). Nếu không tải được hoặc là file ảnh/Excel, ghi nhận rõ vào báo cáo Cụm 2 và không nạp file lỗi. |
| 10 | `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` | `thu_tuc_hoc_vu` | `primary` | *Lấy ngày đăng thực tế trên `NewsID=1526` (fallback `2023-08-28` nếu trang không ghi ngày)* | `https://pdaotao.ctuet.edu.vn/NewsDetail.aspx?NewsID=1526` | `data/raw/thu_tuc_hoc_vu/tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut.html` | Trích xuất chỉ phần nội dung bài viết chính + link Google Form (`1FAIpQLScFMSw4...` ghi kèm URL thành chữ hiển thị), loại sạch menu/sidebar khảo sát của `pdaotao`. |

- **An toàn tải tệp & tái parse (#1, #3, #6, #7, #8, #9, #10):**
  - Mọi lượt tải web/Google Drive bắt buộc tái sử dụng `scripts/crawl_ctut.py::_SafeRedirectHandler` (hoặc hàm kiểm tra IP/redirect tương đương), allowlist tên miền (`*.ctuet.edu.vn`, `drive.google.com`, `drive.usercontent.google.com`, `lh3.googleusercontent.com`), giới hạn dung lượng `MAX_ATTACHMENT_BYTES`, và xác thực magic bytes (`%PDF-` cho PDF; header JPEG/PNG/WebP trước khi ghép bằng `pymupdf` cho ảnh).
  - Với HTML trích xuất từ Canva (#1): dùng `html.escape()` cho mọi văn bản/URL, loại bỏ chữ chrome giao diện Canva (`Trang X/25`, thanh công cụ/chia sẻ), tuyệt đối không chép `<script>` hay `<iframe>`.
  - Do `scripts/parse_corpus.py` mặc định `--resume=True`, bắt buộc xóa `data/processed/<doc_id>.jsonl` cũ trước khi chạy lại mỗi khi chỉnh sửa/tải lại tệp thô của tài liệu mới.
- **Quy tắc bảo toàn liên kết cho 3 tệp HTML mới (#1, #3, #10):** `src/ctut_rag/ingest/parsers.py::parse_html()` hiện gọi `.get_text(" ", strip=True)` nên bỏ qua thuộc tính `href`. Để **không thay đổi hành vi `parse_html()` dùng chung** (giữ nguyên toàn bộ text/cache HTML cũ và test `test_parsers.py`), script lưu 3 tệp HTML mới phải tự viết phẳng URL ngay trong văn bản hiển thị — ví dụ `<a href="https://...">Tên liên kết</a> (https://...)` (tránh lặp nếu chữ hiển thị đã chứa chính URL đó).
- **Ghi chú minh bạch cho tài liệu #1 (`Sổ tay 2026`):** Trang 3–4 của Sổ tay 2026 là **danh bạ công vụ công khai** của 9 cán bộ Phòng CTCT-SV-KN (tên, chức danh, email `@ctuet.edu.vn`, số điện thoại công tác do trường công bố công khai trên cổng thông tin) — không phải dữ liệu cá nhân sinh viên nên hợp lệ để phục vụ tra cứu đầu mối hỗ trợ.
- **Cổng kiểm duyệt PII tự động (tín hiệu OR độc lập) + rà soát thủ công 100%:** Trước khi đưa bất kỳ tài liệu mới nào vào `data/manifest.csv`, chạy script kiểm tra trên toàn bộ văn bản sau parse/OCR (sau Unicode NFC + bỏ dấu); **cảnh báo/chặn ngay khi chạm BẤT KỲ tín hiệu độc lập nào sau đây**:
  1. Từ khóa trong `scripts/crawl_ctut.py::_PII_AND_NOISE_KEYWORDS` ở tiêu đề/đầu văn bản, hoặc các tiêu đề cột bảng sinh viên: `ma sv`, `ma so sv`, `mssv`, `ma sinh vien`, `ma so sinh vien`, `cccd`, `cmnd`, `danh sach sinh vien`, `danh sach vinh danh`, `danh sach tot nghiep`.
  2. Mật độ mã số sinh viên độc lập (gồm cả mã chữ+số như `CT210099`/`B2100123`, **không cần đi kèm từ khóa tiêu đề**): `>= 5` mã khác nhau khớp `\b(?:[A-Z]{1,4})?(?:1[6-9]|2[0-9])\d{5,8}\b`; hoặc `>= 1` mã nếu xuất hiện cùng từ khóa tiêu đề ID/ngày sinh.
  3. Email sinh viên (`@student.ctuet.edu.vn`), email cá nhân (`@gmail.com`, `@yahoo.com`, ...), CCCD 12 số (`\b0\d{11}\b`), số điện thoại (`src/ctut_rag/_redaction.py::_PHONE_RE`), hoặc `>= 5` ngày sinh dạng sinh viên (`\b\d{2}/\d{2}/(?:199\d|200\d)\b`).
  - Ngoại lệ **chỉ** áp dụng sau kiểm tra thủ công cho danh bạ công vụ công khai của trường (trang 3–4 `Sổ tay 2026` và số máy/email phòng ban chính thức cuối thông báo).
  - **Bắt buộc rà soát thủ công `preview` văn bản của 100% tài liệu mới được nạp (`<= 10` tài liệu)**, không chỉ khi có cảnh báo.

#### C. Rà soát 102 dòng hiện hữu trong `data/manifest.csv`

- **Phân loại `doc_tier`:**
  - `report` (**11 tài liệu**, giữ `effective=true`): 10 tài liệu `ctdt-bao-cao-tu-danh-gia-*` + `qc-bao-cao-thuong-nien-nam-2024-truong-dai-hoc-ky-t`.
  - `handbook` (**2 tài liệu**, giữ `effective=true`): `qc-so-tay-sinh-vien-ctut-2023` và `qc-so-tay-sinh-vien-ctut-2026`.
  - `primary`: tất cả tài liệu còn lại.
- **Chuyển `effective=false` (chỉ 2 tài liệu `0` `dev` `gold_refs`, đã lỗi thời rõ ràng):**
  1. `ctdt-chuong-trinh-dao-tao-httt-cac-nam-4` (CTĐT HTTT Khóa 6 năm 2018).
  2. `hp-huong-dan-thuc-hien-mien-giam-hoc-phi-theo-nghi` (Hướng dẫn MGHP theo NĐ 81/2021 ngày `2024-12-02`, đã thay bằng `TB 1375` theo NĐ 238/2025).
- **Giữ `effective=true` làm tham khảo + gắn `superseded_by` (đều đã đối chiếu có tài liệu đích `effective=true`):**
  1. `hp-quyet-dinh-731-qd-dhktcn-ve-muc-thu-hoc-phi-nam` → `hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam` *(theo quyết định #3 của người dùng: giữ biểu phí `2025–2026` làm tham khảo)*
  2. `hp-quyet-dinh-46-qd-dhktcn-ve-muc-thu-hoc-phi-nam-h` → `hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam` *(theo quyết định #3 của người dùng)*
  3. `qc-so-tay-sinh-vien-ctut-2023` → `qc-so-tay-sinh-vien-ctut-2026` *(giữ `20` `dev` refs, trong đó 2 ref duy nhất về bảng điểm & đồng phục)*
  4. `hp-nghi-dinh-ve-co-cau-thu-quan-ly-hoc-phi-doi-voi` → `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026` *(giữ 3 câu `dev` hỏi đích danh NĐ 81)*
  5. `tt-quy-trinh-cap-giay-xac-nhan-sinh-vien` → `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026`
  6. `hb-ho-tro-tiep-suc-khen-thuong-cua-quy-tiep-suc-tai` → `hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027`
  *(Điều kiện an toàn: nếu tài liệu #1 hoặc #6 tải/trích xuất thất bại hoặc không qua cổng kiểm duyệt PII/parse, KHÔNG điền `superseded_by` tương ứng cho `qc-so-tay-sinh-vien-ctut-2023` hoặc `hb-ho-tro-tiep-suc-khen-thuong-cua-quy-tiep-suc-tai` — để `validate_manifest.py` luôn xanh mà không trỏ tới `doc_id` thiếu.)*
- **Giữ nguyên `superseded_by` trống cho `QĐ 400 (2021)`** (`qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin-2`): vẫn là quy chế hiện hành cho khóa 2021–2024 qua bộ lọc `cohort_to=2024` (nhãn UI tự hiển thị `Văn bản cũ (2021)` nhờ `issued_date.year < 2025`, không gắn mác "đã thay thế" gây hiểu nhầm cho sinh viên K2021–2024).

---

### 5.3. Kiến trúc Khử nhiễu Xếp hạng 2 Lớp & Prompt Metadata

Các tệp chạm tới:
- `src/ctut_rag/retrieval/hybrid.py`
- `src/ctut_rag/retrieval/reranker.py`
- `src/ctut_rag/generation/prompts.py`
- `src/ctut_rag/api/main.py`
- `eval/run_eval.py`

#### Lớp 1 — Pre-rerank (`src/ctut_rag/retrieval/hybrid.py`)
- Hằng số xuất khẩu:
  ```python
  DEFAULT_TIER_WEIGHTS: dict[str, float] = {"primary": 1.0, "handbook": 0.85, "report": 0.35}
  DEFAULT_SUPERSEDED_WEIGHT: float = 0.75
  ```
- Mở rộng `rrf_fuse(...)` (tương thích ngược 100% — các tham số mới đều keyword-only và mặc định giữ nguyên hành vi RRF thuần):
  ```python
  def rrf_fuse(
      rankings: Sequence[Sequence[RetrievedChunk]],
      k: int = 60,
      top_n: int | None = None,
      *,
      tier_weights: Mapping[str, float] | None = None,
      superseded_weight: float = 1.0,
      max_report_chunks: int | None = None,
      max_chunks_per_doc: int | None = None,
  ) -> list[RetrievedChunk]:
  ```
  - **Ràng buộc validation:**
    - `superseded_weight` và mọi giá trị trong `tier_weights` phải là số thực hữu hạn `(0.0, 1.0]` (từ chối `bool`, `NaN`, `Inf`, `<= 0`, `> 1.0`). Giới hạn trần `<= 1.0` đảm bảo điểm RRF có trọng số **không bao giờ vượt quá `2.0 / (k + 1)`**, giữ nguyên invariant `max_rrf` trong `src/ctut_rag/api/main.py` và `_MAX_HYBRID_RRF_SCORE` trong `eval/run_eval.py`.
    - `max_report_chunks` và `max_chunks_per_doc` (nếu khác `None`) phải là số nguyên `>= 1` qua `require_int`.
  - **Tính điểm & sắp xếp:**
    - Điểm gốc `base = sum(1.0 / (k + rank))`.
    - Hệ số phân tầng `tier_w = tier_weights.get(chunk.doc_tier, 1.0) if tier_weights is not None else 1.0`.
    - Hệ số thay thế `sup_w = superseded_weight if is_superseded(chunk.superseded_by) else 1.0`.
    - `score = base * tier_w * sup_w`.
    - Sắp xếp tất định theo `(-score, best_rank[cid], first_seen[cid], cid)`.
  - **Lọc đa dạng + backfill an toàn:**
    - Khi cả `max_report_chunks` và `max_chunks_per_doc` đều là `None`: trả thẳng `ordered[:top_n]`.
    - Ngược lại: duyệt theo thứ tự đã xếp hạng: nếu chunk có `doc_tier == "report"` và `report_count >= max_report_chunks`, hoặc `doc_counts[doc_id] >= max_chunks_per_doc` → đẩy vào `overflow`; ngược lại đẩy vào `selected` và tăng bộ đếm. Dừng sớm khi `top_n is not None and len(selected) >= top_n`.
    - Nếu `top_n is None` hoặc `len(selected) < top_n`: backfill phần còn thiếu từ `overflow` theo đúng thứ tự điểm để các câu hỏi chỉ khớp với báo cáo hoặc corpus test nhỏ **không bao giờ bị thiếu/mất kết quả**.
    - Điểm lưu trong `RetrievedChunk.score` là `score` đã nhân trọng số.
- Cập nhật `HybridRetriever.__init__` mặc định (cập nhật cả API và `eval/run_eval.py` khi khởi tạo `HybridRetriever`):
  ```python
  candidate_multiplier: int = 6
  min_pool_k: int = 80
  tier_weights: Mapping[str, float] | None = DEFAULT_TIER_WEIGHTS
  superseded_weight: float = DEFAULT_SUPERSEDED_WEIGHT
  max_report_chunks: int | None = 2
  max_chunks_per_doc: int | None = 4
  ```
  - Validation `min_pool_k`: `require_int(min_pool_k, name="min_pool_k") >= 0` (cho phép `0` để cấu hình `raw_rrf` tắt sàn 80).
  - `pool_k = max(k * self.candidate_multiplier, self.min_pool_k, k)` (chi phí bổ sung `< 5ms` trên ~7.5k chunks, đảm bảo quy chế chính thống lọt vào pool ngay cả khi báo cáo chiếm `81%`).
  - `max_report_chunks` là **trần chính xác** được truyền thẳng vào `rrf_fuse` (không tự động ép xuống theo `k // 4`, tránh gây bất ngờ khi caller/test truyền giá trị rõ ràng).
  - *Kiểm tra tương thích test hiện hữu:* trong `tests/retrieval/test_hybrid.py`, `test_unaccented_query_retrieves_same_top1` và `test_hybrid_respects_cohort_and_effective_filters` đều dùng chunk mặc định `doc_tier="primary"`, `superseded_by=None` và `k <= 6` nên hoàn toàn tương thích (và vẫn kiểm chứng được bằng test mới với `report`/`superseded_by`).
  - *Kiểm tra `eval/run_eval.py`:* thêm tham số CLI `--ranking-profile {raw_rrf,tier_l1,tier_l1_l2}` (tách biệt sạch với file context `v1.0.0` cũ), đồng thời **luôn gọi `restore_index(store, active_index_dir, embedder)`** trước khi chạy hybrid retrieve (khi `active_retriever is None` và tồn tại `chunks.jsonl`) để Qdrant không bao giờ lệch payload so với `chunks.jsonl`. Lưu **và kiểm tra resume** đồng thời cả `ranking_profile` lẫn `index_chunks_sha256` ở cả `run_retrieve_stage`, `run_generate_stage` và `run_score_stage` (tương thích ngược nhẹ nhàng khi fixture cũ thiếu khóa).

#### Lớp 2 — Post-rerank (`src/ctut_rag/retrieval/reranker.py`)
- Hằng số đề xuất cho phép thử A/B:
  ```python
  DEFAULT_RERANK_TIER_ORDERING: dict[str, float] = {
      "primary": 1.0,
      "handbook": 0.95,
      "report": 0.80,
  }
  DEFAULT_RERANK_SUPERSEDED_ORDERING: float = 0.90
  ```
- Mở rộng `CrossEncoderReranker.__init__` với 2 tham số keyword-only mặc định tắt (giữ 100% hành vi test cũ):
  - `tier_ordering_weights: Mapping[str, float] | None = None`
  - `superseded_ordering_weight: float = 1.0`
  - Validation tương tự: mọi weight là số thực hữu hạn trong `(0.0, 1.0]`.
- **Invariant bất khả xâm phạm:**
  - `RetrievedChunk.score` **LUÔN** lưu chính xác giá trị `_sigmoid(_coerce_logit(logit))` nguyên bản!
  - Chỉ **khóa sắp xếp** (`sort key`) dùng `-(raw_sigmoid * ordering_w)` (với tie-break theo `idx`), trong đó `ordering_w = tier_w * (superseded_ordering_weight if is_superseded(chunk.superseded_by) else 1.0)`.
  - Nhờ đó, `best_score = max(item.score ...)` so với `min_score = 0.05` trong `RagPipeline` giữ nguyên 100% thang đo đã hiệu chuẩn ở Task 9 (`FP = 8.0%`).
- **Cổng quyết định A/B tách biệt trên index CŨ 102 tài liệu trước khi nối mặc định:**
  - Để không trộn lẫn tác động corpus mới với Lớp 2, đo **cả 2 cấu hình** trên cùng **index 102 tài liệu trước khi làm mới** (`Mốc B0` vs `Mốc C0`, cùng `dev-112`):
    1. **`Mốc B0` (Chỉ Lớp 1):** `--ranking-profile tier_l1` (`HybridRetriever` mặc định mới + `CrossEncoderReranker` thuần, **không** truyền kwargs Lớp 2).
    2. **`Mốc C0` (Lớp 1 + Lớp 2):** `--ranking-profile tier_l1_l2` (`HybridRetriever` mặc định mới + `CrossEncoderReranker(..., tier_ordering_weights=DEFAULT_RERANK_TIER_ORDERING, superseded_ordering_weight=DEFAULT_RERANK_SUPERSEDED_ORDERING)`).
  - Chỉ nối mặc định Lớp 2 vào `api/main.py` và `eval/run_eval.py` nếu **`Mốc C0 >= Mốc B0`** ở cả `Recall@5`, `MRR`, `OOS true-refusal recall` và `FP <= Mốc B0`. Khi chưa nối mặc định, **không** truyền kwargs `tier_ordering_weights`/`superseded_ordering_weight` vào `CrossEncoderReranker(...)` để giữ nguyên tương thích 100% với các stub test. Nếu nối mặc định, cập nhật chữ ký `_StubReranker.__init__` trong cả 3 tệp: `tests/api/test_chat_endpoint.py:501`, `tests/api/test_health.py:124` và `tests/eval/test_run_eval_stages.py:1460`.

#### Metadata trong prompt LLM (`src/ctut_rag/generation/prompts.py`)
- Trong `format_chunk_block(item)`: **giữ nguyên 100%** định dạng hiện tại cho chunk `primary` hiện hành (không làm xáo trộn cache Gemini/Ollama cho tài liệu bình thường); chỉ nối thêm thẻ ngắn vào `meta_parts` khi:
  - `chunk.doc_tier == "report"` → `"Loại: Báo cáo tham khảo"`
  - `chunk.doc_tier == "handbook"` → `"Loại: Sổ tay sinh viên"`
  - `is_superseded(chunk.superseded_by)` → `"Lưu ý: Văn bản tham khảo cũ (đã có bản cập nhật mới hơn)"`

---

### 5.4. API & Nhãn Độ tươi UI

Các tệp chạm tới:
- Backend: `src/ctut_rag/generation/pipeline.py`, `src/ctut_rag/api/schemas.py`, `src/ctut_rag/api/main.py`
- Frontend: `web/src/lib/types.ts`, `web/src/lib/sourceFreshness.ts` *(mới)*, `web/src/components/SourceList.tsx`, `web/src/components/CitationDrawer.tsx`, `web/src/styles/chat.css`, `web/src/styles/citations.css`

#### Hợp đồng Backend (`Source`, `SourceResponse`, `_to_source_responses`)
Thêm 5 trường tùy chọn ở cuối `Source` (`pipeline.py`) và `SourceResponse` (`schemas.py`):
- `issued_date: str | None = None` *(ISO `YYYY-MM-DD`)*
- `doc_type: str | None = None`
- `doc_tier: DocTier = "primary"`
- `freshness: FreshnessTag = "current"`
- `superseded_by: str | None = None`

*(Ghi chú: `_chunk_to_source()` tính `freshness = compute_freshness(chunk.doc_tier, chunk.issued_date, chunk.superseded_by)` và định dạng `issued_date`. `_to_source_responses()` dùng `getattr(src, ..., default)` để an toàn nếu test truyền object `Source` giả tối giản. Cập nhật có chủ đích khẳng định tập khóa JSON ở `tests/api/test_chat_endpoint.py::test_chat_endpoint_returns_schema` dòng 128.)*

#### Hợp đồng Frontend (`web/src/lib/types.ts` & `web/src/lib/sourceFreshness.ts`)
- `SourceItem` trong `web/src/lib/types.ts` thêm các trường **tùy chọn** (tương thích ngược với `sessionStorage` cũ và mock Playwright cũ):
  ```ts
  issued_date?: string | null;
  doc_type?: string | null;
  doc_tier?: "primary" | "handbook" | "report" | null;
  freshness?: "current" | "handbook" | "reference" | "aging" | null;
  superseded_by?: string | null;
  ```
- Module thuần `web/src/lib/sourceFreshness.ts` (dùng relative import `./types` và cú pháp TypeScript erasable để chạy trực tiếp bằng `node --test` trên Node 24, cùng kiểu `createRequire` như `web/tests/conversations.test.ts`):
  - `extractYear(isoDate?: string | null): string | null` — kiểm tra `typeof isoDate === "string"`, khớp neo đầy đủ `^(\d{4})-(\d{2})-(\d{2})$` và xác minh ngày lịch hợp lệ qua `Date.UTC(year, month - 1, day)` round-trip (loại `"2025-99-99"`, `"2025-02-31"`).
  - `formatIssuedDateVi(isoDate?: string | null): string | null` — chuyển ISO hợp lệ `YYYY-MM-DD` → `DD/MM/YYYY`; trả `null` nếu không hợp lệ.
  - `getSourceFreshnessMeta(src: SourceItem): SourceFreshnessMeta | null` — whitelist nghiêm ngặt `src.freshness` trong `{"current", "handbook", "reference", "aging"}` (trả `null` khi thiếu hoặc giá trị lạ từ `sessionStorage` cũ). Khi hợp lệ, trả `{ chipLabel, drawerLabel, tone, formattedDate, supersededNotice }`:

| `freshness` | Nhãn chip (`SourceList`) | Nhãn ngăn (`CitationDrawer`) | `tone` | Token CSS sử dụng (`tokens.css`) |
|---|---|---|---|---|
| `"current"` | `Hiện hành YYYY` *(hoặc `Hiện hành`)* | `Hiện hành (YYYY)` *(hoặc `Hiện hành`)* | `"pass"` | `--color-pass`, `--color-pass-bg`, `--color-pass-border` |
| `"handbook"` | `Sổ tay YYYY` *(hoặc `Sổ tay`)* | `Sổ tay sinh viên (YYYY)` | `"info"` | `--color-primary`, `--color-info-bg`, `--color-info-border` |
| `"reference"` | `Báo cáo YYYY` *(hoặc `Báo cáo`)* | `Báo cáo tham khảo (YYYY)` | `"neutral"` | `--color-muted`, `--color-surface-alt`, `--color-border-strong` |
| `"aging"` | `Cũ YYYY` *(không `superseded_by`)* / `Bản cũ YYYY` *(có `superseded_by`)* | `Tham khảo cũ (YYYY)` *(có `superseded_by`)* / `Văn bản cũ (YYYY)` | `"warn"` | `--color-accent-ink`, `--color-warn-bg`, `--color-warn-border` |

- **Hiển thị trong `SourceList.tsx`:**
  - Chèn `<span className="source-freshness source-freshness-{tone}">{meta.chipLabel}</span>` ngay trước `.source-title` (sau `.source-badge`), với `flex-shrink: 0` để giữ chip **gọn 1 dòng trên desktop** (`height: 32px`), không che mất `[n]` hoặc tiêu đề rút gọn.
  - Trên mobile (`max-width: 767px`), cho phép `.source-chip { flex-wrap: wrap; border-radius: var(--radius-md); row-gap: 4px; min-height: 45px; }` kèm `.source-title { flex: 1 1 120px; }` để tiêu đề không bị ép về `0px` và `.source-meta` không bị cắt ở viewport `320px–380px`.
- **Hiển thị trong `CitationDrawer.tsx`:**
  - Trong `.modal-heading-group`: bọc `.source-badge` và badge độ tươi `{meta.drawerLabel}` trong `<div className="modal-badge-row">` (`display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2)`) để không dính sát/đè nhau trên màn hẹp.
  - Trong `.modal-meta-row`: nếu có `meta.formattedDate`, thêm `<span className="meta-pill">Ban hành: {meta.formattedDate}</span>`.
  - Nếu `src.superseded_by` khác rỗng sau `.trim()`: hiển thị hộp cảnh báo ngắn `.modal-superseded-note` (`role="note"`):
    `"Tài liệu tham khảo cũ — nhà trường đã ban hành văn bản cập nhật mới hơn."`
    styled với `--color-warn-bg`, `--color-warn-border`, `--color-accent-ink`. *(Trong Playwright test, luôn scope qua `dialog.getByRole("note")` vì `page.tsx` đã có `role="note"` trên footer.)*
- **Ràng buộc CSS:** **`0` mã màu cứng (hex/rgb/hsl)** ở `chat.css`, `citations.css`, hay TSX — 100% dùng biến đã có trong `web/src/app/tokens.css` (hoạt động đồng bộ cả Light & Dark mode).

---

## 6. Chiến lược Kiểm thử & Tiêu chuẩn Nghiệm thu (Testing & Acceptance Criteria)

### 6.1. Kiểm thử tự động offline (Python)
Chạy `$env:PYTHONUTF8="1"; python -m uv run --no-sync pytest -q` và `python -m uv run --no-sync ruff check .` phải đạt xanh 100% (`0` lỗi):
- `tests/ingest/test_manifest.py`: parse `doc_tier` / `superseded_by` / `source_note`, fallback `infer_doc_tier` cho CSV 7 cột cũ, từ chối `doc_tier` sai giá trị.
- `tests/test_validate_manifest.py`: bắt lỗi `superseded_by` tự trỏ chính nó, trỏ `doc_id` không tồn tại, tạo chu trình `A -> B -> A`, trỏ tài liệu `effective=true` tới đích `effective=false`.
- `tests/ingest/test_chunker.py`: sao chép `doc_type`/`doc_tier`/`superseded_by` sang `Chunk`.
- `tests/retrieval/test_index_io.py` & `tests/retrieval/test_store.py`: round-trip đầy đủ trường mới + `record_to_chunk` suy diễn `doc_tier` cho bản ghi cũ thiếu khóa.
- `tests/retrieval/test_hybrid.py`: trọng số `tier_weights`, `superseded_weight`, trần `max_report_chunks` & `max_chunks_per_doc` kèm backfill `overflow`, từ chối trọng số ngoài `(0.0, 1.0]`, tương thích RRF thuần khi `tier_weights=None`.
- `tests/retrieval/test_reranker.py`: **bảo toàn điểm sigmoid thô** khi bật `tier_ordering_weights`, mặc định `None` giữ nguyên hành vi cũ, sắp xếp đúng tie-break theo `doc_tier` & `superseded_by`.
- `tests/generation/test_pipeline.py`: `compute_freshness` (cả 4 nhãn + quy tắc ưu tiên `report` > `superseded_by` > `handbook` > `issued_date < 2025`), `format_chunk_block` chỉ gắn thẻ cho `report`/`handbook`/`superseded_by` (không đổi prompt `primary` hiện hành).
- `tests/api/test_chat_endpoint.py` & `tests/api/test_stream.py`: cập nhật kiểm chứng schema mở rộng cho cả `POST /chat` và SSE event `sources` trên `POST /chat/stream`.

### 6.2. Kiểm thử tự động Frontend (`web/`)
1. `node --test tests/*.test.ts` (gồm `web/tests/sourceFreshness.test.ts` kiểm chứng 4 trạng thái + định dạng `DD/MM/YYYY` + từ chối ngày không có thực `"2025-02-31"` + trả `null` cho dữ liệu cũ/nhãn lạ + `supersededNotice`).
2. `npx tsc --noEmit` đạt `0` lỗi.
3. `npx playwright test` (bổ sung test trong `web/tests/chat.spec.ts` và thêm 3 cặp tương phản badge mới `["primary", "info-bg"]`, `["muted", "surface-alt"]`, `["accent-ink", "warn-bg"]` vào `web/tests/shell.spec.ts`): hiển thị đủ 4 nhãn độ tươi trên `SourceList` & `CitationDrawer`, hộp cảnh báo `dialog.getByRole("note")`, render sạch dữ liệu `sessionStorage` legacy thiếu `freshness`, `.source-chip` không ép mất tiêu đề ở `320px`, giữ scroll-containment `.sr-only`, đạt WCAG AA ở cả Light/Dark mode.
4. Quét regex xác nhận **`0` mã màu cứng** ngoài `web/src/app/tokens.css`.
5. **`npm run build` chạy SAU `npx playwright test`**, sau đó chạy lại **`npx tsc --noEmit`** (khớp thứ tự CI `.github/workflows/ci.yml` để kiểm tra `.next/types`).

### 6.3. Kiểm định Corpus, Rebuild Index & Cổng A/B 4 Mốc tách biệt (`dev-112`, `0` chạm `split="test"`)
1. `python -m uv run --no-sync python scripts/validate_manifest.py` trả mã thoát `0`; kiểm duyệt PII tín hiệu OR + rà soát thủ công `preview` văn bản **100%** trên tất cả tài liệu mới được nạp đạt `0` vi phạm.
2. `scripts/parse_corpus.py` (xóa JSONL cũ nếu tái parse tài liệu mới; OCR chỉ PDF scan mới), dọn `data/index/bm25_tokens.json` (`80.9 MB`) cũ trước khi rebuild, và chạy `scripts/build_index.py` (tái sử dụng `data/index/embed_cache`) thành công, `0` khóa Qdrant treo (`PORT_3000/6333/8000 = 0`).
3. **Giao thức A/B 4 mốc không gây nhiễu (exact parity CLI):**
   ```powershell
   $env:PYTHONUTF8="1"
   python -m uv run --no-sync python -m eval.run_eval --stage retrieve --split dev `
     --retriever-mode hybrid --rerank-model cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 `
     --rerank-candidates 15 --enable-rewrite --rewrite-backend gemini `
     --rewrite-cache eval/cache_rewrite_compare_gemini.jsonl `
     --ranking-profile <tier_l1|tier_l1_l2> --output eval/contexts_cum2_ab_<tag>.jsonl
   ```
   - **Mốc A (`v1.0.0` baseline):** `eval/contexts_compare_dev.jsonl` (corpus 102 tài liệu + `raw_rrf` `pool=30`, đã kiểm chứng offline: `Recall@5 = 72.4%`, `policy = 69.7%`, `MRR = 0.549`, `TP=18/25` `OOS recall = 72.0%`, `TN=80/87`, `FP=7/87 = 8.05%`, `FN=7`, **`pre-LLM refusal_accuracy = 98/112 = 87.50%`**).
   - **Mốc B0 (Tách riêng xếp hạng — Lớp 1):** chạy trên **index 102 tài liệu TRƯỚC khi làm mới** (`--ranking-profile tier_l1`, `0` trôi nhãn).
   - **Mốc C0 (Tách riêng xếp hạng — Lớp 1 + Lớp 2):** chạy trên **index 102 tài liệu TRƯỚC khi làm mới** (`--ranking-profile tier_l1_l2`). **Cổng quyết định bật Lớp 2 mặc định:** `Mốc C0 >= Mốc B0` ở `Recall@5`, `MRR`, `OOS true-refusal recall`, và `FP <= Mốc B0`.
   - **Mốc B1 (Sau làm mới corpus 2026 + stack xếp hạng thắng cuộc):** chạy trên index 2026 đã rebuild; xuất báo cáo `eval/reports/corpus_refresh_ab.md` & `docs/report.md` §20 gồm **cả hai góc nhìn**:
     - Số đo nghiêm ngặt trên `dev-112` đóng băng (`Recall@5`, `MRR`, `pre-LLM refusal_accuracy`, `OOS recall`, `FP`).
     - Bóc tách chuyển tiếp corpus 2026: (a) tách riêng nhóm **`20` câu thực sự OOS** vs nhóm `3–5` câu đã được phủ bởi tài liệu 2026 mới (`dev-seed-23` BHYT, `dev-seed-38` Tuần SHCD, `dev-seed-46` vay vốn `QĐ 29/2025`, `dev-seed-02`/`03`), và (b) kiểm toán `9` câu có `gold_refs` chỉ nằm ở tài liệu mới gắn `superseded_by` để báo cáo **`Effective-Equivalent Recall@5`** (ghi rõ các câu được thay bằng văn bản 2026 hợp lệ song song với số đóng băng).
4. **Định nghĩa cổng từ chối pre-LLM offline (không gọi LLM generate trên 112 câu):**
   - Áp dụng đúng logic tiền kiểm của `RagPipeline._prepare_turn()` (`src/ctut_rag/generation/pipeline.py:332-406`) trực tiếp trên từng dòng của `eval/contexts_cum2_ab_*.jsonl` ở ngưỡng `min_score = 0.05`:
     - Từ chối sớm (`did_refuse = True`) nếu `is_prompt_injection(question)` hoặc `classify_intent(question) in {"personal_lookup", "out_of_scope"}`.
     - Cho qua (`did_refuse = False`) nếu `classify_intent(question) == "chitchat"` hoặc (`classify_intent(question) == "calc"` — giả định `rules` đã nạp).
     - Với các câu còn lại: `did_refuse = (max_finite_score < 0.05)` trên `retrieved_chunks[:5]`.
5. **Ngưỡng nghiệm thu Cụm 2:**
   - **Cổng xếp hạng độc lập (`Mốc B0`/`C0` thắng cuộc vs `Mốc A` trên index 102 tài liệu):**
     - `Recall@5 >= 82.0%` *(baseline `72.4%`)*
     - `policy Recall@5 >= 80.0%` *(baseline `69.7%`)*
     - `MRR > 0.549`
     - `pre-LLM refusal_accuracy >= 87.5%` *(không hồi quy so với mốc A `87.50%`)* và `FP <= 9.2%` *(`<= 8/87`, mốc A `7/87 = 8.05%`)*
   - **Cổng sau làm mới corpus (`Mốc B1` trên index 2026):**
     - `Effective-Equivalent Recall@5 >= 82.0%` *(kèm công bố minh bạch `Recall@5` đóng băng)*
     - `OOS true-refusal recall` trên nhóm **`20` câu thực sự OOS** không hồi quy so với `Mốc A` trên cùng nhóm câu đó, và `FP <= 10.0%` *(`<= 9/87`)*
     - Smoke check đạt trên các chủ đề mới 2026 (giấy xác nhận NVQS/vay vốn `QĐ 29/2025`, học bổng Saigonchildren, biểu mẫu xóa tên, Quỹ Tiếp sức Tài năng An Giang 2026–2027, kế hoạch năm học 2026–2027 / Tuần SHCD 2026–2027, bảng điểm online) và 2 truy vấn học phí đối chiếu `2025–2026` vs `2026–2027` (ưu tiên `QĐ 425/2026–2027`, gắn nhãn cũ cho `QĐ 731`/`QĐ 46` khi được hỏi).
     - Giữ nguyên `0` gói GPU trong `uv.lock` và review độc lập đạt `0` Critical / `0` Important trước khi tạo PR.
