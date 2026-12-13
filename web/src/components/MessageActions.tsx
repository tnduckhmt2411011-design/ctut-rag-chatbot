"use client";

import { useEffect, useRef, useState } from "react";

import { CheckIcon, CopyIcon, ThumbDownIcon, ThumbUpIcon } from "@/components/Icons";
import type { ChatMessage } from "@/lib/types";

export interface MessageActionsProps {
  message: ChatMessage;
  consent: boolean;
  onConsentChange: (v: boolean) => void;
  onFeedback: (
    backendMessageId: string,
    rating: "up" | "down",
    comment: string | null,
  ) => Promise<boolean>;
}

type CopyState = "idle" | "copied" | "failed";

/** Compact Claude-style message action row with safe clipboard copy and expandable feedback panel. */
export function MessageActions({
  message,
  consent,
  onConsentChange,
  onFeedback,
}: MessageActionsProps) {
  const [copyState, setCopyState] = useState<CopyState>("idle");
  const [pendingRating, setPendingRating] = useState<"up" | "down" | null>(null);
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
    };
  }, []);

  const canCopy = !message.streaming && message.content.trim().length > 0;
  const canFeedback = !message.streaming && Boolean(message.backendMessageId);

  if (!canCopy && !canFeedback && !message.feedbackStatus) {
    return null;
  }

  const scheduleCopyReset = (delayMs: number) => {
    if (copyTimerRef.current !== null) {
      clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = setTimeout(() => {
      if (mountedRef.current) {
        setCopyState("idle");
      }
      copyTimerRef.current = null;
    }, delayMs);
  };

  const handleCopy = async () => {
    try {
      if (
        typeof navigator === "undefined" ||
        !navigator.clipboard ||
        typeof navigator.clipboard.writeText !== "function"
      ) {
        setCopyState("failed");
        scheduleCopyReset(3000);
        return;
      }
      await navigator.clipboard.writeText(message.content);
      if (!mountedRef.current) {
        return;
      }
      setCopyState("copied");
      scheduleCopyReset(2000);
    } catch {
      if (!mountedRef.current) {
        return;
      }
      setCopyState("failed");
      scheduleCopyReset(3000);
    }
  };

  const handleToggleThumb = (rating: "up" | "down") => {
    if (submitting || message.feedbackRating) {
      return;
    }
    setPendingRating((prev) => (prev === rating ? null : rating));
  };

  const handleCancelFeedback = () => {
    setPendingRating(null);
    setComment("");
  };

  const handleSubmitFeedback = async () => {
    if (!message.backendMessageId || !pendingRating || submitting) {
      return;
    }
    setSubmitting(true);
    try {
      const cleaned = comment.trim() ? comment.trim() : null;
      const ok = await onFeedback(message.backendMessageId, pendingRating, cleaned);
      if (!mountedRef.current) {
        return;
      }
      if (ok) {
        setPendingRating(null);
        setComment("");
      }
    } finally {
      if (mountedRef.current) {
        setSubmitting(false);
      }
    }
  };

  const isUpActive = message.feedbackRating === "up" || pendingRating === "up";
  const isDownActive = message.feedbackRating === "down" || pendingRating === "down";
  const copyStatusText =
    copyState === "copied"
      ? "Đã sao chép"
      : copyState === "failed"
        ? "Không sao chép được"
        : "";

  return (
    <div className="msg-actions-wrap">
      {(canCopy || canFeedback) && (
        <div className="msg-actions">
          {canCopy && (
            <button
              type="button"
              className={`msg-action-btn ${copyState === "copied" ? "msg-action-btn-copied" : ""}`}
              aria-label="Sao chép câu trả lời"
              title="Sao chép câu trả lời"
              onClick={() => void handleCopy()}
            >
              {copyState === "copied" ? <CheckIcon size={16} /> : <CopyIcon size={16} />}
            </button>
          )}

          {canFeedback && (
            <>
              <button
                type="button"
                className={`msg-action-btn ${isUpActive ? "msg-action-btn-active" : ""}`}
                aria-label="Hữu ích"
                title="Hữu ích"
                aria-pressed={isUpActive}
                disabled={submitting || Boolean(message.feedbackRating)}
                onClick={() => handleToggleThumb("up")}
              >
                <ThumbUpIcon size={15} />
              </button>
              <button
                type="button"
                className={`msg-action-btn ${isDownActive ? "msg-action-btn-active" : ""}`}
                aria-label="Chưa chính xác"
                title="Chưa chính xác"
                aria-pressed={isDownActive}
                disabled={submitting || Boolean(message.feedbackRating)}
                onClick={() => handleToggleThumb("down")}
              >
                <ThumbDownIcon size={15} />
              </button>
            </>
          )}

          {canCopy && (
            <span
              className={`copy-status ${copyState === "failed" ? "copy-status-error" : ""}`}
              role="status"
            >
              {copyStatusText}
            </span>
          )}
        </div>
      )}

      {canFeedback && pendingRating && !message.feedbackRating && (
        <div className="feedback-panel" role="group" aria-label="Gửi phản hồi">
          <label className="consent-toggle">
            <input
              type="checkbox"
              checked={consent}
              disabled={submitting}
              onChange={(e) => onConsentChange(e.target.checked)}
            />
            <span>Đồng ý lưu góp ý ẩn danh (không lưu nội dung câu hỏi)</span>
          </label>
          <input
            type="text"
            className="feedback-comment-input"
            aria-label="Góp ý thêm (tùy chọn)"
            placeholder="Góp ý thêm (tùy chọn)..."
            maxLength={500}
            value={comment}
            disabled={submitting}
            onChange={(e) => setComment(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                void handleSubmitFeedback();
              }
            }}
          />
          <div className="feedback-panel-actions">
            <button
              type="button"
              className="btn-secondary feedback-cancel-btn"
              disabled={submitting}
              onClick={handleCancelFeedback}
            >
              Hủy
            </button>
            <button
              type="button"
              className="btn-primary feedback-submit-btn"
              disabled={submitting}
              onClick={() => void handleSubmitFeedback()}
            >
              Gửi phản hồi
            </button>
          </div>
        </div>
      )}

      {message.feedbackStatus && (
        <p
          className={`feedback-status ${
            !message.feedbackRating
              ? "feedback-status-error"
              : message.feedbackStatus === "Đã ghi nhận phản hồi."
                ? "feedback-status-pass"
                : "feedback-status-muted"
          }`}
        >
          {message.feedbackStatus}
        </p>
      )}
    </div>
  );
}
