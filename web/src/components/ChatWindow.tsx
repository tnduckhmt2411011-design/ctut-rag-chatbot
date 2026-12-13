"use client";

import { useEffect, useRef, useState } from "react";

import ctutLogo from "@/assets/ctut-logo.png";
import { CitationDrawer } from "@/components/CitationDrawer";
import { Composer } from "@/components/Composer";
import { MessageBubble } from "@/components/MessageBubble";
import { PrivacyNotice } from "@/components/PrivacyNotice";
import { PromptChips } from "@/components/PromptChips";
import { streamChat, submitFeedback } from "@/lib/api";
import {
  createConversationId,
  deriveTitle,
  type StoredConversation,
} from "@/lib/conversations";
import type { ChatMessage } from "@/lib/types";

interface ActiveCitation {
  messageId: string;
  index: number;
}

export interface ChatWindowProps {
  isActive?: boolean;
  initialConversation?: StoredConversation | null;
  onPersist?: (conv: StoredConversation) => void;
  onOpenCalc: () => void;
}

/** Claude-style chat workspace with centered greeting, floating composer, and stream stop support. */
export function ChatWindow({
  isActive = true,
  initialConversation = null,
  onPersist,
  onOpenCalc,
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
  const [noticeDismissed, setNoticeDismissed] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const stopRequestedRef = useRef(false);
  const mountedRef = useRef(true);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const citationTriggerRef = useRef<HTMLElement | null>(null);
  const conversationIdRef = useRef<string | null>(initialConversation?.id ?? null);
  const initialMessagesRef = useRef<ChatMessage[]>(messages);
  const onPersistRef = useRef(onPersist);
  onPersistRef.current = onPersist;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (messages.length === 0) {
      return;
    }
    if (messages.some((m) => m.streaming)) {
      return;
    }
    if (
      messages.length === initialMessagesRef.current.length &&
      messages.every((m, idx) => m === initialMessagesRef.current[idx])
    ) {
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

  const handlePickPrompt = (prompt: string) => {
    setQuestion(prompt);
    setErrorBanner(null);
    requestAnimationFrame(() => {
      if (mountedRef.current) {
        textareaRef.current?.focus();
      }
    });
  };

  const handleStop = () => {
    stopRequestedRef.current = true;
    abortRef.current?.abort();
  };

  const sendQuestion = async (rawQuestion: string) => {
    const cleaned = rawQuestion.trim();
    if (!cleaned || isStreaming || abortRef.current !== null) {
      return;
    }
    stopRequestedRef.current = false;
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
    let completed = false;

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
            if (!mountedRef.current) {
              return;
            }
            if (token) {
              receivedAnyToken = true;
            }
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, content: m.content + token } : m)),
            );
          },
          onSources: (sources) => {
            if (!mountedRef.current) {
              return;
            }
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantMsgId ? { ...m, sources } : m)),
            );
          },
          onDone: (meta) => {
            completed = true;
            if (!mountedRef.current) {
              return;
            }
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
        if (stopRequestedRef.current && !completed && mountedRef.current) {
          stopRequestedRef.current = false;
          if (receivedAnyToken) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, streaming: false, stopped: true } : m,
              ),
            );
          } else {
            setMessages((prev) =>
              prev.filter((m) => m.id !== userMsgId && m.id !== assistantMsgId),
            );
            setQuestion((prev) => (prev.trim() === "" ? cleaned : prev));
          }
        }
        return;
      }
      if (!mountedRef.current) {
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
        stopRequestedRef.current = false;
        if (mountedRef.current) {
          setIsStreaming(false);
        }
        abortRef.current = null;
      }
    }
  };

  const handleFeedback = async (
    backendMessageId: string,
    rating: "up" | "down",
    comment: string | null,
  ): Promise<boolean> => {
    try {
      const res = await submitFeedback({
        message_id: backendMessageId,
        rating,
        comment,
        consent,
      });
      if (!mountedRef.current) {
        return true;
      }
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
      return true;
    } catch (err) {
      if (!mountedRef.current) {
        return false;
      }
      const detail = err instanceof Error ? err.message : "Gửi phản hồi thất bại.";
      setMessages((prev) =>
        prev.map((m) =>
          m.backendMessageId === backendMessageId ? { ...m, feedbackStatus: detail } : m,
        ),
      );
      return false;
    }
  };

  const isEmpty = messages.length === 0;
  const firstUserContent = messages.find((m) => m.role === "user")?.content ?? "";
  const chatTitle =
    initialConversation?.title ?? (firstUserContent ? deriveTitle(firstUserContent) : "");

  return (
    <div className="chat-workspace">
      <section className="chat-main-col" data-empty={isEmpty ? "true" : "false"}>
        {!isEmpty && (
          <div className="chat-header">
            <span className="chat-header-title">{chatTitle}</span>
          </div>
        )}

        <div className="chat-log" aria-live="polite">
          {isEmpty ? (
            <div className="chat-welcome">
              <img
                src={ctutLogo.src}
                alt=""
                width={36}
                height={36}
                className="greeting-mark"
                aria-hidden="true"
              />
              <h2 className="greeting-title">Chào bạn, hôm nay cần tra cứu gì?</h2>
            </div>
          ) : (
            <div className="chat-thread-inner">
              <h2 className="sr-only">Nội dung hội thoại hỏi đáp quy chế</h2>
              {messages.map((msg) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  consent={consent}
                  onConsentChange={setConsent}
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

        <div className="composer-dock">
          {!noticeDismissed && (
            <PrivacyNotice
              onOpenCalc={onOpenCalc}
              onDismiss={() => setNoticeDismissed(true)}
            />
          )}

          <Composer
            value={question}
            onChange={setQuestion}
            onSubmit={() => void sendQuestion(question)}
            onStop={handleStop}
            isStreaming={isStreaming}
            cohort={cohort}
            onCohortChange={setCohort}
            textareaRef={textareaRef}
          />

          {isEmpty && <PromptChips onPick={handlePickPrompt} />}
        </div>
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
