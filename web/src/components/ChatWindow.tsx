"use client";

import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";

import { CitationDrawer } from "@/components/CitationDrawer";
import { CohortSelect } from "@/components/CohortSelect";
import { AlertInfoIcon, SendIcon } from "@/components/Icons";
import { MessageBubble } from "@/components/MessageBubble";
import { streamChat, submitFeedback } from "@/lib/api";
import {
  createConversationId,
  deriveTitle,
  type StoredConversation,
} from "@/lib/conversations";
import type { ChatMessage } from "@/lib/types";

interface SampleCard {
  tag: string;
  question: string;
}

const SAMPLE_QUESTIONS: SampleCard[] = [
  {
    tag: "QĐ 447/2025",
    question: "Điều kiện xét học bổng khuyến khích học tập theo QĐ 447/2025?",
  },
  {
    tag: "QĐ 336/2025",
    question: "Thang điểm chữ và điểm hệ 4 của CTUT quy đổi như thế nào?",
  },
  {
    tag: "Thủ tục học vụ",
    question: "Thủ tục xin bảo lưu kết quả học tập cần hồ sơ gì?",
  },
  {
    tag: "Học phí CTUT",
    question: "Mức thu học phí theo tín chỉ hiện hành được quy định thế nào?",
  },
];

interface ActiveCitation {
  messageId: string;
  index: number;
}

export interface ChatWindowProps {
  isActive?: boolean;
  externalDraft?: { id: number; text: string } | null;
  initialConversation?: StoredConversation | null;
  onPersist?: (conv: StoredConversation) => void;
}

export function ChatWindow({
  isActive = true,
  externalDraft = null,
  initialConversation = null,
  onPersist,
}: ChatWindowProps) {
  const [messages, setMessages] = useState<ChatMessage[]>(() =>
    initialConversation ? initialConversation.messages : [],
  );
  const [question, setQuestion] = useState("");
  const [cohort, setCohort] = useState<number | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(
    () => initialConversation?.sessionId ?? null,
  );
  const [consent, setConsent] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<ActiveCitation | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const citationTriggerRef = useRef<HTMLElement | null>(null);
  const handledDraftIdRef = useRef<number | null>(null);
  const conversationIdRef = useRef<string | null>(initialConversation?.id ?? null);
  const initialMessagesRef = useRef<ChatMessage[]>(messages);
  const onPersistRef = useRef(onPersist);
  onPersistRef.current = onPersist;

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (messages.length === 0) {
      return;
    }
    if (messages.some((m) => m.streaming)) {
      return;
    }
    if (messages === initialMessagesRef.current) {
      return;
    }
    const id = conversationIdRef.current ?? createConversationId();
    conversationIdRef.current = id;
    const firstUserMessage = messages.find((m) => m.role === "user");
    onPersistRef.current?.({
      id,
      title: deriveTitle(firstUserMessage?.content ?? ""),
      sessionId,
      messages,
      updatedAt: Date.now(),
    });
  }, [messages, sessionId]);

  useEffect(() => {
    if (!isActive) {
      setActiveCitation(null);
    }
  }, [isActive]);

  useEffect(() => {
    if (!externalDraft || externalDraft.id === handledDraftIdRef.current) {
      return;
    }
    handledDraftIdRef.current = externalDraft.id;
    setQuestion(externalDraft.text);
    setErrorBanner(null);
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
    });
  }, [externalDraft]);

  useEffect(() => {
    if (messages.length === 0) {
      return;
    }
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    bottomRef.current?.scrollIntoView({
      behavior: prefersReducedMotion ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length]);

  const activeMessage = activeCitation
    ? messages.find((m) => m.id === activeCitation.messageId) ?? null
    : null;

  const handleSelectSource = (
    messageId: string,
    index: number,
    triggerEl: HTMLElement,
  ) => {
    citationTriggerRef.current = triggerEl;
    setActiveCitation({ messageId, index });
  };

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
    let receivedAnyToken = false;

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
            if (token) {
              receivedAnyToken = true;
            }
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
      if (!receivedAnyToken) {
        setMessages((prev) =>
          prev.filter((m) => m.id !== userMsgId && m.id !== assistantMsgId),
        );
        setQuestion((prev) => (prev.trim() === "" ? cleaned : prev));
      } else {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId ? { ...m, streaming: false, error: msg } : m,
          ),
        );
      }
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
    void sendQuestion(question);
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
    <div className="chat-workspace">
      <section className="chat-main-col">
        <div className="panel-toolbar">
          <CohortSelect value={cohort} onChange={setCohort} disabled={isStreaming} />
        </div>

        <div className="notice-box notice-warning">
          <AlertInfoIcon size={18} className="notice-icon" />
          <div className="notice-body">
            <p>Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý.</p>
            <p className="notice-subtext">
              Để tính điểm trực tiếp trên máy chủ dự án mà không qua AI bên ngoài, hãy dùng thẻ{" "}
              <strong>Tính GPA &amp; Học bổng</strong>.
            </p>
          </div>
        </div>

        <div className="chat-log" aria-live="polite">
          {messages.length === 0 ? (
            <div className="welcome-blueprint">
              <div className="blueprint-header">
                <h2>Hỏi đáp quy chế, học vụ &amp; học bổng CTUT</h2>
                <p>
                  Tra cứu văn bản công khai kèm trích dẫn điều khoản và trang gốc. Chọn gợi ý hoặc
                  nhập câu hỏi bên dưới:
                </p>
              </div>
              <div className="bento-grid">
                {SAMPLE_QUESTIONS.map((sample) => (
                  <button
                    key={sample.question}
                    type="button"
                    className="bento-card"
                    onClick={() => void sendQuestion(sample.question)}
                  >
                    <span className="bento-tag">{sample.tag}</span>
                    <span>{sample.question}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="chat-thread-inner">
              <h2 className="sr-only">Nội dung hội thoại hỏi đáp quy chế</h2>
              {messages.map((msg) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  activeSourceIndex={
                    activeCitation && activeCitation.messageId === msg.id
                      ? activeCitation.index
                      : null
                  }
                  onSelectSource={(idx, el) => handleSelectSource(msg.id, idx, el)}
                  onFeedback={handleFeedback}
                />
              ))}
            </div>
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
            ref={textareaRef}
            id="chat-question-input"
            className="textarea-input"
            rows={2}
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
                <SendIcon size={16} />
                <span>{isStreaming ? "Đang trả lời..." : "Gửi câu hỏi"}</span>
              </button>
            </div>
          </div>
        </form>
      </section>

      <CitationDrawer
        sources={activeMessage ? activeMessage.sources : []}
        selectedIndex={activeCitation ? activeCitation.index : null}
        onSelectIndex={(index) =>
          setActiveCitation((prev) => (prev ? { ...prev, index } : null))
        }
        onClose={() => setActiveCitation(null)}
        triggerEl={citationTriggerRef.current}
      />
    </div>
  );
}
