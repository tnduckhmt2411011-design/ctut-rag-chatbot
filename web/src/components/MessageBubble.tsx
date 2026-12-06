"use client";

import { useState } from "react";

import { SourceList } from "@/components/SourceList";
import type { ChatMessage } from "@/lib/types";

interface MessageBubbleProps {
  message: ChatMessage;
  onFeedback: (backendMessageId: string, rating: "up" | "down", comment: string | null) => Promise<void>;
}

export function MessageBubble({ message, onFeedback }: MessageBubbleProps) {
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
          {isUser ? "Sinh viên" : "Trợ lý CTUT"}
          {message.refused && <span className="tag-refused">Từ chối an toàn</span>}
        </div>

        <div className="msg-content">
          {message.content ? (
            <p>{message.content}</p>
          ) : message.streaming ? (
            <p className="muted-note">Đang tìm tài liệu và tạo câu trả lời...</p>
          ) : null}
          {message.error && <p className="error-inline">{message.error}</p>}
        </div>

        {!isUser && <SourceList sources={message.sources} />}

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
                👍 Hữu ích
              </button>
              <button
                type="button"
                className={`btn-vote ${message.feedbackRating === "down" ? "btn-vote-active" : ""}`}
                aria-label="Chưa chính xác"
                disabled={submitting || Boolean(message.feedbackRating)}
                onClick={() => handleVote("down")}
              >
                👎 Chưa đúng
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
              <p className="feedback-status">{message.feedbackStatus}</p>
            )}
          </div>
        )}
      </div>
    </article>
  );
}
