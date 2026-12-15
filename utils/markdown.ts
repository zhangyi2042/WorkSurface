import MarkdownIt from "markdown-it";
import markdownItFootnote from "markdown-it-footnote";
import markdownItTaskLists from "markdown-it-task-lists";
import { RELEASE_RUNTIME } from "../lib/releaseManifest";

let markdownInstance: any = null;
const seenHeadingIds = new Map<string, number>();

const escapeHtml = (value: string) =>
  value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

const fenceLanguage = (info: string) => info.trim().split(/\s+/)[0]?.toLowerCase() || "";

const slugifyHeading = (value: string) => {
  const base = value
    .trim()
    .toLowerCase()
    .replace(/<[^>]+>/g, "")
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .replace(/\s+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "") || "section";

  const current = seenHeadingIds.get(base) || 0;
  seenHeadingIds.set(base, current + 1);
  return current === 0 ? base : `${base}-${current + 1}`;
};

const applyHeadingAnchors = (md: any) => {
  md.core.ruler.push("worksurface_heading_anchors", (state: any) => {
    seenHeadingIds.clear();
    for (let index = 0; index < state.tokens.length; index += 1) {
      const token = state.tokens[index];
      if (token.type !== "heading_open") continue;
      const inline = state.tokens[index + 1];
      if (!inline || inline.type !== "inline") continue;
      const text = String(inline.content || "").trim();
      if (!text) continue;
      token.attrSet("id", slugifyHeading(text));
    }
  });
};

const applyPlugins = (md: any) => {
  md.use(markdownItFootnote);
  md.use(markdownItTaskLists, { enabled: false, label: true });
  applyHeadingAnchors(md);

  const defaultFence =
    md.renderer.rules.fence ??
    ((tokens: any, idx: any, options: any, _env: any, self: any) => self.renderToken(tokens, idx, options));
  const defaultLinkOpen =
    md.renderer.rules.link_open ??
    ((tokens: any, idx: any, options: any, _env: any, self: any) => self.renderToken(tokens, idx, options));
  const defaultTableOpen =
    md.renderer.rules.table_open ??
    ((tokens: any, idx: any, options: any, _env: any, self: any) => self.renderToken(tokens, idx, options));
  const defaultTableClose =
    md.renderer.rules.table_close ??
    ((tokens: any, idx: any, options: any, _env: any, self: any) => self.renderToken(tokens, idx, options));
  const defaultImage =
    md.renderer.rules.image ??
    ((tokens: any, idx: any, options: any, _env: any, self: any) => self.renderToken(tokens, idx, options));

  // 站内相对路径（/uploads/...、/generated-media/... 等工具产物 URL）拼上后端 API origin，
  // 否则图片会被解析到前端 dev server 导致破图
  md.renderer.rules.image = (tokens: any, idx: any, options: any, env: any, self: any) => {
    const token = tokens[idx];
    const srcIndex = token.attrIndex("src");
    if (srcIndex >= 0) {
      const src = String(token.attrs[srcIndex][1] || "");
      if (src.startsWith("/") && !src.startsWith("//")) {
        token.attrs[srcIndex][1] = `${RELEASE_RUNTIME.apiBaseUrl}${src}`;
      }
    }
    return defaultImage(tokens, idx, options, env, self);
  };

  md.renderer.rules.fence = (tokens: any, idx: any, options: any, env: any, self: any) => {
    const token = tokens[idx];
    if (fenceLanguage(token.info) !== "mermaid") {
      return defaultFence(tokens, idx, options, env, self);
    }

    const source = escapeHtml(token.content);
    return [
      '<div class="mermaid-diagram">',
      `<pre class="mermaid-source"><code>${source}</code></pre>`,
      '<div class="mermaid-rendered"></div>',
      "</div>\n",
    ].join("");
  };

  md.renderer.rules.link_open = (tokens: any, idx: any, options: any, env: any, self: any) => {
    const token = tokens[idx];
    token.attrSet("target", "_blank");
    token.attrSet("rel", "noopener noreferrer nofollow");
    return defaultLinkOpen(tokens, idx, options, env, self);
  };

  md.renderer.rules.table_open = (tokens: any, idx: any, options: any, env: any, self: any) =>
    `<div class="markdown-table-scroll">\n${defaultTableOpen(tokens, idx, options, env, self)}`;

  md.renderer.rules.table_close = (tokens: any, idx: any, options: any, env: any, self: any) =>
    `${defaultTableClose(tokens, idx, options, env, self)}</div>\n`;
};

const getMarkdown = () => {
  if (markdownInstance) {
    return markdownInstance;
  }

  markdownInstance = new MarkdownIt({
    html: false,
    breaks: true,
    linkify: true,
    typographer: true,
  });
  applyPlugins(markdownInstance);
  return markdownInstance;
};

export const renderMarkdown = (source: string) => getMarkdown().render(source || "");
