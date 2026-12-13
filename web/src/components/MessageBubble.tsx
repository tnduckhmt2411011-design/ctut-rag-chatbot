"use client";

import { useState } from "react";

import { ThumbDownIcon, ThumbUpIcon } from "@/components/Icons";
import { MarkdownContent } from "@/components/MarkdownContent";
import { SourceList } from "@/components/SourceList";
import type { ChatMessage } from "@/lib/types";

interface MessageBubbleProps {
  message: ChatMessage;
  activeSourceIndex: number | null;
  onSelectSource: (index: number, triggerEl: HTMLElement) => void;
  onFeedback: (
    backendMessageId: string,
    rating: "up" | "down",
    comment: string | null,
  ) => Promise<void>;
}

export function MessageBubble({
  message,
  activeSourceIndex,
  onSelectSource,
  onFeedback,
}: MessageBubbleProps) {
  const [comment, setComment] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleVote = async (rating: "up" | "down") => {
    if (!message.backendMessageId || submitting) {
      return;
    }
    setSubmitting(true);
    try {
      const cleaned = comment.trim() ? comment.trim() : null;
      await onFeedback(message.backendMessageId, rating, cleaned);
    } finally {
      setSubmitting(false);
    }
  };

  const isUser = message.role === "user";

  return (
    <article className={`msg-row ${isUser ? "msg-row-user" : "msg-row-assistant"}`}>
      <div className={`msg-bubble ${isUser ? "msg-bubble-user" : "msg-bubble-assistant"}`}>
        <div className="msg-role-label">
          <span>{isUser ? "Sinh viên" : "Trợ lý CTUT"}</span>
          {message.refused && <span className="tag-refused">Từ chối an toàn</span>}
        </div>

        <div className="msg-content">
          {message.content ? (
            isUser ? (
              <p>{message.content}</p>
            ) : (
              <MarkdownContent
                content={message.content}
                sources={message.sources}
                onSelectSource={onSelectSource}
              />
            )
          ) : message.streaming ? (
            <p className="muted-note">Đang tìm tài liệu và tạo câu trả lời...</p>
          ) : null}
          {message.stopped && <p className="muted-note">Đã dừng tạo câu trả lời.</p>}
          {message.error && <p className="error-inline">{message.error}</p>}
        </div>

        {!isUser && (
          <SourceList
            sources={message.sources}
            activeSourceIndex={activeSourceIndex}
            onSelectSource={onSelectSource}
          />
        )}

        {!isUser && !message.streaming && message.backendMessageId && (
          <div className="feedback-bar">
            <div className="feedback-actions">
              <button
                type="button"
                className={`btn-vote ${message.feedbackRating === "up" ? "btn-vote-active" : ""}`}
                aria-label="Hữu ích"
                disabled={submitting || Boolean(message.feedbackRating)}
                onClick={() => handleVote("up")}
              >
                <ThumbUpIcon size={15} />
                <span>Hữu ích</span>
              </button>
              <button
                type="button"
                className={`btn-vote ${message.feedbackRating === "down" ? "btn-vote-active" : ""}`}
                aria-label="Chưa chính xác"
                disabled={submitting || Boolean(message.feedbackRating)}
                onClick={() => handleVote("down")}
              >
                <ThumbDownIcon size={15} />
                <span>Chưa đúng</span>
              </button>
              {!message.feedbackRating && (
                <input
                  type="text"
                  className="feedback-comment-input"
                  aria-label="Góp ý thêm (tùy chọn)"
                  placeholder="Góp ý thêm (tùy chọn)..."
                  maxLength={500}
                  value={comment}
                  disabled={submitting}
                  onChange={(e) => setComment(e.target.value)}
                />
              )}
            </div>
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
        )}
      </div>
    </article>
  );
}
