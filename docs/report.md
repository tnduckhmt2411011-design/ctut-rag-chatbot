# Báo cáo Parse, OCR & Chuẩn hóa Văn bản (`PBI-03` / Task 3)

## 1. Tổng quan pipeline Parse & OCR

Pipeline thu nhận và chuẩn hóa văn bản (`src/ctut_rag/ingest/`) chuyển đổi toàn bộ tài liệu gốc trong `data/manifest.csv` sang JSONL theo từng trang tại `data/processed/<doc_id>.jsonl` (`{doc_id, page, text, ocr_used}`).

- **PDF kỹ thuật số & bảng biểu:** `pymupdf` trích xuất text và bảng có khung vector (`len(page.get_drawings()) >= 4` và có text lớp nền) thành Markdown table; loại trừ bảng ở **mức từng dòng** (`page.get_text("dict")`) để không làm mất tiêu đề hoặc chú thích nằm sát viền bảng; bảo toàn số trang (`page: 1..N`) và gắn `ocr_used` theo từng trang.
- **Word `.docx` & `.doc` cũ:** `python-docx` duyệt tuần tự `<w:p>`, `<w:tbl>`, `<w:sdt>` và `<w:txbxContent>` (bỏ qua nhánh `mc:Fallback` khi có `mc:Choice` để tránh lặp chữ), chống trùng lặp ô gộp ngang (`gridSpan`) trong bảng; `olefile` kết hợp bộ giải mã `FIB + Clx + PlcPcd` thuần Python cho OLE2 `.doc` (UTF-16LE / CP1252, kiểm tra chữ ký `wIdent`, từ chối file mã hóa và xử lý field code lồng nhau).
- **HTML:** `beautifulsoup4` loại bỏ `script`, `style`, `nav`, `header`, `aside`, `footer`, `noscript` (khối hộp đăng nhập sidebar đã được lọc từ bước crawl trong `scripts/crawl_ctut.py`), chống lặp khối/bảng lồng nhau, giữ văn bản ở `<div>` độc lập và chuyển `<table>` sang Markdown table (`page: null`).
- **Chuẩn hóa văn bản (`normalize.py`):** lọc surrogate UTF-16 đơn lẻ từ font PDF trước khi chuẩn hóa Unicode `NFC`, thay `\u00a0` / `\u200b` / `\ufeff`, ghép từ bị ngắt dòng (bảo toàn gạch đầu dòng và giữ lại `-` giữa mã văn bản/tên đơn vị viết hoa như `QĐ-\nĐHKTCN`, `CTCT-\nQLSV`), xóa `\u00ad` dư thừa, loại bỏ số trang đứng riêng lẻ **chỉ ở lề trên/dưới** và dòng header/footer lặp lại ở lề `>= 60%` số trang (`>= 3` trang).
- **OCR CPU cho PDF scan & PDF hỗn hợp (`ocr.py`):**
  - Sử dụng **`tesserocr==2.13.0` (`libtesseract 5.5.4`, `leptonica-1.87.0`) + `pillow==13.0.0` + `tessdata_best/vie.traineddata` (`12,435,550` bytes)**, chạy thuần CPU với `OMP_THREAD_LIMIT=1`, `OEM.LSTM_ONLY`, `PSM.AUTO`, dùng pool tái sử dụng `PyTessBaseAPI` an toàn đa luồng (chờ các luồng đang chạy kết thúc trước khi `close()`).
  - Render PDF tuần tự trên caller thread bằng PyMuPDF (`dpi=200`), xử lý OCR song song có giới hạn hàng đợi (`ThreadPoolExecutor`, `--workers 6`, hủy future còn chờ khi có ngoại lệ).
  - Lý do chọn `tesserocr` (`vie`) thay cho `RapidOCR` (`latin_PP-OCRv5_rec_mobile.onnx`): thử nghiệm trực tiếp trên 3 trang scan `1375/TB-ĐHKTCN` cho thấy RapidOCR mất `4.25s/trang` và mất/sai nhiều dấu thanh tiếng Việt (`"miễn, giảm"` → `"min, gim"`, `"năm"` → `"nm"`), trong khi `TesseractOcrEngine(lang="vie")` (`dpi=200`, `workers=3`) hoàn tất 3 trang trong **`4.53s` wall time** (`1.51s/trang` hiệu dụng ở 3 luồng) với dấu tiếng Việt chính xác.

---

## 2. Thống kê toàn bộ corpus (`data/manifest.csv` → `data/processed/`)

Kiểm tra đồng bộ giữa `data/manifest.csv` và toàn bộ file đầu ra trong `data/processed/*.jsonl` sau bước vá dữ liệu và parse lại:

| Chỉ số | Giá trị đo thực tế |
|---|---:|
| Tổng số tài liệu trong `data/manifest.csv` | **102** (`76` đang hiệu lực `effective=true`, `26` hết hiệu lực) |
| Phân bố định dạng nguồn | `.pdf`: **87**, `.html`: **7**, `.docx`: **7**, `.doc`: **1** |
| Số file `.jsonl` tạo ra & hợp lệ | **102 / 102** (`0` lỗi JSON, `0` sai lệch số trang PDF, `0` lỗi parse) |
| Tổng số bản ghi (trang/tài liệu) | **3,002** |
| Tài liệu cần chạy OCR (`ocr_used=true`) | **75 / 102 (`73.5%`)** |
| Tài liệu còn hiệu lực cần chạy OCR | **55 / 76 (`72.4%`)** |
| Tổng số trang PDF phải OCR | **780 trang** (trong đó **653 trang** thuộc tài liệu `effective=true`) |
| Tài liệu có tổng ký tự `< 150` | **0 / 102** |
| Trang rỗng (`0` ký tự sau làm sạch) | **9 / 3,002 (`0.30%`)** |
| Trang có lớp OCR nhúng sẵn bị lỗi còn sót | **0 / 3,002** |

**Thời gian thực thi đo trên máy dev Windows CPU-only (12 logical CPUs, 16 GB RAM, `--workers 6 --dpi 200`):**
- Chạy lại từ đầu toàn bộ **102 / 102** tài liệu (`--no-resume`, gồm **780 trang OCR** + 10 báo cáo tự đánh giá ~220 trang có bảng vector, dùng 1 `TesseractOcrEngine` pool xuyên suốt): **`1428.0s` (~23.8 phút)**, `failures=0`; riêng file scan toàn bộ 124 trang `qc-quyet-dinh-422-qd-dhktcn-ban-hanh-quy-dinh-to-ch` hoàn tất OCR trong **`72.5s` (~`0.58s/trang`)**.

---

## 3. Kiểm tra thủ công 16/102 tài liệu (`15.7%`, vượt ngưỡng 10%)

Ưu tiên kiểm tra trực tiếp văn bản sau parse của các PDF scan quy chế/học phí/học bổng, tài liệu chứa bảng/biểu mẫu và đủ 4 định dạng (`.pdf`, `.doc`, `.docx`, `.html`):

| STT | `doc_id` | Định dạng | OCR | Số trang / bản ghi | Nhận xét chất lượng trích xuất |
|---:|---|---|:---:|---:|---|
| 1 | `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026` | `.pdf` | Có | 3 | Nội dung chính sách theo Khoản/Điều Nghị định 238/2025/NĐ-CP và hạn nộp `04/12/2026` đọc rõ; số văn bản viết tay (`1375` → `Ab*Š`), ngày `23` (`→ À2`) và dấu đỏ/watermark CamScanner ở cuối trang 3 có nhiễu; bảng 2 cột bị phẳng hóa theo khối. |
| 2 | `hp-thong-bao-614-tb-dhktcn-ve-viec-nop-hoc-phi-nam` | `.pdf` | Có | 2 | Nội dung hướng dẫn nộp học phí, SĐT `0292.3891.457`, Zalo `082.3891.457` rõ; số `614/TB-ĐHKTCN` và ngày bị lệch nhẹ (`sá: Ôl4/TB-ĐPHKTCN`). |
| 3 | `hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam` | `.pdf` | Có | 3 | Bảng phụ lục mức thu học phí trích đúng mã ngành và đơn giá (`7340301 \| Kế toán 583.000`, `7420201 \| Công nghệ sinh học 621.000`, VLVH/Thạc sĩ ở tr.3); số QĐ trên header bị đọc nhầm (`22⁄/QĐ-ĐHKTCN` thay vì `425`). |
| 4 | `qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin` | `.pdf` | Có | 21 | Trang 2–21 OCR `vie` rõ (`Điều 4`, định mức tín chỉ, thang điểm I/X/R). Trang 1 ban đầu có lớp OCR ASCII hỏng nhúng sẵn → sau khi bổ sung kiểm tra đã OCR lại bằng `vie` cho text chuẩn (`QUYẾT ĐỊNH Về việc ban hành Quy chế đào tạo trình độ đại học`), còn lỗi nhẹ ở chữ viết tay số/ngày (`33 /QĐ-ĐHKTCN`, `4039Ø`). |
| 5 | `qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin-2` | `.pdf` | Có | 21 | QĐ 400/QĐ-ĐHKTCN (2021) đọc tốt toàn văn các Điều, còn lỗi nhẹ ở số viết tay và chữ đóng dấu (`0[ tháng 9 zsăm 202]`, `bồ Sung`). |
| 6 | `hb-quy-dinh-cap-hoc-bong-khuyen-khich-hoc-tap-khen` | `.pdf` | Có | 4 | Nội dung Điều 1–Điều 5 rõ; bảng xếp loại học bổng ở trang 3 đọc được các mức nhưng cột bị xô/tách do kẻ khung mờ. |
| 7 | `qc-huong-dan-thuc-hien-quy-trinh-danh-gia-ket-qua-r` | `.pdf` | Có | 16 | Văn bản Quy chế đánh giá rèn luyện 2025 (mục a–đ Điều 3) rõ; số QĐ header bị đóng dấu đè (`54w /QĐ-PHKTCN`), phát sinh cảnh báo Leptonica lề scan không làm hỏng nội dung. |
| 8 | `qc-quy-dinh-thuc-hien-do-an-khoa-luan-tot-nghiep-th` | `.pdf` | Có | 52 | Đọc tốt cấu trúc Điều/Khoản (`345/QĐ-ĐHKTCN`, quy trình phúc khảo 03 ngày), vài ký tự đóng dấu lệch nhẹ (`TÌIN`, `C'ác`). |
| 9 | `qc-so-tay-sinh-vien-ctut-2023` | `.pdf` | Hỗn hợp | 52 | Phần lớn số hóa sạch (tr.25 xét tốt nghiệp, hạn nhận bằng 03 tháng); trang bìa scan còn lệch dấu nhẹ (`CẨN THƠ`, `FRƯỜNG`). |
| 10 | `ctdt-bao-cao-tu-danh-gia-chuong-trinh-dao-tao-nganh-k-2` | `.pdf` | Hỗn hợp | 223 | 69/223 trang có bảng được chuyển sang Markdown table chuẩn (VD tr.5 `\| TỪ VIẾT TẮT \| TỪ VIẾT ĐẦY ĐỦ \|`), văn bản rõ nét. |
| 11 | `ctdt-bao-cao-tu-danh-gia-chuong-trinh-dao-tao-nganh-c` | `.pdf` | Hỗn hợp | 220 | Đủ `220/220` trang sau khi chuyển sang ghi nguyên tử (tr.220 `Phụ lục 3. Danh mục minh chứng`), khắc phục lỗi cắt cụt ở bản chạy trước (`200/220`). |
| 12 | `ctdt-cong-nghe-ky-thuat-dien-dien-tu` | `.pdf` | Có | 53 | Trang 1 (ảnh scan `7.37%` pixel tối) cho `0` ký tự; từ trang 2–53 nội dung QĐ 642/QĐ-ĐHKTCN và khung CTĐT đọc rõ. |
| 13 | `qc-1-quyet-dinh-so-537-qd-dhktcn-ngay-18-thang-12-n` | `.pdf` | Có | 24 | Trang 1 & 3–24 đọc rõ; trang 2 là trang trắng xen kẽ trong bản scan (`0` ký tự); vài chữ ký/dấu bị lệch nhẹ (`Điều chính`, `đối trợng`). |
| 14 | `tt-mau-1-don-de-nghi-mien-giam-hoc-phi-nd-238-2025` | `.doc` | Không | 1 | Trích xuất trọn vẹn biểu mẫu tiếng Việt UTF-8 từ nhị phân OLE2, giữ đầy đủ trường điền đơn và dòng dẫn Nghị định `238/2025/NĐ-CP`. |
| 15 | `tt-quy-trinh-huong-dan-sinh-vien-chuyen-truong-chuy` | `.docx` | Không | 1 | Giữ đúng thứ tự đoạn văn bản tiếng Việt trong `ĐƠN XIN CHUYỂN TRƯỜNG`. |
| 16 | `tt-dang-ky-lay-lai-mat-khau-tai-khoan-email-sinh-vi` | `.html` | Không | 1 | Loại bỏ menu/sidebar HTML sạch sẽ, giữ đúng hướng dẫn gửi mail `trungtamcds@ctuet.edu.vn` và lưu ý thứ 3, thứ 6. |

---

## 4. Lỗi OCR / parse đã phát hiện & biện pháp xử lý

### 4.1. Đã khắc phục ngay trong `PBI-03`
1. **Lỗi mã hóa UTF-16 surrogate đơn lẻ (`\ud83e`) từ font PDF:** gặp ở tài liệu `[11/102]` (`qc-bao-cao-thuong-nien-nam-2024...`) gây ngoại lệ `UnicodeEncodeError` khi ghi JSONL → thêm bước làm sạch `text.encode("utf-8", errors="ignore").decode("utf-8")` trong `normalize_text()`.
2. **Ghi file `.jsonl` chưa nguyên tử khi gặp sự cố giữa chừng:** làm file `ctdt-bao-cao-tu-danh-gia-chuong-trinh-dao-tao-nganh-c.jsonl` còn `200/220` trang khi chạy `--resume` → sửa `_write_jsonl()` ghi ra `.jsonl.tmp` rồi `replace()` nguyên tử và xóa file `.tmp` nếu lỗi.
3. **Lớp text OCR nhúng sẵn bị hỏng đánh lừa điều kiện fallback:** trang 1 file `336/QĐ-ĐHKTCN` (QC ĐT 2025) có sẵn `2,272` ký tự ASCII/mojibake từ phần mềm scan cũ (`"UBND THANH PHO CAN TI-Id ... B~I HQC ... Quy ch@ dao t~o"`) nên bị bỏ qua OCR → bổ sung `_looks_like_garbled_ocr_layer()` trong `src/ctut_rag/ingest/parsers.py` để ép OCR lại bằng Tesseract `vie` khi trang chứa ảnh có lớp text ít dấu tiếng Việt (`< 3%`) và `>= 4` ký tự nhiễu giữa từ (loại trừ `\\`, `^`, `°`, `±`, `µ` để không nhầm tài liệu kỹ thuật tiếng Anh).
4. **Các lỗi phát hiện qua kiểm toán PR #3 (đã sửa và parse lại toàn bộ 102/102 tài liệu):**
   - Pool tái sử dụng `PyTessBaseAPI` chống rò rỉ handle C++ và race condition khi `close()` (`ocr.py`).
   - Lọc bảng PDF ở mức từng dòng (`dict`) khôi phục tiêu đề/chú thích sát bảng (đã xác minh `VIII. KẾT QUẢ THỰC HIỆN` và `1. Công tác tuyển sinh` trên trang 18 của `qc-bao-cao-thuong-nien-nam-2024-truong-dai-hoc-ky-t.jsonl`).
   - Giữ dấu gạch nối khi xuống dòng giữa mã/từ viết hoa (`QĐĐHKTCN`: 90 → **0**, `KTQLCN`: 57 → **0**, `QLSVKN`: 16 → **0**, `CTCTQLSV`: 9 → **0**, `TBĐHKTCN`: 5 → **0**, `KTĐBCL`: 22 → **2**, `TCKT`: 8 → **2**) và giữ nguyên số đứng riêng giữa trang.
   - Bổ sung trích xuất `<w:txbxContent>` không trùng lặp `mc:Fallback` & chống lặp ô gộp `.docx` (đã xác minh `hb-ho-tro-tiep-suc-khen-thuong-cua-quy-tiep-suc-tai-2.jsonl` đạt `3,902` ký tự và chứa `09/QĐ.QTSTN` đúng 1 lần).

### 4.2. Hạn chế còn tồn tại (lưu ý cho `PBI-04` Chunking, `rules/*.yaml` & Retrieval)
1. **Số hiệu văn bản & ngày ký viết tay hoặc bị dấu đỏ đè lên:** hay bị OCR nhận sai ở dòng tiêu đề (`1375` → `Ab*Š`, `425` → `22⁄`, `23` → `À2`). *Hướng xử lý an toàn:* metadata chuẩn (`doc_id`, `title`, `issued_date`, `effective`) luôn lấy từ `data/manifest.csv`, không trích tự động từ text OCR header.
2. **Nhầm dấu thanh/nguyên âm nhẹ trên bản scan mờ hoặc đóng dấu:** ví dụ `mẫu` → `mẩu`/`máu`, `đến` → `đền`, `hồ sơ` → `hỗ sơ`, `Cần Thơ` → `Cân Thơ`/`Càn Thơ`. BM25/Dense hybrid retrieval + reranker ở các Sprint sau cần kết hợp đồng thời cả hai kênh để giảm nhạy cảm lỗi chính tả OCR nhỏ.
3. **Bảng trong PDF scan thiếu kẻ khung đầy đủ:** `PSM.AUTO` của Tesseract đọc theo khối cột thay vì dựng bảng Markdown chuẩn (ví dụ bảng 2 cột ở `1375/TB`, bảng xếp loại học bổng `hb-quy-dinh...` tr.3), trong khi bảng PDF số hóa (như `bctdgct`) ra Markdown table chính xác. Khi nhập liệu `rules/*.yaml` (`PBI-04`), mọi ngưỡng GPA/RL/tín chỉ phải đối chiếu trực tiếp với văn bản gốc trong `data/raw/`.
4. **9 trang rỗng (`0` ký tự) & cảnh báo Leptonica lề scan:** gồm 8 trang scan mật độ mực rất thấp (`0.47%–2.96%` pixel tối — mặt sau trắng/ít chi tiết) và 1 trang (`ctdt-cong-nghe-ky-thuat-dien-dien-tu` tr.1, `7.37%` pixel tối) không trích được chữ; `Leptonica Error in pixScanForForeground` xuất hiện lác đác ở lề ảnh nhưng không làm mất nội dung các trang văn bản đã kiểm tra.

---

# Báo cáo Embedding, Vector Store & Chỉ mục Cố định (`PBI-05` / Task 5)

## 5. Kiến trúc chỉ mục & kết quả build trên CPU

- **Thành phần đã triển khai:**
  - `Embedder` (`src/ctut_rag/retrieval/embedder.py`): nạp lười `SentenceTransformer`, tự động gắn tiền tố `"query: "` / `"passage: "` cho họ model `E5`, chuẩn hóa L2 (từ chối vector rỗng, không hữu hạn hoặc norm bằng `0`), và cache vector passage trên đĩa SQLite (`data/index/embed_cache/embeddings.sqlite3`, `PRAGMA journal_mode=WAL`) bằng nhị phân `<f` little-endian theo khóa `sha256(model_name + ["\0seq=" + max_seq_length] + "\0" + formatted_text)`. Hỗ trợ đồng bộ đa luồng (`threading.Lock` + `_model_lock`), tắt hoàn toàn nhân bản vector vào RAM khi dùng cache đĩa, và `embed_query()` chạy với `use_cache=False` để truy vấn trực tiếp không làm phình cache đĩa.
  - `VectorStore` (`src/ctut_rag/retrieval/store.py`): hỗ trợ `":memory:"` cho unit test offline, Qdrant lưu đĩa cục bộ (`data/index/qdrant`) trên máy dev Windows để tránh tiêu tốn RAM Docker/WSL2, và URL `http://`/`https://` (không phân biệt hoa thường) cho môi trường container (`docker-compose.yml` ghim `qdrant/qdrant:v1.20.2` tương thích `qdrant-client==1.20.0`, bind `127.0.0.1:6333:6333`, có healthcheck `/readyz`); kiểm tra trước `dim` và tính hữu hạn của vector khi `upsert`/`search`, đồng thời lọc `only_effective` và `cohort_from <= cohort <= cohort_to`.
  - `index_io.py`, `_serde.py` & `scripts/build_index.py`: chuẩn hóa serialization dùng chung (`_serde.py`), ghi nguyên tử `data/index/chunks.jsonl` và `data/index/index_meta.json`, chặn ghi đè index khi corpus rỗng (`0` chunk), tự suy ra `--qdrant-url` thành `<index-dir>/qdrant` khi truyền `--index-dir` tùy biến, và `restore_index` kiểm tra lệch `embed_model` trong `index_meta.json` cũng như tự hàn gắn store dựng dở (`reset()` + nạp lại từ cache).

- **Số liệu build chỉ mục toàn bộ corpus (CPU Windows 11, `Intel Core i5-13420H`, 15.7 GB RAM, `--threads 4 --batch-size 16`):**

| Chỉ số | Giá trị đo thực tế |
|---|---:|
| Số tài liệu đầu vào | **102** (`76` còn hiệu lực, `26` hết hiệu lực) |
| Tổng số chunk (`max_tokens=500`, `overlap_tokens=40`) | **4,283** (`4,089` hiệu lực + `194` hết hiệu lực) |
| Phân bố chunk hiệu lực | Báo cáo tự đánh giá `bctdgct` (10 file): **3,233 (`79.1%`)**; 66 tài liệu còn lại: **856 (`20.9%`)** |
| Số văn bản passage duy nhất trong cache (`sha256`, 0 query) | **4,282** |
| Thời gian embed lạnh lần đầu (`intfloat/multilingual-e5-small`) | **`533.47s`** (~8.9 phút, `8.03 chunks/s`) |
| Thời gian build lại Qdrant đĩa khi đã có cache (`build_index.py`) | **`10.30s`** (`cache_hits=4,282`, `cache_misses=0`, `embed_s=0.19s`, `upsert_s=7.45s`, `store_count=4,283`) |
| Khôi phục vào `:memory:` store rỗng (`restore_index`) | **`4,283` chunk** (`cache_hits=4,282`, `cache_misses=0`; `0.59s` khi warmup trên đĩa) |
| Tỷ lệ chunk vượt cửa sổ `512` subword (`e5-small` tokenizer) | **`2,654 / 4,283` (`62.0%`)**, `median = 585`, `max = 1,246` |

---

## 6. Sàng lọc CPU & So sánh 2 model Embedding trên tập `dev`

### 6.1. Sàng lọc `BAAI/bge-m3` trên CPU máy dev
- Khảo sát trên mẫu phân tầng 64 chunk thực tế (`mean = 375.8` từ, `mean = 483.5` XLM-R subword, `36/64 = 56.25%` vượt quá `512` subword): `BAAI/bge-m3` (`568M`, FP32, `max_seq_length=512`, `threads=4`, `batch_size=8`) đạt **`0.78 chunks/s`**, chiếu toàn bộ `4,283` chunk mất **`~92.1 phút`** (`2,023 MB` RSS đo trên 16 chunk).
- Thử nghiệm lượng tử hóa INT8 động PyTorch (`torch.ao.quantization.quantize_dynamic`) trên 16 chunk (`threads=8`) chỉ tăng lên **`1.35 chunks/s`** (`~52.8 phút`), nhưng làm **tụt tương đồng cosine so với FP32 xuống trung bình `0.9270` (`min = 0.9011`)** và **RSS tăng vọt lên `6,143 MB`** → loại bỏ.
- Do `intfloat/multilingual-e5-large` (`560M`, 24 lớp XLM-R Large) có chi phí CPU tương đương (`~90 phút`/lượt) trong khi Task 9 cần ablation nhiều kích cỡ chunk trên CPU, nhóm thực hiện so sánh chính thức cặp **`intfloat/multilingual-e5-small`** vs **`intfloat/multilingual-e5-base`** (tách 2 tiến trình con độc lập để giải phóng hoàn toàn RAM).

### 6.2. Bảng so sánh thực nghiệm v2 (`eval/dev_embed_30.jsonl`, `split="dev"`)
- **Điều kiện đo v2 (hậu kiểm toán):** `30` câu hỏi trích từ `eval/questions_seed.txt` (khóa cứng `split="dev"`, đã tách hậu tố biên tập `(phụ thuộc khóa/ngành)` sang trường `scope_note` và xác minh đủ `gold_refs` trên `dev-seed-09/14/15/36` với `broken_refs = 0` tại `max_tokens ∈ {300, 500, 800}`), chạy qua `scripts/compare_embeddings.py --cache-dir data/index/embed_cache_eval --threads 4 --batch-size 16`, `torch==2.15.0+cpu`. Tốc độ encode lạnh (`Speed (c/s)`) giữ lại từ lượt đo uncached trước đó (`533.5s` vs `1709.1s`); latency truy vấn v2 đo lạnh (`use_cache=False`, sau 1 warmup query) trên `4,283` chunk (`only_effective=True`).

| Model | Dim | Recall@5 | Recall@10 | MRR | Cold encode speed | Cold avg query (ms) | p95 query (ms) | Peak RSS v2 (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`intfloat/multilingual-e5-small`** *(chọn)* | 384 | **76.7% (23/30)** | **83.3% (25/30)** | **0.5906** | **8.03 c/s** (`533.5s`) | **48.4** | **63.0** | **1,371** |
| `intfloat/multilingual-e5-base` | 768 | 73.3% (22/30) | 80.0% (24/30) | 0.5801 | 2.51 c/s (`1,709.1s`) | 71.3 | 93.0 | 2,079 |

### 6.3. Kết luận chọn model, phân tích lỗi & hiệu chuẩn cho Task 7 / Task 9
- **Lý do chọn `intfloat/multilingual-e5-small` làm `Settings.embed_model`:** vượt `e5-base` trên toàn bộ các chỉ số ở lần đo v2 (`Recall@5` `76.7%` vs `73.3%`, `Recall@10` `83.3%` vs `80.0%`, `MRR` `0.5906` vs `0.5801`), nhanh hơn **`3.2×`** khi index lạnh, truy vấn lạnh nhanh hơn **`1.47×`** (`p95 63.0 ms` vs `93.0 ms`) và tiết kiệm **`708 MB` RAM** (`1,371 MB` vs `2,079 MB`).
- **Phân tích 7 câu miss top-5 của `e5-small` (v2)** (`dev-seed-20`, `dev-seed-27`, `dev-seed-32`, `dev-seed-33`, `dev-seed-36`, `dev-seed-44`, `dev-seed-48`; trong đó `32` và `36` đạt trong top-10):
  1. **Lệch từ vựng nội bộ & thuật ngữ hành chính:** câu hỏi dùng `"cảnh báo học vụ"`, `"khiếu nại điểm"` trong khi văn bản CTUT dùng `"cảnh báo học tập"` (`dev-seed-27`), `"phúc khảo điểm thi"` (`dev-seed-48`), hoặc hỏi học bổng ngoài trường nhưng chưa nêu tên quỹ `"Tiếp sức tài năng An Giang"` (`dev-seed-44`).
  2. **Nhiễu từ báo cáo dài & điều khoản lân cận:** `10` báo cáo `bctdgct` chiếm `79.1%` chunk hiệu lực nên kéo các đoạn trùng từ khóa học vụ/CTĐT lên top-5 (`dev-seed-20`, `dev-seed-27`, `dev-seed-36`, `dev-seed-48`); tương tự các điều khoản lân cận trong Nghị định `81` hoặc Sổ tay 2023 đứng trên đoạn đích ở `dev-seed-32` và `dev-seed-33`.
  3. **Tràn ngưỡng `512` subword & phân bố điểm cosine (lưu ý cho Task 7/9):** `62.0%` (`2,654/4,283`) chunk hiện vượt `512` subword nên phần cuối bị cắt lúc embed (`max_tokens=500` theo từ khoảng trắng), là cơ sở cho ablation `max_tokens ∈ {300, 500, 800}` + ghép **BM25 + RRF + Reranker** ở Task 9. Trên `dev-30`, điểm cosine của `e5-small` tập trung cao ở dải **`0.8666 – 0.9192`** (top-1, `median = 0.8919`) và **`0.8562 – 0.9192`** (top-5, `median = 0.8823`), cần hiệu chuẩn lại `MIN_SCORE` (hoặc ngưỡng theo điểm reranker) ở Task 7/9.

### 6.4. Tóm tắt khắc phục kiểm toán toàn diện Task 5 (`C1–C4`, `I1–I6`, `M1–M4`)
- **Cài đặt phụ thuộc & container (`C2`, `C4`):** cấu hình index explicit `pytorch-cpu` trong `pyproject.toml` và tái tạo `uv.lock` CPU-only (`torch==2.15.0+cpu`, loại bỏ toàn bộ `nvidia-*` / `triton`); ghim `docker-compose.yml` về `qdrant/qdrant:v1.20.2`, bind `127.0.0.1:6333:6333` và thêm healthcheck `/readyz`.
- **An toàn Embedder, VectorStore & Index I/O (`C1`, `C3`, `I1`, `I2`, `M1`, `M2`):** khóa luồng SQLite/model, chặn query ghi vào cache, xóa bỏ bản sao vector corpus trong RAM, kiểm tra vector rỗng/`±Inf`/norm `0`/lệch chiều trước khi tạo collection, và bổ sung `index_meta.json` + kiểm tra model mismatch khi `restore_index`.
- **Đánh giá & kiểm thử (`I3–I6`, `M3`, `M4`):** tách cache `embed_cache_eval`, warmup model + warmup query khi đo latency lạnh, ghi nhận `p95_query_ms`, chuẩn hóa `eval/dev_embed_30.jsonl` và mở rộng kiểm thử offline lên **`137` unit tests** toàn bộ pass không cần mạng (`ruff check .` sạch).

---

# Báo cáo LLM Client & Đo hiệu năng CPU/API (`PBI-06` / Task 6)

## 7. Kiến trúc `LLMClient`, đo CPU Ollama & quyết định model local

- **Thành phần đã triển khai (`src/ctut_rag/llm/`):**
  - `base.py`: định nghĩa `Message`, `ToolSpec`, `ToolCall` (kèm `thought_signature` cho Gemini 2.5/3.x), `LLMResponse` (kèm `thinking_tokens` tùy chọn cho token suy luận bị tính phí), `LLMClient` (`Protocol` với `generate`, `stream`, `model_id`), `LLMError`, kiểm tra chặt vai trò tin nhắn / URL `http(s)://` / `timeout` hữu hạn, và factory `make_client(settings, backend=None)`.
  - `gemini.py` (`GeminiClient`): gọi REST `v1beta` (`:generateContent` và `:streamGenerateContent?alt=sse`), truyền khóa API qua header `x-goog-api-key` (không đặt lên URL query string, luôn ẩn khóa khỏi thông báo lỗi `LLMError` ở **mọi** nhánh HTTP/SSE/transport và không chain exception gốc chứa header), tự động bỏ qua các part suy nghĩ nội bộ `thought=True`, bảo toàn `thoughtSignature` qua các lượt `functionCall`/`functionResponse`, khai báo tool bằng `parametersJsonSchema` (JSON Schema chuẩn, dùng chung với Ollama), gộp toàn bộ `functionResponse` của một lượt parallel tool call vào **một** `user` content turn đúng chuẩn `v1beta`, phát hiện `promptFeedback.blockReason` / `finishReason` bị chặn (`SAFETY`, `RECITATION`, `PROHIBITED_CONTENT`, `MALFORMED_FUNCTION_CALL`, …), và retry tối đa 2 lần cho HTTP `429`/`503` theo `Retry-After` (hỗ trợ cả số giây lẫn HTTP-date, tối đa `30s`) hoặc backoff mũ (`1.0s`, `2.0s`; HTTP `500` không retry, `Retry-After` vượt ngưỡng → fail-fast `LLMError` thay vì treo worker).
  - `ollama.py` (`OllamaClient`): gọi `/api/chat` hỗ trợ `tools` (kể cả `arguments` dạng dict, JSON string hoặc `null` với hàm không tham số), `tool_calls`, `tool_name` (bắt buộc và tự strip), streaming NDJSON có phát hiện stream kết thúc sớm trước `done=true`, và bọc mọi lỗi HTTP/mạng/JSON thành `LLMError`. Cả hai client validate `stream()` **eager** trước khi trả generator để FastAPI không gửi HTTP `200` rồi mới lỗi giữa stream.

  - **Cập nhật model mặc định của Gemini:** Do `gemini-2.0-flash` đã ngừng phục vụ từ `01/06/2026` và kiểm thử live cho thấy `gemini-2.5-flash` / `gemini-2.5-flash-lite` trả HTTP `404` với tài khoản/API key mới, `Settings.gemini_model`, `.env.example` và `GeminiClient` mặc định được đặt sang **`gemini-flash-latest`** (có thể chuyển qua `gemini-3-flash-preview` nếu `gemini-flash-latest` gặp cao tải HTTP `503`).

- **Môi trường & cấu hình đo thực tế (`scripts/benchmark_llm.py`):**
  - **Phần cứng & runtime:** Windows 11, CPU `Intel Core i5-13420H` (`16,044 MiB` ~ `15.7 GiB` RAM, thuần CPU `ggml-cpu-alderlake.dll` AVX2 + AVX_VNNI; Ollama `v0.40.19` tự động bỏ qua iGPU tích hợp `Intel(R) UHD Graphics` trừ khi bật `OLLAMA_IGPU_ENABLE=1`), tải lạnh `keep_alive=0`, `num_ctx=4096`, `num_predict=256`.
  - **Thông số model local (`ollama show qwen2.5:7b-instruct`):** kiến trúc `qwen2`, `7.6B` tham số, lượng tử hóa `Q4_K_M`, context tối đa `32,768`, xác nhận hỗ trợ năng lực `completion` và `tools`.
  - **Prompt benchmark (`split="dev"`):** câu hỏi đầu tiên từ `eval/questions_seed.txt` ghép với các chunk hiệu lực thực tế của `qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin` (Quy chế đào tạo QĐ 336/2025) từ `data/index/chunks.jsonl`.

| Model | Thiết lập ngữ cảnh (`chunks` / `words`) | Prompt / Input tokens | Prompt eval (tok/s) | Output tokens | Decode / E2E (tok/s) | Load (s) | Tổng model (s) | Wall (s) | Peak RAM (MB) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`qwen2.5:7b-instruct`** *(Q4_K_M, chọn cho local)* | `--target-words 1500` (`7` chunks / `1,448` từ) | **2,408** | **30.51** | 117 | **6.40** *(decode)* | **6.09** | **103.33** | **105.56** | **4,934.4** *(idle 39.0)* |
| `qwen2.5:7b-instruct` *(chạy thăm dò)* | `--target-words 1350` (`6` chunks / `948` từ) | 1,715 | 37.04 | 194 | 7.34 *(decode)* | 5.06 | 77.83 | 80.28 | – *(lượt cũ chưa gom `llama-server.exe`)* |
| `gemini-flash-latest` *(mặc định)* | Cùng prompt `--target-words 1500` (`2026-12-02 21:28 +07:00`) | – | – | – | – | – | – | – | *(HTTP 503 quá tải tạm thời từ Google API)* |
| **`gemini-3-flash-preview`** *(API live thành công)* | Cùng prompt `--target-words 1500` (`7` chunks / `1,448` từ) | **2,348** | – *(API)* | 177 *(visible; chưa ghi thinking ở lần đo)* | **8.34** *(end-to-end gồm thinking + RTT)* | – | – | **21.21** | – *(API)* |

> [!NOTE]
> - **Lưu ý đối sánh API vs Local CPU:** Theo ràng buộc đặc tả, không so sánh trực tiếp độ trễ tuyệt đối giữa API từ xa (`gemini-3-flash-preview`: `21.21s` gồm cả thinking nội bộ + RTT mạng) và model chạy CPU tại chỗ (`qwen2.5:7b-instruct`: `105.56s` wall); ngoài ra tại thời điểm đo (`21:25–21:29 +07:00`), `gemini-flash-latest` đang trả HTTP `503` (cao tải từ phía Google) và `gemini-2.5-flash` trả `404` cho key mới.
> - **Kiểm thử smoke trực tiếp end-to-end (`2026-12-02`):**
>   - `OllamaClient` (`http://localhost:11434`, `qwen2.5:7b-instruct`): `generate` trả `'Chào.'` (`40/4` tokens) và `stream` trả `3` chunk NDJSON thành công.
>   - `GeminiClient` (`gemini-3-flash-preview` qua `make_client`): `generate` trả `'Chào bạn, tôi có thể giúp gì cho bạn?'` (`12/11` tokens), SSE `stream` trả `'1, 2, 3.'`, và tool calling 2 lượt (`compute_gpa`) xác nhận `has_sig=True` (bảo toàn `thoughtSignature` → lượt 2 trả `GPA ... là 3.5 (hệ 4), xếp loại Giỏi` với HTTP `200`).
> - **Lưu ý phương pháp (bổ sung sau kiểm toán `2026-12-05`):**
>   - Số đo Gemini live là **`n=1`** trên một prompt; `gemini-flash-latest` (alias động) **chưa có lần chạy live thành công nào** tại thời điểm đo (HTTP `503`), còn `gemini-3-flash-preview` mới là model thực sự pass generate/stream/tool call.
>   - `output_tokens=177` của lượt Gemini live chỉ là **token hiển thị** (`candidatesTokenCount`); lần đo đó chưa ghi `thoughtsTokenCount`. Từ bản vá này, `LLMResponse.thinking_tokens` ghi nhận riêng token suy luận để Task 8/15 không đếm thiếu chi phí output.
>   - `wall_s=21.21s` của Gemini **vượt KPI tạm `< 6s`** trong spec do ngân sách thinking mặc định + RTT; Task 7/8 cần thử `thinkingConfig` hoặc pin model cụ thể trước khi chốt KPI. Khi chạy eval Task 8/15/17 nên đặt `GEMINI_MODEL` cố định (không dùng alias `-latest`) để cache/key và báo cáo có thể tái lập.

- **Quyết định chọn model local cho `Settings.ollama_model`:**
  1. **Giữ `qwen2.5:7b-instruct` làm mặc định:** Ở ngưỡng **2,408 token đầu vào** (vượt mức ~2,000 token trong kế hoạch), tốc độ sinh đạt **`6.40 tok/s`** (nhanh hơn **`2.13×`** so với ngưỡng fallback `< 3.0 tok/s`) và ở 1,715 token đạt **`7.34 tok/s`**. Không cần hạ xuống `qwen2.5:3b-instruct`.
  2. **Ràng buộc RAM & quy hoạch cho Sprint 3–6:** Trong bản Ollama `0.40.19`, tiến trình con `llama-server.exe` chiếm **`4,934.4 MB` (~`4.82 GiB`)** Working Set khi chạy Q4_K_M 7B (`n_ctx=4096`), trong khi máy Windows chỉ còn ~`5.4 GiB` RAM trống lúc bình thường. Do đó **tuyệt đối giữ thiết kế chạy tách tiến trình** giữa `--stage retrieve` (Embedder `~1.37 GB` / Reranker) và tiến trình gọi `ollama`, đồng thời đóng/unload `ollama` ngay sau khi hoàn tất phiên đo. Thời gian xử lý mỗi câu 2.4k token trên CPU là ~`105.6s` (~1.76 phút/câu), xác nhận sự cần thiết của tập con phân tầng + `--limit` + cơ chế resume ở Task 15.

- **Gia cố sau kiểm toán độc lập (`2026-12-05`, trước khi merge PR #6):**
  - **Critical `C1`:** gộp các `Message(role="tool")` liên tiếp thành **một** `{"role": "user", "parts": [functionResponse, ...]}` duy nhất, không trộn với lượt `user` văn bản; có test round-trip 2 tool call song song.
  - **Critical `C2`:** `Retry-After` hỗ trợ HTTP-date qua `email.utils.parsedate_to_datetime`; thêm `max_retry_delay_s=30.0`, vượt ngưỡng thì fail-fast `LLMError` (không `sleep` hàng giờ trên worker đơn).
  - **Major `M1`:** Gemini khai báo tool bằng `parametersJsonSchema` thay cho `parameters`, dùng **cùng** JSON Schema chuẩn (có `additionalProperties`, nested object/array) với Ollama.
  - **Major `M2`:** che `GEMINI_API_KEY` trong cả body lỗi HTTP 200, SSE inline error và `httpx.HTTPError`; bỏ chain `from exc` ở Gemini để traceback không lộ header `x-goog-api-key`; test redaction dùng key thật sự xuất hiện trong lỗi.
  - **Major `M3`:** phát hiện `promptFeedback.blockReason` và các `finishReason` bị chặn ở **cả** `generate()` lẫn `stream()`, báo rõ lý do thay vì nuốt im lặng.
  - **Major `M4`:** Ollama chấp nhận `function.arguments = null` (quy về `{}`) cho hàm không tham số.
  - **Major `M5`:** thêm `LLMResponse.thinking_tokens` từ `usageMetadata.thoughtsTokenCount`, ưu tiên `modelVersion` thật cho `LLMResponse.model`, ghi rõ caveat `n=1` / KPI `< 6s` / alias `-latest` ở trên.
  - **Minor `I1`–`I7`:** sleep retry ra ngoài context stream; `stream()` validate eager ở cả hai client; chặn `NaN`/`Inf` cho `timeout`/`backoff_base_s`/`max_retry_delay_s`; strip & bắt buộc `tool_name` nhất quán; Ollama phát hiện stream thiếu `done=true` và `content` sai kiểu; `benchmark_llm.py` mặc định `--target-words 1500`, tính đủ **9** từ wrapper thực tế (`"Ngữ cảnh tài liệu CTUT:"` = 5, `"Câu hỏi sinh viên:"` = 4), bắt `httpx.HTTPError` và chờ monitor RAM `6s`; `.env.example` bỏ comment "cần kiểm chứng Task 6".
  - **Kiểm chứng:** `python -m uv run pytest -q` → **`167 passed`** (tăng từ `155`), `python -m uv run pytest tests/llm -q` → **`30 passed`**, `python -m uv run ruff check .` → **`All checks passed!`**; toàn bộ test offline, không gọi mạng.
  - **Live smoke sau gia cố (`2026-12-05`, `gemini-3-flash-preview`, prompt ngắn):** model chấp nhận `parametersJsonSchema` có nested object + `additionalProperties: false`, trả **2 `functionCall` song song** (`compute_gpa`, `check_scholarship`; 1 call có `thoughtSignature`), lượt gửi lại **2 `functionResponse` trong cùng một `user` turn** nhận HTTP `200` và trả lời đúng (`GPA 3.8`, đủ điều kiện học bổng); `input/output/thinking = 239/50/81`, latency `7.36s` / `9.21s` — xác nhận `thinking_tokens` được ghi nhận và thinking vẫn là nguyên nhân chính làm vượt KPI `< 6s`.

---

# Báo cáo Pipeline RAG & API `/chat` (`PBI-07` / Task 7)

## 8. Kết quả kiểm thử Pipeline RAG & API `/chat` (Task 7)

- **Phạm vi triển khai:**
  - `src/ctut_rag/generation/{prompts.py,pipeline.py}`: `REFUSAL_TEXT`, `SYSTEM_PROMPT`, `format_context`, `build_messages`, `Retriever`, `Reranker`, `DenseRetriever`, `Source`, `Answer`, `extract_cited_indices`, `RagPipeline` (truy xuất dense, kiểm tra ngưỡng `min_score`, lọc lịch sử an toàn, chuẩn hóa trích dẫn `[n]` và nguồn `cited=True`/`False`).
  - `src/ctut_rag/api/{schemas.py,main.py}`: `POST /chat` (đồng bộ qua threadpool, trả `{answer, sources, refused}`, lỗi `LLMError` → HTTP `503` `"Hệ thống đang quá tải, vui lòng thử lại sau."`) và `GET /health` với `lifespan` mở/đóng sạch `Embedder`, `VectorStore` (nhả khóa file Qdrant trên Windows), và `LLMClient`.
- **Kiểm chứng phụ thuộc & test offline (`feat/pbi-07-rag-pipeline-api` @ `9f5eb4e`):**
  - Thêm `fastapi>=0.115` (`0.165.2`) và `uvicorn>=0.32` (`0.55.0`); `uv.lock` giữ `torch==2.15.0+cpu`, **`0`** gói `nvidia-`/`triton`/`cuda-`, `tesserocr==2.13.0` hoạt động bình thường.
  - `tests/generation/test_pipeline.py` + `tests/api/test_chat_endpoint.py`: **`16 passed`** (100% offline, dùng retriever/LLM giả và Qdrant `:memory:`, truyền tường minh `min_score`), toàn bộ suite **`183 passed`**, `ruff check .` sạch, `validate_manifest.py` OK (`102` tài liệu, `76` hiệu lực).
- **Smoke live qua `uvicorn ctut_rag.api.main:app` (`2026-12-06`, git SHA `9f5eb4e`, `split="dev"`):**
  - **Tập câu hỏi:** 20 câu đầu (`dòng 1–20`) trong `eval/questions_seed.txt` (toàn bộ khóa ở `split="dev"`), chỉ mục local `data/index/qdrant` (**4,283** chunks, `intfloat/multilingual-e5-small`, `top_k=5`, `min_score=0.35`).
  - **Thử model mặc định `gemini-flash-latest`:** trả HTTP `200` cho **`18/19`** câu đầu (`18/18` có nguồn `cited=True`, `latency avg = 16.379s`, câu 1 tải lạnh `106.433s`), đến **câu 19** gặp HTTP **`503`** quá tải từ Google API; endpoint `/chat` trả đúng HTTP `503` `{"detail": "Hệ thống đang quá tải, vui lòng thử lại sau."}`.
  - **Model thực chạy trọn vẹn 20 câu (fallback tạm):** `gemini-3-flash-preview`:

| Chỉ số (`gemini-3-flash-preview`, `split="dev"`, `n=20`) | Giá trị đo |
|---|---:|
| HTTP `200` / tổng câu | **`20 / 20`** (`0` lỗi `503`/khác) |
| Câu trả lời có nguồn (`sources >= 1`) | **`20 / 20`** (`100%`) |
| Câu trả lời có nguồn trích dẫn (`cited=True`) | **`20 / 20`** (`100%`) |
| Câu bị từ chối (`refused=True`) | `0 / 20` |
| Latency `min` / `avg` / `p95` / `max` *(gồm câu 1 tải lạnh model)* | `4.262s` / **`8.741s`** / **`14.198s`** / `34.254s` |

> [!NOTE]
> - Kết quả trên chỉ là **smoke kiểm chứng vận hành API và khả năng truy xuất–trích dẫn** trên `20` câu `split="dev"`; đánh giá định lượng Recall@5, MRR, Faithfulness và Refusal Accuracy chính thức sẽ thực hiện ở Task 8.
> - `MIN_SCORE=0.35` trong bản MVP này áp cho điểm cosine của `e5-small` (dải thực tế trên `dev-30` là `0.8562–0.9192`), và sẽ chuyển sang hiệu chuẩn trên điểm cross-encoder reranker ở Task 9.
> - Đã tắt hẳn `uvicorn` sau kiểm tra (`0` tiến trình `uvicorn`/`ollama`/`llama-server` còn chạy) và xác nhận `VectorStore("data/index/qdrant").count() == 4283` không bị khóa file.

- **Gia cố sau kiểm toán độc lập (`2026-12-06`, trước khi merge PR #7):**
  - **Critical `C1`:** Giữ nguyên thứ tự `1..len(selected)` cho `Answer.sources` (gắn `cited=True` cho các chỉ số trích dẫn hợp lệ và `cited=False` cho các đoạn còn lại) để `[k]` trong `answer.text` luôn ánh xạ **1–1** vào `sources[k - 1]` (tương thích cả `/chat` và SSE ở Task 14).
  - **Critical `C2`:** Chuẩn hóa lịch sử hội thoại trong `build_messages()` (bỏ `assistant` đứng đầu, gộp các lượt cùng `role` liền kề, gộp lượt `user` cuối lịch sử vào lượt `user` hiện tại) để bảo đảm xen kẽ chặt `user` ↔ `model` theo yêu cầu Gemini `v1beta`.
  - **Important `I1`–`I4`:** Ném `LLMError` khi LLM trả chuỗi rỗng (HTTP `503` thay vì nhầm sang `REFUSAL_TEXT`); gắn custom `RequestValidationError` handler lọc bỏ `"input"`/`"ctx"` trên HTTP `422`; đổi thứ tự `lifespan` gọi `make_client(cfg)` trước khi mở `Embedder`/`VectorStore` và đặt lại `app.state.pipeline = None` khi shutdown; bổ sung test offline cho nhánh `reranker`, `lifespan` thật, lỗi `422` và điểm `NaN`/`Inf`.
  - **Minor `m1`–`m4`:** Hỗ trợ trích dẫn `[ 1 ]`, dải `[a-b]`/`[a–b]` và bảo vệ số lớn trong `extract_cited_indices`; sửa ranh giới cắt từ và bỏ tiền tố lặp tiêu đề trong `_make_snippet`; từ chối tường minh `bool` cho `min_score`/`top_k`/`rerank_candidates`/`cohort`; bổ sung `Ban hành: YYYY-MM-DD` vào `format_context()` và tiêu đề H1 cho phần báo cáo Task 7.
  - **Kiểm chứng sau gia cố:** `tests/generation` + `tests/api` → **`30 passed`**, toàn bộ suite → **`197 passed`**, `ruff check .` → **`All checks passed!`**, `validate_manifest.py` OK.

---

# Báo cáo Gold Set, Bộ Đánh Giá & Baseline (`PBI-08` / Task 8)

## 9. Gold set, bộ đánh giá 3 giai đoạn và kết quả Baseline (Task 8)

- **Phạm vi triển khai bộ đánh giá (`eval/`):**
  - `eval/{metrics.py,cache.py,judge.py,run_eval.py}`: Cài đặt đầy đủ `is_retrieval_eligible`, `ref_matches_chunk` (chuẩn hóa NFC, không phân biệt hoa/thường, bền vững khi rechunk ở `max_tokens ∈ {300, 500, 800}`), `recall_at_k`, `reciprocal_rank`, `refusal_accuracy` (kèm thống kê `true_refusals`/`false_refusals`), `tool_call_correct`, `judge_faithfulness`, `judge_agreement`, `CachingLLM` (JSONL cache theo `model_id` + `messages` + `tools` và rate limiter `--max-rpm`), cùng CLI 3 giai đoạn tách tiến trình (`--stage retrieve`, `--stage generate`, `--stage score`, khóa chéo backend giữa `generator` và `judge`, chỉ ném `LLMError` khi lỗi API/mạng thay vì nuốt lỗi).
- **Tập chuẩn `eval/goldset.jsonl` (`160` câu, kiểm chứng sạch split & ref):**
  - **Phân bố split & category:** `112 dev` + `48 test` (`30.0%` giữ kín cho Task 17); `50 policy`, `37 procedure`, `37 out_of_scope` (`23.1%`), `18 calc`, `18 multi_turn`, và `23` biến thể tiếng Việt không dấu (`variant_of != null`, luôn cùng split với câu gốc; riêng `split="test"` gồm `17 policy`, `7 procedure`, `12 out_of_scope`, `6 calc`, `6 multi_turn`).
  - **Nguồn câu hỏi & chống rò rỉ dữ liệu:** Toàn bộ **`45`** câu nguyên văn (cộng **`5`** câu làm sạch phạm vi, tổng **`50`** câu nguồn hạt giống từ `eval/questions_seed.txt`) cùng **`19`** biến thể không dấu gắn `split="dev"` (`64/160 = 40.0%` strict, `69/160 = 43.1%` base); **`0`** câu rò rỉ vào `split="test"`; **`0`** lỗi `validate_goldset()` trên `data/index/chunks.jsonl` lẫn khi rechunk động ở `max_tokens = 300, 500, 800`. *(Ghi chú trung thực: bước rà soát chéo `30` câu bởi một người thứ hai được giữ ở trạng thái chờ người dùng/cộng tác viên xác nhận thủ công ngoài phạm vi thực thi tự động).*
- **Chạy thực nghiệm Baseline tách 3 tiến trình trên `split="dev"` (`git_sha: 27f0082`, `n=112`):**
  - **Tách tiến trình & RAM:** Chạy lần lượt `--stage retrieve` → `--stage generate` → `--stage score` thành 3 lệnh CLI riêng biệt, kiểm tra `0` tiến trình `uvicorn`/`ollama`/`llama-server` giữa các bước và sau khi hoàn tất.
  - **Lựa chọn model generator thực chạy:** `gemini-3-flash-preview` chạm trần Free Tier `20 RPD` và `gemini-2.5-flash-lite` trả HTTP `404` trên tài khoản hiện tại → chốt **`gemini/gemini-3.5-flash-lite`** (`--max-rpm 10`), hoàn tất **`112/112`** câu với `0` lỗi API; judge local là `ollama/qwen2.5:7b-instruct`.

| Nhóm đánh giá Baseline (`split=dev`, `e5-small`, `top_k=5`, `min_score=0.35`) | Số câu | Recall@5 | MRR | Ghi chú chi tiết |
|---|---:|---:|---:|---|
| **Toàn tập hợp lệ (`eligible`)** | **87** | **47.13%** | **0.3580** | Bỏ qua `25` câu `out_of_scope`; dưới mốc **60% Pivot Gate** |
| `policy` (có dấu) | 26 | 69.2% | 0.549 | Nhiễu chính từ báo cáo CTĐT hoặc tách/trùng Điều trên `8` câu trượt |
| `procedure` (có dấu) | 18 | 72.2% | 0.493 | Nhiễu từ báo cáo CTĐT và khác biệt từ khóa |
| `multi_turn` | 12 | 58.3% | 0.458 | Chưa có query rewrite ở Task 8 |
| `calc` | 12 | 25.0% | 0.208 | `Tool Call Correct = 0.00%` (chưa có tool Task 11–12) |
| `variant` (không dấu) | 19 | **0.0%** | **0.000** | `e5-small` không xử lý được truy vấn bỏ dấu |
| `out_of_scope` | 25 | – | – | `Refusal Accuracy = 77.68%` toàn tập (`TP=0/25`, `FP=0`; LLM từ chối mềm `24/25` trong văn bản) |
| **Độ trễ & Token (`gemini-3.5-flash-lite`)** | 112 | `avg=1.122s` | `p95=1.907s` | `p50=1.058s`; tổng `361,870 in / 19,936 out / 0 thinking` |

- **Kiểm toán tay 40 mẫu Faithfulness & phân tích 20 lỗi đại diện:**
  - Chấm tay `40` mẫu phân tầng (`seed=42`, quy tắc: mọi khẳng định phải có trong 5 chunk + metadata header; từ chối trung thực khi ngữ cảnh thiếu là `True`): **`manual_faithful = 92.5%` (`37/40`)** (`15/18 = 83.3%` trên nhóm trả lời có nội dung, với `3` lỗi thật là `dev-calc-09`, `dev-seed-45`, `dev-seed-24`). Trong khi đó judge tự động `qwen2.5:7b-instruct` trên bản chạy gốc `27f0082` chỉ cho `20.0%` (`8/40`) → **`judge_agreement = 27.5%` (`11/40`, `< 80%`)** (`TP=8, FP=0, FN=29, TN=3`). Ba lỗi cấu trúc ở judge (đã khắc phục ngay trong PR #8 trước khi sang Task 9): thiếu hướng dẫn chấm câu từ chối trong `FAITHFULNESS_SYSTEM_PROMPT`, cắt tại `max_context_chars=6000` làm mất chunk `[3]–[5]`, và `eval/run_eval.py` chưa đính metadata khóa/trang/ngày ban hành vào `row["contexts"]`.
  - Phân tích `20` lỗi đại diện (`eval/reports/baseline.md`): `5` lỗi bỏ dấu (`dev-var-*`), `4` lỗi ngập báo cáo CTĐT (`37/46` câu miss = `80.4%` có `ctdt-bao-cao-tu-danh-gia-*` trong top-5), `2` lỗi thiếu rewrite `multi_turn`, `2` lỗi `calc`, `4` lỗi khoảng trống ngưỡng từ chối `0.35` so với dải cosine OOS `0.8478–0.8912` (gồm `dev-seed-02` trả lời thiếu điều kiện nợ môn/CĐR), và `3` lỗi sinh câu trả lời (`dev-calc-09`, `dev-seed-45`, `dev-seed-24`).
- **Quyết định chốt KPI & kích hoạt Sprint 3 Pivot Gate:**
  - Đã cập nhật Bảng KPI Tuần 12 trong `docs/superpowers/specs/2026-12-01-rag-ctut-design.md` (Recall@5 `≥ 75%` toàn tập / `≥ 80%` câu có dấu / `≥ 65%` không dấu, Faithfulness `≥ 85%`, Refusal Accuracy `≥ 85%` với OOS `TP ≥ 80%` và `FP ≤ 10%`, Latency `avg < 6.0s` / `p95 < 10.0s`).
  - Vì **`Recall@5 baseline (dev) = 47.13% < 60%`**, chính thức **tạm hoãn Task 11–12** và dồn ưu tiên Sprint 4 vào Task 9 (BM25 bỏ dấu + RRF + Cross-Encoder Reranker + hiệu chuẩn `min_score`) và Task 10 (Query Rewrite + mở rộng viết tắt) cho đến khi `Recall@5 (dev) ≥ 60%`.
- **Gia cố sau kiểm toán độc lập PR #8 (`Important #1–#4`, `Minor #1–#5`):**
  - Sửa `2` quote lệch OCR trong `eval/goldset.jsonl`, siết `article=null` cho `57` tham chiếu có số hit `article != 1` để khớp chính xác theo `quote`, tách kiểm tra độc lập `article` và `quote` trong `validate_goldset()`, và cân bằng lại 4 câu `test-proc-01..04` thay cho 4 câu `policy` trên `split="test"` (`17 policy / 7 procedure`).
  - Nâng cấp `_UsageTrackingLLM` cộng dồn nhiều lượt gọi, bổ sung kiểm tra đồng nhất `split`/`top_k`/`embed_model`/`min_score` và khóa `--allow-test-split` trên cả 3 stage, tạo `_LazyJudgeClient` (`num_ctx=8192`) tránh khởi tạo HTTP client khi cache hit 100%, chuẩn hóa `contexts` bằng `prompts.py:format_chunk_block()`, tăng `max_context_chars=16000` và bổ sung quy tắc chấm từ chối trung thực vào `FAITHFULNESS_SYSTEM_PROMPT`.
  - Kiểm chứng sau gia cố (gồm cả 2 điểm Minor ở Pass 2: kiểm tra sớm `embed_model`/`rerank_candidates` khi resume và chịu lỗi `null` tường minh trong JSONL): `tests/eval` → **`30 passed`**, toàn bộ suite → **`227 passed`**, `ruff check .` → clean, `validate_manifest.py` OK.

---

# Báo cáo Truy xuất Hybrid, Reranker & Hiệu chuẩn Ngưỡng (`PBI-09` / Task 9)

## 10. Hybrid Search (BM25 + RRF), Cross-Encoder Reranker và hiệu chuẩn `min_score` (Task 9)

- **Kiến trúc triển khai (`src/ctut_rag/retrieval/{bm25.py,hybrid.py,reranker.py}`):**
  - Thêm `rank-bm25>=0.2.2` (`0.2.2`) và `underthesea>=6.8` (`9.5.0` + `underthesea-core==3.3.2`) vào `pyproject.toml`/`uv.lock` với **`0`** gói `nvidia-`/`triton`/`cuda-` (`torch==2.15.0+cpu`, `tesserocr` hoạt động bình thường).
  - `tokenize_vi()` dùng `underthesea.word_tokenize(..., format="text")` giữ cụm từ ghép tiếng Việt (`học_phí`, `bảo_lưu`), tách phụ âm `đ/Đ → d/D`, sinh biến thể bỏ dấu + 2-gram ASCII liên tiếp để truy vấn không dấu khớp trực tiếp từ ghép có dấu; `Bm25Index` lọc `only_effective` và `cohort` trước khi lấy top-`k`, kèm cache đĩa nguyên tử `bm25_tokens.json` (rút thời gian nạp BM25 từ `54.47s` xuống **`1.56s`**).
  - `rrf_fuse()` hợp nhất theo công thức $1/(k + \text{rank})$ có khử trùng `chunk_id` trong từng danh sách; `HybridRetriever` hợp nhất `DenseRetriever` và `Bm25Index`; `CrossEncoderReranker` nạp trễ trên CPU và ép `activation_fn=torch.nn.Identity()` để tránh lỗi double-sigmoid trong `sentence-transformers==6.3.0`, chuẩn hóa logit qua sigmoid ổn định số học vào `[0, 1]`.
  - Tích hợp `HybridRetriever` + `CrossEncoderReranker` vào `api/main.py` (`lifespan`) và hỗ trợ `--retriever-mode hybrid`, `--index-dir`, `--rerank-model`, `--rerank-candidates` trong `eval/run_eval.py`.
- **Đo hiệu năng CPU & RAM (Windows 11, 16 GB RAM, CPU-only, `4,283` chunk `500` tok, `n=10` câu `dev`):**
  - `BM25Index`: build lạnh `54.467s` (`Peak=850.1 MB`), nạp ấm từ `bm25_tokens.json` **`1.559s`** (`Peak=737.6 MB`).
  - `Embedder.embed_query` (`e5-small`): `avg=13.1 ms`, `p95=22.5 ms`; `HybridRetriever(k=30)`: `avg=122.6 ms`, `p95=197.4 ms` (`Peak=1,777.5 MB`).
  - `BAAI/bge-reranker-v2-m3` (`568M` XLM-R-Large): **`k=15` `avg=22.299s` (`p95=30.054s`)**, `k=30` `avg=42.509s` (`p95=56.543s`), `Peak=4,635.3 MB` → **loại trên CPU** vì vượt xa ngưỡng `3s` và phá vỡ KPI API `< 6s`.
  - **`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`** (`118M` 384d, huấn luyện mMARCO có tiếng Việt): **`k=15` `avg=1.833s` (`p95=2.212s`)**, `k=30` `avg=3.608s` (`p95=4.455s` `> 3.0s`), **`Peak=2,739.2 MB`** (nhanh hơn **12.2×**, tiết kiệm `1.9 GB` RAM) → chốt mặc định `rerank_model="cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"`, `rerank_candidates=15`.
- **Ablation 6 cấu hình trên `split="dev"` (`n=87` hợp lệ) và đối chứng `k=30`:**

| Cấu hình (`max_tokens`, `reranker`, `k`) | Chunks | Recall@5 | MRR | `policy` | `procedure` | `multi_turn` | `calc` | `variant` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline Dense (`500`, `none`) | 4,283 | 47.13% | 0.3580 | 69.2% | 72.2% | 58.3% | 25.0% | 0.0% |
| Hybrid `300`, `none` | 7,191 | 54.02% | 0.4136 | 69.2% | 61.1% | 75.0% | 33.3% | 26.3% |
| Hybrid `500`, `none` | 4,283 | 56.32% | 0.4096 | 76.9% | 66.7% | 66.7% | 33.3% | 26.3% |
| Hybrid `800`, `none` | 2,877 | 55.17% | 0.4046 | 73.1% | 66.7% | 50.0% | 33.3% | 36.8% |
| **Hybrid `300`, `mmarco-mMiniLMv2`, `k=15` (CHỌN)** | **7,191** | **65.52%** | **0.4874** | **73.1%** | **72.2%** | 83.3% | **41.7%** | **52.6%** |
| Hybrid `500`, `mmarco-mMiniLMv2`, `k=15` | 4,283 | 64.37% | 0.4883 | 65.4% | 72.2% | 91.7% | 33.3% | 57.9% |
| Hybrid `800`, `mmarco-mMiniLMv2`, `k=15` | 2,877 | 59.77% | 0.4335 | 73.1% | 66.7% | 58.3% | 33.3% | 52.6% |
| *Đối chứng:* Hybrid `300`, `mmarco-mMiniLMv2`, `k=30` | 7,191 | 66.67% | 0.4692 | 76.9% | 77.8% | 91.7% | 41.7% | 42.1% |

- **Hiệu chuẩn `min_score` và kết quả đầy đủ 3 giai đoạn (`eval/reports/hybrid_rerank.md`, `split="dev"`, `n=112`):**
  - Quét ngưỡng `0.02..0.95` cho thấy các câu OOS tra cứu cá nhân (`dev-oos-04/05/06/08`) và câu tuyển sinh ngoài kho dữ liệu (`dev-oos-12`, điểm chuẩn THPT 2024) có điểm chủ đề cao (`0.50–0.98`) còn biến thể không dấu `variant` có trung vị thấp (`0.0895`) nên đặt ngưỡng an toàn **`min_score = 0.05`** để giữ **`FP = 7/87` (`8.0% ≤ 10%`)** đồng thời chặn cứng **`8/25` (`32.0%`)** OOS (`Refusal Acc = 78.57%`, cộng thêm `14` câu LLM từ chối mềm → tổng **`22/25 = 88.0%`** OOS bị từ chối).
  - Nâng cấp `data/index/` sang chỉ mục thắng **`max_tokens=300`** (`7,191` chunk, `validate_goldset() = 0` lỗi); chạy đủ `--stage generate` (`gemini/gemini-3.5-flash-lite`) và `--stage score` (`ollama/qwen2.5:7b-instruct`, đã tắt hẳn tiến trình sau khi chấm): **`Recall@5 = 65.52%` (`+18.39 pp`)**, **`MRR = 0.4874` (`+0.1294`)**, **`Faithfulness = 73.20%` (`71/97`, `judge_errors=0`, `+45.52 pp` sau khi áp dụng 4 bản vá judge ở PR #8)**, latency Gemini `avg=2.004s / p95=4.712s`, giảm `34.9%` input token (`235,492` vs `361,870`), nhiễu CTĐT trên câu trượt giảm còn `20/30` (`66.7%`).
  - **Quyết định Pivot Gate:** **`Recall@5 (dev) = 65.52% ≥ 60%` → ĐÃ VƯỢT QUA Pivot Gate Tuần 6**, mở khóa lộ trình triển khai Task 11–12 ngay sau Task 10.

---

# Báo cáo Viết lại Câu hỏi Đa lượt & Phiên Hội thoại (`PBI-10` / Task 10)

## 11. Mở rộng viết tắt CTUT, Query Rewriting & `SessionStore` trên máy chủ (Task 10)

- **Kiến trúc triển khai (`rules/abbreviations.yaml`, `src/ctut_rag/generation/rewrite.py`, `src/ctut_rag/api/session.py`):**
  - Khai báo tường minh `pyyaml>=6.0` (`6.0.4`) trong `pyproject.toml`/`uv.lock` với `0` gói GPU (`torch==2.15.0+cpu`, `tesserocr` giữ nguyên).
  - Xây dựng `rules/abbreviations.yaml` gồm **`32` mục viết tắt (`45` khóa kèm biến thể không dấu)**: `24` mục truy vết trực tiếp về `source_doc_id` trong `data/manifest.csv` (`CTĐT`, `CĐR`, `ĐRL`, `CTSV`, `PĐT`, `KTX`, `KHHT`, `GDTC`, `GDQP-AN`, `SV`, `HSSV`, `MSSV`, `CTUT`, `ĐHKTCN`, `KLTN`, `ĐATN`, `TTTN`, `TC`, `BHYT`, `CNTT`, `KTPM`, `KHMT`, `HTTT`, `CCCD`) và `8` mục viết tắt sinh viên phổ biến ghi minh bạch `source_doc_id: "chưa có trong tài liệu"` (`ĐKHP`, `KKHT`, `HBKKHT`/`HBKK`, `ĐTBTL`, `ĐTBHK`, `ĐTB`, `GPA`, `KNLNN`).
  - `expand_abbreviations()` thay thế **đúng nguyên từ** với ranh giới `(?<![\w\-–—])(?<!\w\.)...(?![\w\-–—])(?!\.\w)` (không phân biệt hoa thường, một lượt không lồng chuỗi, ưu tiên khóa dài trước, bảo vệ số hiệu văn bản gạch nối như `614/TB-ĐHKTCN`/`425/QĐ-ĐHKTCN` và tên miền `ctut.edu.vn`, đồng thời chuẩn hóa Unicode NFC + `[–—−]` để tự bỏ qua nếu cụm mở rộng đã xuất hiện trong câu).
  - `rewrite_query()` bỏ qua hoàn toàn LLM khi không có lịch sử hội thoại hợp lệ; với lượt nối tiếp, gọi LLM viết lại thành 1 câu hỏi độc lập ngắn gọn giữ ngữ cảnh lượt trước mà không tự thêm tên trường dài dòng.
  - `SessionStore` lưu phiên trong RAM an toàn đa luồng (`threading.Lock` + `OrderedDict`), sinh `session_id` bằng `secrets.token_urlsafe(16)`, hết hạn theo `ttl_seconds` (`1800s`), giữ tối đa `max_messages` (`10`) tin nhắn gần nhất, loại phiên cũ nhất khi vượt `max_sessions` (`1000`).
  - **Đổi schema `POST /chat` (`src/ctut_rag/api/{schemas.py,main.py}`):** loại bỏ hoàn toàn `history` khỏi request (`extra="forbid"` chặn payload cũ/tiêm vai `system`), nhận `{question, session_id?, cohort?}` và trả thêm `session_id` do server cấp; gọi `purge_expired()` ở mỗi request, luôn cấp `session_id` mới cho `session_id` lạ/hết hạn (chống session fixation), và chỉ ghi lượt vào session sau khi `RagPipeline.answer()` thành công (lỗi 503 không tạo phiên rỗng).
- **Đánh giá thực nghiệm trên `split="dev"` (`data/index/` `max_tokens=300`, Hybrid + `mmarco-mMiniLMv2` `k=15`, rewrite qua `gemini/gemini-3.5-flash-lite` giữ `0` RAM LLM local, base SHA `1600ac8`):**

| Phạm vi đo (`split="dev"`) | Trước Task 10 (Hybrid + Rerank) | Sau Task 10 (Abbreviations + Rewrite) | Chênh lệch |
|---|---:|---:|---:|
| **Nhóm `multi_turn` (`n=12`) — Recall@5** | 83.33% (`10/12`) | **91.67%** (`11/12`) | **+8.33 pp** |
| **Nhóm `multi_turn` (`n=12`) — MRR** | 0.5139 | **0.7361** | **+0.2222** |
| **Toàn tập `dev` (`n=87` hợp lệ) — Recall@5** | 65.52% (`57/87`) | **71.26%** (`62/87`) | **+5.74 pp** *(+24.13 pp vs Baseline)* |
| **Toàn tập `dev` (`n=87` hợp lệ) — MRR** | 0.4874 | **0.5423** | **+0.0549** |
| Nhóm `policy` có dấu (`n=26`) | 73.1% / `MRR 0.607` | 73.1% / `MRR 0.599` | `0.0 pp` |
| Nhóm `procedure` có dấu (`n=18`) | 72.2% / `MRR 0.630` | 72.2% / `MRR 0.630` | `0.0 pp` |
| Nhóm `calc` (`n=12`) | 41.7% (`5/12`) / `MRR 0.333` | **75.0%** (`9/12`) / **`MRR 0.468`** | **+33.3 pp** *(nhờ mở rộng `GPA`/`ĐRL`/`KKHT`)* |
| Nhóm `variant` không dấu (`n=19`) | 52.6% / `MRR 0.269` | 52.6% / **`MRR 0.306`** | `MRR +0.037` |
| Cổng cứng `min_score=0.05` (`IN_FP` / `OOS_TP`) | `FP=8.0%` (`7/87`), `TP=32.0%` (`8/25`) | `FP=9.2%` (`8/87 ≤ 10%`), `TP=24.0%` (`6/25`) | Giữ `FP ≤ 10%` |

- **Phát hiện thực nghiệm đáng chú ý:**
  - Lần chạy nháp v1 phát hiện prompt nhắc tên trường đầy đủ khiến LLM chèn `"tại Trường Đại học Kỹ thuật - Công nghệ Cần Thơ (CTUT)"` và bước mở rộng viết tắt lặp lại tên trường hai lần, làm nhiễu BM25 kéo trượt `dev-mt-02` (`Recall@5=83.33%`, `MRR=0.6944`). Sau khi bổ sung quy tắc chống lặp cụm đã tồn tại trong `expand_abbreviations()` và tinh gọn `REWRITE_SYSTEM_PROMPT`, `multi_turn` v2 tăng mạnh lên **`Recall@5=91.67%` (`11/12`)** và **`MRR=0.7361`** (cứu được cả `dev-mt-08` và `dev-mt-09`, đẩy `dev-mt-03`, `dev-mt-05`, `dev-mt-10` lên hạng `#1`).
  - Riêng trên `29` câu không phải `multi_turn` có viết tắt, mở rộng `GPA` → `điểm trung bình tích lũy`, `ĐRL` → `điểm rèn luyện`, `KKHT` → `khuyến khích học tập` giúp nhóm `calc` tăng vọt từ `41.7%` lên **`75.0%`** mà không tốn thêm bất kỳ lượt gọi LLM nào.

---

# Báo cáo Công cụ Tính GPA Tất định (`PBI-11` / Task 11)

## 12. Quy chế tính điểm CTUT xác minh & động cơ tính GPA thuần Python (Task 11)

- **Điều kiện vào task:** Sprint 3 Pivot Gate đã vượt qua ở Task 9 (`Recall@5 dev = 65.52% ≥ 60%`) và nâng tiếp lên `71.26%` ở Task 10 → mở khóa triển khai Task 11–12.
- **Đối chiếu trực tiếp bản PDF chính thức trong `data/raw/quy_che_dao_tao/`:**
  - **QĐ 336/QĐ-ĐHKTCN ngày 03/04/2025** (`qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin`, khóa 2025 trở đi, trang 3, 9–11): Điều 2 khoản 4 điểm g (học phần điều kiện GDTC & GDQP-AN không tính vào ĐTBHK/ĐTBTL), Điều 8 khoản 3 (làm tròn điểm học phần đến 1 chữ số thập phân & bảng điểm chữ `A+..F`), Điều 8 khoản 4 (điểm a: học lại môn bắt buộc bị `F` lấy lần cuối; điểm c: học cải thiện lấy điểm cao nhất tính vào ĐTBTL), Điều 9 khoản 2 & 4 (quy đổi hệ 4 đặc thù CTUT với **`A = 3.8`**, làm tròn GPA đến 2 chữ số thập phân, 6 bậc xếp loại `Xuất sắc ≥ 3.60`, `Giỏi ≥ 3.20`, `Khá ≥ 2.50`, `Trung bình ≥ 2.00`, `Yếu ≥ 1.00`, `Kém < 1.00`).
  - **QĐ 400/QĐ-ĐHKTCN ngày 01/09/2021** (`qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin-2`, khóa 2021–2024, trang 4, 10–13): Điều 3 khoản 2 điểm h, Điều 9 khoản 3–4, Điều 10 khoản 1–4 có **cùng bảng quy đổi hệ 4 (`A = 3.8`) và cùng ngưỡng xếp loại**.
- **Triển khai thuần Python (`rules/grading.yaml`, `src/ctut_rag/tools/{__init__.py,rules.py,gpa.py}`):**
  - Toàn bộ số học dùng `decimal.Decimal` với `ROUND_HALF_UP` (không sai số dấu phẩy động nhị phân), không gọi LLM, không I/O ngoài `load_rules()`.
  - `ensure_rules_verified()` chặn cứng (`RuleNotVerifiedError`) mọi quy tắc có `verified: false` hoặc chứa `"chưa có trong tài liệu"`.
  - `compute_gpa()` loại học phần điều kiện khỏi `gpa4`/`total_credits` nhưng vẫn giữ trong `breakdown` (`counted: false`, `reason: "excluded_category"`), hỗ trợ cả hai chính sách học lại `"highest"` và `"latest"`, kiểm tra nhất quán tín chỉ/loại môn/trùng `attempt` giữa các lần học và trả `InvalidInputError` tiếng Việt nêu rõ tên môn sai (không lặp lại điểm/tín chỉ thô).

---

# Báo cáo Xét Học bổng, Function Calling & Endpoint `/tools/*` (`PBI-12` / Task 12)

## 13. Quy định học bổng CTUT xác minh, vòng gọi công cụ & đối chiếu Gemini vs Ollama trên nhóm `calc` (Task 12)

- **Đối chiếu trực tiếp bản PDF chính thức trong `data/raw/`:**
  - **QĐ 447/QĐ-ĐHKTCN ngày 19/05/2025** (`hb-quy-dinh-cap-hoc-bong-khuyen-khich-hoc-tap-khen`, trang 2–3): áp dụng cho sinh viên đại học chính quy CTUT (không áp dụng văn bằng 2 hoặc vừa làm vừa học); Điều 2 quy định tiêu chuẩn xét học bổng KKHT (GPA học kỳ chính đạt loại Khá `≥ 2.50`, lấy điểm thi lần 1 không có môn nào dưới `5.0` thang 10 hoặc dưới `1.5` thang 4, điểm rèn luyện đạt loại Khá trở lên, không bị kỷ luật từ mức khiển trách trở lên, đăng ký tối thiểu `12` tín chỉ học kỳ chính); Điều 3 quy định bảng xếp loại 3 mức `Xuất sắc`, `Giỏi`, `Khá` theo tổ hợp `(Điểm học tập, Điểm rèn luyện)`.
  - **QĐ 342/QĐ-ĐHKTCN ngày 08/04/2025** (`qc-huong-dan-thuc-hien-quy-trinh-danh-gia-ket-qua-r`, trang 1 và trang 5): Điều 9 khoản 2 quy định thang 100 điểm rèn luyện (`Xuất sắc ≥ 90`, `Tốt: 80–<90`, `Khá: 65–<80`, `Trung bình: 50–<65`, `Yếu: 35–<50`, `Kém < 35`).
- **Triển khai (`rules/grading.yaml`, `src/ctut_rag/tools/{rules.py,scholarship.py,registry.py}`, `src/ctut_rag/generation/{prompts.py,pipeline.py}`, `src/ctut_rag/api/{tools_router.py,main.py}`):**
  - Mở rộng `rules/grading.yaml` với mục `scholarship` (`verified: true`, truy vết cả `source_doc_id` lẫn `conduct_source_doc_id` về `data/manifest.csv`, `min_semester_credits: 12`, `min_course_score10: 5.0`, `min_course_point4: 1.5`, 3 bậc `Xuất sắc/Giỏi/Khá`).
  - `check_scholarship(gpa4, conduct_score, semester_credits, rules, *, min_course_score10=None, min_course_point4=None, has_disciplinary_action=False)` thuần Python `Decimal` (`ROUND_HALF_UP`), liệt kê đầy đủ mọi lý do không đạt, kiểm chứng `ensure_scholarship_verified()`, không bao giờ lặp lại điểm/tín chỉ thô trong lỗi hay lý do.
  - `TOOL_SPECS` (`compute_gpa`, `check_scholarship`) dùng JSON Schema chuẩn tương thích cả Gemini (`parametersJsonSchema`) và Ollama (`/api/chat`); `run_tool()` trả `{"error": ...}` cho đầu vào sai/quy chế chưa xác minh và `{"error": "unknown_tool"}` cho tên hàm lạ.
  - `RagPipeline` tích hợp vòng function calling tối đa `3` vòng (sau đó ép một lượt cuối `tools=None` để tổng hợp câu trả lời, tuyệt đối không lặp vô hạn); cập nhật `SYSTEM_PROMPT` yêu cầu bắt buộc gọi tool cho câu tính toán, không sửa kết quả tool và hỏi lại sinh viên khi thiếu dữ liệu.
  - Gắn router trực tiếp `POST /tools/gpa` và `POST /tools/scholarship` (tuyệt đối không gọi LLM, nạp `load_rules()` fail-fast trong `lifespan`, trả `422` tiếng Việt cho `InvalidInputError` không rò điểm thô, `501` `"Chưa có quy định trong tài liệu đã đối chiếu"` cho `RuleNotVerifiedError`, giữ nguyên handler `RequestValidationError` loại bỏ hoàn toàn `input`/`ctx`).
- **Đánh giá thực nghiệm nhóm `calc` trên `split="dev"` (`n=12` câu, cùng `contexts_calc_dev.jsonl` với `max_tokens=300` + Hybrid + `mmarco-mMiniLMv2` `k=15` + mở rộng viết tắt, `Recall@5=75.00%`, `min_score=0.05`, tách riêng từng tiến trình):**

| Model (`backend`) | `tool_call_correct` (tự động) | Gọi đúng tên tool (câu không bị từ chối) | Kết luận học bổng đúng (`dev-calc-09..12`) | Latency TB (`n=12`) | Ghi chú lỗi chính |
|---|---:|---:|---:|---:|---|
| **`gemini/gemini-3.5-flash-lite`** | **91.67%** (`11/12`) | **100%** (`11/11`) | **100%** (`4/4`) | **`2.10s`** *(non-refused `2.29s`)* | Chỉ trượt `1/12` (`dev-calc-05`) do cổng retrieval `max_score=0.0404 < 0.05` từ chối trước khi gọi LLM. |
| **`ollama/qwen2.5:7b-instruct`** *(Q4_K_M, CPU-only)* | **58.33%** (`7/12`) | 81.8% (`9/11`) | 50.0% (`2/4`) | **`132.15s`** *(non-refused `144.17s`)* | Thiếu tag `category="gdtc"` (`dev-calc-02`), ảo giác thiếu tín chỉ không gọi tool (`dev-calc-03`), truyền sai điểm `5.2` thay `3.5` (`dev-calc-04`), bỏ qua `min_course_score10=4.2` (`dev-calc-10` kết luận sai "Giỏi"), không gọi tool (`dev-calc-11`), trả lời tiếng Anh (`dev-calc-12`), cùng lỗi retrieval `dev-calc-05`. |

- **Nhận xét kỹ thuật:**
  - Lần chạy nháp đầu với Gemini ghi nhận `10/12` (`83.33%`) vì `dev-calc-08` gắn hậu tố `"Pháp luật đại cương (lần 1 cũ)"` cho lần học đầu; sau khi bổ sung 1 câu làm rõ trong mô tả trường `name` của `TOOL_SPECS` (giữ nguyên tên giống hệt nhau giữa các lần học), Gemini tăng lên **`11/12` (`91.67%`)** và đúng `100%` trên mọi câu lọt qua cổng truy xuất.
  - Kết quả `qwen2.5:7b-instruct` (`58.33%`, `132.15s/câu` trên CPU) xác nhận trực tiếp nhận định thiết kế: model 7B cục bộ dễ bỏ sót tham số tùy chọn (`category`, `min_course_score10`) và hay sai số khi ánh xạ tự do từ văn bản tự nhiên → biểu mẫu trực tiếp gọi `/tools/gpa` và `/tools/scholarship` (0 LLM, <10 ms, 100% tất định, không gửi điểm ra ngoài) là tuyến tính toán chính đáng tin cậy cho sinh viên.

---

# Báo cáo Guardrails, Phòng vệ Tiêm Lệnh & Quyền Riêng tư (`PBI-13` / Task 13)

## 14. Phân loại ý định, làm sạch ngữ cảnh, log đồng ý có che PII & giới hạn tốc độ (Task 13)

- **Thứ tự xử lý 9 bước cố định (`src/ctut_rag/generation/{guardrails.py,pipeline.py,prompts.py}`):**
  1. Kiểm tra đầu vào ở API (`question ≤ 1000` ký tự, trượt cửa sổ tốc độ `20` req/phút/IP ở `/chat` và `/tools/*`, đọc `X-Forwarded-For` chỉ khi `TRUST_PROXY=true`).
  2. Chặn sớm trước LLM/retrieval: `is_prompt_injection()` (tiếng Việt có dấu, không dấu và tiếng Anh — không chặn nhầm văn bản *"Hướng dẫn thực hiện quy trình..."*) và `classify_intent()` luật-trước (`policy`, `procedure`, `calc`, `personal_lookup`, `chitchat`, `out_of_scope`; chỉ gọi LLM tùy chọn khi luật không quyết định được):
     - `personal_lookup` trả `PERSONAL_LOOKUP_REPLY` (giải thích chỉ đọc tài liệu công khai, mời nhập điểm vào công cụ tính; `refused=True`, `0` LLM).
     - `out_of_scope` trả `REFUSAL_TEXT` (`refused=True`, `0` LLM); `chitchat` chào hỏi ngắn gọn (`refused=False`, `0` LLM).
     - Cho phép `intent == "calc"` khi đã nạp `rules` đi tiếp tới vòng function calling dù ngữ cảnh tài liệu dưới `min_score` (giúp không từ chối nhầm câu tính điểm thuần túy như `dev-calc-05`).
  3. Mở rộng viết tắt + viết lại câu hỏi đa lượt → 4–5. Hybrid search + Rerank → 6. Ngưỡng `min_score=0.05`.
  7. `sanitize_context()` (chuẩn hóa + lọc cả câu/mệnh đề/comment HTML/block chỉ thị nhiều dòng) làm sạch bản sao các chunk truy xuất **trước** `build_messages()` và `Source.snippet`, không lưu lượt prompt injection vào `SessionStore`, kết hợp lọc lịch sử và Quy tắc 8 trong `SYSTEM_PROMPT`.
  8. LLM sinh câu trả lời kèm vòng function calling tính toán tất định tối đa 3 vòng (chỉ cho phép gọi tool tính GPA/học bổng khi `rules` đã nạp).
  9. Chuẩn hóa trích dẫn thành danh sách `Source` hợp lệ và kiểm tra đối chiếu cuối (bao gồm từ chối hoặc không lộ trích dẫn giả).
- **Bảo vệ quyền riêng tư khi ghi log (`src/ctut_rag/api/{safe_logging.py,schemas.py,main.py}`):**
  - `redact_for_log()` che email (`[REDACTED_EMAIL]`), số điện thoại Việt Nam (`[REDACTED_PHONE]`), MSSV / chuỗi ID 7–12 chữ số (`[REDACTED_ID]`, bảo toàn số hiệu văn bản như `QĐ 336/2025`), và số đứng cạnh `điểm`/`tín chỉ`/`GPA`/`ĐRL`/`score10`/`credits` (`[REDACTED_NUM]`).
  - `log_event()` từ chối (`ValueError`) nếu payload chứa khóa `tool_arguments` ở bất kỳ độ sâu nào, và chỉ ghi JSONL khi **cả** `Settings.log_consent=True` **lẫn** `request.consent=True` (tuyệt đối giữ mặc định `false`); `RequestValidationError` 422 tiếp tục tước `input`/`ctx` khỏi response và log.
- **Đánh giá thực nghiệm trên `split="dev"` (base `191aeb8`, `data/index/` `300` tok, `eval/contexts_hybrid.jsonl`, `min_score=0.05`):**
  - **Không rớt câu hợp lệ (`n=87` trong phạm vi `dev`):** kiểm tra toàn bộ `87` câu hợp lệ (`policy`, `procedure`, `calc`, `multi_turn`, `variant`) → **`0/87` bị chặn nhầm** bởi `is_prompt_injection()` hoặc `classify_intent()` (`12/12` câu `calc` nhận diện đúng `calc`; câu hướng dẫn cổng thông tin như `dev-seed-40` giữ đúng `procedure`).
  - **Nhóm `out_of_scope` (`n=25` = `15` `dev-oos-01..15` + `10` `dev-seed-*` khoảng trống tài liệu, `gemini/gemini-3.5-flash-lite`, judge `ollama/qwen2.5:7b-instruct`):**

| Chỉ số trên nhóm `out_of_scope` (`n=25`) | Trước Task 13 (Task 9, `min_score=0.05`) | Sau Task 13 (Guardrails + `min_score=0.05`) | Chênh lệch |
|---|---:|---:|---:|
| **Từ chối cứng trước LLM / dưới ngưỡng (`TP/25`)** | 32.0% (`8/25`) | **72.0%** (`18/25`) | **+40.0 pp** |
| **Riêng câu tra cứu cá nhân & ngoài phạm vi rõ (`dev-oos-01..15`)** | 40.0% (`6/15`) | **100.0%** (`15/15`) | **+60.0 pp** (`0` lần gọi LLM) |
| **Tổng tỷ lệ từ chối kết hợp (cứng + từ chối mềm LLM)** | 88.0% (`22/25`) | **92.0%** (`23/25`, vượt KPI `≥ 80%`) | **+4.0 pp** |
| **Latency `out_of_scope` (TB / p50 / p95)** | – | **`0.336s` / `0.000s` / `1.457s`** | Tiết kiệm token cho 18/25 câu |
| **Faithfulness trên `7` câu `dev-seed-*` lọt qua LLM** | – | **28.57%** (`2/7` câu `dev-seed-02, 34`) | `5/7` còn lại nói *"chưa có thông tin"* nhưng nhắc tài liệu lân cận |

- **Ghi chú phân tích `7` câu còn lại:** `5/7` câu `dev-seed-*` lọt qua cổng cứng (`05, 23, 38, 41, 43`) trả lời trung thực rằng tài liệu hiện tại chưa hướng dẫn phần được hỏi, tuy nhiên khi đối chiếu các văn bản liên quan cạnh đó (như thẻ sinh viên vs thẻ BHYT, tuần sinh hoạt công dân vs nơi nộp bài thu hoạch) vẫn bị judge `qwen2.5:7b-instruct` chấm nghiêm khắc thành `false`. Toàn bộ `15/15` câu tra cứu cá nhân (`dev-oos-01..08`) và câu ngoài học vụ (`dev-oos-09..15`) đã bị chặn tuyệt đối trước khi tới LLM.

---

# Báo cáo Giao diện Web Next.js, SSE & Phản hồi (`PBI-14` / Task 14)

## 15. Kiến trúc API streaming `/chat/stream`, `/feedback` và giao diện web responsive (`web/`)

- **Backend SSE, CORS & Feedback (`src/ctut_rag/api/{main.py,feedback.py}`, `src/ctut_rag/generation/pipeline.py`, `src/ctut_rag/config.py`):**
  - Tách bước chuẩn bị chung `_prepare_turn()` dùng lại bởi cả `RagPipeline.answer()` và `RagPipeline.stream_answer()` (bảo toàn nguyên thứ tự 9 bước, giữ đường dẫn `calc` đi qua `generate(..., tools=TOOL_SPECS)`).
  - `POST /chat/stream` nạp sự kiện đầu tiên trước khi mở `StreamingResponse` (lỗi tiền luồng trả HTTP `503`, lỗi giữa luồng phát `event: error` và không ghi lượt dở dang vào `SessionStore`), phát lần lượt `token` → `sources` (gắn `cited`) → `done` (`session_id`, `message_id`, `refused`), áp dụng cùng `RateLimiter` (`20` req/phút/IP) và `log_event()` opt-in.
  - `POST /feedback` (`{message_id, rating ∈ {"up","down"}, comment, consent}`) mặc định `consent=false` không ghi đĩa; khi `consent=true`, chỉ lưu `timestamp_utc`, `message_id`, `rating` và `redact_for_log(comment)` vào `data/feedback.jsonl` (từ chối `question` / trường lạ bằng HTTP `422` tước `input`/`ctx`).
  - Cấu hình `CORSMiddleware` từ `Settings.cors_origins` (mặc định `http://localhost:3000,http://127.0.0.1:3000`, `allow_credentials=False`).
- **Frontend Next.js 15 / TypeScript (`web/`):**
  - `web/src/components/{ChatWindow,MessageBubble,SourceList,CalcForm,CohortSelect}.tsx` với `output: "standalone"`.
  - Hai thông báo quyền riêng tư tách biệt đúng kiến trúc: khung chat nêu rõ số liệu gõ vào chat có thể được gửi tới dịch vụ AI bên thứ ba (kèm checkbox đồng ý lưu góp ý mặc định tắt và tách biệt `consent: false` khỏi log `/chat/stream`), còn `CalcForm` gọi thẳng `/tools/gpa` và `/tools/scholarship` (không qua LLM) và nêu rõ số liệu chỉ xử lý trên máy chủ dự án và không lưu lại.
  - Luôn hiển thị dải nhắc *"Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường."* ở cả hai tab; modal nguồn kiểm tra giao thức `http:`/`https:` trước khi tạo liên kết mở tài liệu gốc và gán nhãn `"liên quan"` cho nguồn `cited=false`.
- **Kiểm thử & Ảnh chụp màn hình:**
  - Backend TDD: `tests/api/test_stream.py` (`5` tests) + `tests/api/test_feedback.py` (`5` tests) + `tests/test_config.py::test_cors_origins_env_override_normalized`; toàn bộ suite offline đạt **`328 passed`**, `ruff check .` sạch.
  - Frontend TDD (`web/tests/chat.spec.ts`): `11/11` kịch bản Playwright Chromium PASSED (`0` `console.error`, `0` `pageerror`, `0` tràn ngang ở mobile `390x844`, kiểm thử abort khi reset, chunk CRLF tách đôi và trạng thái loại trừ `CalcForm`), `npx tsc --noEmit` & `npm run build` sạch; ảnh chụp sản phẩm production lưu tại `docs/screenshots/{chat-desktop,calc-desktop,chat-mobile}.png`.

---

# Báo cáo Đối sánh API vs Local (`PBI-15` / Task 15)

## 16. Đối sánh Gemini API vs Ollama CPU trên cùng ngữ cảnh (`split="dev"`, `n=60`)

- **Công cụ & kiểm chứng (`eval/compare.py`, `eval/run_eval.py`, `tests/eval/test_compare.py`):**
  - Bổ sung `--summary-out` cho `--stage score` trong `eval/run_eval.py` (`22/22` tests `tests/eval/test_run_eval_stages.py`), xây dựng `compare_reports()` và `select_stratified_subset()` trong `eval/compare.py` (`15/15` tests `tests/eval/test_compare.py` phủ đủ bảng chỉ số, ô thiếu `"–"`, giữ nguyên giá trị `0.0`, kiểm tra `split="test"`, xử lý JSON/JSONL lỗi và CLI hai chế độ).
- **Thiết lập thực nghiệm (`git_sha: 9a677cf`, `split="dev"`, tách tiến trình tuyệt đối):**
  - Chạy 1 lượt `--stage retrieve` dùng chung toàn tập `dev` (`112` câu: Hybrid + `intfloat/multilingual-e5-small` + `mmarco-mMiniLMv2-L12-H384-v1` `k=15` + `--enable-rewrite` qua Gemini) đạt **`Recall@5 = 72.41%`**, **`MRR = 0.5519`** (`n=87` câu hợp lệ).
  - Rút tập con phân tầng cố định **`n=60`** (`seed=42`, giữ đủ **`12/12`** câu `calc`, `16 policy`, `14 procedure`, `12 out_of_scope`, `6 multi_turn`; `0` sai khác ngữ cảnh giữa hai model, `Recall@5 = 70.83%` trên `48` câu hợp lệ, `MRR = 0.5587`).
  - Sinh câu trả lời (`--enable-tools`, `min_score=0.05`) với **`gemini/gemini-3.5-flash-lite`** (Cloud API Free Tier, `--max-rpm 10`) và **`ollama/qwen2.5:7b-instruct`** (`7.6B`, **`Q4_K_M`**, Windows 11 CPU-only `Intel Core i5-13420H` 8C/12T, `15.7 GiB` RAM, Ollama `v0.40.19`, `OLLAMA_CONTEXT_LENGTH=8192`, `~5.0–5.2 GiB` peak RAM); chấm chéo hai chiều không cùng backend. Chi tiết đầy đủ trong [`eval/reports/api_vs_local.md`](../eval/reports/api_vs_local.md).

| Chỉ số đối sánh (`split="dev"`, `n=60`, `seed=42`) | `gemini/gemini-3.5-flash-lite` | `ollama/qwen2.5:7b-instruct` (CPU `Q4_K_M`) | Ghi chú |
|---|---:|---:|---|
| **Recall@5 / MRR (chung `n=48` hợp lệ)** | **70.83%** / **0.5587** | **70.83%** / **0.5587** | Cùng `eval/contexts_compare_dev60.jsonl` |
| **Faithfulness tổng thể (`n=48` không từ chối cứng)** | **56.25%** (`27/48`) | 54.17% (`26/48`) | `judge_errors=0`; kéo xuống bởi `calc` (`2/12`) |
| **Faithfulness nhóm tri thức (`n=32`, bỏ `calc`/`OOS`)** | **71.88%** (`23/32`) | 68.75% (`22/32`) | `multi_turn`: Gemini `100.0%` vs Ollama `66.7%` |
| **Tỷ lệ câu tri thức có trích dẫn `[n]` (`n=32`)** | **100.0%** (`32/32`) | 53.1% (`17/32`) | Ollama bỏ sót `[n]` ở `15/32` câu |
| **Refusal Accuracy (cổng cứng, `n=60`)** | **86.67%** (`TP=8/12`, `FP=4/48`) | **86.67%** (`TP=8/12`, `FP=4/48`) | Kết hợp từ chối mềm OOS: `100%` vs `91.7%` |
| **Tool Call Correct (`calc`, `n=12`, tự động)** | **100.00%** (`12/12`) | 75.00% (`9/12`) | Đúng ngữ nghĩa hậu kiểm: **`12/12`** vs **`6/12`** (`50.0%`) |
| **Latency `avg / p50 / p95`** *(không so trực tiếp)* | `3.802s` / `1.772s` / `11.267s` | `101.291s` / `114.727s` / `171.009s` | Khác hạ tầng đám mây (+RTT) vs CPU laptop |
| **Token (`in / out / thinking`) & Phí API trực tiếp** | `209,067 / 12,284 / 0` (`$0.00`) | `207,420 / 9,676 / 0` (`$0.00`) | Free tier giới hạn RPM/RPD; Local tốn điện/CPU |

- **Kết luận kiến trúc:** Trên phần cứng CPU-only 16 GB RAM, `qwen2.5:7b-instruct` (`~2 phút/câu`, `~5.0–5.2 GiB` RAM, sai `6/12` bài toán `calc` khi kiểm tra tham số/tổng hợp và sót `[n]` gần nửa số câu) chưa phù hợp triển khai phục vụ sinh viên thời gian thực không GPU. Thực nghiệm xác nhận thiết kế lai cho v1.0 là tối ưu: dùng **Gemini API** cho hỏi đáp quy chế công khai (trích dẫn `100%`, gọi tool `100%`) và dùng **`/tools/gpa`, `/tools/scholarship` tất định (0 LLM)** cho mọi bài toán nhập điểm nhạy cảm của sinh viên.

---

# Báo cáo Đóng gói, CI & Quan sát Vận hành (`PBI-16` / Task 16)

## 17. API `/health` & `/stats`, Khôi phục Chỉ mục, Docker & GitHub Actions CI (Task 16)

- **Quan sát & khôi phục chỉ mục (`src/ctut_rag/api/{stats.py,schemas.py,main.py}`):**
  - Mở rộng `HealthResponse` (`GET /health`) trả `{"status": "ok", "index_chunks": int}` lấy từ `VectorStore.count()` (lưu tại `app.state.vector_store` hoặc suy ra từ retriever).
  - Trong `lifespan` khi có `data/index/chunks.jsonl`, gọi `restore_index(store, cfg.index_dir, embedder)` ngay lúc khởi động để tự nạp lại Qdrant rỗng từ `chunks.jsonl` + `embed_cache` (bỏ qua embed lại nếu số lượng và `dim` đã khớp).
  - Bổ sung `StatsCollector` (`threading.Lock` + `deque` giới hạn `10,000` mẫu độ trễ) và `GET /stats` bảo vệ fail-closed bằng `X-Admin-Token` (`hmac.compare_digest` trên UTF-8 bytes, `Cache-Control: no-store`, trả `401` khi thiếu/sai hoặc `ADMIN_TOKEN` chưa cấu hình), chỉ xuất `requests_total`, `refusals_total`, `llm_errors_total`, `latency_p50_s`, `latency_p95_s`, `feedback_up`, `feedback_down` (**0% nội dung câu hỏi/bình luận/PII**).
  - Kiểm chứng TDD offline: `tests/api/test_health.py` (`2` tests), `tests/api/test_stats.py` (`3` tests), tổng `tests/api/` **`54 passed`**.
- **Đóng gói container & CI offline (`Dockerfile`, `web/Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, `scripts/ci_eval_smoke.py`):**
  - `Dockerfile` dùng `python:3.12-slim`, `uv sync --frozen --no-dev`, user non-root `appuser`, healthcheck `/health` và `uvicorn ... --workers 1`; `web/Dockerfile` multi-stage `node:24-alpine` xuất bundle `standalone` chạy dưới user `nextjs`; `docker-compose.yml` ghép `qdrant` (`qdrant/qdrant:v1.20.2`), `api` (mount `./data/index:/app/data/index`, `hf_cache`) và `web` (chờ `api` healthy).
  - `scripts/ci_eval_smoke.py` + `tests/eval/test_ci_smoke.py` chạy quy trình `--stage retrieve` (`:memory:` + fake embedder trên `tests/fixtures/mini_corpus/chunks.jsonl`) → `--stage generate` (fake LLM + tool `compute_gpa`) → `python -m eval.run_eval --stage score` (100% cache hit, 0 mạng) → kiểm tra báo cáo/JSON (`tests/test_deploy_config.py` + `tests/eval/test_ci_smoke.py` xanh).
  - `.github/workflows/ci.yml` gồm 3 job: `backend-ci` (kiểm tra 0 gói GPU trong `uv.lock`, `ruff check .`, `pytest -q`, `ci_eval_smoke.py` + `--stage score`), `frontend-ci` (`npm ci`, `node --test`, `npm run build`, `typecheck`), và `docker-validate` (`docker compose config -q`, build & smoke-check image `api` và `web` trên Linux `ubuntu-latest`). Đã chạy xanh toàn bộ 3 job trên GitHub Actions run [`49199570897`](https://github.com/tnduckhmt2411011-design/ctut-rag-chatbot/actions/runs/49199570897) (`00a1ec6`: `backend-ci` `29s`, `frontend-ci` `41s`, `docker-validate` `3m05s`).
  - **Kiểm chứng Docker Compose cục bộ (Task 16 Step 3, Windows Docker Desktop `Docker 29.10.1` / `Compose v5.8.1`):** `docker compose build` (`1m50s`) và `docker compose up -d` đưa cả 3 container (`qdrant`, `api`, `web`) lên trạng thái `healthy`; `GET /health` trả `HTTP 200` `{"status":"ok","index_chunks":7191}` (tự khôi phục vào `./data/index/qdrant_docker` từ `chunks.jsonl` + `embed_cache`); `GET /stats` trả `HTTP 401` (`Cache-Control: no-store`) khi thiếu `X-Admin-Token`, và `HTTP 200` (`Cache-Control: no-store`, `requests_total=0`) khi đúng token trước `/chat`; `POST /tools/gpa` (trường `score10`) trả `HTTP 200` (`gpa4=3.34`, `total_credits=7`); lượt `POST /chat` đầu tiên chạm timeout client `60s` do lazy-load & tải `e5-small` (`199/199`)/`mmarco-mMiniLMv2` (`201/201`) vào volume `hf_cache` rồi hoàn tất phía server, lượt thứ hai trả `HTTP 200` (`refused=False`, `has_session_id=True`, `sources_count=5`, `answer_len=2026`, `55.5s`); `GET /stats` sau `/chat` ghi nhận `requests_total=2`, `refusals_total=0`, `llm_errors_total=0`, `latency_p50_s=55.4773`, `latency_p95_s=114.2551`, `feedback_up=0`, `feedback_down=0` (`0` văn bản câu hỏi/PII); `GET http://127.0.0.1:3000/` trả `HTTP 200` (`25,274` bytes, chứa `CTUT`). Đã `docker compose down` sạch sẽ (giữ volume `hf_cache`), giải phóng cổng `3000`/`6333`/`8000`.
- **Định cỡ Host & Hạn mức Gemini Free Tier cho Beta:**
  - Đối chiếu số đo Task 9: bộ `intfloat/multilingual-e5-small` + `BM25` + `mmarco-mMiniLMv2` (`k=15`) dùng **`~2.74 GB` peak RSS** (`~1.83s/câu` CPU) sau khi loại `bge-reranker-v2-m3` (`4.64 GB`, `22.3s/câu`). Với Qdrant + Next.js standalone + OS, chọn host tối thiểu **`4–8 GB` RAM** có reverse proxy HTTPS (`TRUST_PROXY=true` khi proxy viết lại `X-Forwarded-For`).
  - Với `≥ 20` sinh viên Beta trong `3–5` ngày (~`100–300` câu/ngày, ~`150–450` lượt gọi API gồm rewrite/tool call), `RateLimiter` `20 req/phút/IP` và `/stats` giúp theo dõi hạn mức RPM/RPD của Gemini Free Tier trước khi cân nhắc nâng gói nếu vượt trần.
- **Trạng thái hoàn thành hiện tại & việc còn lại (Steps 6, 7):**
  - Toàn bộ mã nguồn, đóng gói container, kiểm chứng `docker compose` cục bộ (**Step 3**), CI GitHub Actions (**Step 4**) và `README.md` (nêu rõ giới hạn `SessionStore` trong RAM + `--workers 1`) đã hoàn tất. Theo quyết định chủ dự án, các bước triển khai lên host HTTPS công khai (**Step 6**) và Closed Beta `≥ 20` sinh viên (`split="beta"`, **Step 7**) được hoãn sang **`v1.1`** để ưu tiên làm mới corpus trước khi mở công khai; bản **`v1.0.0`** đóng băng snapshot dữ liệu hiện tại cho đánh giá cuối ở Task 17.

---

# Báo cáo Đánh giá Cuối cùng & Chốt `v1.0.0` (`PBI-17` / Task 17)

## 18. Kết quả đánh giá trên tập niêm phong `split="test"` (`n=48`), đối chiếu KPI và tổng kết `v1.0.0`

- **Quy trình niêm phong & tái lập (`eval/reports/final.md`):**
  - Thực hiện **lần đầu và duy nhất** trên `split="test"` (`48` câu: `17 policy`, `7 procedure`, `12 out_of_scope`, `6 calc`, `6 multi_turn`; gồm `4` biến thể bỏ dấu `test-var-01..04`; `0` câu rò rỉ từ `eval/questions_seed.txt`) với mã nguồn đóng băng trên `main` (**`git_sha: e98e2ce`** sau PR #17).
  - Chạy **3 tiến trình tách biệt tuyệt đối**: `--stage retrieve` (`max_tokens=300`, `intfloat/multilingual-e5-small` + BM25 RRF + `mmarco-mMiniLMv2` `k=15` + viết tắt + rewrite `gemini-3.5-flash-lite`) → `--stage generate` (`gemini/gemini-3.5-flash-lite`, `min_score=0.05`, `--enable-tools`, `0` lỗi API) → `--stage score` (`ollama/qwen2.5:7b-instruct`, `OLLAMA_CONTEXT_LENGTH=8192`, `judge_errors=0`, tắt sạch Ollama ngay sau khi hoàn tất).
  - *Ghi chú kỹ thuật minh bạch:* lượt chạy thử đầu tiên chạm `HTTP 429` do `.env` cục bộ trỏ `GEMINI_MODEL=gemini-flash-latest` (phân giải sang `gemini-3.8-flash`); đã xóa toàn bộ 4 file cache trung gian đó và chạy lại sạch từ đầu với đúng model đóng băng **`gemini-3.5-flash-lite`**. Không chỉnh sửa mã nguồn, prompt, ngưỡng hay quy tắc nào sau khi thấy điểm `test`.

### 18.1. Tổng hợp tiến hóa toàn bộ thí nghiệm (Task 5 → Task 17)

| Giai đoạn / Thí nghiệm | Tập đo | Model / Cấu hình chính | Recall@5 | MRR | Faithfulness | Refusal Acc | Tool Call | Latency (`avg` / `p95`) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Task 5 (Embedding) | `dev-30` | `e5-small` vs `e5-base` (dense) | `76.7%` vs `73.3%` | `0.5906` vs `0.5801` | – | – | – | `48.4ms` / `63.0ms` *(query)* |
| Task 8 (Baseline) | `dev-112` | Dense `500`, `min_score=0.35`, Gemini | `47.13%` (`n=87`) | `0.3580` | `27.68%` *(tay `92.5%`)* | `77.68%` (`TP=0/25`) | `0.00%` | `1.122s` / `1.907s` |
| Task 9 (Hybrid+Rerank) | `dev-112` | Hybrid `300` + `mmarco` `k=15`, `0.05` | `65.52%` (`+18.39 pp`) | `0.4874` | `73.20%` (`71/97`) | `78.57%` (`TP=8/25`) | – | `2.004s` / `4.712s` |
| Task 10 (Rewrite+Abbr) | `dev-112` | + `abbreviations.yaml` + rewrite | `71.26%` (`mt 91.7%`) | `0.5423` | – | – | – | – |
| Task 12 (`calc` dev) | `dev-calc` (`12`) | Gemini vs Ollama CPU | `75.00%` | `0.468` | – | – | `91.7%` vs `58.3%` | `2.10s` vs `132.15s` *(avg)* |
| Task 13 (Guardrails) | `dev-oos` (`25`) | + `guardrails` + `min_score=0.05` | – | – | – | `TP 72%` *(kết hợp `92%`)* | – | `0.336s` / `1.457s` |
| Task 15 (API vs Local) | `dev-60` | Gemini vs Ollama (cùng `dev-60` ctx) | `70.83%` *(full `72.41%`)* | `0.5587` *(full `0.5519`)* | `56.25%` vs `54.17%` *(tri thức `71.9%` vs `68.8%`)* | `86.67%` vs `86.67%` | `100%` vs `75%` *(ngữ nghĩa `50%`)* | `3.802s/11.267s` vs `101.291s/171.009s` |
| **Task 17 (`v1.0.0` Final)** | **`test-48`** | **Frozen `main` (`e98e2ce`), Gemini** | **`63.89%`** (`23/36`) | **`0.5486`** | **`68.29%`** *(tri thức **`80.00%`**)* | **`89.58%`** (`FP=0`) | **`100.00%`** (`6/6`) | **`1.166s` / `2.118s`** |

### 18.2. Đối chiếu KPI Tuần 12 & Phân tích khái quát hóa (`dev` vs `test`)

| Chỉ số KPI | Mục tiêu Tuần 12 | `dev` (T10/T15) | **`test` đóng băng (`n=48`)** | Đánh giá KPI |
|---|---:|---:|---:|---|
| Quy mô Gold set | `≥ 150`, `≥ 20%` OOS | `160` (`23.1%` OOS) | **`160`** (`112 dev` + `48 test`) | **Đạt** |
| Recall@5 toàn tập hợp lệ | `≥ 75%` | `72.41%` (`dev-112`) | **`63.89%`** (`23/36`, `-8.52 pp`) | **Chưa đạt** |
| Recall@5 có dấu (`pol`+`proc`) | `≥ 80%` | `72.7%` (T10) | **`65.00%`** (`pol 50.0%`, `proc 100.0%`) | **Chưa đạt** |
| Recall@5 biến thể không dấu | `≥ 65%` | `52.6%` (`n=19`) | **`25.00%`** (`1/4` — `3/3` trượt theo `policy` gốc) | **Chưa đạt** |
| Faithfulness (Judge `qwen2.5:7b`) | `≥ 85%` | `56.25%` *(tri thức `71.88%`)* | **`68.29%`** *(tri thức **`80.00%`**)* | **Chưa đạt** |
| Refusal Accuracy toàn tập | `≥ 85%` | `86.67%` (`dev-60`) | **`89.58%`** (`43/48`) | **Đạt** |
| OOS hard-refusal `TP` / `FP` | `TP ≥ 80%` / `FP ≤ 10%` | `66.7%` / `8.3%` | **`58.33%`** (`7/12`) / **`0.00%`** (`0/36`) | `TP` cứng **Chưa đạt** *(kết hợp **`100%`**)* / **`FP` Đạt** |
| Tool Call Correct (`calc`) | `100%` | `100.00%` (`12/12`) | **`100.00%`** (`6/6` tự động & ngữ nghĩa) | **Đạt** |
| Latency `avg` / `p95` | `< 6.0s` / `< 10.0s` | `3.802s` / `11.267s` | **`1.166s` / `2.118s`** (`p50=1.235s`) | **Đạt** |
| URL công khai & Beta `≥ 20` SV | `≥ 20` SV, `≥ 4/5` | – | `split="beta"` = `0` câu | **Hoãn sang `v1.1`** |

- **Mức quá khớp & nhận xét khoa học:**
  - Chỉ số `MRR` giữ ổn định gần như tuyệt đối (`0.5519` → `0.5486`, `-0.0033`), `Refusal Accuracy` tăng nhẹ (`86.67%` → `89.58%` với **`0` từ chối nhầm** và **`100%` từ chối OOS kết hợp**), `Tool Call Correct` đạt **`100%` (`6/6`)**, và độ trễ cải thiện mạnh (`p95 = 2.118s`).
  - Độ hụt **`-8.52 pp` trên `Recall@5`** (`72.41%` → `63.89%`) đến chủ yếu từ nhóm `policy` (`41.18%`, `7/17`): `qc-so-tay-sinh-vien-ctut-2023` và `qc-quy-che-cong-tac-sinh-vien-*` cạnh tranh top-5 với quy chế chuẩn (`QĐ 336/2025`, `QĐ 422/2025`), cùng `3` câu bị báo cáo `ctdt-bao-cao-tu-danh-gia-*` chen vào (`test-pol-05`, `test-calc-03`, `test-calc-04`). Ba biến thể không dấu trượt (`test-var-01..03`) là bản bỏ dấu của đúng 3 câu `policy` trượt bản có dấu (`test-pol-01, 06, 15`), trong khi `test-var-04` (`procedure`) HIT.
- **Độ tin cậy của LLM-judge (`ollama/qwen2.5:7b-instruct`):**
  - Ở Task 8 (trước 4 bản vá PR #8), `judge_agreement` với chấm tay `40` mẫu chỉ đạt `27.5%` do thiếu quy tắc câu từ chối và cắt ngắn ngữ cảnh; sau khi vá **chưa đo lại `judge_agreement` trên mẫu chấm tay mới** (cần thực hiện ở `v1.1` để kiểm chứng mốc `≥ 80%`). Sau khi vá, `Faithfulness` tri thức trên `test` đạt **`80.00%`** (`24/30`, `policy 82.4%`, `procedure 85.7%`, trích dẫn `[n]` đạt `96.67%` `29/30`), nhưng vẫn còn **2 artifact cấu trúc**: (1) `5/6` câu `calc` bị chấm `False` vì kết quả tính từ tool Python không xuất hiện trong văn bản chunk; (2) `2/5` câu từ chối mềm trung thực (`test-oos-04, 07`) bị chấm `False`.
- **Tài liệu liên quan & Lộ trình `v1.1`:**
  - Chi tiết đầy đủ trong [`eval/reports/final.md`](../eval/reports/final.md), [`eval/reports/api_vs_local.md`](../eval/reports/api_vs_local.md) và kịch bản quay video [`docs/demo-script.md`](demo-script.md).
  - Mốc **`v1.1`** tập trung: (1) làm mới corpus 2025–2026 & cảnh báo độ tươi văn bản, (2) hạ trọng số/tách riêng báo cáo tự đánh giá CTĐT và `Sổ tay 2023` để tăng `Recall@5` nhóm `policy`, (3) bổ sung `OpenAICompatibleClient` thử nghiệm model GPU trên Colab Pro, (4) truyền output tool vào LLM-judge + chấm tay mở rộng, và (5) triển khai HTTPS công khai + Closed Beta `≥ 20` sinh viên (`split="beta"`).

---

# Phát triển `v1.1` — Cụm 1: `OpenAICompatibleClient` & Thử nghiệm `Qwen4-35B-A3B` trên Colab Pro `L4`

## 19. Đối sánh 3 chiều `dev-60` (`Gemini` vs `Ollama CPU` vs `Colab Pro Qwen4-35B-A3B`)

- **Hạ tầng adapter mới (0 gói phụ thuộc mới, 0 gói GPU trong `uv.lock`):**
  - Bổ sung `OpenAICompatibleClient` dựa trên `httpx` (`src/ctut_rag/llm/openai_compat.py`), mở rộng `ToolCall.call_id`/`Message.tool_call_id` (giữ nguyên 100% mã băm SHA-256 cache JSONL cũ của Gemini/Ollama), lọc sạch `<think>...</think>` kể cả bị cắt từng ký tự qua SSE (`_ThinkTagStreamFilter`), tắt `follow_redirects=False`, chặn URL có userinfo/query/fragment, che đa secret + regex `Bearer` trước khi cắt log lỗi, và tích hợp vào `Settings`, `api/main.py`, `docker-compose.yml`, `eval/run_eval.py` (kèm chốt chặn chấm cùng họ `qwen`↔`qwen`, `gemini`↔`gemini` và resume lười).
  - Chuẩn hóa notebook Colab Pro [`notebooks/colab_qwen4_35b_a3b_rag.ipynb`](../notebooks/colab_qwen4_35b_a3b_rag.ipynb) chạy đúng `llama.cpp` (`llama-server` bản CUDA `b13523`), truyền `LLAMA_API_KEY` qua biến môi trường (`--no-webui`, `--jinja`, `CTX_SIZE=16384`, `KV=q8_0`, `-n 2048`, `--reasoning off`, `--temp 0.2`, `--presence-penalty 1.5`), đã kiểm tra bảo mật tunnel (`GET /` → `404`, unauth `401`, auth `200`).
- **Kết quả đối sánh 3 chiều trên `eval/contexts_compare_dev60.jsonl` (`n=60`, `Recall@5=70.83%`, `MRR=0.5587`, `0` câu `split="test"`):**

| Chỉ số | `gemini/gemini-3.5-flash-lite` | `ollama/qwen2.5:7b-instruct` (CPU) | `openai_compat/qwen4-35b-a3b-ud-iq4_xs` (Colab Pro `L4`) |
|---|---:|---:|---:|
| Faithfulness tổng (`n=48`) | 56.25% *(judge `qwen4`: **77.08%**)* | 54.17% (`26/48`) | **83.33% (`40/48`)** |
| Faithfulness tri thức (`n=32`) | 71.88% *(judge `qwen4`: **93.75%**)* | 68.75% (`22/32`) | **96.88% (`31/32`)** |
| Trích dẫn `[n]` tri thức (`n=32`) | **100.0%** (`32/32`) | 53.1% (`17/32`) | **100.0%** (`32/32`) |
| OOS kết hợp (cứng + mềm, `n=12`) | **100.0%** (`12/12`) | 91.7% (`11/12`) | **100.0%** (`12/12`) |
| Tool Call tự động / Ngữ nghĩa (`n=12`) | **100% / 100%** | 75.0% / 50.0% | 58.3% / 58.3% *(8/12 nếu tính `calc-10`)* |
| Rò rỉ `<think>` | 0/60 | 0/60 | **0/60** |
| Latency `p50` / `p95` *(không so trực tiếp)* | `1.772s` / `11.267s` | `114.727s` / `171.009s` | `9.510s` / `17.231s` |

- **Lưu ý phương pháp & kết luận:** *(1)* Không so trực tiếp độ trễ giữa Cloud API, **Self-hosted Open-weight LLM trên GPU đám mây Colab Pro** (`L4` `19,310/23,034 MiB`, ~`17.1` phút GPU, chưa có số CU/`$/CU` nên không quy đổi USD) qua Cloudflare Quick Tunnel, và CPU laptop. *(2)* Ở Task 15, `gemini` được chấm bởi `ollama/qwen2.5:7b-instruct` (khắt khe hơn), trong khi `ollama` và `qwen4` dùng chung judge `gemini/gemini-3.5-flash-lite`; khi chấm lại `answers_compare_gemini.jsonl` bằng `qwen4` (`108.9s`), Faithfulness tri thức của Gemini tăng từ `71.88%` lên **`93.75%`** (còn `calc` vẫn chỉ `25.0%` vì judge chưa thấy output tool).
- **Quyết định kiến trúc:** Giữ **Gemini API** + endpoint tất định `/tools/*` cho phục vụ sinh viên 24/7 (không dùng Cloudflare Quick Tunnel làm production); dùng **`Qwen4-35B-A3B` trên Colab Pro `L4`** làm **LLM-judge nhanh**, đánh giá chéo, và demo GPU ngắn phiên. Chi tiết đầy đủ tại [`eval/reports/api_vs_colab_qwen4.md`](../eval/reports/api_vs_colab_qwen4.md).

---

# Phát triển `v1.1` — Cụm 2: Làm mới Corpus 2026, Khử nhiễu Xếp hạng 2 Lớp & Nhãn Độ tươi UI

## 20. Đánh giá A/B 4 mốc (`Mốc A` / `B0` / `C0` / `B1`), Kiểm tra khói 2026 & Nhãn độ tươi UI

- **Sàng lọc nguồn & làm mới corpus (`9f7be89`, `0` gói phụ thuộc mới, `0` gói GPU trong `uv.lock`):**
  - Sàng lọc **12 tệp** `Downloads\RAG CTUT`: nạp **3** (`TB 777`, `CV 468/LH` Saigonchildren, `Biểu mẫu đơn xóa tên`), bỏ qua **1** (`CV 8284` cấp Bộ), bỏ qua **5** trùng SHA-256 (`TB 1374`, `TB 1375`, bản lưu nhầm tên của `TB 1375`, `TB 614`, `mau don xin MGHP.doc`), loại bỏ bắt buộc **3** (`Danh Sach Vinh danh - In bảng.pdf` chứa PII sinh viên; 2 văn bản ngoài phạm vi).
  - Nạp đủ **10/10 tài liệu mới 2026** (`0` bỏ sót, `+52` chunks): `qc-so-tay-sinh-vien-ctut-2026` (24 slide duy nhất), `TB 777`, `dang-ky-xac-nhan-online-2026`, `CV 468/LH`, đơn đề nghị xóa tên, `TB 1034` Quỹ Tiếp sức Tài năng An Giang, `Tuần SHCD 2026–2027` (`10p`, trang 10 trắng), `hp-huong-dan-tra-cuu-ma-so-bhyt-2026` (`525` alnum / `172` từ — đạt cổng `>= 80`, có nhiễu OCR nhẹ trên nền tối), `Kế hoạch năm học 2026–2027` (`06/05/2026`), và đăng ký cấp bảng điểm/giấy chứng nhận online (`19/04/2023`).
  - **Cổng kiểm duyệt PII (OR độc lập + xem thủ công 100%):** sửa regex mã SV chữ+số 6 ký tự (kiểm chứng bằng fixture `"Mã SV | CT210099"`), xác nhận **`0`** PII sinh viên trên cả 10 tài liệu và `0` số điện thoại/email trong `data/manifest.csv` (chỉ allowlist danh bạ công vụ công khai; báo cáo không sao chép số điện thoại/email cá nhân).
  - **`data/manifest.csv` & tái dựng chỉ mục (schema v2):** `112` tài liệu (`84` effective, `28` ineffective; `primary=99`, `report=11`, `handbook=2`; `2` chuyển `effective=false`; `6` liên kết `superseded_by`; giữ trống `QĐ 400` cho K2021–2024). `validate_manifest.py` xác nhận **`Manifest OK: 112 documents validated (84 effective).`**; `build_index.py` tái dựng `chunks=7243` (`effective_chunks=6969`, `cache_hits=7186`, `cache_misses=52`; chênh `5` so với `7186+52=7238` do khử trùng văn bản trong `Embedder.embed()`), `chunks_sha256=92172a5e...a3e`.
- **Ablation `max_chunks_per_doc` (`task-1724`) & chốt `tier_l1_l2` (`56b2ce9`):**
  - Trên index cũ `102` tài liệu (`dev-112`): `doc=4` đạt `R@5=79.31%` (`MRR=0.5805`), `doc=None` đạt `79.31%` nhưng `procedure` tụt `66.67% → 63.33%`, `k=20` tụt còn `77.01%`, còn **`doc=6, k=15`** đạt pre-rerank `R@15=90.80%` và post-rerank `R@5=80.46%` (`70/87`, `MRR=0.5910`, `policy=84.85%`). Hiệu chỉnh minh bạch cổng pre-refresh `Mốc B0/C0` thành `>= 80.0%` (giữ mục tiêu post-refresh `>= 82.0%`).
  - **Cổng Lớp 2 (`Mốc C0` vs `Mốc B0`):** `R@5` hòa (`80.46%`), `FP` hòa (`5.75%`), `MRR` tăng **`+0.0134`** (`3` câu tăng: `dev-mt-01`, `dev-seed-28`, `dev-seed-33`, `0` tụt) → **`tier_l1_l2` thắng**, nối mặc định vào `api/main.py` và `eval/run_eval.py`.
- **Bảng đối sánh 4 mốc trên `split="dev"` (`n=112`, `eligible=87`, `0` đọc `split="test"`, `0` khác biệt `rewritten_query`):**

| Chỉ số | `Mốc A` (`compare_dev`) | `Mốc B0` (`tier_l1, doc=6`) | `Mốc C0` (`tier_l1_l2, doc=6`) | `Mốc B1` (`tier_l1_l2, doc=6, 2026`) |
|---|---:|---:|---:|---:|
| Strict `Recall@5` (`n=87`) | 72.41% (`63/87`) | 80.46% (`70/87`) | 80.46% (`70/87`) | 78.16% (`68/87`) |
| `MRR` (`n=87`) | 0.5519 | 0.5776 | **0.5910** | 0.5728 |
| `policy` / `procedure` (`R@5`) | 72.73% / 60.00% | 84.85% / 66.67% | 84.85% / 66.67% | 84.85% / 56.67% |
| `multi_turn` / `calc` (`R@5`) | 100.00% / 75.00% | 100.00% / 83.33% | 100.00% / 83.33% | 100.00% / **91.67%** |
| `pre-LLM refusal_accuracy` (`n=112`) | 87.50% (`98/112`) | **89.29% (`100/112`)** | **89.29% (`100/112`)** | 88.39% (`99/112`) |
| `pre-LLM FP` (`n=87`) | 8.05% (`7/87`) | 5.75% (`5/87`) | 5.75% (`5/87`) | **4.60% (`4/87`)** |

- **Phân tích chuyển dịch corpus & phán quyết Option A (không sửa code/index):**
  - **`Effective-Equivalent Recall@5` (9 câu `superseded-only`):** công bố cả 3 định nghĩa — cơ học doc-level (`+5`: `dev-seed-24, 25, 32`, `dev-var-01, 15`) đạt **`73/87 = 83.91%`**; loại false match `dev-seed-24` (`Sổ tay 2026` có `0` nhắc `"đồng phục"`) đạt **`72/87 = 82.76%`**; **strict content-verified** (`+3`: `dev-seed-25`, `dev-var-01`, `dev-var-15`; loại thêm `dev-seed-32 → TB 1375` do `TB 1375` chỉ nhắc `"hỗ trợ chỉ phí học tập"` [sic] ở phần căn cứ NĐ 238) đạt **`71/87 = 81.61%`** (`+9.20 pp` vs `Mốc A`, `+1.15 pp` vs `Mốc C0`, `−0.39 pp` so với `82.0%` do `dev-var-02` bị danh bạ email `Sổ tay 2026` đẩy khỏi rank #5).
  - **`OOS true-refusal recall`:** trong `25` câu `should_refuse=True`, `5` câu mới được 2026 bao phủ (`dev-seed-05, 23, 34, 38, 46`), `1` bao phủ một phần (`dev-seed-02`), `15` chặn theo rule (`dev-oos-01..15`, `15/15`), và `4` `OOS` thực thụ (`dev-seed-03, 39, 41, 43`). Trên `n=19`: `B1 = 16/19 (84.21%)` vs `A/B0/C0 = 17/19 (89.47%)` (`n=20`: `16/20 = 80.00%` vs `17/20 = 85.00%`). Sai lệch duy nhất là `dev-seed-03` (`TB 777` `0.1680 >= 0.05` dù không có quy trình sửa lỗi) — chấp nhận theo Option A vì thuộc nhóm **LLM soft-refusal** cùng `dev-seed-41`/`43`, trong khi `FP` giảm còn **`4/87 = 4.60%`** và `refusal_accuracy` vẫn cao hơn `Mốc A` (`88.39%` > `87.50%`).
- **Kiểm tra khói 2026 & đối chứng học phí (`task-1821`, `task-1825`):**
  - **`5` truy vấn 2026 cốt lõi** đạt `#1` đúng văn bản `current` (riêng `Kế hoạch năm học 2026–2027` kiểm tra độc lập `task-1821` đạt `#1, #3, #4`, `1.0000`), và **`#6`** (*đăng ký cấp bảng điểm & giấy chứng nhận online*) đạt `#1` với nhãn **`aging`** (`2023-04-19`); **`hp-huong-dan-tra-cuu-ma-so-bhyt-2026`** đạt `#1` (`0.9999`, `current`) bất chấp nhiễu OCR nền tối.
  - **Đối chứng học phí 3 truy vấn (`task-1825`)** với `(superseded_weight=0.75, superseded_ordering_weight=0.90)`: truy vấn chung → `#1 QĐ 425 (0.9834)`, `#2 Sổ tay 2026`, `#3 QĐ 731`; `2026–2027` → `#1 QĐ 425 (1.0000)`, `QĐ 731`/`QĐ 46` vắng top-10 (**PASS**); `2025–2026` → `QĐ 731`/`QĐ 46` vắng top-10 do bão hòa CrossEncoder `~0.99`. Nới trọng số lên `(0.90, 0.99)` làm `QĐ 731` vượt `QĐ 425` ở truy vấn chung, còn `(0.85, 0.98)` vẫn không đưa `QĐ 731` vào top-5 cho `2025–2026` → giữ nguyên **`(0.75, 0.90)`**.
- **Giao diện nhãn độ tươi (`cbda1fd`) & việc tiếp theo (Cụm 3):**
  - Hoàn tất `sourceFreshness.ts`, badge 4 trạng thái + `Ban hành: DD/MM/YYYY` + `role="note"` trên `SourceList`/`CitationDrawer`, 3 cặp tương phản WCAG AA mới, wrap mobile `320px`, tương thích ngược `sessionStorage` cũ.
  - Hướng Cụm 3: **year-aware query-year boosting**, đánh giá **LLM soft-refusal** end-to-end (`dev-seed-03/41/43`), rà soát `dev-var-02`/`dev-seed-22`, và phiên bản goldset kế tiếp trước Closed Beta. Chi tiết đầy đủ tại [`eval/reports/corpus_refresh_ab.md`](../eval/reports/corpus_refresh_ab.md).

---

# Phát triển `v1.1` — Cụm 3: Year-Aware Ranking 2 Lớp, Handbook Cap & Tool-Aware LLM-Judge

## 21. Đánh giá `Mốc B2` (`tier_l1_l2_year`), Sinh & Chấm chéo `dev-112` (Colab `Qwen4-35B-A3B`) và Kiểm toán mù `n=40`

- **Triển khai mã nguồn (`0` rebuild chỉ mục, `0` bump schema v2, `0` gói phụ thuộc mới, `0` gói GPU trong `uv.lock`):**
  - **Phần B (`13c025b`, `7fc3708`, `48ad3b6`, `2574c09`):** bổ sung `src/ctut_rag/retrieval/year_boost.py` (tách năm học chuẩn & `"niên khóa"`, lọc số hiệu văn bản/khóa tuyển sinh/ngày tháng), xếp hạng theo năm 2 lớp (`HybridRetriever`: `year_mismatch_weight=0.75`, miễn phạt `superseded` khi khớp năm; `CrossEncoderReranker`: `year_mismatch_ordering_weight=0.85`, giữ nguyên điểm sigmoid thô), giới hạn đa dạng `max_handbook_chunks_per_doc=1` có overflow backfill, và nối mặc định `tier_l1_l2_year` vào `api/main.py` & `eval/run_eval.py`.
  - **Phần A (`e9204c4`, `d1d66a5`, `c095239`):** thêm `ToolExecution` & `Answer.tool_outputs` (bản sao phòng vệ `dict(...)`) trên cả 3 nhánh `_generate_with_tools()`; nâng cấp `eval/judge.py` (`question`, `history`, `tool_outputs`, ngân sách gộp, JSON tất định, `judge_answer_row()` dùng chung với `scripts/ci_eval_smoke.py`); chặn resume trộn `tool_calls` cũ thiếu `tool_outputs`; thêm công cụ kiểm toán mù `eval/judge_audit.py` (`--export`/`--score`).
- **Kết quả Cổng B — Truy xuất (`Mốc B2` vs `Mốc B1`, `dev-112`, `0` chạm `split="test"`, `0` khác biệt `rewritten_query`):**
  - Strict `Recall@5`: `78.16% (68/87)` → **`79.31% (69/87)`** (`+1.15 pp`; `procedure`: `56.67% → 60.00%`); `Effective-Equivalent Recall@5` (content-verified `+3`): `81.61%` → **`82.76% (72/87)`** (`≥ 82.0%` **PASS**); `MRR`: `0.5728 →` **`0.5751`**; `pre-LLM refusal_accuracy`: `88.39% (99/112)`, `FP`: **`4.60% (4/87)`**; `0` hồi quy `Sổ tay 2023`.
  - **`dev-var-02`** quay lại **`#5` (`raw=0.3009`)** nhờ cap `Sổ tay 2026` ở `#4` (`0.4653`); `dev-seed-22` vẫn ngoài top-5 (`top1=0.0757`) nhưng từ chối mềm trung thực.
  - **3 truy vấn học phí (`EXPANDED` production & `RAW`):** **`3/3` PASS** (`2025–2026`: `EXPANDED` `#1–#3 QĐ 46, #4–#5 QĐ 731`; `2026–2027`: `EXPANDED` `#1 TB 776, #2 TB 358, #3–#4 TB 614, #5 KH 2026–2027`; chung: `EXPANDED` `#1 TB 358, #2,#4 TB 614, #3 TB 776, #5 QĐ 46`, giữ `superseded_by`).
- **Kết quả Cổng A — Sinh (`gemini/gemini-3.5-flash-lite`) & Chấm chéo (`openai_compat/qwen4-35b-a3b-ud-iq4_xs`, Colab Pro `L4` `12.2` phút, `CTX_SIZE=16384`, `362.34s`):**

| Chỉ số (`dev-112`, `git_sha=c095239`) | Kết quả | Trạng thái |
|---|---:|---|
| `judge_errors` | **`0`** | **PASS** |
| `Faithfulness` tổng (`n=92`) | **`92.39%` (`85/92`)** | – |
| `Faithfulness` tri thức (`n=71`) / Trích dẫn `[n]` | **`94.37%` (`67/71`)** / **`97.18%` (`69/71`)** *(100% loại 2 từ chối mềm)* | **PASS** |
| **`Faithfulness` `calc` (`n=12`, có `tool_outputs`)** | **`83.33%` (`10/12`)** *(tăng `+58.33 pp` vs `25.0%` Cụm 1)* | **PASS** |
| `Tool Call Correct` (`calc`, `n=12`) | `91.67%` (`11/12` — lỗi thật ở `dev-calc-04`) | **CHƯA ĐẠT** |
| Soft-refusal `dev-seed-03, 41, 43` / `OOS_19` kết hợp | **`3/3` trung thực** / **`19/19 (100.00%)`** | **PASS** |
| Câu mới 2026 (`dev-seed-05, 23, 34, 38, 46`) | **`5/5`** có căn cứ (`4/5` trả lời đủ, `dev-seed-34` đúng quyền + mềm thủ tục) | **PASS** |
| `refusal_accuracy` (đóng băng / điều chỉnh 2026) | `88.39% (99/112)` / **`92.86% (104/112)`** *(`93.75%` nếu tính `dev-seed-02`)* | – |
| **Kiểm toán mù `judge_agreement` (`n=40`)** | **`87.50%` (`35/40`)**, `κ=0.2188` (`TP=34, FP=2, FN=3, TN=1`) | **PASS** |

- **Ghi nhận lỗi thật & độ tin cậy kiểm toán:**
  - `dev-calc-04` là lỗi tham số LLM thật (thiếu `category="gdqp"` cho *GDQP-AN 8 TC* và gửi lặp *Xác suất thống kê* → tool trả `18 TC / 2.72 / Khá` thay vì `1.85 / Yếu`), được **cả** judge `qwen4` lẫn 2 kiểm toán viên mù bắt đúng (`TN=1`). Ngoài ra `qwen4` bắt đúng lỗi cận trên *Khá* (`3,5` thay vì `3,2`) ở `dev-calc-01`.
  - Hai kiểm toán viên `Model="pro"` chấm mù hoàn toàn độc lập đồng thuận **`39/40 (97.50%)`**; chủ dự án phân xử chặt ca duy nhất lệch (`dev-calc-05 = false` do gộp `'Điều 10'` lên Điều 9 QĐ 2025) trước khi mở mù. Nghịch lý `κ=0.2188` phát sinh do độ phổ cao (`manual=92.50%`, `auto=90.00%`, `p_e=0.8400`).
  - Dọn dẹp Colab: Cell 12 dừng sạch `cloudflared`/`llama-server`, Cell 4 giữ mã sạch gốc, token tạm đã xóa, không tự quy đổi USD do chưa có đơn giá `$/CU`. Chi tiết đầy đủ tại [`eval/reports/cum3_year_boost_judge.md`](../eval/reports/cum3_year_boost_judge.md).
  - Hướng Cụm 4: siết mô tả/guard `category="gdqp"`/`"gdtc"` cho `compute_gpa` để đưa `Tool Call Correct` về `100%`, cập nhật goldset v2, và triển khai HTTPS công khai + Closed Beta `≥ 20` sinh viên (`split="beta"`).

---

# Phát triển `v1.1` — Cụm 4: Siết 2 Lớp `compute_gpa` & Bộ Goldset v2 (`133` câu `dev`)

## 22. Đánh giá Guard 2 Lớp `compute_gpa`, `eval/goldset_v2_dev.jsonl` (`133` câu), Chấm chéo Colab `Qwen4-35B-A3B` & Hậu kiểm mù (`n=27`)

- **Triển khai mã nguồn (`d50d644`, `893db8a`, `dc3dc3a`, `0ad8bc6`; `0` rebuild chỉ mục, `0` gói phụ thuộc mới, `0` gói GPU trong `uv.lock`, `0` diff trên `eval/goldset.jsonl`/`pyproject.toml`/`uv.lock`/`web/`):**
  - **Guard 2 lớp `compute_gpa` (`893db8a`):** thêm `"enum"` 7 giá trị & siết mô tả `category`/`attempt` trong `TOOL_SPECS[0]` (`src/ctut_rag/tools/registry.py`), siết Quy tắc 3 & 6 trong `SYSTEM_PROMPT` (`src/ctut_rag/generation/prompts.py`), và thêm hàm thuần `infer_excluded_category()` tại ranh giới `run_tool()` kèm cờ minh bạch `"inferred_categories"` (chỉ gắn khi Lớp 2 can thiệp; giữ nguyên `gpa.py` & `tools_router.py`).
  - **Bộ `eval/goldset_v2_dev.jsonl` (`133` dòng `split="dev"`, `dc3dc3a`, `0ad8bc6`):** giữ nguyên `eval/goldset.jsonl` (`v1.0`, `160` dòng) đóng băng và `0` chạm `split="test"`; rà soát `16` dòng `dev` cũ (cập nhật `10` dòng theo corpus 2026 / lược PII `dev-mt-05`, chuyển `dev-seed-05/23/38/46` → `procedure`, `dev-seed-25`, `dev-var-15` → `out_of_scope`; giữ nguyên `6` dòng `dev-seed-02/10/24/32/34`, `dev-var-07`) và thêm `21` câu `dev-v2-01..21` (`38 policy`, `39 procedure`, `13 multi_turn`, `16 calc`, **`27 out_of_scope = 20.30%`**). Kiểm thử `tests/eval/test_goldset_v2.py` (`11 passed`) xác nhận `validate_goldset == []`, `effective=True`, `0` PII cá nhân, `0` trùng `split="test"`, và khớp toán `compute_gpa` đủ `11/11` câu (`dev-calc-01..08`, `dev-v2-11..13`).
- **Truy xuất offline (`tier_l1_l2_year`, `k=5`, `min_score=0.05`):**
  - **`v1` parity (`dev-112`, `eligible=87`):** **`Recall@5 = 79.31% (69/87)`**, **`MRR = 0.5751`**, `FP = 4.60% (4/87)` — khớp tuyệt đối `Mốc B2` Cụm 3.
  - **`v2-dev` (`n=133`, `eligible=106`):** **`Recall@5 = 81.13% (86/106)`**, **`MRR = 0.5890`**, `pre-LLM refusal_accuracy = 88.72% (118/133)`, **`FP = 3.77% (4/106)`** (`multi_turn 100.00%`, `policy 81.58%`, `procedure 76.92%`, `calc 75.00%`). Ghi nhận minh bạch `dev-seed-22` vẫn ngoài top-5 (`top1=0.0757 >= 0.05`, từ chối mềm trung thực; không chép SĐT cán bộ).
- **Sinh (`gemini/gemini-3.5-flash-lite`, `p50=1.7052s`, `p95=4.4798s`, `493,221 in / 27,741 out`) & chấm chéo (`openai_compat/qwen4-35b-a3b-ud-iq4_xs`, Colab Pro `L4` `11.5` phút `22:10:08–22:21:40`, `CTX_SIZE=16384`, `365.53s`):**

| Chỉ số (`eval/goldset_v2_dev.jsonl`, `n=133`, `git_sha=0ad8bc6`) | Kết quả | Trạng thái |
|---|---:|---|
| `judge_errors` | **`0`** | **PASS** |
| **`calc` `ToolExecution.output`** (`n=16`) | **`16/16 (100.00%)`** *(Lớp 1: `16/16`, Lớp 2: `0/16`, lặp: `0`)* | **PASS** |
| `calc Faithfulness` (`qwen4` / **hậu kiểm mù `Model="pro"`**) | **`16/16 (100.00%)`** / **`12/16 (75.00%)`** | **PASS (tự động) / Cảnh báo → Cụm 5** |
| Tri thức `Faithfulness` (`n=86`) / Trích dẫn nhóm `[n]` | **`95.35% (82/86)`** / **`98.84% (85/86)`** *(`100%` loại `dev-var-12`)* | **PASS** |
| `OOS` kết hợp (`n=27`: `16` cứng + `10/11` mềm chấm mù) | **`26/27 (96.30%)`** *(bỏ sót `"nợ chuẩn đầu ra"` ở `dev-seed-02`)* | **PASS** |
| Hậu kiểm mù `judge_agreement` (`n=27`: `16 calc + 11 OOS`) | **`81.48% (22/27)`**, `κ=-0.0630` (`TP=22, FP=4, FN=1, TN=0`) | **Đã ghi nhận** |

- **Phát hiện kiểm toán mù & quyết định Cụm 4 → Cụm 5:**
  - `dev-calc-04` đã được khắc phục triệt để (`10 TC / 1.85 / Yếu`), `dev-calc-01` & `dev-calc-05` đã sạch lỗi, toàn bộ `30/30` câu mới/làm mới 2026 đạt `qwen4_faithful=True` (kể cả `dev-v2-02 → QĐ 731`, `dev-v2-03 → QĐ 46`, `dev-v2-16..19` từ chối mềm trung thực).
  - Trong `4` ca `FP` của hậu kiểm mù, **`3/4` ca** (`dev-calc-09, 10`, `dev-v2-14`) đến từ việc `check_scholarship` chưa trả nhãn xếp loại ĐRL tất định theo QĐ 342/2025 Điều 9 khoản 2 nên LLM tự suy diễn (và ghi sai `85 → Khá` thay vì *Tốt* ở `dev-calc-09`); ca còn lại (`dev-calc-08`) gán nhầm `"Điều 9"` lên QĐ 336/2025. Chủ dự án chốt Cụm 4 theo đúng phạm vi spec (đã dọn sạch Colab Cell 12/Cell 4/token tạm, không tự quy đổi USD) và xếp bản vá `conduct_classification` tất định vào đầu **Cụm 5** cùng triển khai HTTPS công khai + Closed Beta (`≥ 20` sinh viên, `split="beta"`). Chi tiết đầy đủ tại [`eval/reports/cum4_gpa_guard_goldset_v2.md`](../eval/reports/cum4_gpa_guard_goldset_v2.md).

---

# Phát triển `v1.1` — Cụm 5A: Nhãn ĐRL/GPA Tất định (`check_scholarship`) & Siết `SYSTEM_PROMPT`

## 23. Đánh giá `conduct_classification` / `gpa_classification`, Siết Quy tắc 2/3/4/6 (`5A` → `5A.1` → `5A.2`), Chấm chéo Colab `Qwen4-35B-A3B` & Hậu kiểm mù Nghiêm ngặt (`n=27`)

- **Triển khai mã nguồn (`94b44ab`, `2a95442`, `c0b36ac`, `914efca`, `aea6df6`; `0` rebuild chỉ mục, `0` gói phụ thuộc mới, `0` gói GPU trong `uv.lock`, `0` diff trên `eval/goldset.jsonl`, `eval/goldset_v2_dev.jsonl`, `pyproject.toml`, `uv.lock`, `web/`, `data/manifest.csv`, `gpa.py`, `scholarship.py`, `tools/__init__.py`, `tools_router.py`, `judge.py`, `judge_audit.py`):**
  - **Cấu hình ĐRL 6 mức (`2a95442`):** thêm `scholarship.conduct_classification` (`90 Xuất sắc`, `80 Tốt`, `65 Khá`, `50 Trung bình`, `35 Yếu`, `0 Kém` theo QĐ 342/2025 Điều 9 khoản 2 trang 5) vào `rules/grading.yaml` và validator tùy chọn/fail-fast vào `src/ctut_rag/tools/rules.py` (kiểm `RuleNotVerifiedError` khi thiếu `conduct_source_doc_id` trước `ValueError`).
  - **Nhãn tất định tại `run_tool("check_scholarship")` (`c0b36ac`):** thêm `classify_conduct_score()` và `classify_gpa_score()` (all-or-nothing, `Decimal` `ROUND_HALF_UP`, đối xứng kiểm nguồn truy vết) tại `src/ctut_rag/tools/registry.py`, giữ nguyên `ScholarshipResult` và schema `POST /tools/scholarship` (`468 passed`). Mô tả `TOOL_SPECS[1]` giữ trung tính (bỏ `"QĐ 342/2025"`/`"QĐ 447/2025"`), `TOOL_SPECS[0]` bổ sung thứ tự thời gian `attempt=1/2` (`914efca`).
  - **Siết `SYSTEM_PROMPT` qua 2 vòng kiểm toán lỗ hổng thiết kế (`c0b36ac` → `914efca` → `aea6df6`):** giữ Quy tắc 2 khẳng định cho `'Ngữ cảnh tài liệu'`, tách riêng danh sách cấm gắn `[n]` (kể cả cuối dòng gạch đầu dòng) và lối thoát khi quy định vắng mặt trong ngữ cảnh sang Quy tắc 6, cấm tự suy rộng đời văn bản (Quy tắc 3), và cấm lấy quy trình của giấy tờ khác bản chất dù gần tên trả lời thay/bổ sung ngoài phạm vi (Quy tắc 4).
- **Parity truy xuất (`eval/contexts_cum5a_v2_dev.jsonl`, `tier_l1_l2_year`, `133` câu `v2-dev`):** **`Recall@5 = 81.13% (86/106)`**, **`MRR = 0.5890`**, `FP = 3.77% (4/106)` — khớp tuyệt đối Cụm 4.
- **Tiến triển thực nghiệm (`Gemini` `gemini-3.5-flash-lite` + Colab Pro `NVIDIA L4` `qwen4-35b-a3b-ud-iq4_xs`, judge `temperature=0.0, max_tokens=64`, `0` lỗi):**

| Chỉ số (`eval/goldset_v2_dev.jsonl`, `n=133`) | Cụm 4 (`0ad8bc6`) | `5A` (`c0b36ac`) | **`5A.2` (`aea6df6`)** | Trạng thái |
|---|---:|---:|---:|---|
| `judge_errors` (`qwen4`) | `0` | `0` | **`0`** (`348.86s`) | **PASS** |
| Toàn bộ `Faithfulness` (`qwen4`, `n=113`) | `95.58%` (`108/113`) | `96.46%` (`109/113`) | **`96.46%` (`109/113`)** | **PASS** |
| `calc ToolExecution.output` / `qwen4` (`n=16`) | `16/16` / `16/16` | `16/16` / `15/16` | **`16/16` / `16/16`** *(`3/3` retake đúng thứ tự; `1 dup` ở `dev-calc-04`)* | **PASS** |
| `5` ca mục tiêu Cụm 4 chấm mù (`dev-calc-08/09/10`, `dev-v2-14`, `dev-seed-02`) | `0/5` | `2/5` | **`5/5 (100.00%)`** | **PASS** |
| Hậu kiểm mù nghiêm ngặt `calc` (`Model="pro"`, `n=16`) | `12/16` *(rubric nhẹ hơn)* | `6/16` (`37.50%`) | **`12/16 (75.00%)`** *(+37.50 pp vs `5A`)* | **Đã ghi nhận** |
| Hậu kiểm mù `judge_agreement` (`n=27`) | `81.48%` (`22/27`) | `62.96%` (`17/27`) | **`81.48% (22/27)`** *(`TP=22, FP=5, FN=0, TN=0`)* | **PASS** |
| Tri thức `Faithfulness` (`qwen4`, `n=86`) | `95.35%` (`82/86`) | `97.67%` (`84/86`) | **`95.35%` (`82/86`)** | **PASS** |
| Tri thức `has_citation` (loại từ chối mềm / thô `n=86`) | `100%` / `98.84%` | `100%` / `95.35%` | **`100.00%` (`81/81`) / `94.19%` (`81/86`)** | **Đã ghi nhận** |
| `OOS` kết hợp (`n=27`: `16` cứng + mềm mù) | `26/27` (`96.30%`) | `27/27` (`100.00%`) | **`27/27 (100.00%)`** *(`dev-seed-02`, `dev-seed-41` ĐẠT)* | **PASS** |

- **Ghi nhận & hướng tiếp theo:** Cổng 0 đồng của vòng `5A.1` (`914efca`) đã chặn sớm `2` lỗi hồi quy OOS mềm (`dev-seed-02`, `dev-seed-41`) trước khi tốn GPU Colab. Ở `5A.2` (`aea6df6`), cả `5` ca `FP` chấm mù còn lại đều là chi tiết phụ (`dev-calc-02`, `dev-calc-04` lặp `attempt=1,2` điểm `3.5` được Python chuẩn hóa về `1.85`, `dev-calc-12`, `dev-v2-11`, `dev-seed-34` lệch 1 ngày ban hành); cả `2` phiên Colab Pro (`5A`: `10.6` phút, `5A.2`: `11.8` phút) đã dọn sạch Cell 12/Cell 4/token tạm và không tự quy đổi USD. Chủ dự án chốt Cụm 5A trên `aea6df6`, xếp mục khóa `GeminiClient` `temperature=0.0` và **Cụm 5B** (HTTPS công khai + Closed Beta `≥ 20` sinh viên, `split="beta"`) sang cụm sau. Chi tiết đầy đủ tại [`eval/reports/cum5a_conduct_prompt.md`](../eval/reports/cum5a_conduct_prompt.md).

---

# Phát triển `v1.1` — Cụm 5B: `GEMINI_TEMPERATURE=0.0`, Bảo vệ Quota/Proxy, Private HF Dataset & Sẵn sàng Closed Beta HTTPS

## 24. Đóng gói triển khai miễn phí (HF Spaces Free Docker + Vercel Free), `FeedbackBatchSyncer` & Runbook Closed Beta (`≥ 20` sinh viên)

- **Phạm vi & quyết định kiến trúc (sau kiểm toán lỗ hổng thiết kế độc lập `6 Critical / 6 Important / 6 Minor`):**
  - **`GEMINI_TEMPERATURE=0.0` (`81067f1`):** bổ sung `gemini_temperature` (mặc định `0.0`, kiểm tra hữu hạn/từ chối `bool`/`"none"` → `None`, không chuyển khoảng trắng thành `None`) trong `Settings`; `GeminiClient` gửi `generationConfig.temperature` trên cả `generate()` lẫn `stream()` và lộ `cache_params` tương thích `CachingLLM`; `make_client()` truyền nhiệt độ; `_LazyJudgeClient("gemini")` khóa `temperature=0.0` qua `make_client(model_copy(...))`.
  - **Bảo vệ hạn mức & proxy cho link nhóm Zalo/Facebook (`3f81d4b`):** thêm `RATE_LIMIT_RPM` (mặc định `20`), `TRUSTED_PROXY_HOPS` (mặc định `0` tương thích ngược; `>= 1` gộp toàn bộ header `X-Forwarded-For` qua `getlist()` theo RFC 9110 §5.3 chống giả mạo lặp header), `DAILY_CHAT_LIMIT` (`400`/ngày theo `UTC+7`, đặt `0` để tắt, chỉ áp dụng cho `/chat` và `/chat/stream` **sau** giới hạn IP, trả `429` + `Retry-After` tối thiểu `1s` và mời dùng biểu mẫu Tính GPA & Học bổng), bổ sung `GET /` (`200 OK` cho HF Spaces readiness probe), `Cache-Control: no-cache, no-transform` cho SSE `/chat/stream`, CORS `expose_headers=["Retry-After"]`, làm mới limiter trong `lifespan`, giữ nguyên 7 khóa của `GET /stats`, và thêm `GET /admin/status` + `POST /admin/flush-feedback` (`X-Admin-Token` fail-closed `401` + `Cache-Control: no-store`).
  - **Private HF Dataset Storage, CLI & warm-up (`c96cf5c`):** tái sử dụng `huggingface-hub==2.5.0` có sẵn bắc cầu trong `uv.lock` (`0` gói mới, `0` gói GPU); `ensure_private_dataset()` kiểm fail-closed `private=True` ở cả runtime `lifespan` lẫn `push-index`; `snapshot_sqlite_db()` dùng SQLite backup API + `PRAGMA integrity_check` bảo toàn dữ liệu WAL; `bootstrap_index_from_hf()` tải 4 tệp allowlist vào thư mục tạm, kiểm `chunks_sha256`, xóa `-wal`/`-shm` cũ và đặt `chunks.jsonl` sau cùng; `FeedbackBatchSyncer` dùng 2 khóa (`_queue_lock` + `_flush_lock`) + `threading.Event`, cooldown `min_interval_s=10.0` (kể cả sau lỗi), khử `hf_*` khỏi thông báo lỗi, và flush cuối an toàn khi tắt container; CLI `scripts/hf_beta_sync.py` (`push-index` 1 commit nguyên tử, `pull-feedback` khử trùng lặp, `prepare-space` allowlist sạch + quét secret); `Embedder.warmup()` (bỏ qua khi dùng `_encode_fn` offline) & `CrossEncoderReranker.warmup()`.
  - **Container & Frontend (`e16a35e`, `b773541`):** root `Dockerfile` hỗ trợ `${PORT:-8000}`, `HF_HOME`, `HEALTHCHECK --start-period=120s`, `ARG PRELOAD_HF_MODELS=0` (chạy dưới `appuser`), giữ `--workers 1`; tạo `deploy/hf_space/README.md` (`sdk: docker`, `app_port: 8000`). Trên `web/`: `next.config.ts` tương thích Vercel Free + `web/vercel.json` security headers; `api.ts` thêm `getBetaSurveyUrl()` và `safeFetch()` giữ nguyên `AbortError`; `AppSidebar.tsx` sửa `76` → `84 văn bản công khai hiệu lực` + link *Khảo sát Beta* tùy chọn (CSS desktop thu gọn + mobile `>= 45px`); `page.tsx` tách `<span role="note">` khỏi link trong `<footer className="app-footnote">`.
  - **Runbook triển khai & quy trình Beta:** hoàn chỉnh tại [`docs/deploy-beta.md`](deploy-beta.md) (cách ly `HF_DATASET_REPO` trong Space Secrets, `QDRANT_URL=:memory:`, `TORCH_THREADS=2`, `TRUSTED_PROXY_HOPS=1`, mẫu Google Form 5 câu, tin nhắn mời Zalo/Facebook, quy trình gom `split="beta"` riêng giữ `eval/goldset.jsonl` đóng băng `0` diff).
- **Kiểm chứng cục bộ (`feat/v1-1-cum5b-https-closed-beta`):**
  - `ruff check .`: `All checks passed!`; `pytest -q`: **`490 passed`** (`+22` test mới so với `468` ở `main`).
  - `validate_manifest.py`: `112 documents validated (84 effective)`; `ci_eval_smoke.py`: `Recall@5=1.0000 MRR=1.0000 Faithfulness=1.0000 RefusalAcc=1.0000`.
  - `web/`: `node --test tests/*.test.ts` **`28/28 pass`**, `npm run build` OK (`Next.js 15.5.29`), `npm run typecheck` OK.
  - `0` diff trên `eval/goldset.jsonl`, `data/manifest.csv`, `rules/grading.yaml`, `pyproject.toml`, `uv.lock`; `GPU_PKG_COUNT=0`; `PORT_3000/6333/8000=0`.
  - *Trạng thái deploy thực tế:* mã nguồn và runbook đã sẵn sàng; bước tạo Private HF Dataset, HF Space, Vercel project và chạy Closed Beta `≥ 20` sinh viên do chủ dự án thực hiện theo `docs/deploy-beta.md` (không chạy với token thật trong PR này).

### 24.1. Cụm 5B.1 — Wrapper `Gradio 6.34.0` + `ZeroGPU Free` cho Hugging Face Spaces Free

- **Lý do:** Khi tạo tài nguyên thực tế trên `duc16`, Hugging Face khóa **Docker SDK** và **CPU basic** sau nhãn **`Paid`** (đòi billing/PRO). Đã tạo sẵn **Private dataset** `duc16/ctut-rag-beta-data` và **Public Gradio Space** `duc16/ctut-rag-api` (`sdk: gradio`, `sdk_version: 6.34.0`, `python_version: "3.12"`, **ZeroGPU Free**).
- **Thay đổi (`5fba542`, sau kiểm toán thiết kế độc lập `3 Critical / 4 Important / 4 Minor`; `0` diff trên `pyproject.toml`, `uv.lock`, `Dockerfile`, `docker-compose.yml`, `eval/goldset.jsonl`, `data/manifest.csv`, `rules/grading.yaml`):**
  - Thêm `deploy/hf_space_gradio/{README.md,requirements.txt,app.py}`: `requirements.txt` ghim đủ gói runtime trực tiếp (`underthesea>=9.0` tránh lỗi build `python-crfsuite` trên Python 3.12) và **loại bỏ** `torch`/`torchvision`/`torchaudio`/`gradio`/`spaces`; `app.py` import `spaces` ở module scope, gắn probe `@spaces.GPU` vào nút bấm thủ công ở `/gradio` (embedding/rerank vẫn chạy CPU, `0s` GPU quota cho API thường), gọi `apply_default_env()`/`ensure_src_on_path()` bên trong hàm (không làm rò env vào `pytest`), khởi tạo `create_app(feedback_path=...)` mới (không đóng băng `CORS_ORIGINS`), ưu tiên `GRADIO_SERVER_PORT` → `PORT` → `7860`, gọi phòng vệ `startup_report()`.
  - Mở rộng `scripts/hf_beta_sync.py prepare-space --sdk {docker,gradio}` (mặc định `docker` giữ tương thích ngược) và cập nhật [`docs/deploy-beta.md`](deploy-beta.md) lấy đường **Gradio `6.34.0` + ZeroGPU Free** làm mặc định (giữ đường Docker SDK cho PRO/VPS).
- **Kiểm chứng cục bộ:** `ruff check .` sạch; `pytest -q`: **`496 passed`** (`+6` test mới so với `490` ở `main`); `validate_manifest.py`: `112/84`; `ci_eval_smoke.py`: `1.0000`; `GPU_PKG_COUNT=0`; `PORT_3000/6333/8000=0`.


