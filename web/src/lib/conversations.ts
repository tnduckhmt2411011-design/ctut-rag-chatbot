import type { ChatMessage } from "./types";

export const CONVERSATIONS_STORAGE_KEY = "ctut.conversations.v1";
export const MAX_CONVERSATIONS = 20;
export const TITLE_MAX_CHARS = 48;

const DEFAULT_CONVERSATION_TITLE = "Cuộc trò chuyện";

export interface StoredConversation {
  id: string;
  title: string;
  sessionId: string | null;
  messages: ChatMessage[];
  updatedAt: number;
}

/** Generates a unique conversation identifier without relying on `crypto`. */
export function createConversationId(): string {
  const timePart = Date.now().toString(36);
  const randomPart = Math.floor(Math.random() * 36 ** 6)
    .toString(36)
    .padStart(6, "0");
  return `c-${timePart}-${randomPart}`;
}

/** Derives a compact sidebar title from the user's first question. */
export function deriveTitle(firstQuestion: string): string {
  const normalized = firstQuestion.replace(/\s+/g, " ").trim();
  if (!normalized) {
    return DEFAULT_CONVERSATION_TITLE;
  }
  if (normalized.length <= TITLE_MAX_CHARS) {
    return normalized;
  }
  return `${normalized.slice(0, TITLE_MAX_CHARS - 1).trimEnd()}…`;
}

/**
 * Removes incomplete empty streaming assistant turns (along with their preceding
 * user message) and clears the `streaming` flag on partial assistant replies.
 */
export function sanitizeMessages(messages: ChatMessage[]): ChatMessage[] {
  const sanitized: ChatMessage[] = [];
  for (const message of messages) {
    if (message.role === "assistant" && message.streaming && message.content === "") {
      if (sanitized.length > 0 && sanitized[sanitized.length - 1].role === "user") {
        sanitized.pop();
      }
      continue;
    }
    if (message.role === "assistant" && message.streaming) {
      sanitized.push({ ...message, streaming: false });
      continue;
    }
    sanitized.push({ ...message });
  }
  return sanitized;
}

function sortAndCap(list: StoredConversation[], max: number): StoredConversation[] {
  const limit = Math.max(0, Math.floor(max));
  return [...list].sort((a, b) => b.updatedAt - a.updatedAt).slice(0, limit);
}

/** Inserts or updates a conversation, sorts newest first, and caps the list length. */
export function upsertConversation(
  list: StoredConversation[],
  conv: StoredConversation,
  max: number = MAX_CONVERSATIONS,
): StoredConversation[] {
  const messages = sanitizeMessages(conv.messages);
  const withoutCurrent = list.filter((item) => item.id !== conv.id);
  if (messages.length === 0) {
    return sortAndCap(withoutCurrent, max);
  }
  return sortAndCap([{ ...conv, messages }, ...withoutCurrent], max);
}

/** Removes the conversation matching `id` without mutating the input array. */
export function removeConversation(list: StoredConversation[], id: string): StoredConversation[] {
  return list.filter((item) => item.id !== id);
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isValidMessage(value: unknown): value is ChatMessage {
  if (!isPlainRecord(value)) {
    return false;
  }
  return (
    typeof value.id === "string" &&
    value.id.length > 0 &&
    (value.role === "user" || value.role === "assistant") &&
    typeof value.content === "string" &&
    Array.isArray(value.sources)
  );
}

/** Parses and validates stored conversations, dropping corrupted entries and capping at 20. */
export function parseStoredConversations(raw: string | null): StoredConversation[] {
  if (!raw) {
    return [];
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return [];
  }
  if (!Array.isArray(parsed)) {
    return [];
  }

  const valid: StoredConversation[] = [];
  for (const entry of parsed) {
    if (!isPlainRecord(entry)) {
      continue;
    }
    if (
      typeof entry.id !== "string" ||
      entry.id.length === 0 ||
      typeof entry.title !== "string" ||
      (entry.sessionId !== null && typeof entry.sessionId !== "string") ||
      typeof entry.updatedAt !== "number" ||
      !Number.isFinite(entry.updatedAt) ||
      !Array.isArray(entry.messages)
    ) {
      continue;
    }

    // Spread validated records so optional fields (e.g. refused, backendMessageId, stopped) survive.
    const rawMessages = entry.messages.filter(isValidMessage).map((m) => ({ ...m }));
    const messages = sanitizeMessages(rawMessages);
    if (messages.length === 0) {
      continue;
    }

    valid.push({
      id: entry.id,
      title: entry.title,
      sessionId: entry.sessionId,
      updatedAt: entry.updatedAt,
      messages,
    });
  }

  return sortAndCap(valid, MAX_CONVERSATIONS);
}

/** Reads stored conversations from a `Storage`-like object without throwing. */
export function readConversations(
  storage: Pick<Storage, "getItem"> | null,
): StoredConversation[] {
  if (!storage) {
    return [];
  }
  try {
    return parseStoredConversations(storage.getItem(CONVERSATIONS_STORAGE_KEY));
  } catch {
    return [];
  }
}

/** Writes conversations to a `Storage`-like object without throwing. */
export function writeConversations(
  storage: Pick<Storage, "setItem"> | null,
  list: StoredConversation[],
): boolean {
  if (!storage) {
    return false;
  }
  try {
    storage.setItem(CONVERSATIONS_STORAGE_KEY, JSON.stringify(list));
    return true;
  } catch {
    return false;
  }
}
