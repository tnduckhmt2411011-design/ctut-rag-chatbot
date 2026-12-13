"use client";

import { useEffect, useRef } from "react";

import ctutLogo from "@/assets/ctut-logo.png";
import {
  ArrowRightIcon,
  BookOpenIcon,
  CalculatorIcon,
  CloseIcon,
  FileTextIcon,
  MessageIcon,
  PanelLeftIcon,
  PlusIcon,
  TrashIcon,
} from "@/components/Icons";
import { ThemeToggle } from "@/components/ThemeToggle";
import type { StoredConversation } from "@/lib/conversations";
import type { ThemePreference } from "@/lib/preferences";

export type ActiveTab = "chat" | "calc";

interface TopicShortcut {
  label: string;
  docHint: string;
  prompt: string;
}

const TOPIC_SHORTCUTS: TopicShortcut[] = [
  {
    label: "Quy chế đào tạo",
    docHint: "QĐ 336/2025",
    prompt: "Thang điểm chữ, điểm hệ 4 và xếp loại học lực CTUT được quy định thế nào?",
  },
  {
    label: "Học phí & Miễn giảm",
    docHint: "Thông báo HP",
    prompt: "Mức thu học phí theo tín chỉ và đối tượng miễn giảm học phí tại CTUT?",
  },
  {
    label: "Học bổng KKHT",
    docHint: "QĐ 447/2025",
    prompt: "Điều kiện và mức xét học bổng khuyến khích học tập theo QĐ 447/2025 là gì?",
  },
  {
    label: "Thủ tục học vụ",
    docHint: "Bảo lưu / Rút HP",
    prompt: "Thủ tục xin bảo lưu kết quả học tập hoặc rút học phần cần hồ sơ gì?",
  },
];

export interface AppSidebarProps {
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  onNewChat: () => void;
  conversations: StoredConversation[];
  activeConversationId: string | null;
  onOpenConversation: (id: string) => void;
  onDeleteConversation: (id: string) => void;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  theme: ThemePreference;
  onCycleTheme: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onPickTopic: (prompt: string) => void;
  isMobileViewport?: boolean;
}

/** Claude-style collapsible navigation sidebar and mobile off-canvas drawer. */
export function AppSidebar({
  activeTab,
  onSelectTab,
  onNewChat,
  conversations,
  activeConversationId,
  onOpenConversation,
  onDeleteConversation,
  collapsed,
  onToggleCollapsed,
  theme,
  onCycleTheme,
  mobileOpen,
  onCloseMobile,
  onPickTopic,
  isMobileViewport = false,
}: AppSidebarProps) {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const prevMobileOpenRef = useRef(false);

  // Mobile off-canvas drawer always displays full labels regardless of desktop collapse state.
  const effectiveCollapsed = collapsed && !mobileOpen && !isMobileViewport;
  const collapseLabel = collapsed ? "Mở rộng thanh bên" : "Thu gọn thanh bên";

  useEffect(() => {
    if (mobileOpen && !prevMobileOpenRef.current) {
      closeBtnRef.current?.focus();
    }
    prevMobileOpenRef.current = mobileOpen;
  }, [mobileOpen]);

  return (
    <aside
      id="app-sidebar"
      className="app-sidebar"
      aria-label="Điều hướng và lịch sử trò chuyện"
      data-collapsed={effectiveCollapsed ? "true" : "false"}
      data-mobile-open={mobileOpen ? "true" : "false"}
      inert={isMobileViewport && !mobileOpen}
    >
      <div className="sidebar-brand">
        <div className="brand-row">
          <span className="brand-crest">
            <img
              src={ctutLogo.src}
              alt=""
              width={32}
              height={32}
              className="brand-crest-img"
              aria-hidden="true"
            />
          </span>
          <div className={effectiveCollapsed ? "brand-copy sr-only" : "brand-copy"}>
            <h1 className="site-title">Trợ lý CTUT</h1>
            {!effectiveCollapsed && (
              <p className="site-subtitle">Quy chế · Học vụ · Học bổng</p>
            )}
          </div>
        </div>

        <button
          type="button"
          className="sidebar-collapse-btn"
          aria-label={collapseLabel}
          title={collapseLabel}
          aria-expanded={!collapsed}
          aria-controls="app-sidebar"
          onClick={onToggleCollapsed}
        >
          <PanelLeftIcon size={18} />
        </button>

        <button
          ref={closeBtnRef}
          type="button"
          className="sidebar-close-btn"
          aria-label="Đóng menu"
          onClick={onCloseMobile}
        >
          <CloseIcon size={18} />
        </button>
      </div>

      <button
        type="button"
        className="new-chat-btn"
        title="Cuộc trò chuyện mới"
        onClick={onNewChat}
      >
        <span className="new-chat-icon" aria-hidden="true">
          <PlusIcon size={14} />
        </span>
        <span className={effectiveCollapsed ? "sr-only" : undefined}>
          Cuộc trò chuyện mới
        </span>
      </button>

      <nav className="tab-nav" role="tablist" aria-label="Chức năng chính">
        <button
          id="tab-chat"
          type="button"
          role="tab"
          aria-selected={activeTab === "chat"}
          aria-controls="panel-chat"
          className={`tab-btn ${activeTab === "chat" ? "tab-btn-active" : ""}`}
          title="Hỏi đáp quy chế"
          onClick={() => onSelectTab("chat")}
        >
          <BookOpenIcon size={17} />
          <span className={effectiveCollapsed ? "sr-only" : undefined}>Hỏi đáp quy chế</span>
        </button>
        <button
          id="tab-calc"
          type="button"
          role="tab"
          aria-selected={activeTab === "calc"}
          aria-controls="panel-calc"
          className={`tab-btn ${activeTab === "calc" ? "tab-btn-active" : ""}`}
          title="Tính GPA & Học bổng"
          onClick={() => onSelectTab("calc")}
        >
          <CalculatorIcon size={17} />
          <span className={effectiveCollapsed ? "sr-only" : undefined}>
            Tính GPA &amp; Học bổng
          </span>
        </button>
      </nav>

      {!effectiveCollapsed && (
        <div className="sidebar-scroll">
          <section className="sidebar-recents" aria-labelledby="sidebar-recents-heading">
            <div className="sidebar-section-head">
              <h2 id="sidebar-recents-heading" className="sidebar-section-title">
                Gần đây
              </h2>
              <p className="sidebar-hint">Chỉ lưu trong tab này</p>
            </div>

            {conversations.length === 0 ? (
              <p className="recent-empty">Chưa có cuộc trò chuyện nào trong phiên này.</p>
            ) : (
              <ul className="recent-list">
                {conversations.map((conv) => {
                  const isCurrent = conv.id === activeConversationId;
                  return (
                    <li key={conv.id} className="recent-row">
                      <button
                        type="button"
                        className="recent-item"
                        aria-current={isCurrent ? "page" : undefined}
                        title={conv.title}
                        onClick={() => onOpenConversation(conv.id)}
                      >
                        <MessageIcon size={15} className="recent-item-icon" />
                        <span className="recent-item-title">{conv.title}</span>
                      </button>
                      <button
                        type="button"
                        className="recent-delete"
                        aria-label={`Xóa cuộc trò chuyện: ${conv.title}`}
                        title={`Xóa cuộc trò chuyện: ${conv.title}`}
                        onClick={() => onDeleteConversation(conv.id)}
                      >
                        <TrashIcon size={14} />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <div className="sidebar-topics" aria-label="Chủ đề tra cứu nhanh">
            <p className="sidebar-section-title">Chủ đề tra cứu nhanh</p>
            <div className="topic-list">
              {TOPIC_SHORTCUTS.map((topic) => (
                <button
                  key={topic.label}
                  type="button"
                  className="topic-shortcut"
                  onClick={() => onPickTopic(topic.prompt)}
                >
                  <span className="topic-main">
                    <span className="topic-label">{topic.label}</span>
                    <span className="topic-hint">{topic.docHint}</span>
                  </span>
                  <ArrowRightIcon size={14} className="topic-arrow" />
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      <div className="sidebar-footer">
        <ThemeToggle theme={theme} onCycle={onCycleTheme} compact={effectiveCollapsed} />
        <div className="sidebar-meta-line" title="76 văn bản công khai hiệu lực">
          <FileTextIcon size={15} />
          <span className={effectiveCollapsed ? "sr-only" : undefined}>
            76 văn bản công khai hiệu lực
          </span>
        </div>
      </div>
    </aside>
  );
}
