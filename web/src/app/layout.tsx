import type { Metadata, Viewport } from "next";
import { Be_Vietnam_Pro, JetBrains_Mono, Newsreader } from "next/font/google";
import type { ReactNode } from "react";

import "./tokens.css";
import "./globals.css";

const newsreader = Newsreader({
  subsets: ["vietnamese", "latin"],
  display: "swap",
  variable: "--font-display",
});

const beVietnamPro = Be_Vietnam_Pro({
  weight: ["400", "500", "600", "700"],
  subsets: ["vietnamese", "latin"],
  display: "swap",
  variable: "--font-sans",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["vietnamese", "latin"],
  display: "swap",
  variable: "--font-mono",
});

export const metadata: Metadata = {
  title: "Trợ lý Quy chế & Học vụ CTUT",
  description:
    "Chatbot RAG hỏi đáp quy chế đào tạo, học vụ, học bổng có trích dẫn và công cụ tính GPA tất định cho sinh viên CTUT.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#08172e",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="vi"
      className={`${newsreader.variable} ${beVietnamPro.variable} ${jetbrainsMono.variable}`}
    >
      <body>{children}</body>
    </html>
  );
}
