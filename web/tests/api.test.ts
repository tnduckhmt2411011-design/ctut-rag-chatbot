import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const {
  COLD_START_NETWORK_ERROR,
  getBetaSurveyUrl,
  isSafeHttpUrl,
  safeFetch,
} = require("../src/lib/api.ts") as typeof import("../src/lib/api");

test("isSafeHttpUrl accepts only http/https URLs", () => {
  assert.equal(isSafeHttpUrl("https://forms.gle/abc123"), true);
  assert.equal(isSafeHttpUrl("http://localhost:8000"), true);
  for (const bad of [
    null,
    undefined,
    "",
    "javascript:alert(1)",
    "data:text/html,hi",
    "not-a-url",
  ]) {
    assert.equal(isSafeHttpUrl(bad), false);
  }
});

test("getBetaSurveyUrl validates NEXT_PUBLIC_BETA_SURVEY_URL safely", () => {
  const prev = process.env.NEXT_PUBLIC_BETA_SURVEY_URL;
  try {
    delete process.env.NEXT_PUBLIC_BETA_SURVEY_URL;
    assert.equal(getBetaSurveyUrl(), null);

    process.env.NEXT_PUBLIC_BETA_SURVEY_URL = "   ";
    assert.equal(getBetaSurveyUrl(), null);

    process.env.NEXT_PUBLIC_BETA_SURVEY_URL = "javascript:alert(1)";
    assert.equal(getBetaSurveyUrl(), null);

    process.env.NEXT_PUBLIC_BETA_SURVEY_URL = "  https://forms.gle/ctutBeta123  ";
    assert.equal(getBetaSurveyUrl(), "https://forms.gle/ctutBeta123");
  } finally {
    if (prev === undefined) {
      delete process.env.NEXT_PUBLIC_BETA_SURVEY_URL;
    } else {
      process.env.NEXT_PUBLIC_BETA_SURVEY_URL = prev;
    }
  }
});

test("safeFetch preserves AbortError and translates network errors", async () => {
  const origFetch = globalThis.fetch;
  try {
    const controller = new AbortController();
    const abortErr = new DOMException("Aborted", "AbortError");
    globalThis.fetch = async () => {
      throw abortErr;
    };
    await assert.rejects(
      () => safeFetch("https://example.test/chat", { signal: controller.signal }),
      (err: unknown) => err === abortErr,
    );

    const netErr = new TypeError("Failed to fetch");
    globalThis.fetch = async () => {
      throw netErr;
    };
    await assert.rejects(
      () => safeFetch("https://example.test/chat"),
      (err: unknown) => err instanceof Error && err.message === COLD_START_NETWORK_ERROR,
    );

    // If signal is already aborted, never rewrite error into cold-start message.
    const abortedCtrl = new AbortController();
    abortedCtrl.abort();
    await assert.rejects(
      () => safeFetch("https://example.test/chat", { signal: abortedCtrl.signal }),
      (err: unknown) => err === netErr,
    );
  } finally {
    globalThis.fetch = origFetch;
  }
});
