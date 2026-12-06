"use client";

import { useEffect, useState } from "react";

import { isSafeHttpUrl } from "@/lib/api";
import type { SourceItem } from "@/lib/types";

interface SourceListProps {
  sources: SourceItem[];
}

export function SourceList({ sources }: SourceListProps) {
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);
  const activeSource = selectedIndex !== null ? sources[selectedIndex] ?? null : null;

  useEffect(() => {
    if (selectedIndex === null) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSelectedIndex(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [selectedIndex]);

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
          return (
            <button
              key={`${src.doc_id}-${idx}`}
              type="button"
              className={`source-chip ${src.cited ? "source-chip-cited" : "source-chip-related"}`}
              onClick={() => setSelectedIndex(idx)}
            >
              <span className="source-badge">{src.cited ? `[${idx + 1}]` : "liên quan"}</span>
              <span className="source-title">{src.title}</span>
              {locationParts.length > 0 && (
                <span className="source-meta">{locationParts.join(" · ")}</span>
              )}
            </button>
          );
        })}
      </div>

      {activeSource && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={() => setSelectedIndex(null)}
        >
          <div
            className="modal-card"
            role="dialog"
            aria-modal="true"
            aria-labelledby="source-modal-title"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="modal-header">
              <div>
                <span
                  className={`source-badge ${activeSource.cited ? "badge-cited" : "badge-related"}`}
                >
                  {activeSource.cited ? "Trích dẫn trực tiếp" : "Tài liệu liên quan"}
                </span>
                <h3 id="source-modal-title" className="modal-title">
                  {activeSource.title}
                </h3>
              </div>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setSelectedIndex(null)}
              >
                Đóng
              </button>
            </div>

            <div className="modal-meta-row">
              <span>Mã tài liệu: {activeSource.doc_id}</span>
              {activeSource.article && <span>Mục: {activeSource.article}</span>}
              {activeSource.page !== null && <span>Trang: {activeSource.page}</span>}
            </div>

            <div className="modal-snippet">
              <p>{activeSource.snippet}</p>
            </div>

            <div className="modal-footer">
              {isSafeHttpUrl(activeSource.source_url) ? (
                <a
                  href={activeSource.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-link"
                >
                  Mở tài liệu gốc ↗
                </a>
              ) : (
                <span className="muted-note">Chưa có liên kết công khai hợp lệ cho tài liệu này.</span>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
