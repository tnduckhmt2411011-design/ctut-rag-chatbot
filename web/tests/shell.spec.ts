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
