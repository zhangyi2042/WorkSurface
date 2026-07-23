import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "WorkSurface - 智能文档生成助手",
  description: "基于 vLLM 的本地 AI 办公文档生成工具",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" data-ui-theme="white">
      <body className="bg-gray-50 text-gray-900 antialiased">{children}</body>
    </html>
  );
}
