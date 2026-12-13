# Frontend Redesign Implementation Plan (Phương án A — Academic Editorial & Blueprint Workspace)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans and superpowers:test-driven-development to implement this plan task-by-task on branch `feat/ui-redesign`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tái thiết kế toàn diện giao diện web Next.js (`web/`) theo Phương án A — *CTUT Academic Editorial & Blueprint Workspace*, kết hợp 3 lớp `taste-skill` → `ui-ux-pro-max` → `impeccable`, bổ sung parser Markdown an toàn có trích dẫn bấm trực tiếp, Tủ đối chiếu nguồn trượt bên phải và Split Workbench 2 cột cho công cụ tính GPA/học bổng.

**Architecture:** Giữ nguyên 100% API FastAPI hiện có (`/chat/stream`, `/feedback`, `/tools/gpa`, `/tools/scholarship`) và hợp đồng `web/src/lib/api.ts`; chỉ tái cấu trúc tầng giao diện bằng CSS thuần phân tầng (`tokens.css` + `globals.css`), 3 font tiếng Việt qua `next/font/google`, bộ icon SVG thống nhất và bộ phân tích Markdown thuần TypeScript không phụ thuộc thư viện ngoài. Toàn bộ shell dùng bố cục desktop `100dvh` 3 vùng (Left Rail + Main Stage + Right Citation Drawer) và chuyển mượt về dòng cuộn dọc tự nhiên + modal sheet trên `< 1100px`.

**Tech Stack:** Next.js 15 (`output: "standalone"`), React 19, TypeScript strict, CSS thuần (`tokens.css`, `globals.css`), `next/font/google` (`Newsreader`, `Be_Vietnam_Pro`, `JetBrains_Mono`), Node 24 built-in test runner (`node --test`), Playwright (`chromium`).

**Spec:** `docs/superpowers/specs/2026-12-07-frontend-redesign-design.md` (v1.1)

## Global Constraints

- **Không sửa backend Python hoặc dữ liệu eval:** Tuyệt đối không chạm `src/ctut_rag/**`, `rules/**`, `eval/**`, `data/**`, `pyproject.toml`, `uv.lock`.
- **Không cài thêm dependency npm:** Giữ nguyên `web/package.json`; không cài Tailwind CSS, MUI, shadcn hay thư viện Markdown bên thứ ba; không dùng `dangerouslySetInnerHTML`.
- **Giữ nguyên các thông báo pháp lý & riêng tư (đúng 1 bản duy nhất trong DOM):**
  - Toàn cục (`role="note"`): `"Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường."`
  - Chat: `"Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý."`
  - CalcForm: `"Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại."`
  - Ô góp ý mặc định tắt (`checked={false}`), `/chat/stream` luôn gửi `consent: false`, `/feedback` không gửi `question`.
- **Chống trùng chữ Playwright strict-mode:**
  - Nút trích dẫn inline `[n]` hiển thị chữ `[${n}]` và `aria-label={`Xem nguồn [${n}]`}` (không chứa `source.title`).
  - Thước mốc `CalcForm` không in lặp `"Xuất sắc"` hay giá trị `gpa4.toFixed(2)` (`"3.80"`) ra text hiển thị ngoài `.metric-badge`/`.metric-big`; bảng tra nhanh tự thu gọn vào `<details>` đóng mặc định ngay khi có kết quả.
- **An toàn Next.js SSR & Build:**
  - Không dùng `Math.random()` / `Date.now()` trong initial `useState`; giữ `output: "standalone"`.
  - Gắn CSS variables của 3 font vào `<html lang="vi">`, bắt buộc truyền `weight: ["400", "500", "600", "700"]` cho `Be_Vietnam_Pro`.
  - **Thứ tự build bắt buộc:** `npx playwright test` chạy `next dev` làm ghi đè `web/.next/`, nên **luôn chạy `npm run build` sau Playwright** trước khi khởi động `standalone/server.js` chụp ảnh hoặc kết thúc task.

## Review Focus

1. **Inline citation bên trong inline code hoặc vượt biên:** Chuỗi `` `[1]` `` trong block code, `[0]`, `[01]`, `[99]` hoặc `[2025]` không được biến thành nút bấm trích dẫn → kiểm thử bằng `web/tests/markdown.test.ts` & `web/tests/chat.spec.ts`.
2. **IME bộ gõ tiếng Việt (Telex/VNI) nhấn `Enter` xác nhận từ:** Không gửi nhầm câu hỏi khi `e.isComposing` hoặc `keyCode === 229` → kiểm thử bằng `ime_composing_enter_does_not_submit_chat`.
3. **Lỗi tiền luồng SSE (`HTTP 503`/`422`) trước khi nhận token:** Phải hoàn tác cặp tin nhắn lạc quan rỗng và khôi phục câu hỏi vào ô nhập kèm `role="alert"` (tránh nhân đôi tin nhắn khi gửi lại) → kiểm thử bằng `pre_token_stream_error_rolls_back_and_restores_question`.
4. **Hành vi chuyển tab & Reset khi `CitationDrawer` đang mở:** Đóng drawer khi chuyển sang `CalcForm` hoặc bấm `"Cuộc trò chuyện mới"`, đồng thời giữ nguyên tin nhắn & `sessionId` khi quay lại tab Chat → kiểm thử bằng `renders_markdown_tables_lists_and_inline_citation_opens_drawer`.
5. **Màn hình hẹp `320×568` & tên học phần `100+` ký tự:** Không tràn ngang (`scrollWidth <= clientWidth`), nút chạm trên mobile `>= 44×44px` → kiểm thử bằng `responsive_narrow_320_and_long_inputs_have_no_overflow`.

---

## File Structure

- Create: `web/src/lib/markdown.ts`, `web/tests/markdown.test.ts` — parser Markdown & trích dẫn `[n]` thuần TypeScript + unit test Node 24.
- Create: `web/src/app/tokens.css`, `web/src/components/Icons.tsx`, `web/src/components/AppSidebar.tsx`, `web/src/components/MarkdownContent.tsx`, `web/src/components/CitationDrawer.tsx`.
- Modify: `web/src/app/layout.tsx`, `web/src/app/page.tsx`, `web/src/app/globals.css`, `web/src/components/{ChatWindow,MessageBubble,SourceList,CalcForm,CohortSelect}.tsx`, `web/tests/chat.spec.ts`.
- Refresh: `docs/screenshots/{chat-desktop,calc-desktop,chat-mobile}.png`.

---

### Task 1: Bộ phân tích Markdown & trích dẫn an toàn (`web/src/lib/markdown.ts`)

**Files:**
- Create: `web/src/lib/markdown.ts`
- Test: `web/tests/markdown.test.ts`

**Interfaces:**
- Produces:
  - `InlineToken`: `{ type: "text"; text: string } | { type: "bold"; children: InlineToken[] } | { type: "italic"; children: InlineToken[] } | { type: "code"; text: string } | { type: "link"; text: string; href: string } | { type: "citation"; index: number }`
  - `MarkdownBlock`: `{ type: "heading"; level: 3 | 4; children: InlineToken[] } | { type: "paragraph"; children: InlineToken[] } | { type: "blockquote"; children: InlineToken[][] } | { type: "list"; ordered: boolean; items: InlineToken[][] } | { type: "table"; headers: InlineToken[][]; rows: InlineToken[][][] }`
  - `parseInlineTokens(input: string, maxSources: number): InlineToken[]`
  - `parseMarkdownBlocks(input: string, maxSources?: number): MarkdownBlock[]`

- [x] **Step 1: Viết unit test lỗi** trong `web/tests/markdown.test.ts` (dùng `node:test` + `node:assert/strict`) phủ 6 kịch bản:
  - `parses headings, paragraphs, blockquotes, unordered and ordered lists`
  - `parses gfm tables with header and body rows`
  - `parses bold, italic, inline code, and valid inline citations recursively inside bold and tables`
  - `does not convert citations inside inline code or out-of-range / leading-zero markers` (`[0]`, `[01]`, `[99]`, `[2025]`)
  - `sanitizes markdown links allowing only http/https and downgrading javascript/data links to plain text`
  - `handles incomplete streaming markdown (**bold, *italic, backtick) gracefully without dropping text`
- [x] **Step 2:** Chạy `node --test tests/markdown.test.ts` tại `web/` → FAIL (`ERR_MODULE_NOT_FOUND`).
- [x] **Step 3:** Implement `web/src/lib/markdown.ts` (tự khép kín, không import file `.ts` tương đối để tương thích cả `node --test` lẫn Next.js bundler; link qua `isSafeMarkdownUrl` chỉ nhận `http:`/`https:`).
- [x] **Step 4:** Chạy `node --test tests/markdown.test.ts` và `npx tsc --noEmit` → PASS (0 lỗi).
- [x] **Step 5: Commit** `feat(ui): add safe markdown and inline citation parser with unit tests`.

---

### Task 2: Design Tokens, Fonts tiếng Việt, SVG Icons & Editorial App Shell

**Files:**
- Create: `web/src/app/tokens.css`, `web/src/components/Icons.tsx`, `web/src/components/AppSidebar.tsx`
- Modify: `web/src/app/layout.tsx`, `web/src/app/page.tsx`, `web/src/app/globals.css`

**Interfaces:**
- Produces:
  - `Icons.tsx`: `CtuCrestMark`, `BookOpenIcon`, `CalculatorIcon`, `ShieldCheckIcon`, `AlertInfoIcon`, `SendIcon`, `PlusIcon`, `TrashIcon`, `ThumbUpIcon`, `ThumbDownIcon`, `ExternalLinkIcon`, `CloseIcon`, `SparkGridIcon`, `ArrowRightIcon`, `CheckCircleIcon`, `XCircleIcon` (tất cả hỗ trợ `size?: number`, `className?: string`, `aria-hidden="true"`).
  - `AppSidebar(props: { activeTab: "chat" | "calc"; onSelectTab: (tab: "chat" | "calc") => void; onPickTopic: (prompt: string) => void })`.
  - `HomePage` (`page.tsx`): giữ mounted `#panel-chat` & `#panel-calc` với `hidden`, quản lý `draftRequest: { id: number; text: string } | null` tăng đơn điệu bằng `useRef(1)`, đặt duy nhất 1 `.disclaimer-strip` (`role="note"`).

- [x] **Step 1:** Tạo `web/src/app/tokens.css` với đầy đủ CSS Custom Properties đúng Spec Mục 6.2.1 (nền giấy ấm `#F7F5F0`, `#FCFBF8`, `#EFECE4`, mực navy `#0B1F3A`, cobalt CTUT `#0052A3`, hổ phách WCAG AA `#924E06`, motion & z-index tokens).
- [x] **Step 2:** Tạo `web/src/components/Icons.tsx` và `web/src/components/AppSidebar.tsx` (desktop rail 268px có 4 chủ đề nhanh gọi `onPickTopic`; `< 1100px` thu thành top header bar giữ nguyên 2 tab `role="tab"`, ẩn 4 chủ đề nhánh bên; không lặp disclaimer).
- [x] **Step 3:** Cập nhật `web/src/app/layout.tsx` (gắn `Newsreader`, `Be_Vietnam_Pro` `weight: ["400", "500", "600", "700"]`, `JetBrains_Mono` vào `<html lang="vi" className={...}>`), `web/src/app/page.tsx`, và `web/src/app/globals.css` (có `[hidden] { display: none !important; }`, custom selection/scrollbar, responsive `1100px`/`768px`/`640px`/`320px`, `prefers-reduced-motion`).
- [x] **Step 4:** Chạy `npx tsc --noEmit` và `npx playwright test --reporter=line` tại `web/` → xác nhận `11/11` spec cũ của Task 14 vẫn PASS.
- [x] **Step 5: Commit** `feat(ui): add design tokens, vietnamese fonts, svg icons, and editorial app shell`.

---

### Task 3: Không gian Chat, MarkdownContent, CitationDrawer & Hardening

**Files:**
- Create: `web/src/components/MarkdownContent.tsx`, `web/src/components/CitationDrawer.tsx`
- Modify: `web/src/components/ChatWindow.tsx`, `web/src/components/MessageBubble.tsx`, `web/src/components/SourceList.tsx`, `web/src/components/CohortSelect.tsx`, `web/tests/chat.spec.ts`

**Interfaces:**
- Consumes: `parseMarkdownBlocks`, `parseInlineTokens`, `Icons`, `isSafeHttpUrl`
- Produces:
  - `MarkdownContent(props: { content: string; sources: SourceItem[]; onSelectSource: (index: number, triggerEl: HTMLElement) => void })`
  - `CitationDrawer(props: { sources: SourceItem[]; selectedIndex: number | null; onSelectIndex: (index: number) => void; onClose: () => void; triggerEl: HTMLElement | null })`
  - `ChatWindow(props: { isActive: boolean; externalDraft: { id: number; text: string } | null })`

- [x] **Step 1: Viết 4 test Playwright lỗi mới** trong `web/tests/chat.spec.ts`:
  - `renders_markdown_tables_lists_and_inline_citation_opens_drawer`
  - `sidebar_topic_prefills_composer_without_sending`
  - `pre_token_stream_error_rolls_back_and_restores_question`
  - `ime_composing_enter_does_not_submit_chat`
- [x] **Step 2:** Chạy `npx playwright test --reporter=line -g "renders_markdown_tables|sidebar_topic_prefills|pre_token_stream_error|ime_composing_enter"` → FAIL (RED).
- [x] **Step 3:** Implement `MarkdownContent.tsx`, `CitationDrawer.tsx` (unmount khi đóng, focus vào drawer khi mở, `Tab` trap ở `< 1100px`, `Escape` & nút `"Đóng"`, trả focus về `triggerEl`), cập nhật `SourceList.tsx`, `MessageBubble.tsx` (thay emoji `👍`/`👎` bằng SVG, giữ `aria-label="Hữu ích"`/`"Chưa chính xác"`), `CohortSelect.tsx` (thêm badge QĐ áp dụng), và `ChatWindow.tsx` (Editorial Blueprint Welcome + Bento 2×2, IME guard, pre-token error rollback & khôi phục câu hỏi, quản lý `activeCitation` tự đóng khi reset hoặc `!isActive`, xử lý `externalDraft`).
- [x] **Step 4:** Chạy `npx tsc --noEmit` và `npx playwright test --reporter=line` → PASS `15/15`.
- [x] **Step 5: Commit** `feat(ui): upgrade chat workspace with markdown renderer, citation drawer, and ime/error hardening`.

---

### Task 4: Split Sticky Workbench cho `CalcForm`

**Files:**
- Modify: `web/src/components/CalcForm.tsx`, `web/tests/chat.spec.ts`

**Interfaces:**
- Produces:
  - `CalcForm()` với cột trái nhập liệu (hàng học phần 2 dòng, đủ 6 `CourseCategory` từ `rules/grading.yaml` & `types.ts`, nút không pre-disable) và cột phải `sticky` (bảng tra nhanh CTUT mở khi chưa tính, tự thu gọn vào `<details>` đóng mặc định khi có kết quả; `role="meter"` thước mốc tuyến tính `0..4.00` không trùng chuỗi `"Xuất sắc"` / `"3.80"`).

- [x] **Step 1: Viết 2 test Playwright lỗi mới** trong `web/tests/chat.spec.ts`:
  - `calc_form_shows_quick_reference_then_collapses_with_milestone_scale`
  - `responsive_narrow_320_and_long_inputs_have_no_overflow`
- [x] **Step 2:** Chạy `npx playwright test --reporter=line -g "calc_form_shows_quick_reference|responsive_narrow_320"` → FAIL (RED).
- [x] **Step 3:** Cập nhật `web/src/components/CalcForm.tsx` và style trong `globals.css` (đúng 100% số liệu quy chế từ `rules/grading.yaml`, bảo toàn mọi label/assertion cũ của Task 14).
- [x] **Step 4:** Chạy `npx tsc --noEmit` và `npx playwright test --reporter=line` → PASS `17/17`.
- [x] **Step 5: Commit** `feat(ui): rebuild calculator as split sticky workbench with ctut reference and milestone scale`.

---

### Task 5: Vòng `impeccable` Polish, Build Standalone & Kiểm tra Trực quan Ảnh chụp

**Files:**
- Modify (nếu phát hiện chỉnh sửa khi soi pixel/audit): `web/src/app/tokens.css`, `web/src/app/globals.css`, `web/src/components/*.tsx`
- Refresh: `docs/screenshots/{chat-desktop,calc-desktop,chat-mobile}.png`

- [x] **Step 1:** Đối chiếu toàn bộ checklist Mục 6.3 của Spec + `craft-floor.md` trong scratch (contrast, focus ring, reduced-motion, dấu tiếng Việt, `44×44px` tap target mobile, 0 `side-stripe`, 0 emoji).
- [x] **Step 2:** Chạy `npm run build` tại `web/`, copy `web/.next/static` vào `web/.next/standalone/.next/static`, khởi động tạm `node web/.next/standalone/server.js` trên `127.0.0.1:3000`.
- [x] **Step 3:** Dùng script tạm ngoài repo (`...\scratch\capture_screenshots.mjs`) chụp `docs/screenshots/{chat-desktop,calc-desktop,chat-mobile}.png` + ảnh kiểm tra bổ sung (`empty-desktop`, `320px`) trong scratch, sau đó **tắt ngay server Node tạm** và xác nhận `PROCS=0`.
- [x] **Step 4:** Mở trực tiếp toàn bộ ảnh chụp bằng `read_file` để kiểm tra thị giác. Nếu còn lỗi căn lề/tràn/tương phản/font, sửa rồi build lại → chụp lại → soi lại tới khi hoàn chỉnh.
- [x] **Step 5: Commit** `style(ui): polish typography, spacing, and refresh production screenshots`.

---

### Task 6: Kiểm toán Độc lập (`0/0/0`) & Kiểm chứng Cuối Nhánh

- [ ] **Step 1:** Gọi subagent `research` đọc `git diff 4ee5509..HEAD` đối chiếu Spec v1.1, Plan và các tiêu chuẩn `impeccable`. Sửa sạch toàn bộ Critical, Important và Minor rồi tái kiểm toán tới khi đạt **`APPROVE (Critical: 0 | Important: 0 | Minor: 0)`**.
- [ ] **Step 2:** Chạy đầy đủ kiểm chứng theo đúng thứ tự (đảm bảo `npm run build` chạy cuối cùng trên `web/`):
  - `python -m uv run --no-sync pytest -q`
  - `python -m uv run --no-sync ruff check .`
  - `python -m uv run --no-sync python scripts/validate_manifest.py`
  - Tại `web/`: `node --test tests/markdown.test.ts`, `npx tsc --noEmit`, `npx playwright test --reporter=line`, `npm run build`.
  - Xác nhận `PROCS=0`, `GPU=0` trong `uv.lock`, `git status --short` sạch (chỉ còn `HANDOFF.md` untracked ngoài nhánh).
- [ ] **Step 3:** Trình bày báo cáo tổng hợp và đưa 3 lựa chọn tích hợp nhánh theo `superpowers:finishing-a-development-branch` (1. Merge vào `main`, 2. Push & mở PR, 3. Giữ nhánh để kiểm tra tiếp).

---

## Self-Review

- **Spec coverage:** Đủ 100% Mục 3, 5, 6.1–6.3, 7 của `docs/superpowers/specs/2026-12-07-frontend-redesign-design.md` (v1.1).
- **Step scan:** Mỗi step có đầu ra kiểm chứng rõ ràng bằng lệnh test/build/audit.
- **Type consistency:** `InlineToken`, `MarkdownBlock`, `parseMarkdownBlocks`, `parseInlineTokens`, `CourseCategory`, `ActiveCitation` thống nhất xuyên suốt các task.
- **Review Focus:** Đủ 5 kịch bản biên được gắn trực tiếp vào Task 1, Task 3 và Task 4.
