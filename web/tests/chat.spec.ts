import { expect, test } from "@playwright/test";

function buildSseBody(events: Array<{ event: string; data: unknown }>): string {
  return events
    .map((item) => `event: ${item.event}\ndata: ${JSON.stringify(item.data)}\n\n`)
    .join("");
}

test("renders_streamed_answer_and_sources", async ({ page }) => {
  await page.route("**/chat/stream", async (route) => {
    const body = buildSseBody([
      { event: "token", data: { text: "Theo Điều 9 [1], " } },
      { event: "token", data: { text: "GPA >= 3.60 xếp loại Xuất sắc." } },
      {
        event: "sources",
        data: {
          sources: [
            {
              doc_id: "qc-336",
              title: "Quy chế đào tạo trình độ đại học 2025",
              article: "Điều 9",
              page: 10,
              source_url: "https://ctuet.edu.vn/qc-336.pdf",
              snippet: "Điều 9: Từ 3.60 đến 4.00 xếp loại Xuất sắc.",
              cited: true,
            },
            {
              doc_id: "hb-447",
              title: "Quy định học bổng KKHT 2025",
              article: "Điều 2",
              page: 2,
              source_url: "javascript:alert(1)",
              snippet: "Điều kiện xét học bổng khuyến khích học tập.",
              cited: false,
            },
          ],
        },
      },
      {
        event: "done",
        data: { session_id: "sess-1", message_id: "msg-101", refused: false },
      },
    ]);
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body,
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("GPA bao nhiêu đạt loại Xuất sắc?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByText("Theo Điều 9 [1], GPA >= 3.60 xếp loại Xuất sắc.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Quy chế đào tạo trình độ đại học 2025/ })).toBeVisible();
  const relatedChip = page.getByRole("button", { name: /Quy định học bổng KKHT 2025/ });
  await expect(relatedChip).toContainText("liên quan");

  await page.getByRole("button", { name: /Quy chế đào tạo trình độ đại học 2025/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("Điều 9: Từ 3.60 đến 4.00 xếp loại Xuất sắc.");
  await expect(dialog.getByRole("link", { name: /Mở tài liệu gốc/ })).toHaveAttribute(
    "href",
    "https://ctuet.edu.vn/qc-336.pdf",
  );
  await dialog.getByRole("button", { name: "Đóng" }).click();
  await expect(dialog).toBeHidden();

  await relatedChip.click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("link")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Đóng" }).click();
  await expect(dialog).toBeHidden();
});

test("shows_reference_only_disclaimer_always", async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => pageErrors.push(err.message));

  await page.goto("/");
  const brandImg = page.locator(".brand-crest img");
  await expect(brandImg).toBeVisible();
  const logoLoaded = await brandImg.evaluate(
    (el) => el instanceof HTMLImageElement && el.complete && el.naturalWidth > 0,
  );
  expect(logoLoaded).toBe(true);

  const disclaimer =
    "Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường";
  await expect(page.getByText(disclaimer)).toBeVisible();

  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(page.getByText(disclaimer)).toBeVisible();

  await page.getByRole("tab", { name: "Hỏi đáp quy chế" }).click();
  await expect(page.getByText(disclaimer)).toBeVisible();

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("calc_form_posts_to_tools_endpoint_not_chat", async ({ page }) => {
  let chatCalls = 0;
  let gpaCalls = 0;
  let scholarshipCalls = 0;

  await page.route("**/chat*", async (route) => {
    chatCalls += 1;
    await route.abort();
  });
  await page.route("**/tools/gpa", async (route) => {
    gpaCalls += 1;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        gpa4: 3.8,
        total_credits: 3,
        classification: "Xuất sắc",
        breakdown: [
          {
            name: "Giải tích 1",
            credits: 3,
            rounded_score10: 8.5,
            letter: "A",
            point4: 3.8,
            counted: true,
          },
        ],
      }),
    });
  });
  await page.route("**/tools/scholarship", async (route) => {
    scholarshipCalls += 1;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        eligible: true,
        tier: "Giỏi",
        reasons: ["Đạt đủ điều kiện học bổng loại Giỏi."],
      }),
    });
  });

  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();

  await page.getByLabel("Tên học phần 1").fill("Giải tích 1");
  await page.getByLabel("Số tín chỉ 1").fill("3");
  await page.getByLabel("Điểm hệ 10 1").fill("8.5");

  await page.getByRole("button", { name: "Tính GPA" }).click();
  await expect(page.getByText("3.80")).toBeVisible();
  await expect(page.getByText("Xuất sắc")).toBeVisible();

  await page.getByLabel("Điểm rèn luyện (0–100)").fill("85");
  await page.getByLabel("Số tín chỉ đăng ký học kỳ").fill("15");
  await page.getByRole("button", { name: "Kiểm tra học bổng" }).click();
  await expect(page.getByText(/Đủ điều kiện.*Giỏi/)).toBeVisible();

  expect(chatCalls).toBe(0);
  expect(gpaCalls).toBe(1);
  expect(scholarshipCalls).toBe(1);
});

test("shows_form_vs_chat_privacy_notices", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByText(
      "Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý",
    ),
  ).toBeVisible();

  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(
    page.getByText(
      "Số liệu trong biểu mẫu chỉ được xử lý trên máy chủ của dự án và không lưu lại",
    ),
  ).toBeVisible();
});

test("consent_checkbox_default_off", async ({ page }) => {
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Sinh viên xem Điều 9." } },
        { event: "sources", data: { sources: [] } },
        {
          event: "done",
          data: { session_id: "sess-consent", message_id: "msg-consent", refused: false },
        },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều 9?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await page.getByRole("button", { name: "Hữu ích" }).click();

  const consentCheckbox = page.getByLabel(/Đồng ý lưu góp ý ẩn danh/i);
  await expect(consentCheckbox).not.toBeChecked();
});

test("cohort_select_sent_with_chat_request", async ({ page }) => {
  const capturedBodies: Array<Record<string, unknown>> = [];
  await page.route("**/chat/stream", async (route) => {
    capturedBodies.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Áp dụng theo QĐ 336/2025 cho khóa 2025 [1]." } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: "sess-c", message_id: "msg-c", refused: false } },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Chọn khóa").selectOption("2025");
  await page.getByLabel("Câu hỏi của bạn").fill("Thang điểm GPA khóa 2025?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByText("Áp dụng theo QĐ 336/2025 cho khóa 2025 [1].")).toBeVisible();
  expect(capturedBodies[0]?.cohort).toBe(2025);
});

test("feedback_button_sends_request", async ({ page }) => {
  const chatPayloads: Array<Record<string, unknown>> = [];
  const feedbackPayloads: Array<Record<string, unknown>> = [];
  await page.route("**/chat/stream", async (route) => {
    chatPayloads.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Sinh viên xem Điều 9." } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: "sess-fb", message_id: "msg-fb-9", refused: false } },
      ]),
    });
  });
  await page.route("**/feedback", async (route) => {
    feedbackPayloads.push(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ recorded: true, message_id: "msg-fb-9" }),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều 9 quy định gì?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Sinh viên xem Điều 9.")).toBeVisible();
  expect(chatPayloads[0]?.consent).toBe(false);

  await page.getByRole("button", { name: "Hữu ích" }).click();
  await page.getByLabel(/Đồng ý lưu góp ý ẩn danh/i).check();
  await page.getByLabel("Góp ý thêm (tùy chọn)").fill("Trả lời đúng trọng tâm");
  await page.getByRole("button", { name: "Gửi phản hồi" }).click();

  await expect(page.getByText("Đã ghi nhận phản hồi.")).toBeVisible();
  expect(feedbackPayloads[0]).toEqual({
    message_id: "msg-fb-9",
    rating: "up",
    comment: "Trả lời đúng trọng tâm",
    consent: true,
  });
  expect(feedbackPayloads[0]).not.toHaveProperty("question");
});

test("responsive_mobile_layout_has_no_overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const hasHorizontalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(hasHorizontalOverflow).toBe(false);
});

test("calc_form_displays_excluded_and_superseded_status", async ({ page }) => {
  await page.route("**/tools/gpa", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        gpa4: 3.8,
        total_credits: 3,
        classification: "Xuất sắc",
        breakdown: [
          { name: "Giải tích 1", credits: 3, letter: "A", point4: 3.8, counted: true },
          {
            name: "Giáo dục thể chất 1",
            credits: 1,
            letter: "B",
            point4: 3.0,
            counted: false,
            reason: "excluded_category",
          },
          {
            name: "Toán rời rạc",
            credits: 3,
            letter: "C",
            point4: 2.0,
            counted: false,
            reason: "superseded_retake",
          },
        ],
      }),
    });
  });

  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await page.getByLabel("Tên học phần 1").fill("Giải tích 1");
  await page.getByLabel("Số tín chỉ 1").fill("3");
  await page.getByLabel("Điểm hệ 10 1").fill("8.5");
  await page.getByRole("button", { name: "Tính GPA" }).click();

  await expect(page.getByRole("cell", { name: "Loại trừ" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Học lại (bỏ qua)" })).toBeVisible();
});

test("reset_during_stream_aborts_without_error_banner", async ({ page }) => {
  await page.addInitScript(() => {
    const origFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/chat/stream")) {
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("signal is aborted without reason", "AbortError"));
          });
        });
      }
      return origFetch(input, init);
    };
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Hỏi quy chế đang stream?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByRole("button", { name: "Dừng trả lời" })).toBeVisible();

  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await page.waitForTimeout(150);
  await expect(page.locator(".error-banner")).toHaveCount(0);
  await expect(page.getByText(/aborted/i)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Gửi câu hỏi" })).toBeVisible();
});

test("handles_crlf_split_across_sse_chunks", async ({ page }) => {
  await page.addInitScript(() => {
    const origFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/chat/stream")) {
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode('event: token\r\ndata: {"text":"Xin "}\r\n\r'));
            setTimeout(() => {
              controller.enqueue(
                encoder.encode(
                  '\nevent: token\r\ndata: {"text":"chào!"}\r\n\r\n' +
                    'event: done\r\ndata: {"session_id":"s1","message_id":"m1","refused":false}\r\n\r\n',
                ),
              );
              controller.close();
            }, 30);
          },
        });
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: { "content-type": "text/event-stream; charset=utf-8" },
          }),
        );
      }
      return origFetch(input, init);
    };
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Test chunk CRLF?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByText("Xin chào!")).toBeVisible();
  await expect(page.getByRole("button", { name: "Hữu ích" })).toBeVisible();
});

test("renders_markdown_tables_lists_and_inline_citation_opens_drawer", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.route("**/chat/stream", async (route) => {
    const mdText = [
      "### Xếp loại học bổng KKHT",
      "",
      "Sinh viên đạt **mức Giỏi** theo [1] (bỏ qua [99]) và không bấm [link](javascript:alert(1)).",
      "",
      "- Đăng ký tối thiểu 12 tín chỉ [2]",
      "- Không có môn dưới 5.0",
      "",
      "| Mức | GPA | ĐRL |",
      "| --- | --- | --- |",
      "| Xuất sắc | 3.60 | 90 |",
      "| Giỏi | 3.20 | 80 |",
    ].join("\n");

    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: mdText } },
        {
          event: "sources",
          data: {
            sources: [
              {
                doc_id: "hb-447",
                title: "Quy chế đào tạo trình độ đại học 2025",
                article: "Điều 2",
                page: 2,
                source_url: "https://ctuet.edu.vn/hb-447.pdf",
                snippet: "Sinh viên học kỳ chính đăng ký tối thiểu 12 tín chỉ.",
                cited: true,
              },
              {
                doc_id: "rl-342",
                title: "Hướng dẫn đánh giá rèn luyện 2025",
                article: "Điều 9",
                page: 5,
                source_url: "https://ctuet.edu.vn/rl-342.pdf",
                snippet: "Điểm rèn luyện từ 80 đến 89 đạt loại Tốt.",
                cited: true,
              },
            ],
          },
        },
        {
          event: "done",
          data: { session_id: "sess-md", message_id: "msg-md", refused: false },
        },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Học bổng KKHT xét thế nào?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByRole("heading", { name: "Xếp loại học bổng KKHT" })).toBeVisible();
  await expect(page.locator(".md-table")).toBeVisible();
  await expect(page.locator(".md-table tbody tr")).toHaveCount(2);
  await expect(page.locator(".md-list li")).toHaveCount(2);
  await expect(page.locator(".md-content a")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /\[99\]/ })).toHaveCount(0);

  // Source chip selector stays unambiguous vs inline [1]
  await expect(page.getByRole("button", { name: /Quy chế đào tạo trình độ đại học 2025/ })).toBeVisible();

  const inlineBtn = page.getByRole("button", { name: "Xem nguồn [1]" });
  await inlineBtn.click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("hb-447");

  await dialog.getByRole("button", { name: "Nguồn [2]" }).click();
  await expect(dialog).toContainText("rl-342");

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(inlineBtn).toBeFocused();

  // Re-open drawer, switch tab -> auto-closes; switch back -> thread persists
  await inlineBtn.click();
  await expect(dialog).toBeVisible();
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(dialog).toBeHidden();
  await page.getByRole("tab", { name: "Hỏi đáp quy chế" }).click();
  await expect(page.getByRole("heading", { name: "Xếp loại học bổng KKHT" })).toBeVisible();
});

test("prompt_chip_prefills_composer_without_sending", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  let streamCalls = 0;
  await page.route("**/chat/stream", async (route) => {
    streamCalls += 1;
    await route.abort();
  });

  await page.goto("/");
  await page.locator(".prompt-chips").getByRole("button", { name: /Học bổng KKHT/ }).click();

  const input = page.getByLabel("Câu hỏi của bạn");
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(/học bổng/i);
  expect(streamCalls).toBe(0);
});

test("new_chat_clears_previous_topic_draft", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto("/");

  await page.locator(".prompt-chips").getByRole("button", { name: /Học bổng KKHT/ }).click();
  const input = page.getByLabel("Câu hỏi của bạn");
  await expect(input).toHaveValue(/học bổng/i);

  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );

  await expect(input).toHaveValue("");
  await expect(input).not.toBeFocused();
});

test("pre_token_stream_error_rolls_back_and_restores_question", async ({ page }) => {
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Hệ thống đang quá tải, vui lòng thử lại sau." }),
    });
  });

  await page.goto("/");
  const input = page.getByLabel("Câu hỏi của bạn");
  await input.fill("Quy chế đóng học phí?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.locator(".error-banner")).toContainText("Hệ thống đang quá tải");
  await expect(input).toHaveValue("Quy chế đóng học phí?");
  await expect(page.locator(".msg-row")).toHaveCount(0);
});

test("ime_composing_enter_does_not_submit_chat", async ({ page }) => {
  let streamCalls = 0;
  await page.route("**/chat/stream", async (route) => {
    streamCalls += 1;
    await route.abort();
  });

  await page.goto("/");
  const input = page.getByLabel("Câu hỏi của bạn");
  await input.fill("Tiếng Việt");
  await input.evaluate((el) => {
    el.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: "Enter",
        isComposing: true,
        bubbles: true,
        cancelable: true,
      }),
    );
  });

  await expect(input).toHaveValue("Tiếng Việt");
  expect(streamCalls).toBe(0);
});

test("calc_form_shows_quick_reference_then_collapses_with_milestone_scale", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.route("**/tools/gpa", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        gpa4: 3.8,
        total_credits: 3,
        classification: "Xuất sắc",
        breakdown: [
          {
            name: "Giải tích 1",
            credits: 3,
            rounded_score10: 8.5,
            letter: "A",
            point4: 3.8,
            counted: true,
          },
        ],
      }),
    });
  });

  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();

  const quickRef = page.locator(".quick-ref-card");
  await expect(quickRef).toBeVisible();
  await expect(quickRef).toContainText("Bảng tra nhanh quy chế CTUT");
  await expect(quickRef).toContainText("QĐ 336/2025");
  await expect(quickRef).toContainText("QĐ 447/2025");
  await expect(quickRef).toContainText("3.8");

  const categoryValues = await page
    .getByLabel("Loại học phần 1")
    .locator("option")
    .evaluateAll((opts) => opts.map((o) => (o as HTMLOptionElement).value));
  expect(categoryValues).toEqual([
    "normal",
    "gdtc",
    "gdqp_an",
    "condition",
    "pass_only",
    "exempt",
  ]);

  await page.getByLabel("Tên học phần 1").fill("Giải tích 1");
  await page.getByLabel("Số tín chỉ 1").fill("3");
  await page.getByLabel("Điểm hệ 10 1").fill("8.5");
  await page.getByRole("button", { name: "Tính GPA" }).click();

  await expect(page.getByText("3.80")).toBeVisible();
  await expect(page.getByText("Xuất sắc")).toBeVisible();
  const meter = page.getByRole("meter");
  await expect(meter).toBeVisible();
  await expect(meter).toHaveAttribute("aria-valuenow", "3.8");

  const details = page.locator(".quick-ref-details");
  await expect(details).toBeVisible();
  await expect(details).not.toHaveAttribute("open", "");
  await details.locator("summary").click();
  await expect(details).toHaveAttribute("open", "");
});

test("quick_reference_renders_scannable_grade_scale_and_scholarship_tiers_without_wrapping", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();

  const quickRef = page.locator(".quick-ref-card");
  await expect(quickRef).toBeVisible();
  await expect(quickRef.locator("h3, h4")).toHaveCount(0);

  const gradeRows = quickRef.locator(".qref-grade-row");
  await expect(gradeRows).toHaveCount(9);
  await expect(gradeRows.first().locator(".qref-letter")).toHaveText("A+");
  await expect(gradeRows.first().locator(".qref-point")).toHaveText("4.0");
  await expect(gradeRows.last().locator(".qref-letter")).toHaveText("F");
  await expect(gradeRows.last().locator(".qref-point")).toHaveText("0.0");

  const rangeHeights = await quickRef
    .locator(".qref-range")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect().height));
  expect(rangeHeights).toHaveLength(9);
  for (const h of rangeHeights) {
    expect(h).toBeGreaterThan(0);
    expect(h).toBeLessThanOrEqual(24);
  }

  const gates = quickRef.locator(".qref-gate");
  await expect(gates).toHaveCount(3);
  await expect(gates.nth(0)).toContainText("≥ 12 TC");
  await expect(gates.nth(1)).toContainText("≥ 5.0 / 1.5");
  await expect(gates.nth(2)).toContainText("Không");

  const tiers = quickRef.locator(".qref-tier-row");
  await expect(tiers).toHaveCount(3);
  await expect(tiers.nth(0)).toContainText("Xuất sắc");
  await expect(tiers.nth(1)).toContainText("Giỏi");
  await expect(tiers.nth(2)).toContainText("Khá");

  const assertNoGateChildOverflow = async () => {
    const gateBoxes = await quickRef.locator(".qref-gate").evaluateAll((els) =>
      els.map((el) => {
        const box = el.getBoundingClientRect();
        const children = Array.from(el.children).map((c) => c.getBoundingClientRect());
        return {
          clientWidth: el.clientWidth,
          scrollWidth: el.scrollWidth,
          overflowsParent: children.some((cb) => cb.left < box.left - 0.5 || cb.right > box.right + 0.5),
        };
      }),
    );
    expect(gateBoxes).toHaveLength(3);
    for (const g of gateBoxes) {
      expect(g.scrollWidth).toBeLessThanOrEqual(g.clientWidth);
      expect(g.overflowsParent).toBe(false);
    }
  };

  await assertNoGateChildOverflow();

  for (const vp of [
    { width: 1100, height: 800 },
    { width: 390, height: 844 },
    { width: 320, height: 568 },
  ]) {
    await page.setViewportSize(vp);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
    const refBox = await quickRef.boundingBox();
    expect(refBox).not.toBeNull();
    expect(refBox!.x + refBox!.width).toBeLessThanOrEqual(vp.width);
    await assertNoGateChildOverflow();
  }
});

test("responsive_narrow_320_and_long_inputs_have_no_overflow", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/");

  const chatOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(chatOverflow).toBe(false);

  await page.getByRole("button", { name: "Mở menu" }).click();
  const tabBox = await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).boundingBox();
  expect(tabBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await page
    .getByLabel("Tên học phần 1")
    .fill("Môn học chuyên ngành cực kỳ dài để kiểm tra tự xuống dòng trên màn hình hẹp 320px không bị tràn ngang");

  const calcOverflow320 = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(calcOverflow320).toBe(false);

  const gpaBtnBox = await page.getByRole("button", { name: "Tính GPA" }).boundingBox();
  expect(gpaBtnBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  await page.setViewportSize({ width: 390, height: 844 });
  const calcOverflow390 = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(calcOverflow390).toBe(false);
});

test("gpa_meter_ticks_match_linear_scale_without_label_overlap", async ({ page }) => {
  await page.route("**/tools/gpa", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        gpa4: 3.4,
        total_credits: 3,
        classification: "Giỏi",
        breakdown: [
          { name: "Giải tích 1", credits: 3, letter: "B+", point4: 3.5, counted: true },
        ],
      }),
    });
  });

  await page.setViewportSize({ width: 1280, height: 860 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await page.getByLabel("Tên học phần 1").fill("Giải tích 1");
  await page.getByLabel("Số tín chỉ 1").fill("3");
  await page.getByLabel("Điểm hệ 10 1").fill("8.2");
  await page.getByRole("button", { name: "Tính GPA" }).click();

  await expect(page.getByText("3.40")).toBeVisible();

  const assertMeterGeometry = async () => {
    const thumbBox = await page.locator(".gpa-meter-thumb").boundingBox();
    const pin320Box = await page.locator('[data-pin="3.20"]').boundingBox();
    const pin360Box = await page.locator('[data-pin="3.60"]').boundingBox();
    expect(thumbBox).not.toBeNull();
    expect(pin320Box).not.toBeNull();
    expect(pin360Box).not.toBeNull();

    const thumbCenter = thumbBox!.x + thumbBox!.width / 2;
    const pin320Center = pin320Box!.x + pin320Box!.width / 2;
    const pin360Center = pin360Box!.x + pin360Box!.width / 2;
    expect(thumbCenter).toBeGreaterThan(pin320Center);
    expect(thumbCenter).toBeLessThan(pin360Center);

    const tickBoxes = await page.locator(".gpa-meter .gpa-tick").evaluateAll((els) =>
      els.map((el) => {
        const r = el.getBoundingClientRect();
        return { text: el.textContent?.trim() ?? "", left: r.left, right: r.right, top: r.top, bottom: r.bottom };
      }),
    );
    expect(tickBoxes).toHaveLength(6);
    for (let i = 0; i < tickBoxes.length; i += 1) {
      for (let j = i + 1; j < tickBoxes.length; j += 1) {
        const a = tickBoxes[i];
        const b = tickBoxes[j];
        const separated = a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;
        expect(separated, `Overlap between "${a.text}" and "${b.text}"`).toBe(true);
      }
    }
  };

  await assertMeterGeometry();

  await page.setViewportSize({ width: 320, height: 568 });
  await assertMeterGeometry();
});

test("compact_modal_traps_focus_and_mobile_touch_targets_meet_44px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream; charset=utf-8",
      body: buildSseBody([
        { event: "token", data: { text: "Xem [1] và [2]." } },
        {
          event: "sources",
          data: {
            sources: [
              {
                doc_id: "doc_super_long_identifier_without_spaces_for_narrow_screens_320px",
                title: "Quy_che_dao_tao_trinh_do_dai_hoc_CTUT_2025_phien_ban_hop_nhat_khong_ngat_tu",
                article: "Điều 9",
                page: 10,
                source_url: "https://ctuet.edu.vn/qc-336.pdf",
                snippet: "Nội dung chi tiết Điều 9.",
                cited: true,
              },
              {
                doc_id: "hb-447",
                title: "Quy định học bổng KKHT 2025",
                article: "Điều 2",
                page: 2,
                source_url: "https://ctuet.edu.vn/hb-447.pdf",
                snippet: "Điều kiện xét học bổng.",
                cited: true,
              },
            ],
          },
        },
        {
          event: "done",
          data: { session_id: "s-mob", message_id: "m-mob", refused: false },
        },
      ]),
    });
  });
  await page.route("**/tools/gpa", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        gpa4: 3.4,
        total_credits: 3,
        classification: "Giỏi",
        breakdown: [{ name: "Giải tích 1", credits: 3, letter: "B+", point4: 3.5, counted: true }],
      }),
    });
  });

  await page.goto("/");
  const topbarBox = await page.locator(".mobile-topbar").boundingBox();
  const menuBox = await page.getByRole("button", { name: "Mở menu" }).boundingBox();
  const topNewChatBox = await page
    .locator(".mobile-topbar")
    .getByRole("button", { name: "Cuộc trò chuyện mới" })
    .boundingBox();
  expect(topbarBox).not.toBeNull();
  expect(menuBox).not.toBeNull();
  expect(topNewChatBox).not.toBeNull();
  expect(menuBox!.height).toBeGreaterThanOrEqual(44);
  expect(topNewChatBox!.height).toBeGreaterThanOrEqual(44);
  expect(menuBox!.y).toBeGreaterThanOrEqual(topbarBox!.y + 3);
  expect(menuBox!.y + menuBox!.height).toBeLessThanOrEqual(topbarBox!.y + topbarBox!.height - 4);
  expect(topNewChatBox!.y).toBeGreaterThanOrEqual(topbarBox!.y + 3);
  expect(topNewChatBox!.y + topNewChatBox!.height).toBeLessThanOrEqual(
    topbarBox!.y + topbarBox!.height - 4,
  );
  await expect(page.locator(".privacy-notice .inline-link")).not.toHaveCSS(
    "display",
    "inline-flex",
  );
  const inlineLinkBox = await page.locator(".privacy-notice .inline-link").boundingBox();
  expect(inlineLinkBox?.height ?? 999).toBeLessThan(28);
  await expect(page.locator(".composer-dock")).toHaveCSS("padding-bottom", "12px");

  const cohortBox = await page.getByLabel("Chọn khóa").boundingBox();
  expect(cohortBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  await page.getByLabel("Câu hỏi của bạn").fill("Học bổng?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByRole("button", { name: "Hữu ích" })).toBeVisible();
  const copyBox = await page.getByRole("button", { name: "Sao chép câu trả lời" }).boundingBox();
  const helpfulBox = await page.getByRole("button", { name: "Hữu ích" }).boundingBox();
  expect(copyBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(copyBox?.width ?? 0).toBeGreaterThanOrEqual(44);
  expect(helpfulBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  await page.getByRole("button", { name: "Hữu ích" }).click();
  const commentBox = await page.getByLabel("Góp ý thêm (tùy chọn)").boundingBox();
  const submitFeedbackBox = await page.getByRole("button", { name: "Gửi phản hồi" }).boundingBox();
  expect(commentBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(submitFeedbackBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  const inlineBtn = page.getByRole("button", { name: "Xem nguồn [1]" });
  await inlineBtn.click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAttribute("aria-modal", "true");
  const modalOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(modalOverflow).toBe(false);

  const closeBtn = dialog.getByRole("button", { name: "Đóng" });
  const tab1Box = await dialog.getByRole("button", { name: "Nguồn [1]" }).boundingBox();
  const tab2Box = await dialog.getByRole("button", { name: "Nguồn [2]" }).boundingBox();
  const closeBox = await closeBtn.boundingBox();
  expect(closeBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(tab1Box?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(tab2Box?.height ?? 0).toBeGreaterThanOrEqual(44);
  if (tab1Box && tab2Box && Math.abs(tab1Box.y - tab2Box.y) < 10) {
    expect(tab2Box.x - (tab1Box.x + tab1Box.width)).toBeGreaterThanOrEqual(8);
  }

  // Click non-focusable snippet -> focus blurs to body, Tab recovers inside modal
  await dialog.locator(".modal-snippet p").click();
  await page.keyboard.press("Tab");
  await expect(closeBtn).toBeFocused();

  await page.keyboard.press("Shift+Tab");
  await expect(dialog.getByRole("link", { name: /Mở tài liệu gốc/ })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(closeBtn).toBeFocused();

  // Backdrop click closes dialog and restores focus
  await page.locator(".modal-backdrop").click({ position: { x: 5, y: 5 } });
  await expect(dialog).toBeHidden();
  await expect(inlineBtn).toBeFocused();

  // Check Calc tab mobile targets & heading sequence
  await page.getByRole("button", { name: "Mở menu" }).click();
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await page.getByRole("button", { name: "Thêm học phần" }).click();
  const removeBtnBox = await page.getByRole("button", { name: "Xóa học phần 1" }).boundingBox();
  const disciplineBox = await page.locator("#panel-calc .consent-toggle").boundingBox();
  expect(removeBtnBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(disciplineBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await page.getByRole("button", { name: "Xóa học phần 2" }).click();

  await page.getByLabel("Tên học phần 1").fill("Giải tích 1");
  const courseInputBox = await page.getByLabel("Tên học phần 1").boundingBox();
  expect(courseInputBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await page.getByLabel("Số tín chỉ 1").fill("3");
  await page.getByLabel("Điểm hệ 10 1").fill("8.2");
  await page.getByRole("button", { name: "Tính GPA" }).click();

  const summaryBox = await page.locator(".quick-ref-details summary").boundingBox();
  expect(summaryBox?.height ?? 0).toBeGreaterThanOrEqual(44);

  const calcHeadingLevels = await page.evaluate(() =>
    Array.from(
      document.querySelectorAll("#panel-calc h1, #panel-calc h2, #panel-calc h3, #panel-calc h4, aside h1"),
    ).map((el) => Number(el.tagName.slice(1))),
  );
  expect(calcHeadingLevels).toEqual([1, 2, 2, 2]);
});

test("post_token_stream_error_preserves_partial_answer_and_respects_reduced_motion", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addInitScript(() => {
    const behaviors: string[] = [];
    (window as unknown as { __scrollBehaviors: string[] }).__scrollBehaviors = behaviors;
    const origScrollIntoView = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (arg?: boolean | ScrollIntoViewOptions) {
      behaviors.push(arg && typeof arg === "object" && arg.behavior ? arg.behavior : "auto");
      return origScrollIntoView.apply(this, arg !== undefined ? [arg] : []);
    };

    const origFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/chat/stream")) {
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                'event: token\ndata: {"text":"### Quy định điểm\\n\\nNội dung đang truyền dở"}\n\n',
              ),
            );
            setTimeout(() => {
              controller.error(new Error("Kết nối máy chủ bị gián đoạn."));
            }, 30);
          },
        });
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: { "content-type": "text/event-stream; charset=utf-8" },
          }),
        );
      }
      return origFetch(input, init);
    };
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điểm tổng kết tính thế nào?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByText("Nội dung đang truyền dở")).toBeVisible();
  await expect(page.locator(".error-inline")).toBeVisible();
  await expect(page.locator(".error-banner")).toBeVisible();
  await expect(page.getByLabel("Câu hỏi của bạn")).toHaveValue("");

  const scrollBehaviors = await page.evaluate(
    () => (window as unknown as { __scrollBehaviors: string[] }).__scrollBehaviors,
  );
  expect(scrollBehaviors).toContain("auto");
  expect(scrollBehaviors).not.toContain("smooth");

  // Verify heading outline never skips a level (h1 -> h2 -> h3 -> h4)
  const headingLevels = await page.evaluate(() =>
    Array.from(document.querySelectorAll("#panel-chat h1, #panel-chat h2, #panel-chat h3, #panel-chat h4, aside h1"))
      .filter((el) => {
        const panel = el.closest("[hidden]");
        return !panel;
      })
      .map((el) => Number(el.tagName.slice(1))),
  );
  expect(headingLevels).toEqual([1, 2, 3]);
});

test("short_desktop_keeps_composer_visible_and_feedback_error_uses_danger_tone", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1100, height: 640 });
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "#### Mục đầu tiên\n\nNội dung quy chế [1]." } },
        {
          event: "sources",
          data: {
            sources: [
              {
                doc_id: "qd-336",
                title: "Quy chế đào tạo CTUT 2025",
                article: "Điều 9",
                page: 10,
                source_url: "https://ctuet.edu.vn/qd-336.pdf",
                snippet: "Quy định chi tiết.",
                cited: true,
              },
            ],
          },
        },
        {
          event: "done",
          data: { session_id: "s-short", message_id: "m-short", refused: false },
        },
      ]),
    });
  });
  await page.route("**/feedback", async (route) => {
    await route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Lỗi máy chủ khi lưu góp ý." }),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Hỏi về Điều 9?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByRole("heading", { name: "Mục đầu tiên" })).toBeVisible();
  await page.getByRole("button", { name: "Xem nguồn [1]" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();

  // Ensure composer remains unclipped inside 1100x640 desktop shell even with drawer open
  const composerBox = await page.locator(".composer-form").boundingBox();
  const submitBox = await page.getByRole("button", { name: "Gửi câu hỏi" }).boundingBox();
  expect(composerBox).not.toBeNull();
  expect(submitBox).not.toBeNull();
  expect(composerBox!.y + composerBox!.height).toBeLessThanOrEqual(640);
  expect(submitBox!.y + submitBox!.height).toBeLessThanOrEqual(640);

  // Ensure leading #### clamps cleanly to h3 under h2 (followed by CitationDrawer h2)
  const headingLevels = await page.evaluate(() =>
    Array.from(document.querySelectorAll("#panel-chat h1, #panel-chat h2, #panel-chat h3, #panel-chat h4, aside h1"))
      .filter((el) => !el.closest("[hidden]"))
      .map((el) => Number(el.tagName.slice(1))),
  );
  expect(headingLevels).toEqual([1, 2, 3, 2]);

  await page.getByRole("button", { name: "Hữu ích" }).click();
  const commentInput = page.getByLabel("Góp ý thêm (tùy chọn)");
  await commentInput.fill("Cần trích dẫn thêm Khoản 2 Điều 9.");
  await page.getByRole("button", { name: "Gửi phản hồi" }).click();
  const errStatus = page.locator(".feedback-status-error");
  await expect(errStatus).toBeVisible();
  await expect(errStatus).toContainText("Lỗi máy chủ khi lưu góp ý.");
  await expect(commentInput).toBeVisible();
  await expect(commentInput).toHaveValue("Cần trích dẫn thêm Khoản 2 Điều 9.");
});

test("stop_before_tokens_restores_question_without_error", async ({ page }) => {
  await page.addInitScript(() => {
    const origFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/chat/stream")) {
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("signal is aborted without reason", "AbortError"));
          });
        });
      }
      return origFetch(input, init);
    };
  });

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
  await page.addInitScript(() => {
    const origFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/chat/stream")) {
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode('event: token\ndata: {"text":"Phần trả lời dở"}\n\n'));
            init?.signal?.addEventListener("abort", () => {
              controller.error(new DOMException("aborted", "AbortError"));
            });
          },
        });
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: { "content-type": "text/event-stream; charset=utf-8" },
          }),
        );
      }
      return origFetch(input, init);
    };
  });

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
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Đã trả lời." } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: "sess-empty", message_id: "msg-empty", refused: false } },
      ]),
    });
  });

  await page.goto("/");
  await expect(
    page.getByRole("heading", { level: 2, name: "Chào bạn, hôm nay cần tra cứu gì?" }),
  ).toBeVisible();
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

test("copy_button_copies_answer_text", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Sinh viên xem Điều 9." } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: "sess-cp", message_id: "msg-cp", refused: false } },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều 9?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Sinh viên xem Điều 9.")).toBeVisible();
  await expect(page.getByRole("status")).toHaveCount(1);
  await expect(page.locator(".copy-status")).toHaveCSS("margin-left", "0px");
  expect((await page.locator(".copy-status").boundingBox())?.width ?? -1).toBe(0);
  await page.getByRole("button", { name: "Sao chép câu trả lời" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã sao chép" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Sinh viên xem Điều 9.");
});

test("copy_button_reports_failure_without_clipboard_api", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true }),
  );
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Sinh viên xem Điều 9." } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: "sess-cp2", message_id: "msg-cp2", refused: false } },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều 9?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Sinh viên xem Điều 9.")).toBeVisible();
  await expect(page.getByRole("status")).toHaveCount(1);
  await expect(page.locator(".copy-status")).toHaveCSS("margin-left", "0px");
  expect((await page.locator(".copy-status").boundingBox())?.width ?? -1).toBe(0);
  await page.getByRole("button", { name: "Sao chép câu trả lời" }).click();
  await expect(page.getByText("Không sao chép được")).toBeVisible();
  expect(errors).toEqual([]);
});

test("assistant_answer_has_no_bubble_and_user_bubble_aligns_right", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Trả lời trơn." } },
        { event: "sources", data: { sources: [] } },
        {
          event: "done",
          data: { session_id: "sess-plain", message_id: "msg-plain", refused: false },
        },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Hỏi?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Trả lời trơn.")).toBeVisible();
  await expect(page.locator(".msg-bubble-assistant")).toHaveCSS(
    "background-color",
    "rgba(0, 0, 0, 0)",
  );
  await expect(page.locator(".msg-bubble-assistant")).toHaveCSS("border-top-width", "0px");
  const user = (await page.locator(".msg-bubble-user").boundingBox())!;
  const log = (await page.locator(".chat-thread-inner").boundingBox())!;
  expect(Math.abs(user.x + user.width - (log.x + log.width))).toBeLessThanOrEqual(2);
  await page.getByRole("button", { name: "Chưa chính xác" }).click();
  await page.getByRole("button", { name: "Hủy" }).click();
  await expect(page.getByLabel("Góp ý thêm (tùy chọn)")).toHaveCount(0);
});

test("stop_after_done_before_eof_keeps_completed_answer", async ({ page }) => {
  await page.addInitScript(() => {
    const origFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input instanceof Request ? input.url : "";
      if (url.includes("/chat/stream")) {
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                'event: token\ndata: {"text":"Nội dung hoàn chỉnh."}\n\n' +
                  'event: sources\ndata: {"sources":[]}\n\n' +
                  'event: done\ndata: {"session_id":"s-done","message_id":"m-done","refused":false}\n\n',
              ),
            );
            init?.signal?.addEventListener("abort", () => {
              controller.error(new DOMException("aborted", "AbortError"));
            });
          },
        });
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: { "content-type": "text/event-stream; charset=utf-8" },
          }),
        );
      }
      return origFetch(input, init);
    };
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi xong trước EOF?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.getByText("Nội dung hoàn chỉnh.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Hữu ích" })).toBeVisible();
  await page.getByRole("button", { name: "Dừng trả lời" }).click();

  await expect(page.getByRole("button", { name: "Gửi câu hỏi" })).toBeVisible();
  await expect(page.getByText("Nội dung hoàn chỉnh.")).toBeVisible();
  await expect(page.getByText("Đã dừng tạo câu trả lời.")).toHaveCount(0);
  await expect(page.locator(".error-banner")).toHaveCount(0);
});

test("reopened_conversation_pre_token_rollback_preserves_history_order", async ({ page }) => {
  let failNextStream = false;
  await page.route("**/chat/stream", async (route) => {
    if (failNextStream) {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Máy chủ tạm bận." }),
      });
      return;
    }
    const payload = route.request().postDataJSON() as { question?: string } | null;
    const isFirst = payload?.question === "Câu hỏi cũ?";
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: isFirst ? "Trả lời cũ" : "Trả lời mới" } },
        { event: "sources", data: { sources: [] } },
        {
          event: "done",
          data: {
            session_id: isFirst ? "s-old" : "s-new",
            message_id: isFirst ? "m-old" : "m-new",
            refused: false,
          },
        },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi cũ?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Trả lời cũ")).toBeVisible();

  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi mới?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Trả lời mới")).toBeVisible();

  const items = page.locator(".recent-item");
  await expect(items).toHaveCount(2);
  await expect(items.nth(0)).toContainText("Câu hỏi mới?");
  await expect(items.nth(1)).toContainText("Câu hỏi cũ?");

  await items.nth(1).click();
  await expect(page.getByText("Trả lời cũ")).toBeVisible();

  failNextStream = true;
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi bị lỗi?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.locator(".error-banner")).toContainText("Máy chủ tạm bận.");
  await expect(page.getByLabel("Câu hỏi của bạn")).toHaveValue("Câu hỏi bị lỗi?");

  await expect(items.nth(0)).toContainText("Câu hỏi mới?");
  await expect(items.nth(1)).toContainText("Câu hỏi cũ?");
});

test("long_chat_thread_never_creates_outer_page_vertical_scroll", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  const longAnswer = Array.from(
    { length: 10 },
    (_, i) =>
      `Đoạn ${i + 1} [1]: Sinh viên hệ đại học chính quy CTUT cần đáp ứng quy định học vụ, điểm rèn luyện và điều kiện xét học bổng KKHT theo QĐ 447/2025.`,
  ).join("\n\n");
  const sources = Array.from({ length: 5 }, (_, i) => ({
    doc_id: `doc-${i + 1}`,
    title: `Quy chế học vụ CTUT số ${i + 1}`,
    article: `Điều ${i + 1}`,
    page: i + 1,
    source_url: `https://ctuet.edu.vn/doc-${i + 1}.pdf`,
    snippet: `Trích đoạn quy chế thứ ${i + 1}.`,
    cited: i === 0,
  }));

  let turn = 0;
  await page.route("**/chat/stream", async (route) => {
    turn += 1;
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: `Lượt ${turn}\n\n${longAnswer}` } },
        { event: "sources", data: { sources } },
        {
          event: "done",
          data: { session_id: "sess-scroll", message_id: `msg-${turn}`, refused: false },
        },
      ]),
    });
  });

  await page.goto("/");
  for (const prompt of ["Quy chế xét học bổng KKHT?", "Điều kiện điểm rèn luyện là gì?"]) {
    await page.getByLabel("Câu hỏi của bạn").fill(prompt);
    await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
    await expect(page.getByRole("button", { name: "Hữu ích" })).toHaveCount(turn);
  }

  await page.getByRole("button", { name: "Thu gọn thanh bên" }).click();
  await expect(page.locator(".app-sidebar")).toHaveAttribute("data-collapsed", "true");

  const chatScrollStats = await page.evaluate(() => {
    const log = document.querySelector<HTMLElement>(".chat-log");
    return {
      logScrollHeight: log?.scrollHeight ?? 0,
      logClientHeight: log?.clientHeight ?? 0,
    };
  });
  expect(chatScrollStats.logScrollHeight).toBeGreaterThan(chatScrollStats.logClientHeight + 200);

  await page.evaluate(() => window.scrollTo(0, 500));
  const outerLayout = await page.evaluate(() => {
    const sidebar = document.querySelector<HTMLElement>(".app-sidebar");
    const footnote = document.querySelector<HTMLElement>(".app-footnote");
    return {
      docScrollHeight: document.documentElement.scrollHeight,
      innerHeight: window.innerHeight,
      scrollY: window.scrollY,
      sidebarBottom: sidebar?.getBoundingClientRect().bottom ?? -1,
      footnoteBottom: footnote?.getBoundingClientRect().bottom ?? -1,
    };
  });
  expect(outerLayout.docScrollHeight).toBeLessThanOrEqual(outerLayout.innerHeight);
  expect(outerLayout.scrollY).toBe(0);
  expect(Math.abs(outerLayout.sidebarBottom - outerLayout.innerHeight)).toBeLessThanOrEqual(2);
  expect(Math.abs(outerLayout.footnoteBottom - outerLayout.innerHeight)).toBeLessThanOrEqual(2);

  const innerScrollCheck = await page.evaluate(() => {
    const log = document.querySelector<HTMLElement>(".chat-log");
    if (!log) return { before: 0, afterUp: 0, afterDown: 0 };
    log.scrollTop = log.scrollHeight;
    const before = log.scrollTop;
    log.scrollTop = 0;
    const afterUp = log.scrollTop;
    log.scrollTop = 180;
    const afterDown = log.scrollTop;
    return { before, afterUp, afterDown };
  });
  expect(innerScrollCheck.before).toBeGreaterThan(100);
  expect(innerScrollCheck.afterUp).toBe(0);
  expect(innerScrollCheck.afterDown).toBeGreaterThan(0);

  await page.getByRole("tab", { name: /Tính GPA/ }).click();
  const calcStats = await page.evaluate(() => {
    window.scrollTo(0, 400);
    const region = document.querySelector<HTMLElement>(".calc-scroll-region");
    if (!region) {
      return {
        docScrollHeight: 0,
        innerHeight: window.innerHeight,
        scrollY: window.scrollY,
        regionScrollable: false,
        regionScrolled: 0,
      };
    }
    const regionScrollable = region.scrollHeight > region.clientHeight;
    region.scrollTop = 120;
    return {
      docScrollHeight: document.documentElement.scrollHeight,
      innerHeight: window.innerHeight,
      scrollY: window.scrollY,
      regionScrollable,
      regionScrolled: region.scrollTop,
    };
  });
  expect(calcStats.docScrollHeight).toBeLessThanOrEqual(calcStats.innerHeight);
  expect(calcStats.scrollY).toBe(0);
  expect(calcStats.regionScrollable).toBe(true);
  expect(calcStats.regionScrolled).toBeGreaterThan(0);
});

test("source_freshness_badges_superseded_notice_legacy_storage_and_mobile_wrap", async ({ page }) => {
  const supersededNotice =
    "Tài liệu tham khảo cũ — nhà trường đã ban hành văn bản cập nhật mới hơn.";

  await page.setViewportSize({ width: 1280, height: 860 });
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Tổng hợp từ 4 tài liệu [1][2][3][4]." } },
        {
          event: "sources",
          data: {
            sources: [
              {
                doc_id: "qd-336",
                title: "Quy chế đào tạo trình độ đại học CTUT",
                article: "Điều 9",
                page: 10,
                source_url: "https://ctuet.edu.vn/qd-336.pdf",
                snippet: "Văn bản hiện hành năm 2026.",
                cited: true,
                issued_date: "2026-07-09",
                doc_tier: "primary",
                freshness: "current",
                superseded_by: null,
              },
              {
                doc_id: "st-2026",
                title: "Sổ tay sinh viên khóa 2026",
                article: "Mục 2",
                page: 4,
                source_url: "https://ctuet.edu.vn/st-2026.pdf",
                snippet: "Hướng dẫn học vụ dành cho tân sinh viên.",
                cited: true,
                issued_date: "2026-08-15",
                doc_tier: "handbook",
                freshness: "handbook",
                superseded_by: null,
              },
              {
                doc_id: "bc-2025",
                title: "Báo cáo thường niên 2025",
                article: "Phần I",
                page: 12,
                source_url: "https://ctuet.edu.vn/bc-2025.pdf",
                snippet: "Số liệu tham khảo năm 2025.",
                cited: true,
                issued_date: "2025-05-20",
                doc_tier: "report",
                freshness: "reference",
                superseded_by: null,
              },
              {
                doc_id: "qd-old",
                title: "Quy định học vụ bản cũ đã được thay thế",
                article: "Điều 3",
                page: 2,
                source_url: "https://ctuet.edu.vn/qd-old.pdf",
                snippet: "Nội dung từ văn bản cũ.",
                cited: true,
                issued_date: "2025-03-10",
                doc_tier: "primary",
                freshness: "aging",
                superseded_by: "qd-336",
              },
            ],
          },
        },
        {
          event: "done",
          data: { session_id: "sess-fresh", message_id: "msg-fresh", refused: false },
        },
      ]),
    });
  });

  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").fill("Tình trạng hiệu lực tài liệu?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();

  await expect(page.locator(".source-chip")).toHaveCount(4);
  await expect(page.locator(".source-freshness-pass")).toHaveText("Hiện hành 2026");
  await expect(page.locator(".source-freshness-info")).toHaveText("Sổ tay 2026");
  await expect(page.locator(".source-freshness-neutral")).toHaveText("Báo cáo 2025");
  await expect(page.locator(".source-freshness-warn")).toHaveText("Bản cũ 2025");

  await page.getByRole("button", { name: /Quy định học vụ bản cũ/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.locator(".source-freshness-warn")).toHaveText("Tham khảo cũ (2025)");
  await expect(dialog).toContainText("Ban hành: 10/03/2025");
  await expect(dialog.getByRole("note")).toHaveText(supersededNotice);

  await dialog.getByRole("button", { name: "Nguồn [1]" }).click();
  await expect(dialog.locator(".source-freshness-pass")).toHaveText("Hiện hành (2026)");
  await expect(dialog).toContainText("Ban hành: 09/07/2026");
  await expect(dialog.getByRole("note")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Đóng" }).click();
  await expect(dialog).toBeHidden();

  await page.setViewportSize({ width: 320, height: 640 });
  const mobileMetrics = await page.evaluate(() => {
    const chips = Array.from(document.querySelectorAll<HTMLElement>(".source-chip"));
    return {
      overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
      chipHeights: chips.map((el) => el.getBoundingClientRect().height),
      titleWidths: chips.map((el) => el.querySelector<HTMLElement>(".source-title")?.getBoundingClientRect().width ?? 0),
    };
  });
  expect(mobileMetrics.overflow).toBe(false);
  expect(mobileMetrics.chipHeights).toHaveLength(4);
  for (const h of mobileMetrics.chipHeights) {
    expect(h).toBeGreaterThanOrEqual(45);
  }
  for (const w of mobileMetrics.titleWidths) {
    expect(w).toBeGreaterThan(0);
  }

  await page.setViewportSize({ width: 1280, height: 860 });
  await page.evaluate(() => {
    const legacy = [
      {
        id: "c-legacy",
        title: "Hội thoại cũ không có freshness",
        sessionId: "sess-legacy",
        updatedAt: Date.now() + 1000,
        messages: [
          { id: "u-legacy", role: "user", content: "Câu hỏi cũ?", sources: [] },
          {
            id: "a-legacy",
            role: "assistant",
            content: "Trả lời cũ [1].",
            sources: [
              {
                doc_id: "legacy-1",
                title: "Tài liệu lưu trữ cũ",
                article: "Điều 1",
                page: 1,
                source_url: null,
                snippet: "Không có trường freshness.",
                cited: true,
              },
            ],
          },
        ],
      },
    ];
    sessionStorage.setItem("ctut.conversations.v1", JSON.stringify(legacy));
  });
  await page.reload();
  await page.locator(".recent-item", { hasText: "Hội thoại cũ không có freshness" }).click();
  await expect(page.getByRole("button", { name: /Tài liệu lưu trữ cũ/ })).toBeVisible();
  await expect(page.locator(".source-freshness")).toHaveCount(0);
});


