# Thiết kế: Giao diện chat kiểu Claude cho Trợ lý CTUT (Phương án B)

- **Ngày:** 2026-12-08 · **Trạng thái:** Đã chốt với người dùng · **Thay thế:** giao diện `2026-12-07-frontend-redesign-design.md` (Phương án A)
- **Phạm vi:** chỉ `web/` (Next.js 15 + React 19 + CSS thuần). Không đổi API FastAPI hay `web/src/lib/api.ts`.

## 1. Vấn đề

Giao diện Phương án A dày đặc khung viền: dải disclaimer tối kín đầu trang (người dùng nhận xét "lạc quẻ, trông AI slop"), hộp cảnh báo vàng chiếm chỗ, bong bóng trả lời có viền và nhãn, thanh toolbar riêng, composer dạng form có nhãn. Kết quả là cảm giác "biểu mẫu hành chính", không giống trải nghiệm trò chuyện với AI hiện đại.

## 2. Mục tiêu

Trải nghiệm giống Claude: nội dung là trung tâm, ít khung, một cột đọc ở giữa, composer bo tròn nổi, sidebar có "Cuộc trò chuyện mới" và "Gần đây", có chế độ sáng/tối. Vẫn giữ nhận diện CTUT (logo linh vật, màu xanh CTUT) và cảm giác tin cậy (trích dẫn, thông báo pháp lý).

## 3. Quyết định đã chốt với người dùng

| # | Quyết định |
|---|---|
| D1 | Giao diện **sáng + tối**: mặc định theo hệ điều hành; nút chuyển ở sidebar xoay vòng `Theo hệ thống → Sáng → Tối`; lưu lựa chọn trong `localStorage` (`ctut.theme`). |
| D2 | **"Gần đây"** trong sidebar, chỉ lưu trong `sessionStorage` (`ctut.conversations.v1`), đóng tab là mất. Tối đa 20 hội thoại. Không bao giờ lưu câu hỏi vào `localStorage`. |
| D3 | Màu nhấn **xanh CTUT** (`#0052a3` nền sáng; `#7fb2f0` nền tối), nền trung tính ấm kiểu Claude. |

## 4. Bố cục

### 4.1 Khung ứng dụng
- `app-shell` = `100dvh`, 2 cột: **sidebar** (264px; thu gọn 60px) + **workspace** (cột linh hoạt). Chỉ vùng nội dung cuộn, trang không cuộn.
- **Desktop ≥1100px:** khi mở nguồn trích dẫn, panel nguồn chia đôi màn hình bên phải (như "artifact panel" của Claude): rộng 356px ở 1100–1279px (giữ cột chat ≥480px) và 420px ở ≥1280px.
- **768–1099px:** sidebar vẫn hiện (thu gọn được); nguồn trích dẫn mở dạng modal.
- **<768px:** sidebar ẩn ngoài màn hình, mở bằng nút "Mở menu" trên thanh đầu 52px; mở thì có lớp nền mờ, phần còn lại `inert`; `Esc`/bấm nền/chọn mục thì đóng và trả focus về "Mở menu". Nguồn trích dẫn mở dạng bottom sheet.

### 4.2 Sidebar (trên xuống)
1. Logo `ctut-logo.png` 32px (`.brand-crest img`) + `h1` "Trợ lý CTUT" (serif 18px) + phụ đề 12px "Quy chế · Học vụ · Học bổng" + nút "Thu gọn thanh bên"/"Mở rộng thanh bên" (desktop) hoặc "Đóng menu" (mobile).
2. Nút **"Cuộc trò chuyện mới"** có vòng tròn dấu cộng màu nhấn.
3. Hai mục chuyển chế độ (giữ `role="tab"`): "Hỏi đáp quy chế", "Tính GPA & Học bổng".
4. **Gần đây** (`h2` nhỏ) + ghi chú "Chỉ lưu trong tab này" + danh sách tiêu đề (1 dòng, có dấu "…"), mục đang mở có `aria-current="page"`, nút xóa từng mục. Danh sách rỗng hiện "Chưa có cuộc trò chuyện nào trong phiên này."
5. Chân sidebar: nút "Giao diện: …" + dòng "76 văn bản công khai hiệu lực".
- Khi thu gọn: chỉ còn biểu tượng; ẩn "Gần đây"; tên các nút vẫn còn cho trình đọc màn hình và có `title`.

### 4.3 Khung chat
- **Trạng thái trống:** lời chào serif 34px (26px mobile) "Chào bạn, hôm nay cần tra cứu gì?" kèm logo 36px bên trái; composer nằm ngay dưới, cả cụm căn giữa theo chiều dọc; dưới composer là 4 **chip gợi ý** (Quy chế đào tạo, Học phí & Miễn giảm, Học bổng KKHT, Thủ tục học vụ). Bấm chip sẽ điền câu hỏi vào composer và focus, **không gửi**.
- **Có hội thoại:** thanh đầu 52px hiện tiêu đề hội thoại; danh sách tin nhắn cuộn trong cột 760px; composer neo đáy.
- **Tin nhắn người dùng:** bong bóng xám ấm căn phải, bo 18px, tối đa 85% bề rộng.
- **Câu trả lời:** văn bản trơn, không bong bóng, không nhãn hiển thị (nhãn "Sinh viên"/"Trợ lý CTUT" chỉ còn `sr-only`). Giữ Markdown, nút trích dẫn `[n]` và danh sách nguồn dạng chip gọn 1 dòng. Khi đang chờ token đầu: 3 chấm nhịp thở kèm chữ "Đang tìm tài liệu và tạo câu trả lời...".
- **Hàng hành động dưới câu trả lời** (icon 32px; 44px trên mobile): "Sao chép câu trả lời", "Hữu ích", "Chưa chính xác". Bấm 1 ngón cái thì mở **panel phản hồi** gồm ô đồng ý (mặc định tắt), "Góp ý thêm (tùy chọn)", nút "Gửi phản hồi" và "Hủy".
- **Composer:** thẻ bo 20px, textarea tự giãn (24–200px), nhãn "Câu hỏi của bạn" chỉ còn `sr-only`. Hàng dưới gồm chọn khóa dạng pill bên trái (nhãn `sr-only` "Chọn khóa") và nút tròn gửi bên phải ("Gửi câu hỏi", mũi tên lên). Khi đang trả lời, nút chuyển thành "Dừng trả lời" (ô vuông). Bộ đếm ký tự chỉ hiện khi ≥800/1000.
- **Dừng trả lời:** nếu đã có token thì giữ phần đã nhận, gắn ghi chú "Đã dừng tạo câu trả lời."; nếu chưa có token thì gỡ cặp tin nhắn và trả câu hỏi về composer. Cả hai trường hợp không hiện banner lỗi.

### 4.4 Thông báo pháp lý và riêng tư (giải quyết nhận xét "lạc quẻ")
- Câu disclaimer toàn cục giữ nguyên chữ, chuyển thành **dòng chú thích 12px màu nhạt căn giữa dưới đáy workspace** (`role="note"`), như dòng "Claude can make mistakes" của Claude. Chỉ có đúng 1 bản trong DOM, luôn hiển thị ở cả 2 chế độ.
- Thông báo dịch vụ AI bên thứ ba thành **thẻ thông tin viền mảnh gắn trên composer**, có icon (i), nút "Ẩn thông báo" và nút-liên-kết "Tính GPA & Học bổng" để chuyển chế độ. Thẻ hiện mặc định mỗi lần tải trang; trạng thái ẩn chỉ giữ trong bộ nhớ.
- Thông báo riêng tư của biểu mẫu GPA giữ nguyên chữ và vị trí.

### 4.5 Tính GPA & Học bổng
Giữ nguyên logic, nhãn và cấu trúc `CalcForm`. Chỉ đổi giao diện sang token mới (hỗ trợ tối), đặt trong cột tối đa 1040px, bỏ mọi mã màu cứng.

## 5. Hệ thống thị giác

### 5.1 Token màu (`tokens.css`, chỉ file này được chứa mã màu)

| Token | Sáng | Tối |
|---|---|---|
| `--color-bg` | `#faf9f5` | `#262624` |
| `--color-sidebar` | `#f3f1ea` | `#1f1e1d` |
| `--color-surface` | `#ffffff` | `#30302e` |
| `--color-surface-alt` | `#f0eee6` | `#2b2b29` |
| `--color-surface-hover` | `#e9e6dc` | `#3a3a37` |
| `--color-user-bubble` | `#f0eee6` | `#3a3a37` |
| `--color-ink` | `#1f1e1c` | `#f2f0e8` |
| `--color-muted` | `#5f5c55` | `#a8a59c` |
| `--color-border` | `#e3dfd4` | `#3d3d3a` |
| `--color-border-strong` | `#c9c3b4` | `#55554f` |
| `--color-primary` | `#0052a3` | `#7fb2f0` |
| `--color-primary-hover` | `#003e7d` | `#a3c8f5` |
| `--color-primary-soft` | `#e8f0fa` | `#1f3350` |
| `--color-primary-border` | `#a9c8ee` | `#3d5f8c` |
| `--color-on-primary` | `#ffffff` | `#0b1f3a` |
| `--color-accent-ink` | `#8a4b06` | `#f0b35a` |
| `--color-accent-soft` | `#fef3c7` | `#3a2f17` |
| `--color-pass` / `-bg` / `-border` | `#166534` / `#f0fdf4` / `#86efac` | `#6fd08c` / `#17301f` / `#2f6b43` |
| `--color-danger` / `-bg` / `-border` | `#991b1b` / `#fef2f2` / `#fca5a5` | `#ff9b9b` / `#3a1f1f` / `#7a3434` |
| `--color-info-bg` / `-border` | `#eff6ff` / `#93c5fd` | `#1d2b3d` / `#36557a` |
| `--color-warn-bg` / `-border` | `#fef3c7` / `#e5c16c` | `#3a2f17` / `#7a5f22` |
| `--color-ring` | `#0052a3` | `#7fb2f0` |
| `--color-selection` | `#dbeafe` | `#1f3350` |
| `--color-backdrop` | `rgba(31, 30, 28, 0.45)` | `rgba(0, 0, 0, 0.6)` |
| `--shadow-composer` | `0 1px 2px rgba(31,30,28,0.04), 0 6px 24px rgba(31,30,28,0.06)` | `none` |
| `--shadow-modal` | `0 20px 45px rgba(31, 30, 28, 0.18)` | `0 20px 45px rgba(0, 0, 0, 0.5)` |

Cơ chế: `:root` = sáng; `:root[data-theme="dark"]` = tối; `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { …tối… } }`. Có `color-scheme: light` hoặc `dark` tương ứng.

**Yêu cầu tương phản (WCAG AA ≥4.5:1) ở cả 2 theme:** ink/bg, ink/surface, muted/bg, muted/surface, muted/sidebar, primary/surface, on-primary/primary, danger/danger-bg, pass/pass-bg, accent-ink/accent-soft.

### 5.2 Chữ
Giữ 3 font hiện có. `Newsreader` dùng cho lời chào, `h1` sidebar và heading Markdown. `Be Vietnam Pro` dùng cho UI và nội dung trả lời (16px/1.7). `JetBrains Mono` dùng cho mã tài liệu và code. Thang cỡ chữ: 12 / 13 / 14 / 16 / 18 / 26 / 34.

### 5.3 Chuyển động
150ms `cubic-bezier(0.16,1,0.3,1)` cho hover/hiện tin nhắn; 200ms cho thu gọn sidebar và trượt menu mobile; 240ms cho panel nguồn. `prefers-reduced-motion: reduce` sẽ tắt toàn bộ transition/animation.

### 5.4 Tương tác
Focus ring 2px `--color-ring`, offset 2px, chỉ khi `:focus-visible`. Hover chỉ áp dụng trong `@media (hover: hover) and (pointer: fine)`. Vùng chạm ≥44px khi viewport <768px.

## 6. Dữ liệu phía trình duyệt

- `localStorage`: `ctut.theme` ∈ {`light`,`dark`} (không có khóa = theo hệ thống); `ctut.sidebar` = `collapsed` hoặc không có khóa.
- `sessionStorage`: `ctut.conversations.v1` = mảng `StoredConversation { id, title, sessionId, messages, updatedAt }`, tối đa 20, mới nhất đứng đầu. Không lưu tin nhắn đang stream.
- Đọc/ghi storage luôn bọc `try/catch` (chế độ riêng tư, vượt hạn mức, JSON hỏng). Lỗi thì ứng dụng vẫn chạy, chỉ mất lịch sử.
- Script khởi tạo nhỏ, nội dung hằng số, trong `<head>` đặt `data-theme`/`data-sidebar` trước khi vẽ để không nháy màu.

## 7. Ngoài phạm vi
Đổi tên/đổi hợp đồng API; lưu lịch sử phía máy chủ; đính kèm tệp; markdown code block nhiều dòng; i18n; tìm kiếm trong lịch sử; đổi tên hội thoại.

## 8. Tiêu chí hoàn thành
- Toàn bộ Playwright và `node --test` đều pass; `tsc` và `npm run build` sạch.
- Ảnh chụp mới gồm sáng/tối/mobile/calc, đã được kiểm tra bằng mắt.
- Không còn mã màu ngoài `tokens.css`.
- Kiểm toán độc lập đạt APPROVE 0/0/0.
