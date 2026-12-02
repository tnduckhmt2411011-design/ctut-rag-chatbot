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
  - `Embedder` (`src/ctut_rag/retrieval/embedder.py`): nạp lười `SentenceTransformer`, tự động gắn tiền tố `"query: "` / `"passage: "` cho họ model `E5`, chuẩn hóa L2 và cache vector trên đĩa SQLite (`data/index/embed_cache/embeddings.sqlite3`) theo khóa `sha256(model_name + "\0" + formatted_text)` sau từng batch.
  - `VectorStore` (`src/ctut_rag/retrieval/store.py`): hỗ trợ `":memory:"` cho unit test offline, Qdrant lưu đĩa cục bộ (`data/index/qdrant`) trên máy dev Windows để tránh tiêu tốn RAM Docker/WSL2, và URL `http://...` cho môi trường deploy container (`docker-compose.yml`); hỗ trợ lọc `only_effective` và khoảng khóa `cohort_from <= cohort <= cohort_to` (giữ các văn bản không giới hạn khóa).
  - `index_io.py` & `scripts/build_index.py`: lưu/đọc nguyên tử `data/index/chunks.jsonl` và khôi phục `VectorStore` rỗng (`restore_index`) trực tiếp từ cache đĩa mà không cần embed lại.

- **Số liệu build chỉ mục toàn bộ corpus (CPU Windows 11, `Intel Core i5-13420H`, 15.7 GB RAM, `--threads 4 --batch-size 16`):**

| Chỉ số | Giá trị đo thực tế |
|---|---:|
| Số tài liệu đầu vào | **102** (`76` còn hiệu lực, `26` hết hiệu lực) |
| Tổng số chunk (`max_tokens=500`, `overlap_tokens=40`) | **4,283** (`4,089` hiệu lực + `194` hết hiệu lực) |
| Phân bố chunk hiệu lực | Báo cáo tự đánh giá `bctdgct` (10 file): **3,233 (`79.1%`)**; 66 tài liệu còn lại: **856 (`20.9%`)** |
| Số văn bản chunk duy nhất trong cache (`sha256`) | **4,282** |
| Thời gian embed lần đầu (`intfloat/multilingual-e5-small`) | **`533.47s`** (~8.9 phút, `8.03 chunks/s`) |
| Thời gian build lại Qdrant đĩa khi đã có cache (`build_index.py`) | **`10.05s`** (`cache_hits=4,282`, `cache_misses=0`, `embed_s=0.14s`, `upsert_s=6.25s`, `store_count=4,283`) |
| Thời gian khôi phục vào store rỗng (`restore_index`) | **`0.59s`** (`restored=4,283`, `cache_hits=4,282`, `cache_misses=0`) |

---

## 6. Sàng lọc CPU & So sánh 2 model Embedding trên tập `dev`

### 6.1. Sàng lọc `BAAI/bge-m3` trên CPU máy dev
- Khảo sát trên mẫu phân tầng 64 chunk thực tế (`mean = 375.8` từ, `mean = 483.5` XLM-R subword, `36/64 = 56.25%` vượt quá `512` subword): `BAAI/bge-m3` (`568M`, FP32, `max_seq_length=512`, `threads=4`, `batch_size=8`) đạt **`0.78 chunks/s`**, chiếu toàn bộ `4,283` chunk mất **`~92.1 phút`** (`2,023 MB` RSS đo trên 16 chunk).
- Thử nghiệm lượng tử hóa INT8 động PyTorch (`torch.ao.quantization.quantize_dynamic`) trên 16 chunk (`threads=8`) chỉ tăng lên **`1.35 chunks/s`** (`~52.8 phút`), nhưng làm **tụt tương đồng cosine so với FP32 xuống trung bình `0.9270` (`min = 0.9011`)** và **RSS tăng vọt lên `6,143 MB`** → loại bỏ.
- Do `intfloat/multilingual-e5-large` (`560M`, 24 lớp XLM-R Large) có chi phí CPU tương đương (`~90 phút`/lượt) trong khi Task 9 cần ablation nhiều kích cỡ chunk trên CPU, nhóm thực hiện so sánh chính thức cặp **`intfloat/multilingual-e5-small`** vs **`intfloat/multilingual-e5-base`** (tách 2 tiến trình con độc lập để giải phóng hoàn toàn RAM).

### 6.2. Bảng so sánh thực nghiệm (`eval/dev_embed_30.jsonl`, `split="dev"`)
- **Điều kiện đo:** `30` câu hỏi trích trực tiếp từ `eval/questions_seed.txt` (khóa cứng ở `split="dev"`, gắn `gold_refs` xác minh thủ công theo chunk thực tế của `5` nhóm `doc_type`), truy xuất trên toàn bộ `4,283` chunk (`only_effective=True`), chạy tuần tự bằng `scripts/compare_embeddings.py`, `--threads 4 --batch-size 16`, `torch==2.15.0+cpu`, base git SHA `cfbc723` (nhánh `feat/pbi-05-embeddings-vectorstore`).

| Model | Dim | Recall@5 | Recall@10 | MRR | Embed time (s) | Speed (c/s) | Avg query (ms) | p95 query (ms) | Peak RSS (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`intfloat/multilingual-e5-small`** *(chọn)* | 384 | **76.7% (23/30)** | **83.3% (25/30)** | 0.5596 | **533.5** | **8.03** | **53.6** | **63.0** | **1,545** |
| `intfloat/multilingual-e5-base` | 768 | 73.3% (22/30) | 76.7% (23/30) | **0.5687** | 1709.1 | 2.51 | 80.7 | 94.0 | 2,300 |

### 6.3. Kết luận chọn model & phân tích lỗi (7 câu miss top-5 của `e5-small`)
- **Lý do chọn `intfloat/multilingual-e5-small` làm `Settings.embed_model`:** đạt `Recall@5` (`+3.4%`) và `Recall@10` (`+6.6%`) cao hơn hẳn `e5-base` trên 30 câu hỏi thực tế của CTUT, đồng thời tốc độ index nhanh hơn **`3.2×`**, truy vấn nhanh hơn **`1.5×`** và tiêu thụ ít hơn **`755 MB` RAM** (`1,545 MB`), giữ biên an toàn khi ghép thêm BM25 và cross-encoder reranker ở Task 9 trên máy 16 GB RAM.
- **Phân tích 7 câu miss top-5 của `e5-small`** (`dev-seed-09`, `dev-seed-20`, `dev-seed-27`, `dev-seed-32`, `dev-seed-33`, `dev-seed-44`, `dev-seed-48`; trong đó `09` và `32` lọt vào top-10):
  1. **Lệch từ vựng nội bộ & thuật ngữ hành chính:** câu hỏi dùng `"cảnh báo học vụ"`, `"khiếu nại điểm"` trong khi văn bản CTUT dùng `"cảnh báo học tập"` (`dev-seed-27`), `"phúc khảo điểm thi"` (`dev-seed-48`), hoặc hỏi học bổng ngoài trường nhưng chưa nhắc tên quỹ `"Tiếp sức tài năng An Giang"` (`dev-seed-44`).
  2. **Nhiễu từ các báo cáo dài và điều khoản lân cận:** `10` báo cáo tự đánh giá `bctdgct` chiếm `79.1%` số chunk hiệu lực thường chứa nhiều cụm từ lặp lại về đào tạo/khảo thí, kéo thứ hạng xuống dưới top-5 ở các câu `dev-seed-20`, `dev-seed-27`, `dev-seed-48`; tương tự, các chunk khác trong cùng Nghị định `81` hoặc Quy chế CTSV lấn át chunk đích ở `dev-seed-09`, `dev-seed-32`, `dev-seed-33`.
  3. **Tràn ngưỡng `512` subword:** ở cấu hình `max_tokens=500` từ khoảng trắng, `56.25%` chunk mẫu vượt quá cửa sổ `512` token của mô hình E5 nên phần cuối chunk bị cắt lúc embed. Các phát hiện này là đầu vào trực tiếp cho bước kết hợp **BM25 + RRF + Reranker + ablation `max_tokens ∈ {300, 500, 800}`** tại Task 9.
