"use client";

import ChatPanel from "@/components/ChatPanel";
import type { ChatPanelProps } from "@/components/ChatPanel";
import { buildSmartChatApiConfig } from "./api";

type SmartChatModuleProps = Omit<ChatPanelProps, "chatApiBase" | "exportApiBase">;

export default function SmartChatModule(props: SmartChatModuleProps) {
  const apiConfig = buildSmartChatApiConfig(props.API_BASE);

  return (
    <ChatPanel
      {...props}
      chatApiBase={apiConfig.chatApiBase}
      exportApiBase={apiConfig.exportApiBase}
      replyRenderMode="markdown"
      webSearchMode="agentic"
    />
  );
}
