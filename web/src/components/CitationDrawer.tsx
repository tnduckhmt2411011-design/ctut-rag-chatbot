"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { CloseIcon, ExternalLinkIcon } from "@/components/Icons";
import { isSafeHttpUrl } from "@/lib/api";
import { getSourceFreshnessMeta } from "@/lib/sourceFreshness";
import type { SourceItem } from "@/lib/types";

interface CitationDrawerProps {
  sources: SourceItem[];
  selectedIndex: number | null;
  onSelectIndex: (index: number) => void;
  onClose: () => void;
  triggerEl: HTMLElement | null;
}

export function CitationDrawer({
  sources,
  selectedIndex,
  onSelectIndex,
  onClose,
  triggerEl,
}: CitationDrawerProps) {
  const [isCompactViewport, setIsCompactViewport] = useState(false);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const wasOpenRef = useRef(false);

  const activeSource =
    selectedIndex !== null && selectedIndex >= 0 && selectedIndex < sources.length
      ? sources[selectedIndex]
      : null;
  const isOpen = activeSource !== null;

  useEffect(() => {
    const media = window.matchMedia("(max-width: 1099px)");
    const sync = () => setIsCompactViewport(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  const handleClose = useCallback(() => {
    const opener = triggerEl;
    onClose();
    if (opener && opener.isConnected) {
      requestAnimationFrame(() => opener.focus());
    }
  }, [onClose, triggerEl]);

  useEffect(() => {
    if (isOpen && !wasOpenRef.current) {
      requestAnimationFrame(() => closeBtnRef.current?.focus());
    }
    wasOpenRef.current = isOpen;
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        handleClose();
        return;
      }
      if (event.key === "Tab" && isCompactViewport && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ),
        );
        if (focusables.length === 0) {
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;
        if (!(active instanceof HTMLElement) || !dialogRef.current.contains(active)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
          return;
        }
        if (event.shiftKey && active === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && active === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, isCompactViewport, handleClose]);

  if (!activeSource || selectedIndex === null) {
    return null;
  }

  const freshnessMeta = getSourceFreshnessMeta(activeSource);

  const drawerBody = (
    <div
      ref={dialogRef}
      className={isCompactViewport ? "modal-card" : "citation-drawer"}
      role="dialog"
      aria-modal={isCompactViewport ? "true" : "false"}
      aria-labelledby="source-modal-title"
      onClick={(e) => e.stopPropagation()}
    >
      <div className="modal-header">
        <div className="modal-heading-group">
          <div className="modal-badge-row">
            <span
              className={`source-badge ${activeSource.cited ? "badge-cited" : "badge-related"}`}
            >
              {activeSource.cited ? "Trích dẫn trực tiếp" : "Tài liệu liên quan"}
            </span>
            {freshnessMeta && (
              <span className={`source-freshness source-freshness-${freshnessMeta.tone}`}>
                {freshnessMeta.drawerLabel}
              </span>
            )}
          </div>
          <h2 id="source-modal-title" className="modal-title">
            {activeSource.title}
          </h2>
        </div>
        <button
          ref={closeBtnRef}
          type="button"
          className="drawer-close-btn"
          aria-label="Đóng"
          title="Đóng"
          onClick={handleClose}
        >
          <CloseIcon size={18} />
        </button>
      </div>

      {sources.length > 1 && (
        <div className="drawer-switcher" aria-label="Chuyển đổi tài liệu đối chiếu">
          {sources.map((src, idx) => (
            <button
              key={`${src.doc_id}-${idx}`}
              type="button"
              className={`drawer-tab ${idx === selectedIndex ? "drawer-tab-active" : ""}`}
              onClick={() => onSelectIndex(idx)}
            >
              Nguồn [{idx + 1}]
            </button>
          ))}
        </div>
      )}

      <div className="modal-meta-row">
        <span className="meta-pill">Mã tài liệu: {activeSource.doc_id}</span>
        {activeSource.article && <span className="meta-pill">Mục: {activeSource.article}</span>}
        {activeSource.page !== null && <span className="meta-pill">Trang: {activeSource.page}</span>}
        {freshnessMeta?.formattedDate && (
          <span className="meta-pill">Ban hành: {freshnessMeta.formattedDate}</span>
        )}
      </div>

      {freshnessMeta?.supersededNotice && (
        <div className="modal-superseded-note" role="note">
          {freshnessMeta.supersededNotice}
        </div>
      )}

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
            <span>Mở tài liệu gốc</span>
            <ExternalLinkIcon size={15} />
          </a>
        ) : (
          <span className="muted-note">
            Chưa có liên kết công khai hợp lệ cho tài liệu này.
          </span>
        )}
      </div>
    </div>
  );

  if (isCompactViewport) {
    return (
      <div className="modal-backdrop" role="presentation" onClick={handleClose}>
        {drawerBody}
      </div>
    );
  }

  return drawerBody;
}
