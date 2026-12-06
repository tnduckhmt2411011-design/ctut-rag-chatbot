"use client";

import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { CohortSelect } from "@/components/CohortSelect";
import { MessageBubble } from "@/components/MessageBubble";
import { streamChat, submitFeedback } from "@/lib/api";
import type { ChatMessage } from "@/lib/types";

const SAMPLE_QUESTIONS = [
  "Điều kiện xét học bổng khuyến khích học tập theo QĐ 447/2025?",
  "Thang điểm chữ và điểm hệ 4 của CTUT quy đổi như thế nào?",
  "Thủ tục xin bảo lưu kết quả học tập cần hồ sơ gì?",
];

export function ChatWindow() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [cohort, setCohort] = useState<number | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [consent, setConsent] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length]);

  const sendQuestion = async (rawQuestion: string) => {
    const cleaned = rawQuestion.trim();
    if (!cleaned || isStreaming) {
      return;
    }
    setErrorBanner(null);
    const userMsgId = `u-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const assistantMsgId = `a-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: cleaned, sources: [] },
      {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        sources: [],
        streaming: true,
      },
    ]);
    setQuestion("");
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat(
        {
          question: cleaned,
          session_id: sessionId,
          cohort,
          consent: false,
        },
        {
          onToken: (token) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, content: m.content + token } : m)),
            );
          },
          onSources: (sources) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, sources } : m)),
            );
          },
          onDone: (meta) => {
            if (meta.session_id) {
              setSessionId(meta.session_id);
            }
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      streaming: false,
                      refused: meta.refused,
                      backendMessageId: meta.message_id || null,
                    }
                  : m,
              ),
            );
          },
        },
        controller.signal,
      );
    } catch (err) {
      if (
        controller.signal.aborted ||
        (err instanceof DOMException && err.name === "AbortError")
      ) {
        return;
      }
      const msg =
        err instanceof Error && err.message
          ? err.message
          : "Không thể nhận câu trả lời từ máy chủ.";
      setErrorBanner(msg);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantMsgId ? { ...m, streaming: false, error: msg } : m,
        ),
      );
    } finally {
      if (abortRef.current === controller) {
        setIsStreaming(false);
        abortRef.current = null;
      }
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void sendQuestion(question);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void sendQuestion(question);
    }
  };

  const handleReset = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setMessages([]);
    setSessionId(null);
    setErrorBanner(null);
    setIsStreaming(false);
  };

  const handleFeedback = async (
    backendMessageId: string,
    rating: "up" | "down",
    comment: string | null,
  ) => {
    try {
      const res = await submitFeedback({
        message_id: backendMessageId,
        rating,
        comment,
        consent,
      });
      setMessages((prev) =>
        prev.map((m) =>
          m.backendMessageId === backendMessageId
            ? {
                ...m,
                feedbackRating: rating,
                feedbackStatus: res.recorded
                  ? "Đã ghi nhận phản hồi."
                  : "Phản hồi chưa lưu vì bạn chưa bật đồng ý.",
              }
            : m,
        ),
      );
    } catch (err) {
      const detail = err instanceof Error ? err.message : "Gửi phản hồi thất bại.";
      setMessages((prev) =>
        prev.map((m) =>
          m.backendMessageId === backendMessageId ? { ...m, feedbackStatus: detail } : m,
        ),
      );
    }
  };

  return (
    <section className="panel-card">
      <div className="panel-toolbar">
        <CohortSelect value={cohort} onChange={setCohort} disabled={isStreaming} />
        <button
          type="button"
          className="btn-secondary"
          onClick={handleReset}
          disabled={messages.length === 0 && !isStreaming}
        >
          Cuộc trò chuyện mới
        </button>
      </div>

      <div className="notice-box notice-warning">
        <p>Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý.</p>
        <p className="notice-subtext">
          Để tính điểm trực tiếp trên máy chủ dự án mà không qua AI bên ngoài, hãy dùng thẻ{" "}
          <strong>Tính GPA &amp; Học bổng</strong>.
        </p>
      </div>

      <div className="chat-log" aria-live="polite">
        {messages.length === 0 ? (
          <div className="empty-state">
            <h2>Hỏi đáp quy chế, học vụ &amp; học bổng CTUT</h2>
            <p>Chọn câu hỏi gợi ý bên dưới hoặc nhập thắc mắc của bạn:</p>
            <div className="sample-list">
              {SAMPLE_QUESTIONS.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  className="sample-chip"
                  onClick={() => void sendQuestion(sample)}
                >
                  {sample}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <MessageBubble key={msg.id} message={msg} onFeedback={handleFeedback} />
          ))
        )}
        <div ref={bottomRef} />
      </div>

      {errorBanner && (
        <div className="error-banner" role="alert">
          {errorBanner}
        </div>
      )}

      <form className="composer-form" onSubmit={handleSubmit}>
        <label htmlFor="chat-question-input" className="field-label">
          Câu hỏi của bạn
        </label>
        <textarea
          id="chat-question-input"
          className="textarea-input"
          rows={3}
          maxLength={1000}
          placeholder="Nhập câu hỏi về quy chế đào tạo, học phí, học bổng, thủ tục CTUT..."
          value={question}
          disabled={isStreaming}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
        />

        <div className="composer-footer">
          <label className="consent-toggle">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
            />
            <span>Đồng ý lưu góp ý ẩn danh (không lưu nội dung câu hỏi)</span>
          </label>

          <div className="composer-actions">
            <span className="char-counter">{question.length}/1000</span>
            <button
              type="submit"
              className="btn-primary"
              disabled={isStreaming || question.trim().length === 0}
            >
              {isStreaming ? "Đang trả lời..." : "Gửi câu hỏi"}
            </button>
          </div>
        </div>
      </form>
    </section>
  );
}
