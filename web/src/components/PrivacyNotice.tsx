"use client";

import { AlertInfoIcon, CloseIcon } from "@/components/Icons";

export interface PrivacyNoticeProps {
  onOpenCalc: () => void;
  onDismiss?: () => void;
}

/** Dismissible third-party AI notice card anchored directly above the composer. */
export function PrivacyNotice({ onOpenCalc, onDismiss }: PrivacyNoticeProps) {
  return (
    <div className="privacy-notice">
      <AlertInfoIcon size={16} className="privacy-notice-icon" />
      <div className="privacy-notice-body">
        <p>Số liệu bạn gõ vào khung chat có thể được gửi tới dịch vụ AI bên thứ ba để xử lý.</p>
        <p className="privacy-notice-sub">
          Muốn tính điểm mà không qua AI bên ngoài? Dùng{" "}
          <button type="button" className="inline-link" onClick={onOpenCalc}>
            Tính GPA &amp; Học bổng
          </button>
        </p>
      </div>
      <button
        type="button"
        className="privacy-notice-close"
        aria-label="Ẩn thông báo"
        onClick={onDismiss}
      >
        <CloseIcon size={15} />
      </button>
    </div>
  );
}
