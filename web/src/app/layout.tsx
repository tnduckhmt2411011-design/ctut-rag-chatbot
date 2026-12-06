import type { Metadata } from "next";
import type { ReactNode } from "react";

import "./globals.css";

export const metadata: Metadata = {
  title: "Trợ lý Quy chế & Học vụ CTUT",
  description:
    "Chatbot RAG hỏi đáp quy chế đào tạo, học vụ, học bổng và công cụ tính GPA cho sinh viên CTUT.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="vi">
      <body>{children}</body>
    </html>
  );
}
