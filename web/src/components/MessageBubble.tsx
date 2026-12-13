"use client";

import { MarkdownContent } from "@/components/MarkdownContent";
import { MessageActions } from "@/components/MessageActions";
import { SourceList } from "@/components/SourceList";
import type { ChatMessage } from "@/lib/types";

export interface MessageBubbleProps {
  message: ChatMessage;
  consent: boolean;
  onConsentChange: (v: boolean) => void;
  activeSourceIndex: number | null;
  onSelectSource: (index: number, triggerEl: HTMLElement) => void;
  onFeedback: (
    backendMessageId: string,
    rating: "up" | "down",
    comment: string | null,
  ) => Promise<boolean>;
}

/** Claude-style message row: warm right-aligned user bubble, plain borderless assistant answer. */
export function MessageBubble({
  message,
  consent,
  onConsentChange,
  activeSourceIndex,
  onSelectSource,
  onFeedback,
}: MessageBubbleProps) {
  const isUser = message.role === "user";

  return (
    <article className={`msg-row ${isUser ? "msg-row-user" : "msg-row-assistant"}`}>
      <div className={`msg-bubble ${isUser ? "msg-bubble-user" : "msg-bubble-assistant"}`}>
        <div className="msg-role-label">
          <span className="sr-only">{isUser ? "Sinh viên" : "Trợ lý CTUT"}</span>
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
            <p className="typing-indicator muted-note">
              <span className="typing-dots" aria-hidden="true">
                <span />
                <span />
                <span />
              </span>
              <span>Đang tìm tài liệu và tạo câu trả lời...</span>
            </p>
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

        {!isUser && (
          <MessageActions
            message={message}
            consent={consent}
            onConsentChange={onConsentChange}
            onFeedback={onFeedback}
          />
        )}
      </div>
    </article>
  );
}
