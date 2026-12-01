# Dữ liệu dự án (`data/`)

## 1. Chính sách lưu trữ Git
Thư mục `data/raw/`, `data/processed/`, `data/index/` và `data/feedback.jsonl` được đưa vào `.gitignore` và **không commit** lên GitHub để tránh phình repo và giữ sạch bản quyền phát hành lại nguyên bản tài liệu.

Chỉ commit:
- `data/README.md` (tài liệu này)
- `data/manifest.csv` (bảng siêu dữ liệu kèm `source_url` công khai để bất kỳ ai cũng có thể tải lại kho tài liệu gốc)

## 2. Cấu trúc cột của `data/manifest.csv`
File CSV mã hóa `UTF-8` (hỗ trợ `UTF-8 BOM`), gồm 7 cột bắt buộc và 2 cột tùy chọn:

| Cột | Bắt buộc | Kiểu / Định dạng | Ý nghĩa |
|---|---|---|---|
| `doc_id` | Có | Chuỗi duy nhất | Mã định danh ngắn của tài liệu (ví dụ `qd-dao-tao-2024`) |
| `title` | Có | Chuỗi | Tên đầy đủ của văn bản / trang thông báo |
| `doc_type` | Có | Chuỗi | Nhóm tài liệu (`quy_che_dao_tao`, `hoc_phi`, `thu_tuc_hoc_vu`, `ctdt`, `hoc_bong`, …) |
| `source_url` | Có | URL công khai | Đường dẫn tải/xem tài liệu chính thức của CTUT |
| `issued_date` | Có (rỗng nếu chưa rõ) | `YYYY-MM-DD` hoặc rỗng | Ngày ban hành; bắt buộc có giá trị nếu `effective=true` |
| `effective` | Có | `true` / `false` | Văn bản hiện còn hiệu lực hay đã hết hiệu lực |
| `path` | Có | Đường dẫn tương đối | Đường dẫn file cục bộ trong `data/raw/...` |
| `cohort_from` | Tùy chọn | Số nguyên (năm) | Khóa tuyển sinh bắt đầu áp dụng (bỏ trống nếu áp dụng chung) |
| `cohort_to` | Tùy chọn | Số nguyên (năm) | Khóa tuyển sinh kết thúc áp dụng (bỏ trống nếu chưa giới hạn) |

## 3. Tái tạo kho tài liệu & chỉ mục
1. Đọc `source_url` từ `data/manifest.csv`, tải tài liệu công khai của CTUT đặt đúng vào `path` trong `data/raw/`.
2. Chạy `scripts/validate_manifest.py` (sẽ xây ở Task 2) để kiểm tra đủ file, đủ nhóm bắt buộc (`quy_che_dao_tao`, `hoc_phi`, `thu_tuc_hoc_vu`, `ctdt`) và tính hợp lệ của ngày/khóa. Ghi nhận rõ nếu nhóm `hoc_bong` chưa có văn bản công khai để đánh dấu `"chưa có trong tài liệu"`.
3. Chạy pipeline parse/chunk/build index (Sprint 2) để tạo lại `data/processed/` và `data/index/`.
