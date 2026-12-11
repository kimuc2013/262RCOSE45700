import type { Metadata } from "next";
import "@/components/arc/foundation.css";
import "./globals.css";
import "./requests.css";
export const metadata: Metadata = {
  title: "KU MCP Operations",
  description: "고려대 학사정보 MCP 모니터링",
  robots: { index: false, follow: false },
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko" data-theme="light">
      <body>{children}</body>
    </html>
  );
}
