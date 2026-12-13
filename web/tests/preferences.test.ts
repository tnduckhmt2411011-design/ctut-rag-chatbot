import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

import type { ThemePreference } from "../src/lib/preferences";

const require = createRequire(import.meta.url);
const {
  PREFS_INIT_SCRIPT,
  SIDEBAR_STORAGE_KEY,
  THEME_STORAGE_KEY,
  nextThemePreference,
  parseSidebarCollapsed,
  parseThemePreference,
  themeLabel,
} = require("../src/lib/preferences.ts") as typeof import("../src/lib/preferences");

test("parseThemePreference accepts light/dark and falls back to system", () => {
  assert.equal(parseThemePreference("light"), "light");
  assert.equal(parseThemePreference("dark"), "dark");
  for (const raw of [null, "", "system", "DARK", "blue"]) {
    assert.equal(parseThemePreference(raw), "system");
  }
});

test("nextThemePreference cycles system -> light -> dark -> system", () => {
  assert.equal(nextThemePreference("system"), "light");
  assert.equal(nextThemePreference("light"), "dark");
  assert.equal(nextThemePreference("dark"), "system");
});

test("themeLabel returns Vietnamese labels", () => {
  assert.deepEqual(
    ["system", "light", "dark"].map((p) => themeLabel(p as ThemePreference)),
    ["Theo hệ thống", "Sáng", "Tối"],
  );
});

test("parseSidebarCollapsed is true only for 'collapsed'", () => {
  assert.equal(parseSidebarCollapsed("collapsed"), true);
  for (const raw of [null, "", "expanded", "1"]) {
    assert.equal(parseSidebarCollapsed(raw), false);
  }
});

test("PREFS_INIT_SCRIPT applies stored prefs to documentElement.dataset", () => {
  assert.equal(THEME_STORAGE_KEY, "ctut.theme");
  assert.equal(SIDEBAR_STORAGE_KEY, "ctut.sidebar");

  const run = (store: Record<string, string>) => {
    const dataset: Record<string, string> = {};
    const doc = { documentElement: { dataset } };
    const ls = { getItem: (k: string) => (k in store ? store[k] : null) };
    new Function("document", "localStorage", PREFS_INIT_SCRIPT)(doc, ls);
    return dataset;
  };
  assert.deepEqual(run({ "ctut.theme": "dark", "ctut.sidebar": "collapsed" }), {
    theme: "dark",
    sidebar: "collapsed",
  });
  assert.deepEqual(run({ "ctut.theme": "weird" }), {});
});

test("PREFS_INIT_SCRIPT swallows storage errors", () => {
  const doc = { documentElement: { dataset: {} } };
  const ls = {
    getItem: () => {
      throw new Error("SecurityError");
    },
  };
  assert.doesNotThrow(() => new Function("document", "localStorage", PREFS_INIT_SCRIPT)(doc, ls));
});
