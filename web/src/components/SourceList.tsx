"use client";

import { getSourceFreshnessMeta } from "@/lib/sourceFreshness";
import type { SourceItem } from "@/lib/types";

interface SourceListProps {
  sources: SourceItem[];
  activeSourceIndex?: number | null;
  onSelectSource: (index: number, triggerEl: HTMLElement) => void;
}

/** Compact 1-line source chips below an assistant answer. */
export function SourceList({
  sources,
  activeSourceIndex = null,
  onSelectSource,
}: SourceListProps) {
  if (sources.length === 0) {
    return null;
  }

  return (
    <div className="source-section">
      <p className="source-heading">Tài liệu đối chiếu</p>
      <div className="source-chip-list">
        {sources.map((src, idx) => {
          const locationParts = [
            src.article ? src.article : null,
            src.page !== null ? `Tr. ${src.page}` : null,
          ].filter(Boolean);
          const isActive = activeSourceIndex === idx;
          const freshnessMeta = getSourceFreshnessMeta(src);
          return (
            <button
              key={`${src.doc_id}-${idx}`}
              type="button"
              title={src.title}
              className={`source-chip ${src.cited ? "source-chip-cited" : "source-chip-related"} ${
                isActive ? "source-chip-active" : ""
              }`}
              onClick={(e) => onSelectSource(idx, e.currentTarget)}
            >
              <span className="source-badge">{src.cited ? `[${idx + 1}]` : "liên quan"}</span>
              {freshnessMeta && (
                <span className={`source-freshness source-freshness-${freshnessMeta.tone}`}>
                  {freshnessMeta.chipLabel}
                </span>
              )}
              <span className="source-title">{src.title}</span>
              {locationParts.length > 0 && (
                <span className="source-meta">{locationParts.join(" · ")}</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
