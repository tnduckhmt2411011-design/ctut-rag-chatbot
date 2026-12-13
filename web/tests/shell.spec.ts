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

// Keep helpers available for upcoming Task 4+ tests without unused-var warnings.
void buildSseBody;
void hexToRgb;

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
