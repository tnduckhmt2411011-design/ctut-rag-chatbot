# Thiết kế: Tái thiết kế giao diện Web RAG CTUT (Phương án A — Academic Editorial & Blueprint Workspace)

Trạng thái: **Đã duyệt & vá lỗ hổng (v1.1 — sẵn sàng triển khai)**.
Mục "Quyết định của chủ dự án" là các lựa chọn đã chốt; mục "Quyết định đề xuất của tôi" ghi chi tiết kỹ thuật và hệ thống thiết kế đã rà soát kỹ trước khi triển khai.

---

## 1. Mục đích (Why)
Giao diện hiện tại hoàn thành ở Task 14 ([docs/screenshots/chat-desktop.png](../../screenshots/chat-desktop.png), [calc-desktop.png](../../screenshots/calc-desktop.png)) đang dùng bố cục 1 cột căn giữa `1024px`, khung chat cuộn cố định `55vh`, hiển thị văn bản thuần (`pre-wrap`) và chưa có bản sắc thị giác riêng cho sinh viên Trường Đại học Kỹ thuật - Công nghệ Cần Thơ (CTUT).

Mục tiêu của đợt tái thiết kế này là biến ứng dụng thành một **không gian làm việc học vụ chuẩn mực, phá cách khỏi mẫu chat SaaS 1 cột phổ thông**, đọc quy chế dài rõ ràng (có Markdown và trích dẫn nối trực tiếp tới đoạn gốc), tính GPA/học bổng nhanh trên bố cục 2 cột ghim kết quả, và tạo ấn tượng thị giác mạnh khi demo trực tiếp lẫn đưa ảnh vào `README.md`/portfolio.

---

## 2. Mục tiêu / Không mục tiêu / Phản mục tiêu

**Mục tiêu**
- Áp dụng tuần tự 3 bộ quy chuẩn thiết kế từ scratch: **`taste-skill` → `ui-ux-pro-max` → `impeccable`** để định hướng thẩm mỹ, hệ thống hóa token/component và siết độ hoàn thiện giao diện cuối.
- Phá bỏ khung 1 cột `55vh` bằng bố cục toàn màn hình `100dvh`: thanh điều hướng/ngữ cảnh bên trái + không gian hỏi đáp trung tâm + **Tủ đối chiếu nguồn** trượt mở bên phải trên desktop, và bố cục **Split Workbench 2 cột** (bên phải `sticky`) cho công cụ tính GPA/Học bổng.
- Render câu trả lời RAG bằng Markdown an toàn (bảng, danh sách, nhấn mạnh, code) và biến ký hiệu `[1]`, `[2]` hợp lệ thành nút bấm mở ngay đúng nguồn trong Tủ đối chiếu.
- Thay thế toàn bộ emoji giao diện (`👍`, `👎`) bằng bộ inline SVG icon đồng nhất nét và đạt chuẩn truy cập WCAG AA (`>= 4.5:1`).

**Không mục tiêu**
- Không thay đổi mã nguồn backend Python (`src/ctut_rag/**`), schema API hay hợp đồng dữ liệu (`/chat/stream`, `/feedback`, `/tools/gpa`, `/tools/scholarship`).
- Không cài thêm framework CSS hay thư viện UI nặng (không Tailwind CSS, không MUI/AntD/shadcn); giữ nguyên `Next.js 15 + React 19 + TypeScript + CSS thuần`.
- Không thêm tài khoản đăng nhập, lưu lịch sử vào database, bộ chuyển Dark Mode, hoặc chạm vào `eval/goldset.jsonl` (`split="test"`), Task 15–17.

**Phản mục tiêu (thất bại dù giao diện đẹp)**
- Giao diện mang tính "AI slop": nền tím/xanh loang, chữ gradient, lồng thẻ trong thẻ quá 2 tầng, vạch màu trang trí một bên viền (`side-stripe border`), hoặc biểu đồ/thước đo giả làm đẹp không phản ánh số liệu thật.
- Che khuất, rút gọn hoặc làm mất khả năng tìm thấy ngay lập tức của banner tham khảo, hai thông báo riêng tư (chat vs biểu mẫu), hoặc đổi trạng thái mặc định tắt của ô đồng ý góp ý.
- Dùng `dangerouslySetInnerHTML` gây rủi ro XSS khi render Markdown, hoặc dùng `Math.random()` trong initial `useState` gây lỗi hydration SSR.
- Tràn ngang trên thiết bị di động (`390×844`, `320px`) hoặc làm gãy bộ build `output: "standalone"`.

---

## 3. Quyết định của chủ dự án vs Quyết định đề xuất

### Quyết định của chủ dự án
1. Chọn **Phương án A ("CTUT Academic Editorial & Blueprint Workspace")**.
2. Áp dụng tuần tự 3 skill: **`taste-skill` → `ui-ux-pro-max` → `impeccable`** (kéo tạm từ 3 repo `github.com/Leonxlnx/taste-skill`, `github.com/nextlevelbuilder/ui-ux-pro-max-skill`, `github.com/pbakaus/impeccable` vào thư mục scratch ngoài repo, không commit vào Git).
3. Giữ nguyên stack **`Next.js 15 + React 19 + CSS thuần`**.
4. Thực hiện thiết kế lại giao diện trước khi bước vào Task 15.

### Quyết định đề xuất của tôi (đã chốt mặc định — có thể điều chỉnh trước khi lập kế hoạch)
1. **Giữ các điều khiển cốt lõi luôn nhìn thấy trên mobile (`< 768px`):** Không giấu 2 tab chức năng, `Chọn khóa` (`CohortSelect`) và `Cuộc trò chuyện mới` vào menu hamburger ẩn; giữ chúng hiển thị trực tiếp ở thanh đầu trang/thanh công cụ để sinh viên dùng một chạm và bảo toàn 100% đường dẫn kiểm thử Playwright hiện có.
2. **Dải tham khảo đặt cố định trên đầu vùng làm việc (Global Top Strip):** Đảm bảo thông báo `"Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường."` luôn hiển thị ở mọi tab và mọi kích thước màn hình.
3. **Render Markdown bằng parser TypeScript thuần tách riêng (`web/src/lib/markdown.ts` + `MarkdownContent.tsx`):** Chỉ hỗ trợ các khối an toàn cần cho quy chế CTUT (đoạn văn, heading H3/H4, đậm/nghiêng, inline code, danh sách gạch đầu dòng/đánh số, blockquote, bảng GFM, inline citation `[n]`) bằng React JSX thuần — không kéo thêm package npm mới, không dùng `dangerouslySetInnerHTML`. Tách logic parse thuần ra `web/src/lib/markdown.ts` (tự khép kín, không import tương đối không đuôi tới module `.ts` khác) để unit-test trực tiếp bằng `node --test`.
4. **Hoàn thiện danh sách `Loại học phần` trong `CalcForm`:** Bổ sung đủ 6 giá trị đã khai báo trong `types.ts` và `rules/grading.yaml` (`normal`, `gdtc`, `gdqp_an`, `condition`, `pass_only`, `exempt`) thay vì chỉ hiển thị 4 lựa chọn như Task 14.
5. **Màu hổ phách kỹ thuật tuân thủ WCAG AA:** Dùng `#924E06` (`--color-accent-ink`, đạt `5.81:1` trên nền giấy ấm và `6.34:1` trên nền thẻ sáng) cho toàn bộ chữ/nhãn màu hổ phách; giữ `#B86B11` chỉ cho đường kẻ/mốc trang trí không chứa chữ nhỏ (vì `#B86B11` trên trắng chỉ đạt `4.08:1`).
6. **Chính sách nâng/hạ lớp nguồn đối chiếu (`CitationDrawer`):** Khi đóng thì **unmount hoàn toàn (`return null`)** để luôn khớp `toBeHidden()`; khi mở chạy animation mở nhẹ (`@keyframes`). Desktop (`>= 1100px`) mở dạng cột trượt bên phải `360px` (`role="dialog"`, `aria-modal="false"`, không che đoạn chat, không trap Tab); Tablet/Mobile (`< 1100px`) tự chuyển sang modal dialog/sheet có lớp phủ (`aria-modal="true"`, trap `Tab`/`Shift+Tab`). Cả hai đều đưa focus vào drawer khi mở, đóng bằng nút `"Đóng"` hoặc phím `Escape`, trả focus về đúng phần tử kích hoạt, và tự đóng khi `handleReset` hoặc khi chuyển sang tab khác (`isActive === false`).
7. **Hành vi các lối tắt chủ đề trên `AppSidebar` (đã chốt mặc định):** Chỉ hiển thị trên desktop (`>= 1100px`, vì mobile/tablet đã có Bento 2×2 ngay màn mở đầu); truyền draft xuống `ChatWindow` qua state `{ id: number; text: string } | null` tăng đơn điệu bằng `useRef` (không dùng `Math.random()`/`Date.now()` lúc render đầu); khi bấm vào một chủ đề sẽ **chuyển sang thẻ Chat, điền sẵn câu hỏi mẫu vào ô nhập và đặt focus vào ô nhập (không tự động gửi)** để sinh viên kiểm tra lưu ý AI bên thứ ba và chọn khóa trước khi gửi.
8. **Chính sách nút gửi & hoàn nguyên khi lỗi mạng ở `ChatWindow` (đã chốt mặc định):** Quy tắc *Submit Button Not Pre-Disabled* chỉ áp dụng cho `CalcForm`; nút `"Gửi câu hỏi"` của `ChatWindow` tiếp tục giữ `disabled={isStreaming || question.trim().length === 0}` để tránh gửi câu rỗng. Khi `streamChat` lỗi **trước khi nhận token nào** (ví dụ HTTP 503/422 hoặc rớt mạng tiền luồng), hệ thống **hoàn tác cặp tin nhắn lạc quan rỗng và khôi phục nguyên câu hỏi vừa gửi vào ô nhập** (nếu ô nhập đang trống) kèm `.error-banner` `role="alert"`; nếu lỗi xảy ra **sau khi đã stream một phần token**, giữ lại nội dung đã nhận kèm thông báo lỗi trên tin nhắn và `.error-banner`.
9. **Chống trùng chữ strict-mode trên toàn ứng dụng (đã chốt mặc định):**
   - Dải nhắc tham khảo toàn cục chỉ xuất hiện **duy nhất 1 lần** trong `.disclaimer-strip` (`role="note"`), không lặp lại trong `AppSidebar`; hai thông báo riêng tư (chat vs biểu mẫu) mỗi thông báo xuất hiện đúng 1 lần.
   - Nút trích dẫn inline `[n]` trong `MarkdownContent` hiển thị chữ `[${n}]` nguyên văn (giữ nguyên `textContent` đoạn văn cho `getByText("Theo Điều 9 [1], ...")`) và đặt `aria-label={`Xem nguồn [${n}]`}` — **không** nhúng `source.title` vào `aria-label` để `getByRole("button", { name: /Quy chế đào tạo.../ })` chỉ khớp duy nhất chip nguồn trong `SourceList`.
   - Trong `CalcForm`, khi có `gpaResult` hoặc `scholarshipResult`, thẻ `"Bảng tra nhanh quy chế CTUT"` tự thu gọn vào `<details>` đóng mặc định (`"Xem lại bảng quy đổi & ngưỡng học bổng"`), thước mốc tuyến tính (`role="meter"`) chỉ hiển thị nhãn trục `0`, `2.00 TB`, `2.50 Khá`, `3.20 Giỏi`, `3.60 XS`, `4.00` và kim chỉ dùng `aria-valuenow` / `title` (không in lặp chuỗi `"Xuất sắc"` hay giá trị `gpa4.toFixed(2)` như `"3.80"` ra text hiển thị ngoài `.metric-badge`/`.metric-big`).
10. **Tính tự khép kín của tài liệu thiết kế:** Toàn bộ kết quả phân tích từ `taste-skill` và chạy BM25 của `ui-ux-pro-max` đã được tổng hợp đầy đủ thành đặc tả tự khép kín ở Mục 6.1 và 6.2 để phục vụ lập kế hoạch trực tiếp; vòng kiểm tra cuối theo `impeccable` thực hiện theo checklist tại Mục 6.3 (tham chiếu thêm các file `craft-floor.md`, `polish.md`, `harden.md`, `audit.md` trong scratch nếu còn hiện diện).
11. **Giữ trạng thái liên tục khi chuyển tab:** `#panel-chat` và `#panel-calc` luôn được giữ mounted với thuộc tính `hidden={activeTab !== "..."}` (kèm `[hidden] { display: none !important; }` trong `globals.css`) để bảo toàn lịch sử chat, `sessionId`, và dữ liệu bảng điểm đã nhập khi chuyển qua lại giữa hai tab.

---

## 4. Các hướng tiếp cận đã cân nhắc

| Phương án | Ý tưởng cốt lõi | Đánh đổi | Trạng thái |
|---|---|---|---|
| **A. CTUT Academic Editorial & Blueprint Workspace** | Nền giấy kỹ thuật ấm `#F7F5F0`, mực navy `#0B1F3A`, cobalt CTUT `#0052A3`, app-shell `100dvh` 3 vùng (Left Rail + Thread + Right Citation Drawer) và Split Workbench cho `CalcForm`. | Thay đổi cấu trúc layout nhiều nhất và cần mở rộng bộ test Playwright, nhưng đạt bản sắc học thuật-kỹ thuật rõ nhất và đọc nguồn song song không che chữ. | **Đã chọn** |
| **B. Technical Blueprint Dark/Light Studio** | Giao diện tối sâu `#09111E` làm mặc định, bento mở đầu, có nút đổi Light/Dark và phím tắt nhanh. | Ấn tượng thị giác kiểu "lab" ngay từ giây đầu, nhưng đọc quy chế tiếng Việt dài trên nền tối dễ mỏi mắt hơn và nhân đôi khối lượng kiểm thử contrast 2 theme. | Loại |
| **C. Tufte Academic Minimalist** | Không sidebar, bố cục mở rộng `1280px` giữ nguồn trích dẫn kiểu chú thích lề phải ngang dòng văn bản. | Thay đổi DOM ít nhất, thanh lịch, nhưng độ phá cách và cảm giác sản phẩm AI chuyên biệt kém nổi bật hơn Phương án A. | Loại |

---

## 5. Ràng buộc bất biến (Hợp đồng API, Riêng tư & Đóng gói)

1. **Hợp đồng Backend API (giữ nguyên 100%):**
   - `POST /chat/stream`: gửi `{question, session_id, cohort, consent: false}` (giá trị `consent` trên chat luôn là `false`, độc lập với ô đồng ý góp ý); nhận các frame SSE `token`, `sources`, `done`, `error` và xử lý tách chunk `\r\n` an toàn như `web/src/lib/api.ts` hiện tại.
   - `POST /feedback`: gửi `{message_id, rating, comment, consent}`; tuyệt đối không đính kèm `question`.
   - `POST /tools/gpa` & `POST /tools/scholarship`: gọi thẳng từ `CalcForm`, không bao giờ gọi `/chat*`.
   - Mọi URL nguồn đều phải đi qua `isSafeHttpUrl()` (chỉ cho phép `http:` / `https:`); nguồn có `cited === false` luôn hiển thị chữ `"liên quan"`.
2. **Các thông báo pháp lý & riêng tư bắt buộc (giữ nguyên văn ngữ nghĩa hiện có):**
   - Toàn cục (mọi tab, mọi viewport): `"Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường."`
   - Trong `ChatWindow`: `"Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý."` kèm hướng dẫn dùng thẻ `Tính GPA & Học bổng` để tính trực tiếp trên máy chủ dự án.
   - Trong `CalcForm`: `"Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại."` kèm chú thích phạm vi đại học chính quy CTUT (`QĐ 336/2025`, `QĐ 400/2021`, `QĐ 447/2025`, `QĐ 342/2025`, không gọi LLM).
   - Ô checkbox góp ý: giữ nguyên nhãn `"Đồng ý lưu góp ý ẩn danh (không lưu nội dung câu hỏi)"` với trạng thái mặc định `checked={false}`.
3. **An toàn React/Next.js & Quy trình build:**
   - Không dùng `Math.random()` hoặc `Date.now()` trong initial `useState` (tránh lỗi hydration SSR); giữ `nextRowIdRef` tăng tuần tự cho `CalcForm` và chỉ sinh ID tin nhắn trong event handler client.
   - Không bật thêm ngoại lệ cho `next.config.ts` (`output: "standalone"` vẫn giữ nguyên).
   - Lưu ý Playwright: `npx playwright test` chạy `next dev` làm ghi đè `web/.next/`, nên **sau khi chạy Playwright** luôn phải chạy lại `npm run build` để khôi phục `.next/standalone/server.js` trước khi kiểm tra bản production và chụp ảnh `docs/screenshots/`.

---

## 6. Đặc tả thiết kế theo quy trình 3 lớp Skill

### 6.1. Lớp 1 — Định hướng nghệ thuật & Chống "AI slop" (`taste-skill`)

- **Phân loại bề mặt:** Kết hợp `Operate` (tra cứu quy chế nhanh, nhập bảng điểm/học bổng) và `Read` (đọc văn bản quy chế dài, đối chiếu trích dẫn).
- **3 thông số điều khiển (Dials):** `DESIGN_VARIANCE = 7` (bố cục bất đối xứng có cấu trúc rõ rệt, phá bỏ 1 cột), `MOTION_INTENSITY = 4` (chuyển động tiết chế 100–240ms có mục đích, không phô diễn), `VISUAL_DENSITY = 6` (thoáng ở cột đọc `≤ 70ch`, gọn chặt ở bảng nhập điểm).
- **Quy tắc `taste-skill` áp dụng trực tiếp:**
  - *Bề mặt phẳng có kỷ luật (`backgrounds.md`):* Dùng hệ nền giấy kỹ thuật ấm `#F7F5F0` làm mặt phẳng chính và `#EFECE4` cho vùng phụ/sidebar; thẻ nội dung dùng ngà sáng `#FCFBF8` (tránh đặt trắng tinh `#FFFFFF` chói gắt trên nền kem ấm), phân tách vùng bằng đường viền hairline `1px` sắc nét thay vì đổ bóng mờ lan tràn.
  - *Giới hạn màu nhấn & cấm màu tím (`system.md`):* 90% giao diện trung tính ấm + mực navy; 1 màu hành động chính là xanh cobalt CTUT (`#0052A3`) và 1 màu phụ trích dẫn hổ phách (`#924E06` / `#B86B11`). Tuyệt đối không dùng tím/lavender hay gradient cầu vồng.
  - *Lề bằng nhau & không lồng hộp (`layout-v4.md`):* Tối đa 2 tầng hộp lồng nhau; các bề mặt cùng hàng có lề trái/phải thẳng hàng theo trục lưới.
  - *Phản hồi con trỏ (`motion.md`):* Thẻ gợi ý/chip nguồn có phản hồi nhích nhẹ `translateY(-1px..-2px)` trên thiết bị dùng chuột (`(hover: hover) and (pointer: fine)`), nút chính có trạng thái bước màu khi hover và lún nhẹ `translateY(1px)` khi nhấn.
- **Quy tắc `taste-skill` loại trừ có chủ đích:**
  - Không áp dụng cấu trúc marketing landing page ("1 section = 100svh", ảnh stock minh họa, WebGL shader, cuộn parallax) vì đây là công cụ làm việc học vụ tương tác liên tục.
- **4 Signature Elements tạo bản sắc CTUT:**
  1. **Biểu trưng hình học CTUT SVG (`CtuCrestMark`):** Kết hợp hình học tối giản giữa bánh răng kỹ thuật 8 răng, khung quyển sách mở và mũi hướng la bàn bằng đường nét SVG đồng nhất 1.75px — đại diện cho Trường Đại học Kỹ thuật - Công nghệ Cần Thơ.
  2. **Con dấu trích dẫn văn bản (`Dossier Citation Stamp`):** Mọi mã quy định (`QĐ 336/2025`, `Điều 9 · Tr. 10`, `[1]`) hiển thị bằng font `JetBrains Mono` trong thẻ con dấu góc bo gọn `4px` và viền `1px`, tạo sợi dây thị giác liền mạch từ trong đoạn trả lời → danh sách nguồn → Tủ đối chiếu.
  3. **Khung lưới Blueprint mở đầu:** Chỉ xuất hiện bên trong khung chào lúc chưa có tin nhắn (`EmptyState`), gồm lưới kỹ thuật siêu mảnh (`24px`) kèm dấu thập `+` tại 4 góc — gắn chặt với bản sắc kỹ thuật - công nghệ CTUT và tuyệt đối không đặt sau văn bản quy chế đang đọc.
  4. **Hệ SVG Icon đồng nhất:** Toàn bộ biểu tượng điều hướng, khóa, lá chắn riêng tư, trích dẫn, nút gửi, thích/không thích (`👍`/`👎`) đều vẽ bằng SVG nét `1.75px` (`stroke-linecap="round"`, `stroke-linejoin="round"`), có `aria-hidden="true"` khi đi kèm chữ.

---

### 6.2. Lớp 2 — Hệ thống Token & Kiến trúc Component (`ui-ux-pro-max`)

Kết quả truy vấn `search.py` (BM25) của `ui-ux-pro-max` định hướng hệ thống theo phong cách **`Swiss Modernism 2.0`** (lưới 12 cột toán học, tỷ lệ rõ ràng, ít trang trí thừa), bảng màu **Institutional Navy + Citation Gold**, chuẩn **`nextjs` App Router** (`next/font/google`, streaming UI), và 6 quy chuẩn UX trọng tâm (`IME Composition Enter`, `Preserve Input After Failed Submit`, `Submit Button Not Pre-Disabled`, `Modal Dialog Focus`, `Focus Appearance`, `Error role="alert"`).

#### 6.2.1. Bộ CSS Semantic Tokens (`web/src/app/tokens.css`)
Mọi màu, font, khoảng cách, bo góc và độ cao z-index khai báo tập trung tại `tokens.css` (không hard-code hex rải rác trong component). Bảng màu dưới đây đã được tính kiểm chứng tỷ lệ tương phản WCAG AA:

| Token | Giá trị | Vai trò | Tỷ lệ tương phản thực đo |
|---|---|---|---|
| `--color-bg` | `#F7F5F0` | Nền giấy kỹ thuật ấm toàn ứng dụng | — |
| `--color-surface` | `#FCFBF8` | Bề mặt chính (thẻ chat, bảng học phần, drawer) | — |
| `--color-surface-alt` | `#EFECE4` | Thanh bên (sidebar), nền hàng chẵn, khối mã | — |
| `--color-surface-hover` | `#E6E1D5` | Trạng thái hover nền trung tính | — |
| `--color-ink` | `#0B1F3A` | Văn bản chính (navy sâu, không dùng `#000`) | `15.16:1` trên `#F7F5F0` / `16.52:1` trên `#FFFFFF` |
| `--color-muted` | `#44546A` | Nhãn phụ, metadata, đếm ký tự | `7.08:1` trên `#F7F5F0` / `6.54:1` trên `#EFECE4` |
| `--color-primary` | `#0052A3` | Cobalt CTUT: nút chính, tab đang chọn, liên kết | `7.68:1` với chữ `#FFFFFF` / `7.05:1` trên `#F7F5F0` |
| `--color-primary-hover` | `#003E7D` | Hover nút chính | — |
| `--color-teal` | `#0B5D73` | Nút kiểm tra học bổng | `7.43:1` với chữ `#FFFFFF` |
| `--color-accent-ink` | `#924E06` | Chữ/nhãn hổ phách kỹ thuật (trích dẫn, cảnh báo nhẹ) | `5.81:1` trên `#F7F5F0` / `5.69:1` trên `#FEF3C7` |
| `--color-accent-line` | `#B86B11` | Đường kẻ/viền nhấn trích dẫn (không đặt làm màu chữ nhỏ) | — |
| `--color-disclaimer-bg` | `#08172E` | Nền dải thông báo tham khảo toàn cục | — |
| `--color-disclaimer-ink` | `#E0F2FE` | Chữ trên dải tham khảo | `15.61:1` trên `#08172E` |
| `--color-pass` / `--color-pass-bg` | `#166534` / `#F0FDF4` | Trạng thái đạt học bổng / đã ghi nhận | `6.81:1` |
| `--color-danger` / `--color-danger-bg` | `#991B1B` / `#FEF2F2` | Trạng thái lỗi / từ chối an toàn / nút Xóa | `7.60:1` |
| `--color-border` | `#D8D1C3` | Đường kẻ hairline phân tách vùng | — |
| `--color-border-strong` | `#B8B09E` | Viền khi hover / input | — |
| `--color-warn-bg` / `--color-warn-border` | `#FEF3C7` / `#E5C16C` | Khung lưu ý chat qua AI bên thứ ba | — |
| `--color-info-bg` / `--color-info-border` | `#EFF6FF` / `#93C5FD` | Khung lưu ý biểu mẫu xử lý nội bộ | — |
| `--color-ring` | `#0052A3` | Vòng focus bàn phím (`2px solid`, offset `2px`) | `7.05:1` trên nền giấy |

#### 6.2.2. Hệ thống Typography hỗ trợ trọn vẹn tiếng Việt (`next/font/google`)
Kiểm tra trực tiếp từ `next/dist/compiled/@next/font/dist/google/font-data.json` xác nhận cả 3 font sau đều hỗ trợ subset `"vietnamese"` + `"latin"` của `next/font/google`:
1. **`Newsreader`** (`variable` font, `subsets: ["vietnamese", "latin"]`, `display: "swap"`, CSS var `--font-display`): dùng cho tiêu đề chào mở đầu, tên ứng dụng trang trọng và trích đoạn văn bản chính thức trong Tủ đối chiếu. Fallback: `Georgia, "Times New Roman", serif`.
2. **`Be_Vietnam_Pro`** (khai báo tường minh `weight: ["400", "500", "600", "700"]`, `subsets: ["vietnamese", "latin"]`, `display: "swap"`, CSS var `--font-sans`): thiết kế chuyên biệt cho dấu tiếng Việt; dùng cho toàn bộ UI, nút bấm, biểu mẫu và đoạn trả lời chat (`16px` sàn chuẩn trên mobile/desktop, `line-height: 1.65`, input/select/textarea `font-size: 16px` trên `< 768px` để tránh iOS Safari tự phóng to). Fallback: `"Segoe UI", Roboto, system-ui, sans-serif`.
3. **`JetBrains_Mono`** (`variable` font, `subsets: ["vietnamese", "latin"]`, `display: "swap"`, CSS var `--font-mono`): dùng **có kỷ luật** chỉ cho mã văn bản (`QĐ 336/2025`, `Điều 9`), con dấu `[1]`, số đếm `0/1000`, điểm GPA (`3.40`) kèm `font-variant-numeric: tabular-nums`. Fallback: `ui-monospace, Consolas, monospace`.
- **Phạm vi gắn CSS variable:** Gắn `${newsreader.variable} ${beVietnamPro.variable} ${jetbrainsMono.variable}` trực tiếp lên thẻ `<html lang="vi" className={...}>` trong `layout.tsx` (không gắn riêng trên `<body>`) để `:root` trong `tokens.css` phân giải được cả 3 biến font.

#### 6.2.3. Kiến trúc Layout & Breakpoints

```text
Desktop (>= 1100px): 100dvh App Shell, không cuộn toàn trang, các vùng cuộn độc lập
┌────────────────┬──────────────────────────────────────────┬──────────────────────┐
│ AppSidebar     │ Disclaimer Strip (luôn hiện, role="note")│ CitationDrawer       │
│ (268px)        ├──────────────────────────────────────────┤ (360px, trượt mở     │
│                │ [Panel ChatWindow hoặc Panel CalcForm]   │  khi bấm [n] hoặc    │
│ • Logo CTUT    │                                          │  chip nguồn; đóng    │
│ • Tab switcher │  - Chat: Toolbar (Chọn khóa + Mới)       │  nhường toàn bộ      │
│ • Chủ đề nhanh │          Notice AI bên thứ ba            │  chiều rộng cho      │
│ • Thông số kho │          Luồng đọc (≤70ch) / Bento Empty │  luồng trả lời)      │
│   (76 văn bản) │          Composer dính đáy               │                      │
│                │  - Calc: Notice nội bộ + Split 2 cột     │                      │
└────────────────┴──────────────────────────────────────────┴──────────────────────┘
```

- **Desktop (`>= 1100px`):**
  - Shell dùng `height: 100dvh; overflow: hidden` với các vùng cuộn độc lập (`.chat-thread`, `.citation-drawer`, `.calc-scroll-region` giữ cột phải `.calc-summary-col` ở `position: sticky; top: 16px`).
  - `AppSidebar` (`268px`, nền `--color-surface-alt`, viền phải `1px`): chứa biểu trưng CTUT, tên đề tài, `role="tablist"` (2 tab `"Hỏi đáp quy chế"` & `"Tính GPA & Học bổng"`), danh sách **4 lối tắt chủ đề tra cứu nhanh** (`Quy chế đào tạo`, `Học phí & Miễn giảm`, `Học bổng KKHT`, `Thủ tục học vụ` — chỉ hiện trên desktop `>= 1100px`; khi bấm sẽ chuyển sang tab Chat, điền sẵn câu hỏi đại diện vào ô nhập và focus ô nhập, không tự gửi), khối phạm vi dữ liệu công khai (`76 văn bản hiệu lực · CTUT`). Không lặp lại thông báo tham khảo trong sidebar.
  - `MainStage` (`flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0`):
    - Đầu trên là **Disclaimer Strip** duy nhất (`role="note"`): hiển thị cố định trên mọi tab.
    - Dưới là vùng `#panel-chat` và `#panel-calc` (`role="tabpanel"`, cùng giữ mounted với `hidden`, `[hidden] { display: none !important; }`).
  - `CitationDrawer` (`360px` khi mở trên tab Chat, unmount `return null` khi đóng): mở mượt ở cạnh phải để đọc đoạn trích nguồn song song với câu trả lời; khi đóng thì nhường toàn bộ chiều ngang.
- **Tablet (`768px – 1099px`) & Mobile (`< 768px`, gồm `390×844` và `320px`):**
  - Shell chuyển sang `height: auto; min-height: 100dvh; overflow: visible` cuộn tự nhiên theo chiều dọc (tránh bẫy scroll lồng nhau trên trình duyệt mobile).
  - `AppSidebar` thu gọn thành **Top Header Bar** nhỏ gọn (hiển thị brand CTUT + **2 nút tab `role="tab"` luôn lộ diện**, ẩn danh sách 4 chủ đề nhánh bên vì màn hình mở đầu đã có Bento 2×2).
  - `CohortSelect` và nút `"Cuộc trò chuyện mới"` nằm trực tiếp ở thanh công cụ đầu `ChatWindow` (hiển thị ở cả desktop, tablet và mobile để người dùng thao tác ngay 1 chạm, đồng thời tương thích 100% với kịch bản người dùng hiện có).
  - `CitationDrawer` ở `< 1100px` tự chuyển sang lớp **modal dialog có backdrop mờ nhẹ** (`aria-modal="true"`, trap `Tab`/`Shift+Tab`), nút `"Đóng"`, hỗ trợ `Escape` và trả focus về nút kích hoạt.
  - Ở `< 768px`, các nút/control tương tác đảm bảo vùng chạm tối thiểu `44×44px` với khoảng cách `>= 8px`.

#### 6.2.4. Đặc tả từng Component

1. **`Icons.tsx`:** Tập inline SVG chuẩn hóa (`width`/`height` `16`–`20px`, `stroke="currentColor"`, `strokeWidth={1.75}`, `aria-hidden="true"`): `CtuCrestMark`, `BookOpenIcon`, `CalculatorIcon`, `ShieldCheckIcon`, `AlertInfoIcon`, `SendIcon`, `PlusIcon`, `TrashIcon`, `ThumbUpIcon`, `ThumbDownIcon`, `ExternalLinkIcon`, `CloseIcon`, `SparkGridIcon`.
2. **`web/src/lib/markdown.ts` & `MarkdownContent.tsx`:** Bộ parser Markdown thuần TypeScript tách riêng logic phân tích (`parseMarkdownBlocks`, `parseInlineTokens`) khỏi component React, không dùng `dangerouslySetInnerHTML`:
   - Phân tích cấp block: heading (`###`, `####`), bảng GFM (`| ... |` bọc trong `.md-table-wrap` có `overflow-x: auto` an toàn trên mobile), danh sách `-`/`*` và `1.`, blockquote (`>`), đoạn văn thường.
   - Phân tích cấp inline (có đệ quy trong `**đậm**`, `*nghiêng*`, danh sách, blockquote và ô bảng; nhưng **không** parse trích dẫn bên trong inline code `` `...` ``): xử lý chịu lỗi khi stream dở dang (`**chưa đóng`, `*nghiêng chưa đóng`, `` `code chưa đóng `` vẫn hiện text bình thường không nuốt chữ), link `[text](url)` kiểm tra qua `isSafeHttpUrl` (nếu không hợp lệ chỉ render text thường), và trích dẫn `[n]`.
   - Quy tắc nút trích dẫn inline `[n]`: chỉ biến `[n]` (chỉ gồm chữ số không có số 0 đứng đầu, `1 <= n <= sources.length`) thành `<button type="button" className="inline-cite-btn" aria-label={`Xem nguồn [${n}]`} onClick={(e) => onSelectSource(n - 1, e.currentTarget)}>[{n}]</button>`; các chuỗi như `[0]`, `[01]`, `[2025]` hay `[99]` giữ nguyên làm văn bản thường. Vì text hiển thị vẫn là `[1]` và `aria-label` không chứa tên tài liệu nên không xung đột selector với `SourceList`.
3. **`ChatWindow.tsx` & `MessageBubble.tsx`:**
   - **Toolbar trên cùng:** `CohortSelect` (bên cạnh hiện tag văn bản áp dụng, ví dụ chọn `Khóa 2025` → tag nhỏ `QĐ 336/2025`; chọn `2021–2024` → `QĐ 400/2021`) + nút `"Cuộc trò chuyện mới"`.
   - **Notice riêng tư Chat:** Khung toàn viền `1px` màu `--color-warn-border`, nền `--color-warn-bg`, dẫn bằng `AlertInfoIcon` SVG (không dùng vạch viền trái `side-stripe`): giữ nguyên thông điệp bắt buộc về AI bên thứ ba và gợi ý chuyển sang thẻ `Tính GPA & Học bổng`.
   - **Empty State (khi `messages.length === 0`):** Khung **Editorial Blueprint Welcome** có nền lưới kỹ thuật siêu mảnh + dấu thập `+` 4 góc, tiêu đề `Newsreader` `"Hỏi đáp quy chế, học vụ & học bổng CTUT"`, 1 câu mô tả ngắn phạm vi, và **Bento Grid 2×2** câu hỏi mẫu (giữ nguyên 3 câu gợi ý cũ của Task 14 + bổ sung câu thứ 4 `"Mức thu học phí theo tín chỉ hiện hành được quy định thế nào?"` để cân lưới 2×2).
   - **Luồng tin nhắn:**
     - Tin nhắn sinh viên: căn phải gọn sắc (`max-width: 78%`), nền `--color-primary`, chữ trắng, bo góc bất đối xứng nhẹ (`14px 14px 4px 14px`).
     - Tin nhắn Trợ lý CTUT: dàn thoáng kiểu bài biên tập (`max-width: min(100%, 72ch)`), nền `--color-surface`, viền hairline `--color-border`, đầu đề hiển thị `"Trợ lý CTUT"` kèm badge `"Từ chối an toàn"` nếu `message.refused === true`; nội dung dùng `MarkdownContent` (với `[n]` bấm được); khi `streaming` hiển thị trạng thái chờ rõ ràng.
     - Dải nguồn đối chiếu (`SourceList`): hiển thị các chip nguồn theo phong cách *Dossier Stamp* (`[1]` dùng màu nhấn hổ phách/cobalt cho `cited=true`; chữ `"liên quan"` trung tính cho `cited=false`), kèm nút mở Tủ đối chiếu.
     - Thanh góp ý (`feedback-bar`): giữ nguyên `aria-label="Hữu ích"` và `aria-label="Chưa chính xác"`, thay emoji `👍`/`👎` bằng `ThumbUpIcon` / `ThumbDownIcon` đi kèm chữ `"Hữu ích"` / `"Chưa đúng"`, ô input `"Góp ý thêm (tùy chọn)"` và thông báo trạng thái ghi nhận.
   - **Floating Composer dính đáy:**
     - `textarea` có `<label htmlFor="chat-question-input">Câu hỏi của bạn</label>` (rõ ràng, không chỉ dựa vào placeholder), hỗ trợ gõ tiếng Việt/IME an toàn (`if (e.isComposing || e.keyCode === 229) return;` trước khi xử lý `Enter` gửi), giữ `Shift+Enter` xuống dòng, `maxLength={1000}`.
     - Chân composer: ô checkbox `"Đồng ý lưu góp ý ẩn danh (không lưu nội dung câu hỏi)"` mặc định `false`, bộ đếm `0/1000` dùng `tabular-nums`, và nút `"Gửi câu hỏi"` (tiếp tục giữ `disabled={isStreaming || question.trim().length === 0}` để không gửi truy vấn rỗng; hiển thị `"Đang trả lời..."` khi đang stream).
     - Khi stream lỗi (`errorBanner`): hiện khung `role="alert"` ngay trên composer; nếu lỗi xảy ra **trước khi nhận bất kỳ token nào**, tự động hoàn tác cặp tin nhắn lạc quan vừa thêm và khôi phục nguyên câu hỏi vào `question` (nếu ô nhập đang trống) để sinh viên sửa/gửi lại không bị trùng tin nhắn; nếu đã nhận một phần token thì giữ nguyên luồng tin kèm `message.error`.
4. **`CitationDrawer.tsx`:**
   - State `activeCitation: { messageId: string; index: number } | null` quản lý tại `ChatWindow` (kèm ref lưu phần tử trigger vừa bấm); tự động đặt về `null` khi bấm `"Cuộc trò chuyện mới"` hoặc khi `isActive === false` (chuyển sang tab `CalcForm`).
   - Khi `activeSource === null`, component trả về `null` (unmount khỏi DOM). Khi mở trên desktop (`>= 1100px`) dùng `role="dialog"`, `aria-modal="false"`, `aria-labelledby="source-modal-title"`, chạy animation trượt mở; trên `< 1100px` dùng `aria-modal="true"` kèm backdrop và trap `Tab`/`Shift+Tab`.
   - Hiển thị huy hiệu `"Trích dẫn trực tiếp"` hoặc `"Tài liệu liên quan"`, tiêu đề văn bản (`Newsreader`), bảng metadata kiểu con dấu (`Mã tài liệu`, `Mục`, `Trang`), bộ chuyển nhanh `[1]`, `[2]` nếu tin nhắn có nhiều nguồn, khối `snippet` trên nền giấy ấm có lề thoáng, nút `"Đóng"`, phím `Escape`, và nút `"Mở tài liệu gốc ↗"` được bọc kiểm tra `isSafeHttpUrl()`.
   - Khi mở đặt focus vào nút `"Đóng"` (hoặc container dialog), khi đóng trả focus về đúng chip hoặc pill `[n]` vừa mở.
5. **`CalcForm.tsx` (Split Workbench 2 cột):**
   - **Notice riêng tư Biểu mẫu:** Khung toàn viền `--color-info-border`, nền `--color-info-bg`, icon `ShieldCheckIcon` SVG, giữ nguyên nội dung `"Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại."` + ghi rõ phạm vi đối chiếu QĐ 336/2025, QĐ 400/2021, QĐ 447/2025, QĐ 342/2025.
   - **Cột trái (~58% desktop, 100% `< 960px`):**
     - Phần **Danh sách học phần** + nút `"+ Thêm học phần"`: mỗi học phần trình bày theo **lưới 2 hàng gọn gàng** (không dồn 6 ô vào 1 dòng chật trên ~545px): Hàng 1 gồm `Tên học phần N` (`1fr`) + nút `"Xóa"` (`aria-label="Xóa học phần N"`, chạm tối thiểu 44px); Hàng 2 gồm lưới 4 cột `Số tín chỉ N`, `Điểm hệ 10 N`, `Loại học phần N` (đủ 6 lựa chọn khớp `rules/grading.yaml`), `Lần học N` (co thành 2×2 trên `< 640px`).
     - Phần **Thông số xét học bổng KKHT (tùy chọn)**: `Điểm rèn luyện (0–100)`, `Số tín chỉ đăng ký học kỳ`, checkbox `Đang bị kỷ luật từ mức khiển trách trở lên`.
     - Vùng lỗi `role="alert"` nằm ngay trên thanh nút bấm nếu validate client hoặc server `/tools/*` trả lỗi; giữ nguyên toàn bộ giá trị đã nhập khi lỗi.
     - Nút `"Tính GPA"` và `"Kiểm tra học bổng"` **luôn bấm được khi không loading** (`disabled={loadingMode !== null}` — không pre-disable khi ô trống để người dùng bấm thấy thông báo lỗi rõ ràng).
   - **Cột phải (`~42%`, `position: sticky; top: 16px` trên desktop):**
     - **Trạng thái chưa có kết quả (`!gpaResult && !scholarshipResult`):** Hiển thị mở thẻ **Bảng tra nhanh quy chế CTUT** (không bao giờ để cột phải trống), lấy chính xác theo `rules/grading.yaml`:
       - Thang điểm quy đổi CTUT (`A+ = 4.0 [≥9.5]`, `A = 3.8 [8.5–9.4]`, `B+ = 3.5 [8.0–8.4]`, `B = 3.0 [7.0–7.9]`, `C+ = 2.5 [6.5–6.9]`, `C = 2.0 [5.5–6.4]`, `D+ = 1.5 [5.0–5.4]`, `D = 1.0 [4.0–4.9]`, `F = 0.0 [<4.0]`).
       - Điều kiện học bổng KKHT (`QĐ 447/2025` & `QĐ 342/2025`): đăng ký `≥ 12` tín chỉ, không môn thi lần 1 `< 5.0` (hệ 10) hoặc `< 1.5` (hệ 4), không kỷ luật; mức `Khá` (`GPA ≥ 2.50, ĐRL ≥ 65`), `Giỏi` (`GPA ≥ 3.20, ĐRL ≥ 80`), `Xuất sắc` (`GPA ≥ 3.60, ĐRL ≥ 90`).
     - **Khi có `gpaResult`:**
       - Chỉ số GPA hệ 4 lớn (`tabular-nums`, `2 chữ số thập phân`), badge xếp loại (`.metric-badge`, ví dụ `"Xuất sắc"`), tổng tín chỉ tính điểm.
       - **Thước mốc học lực & học bổng tuyến tính (`role="meter"`, `aria-valuemin={0}`, `aria-valuemax={4}`, `aria-valuenow={gpaResult.gpa4}`):** vạch đánh dấu các mốc số `0`, `2.00` (`TB`), `2.50` (`Khá`), `3.20` (`Giỏi`), `3.60` (`XS`), `4.00` và kim vị trí dùng thuộc tính `title` (cố ý viết tắt `XS` ở nhãn trục và không in lặp giá trị `gpa4.toFixed(2)` ra text DOM để không trùng `"Xuất sắc"` hay `"3.80"` với `.metric-badge`/`.metric-big`).
       - Bảng phân rã học phần giữ nguyên hiển thị `"Loại trừ"` (`excluded_category`) và `"Học lại (bỏ qua)"` (`superseded_retake`).
     - **Khi có `scholarshipResult`:** Thẻ trạng thái `"Đủ điều kiện — Mức ..."` hoặc `"Chưa đủ điều kiện xét học bổng"` kèm icon trạng thái SVG và danh sách `reasons` từ backend.
     - **Thu gọn bảng tra nhanh khi đã có kết quả:** Ngay khi `gpaResult` hoặc `scholarshipResult` xuất hiện, thẻ `"Bảng tra nhanh quy chế CTUT"` tự động thu vào phần tử `<details>` đóng mặc định (`"Xem lại bảng quy đổi & ngưỡng học bổng"`) ở cuối cột phải để giữ tập trung vào kết quả và tránh trùng lặp văn bản với kết quả đo.

---

### 6.3. Lớp 3 — Cổng Siết chất lượng cuối (`impeccable`)

Trước khi mở PR và chuyển sang Task 15, giao diện bắt buộc phải vượt qua toàn bộ quy trình kiểm tra của `impeccable` (`typeset`, `layout`, `animate`, `harden`, `polish`, `audit`):

1. **Motion Thesis (`animate.md`):**
   - *Khoảnh khắc tiêu điểm (Focal moment):* Mở/chuyển nguồn trong `CitationDrawer` khi bấm inline citation `[n]` hoặc chip nguồn (desktop trượt panel `240ms cubic-bezier(0.16, 1, 0.3, 1)`, mobile mở sheet `220ms`).
   - *Phản hồi tức thời:* Hover nút/chip `150ms` in / `120ms` out, press `90ms` (không overshoot/bounce, không animate `width`/`height`/`margin`).
   - *Reduced motion:* Trong `@media (prefers-reduced-motion: reduce)`, giữ nguyên phản hồi đổi màu/viền/opacity để người dùng vẫn thấy kết quả thao tác, chỉ tắt dịch chuyển không gian (`transform`).
2. **Bề mặt trình duyệt & Typography (`craft-floor.md` + `typeset.md`):**
   - Tùy chỉnh `::selection` (nền cobalt nhạt `#DBEAFE`, chữ `#0B1F3A`), `caret-color: var(--color-primary)`, scrollbar mảnh đồng màu giấy ấm, `text-wrap: balance` cho tiêu đề, `text-wrap: pretty` cho văn bản trả lời, và `font-variant-numeric: tabular-nums` cho mọi số đếm/điểm.
   - Kiểm tra dấu tiếng Việt (`À`, `Đ`, `Ắ`, `Ộ`, `Ữ`) không bị cắt chóp/chân ở heading `Newsreader` và input `Be Vietnam Pro`.
3. **Hardening & Edge Cases (`harden.md`):**
   - Tên học phần rất dài (`100+` ký tự), danh sách `10+` môn, tên tài liệu dài trong chip nguồn (`min-width: 0` trên mọi flex/grid child).
   - Trạng thái mạng lỗi (`503`, `422`, ngắt giữa stream), câu trả lời bị từ chối an toàn (`refused: true`), bấm `"Cuộc trò chuyện mới"` khi đang stream.
   - Touch target trên mobile (`< 768px`) tối thiểu `44×44px` với khoảng cách tối thiểu `8px` giữa hai nút liền kề (cụ thể nút tab, nút gửi, nút xóa môn, nút vote, nút đóng drawer).
   - Chiều rộng `1440×900`, `1280×860`, `1024×768`, `768×1024`, `390×844` và `320×568` đều có `scrollWidth <= clientWidth` (0 tràn ngang).
4. **Cổng kiểm thử & Chụp ảnh kiểm chứng (`audit.md`):**
   - Chạy `npx tsc --noEmit` → exit 0.
   - Chạy Playwright (`web/tests/chat.spec.ts`): giữ xanh toàn bộ `11` spec hiện có từ Task 14 **và** bổ sung spec mới cho:
     - Render Markdown (bảng, danh sách, đậm) và bấm pill `[1]` mở đúng `CitationDrawer`.
     - Hiển thị bảng tra nhanh & thước mốc `CalcForm` + đầy đủ 6 loại học phần.
     - Không lỗi console/pageerror và `0` tràn ngang trên cả `390×844` và `320×568`.
   - Sau Playwright, chạy `npm run build` để tạo lại bản `web/.next/standalone/server.js`, khởi động server production (hoặc kiểm chứng trên standalone), chụp lại 3 ảnh cập nhật vào `docs/screenshots/{chat-desktop,calc-desktop,chat-mobile}.png` và mở kiểm tra trực quan từng ảnh.

---

## 7. Bản đồ tệp dự kiến & Lộ trình thực thi

**Các tệp sẽ tạo / cập nhật trong `web/` và `docs/` (chỉ thực hiện sau khi bản thiết kế này được duyệt):**
- Tạo mới:
  - `web/src/app/tokens.css` — hệ CSS Custom Properties chuẩn hóa.
  - `web/src/lib/markdown.ts` — parser Markdown thuần TypeScript an toàn + inline citation `[n]`.
  - `web/tests/markdown.test.ts` — unit test cho parser Markdown (`node --test`).
  - `web/src/components/Icons.tsx` — bộ inline SVG thống nhất nét.
  - `web/src/components/AppSidebar.tsx` — thanh điều hướng trái (desktop) / header gọn (mobile-tablet).
  - `web/src/components/MarkdownContent.tsx` — component JSX render cây token từ `markdown.ts`.
  - `web/src/components/CitationDrawer.tsx` — tủ đối chiếu nguồn trượt bên phải (desktop) / modal (mobile-tablet).
- Cập nhật:
  - `web/src/app/layout.tsx` — nạp `Newsreader`, `Be_Vietnam_Pro`, `JetBrains_Mono` qua `next/font/google` + cập nhật `metadata` / `viewport`.
  - `web/src/app/globals.css` — viết lại theo hệ token và kiến trúc App Shell / Split Workbench.
  - `web/src/app/page.tsx` — nối `AppSidebar`, dải Disclaimer toàn cục và vùng panel 2 tab.
  - `web/src/components/ChatWindow.tsx`, `MessageBubble.tsx`, `SourceList.tsx`, `CalcForm.tsx`, `CohortSelect.tsx`.
  - `web/tests/chat.spec.ts` — cập nhật/bổ sung test E2E.
  - `docs/screenshots/{chat-desktop,calc-desktop,chat-mobile}.png` — ảnh chụp từ bản `standalone` mới.

**Lộ trình sau khi bạn duyệt bản thiết kế này:**
1. Kích hoạt `superpowers:writing-plans` để lập kế hoạch triển khai chi tiết từng bước (dựa trực tiếp trên bản đặc tả tự khép kín tại Mục 5–6, không cần chạy lại khâu định hướng thiết kế của `taste-skill` và `ui-ux-pro-max`).
2. Tạo nhánh `feat/ui-redesign` từ `main @ 4ee5509`, triển khai hệ thống UI & component theo Mục 6.1–6.2, rồi thực thi đầy đủ vòng siết chất lượng & kiểm tra `impeccable` theo Mục 6.3 (tham chiếu thêm bộ checklist `craft-floor.md`, `polish.md`, `harden.md`, `audit.md` từ repo `pbakaus/impeccable` trong thư mục scratch ngoài repo), sau đó kiểm toán độc lập đạt `APPROVE (0/0/0)` và squash-merge vào `main`.
3. Quay lại triển khai **Task 15 (`feat/pbi-15-api-vs-local`)** theo các thông số đã chốt.
