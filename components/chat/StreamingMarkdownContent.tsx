"use client";

import { memo, useMemo } from "react";

import { renderMarkdown } from "../../utils/markdown";
import { MarkdownContent } from "./MarkdownContent";
import { enhanceSmartChatMarkdownEmoji } from "./smartChatEmoji";

interface StreamingMarkdownContentProps {
  content: string;
  isStreaming?: boolean;
  className?: string;
  enableSmartEmoji?: boolean;
}

function cx(...parts: Array<string | false | null | undefined>) {
  const value = parts.filter(Boolean).join(" ");
  return value || undefined;
}

export const StreamingMarkdownContent = memo(function StreamingMarkdownContent({
  content,
  isStreaming = false,
  className,
  enableSmartEmoji = false,
}: StreamingMarkdownContentProps) {
  const normalizedContent = useMemo(
    () => (enableSmartEmoji ? enhanceSmartChatMarkdownEmoji(content || "") : (content || "")),
    [content, enableSmartEmoji],
  );
  const html = useMemo(() => renderMarkdown(normalizedContent), [normalizedContent]);

  return (
    <MarkdownContent
      html={html}
      className={cx(
        "chat-markdown-body",
        isStreaming && "chat-markdown-body--streaming",
        className,
      )}
    />
  );
});
