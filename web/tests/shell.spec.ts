import { expect, test } from "@playwright/test";

function buildSseBody(events: Array<{ event: string; data: unknown }>): string {
  return events
    .map((item) => `event: ${item.event}\ndata: ${JSON.stringify(item.data)}\n\n`)
    .join("");
}

function parseHexChannels(hex: string): [number, number, number] {
  const cleaned = hex.trim().replace(/^#/, "");
  if (!/^[0-9a-fA-F]{3}$|^[0-9a-fA-F]{6}$/.test(cleaned)) {
    throw new Error(`Invalid hex color: "${hex}"`);
  }
  const full =
    cleaned.length === 3
      ? cleaned
          .split("")
          .map((ch) => ch + ch)
          .join("")
      : cleaned;
  return [
    Number.parseInt(full.slice(0, 2), 16),
    Number.parseInt(full.slice(2, 4), 16),
    Number.parseInt(full.slice(4, 6), 16),
  ];
}

function hexToRgb(hex: string): string {
  const [r, g, b] = parseHexChannels(hex);
  return `rgb(${r}, ${g}, ${b})`;
}

function relativeLuminance(hex: string): number {
  const channels = parseHexChannels(hex).map((c) => {
    const srgb = c / 255;
    return srgb <= 0.04045 ? srgb / 12.92 : Math.pow((srgb + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function contrast(hexA: string, hexB: string): number {
  const lumA = relativeLuminance(hexA);
  const lumB = relativeLuminance(hexB);
  const lighter = Math.max(lumA, lumB);
  const darker = Math.min(lumA, lumB);
  return (lighter + 0.05) / (darker + 0.05);
}

test("theme_follows_system_color_scheme", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(38, 38, 36)");

  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(250, 249, 245)");
});

test("contrast_ratios_meet_wcag_aa_in_both_themes", async ({ page }) => {
  const pairs: Array<[string, string]> = [
    ["ink", "bg"],
    ["ink", "surface"],
    ["muted", "bg"],
    ["muted", "surface"],
    ["muted", "sidebar"],
    ["primary", "surface"],
    ["on-primary", "primary"],
    ["danger", "danger-bg"],
    ["pass", "pass-bg"],
    ["accent-ink", "accent-soft"],
    ["primary", "info-bg"],
    ["muted", "surface-alt"],
    ["accent-ink", "warn-bg"],
  ];

  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    const vars = await page.evaluate((names) => {
      const cs = getComputedStyle(document.documentElement);
      return Object.fromEntries(names.map((n) => [n, cs.getPropertyValue(`--color-${n}`).trim()]));
    }, [...new Set(pairs.flat())]);

    for (const [fg, bg] of pairs) {
      expect(contrast(vars[fg], vars[bg]), `${scheme} ${fg}/${bg}`).toBeGreaterThanOrEqual(4.5);
    }
  }
});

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
  await expect(page.locator(".app-sidebar")).toHaveCSS("width", "60px");
  expect((await page.locator(".app-sidebar").boundingBox())!.width).toBeLessThanOrEqual(64);
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(page.locator("#panel-calc")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Mở rộng thanh bên" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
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
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    ),
  ).toBe(false);
});

test("footnote_disclaimer_sits_below_composer", async ({ page }) => {
  await page.goto("/");
  const note = page.getByRole("note");
  await expect(note).toHaveText(
    "Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.",
  );
  const noteBox = (await note.boundingBox())!;
  const composer = (await page.locator(".composer-form").boundingBox())!;
  expect(noteBox.y).toBeGreaterThanOrEqual(composer.y + composer.height);
  await expect(note).toHaveCSS("font-size", "12px");
});

test("history_persists_restores_and_deletes_conversations", async ({ page }) => {
  await page.route("**/chat/stream", async (route) => {
    const payload = route.request().postDataJSON() as { question?: string } | null;
    const isFirst = payload?.question === "Điều kiện học bổng KKHT?";
    const answer = isFirst ? "Trả lời 1" : "Trả lời 2";
    const messageId = isFirst ? "m1" : "m2";
    const sessionId = isFirst ? "s1" : "s2";
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: answer } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: sessionId, message_id: messageId, refused: false } },
      ]),
    });
  });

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
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    ),
  ).toBe(false);
  await items.nth(1).click();
  await expect(page.getByText("Trả lời 1")).toBeVisible();
  await expect(page.getByText("Trả lời 2")).toHaveCount(0);
  await page.reload();
  await expect(page.locator(".recent-item")).toHaveCount(2);
  await page.getByRole("button", { name: "Xóa cuộc trò chuyện: Điều kiện học bổng KKHT?" }).click();
  await expect(page.locator(".recent-item")).toHaveCount(1);
  expect(
    await page.evaluate(() =>
      Object.keys(localStorage).filter((k) => k.startsWith("ctut.conversations")),
    ),
  ).toEqual([]);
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
  await page.getByLabel("Câu hỏi của bạn").fill("Câu hỏi đang stream?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByRole("button", { name: "Dừng trả lời" })).toBeVisible();
  await page.getByRole("button", { name: "Cuộc trò chuyện mới" }).click();
  await expect(page.locator(".recent-item")).toHaveCount(0);
  await expect(page.locator(".error-banner")).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem("ctut.conversations.v1"))).toBeNull();
});

test("active_conversation_reopen_topbar_and_delete_behave_cleanly", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/chat/stream", async (route) => {
    await route.fulfill({
      status: 200,
      headers: { "content-type": "text/event-stream; charset=utf-8" },
      body: buildSseBody([
        { event: "token", data: { text: "Nội dung trả lời quy chế." } },
        { event: "sources", data: { sources: [] } },
        { event: "done", data: { session_id: "s-active", message_id: "m-active", refused: false } },
      ]),
    });
  });

  await page.goto("/");
  await expect(page.locator(".topbar-title")).toHaveText("Trợ lý CTUT");
  await page.getByLabel("Câu hỏi của bạn").fill("Điều kiện xét tốt nghiệp?");
  await page.getByRole("button", { name: "Gửi câu hỏi" }).click();
  await expect(page.getByText("Nội dung trả lời quy chế.")).toBeVisible();
  await expect(page.locator(".topbar-title")).toHaveText("Điều kiện xét tốt nghiệp?");

  const input = page.getByLabel("Câu hỏi của bạn");
  await input.fill("Nháp chưa gửi");
  await page.getByRole("button", { name: "Mở menu" }).click();
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  await expect(page.locator("#panel-calc")).toBeVisible();
  await page.getByRole("button", { name: "Mở menu" }).click();
  await page.locator(".recent-item", { hasText: "Điều kiện xét tốt nghiệp?" }).click();
  await expect(page.locator("#panel-chat")).toBeVisible();
  await expect(page.locator(".sidebar-backdrop")).toHaveCount(0);
  await expect(input).toHaveValue("Nháp chưa gửi");

  await page.getByRole("button", { name: "Mở menu" }).click();
  const deleteBtn = page.getByRole("button", {
    name: "Xóa cuộc trò chuyện: Điều kiện xét tốt nghiệp?",
  });
  const deleteBox = await deleteBtn.boundingBox();
  expect(deleteBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(deleteBox?.width ?? 0).toBeGreaterThanOrEqual(44);
  await deleteBtn.click();

  await expect(page.locator(".msg-row")).toHaveCount(0);
  await expect(page.locator(".topbar-title")).toHaveText("Trợ lý CTUT");
  await expect(page.locator(".sidebar-backdrop")).toHaveCount(0);
  await page.getByRole("button", { name: "Mở menu" }).click();
  await expect(page.locator(".recent-empty")).toBeVisible();
});

test("calc_view_follows_dark_theme_tokens", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
  const [surface, sectionBg, inputBg, inputColor] = await page.evaluate(() => {
    const cs = getComputedStyle(document.documentElement);
    const sec = document.querySelector(".calc-section")!;
    const inp = document.querySelector("#panel-calc input")!;
    return [
      cs.getPropertyValue("--color-surface").trim(),
      getComputedStyle(sec).backgroundColor,
      getComputedStyle(inp).backgroundColor,
      getComputedStyle(inp).color,
    ];
  });
  expect(sectionBg).toBe(hexToRgb(surface));
  expect(inputBg).not.toBe("rgb(255, 255, 255)");
  expect(inputColor).toBe("rgb(242, 240, 232)");
  const width = (await page.locator(".calc-workbench").boundingBox())!.width;
  expect(width).toBeLessThanOrEqual(1040);
});

test("keyboard_focus_ring_visible_and_reduced_motion_disables_transitions", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await page.getByLabel("Câu hỏi của bạn").focus();
  await page.keyboard.press("Shift+Tab");
  const outline = await page.evaluate(() => getComputedStyle(document.activeElement!).outlineStyle);
  expect(outline).not.toBe("none");
  const dur = await page.evaluate(
    () => getComputedStyle(document.querySelector(".app-sidebar")!).transitionDuration,
  );
  expect(dur.split(",").every((d) => parseFloat(d) === 0)).toBe(true);
});

test("no_console_errors_across_core_flows_in_both_themes", async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => pageErrors.push(err.message));

  await page.setViewportSize({ width: 1280, height: 800 });
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await page.goto("/");
    await page.getByRole("button", { name: "Thu gọn thanh bên" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-sidebar", "collapsed");
    await page.getByRole("button", { name: "Mở rộng thanh bên" }).click();
    await expect(page.locator("html")).not.toHaveAttribute("data-sidebar", /.+/);

    await page.getByRole("tab", { name: "Tính GPA & Học bổng" }).click();
    await expect(page.locator("#panel-calc")).toBeVisible();
    await page.getByRole("tab", { name: "Hỏi đáp quy chế" }).click();
    await expect(page.locator("#panel-chat")).toBeVisible();

    await page.getByRole("button", { name: "Học bổng KKHT" }).click();
    await expect(page.getByLabel("Câu hỏi của bạn")).toHaveValue(
      "Điều kiện và mức xét học bổng khuyến khích học tập theo QĐ 447/2025 là gì?",
    );
  }

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
