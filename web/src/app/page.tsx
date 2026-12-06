"use client";

import { useState } from "react";

import { CalcForm } from "@/components/CalcForm";
import { ChatWindow } from "@/components/ChatWindow";

type ActiveTab = "chat" | "calc";

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("chat");

  return (
    <div className="app-shell">
      <header className="site-header">
        <div className="header-inner">
          <div className="brand-block">
            <span className="brand-badge">CTUT RAG</span>
            <div>
              <h1 className="site-title">Trợ lý Quy chế &amp; Học vụ Sinh viên CTUT</h1>
              <p className="site-subtitle">
                Tra cứu văn bản công khai có trích dẫn &amp; tính GPA / học bổng tất định
              </p>
            </div>
          </div>
          <nav className="tab-nav" role="tablist" aria-label="Chức năng chính">
            <button
              id="tab-chat"
              type="button"
              role="tab"
              aria-selected={activeTab === "chat"}
              aria-controls="panel-chat"
              className={`tab-btn ${activeTab === "chat" ? "tab-btn-active" : ""}`}
              onClick={() => setActiveTab("chat")}
            >
              Hỏi đáp quy chế
            </button>
            <button
              id="tab-calc"
              type="button"
              role="tab"
              aria-selected={activeTab === "calc"}
              aria-controls="panel-calc"
              className={`tab-btn ${activeTab === "calc" ? "tab-btn-active" : ""}`}
              onClick={() => setActiveTab("calc")}
            >
              Tính GPA &amp; Học bổng
            </button>
          </nav>
        </div>

        <div className="disclaimer-banner" role="note">
          Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.
        </div>
      </header>

      <main className="main-container">
        <div id="panel-chat" role="tabpanel" aria-labelledby="tab-chat" hidden={activeTab !== "chat"}>
          <ChatWindow />
        </div>
        <div id="panel-calc" role="tabpanel" aria-labelledby="tab-calc" hidden={activeTab !== "calc"}>
          <CalcForm />
        </div>
      </main>
    </div>
  );
}
