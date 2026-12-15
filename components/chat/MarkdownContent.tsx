"use client";

import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef } from "react";
import mermaid from "mermaid";

interface MarkdownContentProps {
  html: string;
  className?: string;
}

const renderCodeBlockToolbarHtml = (html: string) => {
  if (typeof document === "undefined") return html;
  const template = document.createElement("template");
  template.innerHTML = html;

  const codeNodes = Array.from(template.content.querySelectorAll("pre > code"));
  codeNodes.forEach((codeNode) => {
    const preNode = codeNode.parentElement;
    if (!preNode || preNode.parentElement?.classList.contains("code-block-wrap")) return;

    const wrapper = document.createElement("div");
    wrapper.className = "code-block-wrap";
    wrapper.dataset.wrap = "false";

    const toolbar = document.createElement("div");
    toolbar.className = "code-block-toolbar";
    toolbar.innerHTML = `
      <button type="button" class="code-block-toolbar-btn" data-code-block-action="wrap" aria-pressed="false" title="自动换行" aria-label="自动换行">
        <span class="code-block-toolbar-btn-icon">↔</span>
      </button>
      <button type="button" class="code-block-toolbar-btn" data-code-block-action="copy" title="复制代码" aria-label="复制代码" data-copied-label="已复制">
        <span class="code-block-toolbar-btn-icon">⧉</span>
      </button>
    `.trim();

    preNode.replaceWith(wrapper);
    wrapper.appendChild(toolbar);
    wrapper.appendChild(preNode);
  });

  return template.innerHTML;
};

export const MarkdownContent = memo(function MarkdownContent({
  html,
  className,
}: MarkdownContentProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const renderedHtml = useMemo(() => renderCodeBlockToolbarHtml(html), [html]);

  const handleCodeToolbarClick = useCallback((target: Element) => {
    const button = target.closest<HTMLButtonElement>("button[data-code-block-action]");
    const root = rootRef.current;
    if (!button || !root || !root.contains(button)) return false;

    const wrapper = button.closest<HTMLElement>(".code-block-wrap");
    if (!wrapper || !root.contains(wrapper)) return false;

    if (button.dataset.codeBlockAction === "wrap") {
      const active = wrapper.dataset.wrap === "true";
      wrapper.dataset.wrap = active ? "false" : "true";
      button.setAttribute("aria-pressed", active ? "false" : "true");
      button.dataset.active = active ? "false" : "true";
      return true;
    }

    if (button.dataset.codeBlockAction === "copy") {
      const pre = wrapper.querySelector("pre");
      const text = pre?.textContent || "";
      void navigator.clipboard.writeText(text).then(() => {
        button.innerHTML = '<span class="code-block-toolbar-btn-icon">✓</span>';
        button.dataset.copied = "true";
        button.setAttribute("aria-label", "已复制");
        button.setAttribute("title", "已复制");
        window.setTimeout(() => {
          button.dataset.copied = "false";
          button.innerHTML = '<span class="code-block-toolbar-btn-icon">⧉</span>';
          button.setAttribute("aria-label", "复制代码");
          button.setAttribute("title", "复制代码");
        }, 1500);
      });
      return true;
    }

    return false;
  }, []);

  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    root.innerHTML = renderedHtml;
  }, [renderedHtml]);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "dark",
    });

    const diagrams = Array.from(root.querySelectorAll<HTMLElement>(".mermaid-diagram"));
    diagrams.forEach((diagram, index) => {
      const rendered = diagram.querySelector<HTMLElement>(".mermaid-rendered");
      const sourceNode = diagram.querySelector<HTMLElement>(".mermaid-source code");
      const source = sourceNode?.textContent?.trim();
      if (!rendered || !source || rendered.dataset.rendered === "true") return;

      const id = `mermaid-${Date.now()}-${index}`;
      void mermaid.render(id, source).then(({ svg }) => {
        rendered.innerHTML = svg;
        rendered.dataset.rendered = "true";
      }).catch((error) => {
        console.warn("Mermaid 渲染失败:", error);
      });
    });
  }, [renderedHtml]);

  const handleImageContextMenu = useCallback((target: Element) => {
    if (!(target instanceof HTMLImageElement)) return false;
    const src = target.currentSrc || target.src;
    if (!src || src.startsWith("data:")) return false;
    const name = decodeURIComponent(src.split("/").pop()?.split("?")[0] || "").trim() || "image.png";
    if (window.electronAPI?.saveMediaFromUrl) {
      void window.electronAPI.saveMediaFromUrl(src, name);
    } else {
      window.open(src, "_blank", "noopener,noreferrer");
    }
    return true;
  }, []);

  return (
    <div
      ref={rootRef}
      className={className ? `md-content ${className}` : "md-content"}
      onContextMenu={(event) => {
        const target = event.target;
        if (!(target instanceof Element)) return;
        if (handleImageContextMenu(target)) {
          event.preventDefault();
          event.stopPropagation();
        }
      }}
      onClick={(event) => {
        const target = event.target;
        if (!(target instanceof Element)) return;

        if (handleCodeToolbarClick(target)) {
          event.preventDefault();
          event.stopPropagation();
          return;
        }

        const anchor = target.closest<HTMLAnchorElement>("a[href]");
        if (!anchor) return;
        const href = anchor.getAttribute("href") || "";
        if (href.startsWith("#")) return;
        event.preventDefault();
        event.stopPropagation();
        if (window.electronAPI?.openExternal) {
          void window.electronAPI.openExternal(href);
          return;
        }
        window.open(href, "_blank", "noopener,noreferrer");
      }}
    />
  );
});
