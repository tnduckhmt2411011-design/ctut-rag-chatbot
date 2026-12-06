export type InlineToken =
  | { type: "text"; text: string }
  | { type: "bold"; children: InlineToken[] }
  | { type: "italic"; children: InlineToken[] }
  | { type: "code"; text: string }
  | { type: "link"; text: string; href: string }
  | { type: "citation"; index: number };

export type MarkdownBlock =
  | { type: "heading"; level: 3 | 4; children: InlineToken[] }
  | { type: "paragraph"; children: InlineToken[] }
  | { type: "blockquote"; children: InlineToken[][] }
  | { type: "list"; ordered: boolean; items: InlineToken[][] }
  | { type: "table"; headers: InlineToken[][]; rows: InlineToken[][][] };

const HEADING_RE = /^(#{1,6})\s+(.+)$/;
const TABLE_SEPARATOR_RE = /^\s*\|?\s*:?-{3,}:?(?:\s*\|\s*:?-{3,}:?)*\s*\|?\s*$/;
const BLOCKQUOTE_RE = /^\s*>\s?(.*)$/;
const UNORDERED_LIST_RE = /^\s*[-*•]\s+(.+)$/;
const ORDERED_LIST_RE = /^\s*\d+[.)]\s+(.+)$/;
const CITATION_AT_START_RE = /^\[([1-9]\d{0,3})\]/;

function matchLinkAtStart(slice: string): { label: string; href: string; length: number } | null {
  if (!slice.startsWith("[")) {
    return null;
  }
  const closeBracket = slice.indexOf("]", 1);
  if (closeBracket <= 1) {
    return null;
  }
  const label = slice.slice(1, closeBracket);
  if (label.includes("\n") || slice[closeBracket + 1] !== "(") {
    return null;
  }
  let depth = 1;
  let cursor = closeBracket + 2;
  while (cursor < slice.length && depth > 0) {
    const ch = slice[cursor];
    if (ch === "\n" || /\s/.test(ch)) {
      return null;
    }
    if (ch === "(") {
      depth += 1;
    } else if (ch === ")") {
      depth -= 1;
      if (depth === 0) {
        const href = slice.slice(closeBracket + 2, cursor);
        if (!href) {
          return null;
        }
        return { label, href, length: cursor + 1 };
      }
    }
    cursor += 1;
  }
  return null;
}

function isSafeMarkdownUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function pushText(tokens: InlineToken[], text: string): void {
  if (!text) {
    return;
  }
  const prev = tokens[tokens.length - 1];
  if (prev && prev.type === "text") {
    prev.text += text;
    return;
  }
  tokens.push({ type: "text", text });
}

function findClosingBold(input: string, from: number): number {
  let idx = from;
  while (idx < input.length) {
    if (input[idx] === "`") {
      const codeEnd = input.indexOf("`", idx + 1);
      if (codeEnd !== -1) {
        idx = codeEnd + 1;
        continue;
      }
    }
    if (input.startsWith("**", idx)) {
      return idx;
    }
    idx += 1;
  }
  return -1;
}

function findClosingItalic(input: string, from: number): number {
  let idx = from;
  while (idx < input.length) {
    if (input[idx] === "`") {
      const codeEnd = input.indexOf("`", idx + 1);
      if (codeEnd !== -1) {
        idx = codeEnd + 1;
        continue;
      }
    }
    if (input.startsWith("**", idx)) {
      idx += 2;
      continue;
    }
    if (input[idx] === "*") {
      return idx;
    }
    idx += 1;
  }
  return -1;
}

export function parseInlineTokens(input: string, maxSources = 0): InlineToken[] {
  const tokens: InlineToken[] = [];
  let textBuf = "";
  let pos = 0;

  const flush = () => {
    if (textBuf) {
      pushText(tokens, textBuf);
      textBuf = "";
    }
  };

  while (pos < input.length) {
    const ch = input[pos];

    if (ch === "`") {
      const end = input.indexOf("`", pos + 1);
      if (end > pos + 1) {
        flush();
        tokens.push({ type: "code", text: input.slice(pos + 1, end) });
        pos = end + 1;
        continue;
      }
      textBuf += ch;
      pos += 1;
      continue;
    }

    if (input.startsWith("**", pos)) {
      const end = findClosingBold(input, pos + 2);
      if (end > pos + 2) {
        const inner = input.slice(pos + 2, end);
        if (!/^\s|\s$/.test(inner)) {
          flush();
          tokens.push({ type: "bold", children: parseInlineTokens(inner, maxSources) });
          pos = end + 2;
          continue;
        }
      }
      textBuf += "**";
      pos += 2;
      continue;
    }

    if (ch === "*") {
      const end = findClosingItalic(input, pos + 1);
      if (end > pos + 1) {
        const inner = input.slice(pos + 1, end);
        if (!/^\s|\s$/.test(inner)) {
          flush();
          tokens.push({ type: "italic", children: parseInlineTokens(inner, maxSources) });
          pos = end + 1;
          continue;
        }
      }
      textBuf += ch;
      pos += 1;
      continue;
    }

    if (ch === "[") {
      const slice = input.slice(pos);
      const linkMatch = matchLinkAtStart(slice);
      if (linkMatch) {
        const { label, href, length } = linkMatch;
        flush();
        if (isSafeMarkdownUrl(href)) {
          tokens.push({ type: "link", text: label, href });
        } else {
          pushText(tokens, label);
        }
        pos += length;
        continue;
      }

      if (maxSources > 0) {
        const citeMatch = CITATION_AT_START_RE.exec(slice);
        if (citeMatch) {
          const idx = Number.parseInt(citeMatch[1], 10);
          if (idx >= 1 && idx <= maxSources) {
            flush();
            tokens.push({ type: "citation", index: idx });
            pos += citeMatch[0].length;
            continue;
          }
        }
      }
    }

    textBuf += ch;
    pos += 1;
  }

  flush();
  return tokens;
}

function splitTableRow(line: string): string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith("|")) {
    trimmed = trimmed.slice(1);
  }
  if (trimmed.endsWith("|")) {
    trimmed = trimmed.slice(0, -1);
  }
  return trimmed.split("|").map((cell) => cell.trim());
}

function isBlockStarter(lines: string[], idx: number): boolean {
  const line = lines[idx] ?? "";
  if (!line.trim()) {
    return true;
  }
  if (
    HEADING_RE.test(line) ||
    BLOCKQUOTE_RE.test(line) ||
    UNORDERED_LIST_RE.test(line) ||
    ORDERED_LIST_RE.test(line)
  ) {
    return true;
  }
  const next = lines[idx + 1] ?? "";
  return line.includes("|") && TABLE_SEPARATOR_RE.test(next);
}

export function parseMarkdownBlocks(input: string, maxSources = 0): MarkdownBlock[] {
  const normalized = input.replace(/\r\n/g, "\n");
  const lines = normalized.split("\n");
  const blocks: MarkdownBlock[] = [];
  let seenH3 = false;
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }

    const headingMatch = HEADING_RE.exec(line.trim());
    if (headingMatch) {
      const hashes = headingMatch[1].length;
      const level: 3 | 4 = hashes >= 4 && seenH3 ? 4 : 3;
      if (level === 3) {
        seenH3 = true;
      }
      blocks.push({
        type: "heading",
        level,
        children: parseInlineTokens(headingMatch[2].trim(), maxSources),
      });
      i += 1;
      continue;
    }

    if (line.includes("|") && i + 1 < lines.length && TABLE_SEPARATOR_RE.test(lines[i + 1])) {
      const headerCells = splitTableRow(line);
      const headers = headerCells.map((cell) => parseInlineTokens(cell, maxSources));
      const rows: InlineToken[][][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        const rawCells = splitTableRow(lines[i]);
        const rowCells: InlineToken[][] = [];
        for (let col = 0; col < headers.length; col += 1) {
          rowCells.push(parseInlineTokens(rawCells[col] ?? "", maxSources));
        }
        rows.push(rowCells);
        i += 1;
      }
      blocks.push({ type: "table", headers, rows });
      continue;
    }

    if (BLOCKQUOTE_RE.test(line)) {
      const quoteLines: InlineToken[][] = [];
      while (i < lines.length) {
        const qm = BLOCKQUOTE_RE.exec(lines[i]);
        if (!qm) {
          break;
        }
        const cleaned = qm[1].trim();
        if (cleaned) {
          quoteLines.push(parseInlineTokens(cleaned, maxSources));
        }
        i += 1;
      }
      if (quoteLines.length > 0) {
        blocks.push({ type: "blockquote", children: quoteLines });
      }
      continue;
    }

    if (UNORDERED_LIST_RE.test(line)) {
      const items: InlineToken[][] = [];
      while (i < lines.length) {
        const lm = UNORDERED_LIST_RE.exec(lines[i]);
        if (!lm) {
          break;
        }
        items.push(parseInlineTokens(lm[1].trim(), maxSources));
        i += 1;
      }
      blocks.push({ type: "list", ordered: false, items });
      continue;
    }

    if (ORDERED_LIST_RE.test(line)) {
      const items: InlineToken[][] = [];
      while (i < lines.length) {
        const om = ORDERED_LIST_RE.exec(lines[i]);
        if (!om) {
          break;
        }
        items.push(parseInlineTokens(om[1].trim(), maxSources));
        i += 1;
      }
      blocks.push({ type: "list", ordered: true, items });
      continue;
    }

    const paraLines: string[] = [];
    while (i < lines.length && !isBlockStarter(lines, i)) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    if (paraLines.length > 0) {
      blocks.push({
        type: "paragraph",
        children: parseInlineTokens(paraLines.join(" "), maxSources),
      });
    }
  }

  return blocks;
}
