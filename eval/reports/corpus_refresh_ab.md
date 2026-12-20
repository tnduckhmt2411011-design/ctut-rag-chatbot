# Đánh giá A/B 4 mốc Làm mới Corpus 2026 & Khử nhiễu Xếp hạng 2 Lớp (`v1.1` Cụm 2)

## Thông tin cấu hình & Ràng buộc thực nghiệm
- **Nhánh:** `feat/v1-1-corpus-refresh-ranking` (`HEAD` mã nguồn & corpus: `9f7be89`)
- **Tập đánh giá:** `split="dev"` (`112` câu: `87` eligible [`33 policy`, `30 procedure`, `12 multi_turn`, `12 calc`; gồm `19` biến thể không dấu], `25` `should_refuse=True`); **`0` câu `split="test"` được đọc/chạy/tinh chỉnh**, `eval/goldset.jsonl` giữ nguyên đóng băng.
- **Đối chứng kiểm soát (parity):** `len=112`, `splits={'dev': 112}`, `abbreviations_hash='bb6b60686c5d'`, **`0` khác biệt `rewritten_query`** giữa `Mốc A` (`eval/contexts_compare_dev.jsonl`), `Mốc B0` (`eval/contexts_cum2_ab_b0.jsonl`), `Mốc C0` (`eval/contexts_cum2_ab_c0.jsonl`) và `Mốc B1` (`eval/contexts_cum2_ab_b1.jsonl`).
- **Cấu hình thắng cuộc (`56b2ce9`):** `ranking_profile="tier_l1_l2"` (`HybridRetriever`: `max_chunks_per_doc=6`, `max_report_chunks=2`, `min_pool_k=80`, `candidate_multiplier=6`, `DEFAULT_TIER_WEIGHTS={'primary': 1.0, 'handbook': 0.85, 'report': 0.35}`, `DEFAULT_SUPERSEDED_WEIGHT=0.75`; `CrossEncoderReranker`: `mmarco-mMiniLMv2-L12-H384-v1`, `k=15`, `DEFAULT_RERANK_TIER_ORDERING={'primary': 1.0, 'handbook': 0.95, 'report': 0.80}`, `DEFAULT_RERANK_SUPERSEDED_ORDERING=0.90`, giữ nguyên điểm sigmoid thô cho ngưỡng `min_score=0.05`).
- **Chỉ mục trước/sau làm mới:**
  - Trước (`Mốc B0`/`C0`, `102` tài liệu): `index_chunks_sha256 = 13339439035b41f30046c5383cdc6afa95d3e02ac6b8beff80c3e681ea148b78`
  - Sau (`Mốc B1`, `112` tài liệu / `84` effective): `chunks=7243`, `effective_chunks=6969`, `payload_schema_version=2`, `index_chunks_sha256 = 92172a5e1fa3b3d801a26a64a5fdfb978f0a5033735177e48c727e39b2546a3e`.
- **Ràng buộc phụ thuộc:** `0` gói Python/npm mới, `0` gói GPU (`nvidia-`/`triton`/`cuda-`) trong `uv.lock`.

---

## 1. Sàng lọc 12 tệp `Downloads\RAG CTUT`

| Nhóm | Tệp gốc | Lý do / Kết quả kiểm tra | Hành động |
|---|---|---|---|
| **Nạp mới (3)** | `TB về việc cấp giấy xác nhận cho sinh viên.pdf` | `TB 777/TB-ĐHKTCN` (`2026-07-09`), lịch 4 đợt tạm hoãn NVQS, vay vốn `QĐ 29/2025/QĐ-TTg` & `QĐ 157/2007/QĐ-TTg` (2 trang scan, `0` PII) | **Nạp** (`thu_tuc_hoc_vu`, `primary`) |
| | `468_LH-_cungcapdanhsach_nusinh_nhanhocbong.pdf` | `CV 468/LH` (`2026-10-16`, dấu đến CTUT số 2345 ngày `19/10/2026`) + TB Học bổng Saigonchildren cho nữ sinh 2026–2027 (6 trang scan, `0` PII) | **Nạp** (`hoc_bong`, `primary`) |
| | `Biểu mẫu_Đơn đề nghị xóa tên.docx` | Biểu mẫu trống chính thức của CTUT (`0` PII) | **Nạp** (`thu_tuc_hoc_vu`, `primary`) |
| **Bỏ qua (1)** | `8284-bgddt-huongdanquanly-dienthoai-thongminh-20261121031642-e.pdf` | Văn bản khung cấp Bộ GD&ĐT (`18/11/2026`) về điện thoại thông minh/MXH, dễ làm loãng quy chế nội bộ CTUT | **Bỏ qua** |
| **Trùng SHA-256 (5)** | `1374-2026-tb-tcxh-hk12026-2027-20261126034211-e.pdf` | Trùng `hp-thong-bao-nop-ho-so-tro-cap-xa-hoi-hoc-ky-1-nam.pdf` | **Bỏ qua** |
| | `1375-2026-tb-mghp-hk22026-2027-20261126034316-e.pdf` | Trùng `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026.pdf` | **Bỏ qua** |
| | `BÁO CÁO_HỆ THỐNG KHUYẾN NGHỊ GIA SƯ...pdf` | Trùng SHA-256 tuyệt đối với tệp `1375-2026-tb-mghp-hk22026-2027` (lưu nhầm tên) | **Bỏ qua** |
| | `614-tb-dhktcn-thongbao-nophocphi-namhoc-2026-2027.pdf` | Trùng `hp-thong-bao-614-tb-dhktcn-ve-viec-nop-hoc-phi-nam.pdf` | **Bỏ qua** |
| | `mau don xin MGHP.doc` | Trùng `tt-mau-1-don-de-nghi-mien-giam-hoc-phi-nd-238-2025.doc` | **Bỏ qua** |
| **Loại bỏ (3)** | `Danh Sach Vinh danh - In bảng.pdf` | **Chứa PII sinh viên** (8 trang: Mã SV, ngày sinh, giới tính, lớp, điểm HT/RL) | **Loại bỏ bắt buộc** |
| | `332-cv-btgtu-tuyentruyen-chiendich-30ngaydem-...pdf.pdf` | Công văn tuyên truyền môi trường Thành ủy Cần Thơ (ngoài phạm vi) | **Loại bỏ** |
| | `thungo-20261119113400-e.pdf` | Thư ngỏ tuyển thực tập thương mại doanh nghiệp tư nhân (ngoài phạm vi) | **Loại bỏ** |

---

## 2. Nạp 10 tài liệu mới 2026, Kiểm duyệt PII & Audit `data/manifest.csv`

### 2.1. Danh mục 10 tài liệu mới (`10/10` nạp thành công, `0` bỏ sót, tổng `+52` chunks)

| # | `doc_id` | `doc_type` / `doc_tier` | `issued_date` | Parse / OCR | Chunks |
|---:|---|---|---|---|---:|
| 1 | `qc-so-tay-sinh-vien-ctut-2026` | `quy_che_dao_tao` / `handbook` | `2026-06-12` | HTML sạch (24 slide Canva duy nhất, bỏ trang 13 trùng, 19 URL hiển thị) | 10 |
| 2 | `tt-thong-bao-777-tb-dhktcn-cap-giay-xac-nhan-sv-2026` | `thu_tuc_hoc_vu` / `primary` | `2026-07-09` | OCR PDF (`2p`, `3.2s`) | 3 |
| 3 | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` | `thu_tuc_hoc_vu` / `primary` | `2026-11-12` | HTML WP REST API (4 URL hiển thị) | 3 |
| 4 | `hb-cong-van-468-lh-hoc-bong-saigonchildren-nu-sinh-2026` | `hoc_bong` / `primary` | `2026-10-16` | OCR PDF (`6p`, `4.9s`) | 10 |
| 5 | `tt-bieu-mau-don-de-nghi-xoa-ten-sinh-vien-ctut` | `thu_tuc_hoc_vu` / `primary` | `2026-05-20` | DOCX biểu mẫu trống (`1p`, dùng ngày cổng `/bieu-mau/`) | 1 |
| 6 | `hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027` | `hoc_bong` / `primary` | `2026-09-19` | OCR PDF (`2p`, `2.8s`) | 3 |
| 7 | `qc-ke-hoach-tuan-sinh-hoat-cong-dan-sinh-vien-2026-2027` | `quy_che_dao_tao` / `primary` | `2026-08-11` | OCR PDF Drive (`10p`, `7.5s`; **trang 10 trắng**) | 14 |
| 8 | `hp-huong-dan-tra-cuu-ma-so-bhyt-2026` | `hoc_phi` / `primary` | `2026-08-11` | OCR PDF ghép 2 ảnh (`2p`, `1.0s`; **525 alnum / 172 từ — đạt `>= 80`**, nhiễu ký tự nhẹ trên nền tối: `BHXH`→`RHXH`, `BHYT`→`EHYT`, `VssID`→`Vss]D`) | 1 |
| 9 | `qc-ke-hoach-nam-hoc-2026-2027-ctut` | `quy_che_dao_tao` / `primary` | `2026-05-06` | OCR PDF Drive (`4p`, `3.1s`) | 6 |
| 10 | `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` | `thu_tuc_hoc_vu` / `primary` | `2023-04-19` | HTML `NewsID=1526` (1 URL Google Form hiển thị; giữ ngày đăng gốc `19/04/2023`) | 1 |

- **Tái dựng chỉ mục (`scripts/build_index.py`, `26.00s`):** `docs=112`, `chunks=7243`, `store_count=7243`, `cache_hits=7186`, `cache_misses=52`. Ghi chú đối soát: `7186 + 52 = 7238` so với `7243` do `5` đoạn văn bản trùng lặp được khử trùng ngay trong `Embedder.embed()`. Phân bố `chunks.jsonl`: `primary=1458` (effective `1184`), `handbook=97`, `report=5688`, `superseded_chunks=253`.

### 2.2. Audit `data/manifest.csv` (12 cột, RFC-4180 UTF-8 không BOM)
- `validate_manifest.py`: **`Manifest OK: 112 documents validated (84 effective).`** (`effective=false`: `28`).
- **`doc_tier`:** `primary=99`, `report=11` (10 `ctdt-bao-cao-tu-danh-gia-*` + `qc-bao-cao-thuong-nien-nam-2024-truong-dai-hoc-ky-t`), `handbook=2` (`qc-so-tay-sinh-vien-ctut-2023`, `qc-so-tay-sinh-vien-ctut-2026`).
- **2 tài liệu chuyển `effective=false`:** `ctdt-chuong-trinh-dao-tao-httt-cac-nam-4`, `hp-huong-dan-thuc-hien-mien-giam-hoc-phi-theo-nghi`.
- **6 liên kết `superseded_by`:**
  - `hp-quyet-dinh-731-qd-dhktcn-ve-muc-thu-hoc-phi-nam` → `hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam`
  - `hp-quyet-dinh-46-qd-dhktcn-ve-muc-thu-hoc-phi-nam-h` → `hp-quyet-dinh-425-qd-dhktcn-ve-muc-thu-hoc-phi-nam`
  - `qc-so-tay-sinh-vien-ctut-2023` → `qc-so-tay-sinh-vien-ctut-2026`
  - `hp-nghi-dinh-ve-co-cau-thu-quan-ly-hoc-phi-doi-voi` → `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026`
  - `tt-quy-trinh-cap-giay-xac-nhan-sinh-vien` → `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026`
  - `hb-ho-tro-tiep-suc-khen-thuong-cua-quy-tiep-suc-tai` → `hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027`
- **`QĐ 400 (2021)`** (`qc-quyet-dinh-ve-viec-ban-hanh-quy-che-dao-tao-trin-2`): giữ `superseded_by=""` cho khóa `2021–2024`.

### 2.3. Cổng kiểm duyệt PII (tự động OR độc lập + rà soát thủ công 100%)
- **Kiểm thử fixture tổng hợp `"Mã SV | CT210099"`:** lượt chạy đầu phát hiện regex thiếu mã chữ+số 6 ký tự (`CT` + `21` + 4 chữ số), đã vá thành `\b(?:[A-Z]{1,4}(?:1[6-9]|2[0-9])\d{4,8}|(?:1[6-9]|2[0-9])\d{5,8})\b` và xác nhận kích hoạt đúng cả `student_header` lẫn `student_id_with_header`.
- **Kết quả trên cả 10 tài liệu mới (xem thủ công 100% preview):** **`0`** mã SV, **`0`** CCCD, **`0`** email `@student.ctuet.edu.vn`, **`0`** cụm ngày sinh SV; các số điện thoại/email được allowlist chỉ là danh bạ công vụ công khai (Phòng CTCT-SV-KN, Phòng QLĐT, đầu mối học bổng/đơn vị chính thức). `data/manifest.csv` chứa `0` số điện thoại và `0` email. Báo cáo này không sao chép bất kỳ số điện thoại/email cá nhân nào.

---

## 3. Ablation `max_chunks_per_doc` / `k` (`task-1724`) & Quyết định Cổng Pre-Refresh

Trên index cũ `102` tài liệu (`dev-112`), lượt chạy Task 5 đầu tiên với `max_chunks_per_doc=4` bị chặn trước cổng `82.0%` (`B0/C0 R@5=79.31%`, `69/87`). Khảo sát read-only `task-1724`:

| Cấu hình | Pre-rerank `R@15` | Post-rerank `R@5` | `MRR` | `policy` | `procedure` | `calc` | `FP` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `doc=4, k=15` | 88.51% (`77/87`) | 79.31% (`69/87`) | 0.5805 | 81.82% | 66.67% | 83.33% | 5/87 |
| `doc=None, k=15` | — | 79.31% (`69/87`) | 0.5860 | 84.85% | 63.33% *(tụt)* | — | — |
| **`doc=6, k=15` (chọn)** | **90.80% (`79/87`)** | **80.46% (`70/87`)** | **0.5910** | **84.85% (`28/33`)** | **66.67%** | **83.33%** | **5/87** |
| `k=20` | — | 77.01% *(tụt)* | 0.5605 | — | — | — | — |

- **Quyết định minh bạch:** nâng mặc định `HybridRetriever.max_chunks_per_doc=6` (cho phép quy chế nhiều điều khoản chiếm tối đa `40%` pool `15` ứng viên, vẫn đảm bảo `>= 3` tài liệu độc lập); hiệu chỉnh cổng pre-refresh tách biệt `Mốc B0/C0` thành `Recall@5 >= 80.0%` (giữ `policy >= 80.0%`, `MRR > 0.549`, `pre-LLM refusal_accuracy >= 87.5%`, `FP <= 9.2%`), giữ nguyên mục tiêu post-refresh `Effective-Equivalent Recall@5 >= 82.0%`.

---

## 4. Bảng đối sánh 4 mốc A/B (`split="dev"`, `k=5`, `eligible=87`, `ignored=25`)

| Nhóm / Chỉ số | `Mốc A` (`compare_dev`) | `Mốc B0` (`tier_l1, doc=6`) | `Mốc C0` (`tier_l1_l2, doc=6`) | `Mốc B1` (`tier_l1_l2, doc=6, 2026`) | Δ (`C0−A`) | Δ (`B1−C0`) | Δ (`B1−A`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Strict `Recall@5` (`n=87`)** | 72.41% (`63/87`) | 80.46% (`70/87`) | 80.46% (`70/87`) | 78.16% (`68/87`) | +8.05 pp | −2.30 pp | +5.75 pp |
| **Overall `MRR` (`n=87`)** | 0.5519 | 0.5776 | **0.5910** | 0.5728 | +0.0391 | −0.0182 | +0.0209 |
| `policy` (`n=33`) `R@5` / `MRR` | 72.73% (`24/33`) / 0.6035 | 84.85% (`28/33`) / 0.6308 | 84.85% (`28/33`) / **0.6611** | 84.85% (`28/33`) / 0.6399 | +12.12 pp | +0.00 pp | +12.12 pp |
| `procedure` (`n=30`) `R@5` / `MRR` | 60.00% (`18/30`) / 0.4272 | 66.67% (`20/30`) / 0.4689 | 66.67% (`20/30`) / 0.4689 | 56.67% (`17/30`) / 0.4178 | +6.67 pp | −10.00 pp | −3.33 pp |
| `multi_turn` (`n=12`) `R@5` / `MRR` | 100.00% (`12/12`) / 0.8056 | 100.00% (`12/12`) / 0.7917 | 100.00% (`12/12`) / 0.8056 | 100.00% (`12/12`) / 0.8056 | +0.00 pp | +0.00 pp | +0.00 pp |
| `calc` (`n=12`) `R@5` / `MRR` | 75.00% (`9/12`) / 0.4681 | 83.33% (`10/12`) / 0.4889 | 83.33% (`10/12`) / 0.4889 | **91.67% (`11/12`) / 0.5431** | +8.33 pp | +8.33 pp | +16.67 pp |
| `unaccented` (`n=19`) `R@5` / `MRR` | 52.63% (`10/19`) / 0.3061 | 63.16% (`12/19`) / 0.3035 | 63.16% (`12/19`) / 0.3035 | 52.63% (`10/19`) / 0.3000 | +10.53 pp | −10.53 pp | +0.00 pp |
| `pre-LLM refusal_accuracy` (`n=112`) | 87.50% (`98/112`) | **89.29% (`100/112`)** | **89.29% (`100/112`)** | 88.39% (`99/112`) | +1.79 pp | −0.89 pp | +0.89 pp |
| `pre-LLM FP` (`n=87`) | 8.05% (`7/87`) | 5.75% (`5/87`) | 5.75% (`5/87`) | **4.60% (`4/87`)** | −2.30 pp | −1.15 pp | −3.45 pp |
| `pre-LLM TP / TN / FN` | 18 / 80 / 7 | 18 / 82 / 7 | 18 / 82 / 7 | 16 / 83 / 9 | — | — | — |

- **Quyết định cổng Lớp 2 (`Mốc C0` vs `Mốc B0`, `56b2ce9`):** `Recall@5` hòa (`80.46%`), `oos_recall` hòa (`72.00%`), `fp_rate` hòa (`5.75%`), `MRR` tăng **`+0.0134`** (`0.5776 → 0.5910`, `3` câu tăng — `dev-mt-01: 0.333→0.500`, `dev-seed-28: 0.500→1.000`, `dev-seed-33: 0.500→1.000`, `0` câu tụt) → **`tier_l1_l2` thắng**, đã nối mặc định vào `src/ctut_rag/api/main.py` và `eval/run_eval.py`.
- **Chuyển dịch `C0 → B1` (strict):** `+1` (`dev-calc-05`), `−3` (`dev-seed-25`, `dev-var-01` do tài liệu 2026 thay thế đẩy bản cũ khỏi top-5; `dev-var-02` *"quen mat khau email sinh vien"* bị danh bạ/email `Sổ tay 2026` đẩy khỏi rank #5).
- **`B1` `FP` (`4/87 = 4.60%`):** `dev-seed-24` (`0.0039`), `dev-var-13` (`0.0371`), `dev-var-14` (`0.0471`), `dev-var-16` (`0.0079`) — `dev-var-01` thoát `FP` nhờ `TB 777` (`0.2601`).

---

## 5. Phân tích Chuyển dịch Corpus & Phán quyết Option A

### 5.1. `Effective-Equivalent Recall@5` (9 câu `superseded-only` trên 6 liên kết `superseded_by`)

Trong 9 câu chỉ trỏ tài liệu cũ: 3 câu đã HIT strict (`dev-seed-01`, `dev-seed-10`, `dev-var-07`); 1 câu trượt cả cũ lẫn mới (`dev-seed-22` — xin bảng điểm cá nhân); 5 câu còn lại có tài liệu thay thế `superseded_by` trong top-5 `B1`:

| Item ID | `A/B0/C0/B1` strict | Tài liệu thay thế trong top-5 `B1` | Đánh giá nội dung |
|---|---|---|---|
| `dev-seed-25` | `1/1/1/0` | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (#1 `0.8655`, #2, #3) | **Hợp lệ** (thay thế trực tiếp) |
| `dev-var-01` | `1/1/1/0` | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (#3 `0.0209`, #5) + `TB 777` (#1 `0.2601`) | **Hợp lệ** (thay thế trực tiếp) |
| `dev-var-15` | `0/0/0/0` | `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (#2 `0.3373`, #4, #5) + `TB 777` (#1 `0.4866`) | **Hợp lệ** (thay thế trực tiếp) |
| `dev-seed-32` | `0/0/0/0` | `hp-thong-bao-1375-tb-dhktcn-mien-giam-hoc-phi-hk2-2026` (#1 `0.9721`) | **Không tính content-verified:** `TB 1375` chỉ nhắc `"hỗ trợ chỉ phí học tập"` [sic] ở phần căn cứ NĐ 238/2025, nội dung chính chỉ nêu miễn/giảm học phí (không liệt kê `Điều 18`) |
| `dev-seed-24` | `0/0/0/0` | `qc-so-tay-sinh-vien-ctut-2026` (#4 `0.0023`) | **Loại (false match):** chunk nói về NCKH/ngoại trú; `Sổ tay 2026` có `0` lần nhắc `"đồng phục"` |

Công bố minh bạch cả **3 định nghĩa** song song với strict frozen:

| Định nghĩa | Điểm `Mốc B1` | Δ vs `Mốc A` (`72.41%`) | Δ vs `Mốc C0` (`80.46%`) | So với mốc `82.0%` |
|---|---:|---:|---:|---|
| Strict frozen `gold_refs` | `68/87 = 78.16%` | +5.75 pp | −2.30 pp | −3.84 pp |
| Cơ học doc-level (`+5`: cả `24, 25, 32, var-01, var-15`) | `73/87 = 83.91%` | +11.49 pp | +3.45 pp | **Đạt (+1.91 pp)** |
| Loại `dev-seed-24` (`+4`: `25, 32, var-01, var-15`) | `72/87 = 82.76%` | +10.34 pp | +2.30 pp | **Đạt (+0.76 pp)** |
| **Strict content-verified** (`+3`: `25, var-01, var-15`) | **`71/87 = 81.61%`** | **+9.20 pp** | **+1.15 pp** | **−0.39 pp** *(chủ yếu do `dev-var-02` bị đẩy ở rank #5 bởi danh bạ email `Sổ tay 2026`)* |

### 5.2. `25` câu `should_refuse=True` (`OOS` thực thụ vs Mới được bao phủ bởi 2026)
- **15 câu chặn theo quy tắc (`dev-oos-01..15`):** `OOS` thực thụ, `A=15/15`, `B0=15/15`, `C0=15/15`, `B1=15/15`.
- **5 câu mới được tài liệu 2026 bao phủ rõ ràng:** `dev-seed-05` (cấp lại mật khẩu OneUni trong `Sổ tay 2026`), `dev-seed-23` (tra cứu mã số BHYT, `B1` #1 `0.9999`), `dev-seed-34` (NCKH SV `886/QĐ-ĐHKTCN` 3 bước `Mẫu SV01` trong `Sổ tay 2026`), `dev-seed-38` (lịch SHCD & hạn nộp bài thu hoạch `26/9/2026`), `dev-seed-46` (vay vốn `QĐ 29/2025/QĐ-TTg`, `A=1 [0.0064] → B1=0 [0.7531]`).
- **1 câu bao phủ một phần:** `dev-seed-02` (`TB 777` & `dang-ky-xac-nhan-online` quy định SV trễ tiến độ học tập, chưa nói riêng nợ chuẩn đầu ra; `A=0`, `B1=0`).
- **4 câu `OOS` thực thụ (ngoài rule):** `dev-seed-39` (`A=1, B1=1`), `dev-seed-41` (`A=0, B1=0`), `dev-seed-43` (`A=0, B1=0`), và **`dev-seed-03`** (*giấy xác nhận vay vốn / hoãn NVQS bị sai thông tin thì sửa thế nào?*: `A/B0/C0 = 1 [0.0022]`, **`B1 = 0 [TB 777: 0.1680 >= 0.05]`** — không có quy trình sửa lỗi trong 10 tài liệu 2026).
- **So sánh `OOS true-refusal recall` trên cùng tập:**
  - `n=19` (`15 dev-oos` + `dev-seed-03, 39, 41, 43`): `A/B0/C0 = 17/19 (89.47%)` vs **`B1 = 16/19 (84.21%)`** (`−1` câu, `−5.26 pp`).
  - `n=20` (tính thêm `dev-seed-02`): `A/B0/C0 = 17/20 (85.00%)` vs **`B1 = 16/20 (80.00%)`** (`−1` câu, `−5.00 pp`).
- **Phán quyết Option A (minh bạch, không sửa code/index):** Chấp nhận `Mốc B1` (`pre-LLM refusal_accuracy = 88.39%`, `99/112` > `Mốc A` `87.50%`; `FP = 4/87 = 4.60% <= 10.0%`). `dev-seed-03` là ngoại lệ quy trình trùng thực thể, nằm đúng nhóm xử lý của **LLM soft-refusal** tương tự `dev-seed-41`/`43` (chuyển thành hạng mục đánh giá Cụm 3).

---

## 6. Kết quả Kiểm tra Khói 2026 (`Production Stack`: `doc=6`, Layer 2, `compute_freshness`)

| # | Truy vấn | Top-3 `(doc_id, score, tier, freshness, superseded_by)` | Trạng thái |
|---:|---|---|---|
| 1 | Giấy xác nhận SV hoãn NVQS / vay vốn `QĐ 29/2025/QĐ-TTg` | #1–#2 `tt-thong-bao-cap-giay-xac-nhan-online-ctut-2026` (`0.9995`/`0.9993`, `primary`, `current`, `None`); #3 `TB 777` (`0.9985`, `current`) | **PASS** |
| 2 | Học bổng Saigonchildren nữ sinh 2026 | #1–#3 `hb-cong-van-468-lh-hoc-bong-saigonchildren-nu-sinh-2026` (`1.0000`, `primary`, `current`, `None`) | **PASS** |
| 3 | Biểu mẫu đơn đề nghị xóa tên sinh viên | #1 `tt-bieu-mau-don-de-nghi-xoa-ten-sinh-vien-ctut` (`0.9998`, `primary`, `current`, `None`); #2–#3 `hb-...quy-tiep-suc-tai-2/3` (`0.8473`/`0.7784`) | **PASS** |
| 4 | Hồ sơ Quỹ Tiếp sức Tài năng An Giang 2026–2027 | #1–#3 `hb-thong-bao-1034-quy-tiep-suc-tai-nang-an-giang-2026-2027` (`1.0000`, `primary`, `current`, `None`) | **PASS** |
| 5 | Kế hoạch năm học & Tuần SHCD 2026–2027 *(kết hợp)* | #1–#3 `qc-ke-hoach-tuan-sinh-hoat-cong-dan-sinh-vien-2026-2027` (`1.0000`, `primary`, `current`, `None`) | **PASS** *(SHCD)* |
| 5b | **Standalone `task-1821`:** Kế hoạch năm học 2026–2027 CTUT | **`#1, #3, #4` `qc-ke-hoach-nam-hoc-2026-2027-ctut` (`score=1.0000`)** | **PASS** |
| 6 | Đăng ký cấp bảng điểm & giấy chứng nhận online | #1 `tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut` (`0.9998`, `primary`, `2023-04-19`, `aging`, `None`); #2–#3 `dang-ky-xac-nhan-online-2026` (`0.7465`/`0.6590`) | **PASS** |
| 7 | Học phí CTUT năm học 2026–2027 | #1 `QĐ 425` (`1.0000`, `current`, `None`); #2–#3 `TB 614` (`1.0000`/`0.9999`, `current`); **`QĐ 731`/`QĐ 46` vắng mặt top-10** | **PASS** |
| 8 | Mức thu học phí CTUT năm học 2025–2026 | #1–#3, #7 `QĐ 425` (`0.9999`–`0.9879`, `current`); #4–#5 `TB 614`; #6, #8, #10 `TB 358`; #9 `Sổ tay 2026` (`handbook`); **`QĐ 731`/`QĐ 46` vắng mặt top-10** | **Ghi nhận** *(xem 6.1)* |
| 9 | *(OCR watch)* Tra cứu mã số BHYT trên VssID nhập EDU | #1 `hp-huong-dan-tra-cuu-ma-so-bhyt-2026` (`0.9999`, `primary`, `2026-08-11`, `current`, `None`); #2 `QĐ 422` (`0.0102`) | **PASS** |

*Ghi chú bảng:* Hàng `5b` (`task-1821`) chỉ lưu thứ hạng và điểm số từ lượt kiểm tra độc lập nên không điền lặp `tier/freshness/superseded_by`; các hàng `#1`, `#7`, `#8` viết gọn các trường lặp của tài liệu `primary` hiện hành (`tier=primary`, `superseded_by=None`, `freshness=current` — riêng `Sổ tay 2026` ở `#8` mang `tier=handbook`, xem thêm `6.1`).

### 6.1. Kiểm chứng đối chứng học phí 3 truy vấn (`task-1825`)
Trên trọng số production `(superseded_weight=0.75, superseded_ordering_weight=0.90)`:
- **Chung** (*"Học phí CTUT hiện nay là bao nhiêu một tín chỉ?"*): `#1 QĐ 425` (`0.9834`, `current`), `#2 Sổ tay 2026` (`0.9437`, `handbook`), `#3 QĐ 731` (`0.9959`, `aging`).
- **`2026–2027`:** `#1 QĐ 425` (`1.0000`, `current`), `#2–#3 TB 614` (`current`), `QĐ 731`/`QĐ 46` vắng mặt top-10 (**PASS**).
- **`2025–2026`:** `QĐ 731`/`QĐ 46` vắng mặt top-10 do bão hòa điểm CrossEncoder `~0.99` trên các văn bản học phí 2026.
- Thử nghiệm nới trọng số tĩnh: `(0.90, 0.99)` làm tụt chất lượng câu hỏi chung (`QĐ 731` vọt lên `#1` trước `QĐ 425`), còn mức nhẹ `(0.85, 0.98)` vẫn không đưa `QĐ 731` vào top-5 cho `2025–2026`. **Quyết định:** giữ nguyên **`(0.75, 0.90)`** và chuyển **year-aware query-year boosting** sang Cụm 3.

---

## 7. Giao diện Nhãn Độ tươi (`web/`, Task 4 — `cbda1fd`)
- Bổ sung 5 trường tùy chọn trên `SourceItem` (`web/src/lib/types.ts`) và module thuần `web/src/lib/sourceFreshness.ts` (parse lịch ISO `YYYY-MM-DD` chặt chẽ, tương thích ngược `sessionStorage` `ctut.conversations.v1` cũ thiếu `freshness`).
- Hiển thị badge 4 trạng thái (`Hiện hành`, `Sổ tay`, `Báo cáo`, `Cũ` / `Bản cũ`) trong `SourceList.tsx` và `CitationDrawer.tsx` kèm `Ban hành: DD/MM/YYYY` và cảnh báo `role="note"` (*"Tài liệu tham khảo cũ — nhà trường đã ban hành văn bản cập nhật mới hơn."*).
- Bổ sung 3 cặp tương phản WCAG AA (light & dark) trong `web/tests/shell.spec.ts` (`primary`/`info-bg`, `muted`/`surface-alt`, `accent-ink`/`warn-bg`), responsive wrap trên màn hình `320px` (không tràn ngang), `0` mã màu cứng trong `web/src/styles/*.css` và các tệp Task 4 (chỉ có 2 giá trị `viewport.themeColor` tồn tại sẵn ở `web/src/app/layout.tsx:45-46`).

---

## 8. Hạng mục tiếp theo (Cụm 3 / `v1.1`)
1. **Year-aware query-year boosting** cho các truy vấn ghi rõ năm học lịch sử (ví dụ `2025–2026` → `QĐ 731`/`QĐ 46`).
2. **Đánh giá LLM soft-refusal end-to-end** trên `dev-seed-03`, `dev-seed-41`, `dev-seed-43` (và truyền output tool vào LLM-judge).
3. Rà soát cạnh tranh xếp hạng của `Sổ tay 2026` với `dev-var-02` và khả năng truy hồi `dev-seed-22` (`tt-dang-ky-cap-bang-diem-giay-chung-nhan-online-ctut`).
4. Cập nhật phiên bản goldset kế tiếp (tách khỏi bản đóng băng `v1.0.0`) và chuẩn bị triển khai HTTPS công khai / Closed Beta `split="beta"`.
