"use client";

import ctutLogo from "@/assets/ctut-logo.png";
import {
  ArrowRightIcon,
  BookOpenIcon,
  CalculatorIcon,
  FileTextIcon,
} from "@/components/Icons";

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

interface AppSidebarProps {
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  onPickTopic: (prompt: string) => void;
}

export function AppSidebar({ activeTab, onSelectTab, onPickTopic }: AppSidebarProps) {
  return (
    <aside className="app-sidebar">
      <div className="sidebar-brand">
        <span className="brand-crest">
          <img
            src={ctutLogo.src}
            alt=""
            width={52}
            height={52}
            className="brand-crest-img"
            aria-hidden="true"
          />
        </span>
        <div className="brand-copy">
          <h1 className="site-title">Trợ lý Quy chế &amp; Học vụ CTUT</h1>
          <p className="site-subtitle">Văn bản trích dẫn &amp; tính điểm tất định</p>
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
          onClick={() => onSelectTab("chat")}
        >
          <BookOpenIcon size={17} />
          <span>Hỏi đáp quy chế</span>
        </button>
        <button
          id="tab-calc"
          type="button"
          role="tab"
          aria-selected={activeTab === "calc"}
          aria-controls="panel-calc"
          className={`tab-btn ${activeTab === "calc" ? "tab-btn-active" : ""}`}
          onClick={() => onSelectTab("calc")}
        >
          <CalculatorIcon size={17} />
          <span>Tính GPA &amp; Học bổng</span>
        </button>
      </nav>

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

      <div className="sidebar-meta">
        <div className="sidebar-meta-row">
          <FileTextIcon size={15} />
          <span>76 văn bản công khai hiệu lực</span>
        </div>
        <p className="sidebar-meta-sub">Đại học chính quy · CTUT Cần Thơ</p>
      </div>
    </aside>
  );
}
