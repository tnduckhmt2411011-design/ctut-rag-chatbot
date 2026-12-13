import type { Metadata, Viewport } from "next";
import { Be_Vietnam_Pro, JetBrains_Mono, Newsreader } from "next/font/google";
import type { ReactNode } from "react";

import { PREFS_INIT_SCRIPT } from "@/lib/preferences";

import "./tokens.css";
import "../styles/base.css";
import "../styles/shell.css";
import "../styles/chat.css";
import "../styles/markdown.css";
import "../styles/citations.css";
import "../styles/calc.css";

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
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#faf9f5" },
    { media: "(prefers-color-scheme: dark)", color: "#262624" },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="vi"
      suppressHydrationWarning
      className={`${newsreader.variable} ${beVietnamPro.variable} ${jetbrainsMono.variable}`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: PREFS_INIT_SCRIPT }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
