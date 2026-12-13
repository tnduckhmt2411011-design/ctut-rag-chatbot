"use client";

import { type FormEvent, type KeyboardEvent, type RefObject, useEffect } from "react";

import { CohortSelect } from "@/components/CohortSelect";
import { ArrowUpIcon, StopIcon } from "@/components/Icons";

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  isStreaming: boolean;
  cohort: number | null;
  onCohortChange: (cohort: number | null) => void;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
}

/** Floating rounded chat composer with auto-growing input, cohort selector, and send/stop toggle. */
export function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  isStreaming,
  cohort,
  onCohortChange,
  textareaRef,
}: ComposerProps) {
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) {
      return;
    }
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value, textareaRef]);

  const handleFormSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isStreaming) {
      return;
    }
    onSubmit();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key !== "Enter" ||
      event.shiftKey ||
      event.ctrlKey ||
      event.metaKey ||
      event.altKey
    ) {
      return;
    }
    if (event.nativeEvent.isComposing || event.keyCode === 229) {
      return;
    }
    event.preventDefault();
    if (isStreaming) {
      return;
    }
    onSubmit();
  };

  return (
    <form className="composer-form" onSubmit={handleFormSubmit}>
      <label htmlFor="chat-question-input" className="sr-only">
        Câu hỏi của bạn
      </label>
      <textarea
        ref={textareaRef}
        id="chat-question-input"
        className="textarea-input"
        rows={1}
        maxLength={1000}
        placeholder="Hỏi về quy chế, học phí, học bổng, thủ tục CTUT…"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={handleKeyDown}
      />

      <div className="composer-footer">
        <CohortSelect value={cohort} onChange={onCohortChange} disabled={isStreaming} />

        <div className="composer-actions">
          {value.length >= 800 && <span className="char-counter">{value.length}/1000</span>}
          {isStreaming ? (
            <button
              key="stop"
              type="button"
              className="composer-submit-btn composer-stop-btn"
              aria-label="Dừng trả lời"
              onClick={onStop}
            >
              <StopIcon size={16} />
            </button>
          ) : (
            <button
              key="send"
              type="submit"
              className="composer-submit-btn"
              aria-label="Gửi câu hỏi"
              disabled={value.trim().length === 0}
            >
              <ArrowUpIcon size={16} />
            </button>
          )}
        </div>
      </div>
    </form>
  );
}
