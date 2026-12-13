import fs from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";

const BASE_URL = process.env.BASE_URL ?? "http://127.0.0.1:3000";
const OUT_DIR = path.resolve(import.meta.dirname, "../../docs/screenshots");

function buildSseBody(events) {
  return events.map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`).join("");
}

function attachErrorListeners(page, consoleErrors, pageErrors) {
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("pageerror", (err) => pageErrors.push(err.message));
}

async function assertNoOverflow(page, label) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  if (overflow) {
    throw new Error(`Horizontal overflow detected on ${label}`);
  }
}

async function installScholarshipChatRoute(page) {
  await page.route("**/chat/stream", async (route) => {
    const answer = [
      "### Điều kiện xét học bổng KKHT (Đại học chính quy)",
      "",
      "Theo **Điều 2 và Điều 3 QĐ 447/QĐ-ĐHKTCN** [1], sinh viên cần đáp ứng đồng thời:",
      "",
      "- Đăng ký tối thiểu **12 tín chỉ** trong học kỳ chính",
      "- Không có học phần thi lần 1 dưới **5.0** (hệ 10) hoặc dưới **1.5** (hệ 4)",
      "- Không bị kỷ luật từ mức khiển trách trở lên",
      "",
      "| Mức học bổng | GPA học kỳ | Điểm rèn luyện (QĐ 342) |",
      "| --- | --- | --- |",
      "| Xuất sắc | ≥ 3.60 | ≥ 90 [2] |",
      "| Giỏi | ≥ 3.20 | ≥ 80 [2] |",
      "| Khá | ≥ 2.50 | ≥ 65 [2] |",
    ].join("\n");

    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: answer } },
        {
          event: "sources",
          data: {
            sources: [
              {
                doc_id: "hb-quy-dinh-cap-hoc-bong-khuyen-khich-hoc-tap-khen",
                title: "Quy định cấp học bổng khuyến khích học tập (QĐ 447/2025)",
                article: "Điều 2, Điều 3",
                page: 2,
                source_url: "https://ctuet.edu.vn/hb-447.pdf",
                snippet:
                  "Điều 2. Tiêu chuẩn xét cấp học bổng KKHT: Sinh viên học kỳ chính đăng ký tối thiểu 12 tín chỉ, điểm trung bình học kỳ từ Khá (2.50) trở lên và không có học phần dưới 5.0 (hệ 10) hoặc 1.5 (hệ 4).",
                cited: true,
              },
              {
                doc_id: "qc-huong-dan-thuc-hien-quy-trinh-danh-gia-ket-qua-r",
                title: "Hướng dẫn đánh giá kết quả rèn luyện (QĐ 342/2025)",
                article: "Điều 9 khoản 2",
                page: 5,
                source_url: "https://ctuet.edu.vn/rl-342.pdf",
                snippet:
                  "Điều 9 khoản 2. Phân loại kết quả rèn luyện: Từ 90–100 đạt Xuất sắc; từ 80–89 đạt Tốt; từ 65–79 đạt Khá.",
                cited: true,
              },
            ],
          },
        },
        {
          event: "done",
          data: { session_id: "demo-sess-1", message_id: "demo-msg-1", refused: false },
        },
      ]),
    });
  });
}

async function installCalcRoutes(page) {
  await page.route("**/tools/gpa", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        gpa4: 3.4,
        total_credits: 6,
        classification: "Giỏi",
        breakdown: [
          { name: "Giải tích 1", credits: 3, letter: "A", point4: 3.8, counted: true },
          { name: "Cấu trúc dữ liệu", credits: 3, letter: "B", point4: 3.0, counted: true },
          {
            name: "Giáo dục thể chất 1",
            credits: 1,
            letter: "B",
            point4: 3.0,
            counted: false,
            reason: "excluded_category",
          },
        ],
      }),
    });
  });
  await page.route("**/tools/scholarship", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        eligible: true,
        tier: "Giỏi",
        reasons: [
          "GPA học kỳ 3.40 đạt mức Giỏi (>= 3.20).",
          "Điểm rèn luyện 85 đạt mức Tốt (>= 80).",
          "Đăng ký 15 tín chỉ học kỳ chính (>= 12 TC), không có môn dưới ngưỡng.",
        ],
      }),
    });
  });
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const browser = await chromium.launch();
  const consoleErrors = [];
  const pageErrors = [];

  try {
    // 1. Desktop Light: Empty state, Active chat + CitationDrawer, Calc workbench
    const ctxDesktop = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      colorScheme: "light",
    });
    const page = await ctxDesktop.newPage();
    attachErrorListeners(page, consoleErrors, pageErrors);
    await installScholarshipChatRoute(page);
    await installCalcRoutes(page);

    await page.goto(BASE_URL, { waitUntil: "networkidle" });
    await page.evaluate(() => document.fonts.ready);
    await assertNoOverflow(page, "chat-empty-desktop");
    await page.screenshot({ path: path.join(OUT_DIR, "chat-empty-desktop.png") });

    await page.getByLabel("Chọn khóa").selectOption("2025");
    await page
      .getByLabel("Câu hỏi của bạn")
      .fill("Điều kiện xét học bổng KKHT theo QĐ 447/2025?");
    await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
    await page.getByRole("button", { name: "Xem nguồn [1]" }).waitFor({ state: "visible" });
    await page.getByRole("button", { name: "Xem nguồn [1]" }).click();
    await page.getByRole("dialog").waitFor({ state: "visible" });
    await page.waitForTimeout(300);

    await assertNoOverflow(page, "chat-desktop");
    await page.screenshot({ path: path.join(OUT_DIR, "chat-desktop.png") });

    await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
    await page.getByLabel("Tên học phần 1").fill("Giải tích 1");
    await page.getByLabel("Số tín chỉ 1").fill("3");
    await page.getByLabel("Điểm hệ 10 1").fill("8.5");

    await page.getByRole("button", { name: "Thêm học phần" }).click();
    await page.getByLabel("Tên học phần 2").fill("Cấu trúc dữ liệu");
    await page.getByLabel("Số tín chỉ 2").fill("3");
    await page.getByLabel("Điểm hệ 10 2").fill("7.4");

    await page.getByRole("button", { name: "Thêm học phần" }).click();
    await page.getByLabel("Tên học phần 3").fill("Giáo dục thể chất 1");
    await page.getByLabel("Số tín chỉ 3").fill("1");
    await page.getByLabel("Điểm hệ 10 3").fill("7.0");
    await page.getByLabel("Loại học phần 3").selectOption("gdtc");

    await page.getByRole("button", { name: "Tính GPA" }).click();
    await page.getByText("3.40").waitFor({ state: "visible" });
    await page.getByRole("button", { name: "Kiểm tra học bổng" }).click();
    await page.getByText("Đủ điều kiện — Mức Giỏi").waitFor({ state: "visible" });
    await page.evaluate(() => {
      const region = document.querySelector(".calc-scroll-region");
      if (region) region.scrollTop = 0;
    });
    await page.waitForTimeout(200);

    await assertNoOverflow(page, "calc-desktop");
    await page.screenshot({ path: path.join(OUT_DIR, "calc-desktop.png") });
    await ctxDesktop.close();

    // 2. Desktop Dark (1440x900, active chat with actions & sources visible)
    const ctxDark = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      colorScheme: "dark",
    });
    const darkPage = await ctxDark.newPage();
    attachErrorListeners(darkPage, consoleErrors, pageErrors);
    await installScholarshipChatRoute(darkPage);

    await darkPage.goto(BASE_URL, { waitUntil: "networkidle" });
    await darkPage.evaluate(() => document.fonts.ready);
    await darkPage.getByLabel("Chọn khóa").selectOption("2025");
    await darkPage
      .getByLabel("Câu hỏi của bạn")
      .fill("Điều kiện xét học bổng KKHT theo QĐ 447/2025?");
    await darkPage.getByRole("button", { name: "Gửi câu hỏi" }).click();
    await darkPage.getByRole("button", { name: "Hữu ích" }).waitFor({ state: "visible" });
    await darkPage.waitForTimeout(250);

    await assertNoOverflow(darkPage, "chat-dark");
    await darkPage.screenshot({ path: path.join(OUT_DIR, "chat-dark.png") });
    await ctxDark.close();

    // 3. Mobile Light (390x844, active chat + mobile drawer open)
    const ctxMobile = await browser.newContext({
      viewport: { width: 390, height: 844 },
      colorScheme: "light",
    });
    const mobPage = await ctxMobile.newPage();
    attachErrorListeners(mobPage, consoleErrors, pageErrors);

    await mobPage.route("**/chat/stream", async (route) => {
      await route.fulfill({
        status: 200,
        headers: { "content-type": "text/event-stream; charset=utf-8" },
        body: buildSseBody([
          {
            event: "token",
            data: {
              text: "Theo **Điều 9 QĐ 336/2025** [1], GPA **≥ 3.60** xếp loại **Xuất sắc**.",
            },
          },
          {
            event: "sources",
            data: {
              sources: [
                {
                  doc_id: "qc-336",
                  title: "Quy chế đào tạo 2025",
                  article: "Điều 9",
                  page: 10,
                  source_url: "https://ctuet.edu.vn/qc-336.pdf",
                  snippet: "Từ 3.60 đến 4.00 xếp loại Xuất sắc.",
                  cited: true,
                },
              ],
            },
          },
          { event: "done", data: { session_id: "m1", message_id: "m-msg-1", refused: false } },
        ]),
      });
    });

    await mobPage.goto(BASE_URL, { waitUntil: "networkidle" });
    await mobPage.evaluate(() => document.fonts.ready);
    await mobPage.getByLabel("Câu hỏi của bạn").fill("GPA bao nhiêu xếp loại Xuất sắc?");
    await mobPage.getByRole("button", { name: "Gửi câu hỏi" }).click();
    await mobPage.getByRole("button", { name: "Hữu ích" }).waitFor({ state: "visible" });
    await mobPage.evaluate(() => window.scrollTo(0, 0));
    await mobPage.waitForTimeout(250);

    await assertNoOverflow(mobPage, "chat-mobile");
    await mobPage.screenshot({ path: path.join(OUT_DIR, "chat-mobile.png") });

    await mobPage.getByRole("button", { name: "Mở menu" }).click();
    await mobPage.getByRole("tab", { name: "Tính GPA & Học bổng" }).waitFor({ state: "visible" });
    await mobPage.waitForTimeout(300);

    await assertNoOverflow(mobPage, "nav-mobile");
    await mobPage.screenshot({ path: path.join(OUT_DIR, "nav-mobile.png") });
    await ctxMobile.close();

    if (consoleErrors.length > 0 || pageErrors.length > 0) {
      throw new Error(
        `Browser errors: console=${JSON.stringify(consoleErrors)}, page=${JSON.stringify(pageErrors)}`,
      );
    }
    console.log("SCREENSHOTS_CAPTURED_OK");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
