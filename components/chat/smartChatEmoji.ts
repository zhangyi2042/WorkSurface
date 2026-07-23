"use client";

const emojiHeadingRegex = /^\p{Extended_Pictographic}/u;

const SECTION_EMOJI_RULES: Array<{ pattern: RegExp; emoji: string }> = [
  { pattern: /票房|数据|销量|营收|增长|规模|参数|指标|财务|成绩|统计|价格|成本/, emoji: "📊" },
  { pattern: /口碑|评价|评分|热度|舆论|反馈|反响|观感/, emoji: "🎬" },
  { pattern: /好评|优点|亮点|优势|推荐|值得|看点|机会/, emoji: "✅" },
  { pattern: /差评|缺点|问题|风险|不足|槽点|争议|担忧|挑战/, emoji: "❌" },
  { pattern: /总结|结论|一句话|建议|结语|怎么选|判断|结尾/, emoji: "🎯" },
  { pattern: /重点|核心|要点|关键信息|速览/, emoji: "📌" },
  { pattern: /原因|背景|逻辑|分析|解读|为什么/, emoji: "🧩" },
  { pattern: /现状|进展|时间线|节点|动态|最新/, emoji: "📍" },
  { pattern: /趋势|预测|展望|前景/, emoji: "📈" },
  { pattern: /对比|比较|区别|差异|横向|纵向/, emoji: "🆚" },
  { pattern: /提醒|注意|风险提示|警示/, emoji: "⚠️" },
];

const resolveEmojiForHeading = (heading: string) => {
  const normalized = String(heading || "").trim();
  if (!normalized || emojiHeadingRegex.test(normalized)) return "";
  return SECTION_EMOJI_RULES.find((rule) => rule.pattern.test(normalized))?.emoji ?? "";
};

const enhanceHeadingLine = (line: string) => {
  const matched = line.match(/^(#{1,6}\s+)(.+)$/);
  if (!matched) return line;
  const [, prefix, rawHeading] = matched;
  const heading = rawHeading.trim();
  if (!heading || emojiHeadingRegex.test(heading)) return line;
  const emoji = resolveEmojiForHeading(heading);
  return emoji ? `${prefix}${emoji} ${heading}` : line;
};

const isPlainSectionLine = (line: string) => {
  const value = line.trim();
  if (!value) return false;
  if (value.length > 24) return false;
  if (emojiHeadingRegex.test(value)) return false;
  if (/^(#{1,6}\s+)/.test(value)) return false;
  if (/^[-*+]\s+/.test(value)) return false;
  if (/^\d+[.)、]\s+/.test(value)) return false;
  if (/^\|.*\|$/.test(value)) return false;
  if (/^[>`]/.test(value)) return false;
  if (/[。！？]$/.test(value)) return false;
  return true;
};

const enhancePlainSectionLine = (line: string, nextLine?: string) => {
  const raw = String(line || "");
  const trimmed = raw.trim();
  if (!isPlainSectionLine(trimmed)) return line;
  if (!nextLine || !String(nextLine).trim()) return line;
  const emoji = resolveEmojiForHeading(trimmed);
  if (!emoji) return line;
  const leadingWhitespace = raw.match(/^\s*/)?.[0] ?? "";
  return `${leadingWhitespace}${emoji} ${trimmed}`;
};

export const enhanceSmartChatMarkdownEmoji = (content: string) => {
  const source = String(content || "");
  if (!source.trim()) return source;

  const lines = source.split("\n");
  const output: string[] = [];
  let inCodeFence = false;

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const trimmed = line.trim();

    if (/^```/.test(trimmed)) {
      inCodeFence = !inCodeFence;
      output.push(line);
      continue;
    }

    if (inCodeFence) {
      output.push(line);
      continue;
    }

    const headingEnhanced = enhanceHeadingLine(line);
    if (headingEnhanced !== line) {
      output.push(headingEnhanced);
      continue;
    }

    output.push(enhancePlainSectionLine(line, lines[index + 1]));
  }

  return output.join("\n");
};
