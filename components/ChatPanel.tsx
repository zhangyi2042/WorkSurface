// components/ChatPanel.tsx - 智能对话组件（调用 AI 实现对话）
"use client";
import { useState, useEffect, useRef, useMemo, useCallback } from "react";
import { Send, User, Trash2, Plus, Square, Paperclip, X, ChevronRight, ChevronDown, RotateCcw, Copy, FileOutput, Pencil, Check, Shield, ShieldCheck } from "lucide-react";

import { buildStreamingPreviewContent, stripThinkingTags } from "../utils/aiResponseFilter";
import { getPublicAssetPath } from "../utils/publicAsset";
import { RELEASE_RUNTIME } from "../lib/releaseManifest";
import { SmartReplyArticle } from "./chat/SmartReplyArticle";
import { StreamingMarkdownContent } from "./chat/StreamingMarkdownContent";

interface ChatSession {
  id: string;
  title: string;
  timestamp: number;
  messageCount: number;
  localSystemMode?: "auto" | "operate";
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: number;
  attachments?: UploadedAttachment[];
  reasoningContent?: string;
  webSources?: WebSource[];
  streamStatus?: string;
  statusEvents?: StreamStatusEvent[];
  assistantBlocks?: AssistantMessageBlock[];
  bodyCharCount?: number;
  bodyTokenCount?: number;
  responseDurationMs?: number;
  usagePromptTokens?: number;
  usageCompletionTokens?: number;
  usageTotalTokens?: number;
}

interface UploadedAttachment {
  attachment_id: string;
  filename: string;
  mime_type: string;
  kind: string;
  size: number;
  text_excerpt?: string;
  download_url?: string;
  stored_name?: string;
  original_path?: string;
}

interface WebSource {
  title: string;
  link: string;
  source?: string;
  summary?: string;
  excerpt?: string;
  published_at?: string;
}

interface AssistantThinkingBlock {
  id: string;
  type: "thinking";
  content: string;
}

interface AssistantTextBlock {
  id: string;
  type: "text";
  content: string;
}

interface AssistantSourcesBlock {
  id: string;
  type: "sources";
  sources: WebSource[];
}

interface AssistantStatusBlock {
  id: string;
  type: "status";
  content: string;
}

interface AssistantInterludeBlock {
  id: string;
  type: "interlude";
  label?: string;
  content: string;
  tone?: "info" | "success" | "error";
}

interface AssistantToolBlock {
  id: string;
  type: "tool";
  title: string;
  content?: string;
  state?: "running" | "done" | "error";
}

interface AssistantFilesBlock {
  id: string;
  type: "files";
  attachments: UploadedAttachment[];
}

interface AssistantConfirmBlock {
  id: string;
  type: "confirm";
  title: string;
  content: string;
  confirmLabel: string;
  confirmOnceLabel?: string;
  dismissLabel?: string;
  confirmAction: "switch_local_system_mode";
  confirmMode: "auto" | "operate";
  retryContent?: string;
}

interface AssistantToolGroupBlock {
  id: string;
  type: "tool_group";
  items: AssistantToolBlock[];
}

type AssistantMessageBlock =
  | AssistantThinkingBlock
  | AssistantTextBlock
  | AssistantSourcesBlock
  | AssistantStatusBlock
  | AssistantInterludeBlock
  | AssistantToolBlock
  | AssistantToolGroupBlock
  | AssistantFilesBlock
  | AssistantConfirmBlock;

interface StreamStatusArtifact {
  kind: "image" | "file";
  name: string;
  path?: string;
  url?: string;
}

interface StreamStatusEvent {
  id: string;
  type: string;
  eventKey: string;
  message: string;
  blockKind: "status" | "interlude" | "tool";
  label?: string;
  title?: string;
  state?: "running" | "done" | "error";
  tone?: "info" | "success" | "error";
  confirmAction?: "switch_local_system_mode";
  confirmMode?: "auto" | "operate";
  confirmLabel?: string;
  confirmOnceLabel?: string;
  dismissLabel?: string;
  retryContent?: string;
  artifact?: StreamStatusArtifact;
}

type ConversationRequestAttachment = {
  attachment_id: string;
  filename: string;
  kind: string;
  download_url?: string;
};

type ConversationRequestMessage = {
  role: "user" | "assistant" | "system";
  content: string;
  attachments?: ConversationRequestAttachment[];
};

type SessionArchiveMemory = {
  summaryMemory?: string;
  summaryUpdatedAt?: number;
};

export interface ChatPanelProps {
  API_BASE: string;
  chatApiBase?: string;
  exportApiBase?: string;
  replyRenderMode?: "article" | "markdown";
  webSearchMode?: "force" | "agentic";
  vllmUrl?: string; // AI 模型服务地址
  model?: string;
  reasoningDepth?: string;
  temperature?: number;
  topP?: number;
  collapsed?: boolean; // 左侧面板折叠状态（由外部控制）
  maxTokens?: number; // AI 最大生成 token 数（全局设置）
  searchEngine?: string;
  onStatusUpdate?: (status: {
    statusText: string;
    wordCount: number;
    charCount: number;
    progress: number;
    isIndeterminate: boolean;
  }) => void;
}

const STREAM_STATUS_MARKER = "[[STATUS]]";
const STREAM_PHASE_MARKER = "[[STREAM]]";
const STREAM_SOURCES_MARKER = "[[SOURCES]]";
const STREAM_REASONING_MARKER = "[[REASONING]]";
const STREAM_USAGE_MARKER = "[[USAGE]]";
const CONTROL_STREAM_MARKERS = [STREAM_STATUS_MARKER, STREAM_PHASE_MARKER, STREAM_SOURCES_MARKER, STREAM_REASONING_MARKER, STREAM_USAGE_MARKER];
const CONTROL_ARTIFACT_REGEX = /\[\[(?:STREAM|STATUS|SOURCES|REASONING|USAGE)\]\][^\n\r]*/g;
const DEFAULT_VLLM_URL = RELEASE_RUNTIME.vllmUrl;
const CHAT_CONTEXT_LIMIT = 196000;
const CHAT_CONTEXT_SAFETY_MARGIN = 2048;
const FRONTEND_CHAT_CONTEXT_BUDGET = 24000;
const HISTORY_SUMMARY_TOKEN_TARGET = 1400;
const SEMANTIC_RECALL_TOKEN_TARGET = 1200;

const getTrailingControlPrefixLength = (text: string) => {
  const maxCheckLength = Math.min(text.length, Math.max(...CONTROL_STREAM_MARKERS.map((marker) => marker.length - 1)));
  for (let length = maxCheckLength; length > 0; length -= 1) {
    const suffix = text.slice(-length);
    if (CONTROL_STREAM_MARKERS.some((marker) => marker.startsWith(suffix))) {
      return length;
    }
  }
  return 0;
};

const findNextControlMarkerIndex = (text: string) => {
  let markerIndex = -1;
  for (const marker of CONTROL_STREAM_MARKERS) {
    const index = text.indexOf(marker);
    if (index !== -1 && (markerIndex === -1 || index < markerIndex)) {
      markerIndex = index;
    }
  }
  return markerIndex;
};

const splitStreamingBuffer = (
  buffer: string,
  onControlMessage: (line: string) => void,
) => {
  let remaining = buffer;
  let contentText = "";

  while (remaining) {
    const markerIndex = findNextControlMarkerIndex(remaining);
    if (markerIndex === -1) {
      const trailingPrefixLength = getTrailingControlPrefixLength(remaining);
      if (trailingPrefixLength > 0) {
        contentText += remaining.slice(0, -trailingPrefixLength);
        remaining = remaining.slice(-trailingPrefixLength);
      } else {
        contentText += remaining;
        remaining = "";
      }
      break;
    }

    if (markerIndex > 0) {
      contentText += remaining.slice(0, markerIndex);
      remaining = remaining.slice(markerIndex);
    }

    const nextLineBreak = remaining.indexOf("\n");
    if (nextLineBreak === -1) {
      break;
    }

    onControlMessage(remaining.slice(0, nextLineBreak));
    remaining = remaining.slice(nextLineBreak + 1);
  }

  return { contentText, remaining };
};

const extractLatestStreamContent = (raw: string) => {
  const markerIndex = raw.lastIndexOf(STREAM_PHASE_MARKER);
  if (markerIndex === -1) return raw;
  const afterMarker = raw.slice(markerIndex);
  const nextLineBreak = afterMarker.indexOf('\n');
  if (nextLineBreak === -1) return raw.slice(markerIndex + STREAM_PHASE_MARKER.length);
  return afterMarker.slice(nextLineBreak + 1);
};

const cleanAssistantReasoning = (content: string): string => {
  const cleaned = buildStreamingPreviewContent(content || "")
    .replace(CONTROL_ARTIFACT_REGEX, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return cleaned;
};

const cleanStreamingAssistantContent = (content: string): string => (
  buildStreamingPreviewContent(content || "")
    .replace(CONTROL_ARTIFACT_REGEX, "")
    .replace(/\r/g, "")
    .replace(/\n{4,}/g, "\n\n\n")
    .replace(/^\s+/, "")
);

const getAssistantBodyPlainText = (content: string): string => {
  const normalized = String(content || "");
  if (!normalized) return "";
  return normalized
    .replace(/```([\s\S]*?)```/g, (_, code) => ` ${String(code || "").trim()} `)
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^\s*>\s?/gm, "")
    .replace(/^\s*(?:[-*+]|\d+\.)\s+/gm, "")
    .replace(/[*_~]+/g, "")
    .replace(/\r/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
};

const countAssistantBodyCharacters = (content: string): number => {
  const plainText = getAssistantBodyPlainText(content).replace(/\s+/g, "");
  return plainText.length;
};

const estimateAssistantBodyTokens = (content: string): number => {
  const plainText = getAssistantBodyPlainText(content);
  if (!plainText.trim()) return 0;
  const cjkCount = (plainText.match(/[\u4e00-\u9fff]/g) || []).length;
  const latinWordCount = (plainText.match(/[A-Za-z]+(?:'[A-Za-z]+)?/g) || []).length;
  const digitCount = (plainText.match(/\d/g) || []).length;
  const punctuationCount = (plainText.match(/[^\w\s\u4e00-\u9fff]/g) || []).length;
  return Math.max(
    1,
    Math.round(cjkCount + latinWordCount * 1.2 + digitCount * 0.35 + punctuationCount * 0.15),
  );
};

const buildAssistantBodyStats = (content: string) => ({
  bodyCharCount: countAssistantBodyCharacters(content),
  bodyTokenCount: estimateAssistantBodyTokens(content),
});

const buildAssistantBlocks = (params: {
  messageId: string;
  content?: string;
  reasoningContent?: string;
  webSources?: WebSource[];
  streamStatus?: string;
  statusEvents?: StreamStatusEvent[];
  attachments?: UploadedAttachment[];
}): AssistantMessageBlock[] => {
  const blocks: AssistantMessageBlock[] = [];
  const cleanReasoning = String(params.reasoningContent || "").trim();
  const cleanContent = String(params.content || "").trim();
  const cleanStatus = String(params.streamStatus || "").trim();
  const statusEvents = Array.isArray(params.statusEvents) ? params.statusEvents.filter((item) => item?.message) : [];
  const sources = Array.isArray(params.webSources) ? params.webSources.filter((item) => item.title && item.link) : [];
  const attachments = Array.isArray(params.attachments) ? params.attachments.filter((item) => item?.attachment_id && item?.filename) : [];
  const artifactAttachments: UploadedAttachment[] = [];

  if (statusEvents.length > 0) {
    const pushToolBlock = (toolBlock: AssistantToolBlock) => {
      const last = blocks[blocks.length - 1];
      if (last?.type === "tool_group") {
        last.items.push(toolBlock);
      } else {
        blocks.push({ id: `${params.messageId}-toolgroup-${toolBlock.id}`, type: "tool_group", items: [toolBlock] });
      }
    };
    for (const event of statusEvents) {
      if (event.artifact) {
        artifactAttachments.push({
          attachment_id: `artifact:${event.artifact.path || event.artifact.name}`,
          filename: event.artifact.name,
          kind: event.artifact.kind,
          download_url: event.artifact.url,
          original_path: event.artifact.path,
        } as UploadedAttachment);
        // 产物由附件卡片承接展示，不再渲染 status 条
        continue;
      }
      if (event.confirmAction === "switch_local_system_mode" && event.confirmMode) {
        blocks.push({
          id: `${params.messageId}-confirm-${event.id}`,
          type: "confirm",
          title: event.title || event.label || "本机操作授权",
          content: event.message,
          confirmAction: event.confirmAction,
          confirmMode: event.confirmMode,
          confirmLabel: event.confirmLabel || "切换模式",
          confirmOnceLabel: event.confirmOnceLabel,
          dismissLabel: event.dismissLabel,
          retryContent: event.retryContent,
        });
        continue;
      }

      if (event.blockKind === "tool") {
        pushToolBlock({
          id: `${params.messageId}-tool-${event.id}`,
          type: "tool",
          title: event.title || event.label || "工具",
          content: event.message,
          state: event.state,
        });
        continue;
      }

      if (event.blockKind === "interlude") {
        blocks.push({
          id: `${params.messageId}-interlude-${event.id}`,
          type: "interlude",
          label: event.label,
          content: event.message,
          tone: event.tone,
        });
        continue;
      }

      blocks.push({
        id: `${params.messageId}-status-${event.id}`,
        type: "status",
        content: event.message,
      });
    }
  } else if (cleanStatus) {
    blocks.push({
      id: `${params.messageId}-status`,
      type: "status",
      content: cleanStatus,
    });
  }

  if (cleanReasoning) {
    blocks.push({
      id: `${params.messageId}-thinking`,
      type: "thinking",
      content: cleanReasoning,
    });
  }

  if (cleanContent) {
    blocks.push({
      id: `${params.messageId}-text`,
      type: "text",
      content: cleanContent,
    });
  }

  const mergedAttachments = [...attachments];
  for (const artifactItem of artifactAttachments) {
    if (mergedAttachments.some((item) => item.attachment_id === artifactItem.attachment_id)) {
      continue;
    }
    // 正文已用 markdown 图片语法内嵌该产物（如 ![...](/generated-media/x.png)），不再重复出卡片；
    // 仅纯文本提及文件名（无 ![ 引用）时仍保留卡片，保证产物可见
    const artifactUrl = String(artifactItem.download_url || "");
    const artifactName = String(artifactItem.filename || "");
    const referencedInline =
      (artifactUrl && cleanContent.includes(artifactUrl)) ||
      (artifactName && cleanContent.includes("![") && cleanContent.includes(artifactName));
    if (referencedInline) {
      continue;
    }
    mergedAttachments.push(artifactItem);
  }
  if (mergedAttachments.length > 0) {
    blocks.push({
      id: `${params.messageId}-files`,
      type: "files",
      attachments: mergedAttachments,
    });
  }

  if (sources.length > 0) {
    blocks.push({
      id: `${params.messageId}-sources`,
      type: "sources",
      sources,
    });
  }

  return blocks;
};

const estimateTokenCount = (text: string) => {
  const normalized = String(text || "").replace(/\s+/g, " ").trim();
  if (!normalized) return 0;
  return normalized.length;
};

const normalizeStreamStatusEvent = (payload: any): StreamStatusEvent | null => {
  if (!payload || typeof payload !== "object") return null;

  const type = String(payload.type || "").trim() || "status";
  const message = String(payload.message || "").trim();
  if (!message) return null;

  const explicitBlockKind = String(payload.block_kind || "").trim();
  let blockKind: StreamStatusEvent["blockKind"] = "status";
  if (explicitBlockKind === "tool" || explicitBlockKind === "interlude" || explicitBlockKind === "status") {
    blockKind = explicitBlockKind;
  } else if (type === "web_research_status") {
    blockKind = "interlude";
  }

  const status = String(payload.status || "").trim().toLowerCase();
  const eventKey = String(payload.event_key || `${type}:${payload.label || payload.title || status || message}`).trim();
  const state: StreamStatusEvent["state"] =
    status === "error" || status === "failed"
      ? "error"
      : status === "done" || status === "success" || status === "completed"
        ? "done"
        : "running";
  const tone: StreamStatusEvent["tone"] =
    state === "error"
      ? "error"
      : state === "done"
        ? "success"
        : "info";

  return {
    id: String(payload.id || `${eventKey}:${state}`),
    type,
    eventKey,
    message,
    blockKind,
    label: String(payload.label || "").trim() || undefined,
    title: String(payload.title || "").trim() || undefined,
    state,
    tone,
    confirmAction: String(payload.confirm_action || "").trim() === "switch_local_system_mode" ? "switch_local_system_mode" : undefined,
    confirmMode: String(payload.confirm_mode || "").trim() === "operate" ? "operate" : String(payload.confirm_mode || "").trim() === "auto" ? "auto" : undefined,
    confirmLabel: String(payload.confirm_label || "").trim() || undefined,
    confirmOnceLabel: String(payload.confirm_once_label || "").trim() || undefined,
    dismissLabel: String(payload.dismiss_label || "").trim() || undefined,
    retryContent: String(payload.retry_content || "").trim() || undefined,
    artifact: normalizeStreamArtifact(payload.artifact),
  };
};

const normalizeStreamArtifact = (raw: any): StreamStatusArtifact | undefined => {
  if (!raw || typeof raw !== "object") return undefined;
  const name = String(raw.name || "").trim();
  if (!name) return undefined;
  const kind = String(raw.kind || "").trim() === "image" ? "image" : "file";
  const url = String(raw.url || "").trim() || undefined;
  const path = String(raw.path || "").trim() || undefined;
  return { kind, name, url, path };
};

const mergeStreamStatusEvents = (events: StreamStatusEvent[] | undefined, nextEvent: StreamStatusEvent) => {
  const currentEvents = Array.isArray(events) ? events : [];
  const nextEvents = currentEvents.slice();
  const existingIndex = nextEvents.findIndex((item) => item.eventKey === nextEvent.eventKey);
  if (existingIndex >= 0) {
    nextEvents[existingIndex] = nextEvent;
  } else {
    nextEvents.push(nextEvent);
  }
  return nextEvents;
};

const mapConversationAttachments = (attachments?: UploadedAttachment[]): ConversationRequestAttachment[] | undefined => {
  if (!attachments?.length) return undefined;
  return attachments.map((attachment) => ({
    attachment_id: attachment.attachment_id,
    filename: attachment.filename,
    kind: attachment.kind,
    download_url: attachment.download_url,
  }));
};

const buildAttachmentMemoryText = (attachments?: ConversationRequestAttachment[]) => {
  if (!attachments?.length) return "";
  const names = attachments
    .map((attachment) => String(attachment.filename || "").trim())
    .filter(Boolean);
  if (names.length === 0) return "附件已上传";
  const visibleNames = names.slice(0, 3).join("、");
  const suffix = names.length > 3 ? ` 等${names.length}个附件` : "";
  return `附件：${visibleNames}${suffix}`;
};

const estimateConversationMessageTokens = (message: ConversationRequestMessage) => {
  const attachmentText = buildAttachmentMemoryText(message.attachments);
  return estimateTokenCount(message.content) + estimateTokenCount(attachmentText) + 24;
};

const buildSummarySnippet = (text: string, maxLength: number) => {
  const normalized = String(text || "")
    .replace(/\s+/g, " ")
    .replace(CONTROL_ARTIFACT_REGEX, "")
    .trim();
  if (!normalized) return "";
  return normalized.length <= maxLength
    ? normalized
    : `${normalized.slice(0, Math.max(12, maxLength - 1)).trim()}…`;
};

const buildHistorySummaryMemory = (
  messages: ConversationRequestMessage[],
  targetTokens: number = HISTORY_SUMMARY_TOKEN_TARGET,
) => {
  if (messages.length === 0 || targetTokens <= 0) return "";

  const lines: string[] = [
    "以下是当前会话更早历史的摘要记忆，仅用于保持上下文连续，请据此延续回答，不要把这段摘要原样复述给用户：",
  ];

  const firstUserMessage = messages.find((message) => message.role === "user" && message.content.trim());
  if (firstUserMessage) {
    const goalText = buildSummarySnippet(firstUserMessage.content, 120);
    if (goalText) {
      lines.push(`- 初始用户目标：${goalText}`);
    }
  }

  const recentMessages = messages.slice(-8);
  for (const message of recentMessages) {
    const baseContent = message.role === "assistant"
      ? stripThinkingTags(message.content || "")
      : message.content || "";
    const snippet = buildSummarySnippet(baseContent, message.role === "assistant" ? 120 : 100);
    const attachmentText = buildAttachmentMemoryText(message.attachments);
    const roleLabel = message.role === "assistant" ? "助手" : "用户";
    const combined = [snippet, attachmentText].filter(Boolean).join("；");
    if (!combined) continue;
    lines.push(`- ${roleLabel}：${combined}`);
    if (estimateTokenCount(lines.join("\n")) >= targetTokens) {
      break;
    }
  }

  if (messages.length > recentMessages.length) {
    lines.push(`- 已省略更早的 ${messages.length - recentMessages.length} 条历史消息。`);
  }

  const summary = lines.join("\n");
  if (estimateTokenCount(summary) <= targetTokens) {
    return summary;
  }

  while (lines.length > 2 && estimateTokenCount(lines.join("\n")) > targetTokens) {
    lines.splice(2, 1);
  }

  return lines.join("\n");
};

const normalizeSemanticText = (text: string) => (
  String(text || "")
    .toLowerCase()
    .replace(CONTROL_ARTIFACT_REGEX, " ")
    .replace(/[^\p{L}\p{N}\u4e00-\u9fff]+/gu, " ")
    .replace(/\s+/g, " ")
    .trim()
);

const tokenizeSemanticText = (text: string) => {
  const normalized = normalizeSemanticText(text);
  const tokens = new Set<string>();
  if (!normalized) return tokens;

  for (const part of normalized.split(" ")) {
    if (!part) continue;
    if (/[\u4e00-\u9fff]/.test(part)) {
      const compact = part.replace(/\s+/g, "");
      if (compact.length <= 4) {
        tokens.add(compact);
      } else {
        for (let index = 0; index < compact.length - 1; index += 1) {
          tokens.add(compact.slice(index, index + 2));
        }
      }
      continue;
    }
    if (part.length >= 2) {
      tokens.add(part);
    }
  }

  return tokens;
};

const buildSemanticRecallMemory = (
  queryText: string,
  messages: ConversationRequestMessage[],
  targetTokens: number = SEMANTIC_RECALL_TOKEN_TARGET,
) => {
  const queryTokens = tokenizeSemanticText(queryText);
  if (messages.length === 0 || queryTokens.size === 0 || targetTokens <= 0) {
    return "";
  }

  const scoredMatches = messages
    .map((message, index) => {
      const attachmentText = buildAttachmentMemoryText(message.attachments);
      const candidateText = [message.content, attachmentText].filter(Boolean).join(" ");
      const candidateTokens = tokenizeSemanticText(candidateText);
      if (candidateTokens.size === 0) return null;
      let overlapCount = 0;
      queryTokens.forEach((token) => {
        if (candidateTokens.has(token)) {
          overlapCount += 1;
        }
      });
      if (overlapCount === 0) return null;

      const normalizedCandidate = normalizeSemanticText(candidateText);
      const normalizedQuery = normalizeSemanticText(queryText);
      const directMatchBonus = normalizedQuery && normalizedCandidate.includes(normalizedQuery) ? 0.4 : 0;
      const recencyBonus = (index + 1) / messages.length * 0.18;
      const score = overlapCount / Math.sqrt(candidateTokens.size + 2) + directMatchBonus + recencyBonus;
      return {
        score,
        message,
      };
    })
    .filter(Boolean)
    .sort((a, b) => (b?.score || 0) - (a?.score || 0))
    .slice(0, 4) as Array<{ score: number; message: ConversationRequestMessage }>;

  if (scoredMatches.length === 0) {
    return "";
  }

  const lines = [
    "以下是与当前问题高度相关的旧消息片段，请优先结合这些历史线索继续回答，不要把这段召回说明原样复述给用户：",
  ];

  for (const match of scoredMatches) {
    const snippet = buildSummarySnippet(match.message.content, match.message.role === "assistant" ? 150 : 120);
    const attachmentText = buildAttachmentMemoryText(match.message.attachments);
    const roleLabel = match.message.role === "assistant" ? "助手" : "用户";
    const line = `- ${roleLabel}：${[snippet, attachmentText].filter(Boolean).join("；")}`;
    if (estimateTokenCount([...lines, line].join("\n")) > targetTokens) {
      break;
    }
    lines.push(line);
  }

  return lines.length > 1 ? lines.join("\n") : "";
};

export default function ChatPanel({
  API_BASE,
  chatApiBase,
  exportApiBase,
  replyRenderMode = "article",
  webSearchMode = "force",
  vllmUrl = DEFAULT_VLLM_URL,
  model = "",
  reasoningDepth = "medium",
  temperature = 0.7,
  topP = 0.95,
  collapsed = false,
  maxTokens = 4096,
  searchEngine = "auto",
  onStatusUpdate
}: ChatPanelProps) {
  const CHAT_API_BASE = String(chatApiBase || API_BASE || "").replace(/\/+$/, "");
  const EXPORT_API_BASE = String(exportApiBase || API_BASE || "").replace(/\/+$/, "");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputValue, setInputValue] = useState("");
  const [loading, setLoading] = useState(false);
  const [localSystemMode, setLocalSystemMode] = useState<"auto" | "operate">("auto");
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const sessionsRef = useRef<ChatSession[]>([]); // ref mirror for save function (avoids stale closure)
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [viewingSessionId, setViewingSessionId] = useState<string | null>(null); // session being viewed (may differ from active)
  const [viewingMessages, setViewingMessages] = useState<ChatMessage[]>([]); // messages of viewed session
  const [pendingAttachments, setPendingAttachments] = useState<UploadedAttachment[]>([]);
  const [isDragOver, setIsDragOver] = useState(false);
  const [previewImage, setPreviewImage] = useState<{ src: string; name: string } | null>(null);
  const [expandedReasoningMessageIds, setExpandedReasoningMessageIds] = useState<Record<string, boolean>>({});
  const [expandedToolGroups, setExpandedToolGroups] = useState<Record<string, boolean>>({});
  const [streamingAssistantMessageId, setStreamingAssistantMessageId] = useState<string | null>(null);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [editingMessageId, setEditingMessageId] = useState<string | null>(null);
  const [editingMessageText, setEditingMessageText] = useState("");
  const logoSrc = getPublicAssetPath("logo.png");

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const messageListRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const editingTextareaRef = useRef<HTMLTextAreaElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null); // 用于中断 AI 响应
  const fileInputRef = useRef<HTMLInputElement>(null);
  const dragCounterRef = useRef(0);
  const loadingSessionRef = useRef(false); // prevent auto-save during session load
  const messagesRef = useRef<ChatMessage[]>([]); // ref mirror for latest messages
  const sessionArchiveMemoryRef = useRef<Record<string, SessionArchiveMemory>>({});
  const autoScrollPinnedRef = useRef(true);
  const scrollRafRef = useRef<number | null>(null);
  const streamingRenderRafRef = useRef<number | null>(null);
  const pendingStreamingPatchRef = useRef<{
    messageId: string;
    content: string;
    reasoningContent?: string;
  } | null>(null);

  // Keep sessionsRef in sync with sessions state
  useEffect(() => {
    sessionsRef.current = sessions;
  }, [sessions]);

  // Keep messagesRef in sync with messages state
  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  // Computed: which messages to display
  const displayMessages = viewingSessionId ? viewingMessages : messages;
  const displaySessionId = viewingSessionId ?? currentSessionId;
  const isViewingHistorySession = !!viewingSessionId && viewingSessionId !== currentSessionId;
  const activeStreamingAssistantId =
    !viewingSessionId
      ? streamingAssistantMessageId
      : null;
  const activeStreamingAssistantMessage = activeStreamingAssistantId
    ? displayMessages.find((msg) => msg.id === activeStreamingAssistantId) ?? null
    : null;
  const hasStreamingAssistantContent = !!activeStreamingAssistantMessage && (
    ((activeStreamingAssistantMessage.content || '').trim().length > 0) ||
    ((activeStreamingAssistantMessage.reasoningContent || '').trim().length > 0) ||
    ((activeStreamingAssistantMessage.statusEvents || []).length > 0) ||
    ((activeStreamingAssistantMessage.streamStatus || '').trim().length > 0)
  );

  const flushPendingStreamingPatch = () => {
    const pendingPatch = pendingStreamingPatchRef.current;
    if (!pendingPatch) return;
    pendingStreamingPatchRef.current = null;
    setMessages((prev) => prev.map((msg) =>
      msg.id === pendingPatch.messageId
        ? {
            ...msg,
            content: pendingPatch.content,
            reasoningContent: pendingPatch.reasoningContent !== undefined
              ? (pendingPatch.reasoningContent || undefined)
              : msg.reasoningContent,
            assistantBlocks: buildAssistantBlocks({
              messageId: msg.id,
              content: pendingPatch.content,
              reasoningContent: pendingPatch.reasoningContent !== undefined
                ? (pendingPatch.reasoningContent || undefined)
                : msg.reasoningContent,
              statusEvents: msg.statusEvents,
              streamStatus: msg.streamStatus,
              attachments: msg.attachments,
              webSources: msg.webSources,
            }),
          }
        : msg
    ));
    if (!viewingSessionId && autoScrollPinnedRef.current) {
      scheduleScrollToBottom("auto");
    }
  };

  const scheduleStreamingPatch = (messageId: string, content: string, reasoningContent?: string) => {
    pendingStreamingPatchRef.current = { messageId, content, reasoningContent };
    if (streamingRenderRafRef.current !== null) {
      return;
    }

    streamingRenderRafRef.current = requestAnimationFrame(() => {
      streamingRenderRafRef.current = null;
      flushPendingStreamingPatch();
    });
  };

  const resetStreamingPatchState = () => {
    pendingStreamingPatchRef.current = null;
    if (streamingRenderRafRef.current !== null) {
      cancelAnimationFrame(streamingRenderRafRef.current);
      streamingRenderRafRef.current = null;
    }
  };

  const scheduleScrollToBottom = (behavior: ScrollBehavior = "auto") => {
    if (scrollRafRef.current !== null) {
      cancelAnimationFrame(scrollRafRef.current);
    }

    scrollRafRef.current = requestAnimationFrame(() => {
      const list = messageListRef.current;
      if (list) {
        list.scrollTo({ top: list.scrollHeight, behavior });
      } else {
        messagesEndRef.current?.scrollIntoView({ behavior });
      }
      scrollRafRef.current = null;
    });
  };

  const requestAutoScrollIfPinned = (behavior: ScrollBehavior = "auto") => {
    if (!viewingSessionId && autoScrollPinnedRef.current) {
      scheduleScrollToBottom(behavior);
    }
  };

  const handleMessageListScroll = () => {
    const list = messageListRef.current;
    if (!list || viewingSessionId) return;
    const distanceFromBottom = list.scrollHeight - list.scrollTop - list.clientHeight;
    autoScrollPinnedRef.current = distanceFromBottom <= 96;
  };

  // 自动滚动到底部（仅在查看活跃会话时自动滚动）
  useEffect(() => {
    if (!viewingSessionId && autoScrollPinnedRef.current) {
      scheduleScrollToBottom(loading ? "auto" : "smooth");
    }
  }, [messages, viewingSessionId, loading]);

  useEffect(() => {
    return () => {
      if (scrollRafRef.current !== null) {
        cancelAnimationFrame(scrollRafRef.current);
      }
      resetStreamingPatchState();
    };
  }, []);

  useEffect(() => {
    if (editingMessageId) {
      editingTextareaRef.current?.focus();
      editingTextareaRef.current?.setSelectionRange(editingMessageText.length, editingMessageText.length);
    }
  }, [editingMessageId, editingMessageText]);

  useEffect(() => {
    if (!copiedMessageId) return;
    const timer = window.setTimeout(() => {
      setCopiedMessageId(null);
    }, 1600);
    return () => window.clearTimeout(timer);
  }, [copiedMessageId]);

  // 聚焦输入框
  useEffect(() => {
    if (inputRef.current && !loading) {
      inputRef.current.focus();
    }
  }, [loading]);

  // 初始化时加载会话列表（从后端）
  useEffect(() => {
    loadSessionsFromBackend();
  }, []);

  const setSessionArchiveMemory = useCallback((sessionId: string | null, nextMemory?: SessionArchiveMemory) => {
    if (!sessionId) return;
    if (!nextMemory || (!nextMemory.summaryMemory && !nextMemory.summaryUpdatedAt)) {
      delete sessionArchiveMemoryRef.current[sessionId];
      return;
    }
    sessionArchiveMemoryRef.current[sessionId] = nextMemory;
  }, []);

  const normalizeTimestamp = (ts: any) => {
    const n = typeof ts === 'number' ? ts : Number(ts);
    if (!Number.isFinite(n) || n <= 0) return Date.now();
    return n < 100000000000 ? n * 1000 : n;
  };

  const normalizeLocalSystemMode = (value: any): "auto" | "operate" => (
    String(value || "").trim().toLowerCase() === "operate" ? "operate" : "auto"
  );

  const toChatSession = (raw: any): ChatSession | null => {
    const id = String(raw?.id ?? raw?.session_id ?? "").trim();
    if (!id) return null;
    return {
      id,
      title: String(raw?.title ?? "新对话"),
      timestamp: normalizeTimestamp(raw?.timestamp),
      messageCount: Number(raw?.messageCount ?? raw?.message_count ?? 0) || 0,
      localSystemMode: normalizeLocalSystemMode(raw?.localSystemMode ?? raw?.local_system_mode),
    };
  };

  // 从后端加载会话列表
  const loadSessionsFromBackend = async () => {
    try {
      const response = await fetch(`${CHAT_API_BASE}/chat-history/list`);
      if (response.ok) {
        const data = await response.json();
        const normalizedSessions: ChatSession[] = (data.sessions || [])
          .map(toChatSession)
          .filter(Boolean) as ChatSession[];
        setSessions(normalizedSessions);
        if (normalizedSessions.length > 0) {
          loadSession(normalizedSessions[0].id);
        }
      }
    } catch (e) {
      console.error('加载会话失败:', e);
    }
  };

  const uploadFiles = async (fileList: FileList | File[]) => {
    const files = Array.from(fileList || []);
    if (files.length === 0) return;

    for (const file of files) {
      try {
        const formData = new FormData();
        formData.append('file', file);
        const response = await fetch(`${CHAT_API_BASE}/chat-attachments/upload`, {
          method: 'POST',
          body: formData,
        });
        if (!response.ok) {
          console.error('[Upload] 上传失败:', response.status, response.statusText);
          continue;
        }
        const data = await response.json();
        if (data?.attachment_id) {
          const originalPath = String((file as any)?.path || "").trim();
          setPendingAttachments(prev => [...prev, {
            ...(data as UploadedAttachment),
            original_path: originalPath || undefined,
          }]);
        }
      } catch (e) {
        console.error('[Upload] 上传异常:', e);
      }
    }
  };

  const isFileDragEvent = (e: React.DragEvent) => {
    const types = Array.from(e.dataTransfer?.types || []);
    return types.includes('Files');
  };

  const removeAttachment = (attachmentId: string) => {
    setPendingAttachments(prev => prev.filter(a => a.attachment_id !== attachmentId));
  };

  // 保存当前消息到后端文件（使用防抖）
  useEffect(() => {
    if (!currentSessionId || messages.length === 0) return;
    if (loadingSessionRef.current) return;
    
    const timeoutId = setTimeout(() => {
      saveSessionToBackend(currentSessionId, messages);
    }, 1000);
    
    return () => clearTimeout(timeoutId);
  }, [messages, currentSessionId]);

  useEffect(() => {
    if (!currentSessionId) return;
    if (loadingSessionRef.current) return;
    setSessions(prev => prev.map(session => (
      session.id === currentSessionId
        ? { ...session, localSystemMode }
        : session
    )));
    const timeoutId = window.setTimeout(() => {
      saveSessionToBackend(currentSessionId, messages, { localSystemMode });
    }, 200);
    return () => window.clearTimeout(timeoutId);
  }, [localSystemMode, currentSessionId]);

  // 保存会话到后端
  const saveSessionToBackend = async (sessionId: string, msgs: ChatMessage[], overrides?: Partial<ChatSession>) => {
    try {
      if (msgs.length === 0 && !overrides?.title) {
        console.warn('[Save Session] ⚠️ 保存 0 条消息! sessionId:', sessionId);
        console.trace('[Save Session] 调用栈追踪');
      }
      const session = sessionsRef.current.find(s => s.id === sessionId);
      const title = overrides?.title ?? session?.title ?? '新对话';
      const timestamp = overrides?.timestamp ?? session?.timestamp ?? Date.now();
      const nextLocalSystemMode = normalizeLocalSystemMode(overrides?.localSystemMode ?? session?.localSystemMode ?? localSystemMode);
      const archiveMemory = sessionArchiveMemoryRef.current[sessionId];

      const response = await fetch(`${CHAT_API_BASE}/chat-history/save`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: sessionId,
          messages: msgs,
          title,
          timestamp,
          summary_memory: archiveMemory?.summaryMemory || "",
          summary_updated_at: archiveMemory?.summaryUpdatedAt || 0,
          local_system_mode: nextLocalSystemMode,
        })
      });
      
      if (!response.ok) {
        console.error('[Save Session] 保存失败:', response.status, response.statusText);
      } else {
        console.log('[Save Session] 保存成功:', sessionId, '消息数:', msgs.length);
      }
    } catch (e) {
      console.error('保存会话失败:', e);
    }
  };

  const generateId = () => `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;

  const isChatMetaLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed) return false;
    return (
      trimmed.startsWith('AI 正在') ||
      trimmed.startsWith('AI判断') ||
      trimmed.startsWith('AI 判断') ||
      trimmed.startsWith('已检索到') ||
      trimmed.startsWith('未能检索到') ||
      trimmed.startsWith('[[STATUS]]') ||
      trimmed.startsWith('[[STREAM]]') ||
      trimmed.startsWith('[ERROR]') ||
      /^(Important Rules?|Determine Response Strategy)[:：]?\s*$/i.test(trimmed) ||
      /^(Acknowledge the question directly|Clarify that as an AI|Keep it concise).*$/i.test(trimmed) ||
      /^(Do not say|Based on your query|Just answer directly|I(?:'| a)?m analy[sz]ing).*$/i.test(trimmed) ||
      /^(用户(?:在|正)?询问|用户问询|用户问到|用户问的是).*$/.test(trimmed) ||
      /^(根据系统提示|结合系统提示|按照系统提示|依据系统提示).*$/.test(trimmed) ||
      /^(我的名字是|身份定位是|我需要直接回答|不要解释思考过程|不要使用Markdown标题|不要使用emoji|语气专业客观|构建回答|回答如下|最终回答如下).*$/.test(trimmed)
    );
  };

  const stripMetaLabelPrefix = (line: string) => {
    const raw = String(line || "");
    const trimmed = raw.trim();
    if (!trimmed) return "";
    const labeledAnswerMatch = trimmed.match(
      /^(?:回答如下|最终回答如下|最终答案|最终输出|正文|回答|输出|代码如下|完整代码如下|示例代码如下)\s*[：:]\s*(.+)$/i,
    );
    if (labeledAnswerMatch?.[1]) {
      return labeledAnswerMatch[1].trim();
    }
    return trimmed;
  };

  const stripAssistantLeadIn = (content: string) => {
    let normalized = String(content || "").trim();
    if (!normalized) return "";

    normalized = normalized.replace(
      /^(?:(?:当然可以|可以|好的|没问题)[，,。:\s]*)?(?:以下是|下面是|这里是|附上|给你)?(?:一个|一份|完整的?|详细的?|可直接运行的?|示例)?(?:代码|完整代码|示例代码|实现代码|教程|详细教程|答案|回复)(?:如下)?\s*[：:]\s*/i,
      "",
    );

    normalized = normalized.replace(
      /^(?:代码|完整代码|示例代码)[。:：]\s*(?=(?:#{1,6}\s|```|<|from\b|import\b|const\b|let\b|var\b|function\b|class\b|export\b))/i,
      "",
    );

    const lines = normalized.split("\n");
    if (lines.length > 1) {
      const firstLine = lines[0].trim();
      if (/^(?:(?:当然可以|可以|好的|没问题)[，,。:\s]*)?(?:以下是|下面是|这里是|附上|给你)?(?:一个|一份|完整的?|详细的?|可直接运行的?|示例)?(?:代码|完整代码|示例代码|实现代码|教程|详细教程|答案|回复)(?:如下)?[：:。]?\s*$/i.test(firstLine)) {
        normalized = lines.slice(1).join("\n").trim();
      }
    }

    return normalized;
  };

  const dedupeAssistantContent = (content: string) => {
    const normalized = (content || '').trim();
    if (!normalized) return '';

    let paragraphs = normalized
      .split(/\n\s*\n/)
      .map(part => part.trim())
      .filter(Boolean);

    paragraphs = paragraphs.filter((paragraph, index) => index === 0 || paragraph !== paragraphs[index - 1]);

    if (paragraphs.length % 2 === 0) {
      const half = paragraphs.length / 2;
      const firstHalf = paragraphs.slice(0, half);
      const secondHalf = paragraphs.slice(half);
      if (firstHalf.join('\n\n') === secondHalf.join('\n\n')) {
        paragraphs = firstHalf;
      }
    }

    const lines = paragraphs.join('\n\n').split('\n');
    const dedupedLines: string[] = [];
    let previousNonEmptyLine = '';
    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed && trimmed === previousNonEmptyLine) {
        continue;
      }
      dedupedLines.push(line);
      if (trimmed) {
        previousNonEmptyLine = trimmed;
      }
    }

    return dedupedLines.join('\n').trim();
  };

  // 清理 AI 回复中的状态信息（搜索过程、思考提示等）
  const cleanAssistantContent = (content: string): string => {
    const baseVisibleContent = buildStreamingPreviewContent(content || "")
      .replace(CONTROL_ARTIFACT_REGEX, '')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
    const fallbackContent = dedupeAssistantContent(baseVisibleContent.split('\n').filter(line => {
      const trimmedLine = line.trim();
      if (!trimmedLine) return false;
      return !isChatMetaLine(trimmedLine);
    }).map(stripMetaLabelPrefix).filter(Boolean).join('\n').trim());

    // 先移除 `<think>...</think>` 思考过程块
    const withoutThinking = stripThinkingTags(content);
    const withoutControlArtifacts = withoutThinking
      .replace(CONTROL_ARTIFACT_REGEX, '')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
    const filtered = withoutControlArtifacts
      .split('\n')
      .map(stripMetaLabelPrefix)
      .filter((trimmedLine) => {
        if (!trimmedLine) return false;
        if (isChatMetaLine(trimmedLine)) {
          return false;
        }
        return true;
      })
      .join('\n')
      .trim();
    const cleaned = stripAssistantLeadIn(dedupeAssistantContent(filtered));
    if (!cleaned) {
      return stripAssistantLeadIn(fallbackContent);
    }
    if (
      fallbackContent &&
      /^[。！？、，；：,.!?]/.test(cleaned) &&
      (fallbackContent.length > cleaned.length + 6 || cleaned.length < Math.max(8, Math.floor(fallbackContent.length * 0.4)))
    ) {
      return stripAssistantLeadIn(fallbackContent);
    }
    return cleaned;
  };

  const normalizeAssistantMessage = (message: ChatMessage): ChatMessage => {
    const cleanContent = cleanAssistantContent(message.content);
    const cleanReasoning = cleanAssistantReasoning(message.reasoningContent || "");
    const normalizedBodyStats = buildAssistantBodyStats(cleanContent);
    const normalizedStatusEvents = Array.isArray(message.statusEvents)
      ? message.statusEvents
          .map((item) => normalizeStreamStatusEvent(item))
          .filter(Boolean) as StreamStatusEvent[]
      : [];
    const visibleStatusEvents = cleanContent
      ? normalizedStatusEvents.filter((item) => item.state !== "running")
      : normalizedStatusEvents;
    const normalizedSources = Array.isArray(message.webSources)
      ? message.webSources
          .map((item) => ({
            title: String(item?.title || "").trim(),
            link: String(item?.link || "").trim(),
            source: String(item?.source || "").trim() || undefined,
            summary: String(item?.summary || "").trim() || undefined,
            excerpt: String(item?.excerpt || "").trim() || undefined,
            published_at: String(item?.published_at || "").trim() || undefined,
          }))
          .filter((item) => item.title && item.link)
      : undefined;
    return {
      ...message,
      content: cleanContent,
      reasoningContent: cleanReasoning || undefined,
      streamStatus: visibleStatusEvents.length > 0 ? undefined : (String(message.streamStatus || "").trim() || undefined),
      statusEvents: visibleStatusEvents.length > 0 ? visibleStatusEvents : undefined,
      webSources: normalizedSources?.length ? normalizedSources : undefined,
      bodyCharCount: Number.isFinite(message.bodyCharCount) ? Math.max(0, Number(message.bodyCharCount)) : normalizedBodyStats.bodyCharCount,
      bodyTokenCount: Number.isFinite(message.bodyTokenCount) ? Math.max(0, Number(message.bodyTokenCount)) : normalizedBodyStats.bodyTokenCount,
      responseDurationMs: Number.isFinite(message.responseDurationMs) && Number(message.responseDurationMs) > 0
        ? Number(message.responseDurationMs)
        : undefined,
      usagePromptTokens: Number.isFinite(message.usagePromptTokens) ? Math.max(0, Number(message.usagePromptTokens)) : undefined,
      usageCompletionTokens: Number.isFinite(message.usageCompletionTokens) ? Math.max(0, Number(message.usageCompletionTokens)) : undefined,
      usageTotalTokens: Number.isFinite(message.usageTotalTokens) ? Math.max(0, Number(message.usageTotalTokens)) : undefined,
      assistantBlocks: buildAssistantBlocks({
        messageId: message.id,
        content: cleanContent,
        reasoningContent: cleanReasoning || undefined,
        statusEvents: visibleStatusEvents,
        streamStatus: visibleStatusEvents.length > 0 ? undefined : (String(message.streamStatus || "").trim() || undefined),
        attachments: message.attachments,
        webSources: normalizedSources?.length ? normalizedSources : undefined,
      }),
    };
  };

  const sanitizeTitle = (raw: string) => {
    const lines = (raw || "").split("\n").map(l => l.trim()).filter(Boolean);
    const filtered = lines.filter(line => {
      if (line.startsWith("[[STATUS]]")) return false;
      if (line.startsWith("[[STREAM]]")) return false;
      if (line.startsWith("[[SOURCES]]")) return false;
      if (line.startsWith("[[USAGE]]")) return false;
      if (line.startsWith("[ERROR]")) return false;
      if (line.startsWith("AI 正在")) return false;
      if (line.startsWith("AI 判断")) return false;
      if (line.startsWith("已检索到")) return false;
      if (line.startsWith("未能检索到")) return false;
      return true;
    });
    const text = (filtered.join(" ") || raw || "").trim();
    return text
      .replace(/^['"“”「『《【]/, '')
      .replace(/['"“”」』》】]$/, '')
      .replace(/[。！？.!?]+$/, '')
      .trim();
  };

  const deriveTitleFromFirstUserMessage = (userText: string) => {
    const text = (userText || "")
      .replace(/\s+/g, " ")
      .replace(/[？?！!。.,，:：;；]+/g, " ")
      .replace(/^(请帮我|帮我|请|麻烦|帮忙)\s*/g, "")
      .trim();
    const compact = text.replace(/\s+/g, "");
    return (compact || "新对话").slice(0, 10);
  };

  const getAttachmentUrl = (attachment: UploadedAttachment) => {
    if (!attachment.download_url) return "";
    if (/^https?:\/\//i.test(attachment.download_url)) return attachment.download_url;
    return `${API_BASE}${attachment.download_url}`;
  };

  const openAttachment = async (attachment: UploadedAttachment) => {
    const originalPath = String(attachment.original_path || "").trim();
    const storedName = String(attachment.stored_name || "").trim();
    if (originalPath && window.electronAPI?.openFile) {
      const opened = await window.electronAPI.openFile(originalPath);
      if (opened) return;
    }

    if (storedName && attachment.kind === "document" && window.electronAPI?.openUploadedFile) {
      const opened = await window.electronAPI.openUploadedFile(storedName);
      if (opened) return;
    }

    const url = getAttachmentUrl(attachment);
    if (!url) return;
    window.open(url, "_blank", "noopener,noreferrer");
  };

  const saveAttachmentAs = async (attachment: UploadedAttachment) => {
    const originalPath = String(attachment.original_path || "").trim();
    const storedName = String(attachment.stored_name || "").trim();
    const filename = String(attachment.filename || "").trim() || "导出文件";

    if (originalPath && window.electronAPI?.saveFileAs) {
      await window.electronAPI.saveFileAs(originalPath, filename);
      return;
    }

    if (storedName && window.electronAPI?.saveUploadedFileAs) {
      await window.electronAPI.saveUploadedFileAs(storedName, filename);
      return;
    }

    const url = getAttachmentUrl(attachment);
    if (!url) return;
    if (window.electronAPI?.saveMediaFromUrl) {
      await window.electronAPI.saveMediaFromUrl(url, filename);
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const extractAssistantArtifacts = (raw: string): { content: string; attachments: UploadedAttachment[] } => {
    const attachments: UploadedAttachment[] = [];
    const contentLines: string[] = [];

    for (const line of (raw || "").split(/\r?\n/)) {
      const trimmed = line.trim();
      if (trimmed.startsWith("[[FILE]]")) {
        const payload = trimmed.slice("[[FILE]]".length);
        try {
          const parsed = JSON.parse(payload);
          if (parsed?.filename) {
            attachments.push(parsed as UploadedAttachment);
          }
        } catch (e) {
          console.error("[Chat] 文件标记解析失败:", e);
        }
        continue;
      }
      contentLines.push(line);
    }

    return {
      content: contentLines.join("\n"),
      attachments,
    };
  };

  const updateSessionMessages = useCallback((sessionId: string | null, nextMessages: ChatMessage[]) => {
    if (!sessionId) return;
    saveSessionToBackend(sessionId, nextMessages);
    setSessions((prev) => prev.map((session) =>
      session.id === sessionId
        ? { ...session, messageCount: nextMessages.length, timestamp: Date.now() }
        : session
    ));
  }, []);

  const updateDisplayedMessages = useCallback((updater: (prev: ChatMessage[]) => ChatMessage[]) => {
    const targetMessages = viewingSessionId ? viewingMessages : messages;
    const nextMessages = updater(targetMessages);
    if (viewingSessionId) {
      setViewingMessages(nextMessages);
      updateSessionMessages(viewingSessionId, nextMessages);
    } else {
      setMessages(nextMessages);
      updateSessionMessages(currentSessionId, nextMessages);
    }
    return nextMessages;
  }, [currentSessionId, messages, viewingMessages, viewingSessionId, updateSessionMessages]);

  const buildConversationHistory = useCallback((params: {
    previousMessages: ChatMessage[];
    currentContent: string;
    currentAttachments: UploadedAttachment[];
  }): {
    conversationHistory: ConversationRequestMessage[];
    summaryMemory: string;
    semanticRecallMemory: string;
  } => {
    const currentMessage: ConversationRequestMessage = {
      role: "user",
      content: params.currentContent,
      attachments: mapConversationAttachments(params.currentAttachments),
    };

    const modelRemainingBudget = Math.max(
      4096,
      CHAT_CONTEXT_LIMIT - Math.max(maxTokens, 4096) - CHAT_CONTEXT_SAFETY_MARGIN,
    );
    const contextBudget = Math.max(
      4096,
      Math.min(FRONTEND_CHAT_CONTEXT_BUDGET, modelRemainingBudget),
    );

    const normalizedHistory: ConversationRequestMessage[] = params.previousMessages.map((message) => {
      const normalizedAssistant = message.role === "assistant"
        ? normalizeAssistantMessage(message)
        : message;
      return {
        role: normalizedAssistant.role,
        content: normalizedAssistant.content,
        attachments: mapConversationAttachments(normalizedAssistant.attachments),
      };
    });

    const selectedHistory: ConversationRequestMessage[] = [];
    let usedTokens = estimateConversationMessageTokens(currentMessage);

    for (let index = normalizedHistory.length - 1; index >= 0; index -= 1) {
      const candidate = normalizedHistory[index];
      const candidateTokens = estimateConversationMessageTokens(candidate);
      if (usedTokens + candidateTokens > contextBudget) {
        break;
      }
      selectedHistory.unshift(candidate);
      usedTokens += candidateTokens;
    }

    const omittedHistory = normalizedHistory.slice(0, normalizedHistory.length - selectedHistory.length);
    const summaryBudget = Math.min(
      HISTORY_SUMMARY_TOKEN_TARGET,
      Math.max(480, Math.floor(contextBudget * 0.18)),
    );
    const recallBudget = Math.min(
      SEMANTIC_RECALL_TOKEN_TARGET,
      Math.max(320, Math.floor(contextBudget * 0.12)),
    );

    let summary = buildHistorySummaryMemory(omittedHistory, summaryBudget);
    let summaryTokens = summary ? estimateTokenCount(summary) + 24 : 0;
    let semanticRecallMemory = buildSemanticRecallMemory(params.currentContent, omittedHistory, recallBudget);
    let semanticRecallTokens = semanticRecallMemory ? estimateTokenCount(semanticRecallMemory) + 24 : 0;

    while ((summary || semanticRecallMemory) && selectedHistory.length > 0 && usedTokens + summaryTokens + semanticRecallTokens > contextBudget) {
      const movedMessage = selectedHistory.shift();
      if (!movedMessage) break;
      omittedHistory.push(movedMessage);
      usedTokens -= estimateConversationMessageTokens(movedMessage);
      summary = buildHistorySummaryMemory(omittedHistory, summaryBudget);
      summaryTokens = summary ? estimateTokenCount(summary) + 24 : 0;
      semanticRecallMemory = buildSemanticRecallMemory(params.currentContent, omittedHistory, recallBudget);
      semanticRecallTokens = semanticRecallMemory ? estimateTokenCount(semanticRecallMemory) + 24 : 0;
    }

    const conversationHistory: ConversationRequestMessage[] = [];
    if (semanticRecallMemory && usedTokens + semanticRecallTokens <= contextBudget) {
      conversationHistory.push({
        role: "system",
        content: semanticRecallMemory,
      });
    }
    if (summary && usedTokens + summaryTokens + semanticRecallTokens <= contextBudget) {
      conversationHistory.push({
        role: "system",
        content: summary,
      });
    }

    conversationHistory.push(...selectedHistory, currentMessage);
    return {
      conversationHistory,
      summaryMemory: summary,
      semanticRecallMemory,
    };
  }, [maxTokens]);

  const getRegenerateSourceMessage = (messageId: string) => {
    const targetMessages = viewingSessionId ? viewingMessages : messages;
    const targetIndex = targetMessages.findIndex((msg) => msg.id === messageId);
    if (targetIndex === -1) return null;
    const targetMessage = targetMessages[targetIndex];
    if (targetMessage.role === "user") {
      return targetMessage;
    }
    for (let index = targetIndex - 1; index >= 0; index -= 1) {
      if (targetMessages[index].role === "user") {
        return targetMessages[index];
      }
    }
    return null;
  };

  const handleCopyMessage = async (message: ChatMessage) => {
    const text = (message.content || "").trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedMessageId(message.id);
    } catch (error) {
      console.error("复制消息失败:", error);
    }
  };

  const sanitizeExportFilename = (value: string) => {
    const normalized = String(value || "").trim().replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim();
    return normalized || "WorkSurface";
  };

  const cleanExportHeading = (value: string) =>
    String(value || "")
      .replace(/^#{1,6}\s*/, "")
      .replace(/^[^0-9A-Za-z\u4e00-\u9fa5]+/, "")
      .replace(/[*_`~]+/g, "")
      .trim();

  const buildAssistantWordSections = (content: string) => {
    const lines = String(content || "").replace(/\r\n/g, "\n").split("\n");
    const sections: Array<{ heading: string; content: string }> = [];
    let currentHeading = "正文";
    let currentLines: string[] = [];

    const flush = () => {
      const text = currentLines.join("\n").trim();
      if (!text) return;
      sections.push({ heading: currentHeading, content: text });
      currentLines = [];
    };

    for (const rawLine of lines) {
      const line = rawLine.trimEnd();
      const headingMatch = line.trim().match(/^(#{1,6})\s+(.+)$/);
      if (headingMatch) {
        flush();
        currentHeading = cleanExportHeading(headingMatch[2]) || "正文";
        continue;
      }
      currentLines.push(line);
    }

    flush();

    return sections.length > 0
      ? sections
      : [{ heading: "正文", content: String(content || "").trim() }];
  };

  const downloadExportedBlob = (blob: Blob, fallbackTitle: string, format: "word", response: Response) => {
    const contentDisposition = response.headers.get("Content-Disposition");
    let filename = `${fallbackTitle}.${format === "word" ? "docx" : format}`;

    if (contentDisposition) {
      const utf8FilenameMatch = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
      if (utf8FilenameMatch?.[1]) {
        try {
          filename = decodeURIComponent(utf8FilenameMatch[1]);
        } catch {
          filename = utf8FilenameMatch[1];
        }
      } else {
        const filenameMatch = contentDisposition.match(/filename=(.+)/);
        if (filenameMatch?.[1]) {
          filename = filenameMatch[1].replace(/['"]/g, "");
        }
      }
    }

    const url = window.URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.URL.revokeObjectURL(url);
  };

  const exportAssistantMessageToWord = async (message: ChatMessage) => {
    const content = (message.content || "").trim();
    if (!content) return;
    const title = sanitizeExportFilename(
      cleanExportHeading(content.split("\n").find((line) => line.trim()) || "").slice(0, 24) || "AI回复"
    );
    const sections = buildAssistantWordSections(content);

    const response = await fetch(`${EXPORT_API_BASE}/export`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        format: "word",
        doc_type: "meeting",
        data: {
          title,
          sections,
        },
      }),
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: "导出失败" }));
      throw new Error(errorData.detail || `HTTP ${response.status}`);
    }

    const blob = await response.blob();
    downloadExportedBlob(blob, title, "word", response);
  };

  const startEditMessage = (message: ChatMessage) => {
    if (message.role !== "user") return;
    setEditingMessageId(message.id);
    setEditingMessageText(message.content || "");
  };

  const cancelEditingMessage = () => {
    setEditingMessageId(null);
    setEditingMessageText("");
  };

  const saveEditedMessage = () => {
    if (isViewingHistorySession) return;
    if (!editingMessageId) return;
    const nextContent = editingMessageText.trim();
    if (!nextContent) return;
    updateDisplayedMessages((prev) => prev.map((msg) =>
      msg.id === editingMessageId
        ? { ...msg, content: nextContent }
        : msg
    ));
    cancelEditingMessage();
  };

  const handleRegenerateMessage = async (messageId: string) => {
    if (loading || isViewingHistorySession) return;
    const sourceMessage = getRegenerateSourceMessage(messageId);
    if (!sourceMessage) return;
    cancelEditingMessage();
    await sendMessage(sourceMessage.content, {
      attachments: sourceMessage.attachments || [],
    });
  };

  // 智能生成会话标题（基于用户问题和AI回复）
  const generateSmartTitle = async (userQuestion: string, sessionId: string, msgsAtCallTime: ChatMessage[]) => {
    if (!sessionId) return;
    
    try {
      // 构建一个专门的请求来生成标题
      const titlePrompt = `请根据以下对话内容，生成一个简洁的中文标题（不超过10个字），用于标识这个对话的主题。

用户问题：${userQuestion}

要求：
1. **只返回标题文本**，不要有任何其他说明、标点符号或引号
2. 标题应该准确反映对话的核心主题
3. 使用简洁明了的语言，控制在10个汉字以内
4. 如果是天气查询，格式为"地点+天气"
5. 如果是知识问答，提取核心关键词
6. 避免使用"关于"、"如何"等冗余词汇

示例：
- "成都明天天气"而不是"查询成都明天天气情况"
- "Python编程技巧"而不是"关于Python编程语言的一些实用技巧分享"
- "会议纪要模板"而不是"如何编写一份完整的会议纪要文档模板"
- "股票市场分析"而不是"对当前股票市场走势的分析报告"`;

      const response = await fetch(`${CHAT_API_BASE}/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          messages: [{ role: 'user', content: titlePrompt }],
          vllm_url: vllmUrl,
          model: model || undefined,
          reasoning_depth: reasoningDepth,
          temperature,
          top_p: topP,
          max_tokens: 50, // 只需要很短的回复
          search_engine: searchEngine,
          force_web_search: false,
          ...(webSearchMode === "agentic" ? { web_search_mode: "disabled" } : {}),
        }),
      });

      if (!response.ok) return;

      const reader = response.body?.getReader();
      const decoder = new TextDecoder();
      let generatedTitle = '';

      while (true) {
        const { done, value } = await reader!.read();
        if (done) break;
        
        const text = decoder.decode(value, { stream: true });
        generatedTitle += text;
      }

      generatedTitle = extractLatestStreamContent(generatedTitle);

      // 清理生成的标题（去除可能的引号、空格等）
      let cleanTitle = sanitizeTitle(generatedTitle).substring(0, 10);
      
      // 如果标题为空或太短，使用用户输入作为标题
      if (!cleanTitle || cleanTitle.length < 2) {
        cleanTitle = deriveTitleFromFirstUserMessage(userQuestion);
      }

      if (cleanTitle.startsWith("AI正在") || cleanTitle.startsWith("AI 正在") || cleanTitle.startsWith("新对话")) {
        cleanTitle = deriveTitleFromFirstUserMessage(userQuestion);
      }

      // 更新会话标题并用调用时的消息保存到后端（避免异步完成后消息已被清空）
      setSessions(prev => prev.map(s => 
        s.id === sessionId 
          ? { ...s, title: cleanTitle }
          : s
      ));
      saveSessionToBackend(sessionId, msgsAtCallTime, { title: cleanTitle });

    } catch (error) {
      console.error('生成智能标题失败:', error);
      // 失败时使用用户输入作为标题
      const fallbackTitle = deriveTitleFromFirstUserMessage(userQuestion);
      setSessions(prev => prev.map(s => 
        s.id === sessionId 
          ? { ...s, title: fallbackTitle }
          : s
      ));
      saveSessionToBackend(sessionId, msgsAtCallTime, { title: fallbackTitle });
    }
  };

  // 创建新对话
  const createNewChat = () => {
    setViewingSessionId(null);
    setViewingMessages([]);
    setStreamingAssistantMessageId(null);
    resetStreamingPatchState();
    const newSession: ChatSession = {
      id: generateId(),
      title: '新对话',
      timestamp: Date.now(),
      messageCount: 0,
      localSystemMode: "auto",
    };
    setSessions(prev => [newSession, ...prev]);
    setCurrentSessionId(newSession.id);
    setLocalSystemMode("auto");
    setSessionArchiveMemory(newSession.id, undefined);
    setMessages([]);
    // 立即保存到后端（传入 title/timestamp 避免 sessionsRef 未同步）
    saveSessionToBackend(newSession.id, [], {
      title: newSession.title,
      timestamp: newSession.timestamp,
      localSystemMode: "auto",
    });
  };

  // 切换会话（完整切换：中止 AI、清空消息、加载新会话）
  const loadSession = async (sessionId: string) => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    loadingSessionRef.current = true;
    setLoading(false);
    setStreamingAssistantMessageId(null);
    resetStreamingPatchState();
    setViewingSessionId(null);
    setViewingMessages([]);
    setCurrentSessionId(sessionId);
    setMessages([]);
    try {
      const response = await fetch(`${CHAT_API_BASE}/chat-history/${encodeURIComponent(sessionId)}`);
      if (response.ok) {
        const data = await response.json();
        const msgs = (data.messages || [])
          .map((m: ChatMessage) => (m.role === 'assistant' ? normalizeAssistantMessage(m) : m))
          .filter((m: ChatMessage) =>
            m.content.trim() !== '' ||
            (m.reasoningContent || '').trim() !== '' ||
            (m.streamStatus || '').trim() !== '' ||
            (m.statusEvents || []).length > 0 ||
            (m.webSources || []).length > 0 ||
            (m.assistantBlocks || []).length > 0
          );
        setSessionArchiveMemory(sessionId, {
          summaryMemory: String(data.summary_memory || "").trim() || undefined,
          summaryUpdatedAt: Number(data.summary_updated_at || 0) || undefined,
        });
        setLocalSystemMode(normalizeLocalSystemMode(data.local_system_mode));
        setMessages(msgs);
        setSessions(prev => prev.map(s =>
          s.id === sessionId
            ? {
                ...s,
                messageCount: msgs.length,
                timestamp: data.timestamp ?? s.timestamp,
                localSystemMode: normalizeLocalSystemMode(data.local_system_mode),
              }
            : s
        ));
      }
    } catch (e) {
      console.error('[Load Session] 加载异常:', e);
    } finally {
      loadingSessionRef.current = false;
    }
  };

  // 查看指定会话（不中断当前 AI 对话，仅切换显示）
  const viewSession = async (sessionId: string) => {
    if (sessionId === currentSessionId) {
      setViewingSessionId(null);
      setViewingMessages([]);
      return;
    }
    try {
      const url = `${CHAT_API_BASE}/chat-history/${encodeURIComponent(sessionId)}`;
      const response = await fetch(url);
      if (response.ok) {
        const data = await response.json();
        const msgs = (data.messages || [])
          .map((m: ChatMessage) => (m.role === 'assistant' ? normalizeAssistantMessage(m) : m))
          .filter((m: ChatMessage) =>
            m.content.trim() !== '' ||
            (m.reasoningContent || '').trim() !== '' ||
            (m.streamStatus || '').trim() !== '' ||
            (m.statusEvents || []).length > 0 ||
            (m.webSources || []).length > 0 ||
            (m.assistantBlocks || []).length > 0
          );
        setSessionArchiveMemory(sessionId, {
          summaryMemory: String(data.summary_memory || "").trim() || undefined,
          summaryUpdatedAt: Number(data.summary_updated_at || 0) || undefined,
        });
        setViewingMessages(msgs);
        setViewingSessionId(sessionId);
        setSessions(prev => prev.map(s =>
          s.id === sessionId
            ? { ...s, messageCount: msgs.length, timestamp: data.timestamp ?? s.timestamp }
            : s
        ));
      }
    } catch (e) {
      console.error('[View Session] 加载异常:', e);
    }
  };

  // 删除会话（从后端）
  const deleteSession = async (sessionId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    setSessionArchiveMemory(sessionId, undefined);
    
    // 从后端删除
    try {
      await fetch(`${CHAT_API_BASE}/chat-history/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
    } catch (err) {
      console.error('删除会话失败:', err);
    }
    
    // 更新前端状态
    setSessions(prev => {
      const remaining = prev.filter(s => s.id !== sessionId);
      
      // 如果删除的是当前活跃会话，自动切换到其他会话
      if (currentSessionId === sessionId) {
        if (remaining.length > 0) {
          loadSession(remaining[0].id);
        } else {
          setMessages([]);
          setCurrentSessionId(null);
        }
      }
      // 如果删除的是正在查看的会话，清除查看状态
      if (viewingSessionId === sessionId) {
        setViewingSessionId(null);
        setViewingMessages([]);
      }
      
      return remaining;
    });
  };

  // 停止 AI 响应
  const stopResponse = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setStreamingAssistantMessageId(null);
      resetStreamingPatchState();
      setLoading(false);
      
      onStatusUpdate?.({
        statusText: "已停止",
        wordCount: 0,
        charCount: 0,
        progress: 0,
        isIndeterminate: false,
      });
    }
  };

  // 发送消息到 AI
  const sendMessage = async (content: string, options?: { attachments?: UploadedAttachment[]; localSystemModeOverride?: "auto" | "operate" }) => {
    // 如果正在查看其他会话，回到活跃会话
    if (viewingSessionId) {
      setViewingSessionId(null);
      setViewingMessages([]);
    }
    const trimmed = content.trim();
    const providedAttachments = options?.attachments;
    const requestLocalSystemMode = options?.localSystemModeOverride ?? localSystemMode;
    if ((!trimmed && (providedAttachments || pendingAttachments).length === 0) || loading) return;
    autoScrollPinnedRef.current = true;
    const finalContent = trimmed || "请分析附件";
    const attachmentsForThisMessage = providedAttachments ?? pendingAttachments;

    const userMessage: ChatMessage = {
      id: generateId(),
      role: 'user',
      content: finalContent,
      timestamp: Date.now(),
      attachments: attachmentsForThisMessage.length > 0 ? attachmentsForThisMessage : undefined,
    };

    setMessages(prev => [...prev, userMessage]);
    if (!providedAttachments && attachmentsForThisMessage.length > 0) setPendingAttachments([]);
    
    // 更新会话信息（标题和消息数量）
    if (currentSessionId) {
      const newMessageCount = messages.length + 1;
      let newTitle = sessions.find(s => s.id === currentSessionId)?.title || '';
      
      // 如果是第一条消息，立即用首条用户消息生成会话标题
      if (newMessageCount === 1) {
        const derivedTitle = deriveTitleFromFirstUserMessage(finalContent);
        newTitle = derivedTitle;
        setSessions(prev => prev.map(s => 
          s.id === currentSessionId 
            ? { ...s, title: derivedTitle, messageCount: newMessageCount, timestamp: Date.now() }
            : s
        ));
      } else {
        setSessions(prev => prev.map(s => 
          s.id === currentSessionId 
            ? { ...s, messageCount: newMessageCount, timestamp: Date.now() }
            : s
        ));
      }
    }
    
    setInputValue("");
    setLoading(true);

    // 更新状态栏
    onStatusUpdate?.({
      statusText: "AI 正在思考...",
      wordCount: finalContent.length,
      charCount: finalContent.length,
      progress: 0,
      isIndeterminate: true,
    });

    try {
      // 创建 AbortController 用于中断请求
      abortControllerRef.current = new AbortController();
      
      const {
        conversationHistory,
        summaryMemory,
        semanticRecallMemory,
      } = buildConversationHistory({
        previousMessages: messages,
        currentContent: finalContent,
        currentAttachments: attachmentsForThisMessage,
      });
      if (currentSessionId) {
        setSessionArchiveMemory(currentSessionId, {
          summaryMemory: summaryMemory || undefined,
          summaryUpdatedAt: summaryMemory ? Date.now() : undefined,
        });
      }
      console.log("[Chat] 上下文裁剪结果:", {
        previousMessageCount: messages.length,
        requestMessageCount: conversationHistory.length,
        hasHistorySummaryMemory: !!summaryMemory,
        hasSemanticRecallMemory: !!semanticRecallMemory,
      });

      // 通过后端代理调用 AI 服务，避免 CORS 问题
      const response = await fetch(`${CHAT_API_BASE}/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          messages: conversationHistory,
          vllm_url: vllmUrl, // 传递 AI 服务地址给后端
          model: model || undefined,
          reasoning_depth: reasoningDepth,
          temperature,
          top_p: topP,
          max_tokens: maxTokens, // 传递全局 max_tokens 设置
          search_engine: searchEngine,
          force_web_search: webSearchMode === "force",
          ...(webSearchMode === "agentic" ? { web_search_mode: "agentic" } : {}),
          local_system_mode: requestLocalSystemMode,
          attachments: attachmentsForThisMessage.map(a => ({ attachment_id: a.attachment_id })),
        }),
        signal: abortControllerRef.current.signal, // 添加中止信号
      });

      if (!response.ok) {
        throw new Error(`请求失败 (${response.status}): ${response.statusText}`);
      }

      // 创建助手消息占位符
      const assistantMessageId = generateId();
      const assistantResponseStartedAt = Date.now();
      setStreamingAssistantMessageId(assistantMessageId);
      setMessages(prev => [...prev, {
        id: assistantMessageId,
        role: 'assistant',
        content: '',
        timestamp: Date.now(),
        reasoningContent: '',
        streamStatus: '',
        statusEvents: [],
        webSources: undefined,
        assistantBlocks: [],
      }]);

      // 流式读取响应
      const reader = response.body?.getReader();
      const decoder = new TextDecoder();
      let rawStreamContent = '';
      let rawReasoningContent = '';
      let finalStreamContent = '';
      let controlBuffer = '';
      let isFinalPhase = false;
      // #region debug-point B:stream-start
      fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"smart-chat-no-response",runId:"pre-fix",hypothesisId:"B",location:"components/ChatPanel.tsx:1929",msg:"[DEBUG] frontend stream reader created",data:{assistantMessageId,requestLocalSystemMode,responseStatus:response.status,messagePreview:finalContent.slice(0,120)},ts:Date.now()})}).catch(()=>{});
      // #endregion
      let debugChunkCount = 0;

      const handleControlMessage = (line: string) => {
        if (line.startsWith(STREAM_PHASE_MARKER)) {
          try {
            const payload = JSON.parse(line.slice(STREAM_PHASE_MARKER.length));
            if (payload?.type === 'stream_phase') {
              isFinalPhase = payload.phase === 'final';
              if (payload.replace) {
                finalStreamContent = '';
                scheduleStreamingPatch(assistantMessageId, '', cleanAssistantReasoning(rawReasoningContent) || undefined);
              }
            }
          } catch (error) {
            console.warn("解析流阶段消息失败:", error);
          }
          return true;
        }
        if (line.startsWith(STREAM_STATUS_MARKER)) {
          try {
            const payload = JSON.parse(line.slice(STREAM_STATUS_MARKER.length));
            // #region debug-point B:status-event
            fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"smart-chat-no-response",runId:"pre-fix",hypothesisId:"B",location:"components/ChatPanel.tsx:1954",msg:"[DEBUG] frontend received status marker",data:{eventKey:String(payload?.event_key||""),status:String(payload?.status||""),messagePreview:String(payload?.message||"").slice(0,120)},ts:Date.now()})}).catch(()=>{});
            // #endregion
            const nextEvent = normalizeStreamStatusEvent(payload);
            const nextStatus = String(payload?.message || "").trim();
            if (nextEvent || nextStatus) {
              setMessages((prev) => prev.map((msg) =>
                msg.id === assistantMessageId
                  ? {
                      ...msg,
                      streamStatus: nextStatus,
                      statusEvents: nextEvent ? mergeStreamStatusEvents(msg.statusEvents, nextEvent) : msg.statusEvents,
                      assistantBlocks: buildAssistantBlocks({
                        messageId: msg.id,
                        content: msg.content,
                        reasoningContent: msg.reasoningContent,
                        statusEvents: nextEvent ? mergeStreamStatusEvents(msg.statusEvents, nextEvent) : msg.statusEvents,
                        streamStatus: nextStatus,
                        attachments: msg.attachments,
                        webSources: msg.webSources,
                      }),
                    }
                  : msg
              ));
              requestAutoScrollIfPinned("auto");
            }
          } catch (error) {
            console.warn("解析状态消息失败:", error);
          }
          return true;
        }
        if (line.startsWith(STREAM_SOURCES_MARKER)) {
          try {
            const payload = JSON.parse(line.slice(STREAM_SOURCES_MARKER.length));
            const nextSources = Array.isArray(payload?.sources)
              ? payload.sources
                  .map((item: any) => ({
                    title: String(item?.title || "").trim(),
                    link: String(item?.link || "").trim(),
                    source: String(item?.source || "").trim() || undefined,
                    summary: String(item?.summary || "").trim() || undefined,
                    excerpt: String(item?.excerpt || "").trim() || undefined,
                    published_at: String(item?.published_at || "").trim() || undefined,
                  }))
                  .filter((item: WebSource) => item.title && item.link)
              : [];
            if (nextSources.length > 0) {
              setMessages((prev) => prev.map((msg) =>
                msg.id === assistantMessageId
                  ? {
                      ...msg,
                      webSources: nextSources,
                      assistantBlocks: buildAssistantBlocks({
                        messageId: msg.id,
                        content: msg.content,
                        reasoningContent: msg.reasoningContent,
                        statusEvents: msg.statusEvents,
                        streamStatus: msg.streamStatus,
                        attachments: msg.attachments,
                        webSources: nextSources,
                      }),
                    }
                  : msg
              ));
              requestAutoScrollIfPinned("auto");
            }
          } catch (error) {
            console.warn("解析联网来源失败:", error);
          }
          return true;
        }
        if (line.startsWith(STREAM_REASONING_MARKER)) {
          try {
            const payload = JSON.parse(line.slice(STREAM_REASONING_MARKER.length));
            const nextDelta = String(payload?.content || "");
            if (payload?.replace) {
              rawReasoningContent = nextDelta;
            } else if (nextDelta) {
              rawReasoningContent += nextDelta;
            }
            const cleanedReasoning = cleanAssistantReasoning(rawReasoningContent);
            scheduleStreamingPatch(
              assistantMessageId,
              isFinalPhase ? finalStreamContent : cleanStreamingAssistantContent(rawStreamContent),
              cleanedReasoning || undefined,
            );
          } catch (error) {
            console.warn("解析思考流失败:", error);
          }
          return true;
        }
        if (line.startsWith(STREAM_USAGE_MARKER)) {
          try {
            const payload = JSON.parse(line.slice(STREAM_USAGE_MARKER.length));
            const usagePromptTokens = Number(payload?.prompt_tokens || 0);
            const usageCompletionTokens = Number(payload?.completion_tokens || 0);
            const usageTotalTokens = Number(payload?.total_tokens || 0);
            setMessages((prev) => prev.map((msg) =>
              msg.id === assistantMessageId
                ? {
                    ...msg,
                    usagePromptTokens: usagePromptTokens > 0 ? usagePromptTokens : undefined,
                    usageCompletionTokens: usageCompletionTokens > 0 ? usageCompletionTokens : undefined,
                    usageTotalTokens: usageTotalTokens > 0 ? usageTotalTokens : undefined,
                  }
                : msg
            ));
          } catch (error) {
            console.warn("解析 usage 消息失败:", error);
          }
          return true;
        }
        return line.startsWith(STREAM_STATUS_MARKER) || line.startsWith(STREAM_USAGE_MARKER);
      };

      while (true) {
        const { done, value } = await reader!.read();
        debugChunkCount += 1;
        // #region debug-point B:reader-read
        if (debugChunkCount <= 5 || done) fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"smart-chat-no-response",runId:"pre-fix",hypothesisId:"B",location:"components/ChatPanel.tsx:2048",msg:"[DEBUG] frontend reader.read resolved",data:{chunkIndex:debugChunkCount,done,byteLength:value?.length||0},ts:Date.now()})}).catch(()=>{});
        // #endregion
        if (done) break;
        // If user switched sessions during streaming, stop updating
        if (loadingSessionRef.current) break;
        
        const text = decoder.decode(value, { stream: true });
        // #region debug-point E:decoded-chunk
        if (debugChunkCount <= 5) fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"smart-chat-no-response",runId:"pre-fix",hypothesisId:"E",location:"components/ChatPanel.tsx:2054",msg:"[DEBUG] frontend decoded chunk",data:{chunkIndex:debugChunkCount,textPreview:text.slice(0,180)},ts:Date.now()})}).catch(()=>{});
        // #endregion
        
        // 检查是否是错误消息
        if (text.includes('[ERROR]')) {
          throw new Error(text);
        }

        controlBuffer += text;
        const parsedChunk = splitStreamingBuffer(controlBuffer, (line) => {
          handleControlMessage(line);
        });
        controlBuffer = parsedChunk.remaining;
        const contentText = parsedChunk.contentText;

        if (!contentText) continue;

        if (isFinalPhase) {
          finalStreamContent += contentText;
        } else {
          rawStreamContent += contentText;
        }

        const contentToShow = isFinalPhase
          ? finalStreamContent
          : cleanStreamingAssistantContent(rawStreamContent);
        const reasoningToShow = cleanAssistantReasoning(rawReasoningContent);
        scheduleStreamingPatch(assistantMessageId, contentToShow, reasoningToShow || undefined);
      }

      const trailingParsed = splitStreamingBuffer(controlBuffer, (line) => {
        handleControlMessage(line);
      });
      const trailingText = trailingParsed.contentText;
      if (trailingText) {
        if (isFinalPhase) {
          finalStreamContent += trailingText;
        } else {
          rawStreamContent += trailingText;
        }
      }
      controlBuffer = trailingParsed.remaining;
      // #region debug-point E:stream-finished
      fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"smart-chat-no-response",runId:"pre-fix",hypothesisId:"E",location:"components/ChatPanel.tsx:2094",msg:"[DEBUG] frontend stream loop finished",data:{debugChunkCount,remainingLength:controlBuffer.length,rawLength:rawStreamContent.length,finalLength:finalStreamContent.length},ts:Date.now()})}).catch(()=>{});
      // #endregion

      // 清理 AbortController
      abortControllerRef.current = null;

      // If user switched sessions during streaming, skip all post-processing
      if (loadingSessionRef.current) return;

      // 清理状态信息（联网搜索过程信息等）
      const parsed = extractAssistantArtifacts(finalStreamContent || rawStreamContent);
      const cleanContent = cleanAssistantContent(parsed.content);
      const cleanReasoning = cleanAssistantReasoning(rawReasoningContent);
      const completedBodyStats = buildAssistantBodyStats(cleanContent);
      const responseDurationMs = Math.max(0, Date.now() - assistantResponseStartedAt);
      const completedStatusEvents = Array.isArray(messagesRef.current.find((msg) => msg.id === assistantMessageId)?.statusEvents)
        ? (messagesRef.current.find((msg) => msg.id === assistantMessageId)?.statusEvents || []).filter((item: any) => item?.state !== "running")
        : undefined;
      resetStreamingPatchState();

      // 更新为清理后的内容
      setMessages(prev => prev.map(msg => 
        msg.id === assistantMessageId 
          ? {
              ...msg,
              content: cleanContent,
              reasoningContent: cleanReasoning || undefined,
              streamStatus: undefined,
              statusEvents: completedStatusEvents,
              attachments: parsed.attachments.length > 0 ? parsed.attachments : msg.attachments,
              bodyCharCount: completedBodyStats.bodyCharCount,
              bodyTokenCount: completedBodyStats.bodyTokenCount,
              responseDurationMs,
              assistantBlocks: buildAssistantBlocks({
                messageId: msg.id,
                content: cleanContent,
                reasoningContent: cleanReasoning || undefined,
                statusEvents: completedStatusEvents,
                attachments: parsed.attachments.length > 0 ? parsed.attachments : msg.attachments,
                webSources: msg.webSources,
              }),
            }
          : msg
      ));
      requestAutoScrollIfPinned("smooth");

      // 如果是第一轮对话，确保标题始终来自首条用户消息，而不是 AI 回复
      if (messages.length === 0 && currentSessionId) {
        const firstUserMessage = messagesRef.current.find((msg) => msg.role === 'user');
        const derivedTitle = deriveTitleFromFirstUserMessage(firstUserMessage?.content || finalContent);
        setSessions(prev => prev.map(s =>
          s.id === currentSessionId
            ? { ...s, title: derivedTitle }
            : s
        ));
        saveSessionToBackend(currentSessionId, [...messagesRef.current], { title: derivedTitle });
      }

      onStatusUpdate?.({
        statusText: "就绪",
        wordCount: 0,
        charCount: 0,
        progress: 0,
        isIndeterminate: false,
      });
    } catch (error: any) {
      // 如果是用户主动停止，不显示错误
      if (error.name === 'AbortError') {
        console.log("[INFO] AI 响应已被用户停止");
        return;
      }
      
      console.error("AI 对话请求失败:", error);

      const errorMessage: ChatMessage = {
        id: generateId(),
        role: 'assistant',
        content: `连接 AI 服务失败：${error.message}\n\n请检查 vLLM 是否已启动，以及模型地址是否正确。`,
        timestamp: Date.now(),
      };

      setMessages(prev => [...prev, errorMessage]);

      onStatusUpdate?.({
        statusText: "AI 连接失败",
        wordCount: 0,
        charCount: 0,
        progress: 0,
        isIndeterminate: false,
      });
    } finally {
      setStreamingAssistantMessageId(null);
      resetStreamingPatchState();
      setLoading(false);
      abortControllerRef.current = null; // 清理 AbortController
    }
  };

  // 处理发送（支持 Shift+Enter 换行，Enter 发送）
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(inputValue);
    }
  };

  const handleInputPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const clipboardItems = Array.from(e.clipboardData?.items || []);
    const imageFiles = clipboardItems
      .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
      .map((item, index) => {
        const file = item.getAsFile();
        if (!file) return null;
        const extension = file.type.split("/")[1] || "png";
        const hasUsableName = file.name && !/^image\.[a-z0-9]+$/i.test(file.name);
        if (hasUsableName) return file;
        return new File([file], `pasted-image-${Date.now()}-${index}.${extension}`, { type: file.type });
      })
      .filter(Boolean) as File[];

    if (imageFiles.length === 0) {
      return;
    }

    e.preventDefault();
    uploadFiles(imageFiles);
  };

      // 清空对话
  const clearChat = () => {
    setMessages([]);
    if (currentSessionId) {
      localStorage.removeItem(`chat_messages_${currentSessionId}`);
      setSessions(prev => prev.map(s => 
        s.id === currentSessionId 
          ? { ...s, messageCount: 0, timestamp: Date.now() }
          : s
      ));
    }
    onStatusUpdate?.({
      statusText: "对话已清空",
      wordCount: 0,
      charCount: 0,
      progress: 0,
      isIndeterminate: false,
    });
  };

  // 格式化时间戳
  const formatTime = (timestamp: number) => {
    const date = new Date(timestamp);
    return `${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`;
  };

  const formatDuration = (durationMs?: number) => {
    const safeDurationMs = Number(durationMs || 0);
    if (!safeDurationMs || safeDurationMs <= 0) return "";
    if (safeDurationMs < 1000) {
      return `${(safeDurationMs / 1000).toFixed(1)}秒`;
    }
    const totalSeconds = Math.round(safeDurationMs / 1000);
    if (totalSeconds < 60) {
      return `${totalSeconds}秒`;
    }
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = totalSeconds % 60;
    if (minutes < 60) {
      return seconds > 0 ? `${minutes}分${seconds}秒` : `${minutes}分钟`;
    }
    const hours = Math.floor(minutes / 60);
    const remainMinutes = minutes % 60;
    return remainMinutes > 0 ? `${hours}小时${remainMinutes}分钟` : `${hours}小时`;
  };

  const renderAssistantMessageMeta = (message: ChatMessage) => {
    const usageTotalTokens = Number(message.usageTotalTokens || 0);
    const bodyCharCount = Number(message.bodyCharCount || 0);
    const fallbackEstimatedTokens = Number(message.bodyTokenCount || 0);
    const displayTokens = usageTotalTokens > 0 ? usageTotalTokens : fallbackEstimatedTokens;
    const metaItems = [
      `${formatTime(message.timestamp)}`,
      bodyCharCount > 0 ? `${bodyCharCount}字` : "",
      displayTokens > 0 ? `${displayTokens} Tokens` : "",
      formatDuration(message.responseDurationMs),
    ].filter(Boolean);
    return (
      <span className="chat-message-time block text-xs ui-text-dim">
        {metaItems.join(" · ")}
      </span>
    );
  };

  const renderInlineContent = (content: string, keyPrefix: string) => {
    const renderTextWithHighlights = (text: string, textKey: string) => {
      const numberRegex = /((?:[¥$￥])?\d+(?:\.\d+)?(?:万亿|亿|万|千)?(?:\s?(?:Token|token|tokens|%|％|倍|项|家|次|款|篇|例|小时|分钟|秒|天|元|美元|亿元|万人|万台|万字))?(?:\/[^\s，。；、：:]+)?)/g;
      const shouldHighlightNumericSegment = (segment: string) => {
        const value = String(segment || "").trim();
        if (!value) return false;
        if (/^\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?$/.test(value)) return false;
        if (/^\d{1,2}月(?:\d{1,2}日)?$/.test(value)) return false;
        if (/^\d{1,2}日$/.test(value)) return false;
        return /[¥$￥%％]|Token|token|tokens|万亿|亿元|亿|万|千|倍|项|家|次|款|篇|例|小时|分钟|秒|天|元|美元|万人|万台|万字/.test(value);
      };
      const segments = text.split(numberRegex);
      return segments.map((segment, segmentIndex) => {
        if (!segment) return null;
        if (numberRegex.test(segment) && shouldHighlightNumericSegment(segment)) {
          numberRegex.lastIndex = 0;
          return (
            <span key={`${textKey}-num-${segmentIndex}`} className="chat-assistant-article-number">
              {segment}
            </span>
          );
        }
        numberRegex.lastIndex = 0;
        return <span key={`${textKey}-seg-${segmentIndex}`}>{segment}</span>;
      });
    };

    const parts = content.split(/(```[\s\S]*?```|`[^`]+`)/g);
    return parts.map((part, index) => {
      if (part.startsWith("```") && part.endsWith("```")) {
        // 代码块
        const codeContent = part.slice(3, -3).replace(/^[a-z]+\n/, "");
        return (
          <pre key={`${keyPrefix}-code-${index}`} className="bg-black/40 rounded-lg p-3 my-2 overflow-x-auto text-sm font-mono">
            <code>{codeContent}</code>
          </pre>
        );
      } else if (part.startsWith("`") && part.endsWith("`")) {
        // 行内代码
        return (
          <code key={`${keyPrefix}-inline-${index}`} className="bg-white/10 rounded px-1 py-0.5 text-sm font-mono">
            {part.slice(1, -1)}
          </code>
        );
      } else {
        // 普通文本，处理加粗 **text**
        const boldParts = part.split(/(\*\*[^*]+\*\*)/g);
        return (
          <span key={`${keyPrefix}-text-${index}`}>
            {boldParts.map((bp, i) => {
              if (bp.startsWith("**") && bp.endsWith("**")) {
                return <strong key={`${keyPrefix}-strong-${index}-${i}`} className="font-bold">{bp.slice(2, -2)}</strong>;
              }
              // 处理换行
              return bp.split("\n").map((line, j) => (
                <span key={`${keyPrefix}-${index}-${i}-${j}`}>
                  {j > 0 && <br />}
                  {renderTextWithHighlights(line, `${keyPrefix}-${index}-${i}-${j}`)}
                </span>
              ));
            })}
          </span>
        );
      }
    });
  };

  // 简单的 Markdown 渲染（加粗、代码块）
  const renderContent = (content: string) => renderInlineContent(content, "content");

  const openWebSourceInBrowser = async (url: string) => {
    const targetUrl = String(url || "").trim();
    if (!targetUrl) return;

    try {
      if (window.electronAPI?.openExternal) {
        const opened = await window.electronAPI.openExternal(targetUrl);
        if (opened) return;
      }
    } catch (error) {
      console.error("打开资料来源失败:", error);
    }

    if (!window.electronAPI?.openExternal) {
      window.open(targetUrl, "_blank", "noopener,noreferrer");
    }
  };

  const renderWebSources = (sources: WebSource[], messageId: string) => {
    if (!sources.length) return null;
    return (
      <div className="chat-web-sources">
        <div className="chat-web-sources-label">资料来源</div>
        <div className="chat-web-sources-list">
          {sources.map((item, index) => (
            <a
              key={`${messageId}-source-${index}`}
              href={item.link}
              target="_self"
              rel="noopener noreferrer"
              className="chat-web-source-card"
              onClick={(event) => {
                event.preventDefault();
                void openWebSourceInBrowser(item.link);
              }}
              title={item.title}
            >
              <span className="chat-web-source-index" aria-hidden="true">
                {index + 1}
              </span>
              <span className="chat-web-source-body">
                <span className="chat-web-source-title">{item.title}</span>
              </span>
            </a>
          ))}
        </div>
      </div>
    );
  };

  const renderAssistantAttachmentCards = (attachments: UploadedAttachment[]) => {
    if (!attachments.length) return null;
    return (
      <div className="mb-2 flex flex-col gap-2 items-start">
        {attachments.map((att) => {
          const isImage = (att.kind === 'image') || (att.mime_type || '').startsWith('image/');
          const attachmentUrl = getAttachmentUrl(att);
          if (isImage && attachmentUrl) {
            const previewSrc = attachmentUrl;
            return (
              <div
                key={att.attachment_id}
                className="chat-image-card rounded-xl overflow-hidden border border-white/10 bg-black/20 w-[180px] max-w-[180px] cursor-zoom-in"
                onDoubleClick={() => setPreviewImage({ src: previewSrc, name: att.filename })}
                onContextMenu={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  void saveAttachmentAs(att);
                }}
                title="双击查看原图，右键另存为"
              >
                <img
                  src={previewSrc}
                  alt={att.filename}
                  className="block w-full h-[120px] object-cover"
                />
                <div className="px-2 py-1 text-[11px] ui-text-dim truncate" title={att.filename}>
                  {att.filename}
                </div>
              </div>
            );
          }
          return (
            <div
              key={att.attachment_id}
              className={`chat-attachment-card px-3 py-2 rounded-xl border border-white/10 bg-white/10 backdrop-blur-sm max-w-[320px] min-w-[220px] ${
                attachmentUrl ? 'cursor-pointer hover:bg-white/15 transition' : ''
              }`}
              onDoubleClick={() => attachmentUrl && openAttachment(att)}
              onContextMenu={(e) => {
                e.preventDefault();
                e.stopPropagation();
                saveAttachmentAs(att);
              }}
              title={attachmentUrl ? '双击直接打开文件' : undefined}
            >
              {attachmentUrl ? (
                <button
                  type="button"
                  onClick={() => openAttachment(att)}
                  className="chat-attachment-link text-xs ui-accent-text underline underline-offset-2 truncate text-left max-w-full hover:opacity-80"
                  title={att.filename}
                >
                  {att.filename}
                </button>
              ) : (
                <div className="text-xs ui-text truncate">{att.filename}</div>
              )}
              {attachmentUrl && (
                <div className="mt-2 text-[11px] ui-text-dim">左键打开，右键另存</div>
              )}
            </div>
          );
        })}
      </div>
    );
  };

  const renderAssistantTextBlock = (content: string, isStreaming: boolean) => (
    <div className="chat-message-bubble chat-message-assistant-text ui-text">
      {replyRenderMode === "markdown" ? (
        <StreamingMarkdownContent
          content={content}
          isStreaming={isStreaming}
          enableSmartEmoji
        />
      ) : isStreaming ? (
        <div className="chat-markdown-body chat-markdown-body--streaming">
          {renderContent(content)}
        </div>
      ) : (
        <SmartReplyArticle content={content} />
      )}
    </div>
  );

  const renderAssistantHeader = (isSpinning: boolean, label: string = "WorkSurface") => (
    <div className="chat-assistant-header flex items-center gap-2 mb-2">
      <span
        className={`chat-assistant-avatar-shell h-6 w-6 flex-shrink-0 ${
          isSpinning ? "chat-assistant-avatar-shell--spinning" : ""
        }`}
      >
        <img
          src={logoSrc}
          alt={label}
          className="chat-assistant-avatar-image h-6 w-6 object-contain"
        />
      </span>
      <span className="text-sm font-medium ui-text">{label}</span>
    </div>
  );

  const dismissPermissionPrompt = (messageId: string, eventKeyPrefix?: string) => {
    setMessages(prev => prev.map(msg => {
      if (msg.id !== messageId) return msg;
      const nextEvents = (msg.statusEvents || []).filter(event => {
        if (event.confirmAction !== "switch_local_system_mode") return true;
        if (!eventKeyPrefix) return false;
        return !String(event.eventKey || "").startsWith(eventKeyPrefix);
      });
      return normalizeAssistantMessage({
        ...msg,
        statusEvents: nextEvents.length ? nextEvents : undefined,
      });
    }));
  };

  const confirmPermissionPrompt = async (messageId: string, block: AssistantConfirmBlock) => {
    const nextMode = normalizeLocalSystemMode(block.confirmMode);
    setLocalSystemMode(nextMode);
    if (currentSessionId) {
      setSessions(prev => prev.map(session => (
        session.id === currentSessionId ? { ...session, localSystemMode: nextMode } : session
      )));
      await saveSessionToBackend(currentSessionId, messagesRef.current, { localSystemMode: nextMode });
    }
    dismissPermissionPrompt(messageId, "local-system-upgrade");
    if (block.retryContent) {
      await sendMessage(block.retryContent, { localSystemModeOverride: nextMode });
    }
  };

  const allowPermissionPromptOnce = async (messageId: string, block: AssistantConfirmBlock) => {
    dismissPermissionPrompt(messageId, "local-system-upgrade");
    if (block.retryContent) {
      await sendMessage(block.retryContent, { localSystemModeOverride: normalizeLocalSystemMode(block.confirmMode) });
    }
  };

  const renderAssistantBlocks = (message: ChatMessage) => {
    const isStreamingMessage = message.id === activeStreamingAssistantId;
    const blocks = message.assistantBlocks?.length
      ? message.assistantBlocks
      : buildAssistantBlocks({
          messageId: message.id,
          content: message.content,
          reasoningContent: message.reasoningContent,
          statusEvents: message.statusEvents,
          streamStatus: message.streamStatus,
          attachments: message.attachments,
          webSources: message.webSources,
        });

    if (!blocks.length) return null;

    const renderedBlocks = blocks.map((block) => {
      if (block.type === "status") {
        return (
          <div
            key={block.id}
            className="mb-2 inline-flex max-w-full items-center overflow-x-auto rounded-full bg-white/5 px-3 py-1 text-xs ui-text-dim"
          >
            <span className="whitespace-nowrap">{block.content}</span>
          </div>
        );
      }

      if (block.type === "interlude") {
        const trimmedContent = (block.content || "").trim();
        const isSingleLineAiHint = /^AI 正在.+/.test(trimmedContent);
        if (isSingleLineAiHint) {
          const isResearchHint = /^AI 正在联网检索最新资料/.test(trimmedContent);
          return (
            <div
              key={block.id}
              className={`mb-2 inline-flex max-w-full items-center overflow-x-auto px-1 py-1 text-xs ui-text-dim ${
                isResearchHint ? "" : "rounded-full bg-white/5"
              }`}
            >
              <span className="whitespace-nowrap">{trimmedContent}</span>
            </div>
          );
        }
        const toneClass = block.tone === "error"
          ? "border-[color:var(--danger)]/30 bg-[color:var(--danger-soft)]"
          : block.tone === "success"
            ? "border-[color:var(--accent)]/25 bg-[color:var(--accent-soft)]"
            : "border-white/10 bg-white/5";
        return (
          <div key={block.id} className={`mb-2 rounded-xl border px-3 py-2 text-xs ${toneClass}`}>
            {block.label && (
              <div className="mb-1 font-medium ui-text">{block.label}</div>
            )}
            <div className="ui-text-dim whitespace-pre-wrap break-words">{block.content}</div>
          </div>
        );
      }

      if (block.type === "tool_group") {
        const items = block.items;
        const allDone = items.every((item) => item.state !== "running");
        const failCount = items.filter((item) => item.state === "error").length;
        const isSingle = items.length === 1;
        const expanded = expandedToolGroups[block.id] ?? !allDone;
        const summary = allDone
          ? failCount > 0
            ? `已调用 ${items.length} 个工具 · ${failCount} 个失败`
            : `已调用 ${items.length} 个工具`
          : `正在使用工具（${items.filter((item) => item.state === "running").length} 个进行中）`;

        const renderToolRow = (item: AssistantToolBlock) => (
          <div key={item.id} className="flex items-center gap-2 py-[3px] text-xs min-w-0">
            {item.state === "running" ? (
              <span className="h-1.5 w-1.5 flex-shrink-0 rounded-full bg-[color:var(--accent)] animate-pulse" />
            ) : item.state === "error" ? (
              <span className="flex-shrink-0 text-[color:var(--danger)]">✗</span>
            ) : (
              <span className="flex-shrink-0 text-[color:var(--accent)]">✓</span>
            )}
            <span className="flex-shrink-0 ui-text-dim">{item.title}</span>
            {item.content && (
              <span className="truncate ui-text-dim opacity-70" title={item.content}>{item.content}</span>
            )}
          </div>
        );

        if (isSingle) {
          return (
            <div key={block.id} className="mb-2 rounded-lg border border-white/8 bg-white/[0.03] px-3 py-1.5">
              {renderToolRow(items[0])}
            </div>
          );
        }
        return (
          <div key={block.id} className="mb-2 rounded-lg border border-white/8 bg-white/[0.03] px-3 py-1.5">
            <button
              type="button"
              onClick={() => setExpandedToolGroups((prev) => ({ ...prev, [block.id]: !expanded }))}
              className="flex w-full items-center gap-1.5 py-[3px] text-xs ui-text-dim hover:ui-text transition"
              aria-expanded={expanded}
            >
              {expanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              <span className={failCount > 0 && allDone ? "text-[color:var(--danger)]" : ""}>{summary}</span>
              {!allDone && <span className="h-1.5 w-1.5 rounded-full bg-[color:var(--accent)] animate-pulse" />}
            </button>
            {expanded && <div className="mt-0.5 border-t border-white/5 pt-0.5">{items.map(renderToolRow)}</div>}
          </div>
        );
      }

      if (block.type === "tool") {
        // 兼容历史消息中的独立工具块
        const stateClass = block.state === "error"
          ? "border-[color:var(--danger)]/30"
          : block.state === "done"
            ? "border-[color:var(--accent)]/25"
            : "border-white/10";
        const stateLabel = block.state === "error" ? "失败" : block.state === "done" ? "完成" : "进行中";
        return (
          <div
            key={block.id}
            className={`mb-2 rounded-xl border bg-black/15 px-3 py-2 ${stateClass}`}
          >
            <div className="flex items-center justify-between gap-3">
              <div className="text-sm font-medium ui-text">{block.title}</div>
              <div className="text-[11px] ui-text-dim">{stateLabel}</div>
            </div>
            {block.content && (
              <div className="mt-1 text-xs ui-text-dim whitespace-pre-wrap break-words">{block.content}</div>
            )}
          </div>
        );
      }

      if (block.type === "confirm") {
        return (
          <div key={block.id} className="mb-2 rounded-xl border border-emerald-400/20 bg-emerald-500/10 px-3 py-3">
            <div className="text-sm font-medium text-emerald-100">{block.title}</div>
            <div className="mt-1 text-xs whitespace-pre-wrap break-words text-emerald-50/85">{block.content}</div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {block.confirmOnceLabel && (
                <button
                  type="button"
                  onClick={() => { void allowPermissionPromptOnce(message.id, block); }}
                  className="inline-flex items-center rounded-full border border-emerald-300/30 bg-emerald-400/15 px-3 py-1.5 text-xs text-emerald-100 transition hover:bg-emerald-400/20"
                >
                  {block.confirmOnceLabel}
                </button>
              )}
              <button
                type="button"
                onClick={() => { void confirmPermissionPrompt(message.id, block); }}
                className="inline-flex items-center rounded-full border border-emerald-300/20 bg-emerald-500/8 px-3 py-1.5 text-xs text-emerald-100 transition hover:bg-emerald-500/14"
              >
                {block.confirmLabel}
              </button>
              {block.dismissLabel && (
                <button
                  type="button"
                  onClick={() => dismissPermissionPrompt(message.id, "local-system-upgrade")}
                  className="inline-flex items-center rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-xs ui-text-dim transition hover:bg-white/10"
                >
                  {block.dismissLabel}
                </button>
              )}
            </div>
          </div>
        );
      }

      if (block.type === "thinking") {
        return (
          <div key={block.id} className="mb-2">
            <button
              type="button"
              onClick={() => setExpandedReasoningMessageIds((prev) => ({ ...prev, [message.id]: !prev[message.id] }))}
              className="inline-flex items-center gap-1 text-xs ui-text-dim hover:ui-text transition"
              aria-expanded={!!expandedReasoningMessageIds[message.id]}
            >
              {expandedReasoningMessageIds[message.id] ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
              <span>思考完成</span>
            </button>
            {expandedReasoningMessageIds[message.id] && (
              <div className="mt-2 pl-3 border-l border-[color:var(--border)] text-sm italic ui-text-dim whitespace-pre-wrap break-words leading-relaxed">
                {block.content}
              </div>
            )}
          </div>
        );
      }

      if (block.type === "sources") {
        if (isStreamingMessage) {
          return null;
        }
        return (
          <div key={block.id}>
            {renderWebSources(block.sources, message.id)}
          </div>
        );
      }

      if (block.type === "files") {
        return (
          <div key={block.id}>
            {renderAssistantAttachmentCards(block.attachments)}
          </div>
        );
      }

      if (block.type === "text") {
        return renderAssistantTextBlock(block.content, message.id === activeStreamingAssistantId);
      }

      return null;
    });
    return renderedBlocks;
  };

  const renderAssistantArticle = (content: string) => {
    const normalized = (content || "").trim();
    if (!normalized) return null;

    const blocks = normalized
      .split(/\n{2,}/)
      .map((block) => block.trim())
      .filter(Boolean);

    const dateRegex = /^\d{4}年\d{1,2}月\d{1,2}日$/;
    const sectionRegex = /^(导语|前言|引言|摘要|总结|结语|附录|后记|参数规模再破纪录|架构创新|性能表现|行业影响|核心观点|背景分析|趋势判断)$/;
    const orderedSectionRegex = /^(?:[一二三四五六七八九十]+、|[0-9]+[\.、])/;
    const listItemRegex = /^[-•*]\s+/;
    const dividerRegex = /^(?:---+|——+|___+)$/;
    const calloutTitleRegex = /^(?:[A-Z]{1,3}同日焦点|同日焦点|延伸阅读|相关快讯|补充信息|特别提示|重点提示|快讯|焦点)[:：]/;
    const sourceCardRegex = /^(?:来源|信源|出处|发布机构|发布时间|栏目|标签|作者)[:：]/;
    const newsMetaRegex = /(?:来源|信源|作者|栏目|发布|报道|快讯|日讯|消息|编辑|原创|转载|[·|｜]|\d{4}[年\/\-]\d{1,2})/;
    const isArticleLabel = (text: string) =>
      text.length >= 4 &&
      text.length <= 18 &&
      !dateRegex.test(text) &&
      !orderedSectionRegex.test(text) &&
      !/[。！？]/.test(text) &&
      !/[：:]/.test(text);
    const isArticleTitle = (text: string) =>
      text.length >= 8 &&
      text.length <= 42 &&
      !dateRegex.test(text) &&
      !orderedSectionRegex.test(text) &&
      !/[。！？]/.test(text);
    const splitTableRow = (line: string) => {
      const trimmedLine = line.trim().replace(/^\|/, "").replace(/\|$/, "");
      if (!trimmedLine) return null;
      let cells = trimmedLine.includes("|")
        ? trimmedLine.split("|")
        : /\t/.test(trimmedLine)
          ? trimmedLine.split("\t")
          : trimmedLine.split(/\s{2,}/);
      cells = cells.map((cell) => cell.trim()).filter(Boolean);
      return cells.length >= 2 ? cells : null;
    };
    const isTableSeparatorRow = (cells: string[]) => cells.every((cell) => /^:?-{3,}:?$/.test(cell));
    const splitKeyValueLine = (line: string) => {
      const matched = line.match(/^([^\s:：]{1,20})[:：]\s*(.+)$/);
      if (!matched) return null;
      return {
        label: matched[1].trim(),
        value: matched[2].trim(),
      };
    };
    const parseOrderedSections = (lines: string[]) => {
      const sections: Array<{ title: string; body: string }> = [];
      let currentSection: { title: string; bodyLines: string[] } | null = null;

      for (const rawLine of lines) {
        const line = rawLine.trim();
        if (!line) continue;
        if (orderedSectionRegex.test(line)) {
          if (currentSection) {
            sections.push({
              title: currentSection.title,
              body: currentSection.bodyLines.join(" ").trim(),
            });
          }
          currentSection = {
            title: line,
            bodyLines: [],
          };
          continue;
        }
        if (currentSection) {
          currentSection.bodyLines.push(line);
        } else {
          return [];
        }
      }

      if (currentSection) {
        sections.push({
          title: currentSection.title,
          body: currentSection.bodyLines.join(" ").trim(),
        });
      }

      return sections.filter((section) => section.title && section.body);
    };
    const emojiHeadingRegex = /^\p{Extended_Pictographic}/u;
    const isEmojiSectionTitle = (text: string) => {
      const value = text.trim();
      return (
        !!value &&
        value.length <= 32 &&
        emojiHeadingRegex.test(value) &&
        !/[。！？]$/.test(value)
      );
    };
    const isCompactSectionHeading = (text: string) => {
      const value = text.trim();
      if (!value || value.length > 28) return false;
      if (dateRegex.test(value)) return false;
      if (orderedSectionRegex.test(value)) return false;
      if (listItemRegex.test(value)) return false;
      if (splitTableRow(value)) return false;
      if (/[。！？]$/.test(value)) return false;
      return true;
    };
    const renderTableBlock = (tableLines: string[], keyPrefix: string) => {
      const normalizedRows = tableLines.map(splitTableRow).filter(Boolean) as string[][];
      if (normalizedRows.length < 2) return null;
      const hasSeparator = normalizedRows.length > 1 && isTableSeparatorRow(normalizedRows[1]);
      const headerRow = normalizedRows[0];
      const bodyRows = hasSeparator ? normalizedRows.slice(2) : normalizedRows.slice(1);
      return (
        <div key={`${keyPrefix}-table`} className="chat-assistant-article-table-wrap">
          <table className="chat-assistant-article-table">
            <thead>
              <tr>
                {headerRow.map((cell, cellIndex) => (
                  <th key={`${keyPrefix}-head-${cellIndex}`}>
                    {renderInlineContent(cell, `${keyPrefix}-head-${cellIndex}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {bodyRows.map((row, rowIndex) => (
                <tr key={`${keyPrefix}-row-${rowIndex}`}>
                  {row.map((cell, cellIndex) => (
                    <td key={`${keyPrefix}-cell-${rowIndex}-${cellIndex}`}>
                      {renderInlineContent(cell, `${keyPrefix}-cell-${rowIndex}-${cellIndex}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    };
    const renderStructuredLines = (lines: string[], keyPrefix: string) => {
      const nodes: JSX.Element[] = [];
      let index = 0;

      while (index < lines.length) {
        const current = lines[index]?.trim();
        if (!current) {
          index += 1;
          continue;
        }

        if (dividerRegex.test(current)) {
          nodes.push(
            <div key={`${keyPrefix}-divider-${index}`} className="chat-assistant-article-divider" />,
          );
          index += 1;
          continue;
        }

        const tableCandidate = splitTableRow(current);
        if (tableCandidate) {
          const tableLines: string[] = [];
          let cursor = index;
          while (cursor < lines.length && splitTableRow(lines[cursor]?.trim() || "")) {
            tableLines.push(lines[cursor].trim());
            cursor += 1;
          }
          const tableNode = renderTableBlock(tableLines, `${keyPrefix}-${index}`);
          if (tableNode) {
            nodes.push(tableNode);
            index = cursor;
            continue;
          }
        }

        if (listItemRegex.test(current)) {
          const listLines: string[] = [];
          let cursor = index;
          while (cursor < lines.length && listItemRegex.test(lines[cursor]?.trim() || "")) {
            listLines.push(lines[cursor].trim());
            cursor += 1;
          }
          nodes.push(
            <ul key={`${keyPrefix}-list-${index}`} className="chat-assistant-article-list">
              {listLines.map((line, lineIndex) => (
                <li key={`${keyPrefix}-list-item-${index}-${lineIndex}`}>
                  {renderInlineContent(line.replace(listItemRegex, ""), `${keyPrefix}-list-item-${index}-${lineIndex}`)}
                </li>
              ))}
            </ul>,
          );
          index = cursor;
          continue;
        }

        const kvLine = splitKeyValueLine(current);
        if (kvLine && kvLine.label.length <= 14) {
          nodes.push(
            <p key={`${keyPrefix}-label-${index}`} className="chat-assistant-article-paragraph chat-assistant-article-paragraph--label">
              <span className="chat-assistant-article-inline-label">
                {renderInlineContent(`${kvLine.label}：`, `${keyPrefix}-label-key-${index}`)}
              </span>
              <span>
                {renderInlineContent(kvLine.value, `${keyPrefix}-label-value-${index}`)}
              </span>
            </p>,
          );
          index += 1;
          continue;
        }

        if (/👉|☝|👇|=>/.test(current)) {
          nodes.push(
            <p key={`${keyPrefix}-note-${index}`} className="chat-assistant-article-note-line">
              {renderInlineContent(current, `${keyPrefix}-note-${index}`)}
            </p>,
          );
          index += 1;
          continue;
        }

        nodes.push(
          <p key={`${keyPrefix}-paragraph-${index}`} className="chat-assistant-article-paragraph">
            {renderInlineContent(current, `${keyPrefix}-paragraph-${index}`)}
          </p>,
        );
        index += 1;
      }

      return nodes;
    };

    let eyebrow = "";
    let titleCandidate = "";
    let contentStartIndex = 0;

    const firstBlock = blocks[0] || "";
    const secondBlock = blocks[1] || "";

    if (blocks.length >= 4 && isArticleLabel(firstBlock) && isArticleTitle(secondBlock)) {
      eyebrow = firstBlock;
      titleCandidate = secondBlock;
      contentStartIndex = 2;
    } else if (blocks.length >= 3 && isArticleTitle(firstBlock)) {
      titleCandidate = firstBlock;
      contentStartIndex = 1;
    }

    let contentBlocks = blocks.slice(contentStartIndex);
    const leadingDate = contentBlocks[0] && dateRegex.test(contentBlocks[0]) ? contentBlocks[0] : "";
    if (leadingDate) {
      contentBlocks = contentBlocks.slice(1);
    }
    const hasTitle = Boolean(titleCandidate);

    return (
      <div className="chat-assistant-article">
        {hasTitle && (
          <div className="chat-assistant-article-head">
            {eyebrow && (
              <div className="chat-assistant-article-eyebrow">
                <span>{renderInlineContent(eyebrow, "assistant-eyebrow")}</span>
              </div>
            )}
            <div className="chat-assistant-article-title">{renderInlineContent(titleCandidate, "assistant-title")}</div>
          </div>
        )}
        {leadingDate && <div className="chat-assistant-article-date">{leadingDate}</div>}
        <div className="chat-assistant-article-body">
          {contentBlocks.map((block, blockIndex) => {
            if (dividerRegex.test(block)) {
              return <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-divider" />;
            }

            if (block.startsWith("```") && block.endsWith("```")) {
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-code">
                  {renderInlineContent(block, `assistant-code-${blockIndex}`)}
                </div>
              );
            }

            const lines = block.split("\n").map((line) => line.trim()).filter(Boolean);
            const sectionHeading =
              lines.length >= 2 && (
                isEmojiSectionTitle(lines[0]) ||
                sectionRegex.test(lines[0]) ||
                isCompactSectionHeading(lines[0])
              )
                ? lines[0]
                : "";
            if (sectionHeading) {
              return (
                <section key={`assistant-block-${blockIndex}`} className="chat-assistant-article-section-group">
                  <h3
                    className={`chat-assistant-article-section ${
                      isEmojiSectionTitle(sectionHeading) ? "chat-assistant-article-section--emoji" : ""
                    }`}
                  >
                    {renderInlineContent(sectionHeading, `assistant-section-heading-${blockIndex}`)}
                  </h3>
                  <div className="chat-assistant-article-section-body">
                    {renderStructuredLines(lines.slice(1), `assistant-section-body-${blockIndex}`)}
                  </div>
                </section>
              );
            }
            const orderedSections = parseOrderedSections(lines);
            const isOrderedSectionBlock = orderedSections.length >= 2;
            if (isOrderedSectionBlock) {
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-outline">
                  {orderedSections.map((section, sectionIndex) => (
                    <section key={`assistant-outline-${blockIndex}-${sectionIndex}`} className="chat-assistant-article-outline-item">
                      <h4 className="chat-assistant-article-outline-title">
                        {renderInlineContent(section.title, `assistant-outline-title-${blockIndex}-${sectionIndex}`)}
                      </h4>
                      <p className="chat-assistant-article-outline-body">
                        {renderInlineContent(section.body, `assistant-outline-body-${blockIndex}-${sectionIndex}`)}
                      </p>
                    </section>
                  ))}
                </div>
              );
            }

            const singleOrderedSection =
              lines.length >= 2 && orderedSectionRegex.test(lines[0])
                ? {
                    title: lines[0],
                    body: lines.slice(1).join(" ").trim(),
                  }
                : null;
            if (singleOrderedSection?.body) {
              return (
                <section key={`assistant-block-${blockIndex}`} className="chat-assistant-article-outline-item">
                  <h4 className="chat-assistant-article-outline-title">
                    {renderInlineContent(singleOrderedSection.title, `assistant-outline-title-${blockIndex}`)}
                  </h4>
                  <p className="chat-assistant-article-outline-body">
                    {renderInlineContent(singleOrderedSection.body, `assistant-outline-body-${blockIndex}`)}
                  </p>
                </section>
              );
            }

            const newsTitleIndex =
              lines.length >= 2 && lines.length <= 4
                ? (newsMetaRegex.test(lines[0]) && isArticleTitle(lines[1])
                    ? 1
                    : (isArticleTitle(lines[0]) && newsMetaRegex.test(lines[1]) ? 0 : -1))
                : -1;
            const isNewsCardBlock = newsTitleIndex !== -1;
            if (isNewsCardBlock) {
              const newsTitle = lines[newsTitleIndex];
              const metaLine = lines[newsTitleIndex === 0 ? 1 : 0];
              const summaryLines = lines.filter((_, lineIndex) => lineIndex !== newsTitleIndex && lineIndex !== (newsTitleIndex === 0 ? 1 : 0));
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-news-card">
                  <div className="chat-assistant-article-news-meta">
                    {renderInlineContent(metaLine, `assistant-news-meta-${blockIndex}`)}
                  </div>
                  <div className="chat-assistant-article-news-title">
                    {renderInlineContent(newsTitle, `assistant-news-title-${blockIndex}`)}
                  </div>
                  {summaryLines.length > 0 && (
                    <div className="chat-assistant-article-news-summary">
                      {summaryLines.map((line, lineIndex) => (
                        <p key={`assistant-news-summary-${blockIndex}-${lineIndex}`}>
                          {renderInlineContent(line, `assistant-news-summary-${blockIndex}-${lineIndex}`)}
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              );
            }

            const kvLines = lines.map(splitKeyValueLine);
            const isSourceCardBlock =
              lines.length >= 2 &&
              kvLines.every(Boolean) &&
              kvLines.some((item) => item && sourceCardRegex.test(`${item.label}:`));
            if (isSourceCardBlock) {
              const items = kvLines as Array<{ label: string; value: string }>;
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-source-card">
                  {items.map((item, itemIndex) => (
                    <div key={`assistant-source-${blockIndex}-${itemIndex}`} className="chat-assistant-article-source-item">
                      <span className="chat-assistant-article-source-label">{item.label}</span>
                      <span className="chat-assistant-article-source-value">
                        {renderInlineContent(item.value, `assistant-source-${blockIndex}-${itemIndex}`)}
                      </span>
                    </div>
                  ))}
                </div>
              );
            }

            const tableRows = lines.map(splitTableRow);
            const isTableBlock =
              tableRows.length >= 2 &&
              tableRows.every((row) => row && row.length === tableRows[0]?.length);
            if (isTableBlock) {
              const normalizedRows = tableRows as string[][];
              const hasSeparator = normalizedRows.length > 1 && isTableSeparatorRow(normalizedRows[1]);
              const headerRow = normalizedRows[0];
              const bodyRows = hasSeparator ? normalizedRows.slice(2) : normalizedRows.slice(1);
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-table-wrap">
                  <table className="chat-assistant-article-table">
                    <thead>
                      <tr>
                        {headerRow.map((cell, cellIndex) => (
                          <th key={`assistant-table-head-${blockIndex}-${cellIndex}`}>
                            {renderInlineContent(cell, `assistant-table-head-${blockIndex}-${cellIndex}`)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {bodyRows.map((row, rowIndex) => (
                        <tr key={`assistant-table-row-${blockIndex}-${rowIndex}`}>
                          {row.map((cell, cellIndex) => (
                            <td key={`assistant-table-cell-${blockIndex}-${rowIndex}-${cellIndex}`}>
                              {renderInlineContent(cell, `assistant-table-cell-${blockIndex}-${rowIndex}-${cellIndex}`)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              );
            }

            const isListBlock = lines.length > 1 && lines.every((line) => listItemRegex.test(line));
            if (isListBlock) {
              return (
                <ul key={`assistant-block-${blockIndex}`} className="chat-assistant-article-list">
                  {lines.map((line, lineIndex) => (
                    <li key={`assistant-list-${blockIndex}-${lineIndex}`}>
                      {renderInlineContent(line.replace(listItemRegex, ""), `assistant-list-${blockIndex}-${lineIndex}`)}
                    </li>
                  ))}
                </ul>
              );
            }

            const isSummaryListBlock =
              lines.length >= 2 &&
              kvLines.every(Boolean) &&
              kvLines.every((item) => (item?.label || "").length <= 18);
            if (isSummaryListBlock) {
              const items = kvLines as Array<{ label: string; value: string }>;
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-summary-list">
                  {items.map((item, itemIndex) => (
                    <div key={`assistant-summary-${blockIndex}-${itemIndex}`} className="chat-assistant-article-summary-item">
                      <span className="chat-assistant-article-summary-bullet" aria-hidden="true" />
                      <div className="chat-assistant-article-summary-content">
                        <span className="chat-assistant-article-summary-label">{item.label}</span>
                        <span className="chat-assistant-article-summary-value">
                          {renderInlineContent(item.value, `assistant-summary-${blockIndex}-${itemIndex}`)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              );
            }

            const isCalloutBlock =
              lines.length >= 1 &&
              (calloutTitleRegex.test(lines[0]) ||
                (lines[0].length <= 42 && /焦点[:：]/.test(lines[0])));
            if (isCalloutBlock) {
              const [firstLine, ...restLines] = lines;
              const [calloutTitle, inlineCalloutBody] = firstLine.split(/[:：]/, 2);
              const calloutBodyLines = [inlineCalloutBody, ...restLines].filter(Boolean);
              return (
                <div key={`assistant-block-${blockIndex}`} className="chat-assistant-article-callout">
                  <div className="chat-assistant-article-callout-title">
                    {renderInlineContent(calloutTitle, `assistant-callout-title-${blockIndex}`)}
                  </div>
                  {calloutBodyLines.length > 0 && (
                    <div className="chat-assistant-article-callout-body">
                      {calloutBodyLines.map((line, lineIndex) => (
                        <p key={`assistant-callout-line-${blockIndex}-${lineIndex}`}>
                          {renderInlineContent(line, `assistant-callout-line-${blockIndex}-${lineIndex}`)}
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              );
            }

            const isSectionTitle =
              lines.length === 1 &&
              (sectionRegex.test(block) ||
                orderedSectionRegex.test(block) ||
                (block.length <= 22 &&
                  blockIndex > 0 &&
                  !/[。！？：:]/.test(block)));

            if (isSectionTitle) {
              return (
                <h3 key={`assistant-block-${blockIndex}`} className="chat-assistant-article-section">
                  {renderInlineContent(block, `assistant-section-${blockIndex}`)}
                </h3>
              );
            }

            return (
              <p
                key={`assistant-block-${blockIndex}`}
                className={`chat-assistant-article-paragraph ${
                  blockIndex === 0 ? "chat-assistant-article-paragraph--lead" : ""
                }`}
              >
                {renderInlineContent(block, `assistant-paragraph-${blockIndex}`)}
              </p>
            );
          })}
        </div>
      </div>
    );
  };

  return (
    <div
      className="chat-panel-root h-full min-h-0 flex relative overflow-hidden"
      onDragEnter={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!isFileDragEvent(e)) return;
        dragCounterRef.current += 1;
        if (!isDragOver) setIsDragOver(true);
      }}
      onDragOver={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!isFileDragEvent(e)) return;
        try {
          e.dataTransfer.dropEffect = 'copy';
        } catch {}
        if (!isDragOver) setIsDragOver(true);
      }}
      onDragLeave={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!isFileDragEvent(e)) return;
        dragCounterRef.current -= 1;
        if (dragCounterRef.current <= 0) {
          dragCounterRef.current = 0;
          if (isDragOver) setIsDragOver(false);
        }
      }}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        dragCounterRef.current = 0;
        if (isDragOver) setIsDragOver(false);
        if (e.dataTransfer?.files && e.dataTransfer.files.length > 0) {
          uploadFiles(e.dataTransfer.files);
        }
      }}
    >
      {isDragOver && (
        <div className="chat-drop-overlay absolute inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center pointer-events-none">
          <div className="chat-drop-hint text-sm ui-text px-4 py-3 rounded-lg border ui-panel-strong">
            松开鼠标即可上传文件
          </div>
        </div>
      )}
      {/* 左侧会话历史列表 */}
      <div
        className={`chat-history-panel border-r border-white/10 flex flex-col bg-black/20 overflow-hidden transition-[width,opacity] duration-300 ease-in-out ${
          collapsed ? 'w-0 opacity-0 border-r-0' : 'w-64 opacity-100'
        }`}
      >
        {/* 会话列表标题 */}
        <div className="chat-history-header min-h-[52px] flex items-center justify-between px-3 py-2 border-b border-white/10">
          <span className="font-semibold ui-text text-sm">对话历史</span>
          <button
            onClick={createNewChat}
            className="chat-history-icon-btn p-1.5 hover:bg-white/10 rounded-lg transition"
            title="新建对话"
          >
            <Plus size={16} className="chat-history-plus ui-accent-text" />
          </button>
        </div>

        {/* 会话列表 */}
        <div className="chat-history-list flex-1 overflow-y-auto py-2">
          {sessions.length === 0 ? (
            <div className="chat-empty-state px-3 py-8 text-center ui-text-dim text-sm">
              暂无对话历史
            </div>
          ) : (
            sessions.map(session => (
              <div
                key={session.id}
                onClick={() => viewSession(session.id)}
                className={`chat-history-item group px-3 py-2 cursor-pointer transition hover:bg-white/5 ${
                  displaySessionId === session.id ? 'chat-history-item--active bg-[color:var(--panel-hover)] border-l-2 border-[color:var(--accent)]' : ''
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex-1 min-w-0">
                    <div className="chat-history-title text-sm ui-text truncate font-medium">
                      {session.title}
                    </div>
                    <div className="chat-history-meta text-xs ui-text-dim mt-0.5">
                      {new Date(session.timestamp).toLocaleDateString()} · {session.messageCount} 条消息
                    </div>
                  </div>
                  <button
                    onClick={(e) => deleteSession(session.id, e)}
                    className="chat-history-delete-btn opacity-0 group-hover:opacity-100 p-1 hover:bg-[color:var(--danger-soft)] rounded transition flex-shrink-0"
                    title="删除会话"
                  >
                    <Trash2 size={12} className="text-[color:var(--text-dim)] hover:text-[color:var(--danger)]" />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {/* 右侧主对话区域 */}
      <div className="flex-1 min-w-0 min-h-0 flex flex-col">
      <div className="chat-notice-bar min-h-[52px] px-4 py-2 border-b border-white/10 bg-black/20 flex flex-col justify-center">
        <div className="text-xs ui-text text-center">
          AI对话支持视觉、音频、视频文件识别，但只能识别，无法生成。受OCR技术限制，PDF类型的文件识别可能不完美。
        </div>
        <div className="text-xs ui-text text-center">
          如果要求AI操作电脑内的文件，可能会有文件被删除的风险！
        </div>
      </div>
      {/* 消息列表 */}
      <div
        ref={messageListRef}
        onScroll={handleMessageListScroll}
        className="chat-message-list flex-1 min-h-0 overflow-y-auto px-4 py-3"
      >
        {displayMessages.length === 0 && (
          <div className="chat-empty-state chat-empty-state--messages flex flex-col items-center justify-center h-full ui-text-dim">
            <img src={logoSrc} alt="WorkSurface" className="chat-empty-state-icon mb-4 h-12 w-12 rounded-full object-cover opacity-80" />
            <p className="chat-empty-state-title text-lg font-medium mb-2">开始对话</p>
            <p className="chat-empty-state-desc text-sm">输入消息与 AI 进行智能对话</p>
          </div>
        )}

        {displayMessages.map((msg) => (
          <div
            key={msg.id}
            className={`chat-message-row ${msg.role === 'user' ? 'chat-message-row--user justify-end' : 'chat-message-row--assistant'} flex gap-3`}
          >
            {msg.role === 'assistant' ? (
              <div className="chat-message-content flex-1 min-w-0">
                {renderAssistantHeader(msg.id === activeStreamingAssistantId)}
                <div className="chat-message-content chat-message-content--assistant">
                  {renderAssistantBlocks(msg)}
                  <div className="chat-message-footer chat-message-footer--assistant mt-1 flex items-center gap-2 justify-start">
                    {renderAssistantMessageMeta(msg)}
                    <div className="chat-message-actions flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => handleRegenerateMessage(msg.id)}
                        className="chat-message-action-btn"
                        title="重新生成"
                        aria-label="重新生成"
                        disabled={loading || isViewingHistorySession}
                      >
                        <RotateCcw size={13} />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleCopyMessage(msg)}
                        className="chat-message-action-btn"
                        title="复制文本"
                        aria-label="复制文本"
                      >
                        {copiedMessageId === msg.id ? <Check size={13} /> : <Copy size={13} />}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          void exportAssistantMessageToWord(msg).catch((error) => {
                            console.error("导出 Word 失败:", error);
                          });
                        }}
                        className="chat-message-action-btn"
                        title="导出为 Word"
                        aria-label="导出为 Word"
                      >
                        <FileOutput size={13} />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ) : (
              <>
                <div className="chat-message-content max-w-[85%] min-w-0 order-first text-right">
                  {msg.attachments && msg.attachments.length > 0 && (
                    <div className="mb-2 flex flex-col gap-2 items-end">
                      {msg.attachments.map(att => {
                        const isImage = (att.kind === 'image') || (att.mime_type || '').startsWith('image/');
                        const attachmentUrl = getAttachmentUrl(att);
                        const canOpenOriginal = !!String(att.original_path || "").trim();
                        if (isImage && attachmentUrl) {
                          const previewSrc = attachmentUrl;
                          return (
                            <div
                              key={att.attachment_id}
                              className="chat-image-card rounded-xl overflow-hidden border border-white/10 bg-black/20 w-[180px] max-w-[180px] cursor-zoom-in"
                              onDoubleClick={() => setPreviewImage({ src: previewSrc, name: att.filename })}
                              title="双击查看原图"
                            >
                              <img
                                src={previewSrc}
                                alt={att.filename}
                                className="block w-full h-[120px] object-cover"
                              />
                            </div>
                          );
                        }
                        return (
                          <div
                            key={att.attachment_id}
                            className={`chat-attachment-card px-3 py-2 rounded-xl border border-white/10 bg-white/10 backdrop-blur-sm max-w-[320px] min-w-[220px] ${
                              (attachmentUrl || canOpenOriginal) ? 'cursor-pointer hover:bg-white/15 transition' : ''
                            }`}
                            onDoubleClick={() => (attachmentUrl || canOpenOriginal) && openAttachment(att)}
                            onContextMenu={(e) => {
                              e.preventDefault();
                              e.stopPropagation();
                              saveAttachmentAs(att);
                            }}
                            title={canOpenOriginal ? '双击直接打开原始文件' : attachmentUrl ? '双击直接打开文件' : undefined}
                          >
                            {(attachmentUrl || canOpenOriginal) ? (
                              <button
                                type="button"
                                onClick={() => openAttachment(att)}
                                className="chat-attachment-link text-xs ui-accent-text underline underline-offset-2 truncate text-left max-w-full hover:opacity-80"
                                title={att.filename}
                              >
                                {att.filename}
                              </button>
                            ) : (
                              <div className="text-xs ui-text truncate">{att.filename}</div>
                            )}
                            {canOpenOriginal && (
                              <div className="mt-2 text-[11px] ui-text-dim">左键打开，右键另存</div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                  <div className="chat-message-bubble chat-message-bubble--user inline-block bg-[image:var(--primary-gradient)] text-white rounded-2xl px-4 py-2">
                    {editingMessageId === msg.id ? (
                      <textarea
                        ref={editingTextareaRef}
                        value={editingMessageText}
                        onChange={(e) => setEditingMessageText(e.target.value)}
                        onKeyDown={(e) => {
                          if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                            e.preventDefault();
                            saveEditedMessage();
                          } else if (e.key === "Escape") {
                            e.preventDefault();
                            cancelEditingMessage();
                          }
                        }}
                        className="chat-message-inline-editor w-full min-h-[88px] bg-transparent text-sm leading-relaxed text-white resize-y outline-none"
                      />
                    ) : (
                      <div className="text-sm leading-relaxed whitespace-pre-wrap break-words">
                        {renderContent(msg.content)}
                      </div>
                    )}
                  </div>
                  <div className="chat-message-footer mt-1 flex items-center gap-2 justify-end">
                    <span className="chat-message-time block text-xs ui-text-dim">
                      {formatTime(msg.timestamp)}
                    </span>
                    {editingMessageId === msg.id ? (
                      <div className="chat-message-actions flex items-center gap-1">
                        <button
                          type="button"
                          onClick={cancelEditingMessage}
                          className="chat-message-action-btn"
                          title="取消编辑"
                          aria-label="取消编辑"
                        >
                          <X size={13} />
                        </button>
                        <button
                          type="button"
                          onClick={saveEditedMessage}
                          className="chat-message-action-btn"
                          title="保存编辑"
                          aria-label="保存编辑"
                          disabled={!editingMessageText.trim()}
                        >
                          <Check size={13} />
                        </button>
                      </div>
                    ) : (
                      <div className="chat-message-actions flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => handleRegenerateMessage(msg.id)}
                          className="chat-message-action-btn"
                          title="重新生成"
                          aria-label="重新生成"
                          disabled={loading || isViewingHistorySession}
                        >
                          <RotateCcw size={13} />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCopyMessage(msg)}
                          className="chat-message-action-btn"
                          title="复制文本"
                          aria-label="复制文本"
                        >
                          {copiedMessageId === msg.id ? <Check size={13} /> : <Copy size={13} />}
                        </button>
                        <button
                          type="button"
                          onClick={() => startEditMessage(msg)}
                          className="chat-message-action-btn"
                          title="编辑文本"
                          aria-label="编辑文本"
                          disabled={loading || isViewingHistorySession}
                        >
                          <Pencil size={13} />
                        </button>
                      </div>
                    )}
                  </div>
                </div>
                <div className="chat-avatar chat-avatar--user w-8 h-8 rounded-full bg-[color:var(--accent-2-soft)] flex items-center justify-center flex-shrink-0">
                  <User size={16} className="chat-avatar-icon chat-avatar-icon--user ui-info-text" />
                </div>
              </>
            )}
          </div>
        ))}

        {/* 加载指示器（仅在查看活跃会话时显示） */}
        {loading && !viewingSessionId && !hasStreamingAssistantContent && (
          <div className="chat-loading-row chat-message-row chat-message-row--assistant">
            <div className="chat-message-content flex-1 min-w-0">
              <div className="chat-message-content chat-message-content--assistant">
                <div className="inline-flex max-w-full items-center gap-2 overflow-x-auto px-1 py-1 text-xs ui-text-dim">
                  <span className="whitespace-nowrap">AI 正在整理回复...</span>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* 滚动锚点 */}
        <div ref={messagesEndRef} />
      </div>

      {/* 输入区域 */}
      <div className="chat-input-bar px-4 py-3 border-t border-white/10 bg-black/20">
        {pendingAttachments.length > 0 && (
          <div className="chat-pending-list mb-2 flex flex-wrap gap-2">
            {pendingAttachments.map(att => (
              <div
                key={att.attachment_id}
                className="chat-pending-attachment flex items-center gap-2 px-2 py-1 rounded-lg bg-white/10 border border-white/10 max-w-full"
              >
                <span className="text-xs ui-text truncate max-w-[220px]">{att.filename}</span>
                <button
                  onClick={() => removeAttachment(att.attachment_id)}
                  className="chat-pending-remove-btn p-0.5 hover:bg-white/10 rounded"
                  title="移除"
                >
                  <X size={12} className="text-[color:var(--text-dim)]" />
                </button>
              </div>
            ))}
          </div>
        )}
        <div className="flex gap-2 items-end">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            accept="image/*,audio/*,video/*,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.pdf,.txt"
            onChange={(e) => {
              const files = e.target.files;
              if (files && files.length > 0) {
                uploadFiles(files);
              }
              e.target.value = "";
            }}
          />
          <button
            type="button"
            onClick={() => setLocalSystemMode((prev) => (prev === "operate" ? "auto" : "operate"))}
            className={`chat-local-mode-btn w-12 h-12 rounded-xl flex items-center justify-center transition ${
              localSystemMode === "operate"
                ? "border border-emerald-400/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/20"
                : "border border-white/10 bg-white/5 ui-text-muted hover:bg-white/10"
            }`}
            title={localSystemMode === "operate" ? "当前为操作模式：允许更广的本机操作" : "当前为自动模式：仅允许低风险本机操作"}
            aria-label={localSystemMode === "operate" ? "本机操作：操作模式" : "本机操作：自动模式"}
          >
            {localSystemMode === "operate" ? <ShieldCheck size={18} /> : <Shield size={18} />}
          </button>
          <button
            onClick={() => fileInputRef.current?.click()}
            className="chat-upload-btn w-12 h-12 rounded-xl flex items-center justify-center hover:bg-white/10 transition"
            title="上传文件"
            disabled={loading}
          >
            <Paperclip size={20} className="ui-text-muted" />
          </button>
          <textarea
            ref={inputRef}
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={handleInputPaste}
            placeholder="输入消息...（Enter 发送，Shift+Enter 换行）"
            className="chat-input ui-input flex-1 px-4 py-3 rounded-xl text-sm resize-none transition min-h-[48px] max-h-[120px]"
            rows={1}
          />
          <button
            onClick={() => {
              if (loading) {
                stopResponse(); // 停止 AI 响应
              } else {
                sendMessage(inputValue); // 发送消息
              }
            }}
            disabled={!inputValue.trim() && pendingAttachments.length === 0 && !loading}
            className={`chat-send-btn w-12 h-12 rounded-xl flex items-center justify-center transition ${
              (!inputValue.trim() && pendingAttachments.length === 0 && !loading)
                ? 'chat-send-btn--disabled ui-btn-muted cursor-not-allowed'
                : loading
                  ? 'chat-send-btn--loading ui-btn-danger shadow-lg animate-pulse'
                  : 'chat-send-btn--enabled ui-btn-primary shadow-lg'
            }`}
            title={loading ? "停止生成" : "发送消息"}
          >
            {loading ? (
              <Square size={20} fill="currentColor" />
            ) : (
              <Send size={20} />
            )}
          </button>
        </div>
      </div>
    </div>
    {previewImage && (
      <div
        className="chat-preview-overlay fixed inset-0 z-[100] bg-black/80 backdrop-blur-sm flex items-center justify-center p-6"
        onClick={() => setPreviewImage(null)}
      >
        <div
          className="chat-preview-content relative max-w-[90vw] max-h-[90vh]"
          onClick={(e) => e.stopPropagation()}
        >
          <button
            onClick={() => setPreviewImage(null)}
            className="chat-preview-close absolute -top-3 -right-3 w-8 h-8 rounded-full bg-black/70 border border-white/10 flex items-center justify-center hover:bg-black/90"
            title="关闭预览"
          >
            <X size={16} className="text-white" />
          </button>
          <img
            src={previewImage.src}
            alt={previewImage.name}
            className="chat-preview-image block max-w-[90vw] max-h-[90vh] rounded-xl shadow-2xl"
          />
          <div className="chat-preview-name mt-3 text-center text-sm ui-text">{previewImage.name}</div>
        </div>
      </div>
    )}
    </div>
  );
}
