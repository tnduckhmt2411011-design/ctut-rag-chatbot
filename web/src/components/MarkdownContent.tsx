"use client";

import type { ReactNode } from "react";

import { type InlineToken, parseMarkdownBlocks } from "@/lib/markdown";
import type { SourceItem } from "@/lib/types";

interface MarkdownContentProps {
  content: string;
  sources: SourceItem[];
  onSelectSource: (index: number, triggerEl: HTMLElement) => void;
}

function renderInlineTokens(
  tokens: InlineToken[],
  keyPrefix: string,
  onSelectSource: (index: number, triggerEl: HTMLElement) => void,
): ReactNode[] {
  return tokens.map((token, idx) => {
    const key = `${keyPrefix}-${idx}`;
    switch (token.type) {
      case "text":
        return token.text;
      case "bold":
        return (
          <strong key={key}>
            {renderInlineTokens(token.children, key, onSelectSource)}
          </strong>
        );
      case "italic":
        return (
          <em key={key}>
            {renderInlineTokens(token.children, key, onSelectSource)}
          </em>
        );
      case "code":
        return (
          <code key={key} className="md-code">
            {token.text}
          </code>
        );
      case "link":
        return (
          <a
            key={key}
            href={token.href}
            target="_blank"
            rel="noopener noreferrer"
            className="md-link"
          >
            {token.text}
          </a>
        );
      case "citation":
        return (
          <button
            key={key}
            type="button"
            className="inline-cite-btn"
            aria-label={`Xem nguồn [${token.index}]`}
            onClick={(e) => onSelectSource(token.index - 1, e.currentTarget)}
          >
            [{token.index}]
          </button>
        );
      default:
        return null;
    }
  });
}

export function MarkdownContent({
  content,
  sources,
  onSelectSource,
}: MarkdownContentProps) {
  const blocks = parseMarkdownBlocks(content, sources.length);

  return (
    <div className="md-content">
      {blocks.map((block, bIdx) => {
        const key = `b-${bIdx}`;
        if (block.type === "heading") {
          const inner = renderInlineTokens(block.children, key, onSelectSource);
          return block.level === 4 ? (
            <h4 key={key} className="md-h4">
              {inner}
            </h4>
          ) : (
            <h3 key={key} className="md-h3">
              {inner}
            </h3>
          );
        }

        if (block.type === "blockquote") {
          return (
            <blockquote key={key} className="md-blockquote">
              {block.children.map((lineTokens, lIdx) => (
                <p key={`${key}-q-${lIdx}`}>
                  {renderInlineTokens(lineTokens, `${key}-q-${lIdx}`, onSelectSource)}
                </p>
              ))}
            </blockquote>
          );
        }

        if (block.type === "list") {
          const Tag = block.ordered ? "ol" : "ul";
          return (
            <Tag key={key} className="md-list">
              {block.items.map((itemTokens, iIdx) => (
                <li key={`${key}-li-${iIdx}`}>
                  {renderInlineTokens(itemTokens, `${key}-li-${iIdx}`, onSelectSource)}
                </li>
              ))}
            </Tag>
          );
        }

        if (block.type === "table") {
          return (
            <div key={key} className="md-table-wrap">
              <table className="md-table">
                <thead>
                  <tr>
                    {block.headers.map((headTokens, hIdx) => (
                      <th key={`${key}-th-${hIdx}`}>
                        {renderInlineTokens(headTokens, `${key}-th-${hIdx}`, onSelectSource)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((rowCells, rIdx) => (
                    <tr key={`${key}-tr-${rIdx}`}>
                      {rowCells.map((cellTokens, cIdx) => (
                        <td key={`${key}-td-${rIdx}-${cIdx}`}>
                          {renderInlineTokens(
                            cellTokens,
                            `${key}-td-${rIdx}-${cIdx}`,
                            onSelectSource,
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        return (
          <p key={key}>
            {renderInlineTokens(block.children, key, onSelectSource)}
          </p>
        );
      })}
    </div>
  );
}
