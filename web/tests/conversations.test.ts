import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

import type { StoredConversation } from "../src/lib/conversations";
import type { ChatMessage } from "../src/lib/types";

const require = createRequire(import.meta.url);
const {
  CONVERSATIONS_STORAGE_KEY,
  MAX_CONVERSATIONS,
  TITLE_MAX_CHARS,
  createConversationId,
  deriveTitle,
  parseStoredConversations,
  readConversations,
  removeConversation,
  sanitizeMessages,
  upsertConversation,
  writeConversations,
} = require("../src/lib/conversations.ts") as typeof import("../src/lib/conversations");

function msg(
  id: string,
  role: "user" | "assistant",
  content: string,
  extra: Partial<ChatMessage> & Record<string, unknown> = {},
): ChatMessage {
  return {
    id,
    role,
    content,
    sources: [],
    ...extra,
  };
}

test("exports expected constants", () => {
  assert.equal(CONVERSATIONS_STORAGE_KEY, "ctut.conversations.v1");
  assert.equal(MAX_CONVERSATIONS, 20);
  assert.equal(TITLE_MAX_CHARS, 48);
});

test("deriveTitle collapses whitespace and truncates to 48 chars with ellipsis", () => {
  assert.equal(deriveTitle("  Học   bổng\nKKHT? "), "Học bổng KKHT?");
  assert.equal(deriveTitle("a".repeat(48)), "a".repeat(48));

  const long = "a".repeat(80);
  const t = deriveTitle(long);
  assert.equal(t.length, 48);
  assert.ok(t.endsWith("…"));

  assert.equal(deriveTitle("   "), "Cuộc trò chuyện");
  assert.equal(deriveTitle(""), "Cuộc trò chuyện");
});

test("createConversationId has expected shape and is unique", () => {
  const a = createConversationId();
  const b = createConversationId();
  assert.match(a, /^c-[a-z0-9]+-[a-z0-9]{6}$/);
  assert.match(b, /^c-[a-z0-9]+-[a-z0-9]{6}$/);
  assert.notEqual(a, b);
});

test("sanitizeMessages drops empty streaming assistant and its question, finalizes partial streaming, preserves optional fields", () => {
  const out = sanitizeMessages([
    msg("u1", "user", "Q1"),
    msg("a1", "assistant", "A1", { refused: true, backendMessageId: "bm-1" }),
    msg("u2", "user", "Q2"),
    msg("a2", "assistant", "", { streaming: true }),
  ]);
  assert.deepEqual(
    out.map((m) => m.id),
    ["u1", "a1"],
  );
  assert.equal(out[1].refused, true);
  assert.equal(out[1].backendMessageId, "bm-1");

  const orphan = sanitizeMessages([msg("a0", "assistant", "", { streaming: true })]);
  assert.deepEqual(orphan, []);

  const partial = sanitizeMessages([
    msg("u1", "user", "Q"),
    msg("a1", "assistant", "Một phần", {
      streaming: true,
      backendMessageId: "bm-2",
      stopped: true,
    }),
  ]);
  assert.equal(partial[1].streaming, false);
  assert.equal(partial[1].backendMessageId, "bm-2");
  assert.equal((partial[1] as ChatMessage & { stopped?: boolean }).stopped, true);
});

test("upsertConversation replaces by id, sorts newest first, caps at max, drops empty", () => {
  const c = (id: string, t: number, n = 2): StoredConversation => ({
    id,
    title: id,
    sessionId: null,
    updatedAt: t,
    messages: n ? [msg(`${id}u`, "user", "q"), msg(`${id}a`, "assistant", "a")] : [],
  });

  let list = upsertConversation([], c("x", 1));
  list = upsertConversation(list, c("y", 2));
  list = upsertConversation(list, c("x", 3));
  assert.deepEqual(
    list.map((v) => v.id),
    ["x", "y"],
  );
  assert.equal(upsertConversation(list, c("z", 4, 0)).length, 2);
  // Updating an existing id to empty removes it from the list.
  assert.deepEqual(
    upsertConversation(list, c("x", 5, 0)).map((v) => v.id),
    ["y"],
  );

  let many: StoredConversation[] = [];
  for (let i = 0; i < 25; i++) {
    many = upsertConversation(many, c(`k${i}`, i));
  }
  assert.equal(many.length, 20);
  assert.equal(many[0].id, "k24");
});

test("removeConversation removes only the matching id", () => {
  const c1: StoredConversation = {
    id: "c1",
    title: "T1",
    sessionId: null,
    updatedAt: 1,
    messages: [msg("u1", "user", "q1")],
  };
  const c2: StoredConversation = {
    id: "c2",
    title: "T2",
    sessionId: "s2",
    updatedAt: 2,
    messages: [msg("u2", "user", "q2")],
  };
  const next = removeConversation([c1, c2], "c1");
  assert.deepEqual(
    next.map((c) => c.id),
    ["c2"],
  );
});

test("parseStoredConversations tolerates garbage, filters invalid entries, preserves optional fields, and caps at 20", () => {
  assert.deepEqual(parseStoredConversations(null), []);
  assert.deepEqual(parseStoredConversations("{not json"), []);
  assert.deepEqual(parseStoredConversations('{"a":1}'), []);

  const valid: StoredConversation = {
    id: "c1",
    title: "T",
    sessionId: null,
    updatedAt: 1,
    messages: [
      msg("u", "user", "q"),
      msg("a", "assistant", "a", {
        refused: false,
        backendMessageId: "bm-10",
        stopped: true,
        streaming: true,
      }),
    ],
  };
  const raw = JSON.stringify([
    valid,
    { id: 5 },
    { ...valid, id: "c2", messages: [{ role: "robot" }] },
  ]);
  const parsed = parseStoredConversations(raw);
  assert.deepEqual(
    parsed.map((c) => c.id),
    ["c1"],
  );
  assert.equal(parsed[0].messages[1].streaming, false);
  assert.equal(parsed[0].messages[1].backendMessageId, "bm-10");
  assert.equal((parsed[0].messages[1] as ChatMessage & { stopped?: boolean }).stopped, true);

  const overLimit = Array.from({ length: 25 }, (_, i) => ({
    ...valid,
    id: `c-${i}`,
    updatedAt: i,
  }));
  const capped = parseStoredConversations(JSON.stringify(overLimit));
  assert.equal(capped.length, 20);
  assert.equal(capped[0].id, "c-24");
});

test("readConversations/writeConversations never throw", () => {
  const bad = {
    getItem: () => {
      throw new Error("SecurityError");
    },
    setItem: () => {
      throw new Error("QuotaExceededError");
    },
  };
  assert.deepEqual(readConversations(bad), []);
  assert.deepEqual(readConversations(null), []);
  assert.equal(writeConversations(bad, []), false);
  assert.equal(writeConversations(null, []), false);

  const mem: Record<string, string> = {};
  const ok = {
    getItem: (k: string) => mem[k] ?? null,
    setItem: (k: string, v: string) => {
      mem[k] = v;
    },
  };
  const validConv: StoredConversation = {
    id: "c1",
    title: "Học bổng",
    sessionId: "sess-1",
    updatedAt: 100,
    messages: [msg("u1", "user", "Q"), msg("a1", "assistant", "A")],
  };
  assert.equal(writeConversations(ok, [validConv]), true);
  const loaded = readConversations(ok);
  assert.equal(loaded.length, 1);
  assert.equal(loaded[0].id, "c1");
  assert.equal(loaded[0].sessionId, "sess-1");
});
