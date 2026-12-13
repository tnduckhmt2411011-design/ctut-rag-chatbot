# Claude-Style Chat Redesign Implementation Plan (Phương án B)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Also use superpowers:test-driven-development and superpowers:verification-before-completion. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Biến `web/` thành giao diện chat kiểu Claude: sidebar thu gọn được, có "Gần đây" (sessionStorage), sáng/tối theo hệ thống; composer bo tròn nổi; câu trả lời dạng văn bản trơn có hàng hành động; disclaimer chuyển thành dòng chú thích nhỏ dưới đáy.

**Architecture:** Giữ nguyên toàn bộ API và `web/src/lib/api.ts`. Thêm 2 module thuần TypeScript có unit test bằng `node --test` (`preferences.ts`, `conversations.ts`). Tách các component nhỏ (`Composer`, `PromptChips`, `PrivacyNotice`, `MessageActions`, `ThemeToggle`). CSS thuần được tách thành 6 file theo vùng; mọi mã màu chỉ nằm trong `tokens.css` với 2 theme (`:root` / `[data-theme="dark"]` / `prefers-color-scheme`). `page.tsx` giữ state khung (tab, hội thoại, theme, sidebar, menu mobile). `ChatWindow` được remount bằng `key` mỗi khi mở hội thoại mới hoặc hội thoại cũ.

**Tech Stack:** Next.js 15 (`output: "standalone"`), React 19, TypeScript strict, CSS thuần, `next/font/google` (Newsreader, Be_Vietnam_Pro, JetBrains_Mono), Node 24 `node --test` (type-stripping), Playwright chromium.

**Spec:** `docs/superpowers/specs/2026-12-08-claude-style-chat-redesign-design.md`. Đọc spec trước. Bảng token màu Mục 5.1 là nguồn sự thật duy nhất cho mã màu.

## Global Constraints

- Nhánh làm việc: `feat/ui-claude-style` tạo từ `main`. **Không merge, không push** khi người dùng chưa đồng ý.
- Chỉ sửa `web/**`, `docs/superpowers/**`, `docs/screenshots/**`. Không chạm `src/`, `rules/`, `eval/`, `data/`, `pyproject.toml`, `uv.lock`.
- Không thêm dependency npm. Không Tailwind, không thư viện UI/Markdown/icon.
- `dangerouslySetInnerHTML` chỉ được dùng **đúng 1 chỗ**: `<script>` trong `layout.tsx` với hằng `PREFS_INIT_SCRIPT`.
- Giữ nguyên chữ, mỗi câu **đúng 1 bản trong DOM**:
  - `"Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường."` (`role="note"`)
  - `"Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý."`
  - `"Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại."`
- Quyền riêng tư:
  - Ô đồng ý `"Đồng ý lưu góp ý ẩn danh (không lưu nội dung câu hỏi)"` mặc định tắt.
  - `/chat/stream` luôn gửi `consent: false`.
  - `/feedback` không gửi `question`.
  - Câu hỏi chỉ được ghi vào `sessionStorage` (`ctut.conversations.v1`), không bao giờ vào `localStorage`.
  - `localStorage` chỉ chứa `ctut.theme` và `ctut.sidebar`.
- Giữ các tên truy cập mà test đang dùng:
  - `"Câu hỏi của bạn"`, `"Chọn khóa"`, `"Gửi câu hỏi"`, `"Cuộc trò chuyện mới"`
  - tab `"Hỏi đáp quy chế"` / `"Tính GPA & Học bổng"` (`role="tab"`, `id="tab-chat"`/`"tab-calc"`, `aria-controls` = `panel-chat`/`panel-calc`)
  - `"Xem nguồn [n]"`, `"Nguồn [n]"`, `"Đóng"` (trong dialog), `"Mở tài liệu gốc"`, `"Hữu ích"`, `"Chưa chính xác"`, `"Góp ý thêm (tùy chọn)"`
  - mọi nhãn trong `CalcForm`
  - các class `.brand-crest img` (đúng 1), `.composer-form`, `.error-banner`, `.error-inline`, `.msg-row`, `.md-*`, `.modal-backdrop`, `.modal-snippet`, `.feedback-status-*`, `.quick-ref-*`, `.gpa-*`
- Chỉ có 1 `h1` duy nhất, nằm trong `aside`. Thanh đầu mobile và thanh tiêu đề chat không dùng heading.
- An toàn SSR: không gọi `Math.random()`/`Date.now()`/storage trong state khởi tạo; chỉ đọc storage trong `useEffect`. `<html>` có `suppressHydrationWarning`.
- Mã màu (`#hex`, `rgb(`, `rgba(`) chỉ được xuất hiện trong `web/src/app/tokens.css`.
- Vùng chạm ≥44px khi viewport <768px; trên desktop theo kích thước trong spec. Chromium làm tròn subpixel nên dùng `min-height: 45px` trên mobile.
- Môi trường: Windows PowerShell 5.1 (không dùng `&&`; dùng `;` và kiểm tra `$LASTEXITCODE`). Mọi lệnh `npm`/`npx`/`node` chạy trong `web/`.
- **Thứ tự bắt buộc:** `npx playwright test` chạy `next dev` sẽ ghi đè `web/.next/`, nên luôn chạy `npm run build` **sau** Playwright. Chỉ kill đúng PID đã tự khởi động, không kill toàn bộ `node`.
- Không commit: `HANDOFF.md`, `.env`, `.superpowers/`, `data/**`, `eval/{cache*,contexts*,answers*}.jsonl`, `web/{node_modules,.next,playwright-report,test-results,next-env.d.ts,*.tsbuildinfo}`.

## Review Focus

1. **`sessionStorage`/`localStorage` không dùng được hoặc dữ liệu hỏng** (trình duyệt chế độ riêng tư, vượt hạn mức, JSON lỗi): ứng dụng vẫn tải được, không có `pageerror`, "Gần đây" rỗng. Test: `parseStoredConversations`/`readConversations`/`writeConversations` (Task 2) và `corrupted_session_storage_falls_back_to_empty_history` (Task 5).
2. **Đổi hội thoại, bấm "Cuộc trò chuyện mới" hoặc "Dừng trả lời" khi đang stream:** không lưu tin nhắn kẹt `streaming`, không hiện banner lỗi, không làm mất các lượt đã hoàn tất. Test: `sanitizeMessages` (Task 2), `new_chat_during_stream_persists_nothing_and_shows_no_error` (Task 5), `stop_*` (Task 6).
3. **Triển khai qua HTTP trong mạng LAN (không phải secure context):** không có `navigator.clipboard` và `crypto.randomUUID`. Nút sao chép phải báo "Không sao chép được" thay vì crash; id hội thoại không được phụ thuộc `crypto.randomUUID`. Test: `copy_button_reports_failure_without_clipboard_api` (Task 7), `createConversationId` (Task 2).
4. **Theme đã lưu khác theme hệ điều hành, hoặc giá trị lưu không hợp lệ:** không nháy màu, giữ đúng theme sau khi reload; giá trị lạ thì quay về theo hệ thống. Test: `PREFS_INIT_SCRIPT` (Task 1), `theme_toggle_cycles_and_persists_across_reload` (Task 4).
5. **Mobile 320–390px với menu off-canvas và tiêu đề hội thoại rất dài, không có dấu cách:** không tràn ngang; `Esc`/bấm nền đóng menu và trả focus về "Mở menu"; tiêu đề bị cắt bằng "…". Test: `mobile_nav_opens_closes_and_restores_focus` (Task 4), `history_persists_restores_and_deletes_conversations` (Task 5).

---

## File Structure

| File | Trách nhiệm |
|---|---|
| Create `web/src/lib/preferences.ts` | Kiểu và parse theme/sidebar, xoay vòng theme, nhãn, `PREFS_INIT_SCRIPT` |
| Create `web/src/lib/conversations.ts` | Mô hình `StoredConversation`, tiêu đề, sanitize, upsert/remove, đọc/ghi storage an toàn, tạo id |
| Create `web/src/styles/{base,shell,chat,markdown,citations,calc}.css` | CSS theo vùng (thay `globals.css`) |
| Modify `web/src/app/tokens.css` | Token 2 theme theo spec 5.1 |
| Delete `web/src/app/globals.css` | Nội dung chuyển sang `src/styles/*` |
| Modify `web/src/app/layout.tsx` | Import CSS mới, script khởi tạo, `themeColor` 2 theme |
| Modify `web/src/components/Icons.tsx` | Thêm icon mới, bỏ icon thừa |
| Rewrite `web/src/components/AppSidebar.tsx` | Sidebar kiểu Claude |
| Create `web/src/components/ThemeToggle.tsx` | Nút "Giao diện: …" |
| Modify `web/src/app/page.tsx` | State khung, thanh đầu mobile, footnote, remount `ChatWindow` |
| Modify `web/src/components/ChatWindow.tsx` | Trạng thái trống/hội thoại, persist, dừng trả lời |
| Create `web/src/components/{Composer,PromptChips,PrivacyNotice,MessageActions}.tsx` | Các mảnh UI của khung chat |
| Modify `web/src/components/{MessageBubble,SourceList,CitationDrawer,CohortSelect}.tsx` | Kiểu mới |
| Modify `web/src/lib/types.ts` | Thêm `stopped?: boolean` vào `ChatMessage` |
| Create `web/tests/{preferences,conversations}.test.ts`, `web/tests/shell.spec.ts` | Test mới |
| Modify `web/tests/chat.spec.ts` | Cập nhật theo luồng mới (liệt kê trong từng task) |
| Create `web/scripts/capture-screenshots.mjs` | Chụp ảnh tài liệu |

Lệnh chạy unit test dùng chung (sau Task 2): `node --test tests/markdown.test.ts tests/preferences.test.ts tests/conversations.test.ts`. Unit test import module bằng `createRequire` giống `tests/markdown.test.ts`. Module thuần chỉ được dùng `import type` cho import tương đối, không dùng alias `@/`.

---

### Task 1: Tạo nhánh và viết module preferences

**Files:**
- Create: `web/src/lib/preferences.ts`
- Test: `web/tests/preferences.test.ts`

**Interfaces:**
- Produces:
  - `type ThemePreference = "system" | "light" | "dark"`
  - `THEME_STORAGE_KEY = "ctut.theme"`, `SIDEBAR_STORAGE_KEY = "ctut.sidebar"`
  - `parseThemePreference(raw: string | null): ThemePreference`
  - `nextThemePreference(current: ThemePreference): ThemePreference`
  - `themeLabel(p: ThemePreference): "Theo hệ thống" | "Sáng" | "Tối"`
  - `parseSidebarCollapsed(raw: string | null): boolean`
  - `PREFS_INIT_SCRIPT: string`

- [ ] **Step 1: Tạo nhánh và commit spec cùng plan**

```powershell
git switch -c feat/ui-claude-style main
git add docs/superpowers/specs/2026-12-08-claude-style-chat-redesign-design.md docs/superpowers/plans/2026-12-08-claude-style-chat-redesign.md
git commit -m "docs(ui): add Claude-style chat redesign spec and plan"
```

- [ ] **Step 2: Viết test lỗi** `web/tests/preferences.test.ts`:

```ts
test("parseThemePreference accepts light/dark and falls back to system", () => {
  assert.equal(parseThemePreference("light"), "light");
  assert.equal(parseThemePreference("dark"), "dark");
  for (const raw of [null, "", "system", "DARK", "blue"]) assert.equal(parseThemePreference(raw), "system");
});
test("nextThemePreference cycles system -> light -> dark -> system", () => {
  assert.equal(nextThemePreference("system"), "light");
  assert.equal(nextThemePreference("light"), "dark");
  assert.equal(nextThemePreference("dark"), "system");
});
test("themeLabel returns Vietnamese labels", () => {
  assert.deepEqual(["system", "light", "dark"].map((p) => themeLabel(p as ThemePreference)), ["Theo hệ thống", "Sáng", "Tối"]);
});
test("parseSidebarCollapsed is true only for 'collapsed'", () => {
  assert.equal(parseSidebarCollapsed("collapsed"), true);
  for (const raw of [null, "", "expanded", "1"]) assert.equal(parseSidebarCollapsed(raw), false);
});
test("PREFS_INIT_SCRIPT applies stored prefs to documentElement.dataset", () => {
  const run = (store: Record<string, string>) => {
    const dataset: Record<string, string> = {};
    const doc = { documentElement: { dataset } };
    const ls = { getItem: (k: string) => (k in store ? store[k] : null) };
    new Function("document", "localStorage", PREFS_INIT_SCRIPT)(doc, ls);
    return dataset;
  };
  assert.deepEqual(run({ "ctut.theme": "dark", "ctut.sidebar": "collapsed" }), { theme: "dark", sidebar: "collapsed" });
  assert.deepEqual(run({ "ctut.theme": "weird" }), {});
});
test("PREFS_INIT_SCRIPT swallows storage errors", () => {
  const doc = { documentElement: { dataset: {} } };
  const ls = { getItem: () => { throw new Error("SecurityError"); } };
  assert.doesNotThrow(() => new Function("document", "localStorage", PREFS_INIT_SCRIPT)(doc, ls));
});
```

- [ ] **Step 3:** Chạy `node --test tests/preferences.test.ts` → FAIL (`Cannot find module`).
- [ ] **Step 4: Implement `web/src/lib/preferences.ts`.** `PREFS_INIT_SCRIPT` là IIFE ES5 bọc `try{}catch(e){}`. Nó chỉ đặt `document.documentElement.dataset.theme` khi giá trị là `light`/`dark`, và chỉ đặt `dataset.sidebar = "collapsed"` khi khóa sidebar bằng `collapsed`. Script chỉ tham chiếu `document` và `localStorage`.
- [ ] **Step 5:** Chạy `node --test tests/preferences.test.ts` → 6 pass; chạy `npx tsc --noEmit` → exit 0.
- [ ] **Step 6: Commit** `feat(ui): add theme and sidebar preference helpers`.

---

### Task 2: Viết module lưu hội thoại

**Files:**
- Create: `web/src/lib/conversations.ts`
- Test: `web/tests/conversations.test.ts`

**Interfaces:**
- Consumes: `ChatMessage` từ `web/src/lib/types.ts` (`import type { ChatMessage } from "./types"`)
- Produces:
  - `CONVERSATIONS_STORAGE_KEY = "ctut.conversations.v1"`, `MAX_CONVERSATIONS = 20`, `TITLE_MAX_CHARS = 48`
  - `interface StoredConversation { id: string; title: string; sessionId: string | null; messages: ChatMessage[]; updatedAt: number }`
  - `createConversationId(): string`: định dạng `c-<base36 time>-<base36 random 6>`, không dùng `crypto`
  - `deriveTitle(firstQuestion: string): string`
  - `sanitizeMessages(messages: ChatMessage[]): ChatMessage[]`
  - `upsertConversation(list: StoredConversation[], conv: StoredConversation, max?: number): StoredConversation[]`
  - `removeConversation(list: StoredConversation[], id: string): StoredConversation[]`
  - `parseStoredConversations(raw: string | null): StoredConversation[]`
  - `readConversations(storage: Pick<Storage, "getItem"> | null): StoredConversation[]`
  - `writeConversations(storage: Pick<Storage, "setItem"> | null, list: StoredConversation[]): boolean`

- [ ] **Step 1: Viết test lỗi** `web/tests/conversations.test.ts` (dùng helper `msg(id, role, content, extra?)`):

```ts
test("deriveTitle collapses whitespace and truncates to 48 chars with ellipsis", () => {
  assert.equal(deriveTitle("  Học   bổng\nKKHT? "), "Học bổng KKHT?");
  const long = "a".repeat(80);
  const t = deriveTitle(long);
  assert.equal(t.length, 48);
  assert.ok(t.endsWith("…"));
  assert.equal(deriveTitle("   "), "Cuộc trò chuyện");
});
test("createConversationId has expected shape and is unique", () => {
  const a = createConversationId(), b = createConversationId();
  assert.match(a, /^c-[a-z0-9]+-[a-z0-9]{6}$/);
  assert.notEqual(a, b);
});
test("sanitizeMessages drops empty streaming assistant and its question, finalizes partial streaming", () => {
  const out = sanitizeMessages([
    msg("u1", "user", "Q1"), msg("a1", "assistant", "A1"),
    msg("u2", "user", "Q2"), msg("a2", "assistant", "", { streaming: true }),
  ]);
  assert.deepEqual(out.map((m) => m.id), ["u1", "a1"]);
  const partial = sanitizeMessages([msg("u1", "user", "Q"), msg("a1", "assistant", "Một phần", { streaming: true })]);
  assert.equal(partial[1].streaming, false);
});
test("upsertConversation replaces by id, sorts newest first, caps at max, drops empty", () => {
  const c = (id: string, t: number, n = 2) => ({ id, title: id, sessionId: null, updatedAt: t,
    messages: n ? [msg(id + "u", "user", "q"), msg(id + "a", "assistant", "a")] : [] });
  let list = upsertConversation([], c("x", 1));
  list = upsertConversation(list, c("y", 2));
  list = upsertConversation(list, c("x", 3));
  assert.deepEqual(list.map((v) => v.id), ["x", "y"]);
  assert.equal(upsertConversation(list, c("z", 4, 0)).length, 2);
  let many: StoredConversation[] = [];
  for (let i = 0; i < 25; i++) many = upsertConversation(many, c("k" + i, i));
  assert.equal(many.length, 20);
  assert.equal(many[0].id, "k24");
});
test("removeConversation removes only the matching id", () => { /* 2 items -> remove 1 -> 1 left with other id */ });
test("parseStoredConversations tolerates garbage and filters invalid entries", () => {
  assert.deepEqual(parseStoredConversations(null), []);
  assert.deepEqual(parseStoredConversations("{not json"), []);
  assert.deepEqual(parseStoredConversations('{"a":1}'), []);
  const valid = { id: "c1", title: "T", sessionId: null, updatedAt: 1, messages: [msg("u", "user", "q"), msg("a", "assistant", "a")] };
  const raw = JSON.stringify([valid, { id: 5 }, { ...valid, id: "c2", messages: [{ role: "robot" }] }]);
  assert.deepEqual(parseStoredConversations(raw).map((c) => c.id), ["c1"]);
});
test("readConversations/writeConversations never throw", () => {
  const bad = { getItem: () => { throw new Error("SecurityError"); }, setItem: () => { throw new Error("QuotaExceededError"); } };
  assert.deepEqual(readConversations(bad), []);
  assert.deepEqual(readConversations(null), []);
  assert.equal(writeConversations(bad, []), false);
  const mem: Record<string, string> = {};
  const ok = { getItem: (k: string) => mem[k] ?? null, setItem: (k: string, v: string) => { mem[k] = v; } };
  assert.equal(writeConversations(ok, [/* valid conv */]), true);
  assert.equal(readConversations(ok).length, 1);
});
```

- [ ] **Step 2:** Chạy `node --test tests/conversations.test.ts` → FAIL.
- [ ] **Step 3: Implement `web/src/lib/conversations.ts`.** Quy tắc:
  - Tin nhắn hợp lệ phải có `id: string`, `role` ∈ {user, assistant}, `content: string`, `sources: array`.
  - `sanitizeMessages` gỡ mọi assistant có `streaming && content === ""` cùng user ngay trước nó; các assistant còn lại có `streaming` thì đặt về `false`.
  - `upsertConversation` sanitize trước; nếu không còn tin nhắn thì trả về danh sách đã bỏ id đó.
  - `parseStoredConversations` cũng sanitize và cắt còn `MAX_CONVERSATIONS`.
- [ ] **Step 4:** Chạy lệnh unit test dùng chung → toàn bộ pass; `npx tsc --noEmit` → 0.
- [ ] **Step 5: Commit** `feat(ui): add session-scoped conversation store helpers`.

---

### Task 3: Token 2 theme, tách CSS, script khởi tạo, icon

**Files:**
- Modify: `web/src/app/tokens.css`, `web/src/app/layout.tsx`, `web/src/components/Icons.tsx`
- Create: `web/src/styles/base.css`, `shell.css`, `chat.css`, `markdown.css`, `citations.css`, `calc.css`
- Delete: `web/src/app/globals.css`
- Test: `web/tests/shell.spec.ts` (tạo mới)

**Interfaces:**
- Consumes: `PREFS_INIT_SCRIPT` (Task 1)
- Produces:
  - Token CSS theo spec 5.1 (bao gồm `--shadow-composer` và `--shadow-modal`), cộng thêm: `--chat-measure: 760px`, `--sidebar-w: 264px`, `--sidebar-w-collapsed: 60px`, `--drawer-w: 420px` mặc định (và đặt `--drawer-w: 356px` trong `@media (min-width: 1100px) and (max-width: 1279px)`), `--radius-composer: 20px`, `--radius-bubble: 18px`, `--motion-sidebar: 200ms`.
  - Bỏ `--color-disclaimer-*`, `--color-teal*`, `--color-accent-line`.
  - Icon mới (cùng chữ ký `IconProps`): `PanelLeftIcon`, `MenuIcon`, `ArrowUpIcon`, `StopIcon`, `CopyIcon`, `CheckIcon`, `SunIcon`, `MoonIcon`, `MonitorIcon`, `MessageIcon`.

- [ ] **Step 1: Viết test lỗi** trong `web/tests/shell.spec.ts`. Đầu file khai báo `buildSseBody(events)` (giống `chat.spec.ts`) và 2 helper mà các task sau dùng lại:
  - `hexToRgb(hex: string): string`, trả về dạng `"rgb(r, g, b)"`
  - `contrast(hexA: string, hexB: string): number`, theo công thức WCAG relative luminance

```ts
test("theme_follows_system_color_scheme", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(38, 38, 36)");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(250, 249, 245)");
});
test("contrast_ratios_meet_wcag_aa_in_both_themes", async ({ page }) => {
  const pairs = [["ink","bg"],["ink","surface"],["muted","bg"],["muted","surface"],["muted","sidebar"],
    ["primary","surface"],["on-primary","primary"],["danger","danger-bg"],["pass","pass-bg"],["accent-ink","accent-soft"]];
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    const vars = await page.evaluate((names) => {
      const cs = getComputedStyle(document.documentElement);
      return Object.fromEntries(names.map((n) => [n, cs.getPropertyValue(`--color-${n}`).trim()]));
    }, [...new Set(pairs.flat())]);
    for (const [fg, bg] of pairs) expect(contrast(vars[fg], vars[bg]), `${scheme} ${fg}/${bg}`).toBeGreaterThanOrEqual(4.5);
  }
});
```

- [ ] **Step 2:** Chạy `npx playwright test tests/shell.spec.ts` → FAIL (nền đang là `#f7f5f0`, chưa có theme tối).
- [ ] **Step 3: Viết lại `tokens.css`** theo spec 5.1: **bắt buộc dùng 2 khối tách biệt** cho theme tối — `:root` (sáng, `color-scheme: light`), `:root[data-theme="dark"]` (tối, `color-scheme: dark`, nằm ngoài `@media`), và `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {…} }` (cùng bộ giá trị tối, `color-scheme: dark`) — vì CSS không thể gộp selector ngoài media query vào bên trong `@media`. Giữ nguyên spacing/radius/motion/z-index token hiện có.
- [ ] **Step 4: Tách `globals.css`** sang `src/styles/*`, giữ nguyên selector:
  - `base.css`: reset, `.sr-only`, focus ring, scrollbar, `::selection` dùng `--color-selection`.
  - `shell.css`: app-shell, sidebar, workspace.
  - `chat.css`: chat, composer, message, feedback.
  - `.notice-box*` chuyển vào `calc.css`, vì sau Task 6 chỉ `CalcForm` còn dùng.
  - `markdown.css`
  - `citations.css`: drawer/modal.
  - `calc.css`: calc + các media query liên quan.

  Thay 16 mã màu cứng bằng token. Riêng `.disclaimer-strip` tạm dùng `--color-surface-alt`/`--color-muted` cho đến Task 4. Xóa `globals.css`.
- [ ] **Step 5: Sửa `layout.tsx`:**
  - Import `./tokens.css` rồi `../styles/{base,shell,chat,markdown,citations,calc}.css` theo đúng thứ tự đó.
  - `<html lang="vi" suppressHydrationWarning className=…>` chứa `<head><script dangerouslySetInnerHTML={{ __html: PREFS_INIT_SCRIPT }} /></head>`.
  - `viewport.themeColor = [{ media: "(prefers-color-scheme: light)", color: "#faf9f5" }, { media: "(prefers-color-scheme: dark)", color: "#262624" }]`. Đây là ngoại lệ mã màu được phép vì là metadata, không phải CSS.
- [ ] **Step 6: Thêm icon mới vào `Icons.tsx`** (stroke 1.75, `viewBox 0 0 24 24`, `aria-hidden`). Lưu ý **chưa xóa `SendIcon` và `ArrowRightIcon`** ở Task 3 vì `ChatWindow.tsx` và `AppSidebar.tsx` vẫn import cho tới Task 6.
- [ ] **Step 7: Kiểm chứng:**
  - `npx playwright test` → toàn bộ pass (21 cũ + 2 mới).
  - `npx tsc --noEmit` → 0.
  - `Select-String -Path src/styles/*.css -Pattern '#[0-9a-fA-F]{3,8}\b|rgba?\('` → không có kết quả.
- [ ] **Step 8: Commit** `feat(ui): add light/dark tokens, split stylesheets, prefs init script`.

---

### Task 4: Khung ứng dụng kiểu Claude (sidebar, theme, menu mobile, footnote)

**Files:**
- Rewrite: `web/src/components/AppSidebar.tsx`
- Create: `web/src/components/ThemeToggle.tsx`
- Modify: `web/src/app/page.tsx`, `web/src/components/ChatWindow.tsx`, `web/src/styles/shell.css`
- Test: `web/tests/shell.spec.ts`, `web/tests/chat.spec.ts`

**Interfaces:**
- Consumes: preferences (Task 1), icon (Task 3), `StoredConversation` (Task 2, chỉ dùng kiểu)
- Produces:
  - `AppSidebar(props: AppSidebarProps)`:

    ```ts
    interface AppSidebarProps {
      activeTab: ActiveTab; onSelectTab: (tab: ActiveTab) => void;
      onNewChat: () => void;
      conversations: StoredConversation[]; activeConversationId: string | null;
      onOpenConversation: (id: string) => void; onDeleteConversation: (id: string) => void;
      collapsed: boolean; onToggleCollapsed: () => void;
      theme: ThemePreference; onCycleTheme: () => void;
      mobileOpen: boolean; onCloseMobile: () => void;
      onPickTopic: (prompt: string) => void; // tạm giữ, Task 6 xóa
    }
    ```

  - `ThemeToggle({ theme, onCycle, compact }: { theme: ThemePreference; onCycle: () => void; compact: boolean })`: nút có `aria-label={`Giao diện: ${themeLabel(theme)}`}`, icon Monitor/Sun/Moon, hiện chữ khi `!compact`.
  - `page.tsx` có state: `activeTab`, `chatKey: number`, `conversations: StoredConversation[]` (Task 5 mới nạp dữ liệu), `activeConversationId: string | null`, `theme`, `sidebarCollapsed`, `mobileNavOpen`. Có `handleNewChat()` (tăng `chatKey`, `activeConversationId = null`, chuyển tab chat, đóng menu mobile).

- [ ] **Step 1: Viết test lỗi** trong `shell.spec.ts`:

```ts
test("theme_toggle_cycles_and_persists_across_reload", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  const toggle = page.getByRole("button", { name: /^Giao diện:/ });
  await expect(toggle).toHaveAccessibleName("Giao diện: Theo hệ thống");
  await toggle.click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(250, 249, 245)");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Giao diện: Sáng" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Giao diện: Tối" }).click();
  await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
});
test("sidebar_collapse_persists_and_keeps_tabs_accessible", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await page.getByRole("button", { name: "Thu gọn thanh bên" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-sidebar", "collapsed");
  expect((await page.locator(".app-sidebar").boundingBox())!.width).toBeLessThanOrEqual(64);
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(page.locator("#panel-calc")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Mở rộng thanh bên" })).toHaveAttribute("aria-expanded", "false");
});
test("mobile_nav_opens_closes_and_restores_focus", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("tab", { name: "Tính GPA & Học bổng" })).toHaveCount(0);
  const menuBtn = page.getByRole("button", { name: "Mở menu" });
  await menuBtn.click();
  await expect(menuBtn).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("tab", { name: "Tính GPA & Học bổng" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("tab", { name: "Tính GPA & Học bổng" })).toHaveCount(0);
  await expect(menuBtn).toBeFocused();
  await menuBtn.click();
  await page.locator(".sidebar-backdrop").click({ position: { x: 380, y: 400 } });
  await expect(menuBtn).toBeFocused();
  await menuBtn.click();
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(page.locator("#panel-calc")).toBeVisible();
  await expect(page.locator(".sidebar-backdrop")).toHaveCount(0);
  await page.setViewportSize({ width: 320, height: 568 });
  await menuBtn.click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)).toBe(false);
});
test("footnote_disclaimer_sits_below_composer", async ({ page }) => {
  await page.goto("/");
  const note = page.getByRole("note");
  await expect(note).toHaveText("Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.");
  const noteBox = (await note.boundingBox())!, composer = (await page.locator(".composer-form").boundingBox())!;
  expect(noteBox.y).toBeGreaterThanOrEqual(composer.y + composer.height);
  await expect(note).toHaveCSS("font-size", "12px");
});
```

- [ ] **Step 2:** Chạy `npx playwright test tests/shell.spec.ts` → 4 test mới FAIL.
- [ ] **Step 3: Viết lại `AppSidebar.tsx`** theo spec 4.2:
  - `<aside id="app-sidebar" className="app-sidebar" data-collapsed data-mobile-open>`.
  - Phần brand: `.brand-crest` chứa `img` 32px giữ `ctutLogo`, `h1.site-title` "Trợ lý CTUT", `p.site-subtitle`.
  - Nút thu gọn có `aria-expanded={!collapsed}` và nhãn "Thu gọn thanh bên"/"Mở rộng thanh bên" (ẩn dưới 768px). Nút "Đóng menu" chỉ hiện dưới 768px.
  - Nút "Cuộc trò chuyện mới" (`.new-chat-btn`, icon `PlusIcon` trong vòng tròn `--color-primary`).
  - `nav[role=tablist]` giữ 2 tab với id/aria cũ.
  - Phần "Gần đây": `h2.sidebar-section-title` "Gần đây", `p.sidebar-hint` "Chỉ lưu trong tab này", `ul.recent-list` gồm các `li` chứa nút `.recent-item` (`aria-current` khi đang mở) và nút xóa `aria-label={`Xóa cuộc trò chuyện: ${title}`}`; danh sách rỗng hiện `p.recent-empty` "Chưa có cuộc trò chuyện nào trong phiên này.".
  - Giữ tạm `.sidebar-topics`.
  - Footer: `ThemeToggle` + "76 văn bản công khai hiệu lực".
  - Khi `collapsed`: trên desktop (`>= 768px`), ẩn recents/topics/subtitle, text của nút chỉ còn cho trình đọc màn hình, mỗi nút có `title`. Dưới `768px`, drawer off-canvas mobile **bỏ qua trạng thái `collapsed`** (luôn hiển thị đầy đủ chữ, "Gần đây", và nhãn theme dù người dùng từng thu gọn sidebar trên desktop).
- [ ] **Step 4: Sửa `page.tsx`:**
  - Đồng bộ `theme`/`sidebarCollapsed` từ `localStorage` trong `useEffect`. Khi đổi theme: `light`/`dark` thì ghi `documentElement.dataset.theme` và `localStorage`; `system` thì xóa cả hai. Tương tự với `dataset.sidebar`.
  - `mobileNavOpen`: đặt thanh đầu `.mobile-topbar` **bên trong `.workspace-column`** (trước `<main>`) gồm nút "Mở menu" (`aria-controls="app-sidebar"`, `aria-expanded`, ref để trả focus), `span.topbar-title` và nút icon "Cuộc trò chuyện mới". Đặt ở đây để Playwright strict-mode trên desktop chỉ thấy 1 nút `"Cuộc trò chuyện mới"` (khi `.mobile-topbar` ẩn ở `>= 768px`) và khi `mobileNavOpen` bật thì `inert` trên `.workspace-column` vô hiệu hóa cả `.mobile-topbar`.
  - Khi menu mở: render `div.sidebar-backdrop` (bấm thì đóng), `workspace-column` nhận `inert`, focus vào nút "Đóng menu", `keydown Escape` thì đóng. Mọi lần đóng đều trả focus về nút "Mở menu". Chọn tab/hội thoại/new chat thì đóng menu.
  - Thay `.disclaimer-strip` bằng `<p className="app-footnote" role="note">…</p>` đặt **sau** `<main>` trong `workspace-column`.
  - Render `<ChatWindow key={chatKey} … />`.
- [ ] **Step 5: Sửa `ChatWindow.tsx`:** xóa nút "Cuộc trò chuyện mới" trên toolbar và `handleReset`; giữ `CohortSelect` trên toolbar (Task 6 sẽ chuyển). Effect dọn dẹp khi unmount đã abort stream sẵn.
- [ ] **Step 6: Viết CSS `shell.css`:**
  - Shell `100dvh`, mọi viewport đều không cuộn trang.
  - Sidebar `--sidebar-w`/`--sidebar-w-collapsed` (transition width `--motion-sidebar`), nền `--color-sidebar`, viền phải `--color-border`.
  - `.mobile-topbar` đặt `display: none` ở `>= 768px`.
  - Các mục cao 36px (45px dưới 768px), bo 8px; hover `--color-surface-hover`; tab đang chọn nền `--color-surface-hover` và chữ `--color-ink` 600.
  - Dưới 768px: sidebar `position: fixed`, `transform: translateX(-100%)`, `visibility: hidden`; khi `data-mobile-open="true"` thì về `translateX(0)`, `visible`, rộng `min(84vw, 300px)`, `z-index: var(--z-modal)` và bỏ qua mọi rule thu gọn của `data-collapsed="true"`; backdrop dùng `--color-backdrop`.
  - `.app-footnote`: 12px, `--color-muted`, căn giữa, padding `6px 16px 10px`.
- [ ] **Step 7: Cập nhật `chat.spec.ts`:**
  - `responsive_narrow_320_and_long_inputs_have_no_overflow`: trước khi đo/bấm tab, bấm "Mở menu"; giữ assert tab ≥44px.
  - `compact_modal_traps_focus_and_mobile_touch_targets_meet_44px`: trước dòng bấm tab calc, thêm `await page.getByRole("button", { name: "Mở menu" }).click();`.
  - Các test khác giữ nguyên.
- [ ] **Step 8: Kiểm chứng:** `npx playwright test` → toàn bộ pass; `npx tsc --noEmit` → 0.
- [ ] **Step 9: Commit** `feat(ui): Claude-style collapsible sidebar, theme toggle, mobile nav, footnote disclaimer`.

---

### Task 5: "Gần đây": lưu, mở lại, xóa hội thoại

**Files:**
- Modify: `web/src/app/page.tsx`, `web/src/components/ChatWindow.tsx`, `web/src/styles/shell.css`
- Test: `web/tests/shell.spec.ts`

**Interfaces:**
- Consumes: Task 2 (`readConversations`, `writeConversations`, `upsertConversation`, `removeConversation`, `createConversationId`, `deriveTitle`), Task 4 (`AppSidebar` props)
- Produces:
  - `ChatWindowProps` thêm `initialConversation: StoredConversation | null` và `onPersist: (conv: StoredConversation) => void`.
  - `page.tsx` có `handleOpenConversation(id)`, `handleDeleteConversation(id)`, `handlePersist(conv)`.

- [ ] **Step 1: Viết test lỗi** trong `shell.spec.ts`. Route mock `**/chat/stream` trả lời theo câu hỏi trong body: `"Trả lời 1"` cho q1 và `"Trả lời 2"` cho q2, `message_id` lần lượt `m1`/`m2`.

```ts
test("history_persists_restores_and_deletes_conversations", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".recent-empty")).toBeVisible();
  await page.getByLabel("Câu hỏi của bạn").fill("Điều kiện học bổng KKHT?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Trả lời 1")).toBeVisible();
  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await expect(page.locator(".msg-row")).toHaveCount(0);
  const longQ = "Quy_dinh_hoc_phi_khong_co_dau_cach_rat_dai_de_kiem_tra_cat_tieu_de_trong_sidebar?";
  await page.getByLabel("Câu hỏi của bạn").fill(longQ);
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Trả lời 2")).toBeVisible();
  const items = page.locator(".recent-item");
  await expect(items).toHaveCount(2);
  await expect(items.first()).toHaveText(/…$/);
  await expect(items.first()).toHaveAttribute("aria-current", "page");
  expect(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)).toBe(false);
  await items.nth(1).click();
  await expect(page.getByText("Trả lời 1")).toBeVisible();
  await expect(page.getByText("Trả lời 2")).toHaveCount(0);
  await page.reload();
  await expect(page.locator(".recent-item")).toHaveCount(2);
  await page.getByRole("button", { name: "Xóa cuộc trò chuyện: Điều kiện học bổng KKHT?" }).click();
  await expect(page.locator(".recent-item")).toHaveCount(1);
  expect(await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("ctut.conversations")))).toEqual([]);
});
test("corrupted_session_storage_falls_back_to_empty_history", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(() => sessionStorage.setItem("ctut.conversations.v1", "{not json"));
  await page.goto("/");
  await expect(page.locator(".recent-empty")).toBeVisible();
  expect(errors).toEqual([]);
});
test("new_chat_during_stream_persists_nothing_and_shows_no_error", async ({ page }) => {
  // addInitScript: fetch tới /chat/stream treo cho đến khi abort (giống reset_during_stream_aborts_without_error_banner)
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi đang stream?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await expect(page.locator(".recent-item")).toHaveCount(0);
  await expect(page.locator(".error-banner")).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem("ctut.conversations.v1"))).toBeNull();
});
```

- [ ] **Step 2:** Chạy `npx playwright test tests/shell.spec.ts` → 3 test mới FAIL.
- [ ] **Step 3: Sửa `ChatWindow.tsx`:**
  - Khởi tạo `messages`/`sessionId` từ `initialConversation` qua hàm lazy của `useState` (dữ liệu có sẵn, không phải random nên an toàn SSR).
  - Dùng `conversationIdRef = useRef(initialConversation?.id ?? null)` và `initialMessagesRef` giữ tham chiếu mảng ban đầu.
  - Effect theo `[messages, sessionId]`: bỏ qua nếu `messages.length === 0`, có tin nhắn đang `streaming`, hoặc `messages === initialMessagesRef.current` (mở lại hội thoại không được đổi thứ tự). Nếu không bỏ qua: gán id bằng `createConversationId()` khi chưa có, rồi gọi `onPersist({ id, title: deriveTitle(first user content), sessionId, messages, updatedAt: Date.now() })`.
- [ ] **Step 4: Sửa `page.tsx`:**
  - Mount thì `setConversations(readConversations(safeSessionStorage()))`, với `safeSessionStorage()` trả `window.sessionStorage` hoặc `null` (bọc `try/catch`).
  - `handlePersist`: upsert, ghi storage, đặt `activeConversationId`.
  - `handleOpenConversation(id)`: đặt `restoreTarget` = conv, `activeConversationId` = id, tăng `chatKey`, chuyển tab chat, đóng menu mobile. Bỏ qua nếu id trùng hội thoại đang mở.
  - `handleDeleteConversation(id)`: remove, ghi storage; nếu là hội thoại đang mở thì gọi `handleNewChat()`.
  - `handleNewChat` đặt `restoreTarget = null`.
  - Truyền `initialConversation={restoreTarget}` và `onPersist`.
  - `topbar-title` hiện tiêu đề hội thoại đang mở, nếu không có thì hiện "Trợ lý CTUT".
- [ ] **Step 5: Viết CSS:** `.recent-item` 1 dòng `overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0`. Nút xóa `.recent-delete` rộng/cao 28px trên desktop, ẩn bằng `opacity: 0` (hiện `opacity: 1` khi `:hover`, `:focus-within`, `:focus-visible`) — **không** dùng `display: none` hay `visibility: hidden` để bàn phím và test Playwright bấm trực tiếp không cần hover trước; luôn hiện ở `opacity: 1` và cao 45px dưới 768px. Mục có `aria-current` nền `--color-surface-hover`.
- [ ] **Step 6: Kiểm chứng:** `npx playwright test` → toàn bộ pass; lệnh unit dùng chung pass; `npx tsc --noEmit` → 0.
- [ ] **Step 7: Commit** `feat(ui): session-scoped recent conversations with restore and delete`.

---

### Task 6: Khung chat: lời chào, composer nổi, chip gợi ý, thông báo, dừng trả lời

**Files:**
- Create: `web/src/components/Composer.tsx`, `PromptChips.tsx`, `PrivacyNotice.tsx`
- Modify: `web/src/components/ChatWindow.tsx`, `CohortSelect.tsx`, `AppSidebar.tsx`, `Icons.tsx`, `web/src/app/page.tsx`, `web/src/lib/types.ts`, `web/src/styles/chat.css`
- Test: `web/tests/chat.spec.ts`

**Interfaces:**
- Consumes: icon (Task 3), `ChatWindowProps` (Task 5)
- Produces:
  - `Composer(props: { value: string; onChange: (v: string) => void; onSubmit: () => void; onStop: () => void; isStreaming: boolean; cohort: number | null; onCohortChange: (c: number | null) => void; textareaRef: RefObject<HTMLTextAreaElement | null> })`
  - `PromptChips({ onPick }: { onPick: (prompt: string) => void })`: chuyển `TOPIC_SHORTCUTS` từ sidebar sang (4 mục, giữ nguyên `label`/`prompt`)
  - `PrivacyNotice({ onOpenCalc }: { onOpenCalc: () => void })`
  - `ChatWindowProps` thêm `onOpenCalc: () => void` và bỏ `externalDraft`
  - `AppSidebarProps` bỏ `onPickTopic`
  - `ChatMessage.stopped?: boolean`

- [ ] **Step 1: Cập nhật và thêm test** trong `chat.spec.ts`:
  - `reset_during_stream_aborts_without_error_banner`: đổi `"Đang trả lời..."` thành `page.getByRole("button", { name: "Dừng trả lời" })`.
  - Đổi tên `sidebar_topic_prefills_composer_without_sending` thành `prompt_chip_prefills_composer_without_sending`: `goto` → `page.locator(".prompt-chips").getByRole("button", { name: /Học bổng KKHT/ }).click()` → input được focus, giá trị khớp `/học bổng/i`, `streamCalls === 0`.
  - Thêm test mới:

```ts
test("stop_before_tokens_restores_question_without_error", async ({ page }) => {
  // addInitScript: fetch /chat/stream treo, reject AbortError khi abort (giống reset test)
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi sẽ dừng?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await page.getByRole("button", { name: "Dừng trả lời" }).click();
  await expect(page.getByLabel("Câu hỏi của bạn")).toHaveValue("Câu hỏi sẽ dừng?");
  await expect(page.locator(".msg-row")).toHaveCount(0);
  await expect(page.locator(".error-banner")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Gửi câu hỏi" })).toBeVisible();
});
test("stop_after_tokens_keeps_partial_answer_with_note", async ({ page }) => {
  // addInitScript: fetch /chat/stream trả Response với ReadableStream: enqueue
  // 'event: token\ndata: {"text":"Phần trả lời dở"}\n\n' rồi treo;
  // init.signal 'abort' -> controller.error(new DOMException("aborted", "AbortError"))
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi dài?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Phần trả lời dở")).toBeVisible();
  await page.getByRole("button", { name: "Dừng trả lời" }).click();
  await expect(page.getByText("Đã dừng tạo câu trả lời.")).toBeVisible();
  await expect(page.locator(".error-banner")).toHaveCount(0);
  await expect(page.getByLabel("Câu hỏi của bạn")).toHaveValue("");
});
test("empty_state_centers_greeting_and_composer_then_docks_composer", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  // route mock: 1 token "Đã trả lời." + done
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 2, name: "Chào bạn, hôm nay cần tra cứu gì?" })).toBeVisible();
  const before = (await page.locator(".composer-form").boundingBox())!;
  expect(before.y).toBeGreaterThan(200);
  expect(before.y + before.height).toBeLessThan(640);
  await page.getByLabel("Câu hỏi của bạn").fill("Hỏi thử?");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Đã trả lời.")).toBeVisible();
  const after = (await page.locator(".composer-form").boundingBox())!;
  expect(after.y).toBeGreaterThan(before.y);
  await expect(page.locator(".prompt-chips")).toHaveCount(0);
});
test("privacy_notice_dismisses_and_links_to_calc", async ({ page }) => {
  await page.goto("/");
  const notice = page.locator(".privacy-notice");
  await notice.getByRole("button", { name: "Tính GPA & Học bổng" }).click();
  await expect(page.locator("#panel-calc")).toBeVisible();
  await page.getByRole("tab", { name: "Hỏi đáp quy chế" }).click();
  await notice.getByRole("button", { name: "Ẩn thông báo" }).click();
  await expect(notice).toHaveCount(0);
});
test("composer_autogrows_and_shows_counter_near_limit", async ({ page }) => {
  await page.goto("/");
  const input = page.getByLabel("Câu hỏi của bạn");
  const h1 = (await input.boundingBox())!.height;
  await input.fill("dòng\n".repeat(6));
  const h2 = (await input.boundingBox())!.height;
  expect(h2).toBeGreaterThan(h1);
  await input.fill("x".repeat(20) + "\n".repeat(30));
  expect((await input.boundingBox())!.height).toBeLessThanOrEqual(200);
  await expect(page.locator(".char-counter")).toHaveCount(0);
  await input.fill("x".repeat(800));
  await expect(page.locator(".char-counter")).toHaveText("800/1000");
});
```

- [ ] **Step 2:** Chạy `npx playwright test tests/chat.spec.ts` → các test mới/đã sửa FAIL.
- [ ] **Step 3: Viết `Composer.tsx`:**
  - `form.composer-form` chứa `label.sr-only[htmlFor=chat-question-input]` "Câu hỏi của bạn" và `textarea#chat-question-input.textarea-input` (`rows={1}`, `maxLength={1000}`, placeholder "Hỏi về quy chế, học phí, học bổng, thủ tục CTUT…", **không** disabled khi đang stream).
  - Tự giãn trong effect theo `value`: `el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 200) + "px"`.
  - Logic `Enter`/IME giữ nguyên như `handleKeyDown` cũ, cộng thêm: đang stream thì `Enter` không làm gì.
  - Hàng `.composer-footer` gồm `CohortSelect` bên trái; bên phải là `span.char-counter` (chỉ khi `value.length >= 800`) và nút tròn: lúc rảnh là submit `aria-label="Gửi câu hỏi"` với `ArrowUpIcon`, disabled khi trống; lúc stream là `type="button"` `aria-label="Dừng trả lời"` với `StopIcon`, gọi `onStop`.
- [ ] **Step 4: Sửa `CohortSelect.tsx`:** nhãn "Chọn khóa" chuyển sang `sr-only`, option đầu đổi thành "Tất cả khóa", `select.select-input.cohort-pill` (nền trong suốt, bo pill, chữ 13px, cao 32px, 45px dưới 768px), `ruleBadge` hiển thị chữ nhạt 12px.
- [ ] **Step 5: Viết `PromptChips.tsx` và `PrivacyNotice.tsx`:**
  - Chip: `div.prompt-chips[role=group][aria-label="Gợi ý chủ đề"]`, nút pill cao 36px (45px dưới 768px) chỉ hiện `label`; `onPick(prompt)`.
  - Notice: `div.privacy-notice` gồm `AlertInfoIcon`, câu bắt buộc, câu phụ "Muốn tính điểm mà không qua AI bên ngoài? Dùng " + `button.inline-link` "Tính GPA & Học bổng" (`onOpenCalc`), và nút X `aria-label="Ẩn thông báo"`. State ẩn nằm trong `ChatWindow`.
- [ ] **Step 6: Sửa `ChatWindow.tsx`:**
  - Bố cục `section.chat-main-col[data-empty]` gồm:
    - `div.chat-header` (dùng `<span>` cho tiêu đề hội thoại, không dùng heading; ẩn khi trống)
    - `div.chat-log` (trống: `div.chat-welcome` chứa `img.greeting-mark` 36px `alt=""` và `h2` "Chào bạn, hôm nay cần tra cứu gì?"; có hội thoại: giữ nguyên `<h2 className="sr-only">Nội dung hội thoại hỏi đáp quy chế</h2>` trong `.chat-thread-inner` để outline heading `[1, 2, 3]` / `[1, 2, 3, 2]` không bị vỡ)
    - `.error-banner`
    - `div.composer-dock` (PrivacyNotice + Composer + giữ tạm ô checkbox `consent-toggle` ngay dưới Composer trong Task 6 để 2 test `consent_checkbox_default_off` và `feedback_button_sends_request` vẫn pass ở Step 10 — Task 7 sẽ chuyển vào `MessageActions`; và PromptChips khi trống)
  - Bỏ toolbar, bỏ nhãn/`.notice-box` cũ, bỏ `SAMPLE_QUESTIONS`/bento.
  - Chip: `setQuestion(prompt)` rồi focus textarea trong `requestAnimationFrame`.
  - Dừng: dùng `stopRequestedRef` (reset `stopRequestedRef.current = false` ở đầu `sendQuestion` và ngay trong nhánh xử lý stop của `catch`). Trong nhánh abort của `catch`, nếu stop được yêu cầu: có token thì đánh dấu assistant `{ streaming: false, stopped: true }`; chưa có token thì gỡ cặp tin nhắn và khôi phục câu hỏi như nhánh lỗi tiền-token, nhưng **không** đặt `errorBanner`. Abort do unmount không cập nhật state.
- [ ] **Step 7: Sửa `MessageBubble.tsx`:** khi `message.stopped` thì hiện `p.muted-note` "Đã dừng tạo câu trả lời.". Thêm `stopped?: boolean` vào `types.ts`.
- [ ] **Step 8: Sửa `page.tsx`, `AppSidebar.tsx` và `Icons.tsx`:** xóa `draftRequest`/`handlePickTopic`/`onPickTopic`/`.sidebar-topics` cùng CSS của chúng; xóa `SendIcon` và `ArrowRightIcon` khỏi `Icons.tsx` sau khi bỏ hết chỗ gọi; truyền `onOpenCalc={() => setActiveTab("calc")}`.
- [ ] **Step 9: Viết CSS `chat.css`:**
  - Cột `max-width: var(--chat-measure)`, padding ngang 24px (16px dưới 768px).
  - `[data-empty="true"]`: cột `justify-content: center`, `.chat-log` co theo nội dung; khi có hội thoại thì `.chat-log { flex: 1; min-height: 0; overflow-y: auto }`.
  - `.composer-form`: bo `--radius-composer`, nền `--color-surface`, viền `--color-border`, `box-shadow: var(--shadow-composer)`; focus-within thì viền `--color-border-strong`.
  - Lời chào: `Newsreader` 34px/1.2 weight 400 (26px dưới 768px), gap 12px với logo.
  - Nút gửi: tròn 32px (45px dưới 768px), nền `--color-primary`, icon `--color-on-primary`; disabled thì nền `--color-surface-hover`, icon `--color-muted`.
  - `.privacy-notice`: bo 14px, viền, nền `--color-surface-alt`, chữ 13.5px, cách composer 8px.
- [ ] **Step 10: Kiểm chứng:** `npx playwright test` → toàn bộ pass, bao gồm `short_desktop_keeps_composer_visible…` (composer nằm trong 640px); `npx tsc --noEmit` → 0.
- [ ] **Step 11: Commit** `feat(ui): centered greeting, floating composer, prompt chips, privacy notice, stop generation`.

---

### Task 7: Tin nhắn kiểu Claude: bong bóng, hàng hành động, sao chép, panel phản hồi, nguồn

**Files:**
- Create: `web/src/components/MessageActions.tsx`
- Modify: `web/src/components/MessageBubble.tsx`, `SourceList.tsx`, `CitationDrawer.tsx`, `ChatWindow.tsx`, `web/src/styles/{chat,markdown,citations}.css`
- Test: `web/tests/chat.spec.ts`

**Interfaces:**
- Consumes: `ChatMessage` (Task 6), icon (Task 3)
- Produces:
  - `MessageActions(props: { message: ChatMessage; consent: boolean; onConsentChange: (v: boolean) => void; onFeedback: (backendMessageId: string, rating: "up" | "down", comment: string | null) => Promise<void> })`
  - `MessageBubbleProps` thêm `consent: boolean` và `onConsentChange: (v: boolean) => void`

- [ ] **Step 1: Cập nhật và thêm test** trong `chat.spec.ts`:
  - `consent_checkbox_default_off`: mock stream có `message_id`, gửi câu hỏi, bấm "Hữu ích", rồi assert `getByLabel(/Đồng ý lưu góp ý ẩn danh/i)` `not.toBeChecked()`.
  - `feedback_button_sends_request`: gửi câu hỏi → bấm "Hữu ích" → `check()` ô đồng ý → điền "Góp ý thêm (tùy chọn)" → bấm "Gửi phản hồi". Payload và assert giữ nguyên (`consent: true`, không có `question`, chat payload `consent: false`).
  - `compact_modal_traps_focus_and_mobile_touch_targets_meet_44px`: bấm "Hữu ích" trước khi đo ô góp ý; thêm assert nút "Gửi phản hồi" ≥44px và nút "Sao chép câu trả lời" ≥44px.
  - `short_desktop_keeps_composer_visible_and_feedback_error_uses_danger_tone`: sau "Hữu ích" thì bấm "Gửi phản hồi" rồi mới assert `.feedback-status-error`.
  - Thêm test mới:

```ts
test("copy_button_copies_answer_text", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  // route mock: token "Sinh viên xem Điều 9." + done(message_id)
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều 9?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await page.getByRole("button", { name: "Sao chép câu trả lời" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã sao chép" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Sinh viên xem Điều 9.");
});
test("copy_button_reports_failure_without_clipboard_api", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(() => Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true }));
  // route mock như trên
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều 9?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await page.getByRole("button", { name: "Sao chép câu trả lời" }).click();
  await expect(page.getByText("Không sao chép được")).toBeVisible();
  expect(errors).toEqual([]);
});
test("assistant_answer_has_no_bubble_and_user_bubble_aligns_right", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  // route mock: token "Trả lời trơn." + done
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Hỏi?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Trả lời trơn.")).toBeVisible();
  await expect(page.locator(".msg-bubble-assistant")).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await expect(page.locator(".msg-bubble-assistant")).toHaveCSS("border-top-width", "0px");
  const user = (await page.locator(".msg-bubble-user").boundingBox())!;
  const log = (await page.locator(".chat-thread-inner").boundingBox())!;
  expect(Math.abs(user.x + user.width - (log.x + log.width))).toBeLessThanOrEqual(2);
  await page.getByRole("button", { name: "Chưa chính xác" }).click();
  await page.getByRole("button", { name: "Hủy" }).click();
  await expect(page.getByLabel("Góp ý thêm (tùy chọn)")).toHaveCount(0);
});
```

- [ ] **Step 2:** Chạy `npx playwright test tests/chat.spec.ts` → các test mới/đã sửa FAIL.
- [ ] **Step 3: Viết `MessageActions.tsx`:**
  - `div.msg-actions` gồm nút icon "Sao chép câu trả lời" (`CopyIcon`; sau khi thành công đổi sang `CheckIcon` trong 2000ms) và `span.copy-status[role=status]` với nội dung "Đã sao chép" hoặc "Không sao chép được". Khi `navigator.clipboard?.writeText` không có hoặc bị reject thì báo thất bại. Dọn `setTimeout` khi unmount.
  - Hai nút ngón cái `aria-label` "Hữu ích"/"Chưa chính xác", có `aria-pressed`, chỉ hiện khi `!streaming && backendMessageId`, disabled khi đã có `feedbackRating`.
  - Bấm ngón cái mở `div.feedback-panel[role=group][aria-label="Gửi phản hồi"]` (`pendingRating` state) gồm `label.consent-toggle` chứa checkbox "Đồng ý lưu góp ý ẩn danh (không lưu nội dung câu hỏi)" (`checked={consent}`), `input.feedback-comment-input` `aria-label="Góp ý thêm (tùy chọn)"` `maxLength={500}`, nút "Gửi phản hồi" (gọi `onFeedback(id, pendingRating, comment || null)`, xong thì đóng panel) và nút "Hủy".
  - `p.feedback-status` phải render **bên ngoài `div.feedback-panel`** (anh em phía dưới) để thông báo thành công/lỗi vẫn hiển thị sau khi bấm `"Gửi phản hồi"` đóng panel; giữ nguyên quy tắc class cũ.
  - Nút sao chép chỉ hiện khi không stream và `content` khác rỗng.
- [ ] **Step 4: Sửa `MessageBubble.tsx`:**
  - Nhãn vai trò chuyển sang `span.sr-only`; `tag-refused` vẫn hiển thị.
  - Assistant: `.msg-bubble-assistant` không nền, không viền, không padding ngang. User: `.msg-bubble-user` nền `--color-user-bubble`, chữ `--color-ink`, bo `--radius-bubble`, padding `10px 16px`, `max-width: 85%`, `white-space: pre-wrap`, căn phải.
  - Trạng thái chờ: `span.typing-dots` (3 chấm, animation 1.2s, tắt khi reduced-motion) + chữ "Đang tìm tài liệu và tạo câu trả lời...".
  - Thay `.feedback-bar` bằng `MessageActions`.
  - `ChatWindow` truyền `consent`/`setConsent` xuống và xóa ô đồng ý khỏi composer.
- [ ] **Step 5: Sửa `SourceList.tsx` và `CitationDrawer.tsx`:**
  - Chip nguồn 1 dòng (cao 30px, 45px dưới 768px; tiêu đề cắt "…" tối đa 260px; badge `[n]` mono 12px; "liên quan" có viền đứt). Tên truy cập vẫn chứa tiêu đề.
  - Drawer: nút đóng là icon `CloseIcon` với `aria-label="Đóng"` (40px, 45px dưới 1100px). Desktop là panel `--drawer-w`, nền `--color-surface`, viền trái, cuộn riêng, trượt vào 240ms. Dưới 1100px là bottom sheet: `.modal-card` bo `16px 16px 0 0`, `max-height: 85dvh`, neo đáy.
- [ ] **Step 6: Viết CSS `markdown.css`:** heading `Newsreader` 20/18px; bảng viền `--color-border`, header nền `--color-surface-alt`; nút trích dẫn `[n]` là pill 11px nền `--color-primary-soft`, chữ `--color-primary`; khoảng cách đoạn 0.75em; danh sách thụt 1.25em.
- [ ] **Step 7: Kiểm chứng:** `npx playwright test` → toàn bộ pass; `npx tsc --noEmit` → 0.
- [ ] **Step 8: Commit** `feat(ui): Claude-style messages with copy, feedback panel, compact sources and side panel`.

---

### Task 8: Công cụ GPA theo theme mới

**Files:**
- Modify: `web/src/styles/calc.css`, `web/src/components/CalcForm.tsx` (chỉ className bao ngoài nếu cần)
- Test: `web/tests/shell.spec.ts`

**Interfaces:**
- Consumes: token (Task 3)
- Produces: không đổi API của `CalcForm`.

- [ ] **Step 1: Viết test lỗi:**

```ts
test("calc_view_follows_dark_theme_tokens", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  const [surface, sectionBg, inputBg, inputColor] = await page.evaluate(() => {
    const cs = getComputedStyle(document.documentElement);
    const sec = document.querySelector(".calc-section")!;
    const inp = document.querySelector("#panel-calc input")!;
    return [cs.getPropertyValue("--color-surface").trim(), getComputedStyle(sec).backgroundColor,
      getComputedStyle(inp).backgroundColor, getComputedStyle(inp).color];
  });
  expect(sectionBg).toBe(hexToRgb(surface));
  expect(inputBg).not.toBe("rgb(255, 255, 255)");
  expect(inputColor).toBe("rgb(242, 240, 232)");
  const width = (await page.locator(".calc-workbench").boundingBox())!.width;
  expect(width).toBeLessThanOrEqual(1040);
});
```

- [ ] **Step 2:** Chạy `npx playwright test tests/shell.spec.ts -g calc_view` → FAIL.
- [ ] **Step 3: Sửa `calc.css`:**
  - `.calc-workbench` `max-width: 1040px; margin-inline: auto`.
  - Section nền `--color-surface`, viền `--color-border`, bo 14px.
  - Input/select/textarea dùng chung quy tắc `background: var(--color-surface); color: var(--color-ink); border-color: var(--color-border-strong)`.
  - Bảng, thước GPA, badge dùng token status.
  - `.notice-box.notice-info` của calc dùng `--color-info-*`.
  - Giữ nguyên mọi kích thước đang được test (tick tuyến tính, ≥44px trên mobile, sticky summary).
- [ ] **Step 4: Kiểm chứng:**
  - `npx playwright test` → toàn bộ pass.
  - `Select-String -Path src/styles/*.css -Pattern '#[0-9a-fA-F]{3,8}\b|rgba?\('` → không có kết quả.
  - `npx tsc --noEmit` → 0.
- [ ] **Step 5: Commit** `feat(ui): theme-aware GPA and scholarship workbench`.

---

### Task 9: Vòng hoàn thiện (impeccable), ảnh chụp, kiểm chứng và review

**Files:**
- Modify: `web/src/styles/*.css` (chỉ khi checklist phát hiện lỗi)
- Create: `web/scripts/capture-screenshots.mjs`
- Refresh/Create: `docs/screenshots/{chat-empty-desktop,chat-desktop,chat-dark,calc-desktop,chat-mobile,nav-mobile}.png`
- Test: `web/tests/shell.spec.ts`

- [ ] **Step 1: Viết test lỗi:**

```ts
test("keyboard_focus_ring_visible_and_reduced_motion_disables_transitions", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").focus();
  await page.keyboard.press("Shift+Tab");
  const outline = await page.evaluate(() => getComputedStyle(document.activeElement!).outlineStyle);
  expect(outline).not.toBe("none");
  const dur = await page.evaluate(() => getComputedStyle(document.querySelector(".app-sidebar")!).transitionDuration);
  expect(dur.split(",").every((d) => parseFloat(d) === 0)).toBe(true);
});
test("no_console_errors_across_core_flows_in_both_themes", async ({ page }) => {
  // gom console error + pageerror; với mỗi colorScheme: goto, mở/đóng thu gọn sidebar,
  // đổi tab calc rồi về chat, bấm 1 chip; cuối cùng expect cả 2 mảng rỗng
});
```

- [ ] **Step 2:** Chạy → sửa CSS cho đến khi pass. Trong `@media (prefers-reduced-motion: reduce)` đặt `transition-duration: 0s !important; animation: none !important` cho `*`.
- [ ] **Step 3: Rà checklist impeccable** trên `npm run dev` ở 1440×900, 1100×640, 768×1024, 390×844, 320×568, mỗi kích thước kiểm tra cả sáng và tối. Sửa ngay khi phát hiện:
  - Mọi khoảng cách thuộc thang 4/8/12/16/20/24/32.
  - Cỡ chữ chỉ thuộc thang 12/13/14/16/18/26/34.
  - Không có viền đôi (viền thẻ chồng viền cột).
  - Hover chỉ nằm trong `(hover: hover)`.
  - Trạng thái disabled có tương phản icon ≥3:1.
  - Trạng thái trống của "Gần đây" và của cột chat trông có chủ đích.
  - Bảng Markdown rộng cuộn ngang trong khung riêng, không làm tràn trang.
  - Panel nguồn mở thì cột chat vẫn ≥480px ở 1100px.
- [ ] **Step 4: Tạo `web/scripts/capture-screenshots.mjs`:**
  - Chuyển từ script scratch cũ; dùng `import { chromium } from "@playwright/test"`; `BASE_URL` từ `process.env.BASE_URL ?? "http://127.0.0.1:3000"`; ghi ra `../docs/screenshots` qua `path.resolve(import.meta.dirname, "../../docs/screenshots")`.
  - Chụp 6 ảnh trong danh sách Files: sáng 1440×900 (trống, và có hội thoại + panel nguồn), tối 1440×900 (`colorScheme: "dark"`, có hội thoại), calc 1440×900, mobile 390×844 (có hội thoại; và menu mở).
  - Ném lỗi nếu có tràn ngang hoặc console error, in `SCREENSHOTS_CAPTURED_OK`.
- [ ] **Step 5: Kiểm chứng toàn bộ (thứ tự bắt buộc), trong `web/`:**

```powershell
node --test tests/markdown.test.ts tests/preferences.test.ts tests/conversations.test.ts   # tất cả pass
npx tsc --noEmit                                                                            # exit 0
npx playwright test                                                                         # tất cả pass
npm run build                                                                               # exit 0, có .next/standalone/server.js
Copy-Item -Recurse -Force .next/static .next/standalone/.next/static
$env:PORT="3000"; $env:HOSTNAME="127.0.0.1"
$proc = Start-Process node -ArgumentList ".next/standalone/server.js" -PassThru -WindowStyle Hidden
node scripts/capture-screenshots.mjs                                                        # SCREENSHOTS_CAPTURED_OK
Stop-Process -Id $proc.Id
```

  Sau đó, tại thư mục gốc repo: `git diff --stat main -- src rules eval data pyproject.toml uv.lock` → rỗng. Kiểm tra cổng 3000 không còn LISTEN.
- [ ] **Step 6: Xem từng ảnh bằng mắt** (đọc file PNG). Đối chiếu với spec 4.x: disclaimer là dòng nhỏ dưới composer, không còn dải tối; lời chào ở giữa; theme tối đúng màu.
- [ ] **Step 7: Commit** `chore(ui): polish pass, screenshot script, refreshed screenshots`.
- [ ] **Step 8: Review cả nhánh** bằng superpowers:requesting-code-review, dùng reviewer độc lập read-only với base là `main`. Sửa mọi mức Critical/Important/Minor và lặp lại cho đến khi đạt **APPROVE 0/0/0**.
- [ ] **Step 9:** Dùng superpowers:finishing-a-development-branch, báo kết quả cho người dùng và **chờ quyết định** merge/PR.
