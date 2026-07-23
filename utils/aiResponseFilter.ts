/**
 * 过滤 AI 响应中的思考过程
 * 1. 移除 `<think>...</think>` 标签及其内容
 * 2. 移除无标签的思考过程（如 "Here's a thinking process:" 开头的英文分析）
 * 3. 移除内联反思文本（*Refinement...*、*Self-Correction...*、[Output Generation] 等）
 */
export function stripThinkingTags(content: string): string {
  if (!content) return content;

  // 第一步：移除完整的 `<think>...</think>` 块（支持多块）
  const thinkBlockRegex = new RegExp('<think>[\\s\\S]*?</think>\\s*', 'g');
  let cleaned = content.replace(thinkBlockRegex, '');

  // 第二步：处理流式场景中 `<think>` 已出现但 `</think>` 尚未到达的情况
  const thinkOpenIdx = cleaned.indexOf('<think>');
  if (thinkOpenIdx !== -1) {
    cleaned = cleaned.slice(0, thinkOpenIdx);
  }

  // 第三步：处理只有 `</think>` 没有 `<think>` 的情况（模型实际输出格式）
  // 模型输出格式: "Here's a thinking process:...\n</think>\n[实际回复]"
  const thinkCloseIdx = cleaned.indexOf('</think>');
  if (thinkCloseIdx !== -1 && cleaned.indexOf('<think>') === -1) {
    // 有 `</think>` 但没有 `<think>`，移除 `</think>` 及之前的所有内容
    cleaned = cleaned.slice(thinkCloseIdx + '</think>'.length);
  }

  // 第四步：移除无标签的思考过程（英文分析文本）
  cleaned = stripUntaggedThinking(cleaned);

  // 第五步：移除内联反思/元评论行
  cleaned = stripInlineReflection(cleaned);

  return cleaned.trim();
}

/**
 * 生成中的预览内容：
 * - 保留推理过程与最终答案的原始流式文本
 * - 仅移除 `<think>` / `</think>` 标签本身，避免预览区出现生硬的控制标记
 */
export function buildStreamingPreviewContent(content: string): string {
  if (!content) return content;
  return content.replace(/<\/?think>/gi, "");
}

/**
 * 移除无标签的思考过程
 * 检测 "Here's a thinking process:" 等模式，移除到实际回复之前的内容
 */
function stripUntaggedThinking(content: string): string {
  if (!content) return content;

  const lines = content.split('\n');

  // 检测是否以思考过程开头
  const firstNonEmptyLine = lines.find(l => l.trim()) || '';
  const thinkingStartPatterns = [
    /^Here'?s a thinking process/i,
    /^Let me think /i,
    /^Thinking process[:\s]/i,
    /^My thought process[:\s]/i,
    /^I('ll| will) think /i,
    /^First,? (I('ll| will) )?analyze/i,
    /^\*Refinement/i,
    /^\*Self-Correction/i,
  ];

  let startsWithThinking = false;
  for (const pattern of thinkingStartPatterns) {
    if (pattern.test(firstNonEmptyLine.trim())) {
      startsWithThinking = true;
      break;
    }
  }

  if (startsWithThinking) {
    const afterThink = findActualResponseStart(content);
    if (afterThink > 0) {
      return content.slice(afterThink);
    }
  }

  return content;
}

/**
 * 移除内联反思文本行
 */
function stripInlineReflection(content: string): string {
  if (!content) return content;

  const lines = content.split('\n');
  const result: string[] = [];
  let skipUntilContent = false;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      if (!skipUntilContent) {
        result.push(line);
      }
      continue;
    }

    if (isReflectionLine(trimmed)) {
      skipUntilContent = true;
      continue;
    }

    if (skipUntilContent) {
      if (isActualContentLine(trimmed)) {
        skipUntilContent = false;
        result.push(line);
      }
      continue;
    }

    result.push(line);
  }

  return result.join('\n');
}

/**
 * 检测单行是否为反思/元评论
 */
function isReflectionLine(line: string): boolean {
  // *Refinement during thought:* 或 *Self-Correction/Note:* 等星号包裹的反思
  if (/^\*[^*]{3,}\*/.test(line) && /refinement|self-correction|note|thinking|correction|check|analysis|constraint|draft|generation|proceed|align|match|output|ready|done|complete/i.test(line)) {
    return true;
  }

  // [Output Generation]、[STATUS] 等方括号标记
  if (/^\[.*\]/.test(line) && /output|generation|status|proceed/i.test(line)) {
    return true;
  }

  // "Output matches..."、"All aligned."、"Proceeds."、"All constraints met."
  if (/^(output matches|all aligned|all constraints|proceeds?|proceeding|ready to (output|generate)|draft is ready|will output|the draft|the response)/i.test(line)) {
    return true;
  }

  // "Structure check:" 及类似标题
  if (/^(structure check|format check|content check|quality check|final check|tone check|word count)/i.test(line)) {
    return true;
  }

  // "- Para 1:" 等结构分析列表项
  if (/^[-•]\s*(para|section|paragraph|part|step)\s*\d/i.test(line)) {
    return true;
  }

  // "✅" 开头的完成标记
  if (/^✅/.test(line)) {
    return true;
  }

  // *(Done.)* 或类似完成标记
  if (/^\*\(?(done|complete|finished|ready)\.?\)\*$/i.test(line)) {
    return true;
  }

  // "-> (matches the final...)" 等箭头指示
  if (/^->/.test(line)) {
    return true;
  }

  // "Word count is ~..." 字数统计
  if (/^word count/i.test(line)) {
    return true;
  }

  // "Perfect. Proceeds." 等简短英文确认
  if (/^(perfect|great|good|excellent)\.?\s*(proceed|output|generate|done|ready|aligned|met|check)/i.test(line)) {
    return true;
  }

  return false;
}

/**
 * 检测是否为实际内容（非反思文本）
 */
function isActualContentLine(line: string): boolean {
  // 包含中文字符 → 实际内容
  if (/[\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ff]/.test(line)) {
    return true;
  }

  // 长段落（>50字符）且不是反思模式 → 可能是实际内容
  if (line.length > 50 && !isReflectionLine(line)) {
    return true;
  }

  // 以 Markdown 格式标记开头（标题、列表等）→ 实际内容
  if (/^[#\-\*\d]/.test(line) && !isReflectionLine(line)) {
    return true;
  }

  return false;
}

/**
 * 在混合内容中找到实际回复的起始位置
 */
function findActualResponseStart(content: string): number {
  const lines = content.split('\n');
  let inThinking = false;
  let lastThinkEnd = 0;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();

    const isStepLine = /^\d+[\.\)]\s/.test(line);
    const isCheckLine = /^[-✓✔☑]\s/.test(line) || line.startsWith('✅');
    const isEnglishAnalysis = /^[A-Z][a-z]+ [a-z]/.test(line) && line.length > 20;
    const isSubStep = /^\s+[-•]\s/.test(lines[i]);
    const isReflection = isReflectionLine(line);

    if (isStepLine || isCheckLine || isEnglishAnalysis || isSubStep || isReflection) {
      inThinking = true;
      lastThinkEnd = getCharIndex(content, lines, i);
    } else if (inThinking && line.length > 0) {
      if (isActualContentLine(line)) {
        return getCharIndex(content, lines, i);
      }
    }
  }

  return lastThinkEnd;
}

/**
 * 根据行数组计算字符在原始字符串中的位置
 */
function getCharIndex(content: string, lines: string[], lineIndex: number): number {
  let index = 0;
  for (let i = 0; i < lineIndex; i++) {
    index += lines[i].length + 1;
  }
  return index;
}
