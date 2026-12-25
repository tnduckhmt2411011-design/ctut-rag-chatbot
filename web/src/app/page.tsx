"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { type ActiveTab, AppSidebar } from "@/components/AppSidebar";
import { CalcForm } from "@/components/CalcForm";
import { ChatWindow } from "@/components/ChatWindow";
import { MenuIcon, PlusIcon } from "@/components/Icons";
import { getBetaSurveyUrl } from "@/lib/api";
import {
  readConversations,
  removeConversation,
  type StoredConversation,
  upsertConversation,
  writeConversations,
} from "@/lib/conversations";
import {
  nextThemePreference,
  parseSidebarCollapsed,
  parseThemePreference,
  SIDEBAR_STORAGE_KEY,
  THEME_STORAGE_KEY,
  type ThemePreference,
} from "@/lib/preferences";

function safeSessionStorage(): Storage | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("chat");
  const [chatKey, setChatKey] = useState(1);
  const [conversations, setConversations] = useState<StoredConversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [restoreTarget, setRestoreTarget] = useState<StoredConversation | null>(null);
  const [theme, setTheme] = useState<ThemePreference>("system");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(false);

  const conversationsRef = useRef<StoredConversation[]>([]);
  const menuBtnRef = useRef<HTMLButtonElement | null>(null);
  const wasMobileOpenRef = useRef(false);

  // Hydrate user preferences and tab-scoped conversations after mount for SSR parity.
  useEffect(() => {
    try {
      setTheme(parseThemePreference(window.localStorage.getItem(THEME_STORAGE_KEY)));
      setSidebarCollapsed(
        parseSidebarCollapsed(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)),
      );
    } catch {
      // Storage may be unavailable in restricted contexts.
    }
    const initial = readConversations(safeSessionStorage());
    conversationsRef.current = initial;
    setConversations(initial);
  }, []);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 767px)");
    const sync = () => {
      setIsMobileViewport(media.matches);
      if (!media.matches) {
        setMobileNavOpen(false);
      }
    };
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  useEffect(() => {
    if (!mobileNavOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setMobileNavOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileNavOpen]);

  useEffect(() => {
    if (wasMobileOpenRef.current && !mobileNavOpen && isMobileViewport) {
      menuBtnRef.current?.focus();
    }
    wasMobileOpenRef.current = mobileNavOpen;
  }, [mobileNavOpen, isMobileViewport]);

  const handleCycleTheme = () => {
    const next = nextThemePreference(theme);
    setTheme(next);
    if (next === "system") {
      delete document.documentElement.dataset.theme;
    } else {
      document.documentElement.dataset.theme = next;
    }
    try {
      if (next === "system") {
        window.localStorage.removeItem(THEME_STORAGE_KEY);
      } else {
        window.localStorage.setItem(THEME_STORAGE_KEY, next);
      }
    } catch {
      // Ignore storage write errors.
    }
  };

  const handleToggleCollapsed = () => {
    const next = !sidebarCollapsed;
    setSidebarCollapsed(next);
    if (next) {
      document.documentElement.dataset.sidebar = "collapsed";
    } else {
      delete document.documentElement.dataset.sidebar;
    }
    try {
      if (next) {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, "collapsed");
      } else {
        window.localStorage.removeItem(SIDEBAR_STORAGE_KEY);
      }
    } catch {
      // Ignore storage write errors.
    }
  };

  const commitConversations = useCallback((next: StoredConversation[]) => {
    conversationsRef.current = next;
    setConversations(next);
    writeConversations(safeSessionStorage(), next);
  }, []);

  const handleNewChat = useCallback(() => {
    setChatKey((k) => k + 1);
    setActiveConversationId(null);
    setRestoreTarget(null);
    setActiveTab("chat");
    setMobileNavOpen(false);
  }, []);

  const handleSelectTab = (tab: ActiveTab) => {
    setActiveTab(tab);
    setMobileNavOpen(false);
  };

  const handlePersist = useCallback(
    (conv: StoredConversation) => {
      const next = upsertConversation(conversationsRef.current, conv);
      commitConversations(next);
      setActiveConversationId(conv.id);
    },
    [commitConversations],
  );

  const handleOpenConversation = (id: string) => {
    setActiveTab("chat");
    setMobileNavOpen(false);
    if (id === activeConversationId) {
      return;
    }
    const target = conversationsRef.current.find((c) => c.id === id) ?? null;
    if (!target) {
      return;
    }
    setRestoreTarget(target);
    setActiveConversationId(target.id);
    setChatKey((k) => k + 1);
  };

  const handleDeleteConversation = (id: string) => {
    const next = removeConversation(conversationsRef.current, id);
    commitConversations(next);
    if (id === activeConversationId) {
      handleNewChat();
    }
  };

  const activeConversationTitle =
    conversations.find((c) => c.id === activeConversationId)?.title ?? "Trợ lý CTUT";
  const betaSurveyUrl = getBetaSurveyUrl();

  return (
    <div className="app-shell">
      <AppSidebar
        activeTab={activeTab}
        onSelectTab={handleSelectTab}
        onNewChat={handleNewChat}
        conversations={conversations}
        activeConversationId={activeConversationId}
        onOpenConversation={handleOpenConversation}
        onDeleteConversation={handleDeleteConversation}
        collapsed={sidebarCollapsed}
        onToggleCollapsed={handleToggleCollapsed}
        theme={theme}
        onCycleTheme={handleCycleTheme}
        mobileOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
        isMobileViewport={isMobileViewport}
        betaSurveyUrl={betaSurveyUrl}
      />

      {mobileNavOpen && (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setMobileNavOpen(false)}
        />
      )}

      <div className="workspace-column" inert={mobileNavOpen}>
        <header className="mobile-topbar">
          <button
            ref={menuBtnRef}
            type="button"
            className="topbar-icon-btn"
            aria-label="Mở menu"
            aria-controls="app-sidebar"
            aria-expanded={mobileNavOpen}
            onClick={() => setMobileNavOpen(true)}
          >
            <MenuIcon size={18} />
          </button>
          <span className="topbar-title">{activeConversationTitle}</span>
          <button
            type="button"
            className="topbar-icon-btn"
            aria-label="Cuộc trò chuyện mới"
            onClick={handleNewChat}
          >
            <PlusIcon size={18} />
          </button>
        </header>

        <main className="main-stage">
          <div
            id="panel-chat"
            role="tabpanel"
            aria-labelledby="tab-chat"
            className="tab-panel"
            hidden={activeTab !== "chat"}
          >
            <ChatWindow
              key={chatKey}
              isActive={activeTab === "chat"}
              initialConversation={restoreTarget}
              onPersist={handlePersist}
              onOpenCalc={() => setActiveTab("calc")}
            />
          </div>
          <div
            id="panel-calc"
            role="tabpanel"
            aria-labelledby="tab-calc"
            className="tab-panel"
            hidden={activeTab !== "calc"}
          >
            <CalcForm />
          </div>
        </main>

        <footer className="app-footnote">
          <span role="note">
            Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.
          </span>
          {betaSurveyUrl && (
            <>
              <span aria-hidden="true"> · </span>
              <a
                href={betaSurveyUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="footnote-survey-link"
              >
                Khảo sát Beta
              </a>
            </>
          )}
        </footer>
      </div>
    </div>
  );
}
