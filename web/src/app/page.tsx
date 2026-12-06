"use client";

import { useRef, useState } from "react";

import { type ActiveTab, AppSidebar } from "@/components/AppSidebar";
import { CalcForm } from "@/components/CalcForm";
import { ChatWindow } from "@/components/ChatWindow";

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("chat");
  const draftCounterRef = useRef(1);
  const [draftRequest, setDraftRequest] = useState<{ id: number; text: string } | null>(null);

  const handlePickTopic = (prompt: string) => {
    const nextId = draftCounterRef.current;
    draftCounterRef.current += 1;
    setActiveTab("chat");
    setDraftRequest({ id: nextId, text: prompt });
  };

  return (
    <div className="app-shell">
      <AppSidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onPickTopic={handlePickTopic}
      />

      <div className="workspace-column">
        <div className="disclaimer-strip" role="note">
          Thông tin mang tính tham khảo, không thay thế văn bản chính thức của nhà trường.
        </div>

        <main className="main-stage">
          <div
            id="panel-chat"
            role="tabpanel"
            aria-labelledby="tab-chat"
            className="tab-panel"
            hidden={activeTab !== "chat"}
          >
            <ChatWindow
              isActive={activeTab === "chat"}
              externalDraft={draftRequest}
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
      </div>
    </div>
  );
}
