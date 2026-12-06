import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const { parseInlineTokens, parseMarkdownBlocks } = require(
  "../src/lib/markdown.ts",
) as typeof import("../src/lib/markdown");

test("parses headings, paragraphs, blockquotes, unordered and ordered lists", () => {
  const src = [
    "### Điều 9. Xếp loại học lực",
    "",
    "Sinh viên được xếp loại theo **GPA học kỳ**.",
    "",
    "> Mức Xuất sắc từ 3.60 trở lên.",
    "",
    "- Học bổng mức *Giỏi* từ 3.20",
    "- Học bổng mức Khá từ 2.50",
    "",
    "1. Đăng ký tối thiểu 12 tín chỉ",
    "2. Không có học phần dưới ngưỡng",
  ].join("\n");

  const blocks = parseMarkdownBlocks(src, 2);
  assert.equal(blocks[0]?.type, "heading");
  if (blocks[0]?.type === "heading") {
    assert.equal(blocks[0].level, 3);
  }
  assert.equal(blocks[1]?.type, "paragraph");
  assert.equal(blocks[2]?.type, "blockquote");
  assert.equal(blocks[3]?.type, "list");
  if (blocks[3]?.type === "list") {
    assert.equal(blocks[3].ordered, false);
    assert.equal(blocks[3].items.length, 2);
  }
  assert.equal(blocks[4]?.type, "list");
  if (blocks[4]?.type === "list") {
    assert.equal(blocks[4].ordered, true);
    assert.equal(blocks[4].items.length, 2);
  }
});

test("parses gfm tables with header and body rows", () => {
  const src = [
    "| Mức | GPA | ĐRL |",
    "| :--- | :---: | ---: |",
    "| Xuất sắc | **3.60** | 90 |",
    "| Giỏi [1] | 3.20 | 80 |",
  ].join("\n");

  const blocks = parseMarkdownBlocks(src, 2);
  assert.equal(blocks.length, 1);
  const table = blocks[0];
  assert.equal(table?.type, "table");
  if (table?.type === "table") {
    assert.equal(table.headers.length, 3);
    assert.equal(table.rows.length, 2);
    assert.deepEqual(table.rows[0]?.[1], [{ type: "bold", children: [{ type: "text", text: "3.60" }] }]);
    assert.deepEqual(table.rows[1]?.[0], [
      { type: "text", text: "Giỏi " },
      { type: "citation", index: 1 },
    ]);
  }
});

test("parses bold, italic, inline code, and valid inline citations recursively inside bold and tables", () => {
  const tokens = parseInlineTokens("Theo **Điều 9 [1]** và *mục `a`* [2].", 2);
  assert.deepEqual(tokens, [
    { type: "text", text: "Theo " },
    {
      type: "bold",
      children: [
        { type: "text", text: "Điều 9 " },
        { type: "citation", index: 1 },
      ],
    },
    { type: "text", text: " và " },
    {
      type: "italic",
      children: [
        { type: "text", text: "mục " },
        { type: "code", text: "a" },
      ],
    },
    { type: "text", text: " " },
    { type: "citation", index: 2 },
    { type: "text", text: "." },
  ]);
});

test("does not convert citations inside inline code or out-of-range / leading-zero markers", () => {
  const tokens = parseInlineTokens("Giữ `[1]`, [0], [01], [99], [2025], nhưng nhận [1].", 2);
  assert.deepEqual(tokens, [
    { type: "text", text: "Giữ " },
    { type: "code", text: "[1]" },
    { type: "text", text: ", [0], [01], [99], [2025], nhưng nhận " },
    { type: "citation", index: 1 },
    { type: "text", text: "." },
  ]);
});

test("sanitizes markdown links allowing only http/https and downgrading javascript/data links to plain text", () => {
  const tokens = parseInlineTokens(
    "Xem [QĐ 336](https://ctuet.edu.vn/qd336.pdf) hoặc [bấm đây](javascript:alert(1)) hay [data](data:text/html,hi).",
    0,
  );
  assert.deepEqual(tokens, [
    { type: "text", text: "Xem " },
    { type: "link", text: "QĐ 336", href: "https://ctuet.edu.vn/qd336.pdf" },
    { type: "text", text: " hoặc bấm đây hay data." },
  ]);
});

test("handles incomplete streaming markdown (**bold, *italic, backtick) gracefully without dropping text", () => {
  const tokens = parseInlineTokens("Đang gõ **chưa đóng và *nghiêng và `mã", 1);
  assert.deepEqual(tokens, [{ type: "text", text: "Đang gõ **chưa đóng và *nghiêng và `mã" }]);
});

test("clamps leading h4 heading to level 3 until an h3 has appeared", () => {
  const src = ["#### Mục nhỏ đầu tiên", "", "#### Mục con tiếp theo"].join("\n");
  const blocks = parseMarkdownBlocks(src, 0);
  assert.equal(blocks[0]?.type, "heading");
  assert.equal(blocks[1]?.type, "heading");
  if (blocks[0]?.type === "heading" && blocks[1]?.type === "heading") {
    assert.equal(blocks[0].level, 3);
    assert.equal(blocks[1].level, 4);
  }
});
