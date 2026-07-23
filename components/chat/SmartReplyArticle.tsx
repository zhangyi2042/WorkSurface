"use client";

import type { ReactNode } from "react";

interface SmartReplyArticleProps {
  content: string;
}

const numberRegex = /((?:[¥$￥])?\d+(?:\.\d+)?(?:万亿|亿|万|千)?(?:\s?(?:Token|token|tokens|%|％|倍|项|家|次|款|篇|例|小时|分钟|秒|天|元|美元|亿元|万人|万台|万字))?(?:\/[^\s，。；、：:]+)?)/g;
const dateRegex = /^\d{4}年\d{1,2}月\d{1,2}日$/;
const sectionRegex = /^(导语|前言|引言|摘要|总结|结语|附录|后记|参数规模再破纪录|架构创新|性能表现|行业影响|核心观点|背景分析|趋势判断)$/;
const orderedSectionRegex = /^(?:[一二三四五六七八九十]+、|[0-9]+[\.、])/;
const listItemRegex = /^[-•*]\s+/;
const dividerRegex = /^(?:---+|——+|___+)$/;
const calloutTitleRegex = /^(?:[A-Z]{1,3}同日焦点|同日焦点|延伸阅读|相关快讯|补充信息|特别提示|重点提示|快讯|焦点)[:：]/;
const sourceCardRegex = /^(?:来源|信源|出处|发布机构|发布时间|栏目|标签|作者)[:：]/;
const newsMetaRegex = /(?:来源|信源|作者|栏目|发布|报道|快讯|日讯|消息|编辑|原创|转载|[·|｜]|\d{4}[年\/\-]\d{1,2})/;
const emojiHeadingRegex = /^\p{Extended_Pictographic}/u;

const SECTION_EMOJI_RULES: Array<{ pattern: RegExp; emoji: string }> = [
  { pattern: /票房|数据|销量|营收|增长|规模|参数|指标|财务|成绩|统计/, emoji: "📊" },
  { pattern: /口碑|评价|评分|热度|舆论|反馈|反响/, emoji: "🎬" },
  { pattern: /好评|优点|亮点|优势|推荐|值得|集中在|看点/, emoji: "✅" },
  { pattern: /差评|缺点|问题|风险|不足|槽点|争议|担忧/, emoji: "❌" },
  { pattern: /总结|结论|一句话|建议|结语|怎么选|判断/, emoji: "🎯" },
  { pattern: /重点|核心|要点|关键信息/, emoji: "📌" },
  { pattern: /原因|背景|逻辑|分析|解读/, emoji: "🧩" },
  { pattern: /现状|进展|时间线|节点|动态/, emoji: "📍" },
];

const shouldHighlightNumericSegment = (segment: string) => {
  const value = String(segment || "").trim();
  if (!value) return false;
  if (/^\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?$/.test(value)) return false;
  if (/^\d{1,2}月(?:\d{1,2}日)?$/.test(value)) return false;
  if (/^\d{1,2}日$/.test(value)) return false;
  return /[¥$￥%％]|Token|token|tokens|万亿|亿元|亿|万|千|倍|项|家|次|款|篇|例|小时|分钟|秒|天|元|美元|万人|万台|万字/.test(value);
};

const renderTextWithHighlights = (text: string, textKey: string): ReactNode[] => {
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

const renderInlineContent = (content: string, keyPrefix: string): ReactNode[] => {
  const parts = content.split(/(```[\s\S]*?```|`[^`]+`)/g);
  return parts.map((part, index) => {
    if (part.startsWith("```") && part.endsWith("```")) {
      const codeContent = part.slice(3, -3).replace(/^[a-z]+\n/, "");
      return (
        <pre key={`${keyPrefix}-code-${index}`} className="bg-black/40 rounded-lg p-3 my-2 overflow-x-auto text-sm font-mono">
          <code>{codeContent}</code>
        </pre>
      );
    }
    if (part.startsWith("`") && part.endsWith("`")) {
      return (
        <code key={`${keyPrefix}-inline-${index}`} className="bg-white/10 rounded px-1 py-0.5 text-sm font-mono">
          {part.slice(1, -1)}
        </code>
      );
    }
    const boldParts = part.split(/(\*\*[^*]+\*\*)/g);
    return (
      <span key={`${keyPrefix}-text-${index}`}>
        {boldParts.map((boldPart, boldIndex) => {
          if (boldPart.startsWith("**") && boldPart.endsWith("**")) {
            return (
              <strong key={`${keyPrefix}-strong-${index}-${boldIndex}`} className="font-bold">
                {boldPart.slice(2, -2)}
              </strong>
            );
          }
          return boldPart.split("\n").map((line, lineIndex) => (
            <span key={`${keyPrefix}-${index}-${boldIndex}-${lineIndex}`}>
              {lineIndex > 0 && <br />}
              {renderTextWithHighlights(line, `${keyPrefix}-${index}-${boldIndex}-${lineIndex}`)}
            </span>
          ));
        })}
      </span>
    );
  });
};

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

const isEmojiSectionTitle = (text: string) => {
  const value = text.trim();
  return !!value && value.length <= 32 && emojiHeadingRegex.test(value) && !/[。！？]$/.test(value);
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

const resolveAutoEmoji = (heading: string) => {
  const matchedRule = SECTION_EMOJI_RULES.find((rule) => rule.pattern.test(heading));
  return matchedRule?.emoji ?? "";
};

const renderSectionHeading = (heading: string, keyPrefix: string) => {
  const trimmed = heading.trim();
  if (!trimmed) return null;
  if (isEmojiSectionTitle(trimmed)) {
    return renderInlineContent(trimmed, `${keyPrefix}-raw`);
  }
  const autoEmoji = resolveAutoEmoji(trimmed);
  if (!autoEmoji) {
    return renderInlineContent(trimmed, `${keyPrefix}-plain`);
  }
  return (
    <>
      <span className="chat-assistant-article-section-emoji" aria-hidden="true">
        {autoEmoji}
      </span>
      <span className="chat-assistant-article-section-text">
        {renderInlineContent(trimmed, `${keyPrefix}-auto`)}
      </span>
    </>
  );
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
  const nodes: ReactNode[] = [];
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
          <span>{renderInlineContent(kvLine.value, `${keyPrefix}-label-value-${index}`)}</span>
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

export function SmartReplyArticle({ content }: SmartReplyArticleProps) {
  const normalized = (content || "").trim();
  if (!normalized) return null;

  const blocks = normalized
    .split(/\n{2,}/)
    .map((block) => block.trim())
    .filter(Boolean);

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
                    isEmojiSectionTitle(sectionHeading) || !!resolveAutoEmoji(sectionHeading)
                      ? "chat-assistant-article-section--emoji"
                      : ""
                  }`}
                >
                  {renderSectionHeading(sectionHeading, `assistant-section-heading-${blockIndex}`)}
                </h3>
                <div className="chat-assistant-article-section-body">
                  {renderStructuredLines(lines.slice(1), `assistant-section-body-${blockIndex}`)}
                </div>
              </section>
            );
          }

          const orderedSections = parseOrderedSections(lines);
          if (orderedSections.length >= 2) {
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
          if (newsTitleIndex !== -1) {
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
            return renderTableBlock(lines, `assistant-table-${blockIndex}`);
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
              (block.length <= 22 && blockIndex > 0 && !/[。！？：:]/.test(block)));
          if (isSectionTitle) {
            const autoEmoji = resolveAutoEmoji(block);
            return (
              <h3
                key={`assistant-block-${blockIndex}`}
                className={`chat-assistant-article-section ${autoEmoji ? "chat-assistant-article-section--emoji" : ""}`}
              >
                {renderSectionHeading(block, `assistant-section-${blockIndex}`)}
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
}
