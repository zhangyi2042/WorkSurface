"""深度调研文档生成流水线。

借鉴桌面 Agent（openhanako）处理复杂需求的方式：规划 → 分题多轮检索 → 事实提取 →
分章写作 → 组装校验，替代原先"一次性大 JSON + 盲目续写凑字数"的生成路径。

核心原则：
- 长文档的每一个章节都建立在针对该章主题的真实联网检索结果之上；
- 图表数据只能来自检索事实库，禁止模型凭空编造数值；
- 输出契约保持与导出现有 JSON 结构一致（title/summary/sections/visuals/data_sources），
  前端与 export_generator 无需改动。
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

import httpx

from reasoning_utils import (
    apply_reasoning_depth_settings,
    estimate_text_token_count,
    normalize_max_tokens,
    with_no_think_instruction,
)
from stream_output import build_stream_event, stream_text_incrementally
from web_research import build_research_status_event, collect_research_results

# 章节写作输出的分段标记（选用正文中几乎不可能出现的形式）
CONTENT_OPEN = "<<<CONTENT>>>"
VISUALS_OPEN = "<<<VISUALS>>>"
OUTPUT_END = "<<<END>>>"

MAX_CHAPTERS = 50
DEFAULT_TARGET_WORDS = 4000
CHART_KEYWORDS = ["图表", "饼图", "柱状图", "条形图", "折线图", "数据可视化", "配套图", "chart"]
CHART_NEGATIONS = ["不要图表", "不需要图表", "无需图表", "无图表", "纯文字", "不放图表", "不用图表"]


# ════════════════════════════════════════
# 需求解析
# ════════════════════════════════════════

def parse_time_anchor(prompt: str) -> Optional[str]:
    """从用户需求中解析时间节点锚点，如"时间节点为26年1月"→"2026年1月"。"""
    text = str(prompt or "")
    patterns = [
        r"(?:时间节点|时间基准|数据时点|基准时间|数据截止|截止时间|截至时间|时点|时间口径)[^0-9]{0,8}(20\d{2}|\d{2})年\s*(\d{1,2})\s*月?",
        r"(?:截至|截止到|截止|以)\s*(20\d{2}|\d{2})年\s*(\d{1,2})\s*月?\s*(?:为|的)?(?:数据|时点|基准|时间节点)?",
        r"(20\d{2}|\d{2})年\s*(\d{1,2})\s*月?\s*(?:的数据|时点|时间节点|口径)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        year = int(match.group(1))
        if year < 100:
            year += 2000
        month = int(match.group(2))
        if 1 <= month <= 12 and 2000 <= year <= 2100:
            return f"{year}年{month}月"
    return None


def detect_chart_requirement(prompt: str) -> bool:
    """用户是否要求图表：出现图表类关键词且未被否定词排除。"""
    text = str(prompt or "")
    if any(neg in text for neg in CHART_NEGATIONS):
        return False
    return any(keyword in text for keyword in CHART_KEYWORDS)


def _derive_chapter_count(target_words: int) -> int:
    estimated = max(1, round(target_words / 2200))
    return max(4, min(18, estimated))


# ════════════════════════════════════════
# 基础工具：JSON 提取 / LLM 调用
# ════════════════════════════════════════

def _extract_json_object(text: str) -> Optional[Any]:
    """从模型输出中提取首个 JSON 对象/数组，容忍思考前缀与截断。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    # 去掉 markdown 代码围栏
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw)
    if fence:
        raw = fence.group(1).strip()

    start = -1
    for index, char in enumerate(raw):
        if char in "{[":
            start = index
            break
    if start < 0:
        return None
    candidate = raw[start:]

    for attempt in range(3):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            # 截断修复：逐字符扫描括号栈，丢弃未闭合的尾部后补齐闭合符
            candidate = _close_truncated(candidate)
            if candidate is None:
                return None
    return None


def _close_truncated(text: str) -> Optional[str]:
    """对括号未闭合的 JSON 尝试截尾修复；不可修复返回 None。"""
    stack: List[str] = []
    in_string = False
    escape = False
    last_complete = 0
    pairs = {"}": "{", "]": "["}
    for index, char in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            stack.append(char)
        elif char in "}]":
            if stack and stack[-1] == pairs[char]:
                stack.pop()
                if not stack:
                    last_complete = index + 1
            else:
                return None
    if not stack:
        return text if last_complete else None
    if in_string:
        # 字符串未闭合：截断到最后一个完整键值对附近
        cut = text.rfind('",', 0, len(text))
        if cut <= 0:
            cut = text.rfind("},", 0, len(text))
        if cut <= 0:
            return None
        return _close_truncated(text[: cut + 1].rstrip().rstrip(","))
    closers = {"{": "}", "[": "]"}
    repaired = text.rstrip().rstrip(",")
    # 若尾部是未完成的键（如 "rows": ），去掉该键
    repaired = re.sub(r',?\s*"[^"]*"\s*:\s*$', "", repaired)
    while stack:
        repaired += closers[stack.pop()]
    return repaired


async def _llm_call(
    client: httpx.AsyncClient,
    *,
    vllm_url: str,
    model_id: str,
    messages: List[dict],
    max_tokens: int,
    reasoning_depth: Optional[str],
    temperature: Optional[float],
    top_p: Optional[float],
) -> str:
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=sum(
            estimate_text_token_count(str(m.get("content", ""))) for m in messages if isinstance(m, dict)
        ),
    )
    payload = apply_reasoning_depth_settings(
        {
            "model": model_id,
            "messages": messages,
            "temperature": 0.6 if temperature is None else temperature,
            "top_p": top_p,
            "max_tokens": safe_max_tokens,
            "skip_special_tokens": True,
        },
        reasoning_depth,
        include_reasoning=False,
    )
    response = await client.post(f"{vllm_url}/chat/completions", json=payload)
    response.raise_for_status()
    result = response.json()
    message = result.get("choices", [{}])[0].get("message", {})
    return str(message.get("content", "") or message.get("reasoning_content", "") or "").strip()


async def _llm_json_call(client: httpx.AsyncClient, *, retry_note: str = "", **kwargs: Any) -> Optional[Any]:
    """调用 LLM 并解析 JSON；失败时用一条修正提示重试一次。"""
    text = await _llm_call(client, **kwargs)
    parsed = _extract_json_object(text)
    if parsed is not None:
        return parsed
    messages = list(kwargs.get("messages") or [])
    messages.append({"role": "assistant", "content": text[:2000]})
    messages.append({"role": "user", "content": retry_note or "上次输出无法解析为合法 JSON。请只输出合法 JSON，不要任何解释或代码围栏。"})
    retry_kwargs = dict(kwargs)
    retry_kwargs["messages"] = messages
    text = await _llm_call(client, **retry_kwargs)
    return _extract_json_object(text)


# ════════════════════════════════════════
# 阶段一：调研规划（对应 Agent 的 todo 规划）
# ════════════════════════════════════════

def _build_plan_prompt(
    prompt: str,
    *,
    target_words: int,
    section_count: Optional[int],
    time_anchor: Optional[str],
    wants_charts: bool,
) -> str:
    chapter_count = section_count or _derive_chapter_count(target_words)
    time_note = (
        f"\n- 报告数据基准时间为【{time_anchor}】：检索词需包含对应年份；规划内容须站在该时点，不得引用晚于该时点的事件作为已发生事实。"
        if time_anchor
        else ""
    )
    chart_note = (
        "\n- 用户要求根据数据生成配套图表：请在规划时为数据密集的章节设计能产出数值型检索结果的查询词。"
        if wants_charts
        else "\n- 用户未要求图表，规划时无需考虑图表产出。"
    )
    section_note = (
        f"\n- 用户明确限定全文共 {section_count} 个章节，chapters 数量必须恰好为 {section_count}。"
        if section_count
        else f"\n- 全文目标约 {target_words} 字，chapters 数量建议为 {chapter_count} 个左右（4-18 之间）。"
    )
    return f"""你是资深行业研究顾问兼报告架构师。请为以下长文档需求做「调研+写作」规划。

用户需求原文：
{prompt[:1500]}

规划要求：
- title：报告标题，贴合用户需求
- summary：200-400 字的报告核心观点摘要（基于你对该主题的专业判断）
- needs_web_research：布尔值。报告内容涉及市场/行业/政策/地区/企业/时事等外部事实时为 true；纯文学创作、纯主观分析、纯格式整理类为 false
- chapters：章节规划数组，每章包含：
  - heading：章节标题（不要编号，标题本身清晰具体）
  - goal：本章要回答的核心问题与写作要点（1-2 句话）
  - queries：针对本章主题的 2-4 个精准互联网检索词。要求：短（不超过 25 字）、包含主题主体与地域/年份限定、禁止出现"报告/生成/写作/帮我"等噪音词；needs_web_research 为 false 时输出空数组
- 章节之间逻辑递进、不重复覆盖同一内容{section_note}{time_note}{chart_note}

只输出合法 JSON，不要 markdown 代码围栏，不要任何解释：
{{"title": "...", "summary": "...", "needs_web_research": true, "chapters": [{{"heading": "...", "goal": "...", "queries": ["...", "..."]}}]}}"""


def _normalize_plan(parsed: Any, *, fallback_title: str, target_words: int, section_count: Optional[int]) -> Optional[Dict[str, Any]]:
    if not isinstance(parsed, dict):
        return None
    chapters_raw = parsed.get("chapters")
    if not isinstance(chapters_raw, list) or not chapters_raw:
        return None
    chapters: List[Dict[str, Any]] = []
    for item in chapters_raw:
        if not isinstance(item, dict):
            continue
        heading = str(item.get("heading") or "").strip()
        if not heading:
            continue
        queries = item.get("queries")
        chapters.append({
            "heading": heading,
            "goal": str(item.get("goal") or "").strip(),
            "queries": [str(q).strip() for q in queries if str(q or "").strip()][:4] if isinstance(queries, list) else [],
        })
    if not chapters:
        return None
    if section_count:
        chapters = chapters[:section_count]
    chapters = chapters[:MAX_CHAPTERS]
    return {
        "title": str(parsed.get("title") or fallback_title).strip() or fallback_title,
        "summary": str(parsed.get("summary") or "").strip(),
        "needs_web_research": bool(parsed.get("needs_web_research", True)),
        "chapters": chapters,
    }


async def _plan_document(
    client: httpx.AsyncClient,
    *,
    prompt: str,
    target_words: int,
    section_count: Optional[int],
    time_anchor: Optional[str],
    wants_charts: bool,
    vllm_url: str,
    model_id: str,
    reasoning_depth: Optional[str],
    temperature: Optional[float],
    top_p: Optional[float],
) -> Optional[Dict[str, Any]]:
    plan_prompt = _build_plan_prompt(
        prompt,
        target_words=target_words,
        section_count=section_count,
        time_anchor=time_anchor,
        wants_charts=wants_charts,
    )
    try:
        parsed = await _llm_json_call(
            client,
            vllm_url=vllm_url,
            model_id=model_id,
            messages=[
                {"role": "system", "content": with_no_think_instruction("你是资深行业研究顾问兼报告架构师，只输出合法 JSON。")},
                {"role": "user", "content": plan_prompt},
            ],
            max_tokens=4096,
            reasoning_depth=reasoning_depth,
            temperature=0.4 if temperature is None else temperature,
            top_p=top_p,
            retry_note="上次输出不是合法 JSON。请重新输出规划，只输出合法 JSON 对象。",
        )
    except Exception as exc:
        # 网络抖动/超时等异常不应直接杀死整个流，按规划失败处理
        print(f"[ERROR] [Deep Research] 规划阶段 LLM 调用失败: {type(exc).__name__}: {exc}")
        return None
    fallback_title = re.sub(r"\s+", " ", prompt).strip()[:30] or "调研报告"
    return _normalize_plan(parsed, fallback_title=fallback_title, target_words=target_words, section_count=section_count)


# ════════════════════════════════════════
# 阶段二/三：分章检索 + 事实提取（对应 Agent 的多轮 web_search/web_fetch）
# ════════════════════════════════════════

def _append_year_to_queries(queries: List[str], time_anchor: Optional[str]) -> List[str]:
    if not time_anchor:
        return queries
    year = time_anchor[:4]
    enriched: List[str] = []
    for query in queries:
        if re.search(r"20\d{2}", query):
            enriched.append(query)
        else:
            enriched.append(f"{query} {year}")
    return enriched


def _format_results_for_fact_extraction(results: List[Dict[str, str]]) -> str:
    blocks: List[str] = []
    for index, item in enumerate(results, 1):
        blocks.append(
            f"[{index}] 标题：{item.get('title', '')}\n"
            f"来源：{item.get('source', '') or '未知'}\n"
            f"链接：{item.get('link', '')}\n"
            f"摘要：{item.get('summary', '') or '无'}\n"
            f"正文摘录：{item.get('excerpt', '') or '未抓取'}"
        )
    return "\n\n".join(blocks)


async def _extract_chapter_facts(
    client: httpx.AsyncClient,
    *,
    chapter: Dict[str, Any],
    results: List[Dict[str, str]],
    time_anchor: Optional[str],
    vllm_url: str,
    model_id: str,
    reasoning_depth: Optional[str],
    top_p: Optional[float],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """从一章的检索结果中提取事实卡片。返回 (facts, notes)。"""
    if not results:
        return [], []
    time_note = f"资料时间口径以【{time_anchor}】为准，明显晚于该时点的信息需标注其实际时间。" if time_anchor else ""
    extraction_prompt = f"""你是严谨的调研资料整理员。以下是为报告章节《{chapter['heading']}》检索到的互联网资料。

本章写作目标：{chapter.get('goal', '')}
{time_note}

请从资料中提取可用于本章写作的事实卡片，只输出合法 JSON：
{{"facts": [{{"point": "完整事实句（含具体数值、口径、时间）", "source": "来源名称", "url": "资料链接", "date": "资料时间（无则空字符串）"}}], "notes": ["定性要点（无数值但重要的判断）"]}}

规则：
1. 事实中的每个数值都必须原文出现在资料中，禁止推测、估算、编造
2. 与本章主题无关的资料直接忽略
3. facts 最多 12 条，notes 最多 6 条；资料没有可用事实时 facts 输出空数组
4. 不要输出 markdown 代码围栏和任何解释

检索资料：
{_format_results_for_fact_extraction(results)}"""
    try:
        parsed = await _llm_json_call(
            client,
            vllm_url=vllm_url,
            model_id=model_id,
            messages=[
                {"role": "system", "content": with_no_think_instruction("你是严谨的调研资料整理员，只输出合法 JSON。")},
                {"role": "user", "content": extraction_prompt},
            ],
            max_tokens=3000,
            reasoning_depth=reasoning_depth,
            temperature=0.2,
            top_p=top_p,
            retry_note="上次输出不是合法 JSON。请只输出合法 JSON 对象。",
        )
    except Exception as exc:
        # 单章事实提取失败不应中断整条流水线：降级为无事实写作
        print(f"[WARN] [Deep Research] 章节《{chapter.get('heading', '')}》事实提取失败: {type(exc).__name__}: {exc}")
        return [], []
    if not isinstance(parsed, dict):
        return [], []
    facts: List[Dict[str, Any]] = []
    for item in parsed.get("facts") or []:
        if not isinstance(item, dict):
            continue
        point = str(item.get("point") or "").strip()
        if not point:
            continue
        facts.append({
            "point": point,
            "source": str(item.get("source") or "").strip(),
            "url": str(item.get("url") or "").strip(),
            "date": str(item.get("date") or "").strip(),
        })
    notes = [str(note).strip() for note in parsed.get("notes") or [] if str(note or "").strip()]
    return facts[:12], notes[:6]


# ════════════════════════════════════════
# 阶段四：分章写作（正文为纯文本 + 图表 JSON 分段输出）
# ════════════════════════════════════════

def _format_facts_for_writer(facts: List[Dict[str, Any]], notes: List[str]) -> str:
    lines: List[str] = []
    if facts:
        lines.append("本章事实清单（写作与图表的唯一数据来源）：")
        for index, fact in enumerate(facts, 1):
            source_note = f"（来源：{fact['source']}{'，' + fact['date'] if fact.get('date') else ''}）" if fact.get("source") else ""
            lines.append(f"[{index}] {fact['point']}{source_note}")
    if notes:
        lines.append("本章定性要点：")
        for note in notes:
            lines.append(f"- {note}")
    return "\n".join(lines)


def _build_chapter_prompt(
    *,
    plan: Dict[str, Any],
    chapter_index: int,
    chapter: Dict[str, Any],
    facts: List[Dict[str, Any]],
    notes: List[str],
    prompt: str,
    word_budget: int,
    time_anchor: Optional[str],
    wants_charts: bool,
) -> str:
    outline_lines = []
    for idx, chap in enumerate(plan["chapters"]):
        marker = " ← 本章" if idx == chapter_index else ""
        outline_lines.append(f"{idx + 1}. {chap['heading']}{marker}")
    outline_text = "\n".join(outline_lines)
    facts_block = _format_facts_for_writer(facts, notes) or "（本章未检索到可用事实，请基于通用行业知识谨慎写作，不要编造具体数值与来源）"
    time_note = (
        f"\n- 报告数据基准时间为【{time_anchor}】，所有表述须站在该时点；引用更早年份数据时注明实际年份，禁止把晚于该时点的事件写成已发生事实。"
        if time_anchor
        else ""
    )
    chart_rules = ""
    if wants_charts:
        chart_rules = f"""
- 图表规则（重要）：
  1. 本章正文中每一组具有统计意义的数据（趋势、占比、对比、明细）都应配套一个图表
  2. 图表数值必须且只能来自上方事实清单，禁止编造；labels/values/series/columns/rows 中的数字必须能在事实清单中找到
  3. 图表类型由数据关系决定：占比→pie，类别对比→bar，排名→horizontal_bar，多系列构成→stacked_bar，时间趋势→line，多维评估→radar，阶段转化→funnel，明细清单→table
  4. 每个图表必须带 source 字段（数值来源名称）与 insight 字段（一句话结论）
  5. 事实清单没有合适数值时不生成图表，输出空数组"""
    else:
        chart_rules = "\n- 用户未要求图表，VISUALS 段输出空数组 []。"

    return f"""你是资深行业研究报告撰写专家，正在撰写报告《{plan['title']}》的第 {chapter_index + 1} 章。

【报告原始需求】
{prompt[:800]}

【全文章节目录】
{outline_text}

【本章信息】
章节标题：{chapter['heading']}
写作目标：{chapter.get('goal', '')}
本章字数要求：正文不少于 {word_budget} 字（这是硬性要求，必须写足）

【本章数据基础】
{facts_block}

【写作规则】
- 正文使用自然流畅的书面语，可分为多个段落；允许使用 markdown 小标题组织段落
- 引用数值时在正文中自然注明来源（如"据国家统计局数据""据中研普华报告"），禁止出现"[1]"这类编号引用
- 所有具体数值必须来自上方事实清单；事实清单没有的数值一律不写，改用定性表述
- 内容聚焦本章目标，不重复其它章节的内容
- 不要输出章节标题本身（系统会自动添加），直接写正文{time_note}{chart_rules}

【输出格式（严格遵守）】
{CONTENT_OPEN}
本章正文
{VISUALS_OPEN}
[图表 JSON 数组，没有则为 []]
{OUTPUT_END}

VISUALS 数组中图表的字段格式：
{{"type": "pie|doughnut|bar|horizontal_bar|stacked_bar|line|area|radar|funnel|table", "title": "图表标题", "source": "来源", "unit": "单位", "labels": [...], "values": [...], "series": [{{"name": "...", "values": [...]}}], "columns": [...], "rows": [[...]], "insight": "一句话结论"}}
（按图表类型选用 labels+values / labels+series / columns+rows，不需要的字段省略）"""


def _parse_chapter_output(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """解析章节写作输出：CONTENT 段为正文，VISUALS 段为图表 JSON 数组。"""
    raw = str(text or "")
    content = raw
    visuals: List[Dict[str, Any]] = []

    content_match = re.search(re.escape(CONTENT_OPEN) + r"([\s\S]*?)" + re.escape(VISUALS_OPEN), raw)
    if content_match:
        content = content_match.group(1)
    else:
        # 没有标记时：若整体像 JSON 则视为失败返回空，否则把整段当正文
        stripped = raw.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            content = ""
        # 兜底去掉尾部可能存在的 VISUALS 段
        visuals_idx = raw.find(VISUALS_OPEN)
        if visuals_idx >= 0:
            content = raw[:visuals_idx]

    visuals_match = re.search(re.escape(VISUALS_OPEN) + r"([\s\S]*?)" + re.escape(OUTPUT_END), raw)
    if visuals_match:
        parsed = _extract_json_object(visuals_match.group(1).strip())
        if isinstance(parsed, list):
            visuals = [item for item in parsed if isinstance(item, dict)]
        elif isinstance(parsed, dict):
            maybe = parsed.get("visuals") or parsed.get("charts")
            if isinstance(maybe, list):
                visuals = [item for item in maybe if isinstance(item, dict)]

    content = content.replace(OUTPUT_END, "").replace(CONTENT_OPEN, "").strip()
    # 去掉模型可能写出的章节标题首行重复
    return content, visuals


# ════════════════════════════════════════
# 图表事实校验：图表数值必须能在事实库中找到
# ════════════════════════════════════════

def _collect_fact_numbers(facts: List[Dict[str, Any]]) -> List[float]:
    numbers: List[float] = []
    for fact in facts:
        for match in re.findall(r"-?\d+(?:\.\d+)?", str(fact.get("point", ""))):
            try:
                numbers.append(float(match))
            except ValueError:
                continue
    return numbers


def _collect_visual_numbers(visual: Dict[str, Any]) -> List[float]:
    numbers: List[float] = []

    def push(value: Any) -> None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numbers.append(float(value))
        elif isinstance(value, str):
            try:
                numbers.append(float(value))
            except ValueError:
                pass

    for key in ("values",):
        raw = visual.get(key)
        if isinstance(raw, list):
            for item in raw:
                push(item)
    series = visual.get("series")
    if isinstance(series, list):
        for entry in series:
            if isinstance(entry, dict) and isinstance(entry.get("values"), list):
                for item in entry["values"]:
                    push(item)
    rows = visual.get("rows")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, list):
                for cell in row:
                    push(cell)
    return numbers


def _is_number_grounded(value: float, fact_numbers: List[float]) -> bool:
    for fact_value in fact_numbers:
        if fact_value == 0:
            if abs(value) <= 0.051:
                return True
            continue
        if abs(value - fact_value) / max(abs(fact_value), 1e-9) <= 0.031:
            return True
        # 允许占比换算：事实是绝对值、图表是百分比时跳过严格匹配（由 insight 对应）
    return False


def _filter_grounded_visuals(
    visuals: List[Dict[str, Any]],
    facts: List[Dict[str, Any]],
    chapter_heading: str,
) -> Tuple[List[Dict[str, Any]], int]:
    """过滤数值无法溯源的图表；为保留的图表补上 section/source 字段。

    溯源规则：图表中 ≥60% 的数值必须能在事实库中找到（容差 3%）。
    特例：饼图/环形图中"其他"类补全份额（100 - 已知份额之和）属于合理推导，视为可溯源。
    """
    if not visuals:
        return [], 0
    fact_numbers = _collect_fact_numbers(facts)
    kept: List[Dict[str, Any]] = []
    dropped = 0
    for visual in visuals:
        if not isinstance(visual, dict) or not str(visual.get("title") or "").strip():
            dropped += 1
            continue
        numbers = _collect_visual_numbers(visual)
        if numbers and fact_numbers:
            visual_type = str(visual.get("type") or "")
            grounded_count = 0
            derived_complement: List[float] = []
            for number in numbers:
                if _is_number_grounded(number, fact_numbers):
                    grounded_count += 1
                else:
                    derived_complement.append(number)
            if derived_complement and visual_type in {"pie", "doughnut"}:
                # 饼图补全份额校验：未匹配值应约等于 100 - 已溯源值之和
                grounded_sum = sum(
                    number for number in numbers if _is_number_grounded(number, fact_numbers)
                )
                expected_complement = 100 - grounded_sum
                still_unmatched = [
                    number
                    for number in derived_complement
                    if abs(number - expected_complement) > max(3.0, abs(expected_complement) * 0.05)
                ]
                grounded_count += len(derived_complement) - len(still_unmatched)
            if grounded_count / len(numbers) < 0.6:
                dropped += 1
                print(f"[WARN] [Deep Research] 图表《{visual.get('title')}》数值无法在事实库溯源，已丢弃")
                continue
        elif numbers and not fact_numbers:
            # 本章无事实但图表带数值：无法溯源，丢弃
            dropped += 1
            continue
        visual = dict(visual)
        visual["section"] = chapter_heading
        if not str(visual.get("source") or "").strip() and facts:
            visual["source"] = facts[0].get("source") or "联网检索"
        kept.append(visual)
    return kept, dropped


# ════════════════════════════════════════
# 阶段五：组装 + 字数兜底深化
# ════════════════════════════════════════

def _document_char_count(data: Dict[str, Any]) -> int:
    total = len(str(data.get("summary") or ""))
    for section in data.get("sections") or []:
        if isinstance(section, dict):
            total += len(str(section.get("content") or ""))
    return total


def _build_data_sources(all_facts: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    sources: List[Dict[str, str]] = []
    seen: set = set()
    for fact in all_facts:
        url = str(fact.get("url") or "").strip()
        key = url or str(fact.get("source") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        sources.append({
            "name": str(fact.get("source") or "联网检索资料").strip() or "联网检索资料",
            "publisher": str(fact.get("source") or "").strip(),
            "date": str(fact.get("date") or "").strip(),
            "url": url,
            "note": str(fact.get("point") or "").strip()[:60],
        })
    return sources[:30]


async def _generate_summary(
    client: httpx.AsyncClient,
    *,
    plan: Dict[str, Any],
    sections: List[Dict[str, Any]],
    vllm_url: str,
    model_id: str,
    reasoning_depth: Optional[str],
    top_p: Optional[float],
) -> str:
    outline = "\n".join(
        f"- {section['heading']}：{str(section.get('content') or '')[:120]}"
        for section in sections
    )
    try:
        text = await _llm_call(
            client,
            vllm_url=vllm_url,
            model_id=model_id,
            messages=[
                {"role": "system", "content": with_no_think_instruction("你是资深行业研究顾问，输出简洁专业的中文摘要，不要任何格式标记。")},
                {"role": "user", "content": f"请根据以下报告《{plan['title']}》的各章节要点，撰写一段 250-400 字的报告摘要，概括核心发现与结论，只输出摘要正文：\n{outline}"},
            ],
            max_tokens=1200,
            reasoning_depth=reasoning_depth,
            temperature=0.4,
            top_p=top_p,
        )
        summary = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()
        return summary[:800]
    except Exception as exc:
        print(f"[WARN] [Deep Research] 摘要生成失败: {exc}")
        return str(plan.get("summary") or "").strip()


async def _deepen_chapter(
    client: httpx.AsyncClient,
    *,
    plan: Dict[str, Any],
    chapter: Dict[str, Any],
    section: Dict[str, Any],
    facts: List[Dict[str, Any]],
    notes: List[str],
    deficit: int,
    time_anchor: Optional[str],
    vllm_url: str,
    model_id: str,
    reasoning_depth: Optional[str],
    temperature: Optional[float],
    top_p: Optional[float],
) -> str:
    facts_block = _format_facts_for_writer(facts, notes)
    current_len = len(str(section.get("content") or ""))
    target_len = current_len + deficit
    prompt_text = f"""你是资深行业研究报告撰写专家。报告《{plan['title']}》的章节《{chapter['heading']}》当前正文约 {current_len} 字，需要深化扩充到不少于 {target_len} 字。

本章写作目标：{chapter.get('goal', '')}

【本章事实清单（可从中选用尚未写入正文的事实）】
{facts_block or '（无）'}

【当前正文】
{section.get('content', '')}

要求：
1. 在当前正文基础上深化：补充数据解读、背景分析、案例细节、趋势研判，与原文风格一致，不得重复原文句子
2. 新增的数值必须来自事实清单，禁止编造
3. 输出完整的新版正文（不是增量），直接输出正文文本，不要任何标记、标题或解释"""
    try:
        text = await _llm_call(
            client,
            vllm_url=vllm_url,
            model_id=model_id,
            messages=[
                {"role": "system", "content": with_no_think_instruction("你是资深行业研究报告撰写专家。")},
                {"role": "user", "content": prompt_text},
            ],
            max_tokens=max(4096, min(int(target_len * 2) + 800, 12000)),
            reasoning_depth=reasoning_depth,
            temperature=temperature,
            top_p=top_p,
        )
        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", str(text)).strip()
        return cleaned
    except Exception as exc:
        print(f"[WARN] [Deep Research] 章节深化失败: {exc}")
        return ""


# ════════════════════════════════════════
# 主流水线
# ════════════════════════════════════════

async def stream_deep_research_document(
    prompt: str,
    *,
    vllm_url: str,
    model_id: str,
    search_engine: Optional[str] = "auto",
    reasoning_depth: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    target_word_count: Optional[int] = None,
    section_count: Optional[int] = None,
) -> AsyncGenerator[str, None]:
    """深度调研文档生成主流水线（流式）。

    产出顺序：[[STATUS]] 进度事件 + 人类可读进度文本（预览区展示），
    最后以 [[STREAM]] final replace 事件切换并输出完整文档 JSON。
    """
    target_words = target_word_count or DEFAULT_TARGET_WORDS
    time_anchor = parse_time_anchor(prompt)
    wants_charts = detect_chart_requirement(prompt)

    def preview(line: str) -> str:
        return f"{line}\n"

    yield build_research_status_event("planning", "正在规划调研大纲与检索策略...")
    yield preview(f"【规划】目标字数约 {target_words} 字" + (f"，数据时间节点 {time_anchor}" if time_anchor else ""))

    async with httpx.AsyncClient(timeout=300.0) as client:
        # ── 阶段一：规划 ──
        plan = await _plan_document(
            client,
            prompt=prompt,
            target_words=target_words,
            section_count=section_count,
            time_anchor=time_anchor,
            wants_charts=wants_charts,
            vllm_url=vllm_url,
            model_id=model_id,
            reasoning_depth=reasoning_depth,
            temperature=temperature,
            top_p=top_p,
        )
        if not plan:
            yield "\n[ERROR] 调研规划失败：模型未能输出有效的章节规划，请重试。"
            return

        chapters = plan["chapters"]
        chapter_budget = max(800, int(target_words / len(chapters)) + 1)
        yield build_research_status_event(
            "plan_done",
            f"大纲规划完成：《{plan['title']}》，共 {len(chapters)} 章，开始逐章检索",
        )
        yield preview(f"【大纲】《{plan['title']}》共 {len(chapters)} 章：")
        for idx, chapter in enumerate(chapters):
            yield preview(f"  {idx + 1}. {chapter['heading']}")

        # ── 阶段二+三：逐章检索与事实提取 ──
        chapter_facts: List[Tuple[List[Dict[str, Any]], List[str]]] = []
        all_facts: List[Dict[str, Any]] = []
        research_enabled = plan.get("needs_web_research", True)

        for idx, chapter in enumerate(chapters):
            facts: List[Dict[str, Any]] = []
            notes: List[str] = []
            if research_enabled and chapter.get("queries"):
                yield build_research_status_event(
                    "researching",
                    f"第 {idx + 1}/{len(chapters)} 章《{chapter['heading']}》：正在检索...",
                )
                queries = _append_year_to_queries(chapter["queries"], time_anchor)
                research = await collect_research_results(
                    queries,
                    search_engine=search_engine,
                    per_query_limit=3,
                    excerpt_limit_per_query=1,
                    max_total=8,
                )
                results = research.get("results") or []
                if results:
                    yield build_research_status_event(
                        "facts",
                        f"第 {idx + 1}/{len(chapters)} 章《{chapter['heading']}》：获得 {len(results)} 条资料，正在提取事实...",
                    )
                    facts, notes = await _extract_chapter_facts(
                        client,
                        chapter=chapter,
                        results=results,
                        time_anchor=time_anchor,
                        vllm_url=vllm_url,
                        model_id=model_id,
                        reasoning_depth=reasoning_depth,
                        top_p=top_p,
                    )
                    yield preview(f"【检索】第 {idx + 1} 章《{chapter['heading']}》：{len(results)} 条资料 → {len(facts)} 条事实")
                else:
                    yield preview(f"【检索】第 {idx + 1} 章《{chapter['heading']}》：未检索到可用资料，将基于通用知识谨慎写作")
            else:
                yield preview(f"【跳过检索】第 {idx + 1} 章《{chapter['heading']}》")
            chapter_facts.append((facts, notes))
            all_facts.extend(facts)

        # ── 阶段四：逐章写作 ──
        sections: List[Dict[str, Any]] = []
        all_visuals: List[Dict[str, Any]] = []
        dropped_visuals = 0

        for idx, chapter in enumerate(chapters):
            facts, notes = chapter_facts[idx]
            yield build_research_status_event(
                "writing",
                f"第 {idx + 1}/{len(chapters)} 章《{chapter['heading']}》：正在写作（不少于 {chapter_budget} 字）...",
            )
            chapter_prompt = _build_chapter_prompt(
                plan=plan,
                chapter_index=idx,
                chapter=chapter,
                facts=facts,
                notes=notes,
                prompt=prompt,
                word_budget=chapter_budget,
                time_anchor=time_anchor,
                wants_charts=wants_charts,
            )
            try:
                raw_output = await _llm_call(
                    client,
                    vllm_url=vllm_url,
                    model_id=model_id,
                    messages=[
                        {"role": "system", "content": with_no_think_instruction("你是资深行业研究报告撰写专家。")},
                        {"role": "user", "content": chapter_prompt},
                    ],
                    max_tokens=max(4096, min(chapter_budget * 2 + 800, 12000)),
                    reasoning_depth=reasoning_depth,
                    temperature=temperature,
                    top_p=top_p,
                )
            except Exception as exc:
                print(f"[ERROR] [Deep Research] 第 {idx + 1} 章写作失败: {exc}")
                raw_output = ""

            content, visuals = _parse_chapter_output(raw_output)
            if not content and raw_output:
                # 模型未遵守分段标记（如输出了纯 JSON）时，用一条格式修正提示重试一次，避免章节被静默跳过
                try:
                    retry_output = await _llm_call(
                        client,
                        vllm_url=vllm_url,
                        model_id=model_id,
                        messages=[
                            {"role": "system", "content": with_no_think_instruction("你是资深行业研究报告撰写专家。")},
                            {"role": "user", "content": chapter_prompt},
                            {"role": "assistant", "content": raw_output[:1500]},
                            {
                                "role": "user",
                                "content": (
                                    "上次输出格式不正确，正文丢失。请重新输出本章内容，严格使用以下格式：\n"
                                    f"{CONTENT_OPEN}\n本章正文（不少于 {chapter_budget} 字）\n"
                                    f"{VISUALS_OPEN}\n[图表 JSON 数组，没有则为 []]\n{OUTPUT_END}"
                                ),
                            },
                        ],
                        max_tokens=max(4096, min(chapter_budget * 2 + 800, 12000)),
                        reasoning_depth=reasoning_depth,
                        temperature=temperature,
                        top_p=top_p,
                    )
                    content, visuals = _parse_chapter_output(retry_output)
                except Exception as exc:
                    print(f"[ERROR] [Deep Research] 第 {idx + 1} 章重试失败: {exc}")
            if not content:
                yield preview(f"【写作】第 {idx + 1} 章《{chapter['heading']}》：输出解析失败，已跳过")
                continue
            kept_visuals, dropped = _filter_grounded_visuals(visuals, facts, chapter["heading"])
            dropped_visuals += dropped
            all_visuals.extend(kept_visuals)
            sections.append({"heading": chapter["heading"], "content": content})
            yield preview(
                f"【写作】第 {idx + 1} 章《{chapter['heading']}》完成：{len(content)} 字"
                + (f"，{len(kept_visuals)} 个图表" if kept_visuals else "")
            )

        if not sections:
            yield "\n[ERROR] 文档生成失败：所有章节均未能产出有效内容，请重试。"
            return

        # ── 阶段五：摘要 + 字数兜底深化 + 组装 ──
        document: Dict[str, Any] = {
            "title": plan["title"],
            "summary": "",
            "sections": sections,
            "visuals": all_visuals,
        }
        current_chars = _document_char_count(document)

        if current_chars < int(target_words * 0.92):
            yield build_research_status_event("deepening", f"当前约 {current_chars} 字，未达目标 {target_words} 字，正在深化章节内容...")
            for round_index in range(3):
                deficits = sorted(
                    (
                        (chapter_budget - len(str(section.get("content") or "")), idx)
                        for idx, section in enumerate(sections)
                    ),
                    key=lambda item: item[0],
                    reverse=True,
                )
                targets = [item for item in deficits if item[0] > 400][:3]
                if not targets:
                    break
                gained_total = 0
                for deficit, idx in targets:
                    facts, notes = chapter_facts[idx]
                    new_content = await _deepen_chapter(
                        client,
                        plan=plan,
                        chapter=chapters[idx],
                        section=sections[idx],
                        facts=facts,
                        notes=notes,
                        deficit=deficit,
                        time_anchor=time_anchor,
                        vllm_url=vllm_url,
                        model_id=model_id,
                        reasoning_depth=reasoning_depth,
                        temperature=temperature,
                        top_p=top_p,
                    )
                    if new_content and len(new_content) > len(str(sections[idx].get("content") or "")) + 200:
                        gained_total += len(new_content) - len(str(sections[idx].get("content") or ""))
                        sections[idx]["content"] = new_content
                        yield preview(f"【深化】第 {idx + 1} 章《{chapters[idx]['heading']}》扩充至 {len(new_content)} 字")
                current_chars = _document_char_count(document)
                if gained_total < 300 or current_chars >= int(target_words * 0.92):
                    break

        yield build_research_status_event("assembling", "正在生成摘要并组装文档...")
        document["summary"] = await _generate_summary(
            client,
            plan=plan,
            sections=sections,
            vllm_url=vllm_url,
            model_id=model_id,
            reasoning_depth=reasoning_depth,
            top_p=top_p,
        )
        document["data_sources"] = _build_data_sources(all_facts)
        final_chars = _document_char_count(document)

        yield build_research_status_event(
            "done",
            f"文档生成完成：{len(sections)} 章，约 {final_chars} 字，{len(all_visuals)} 个图表，{len(document['data_sources'])} 个数据来源",
        )
        yield preview(
            f"【完成】共 {len(sections)} 章 / 约 {final_chars} 字 / {len(all_visuals)} 个图表"
            + (f" / {len(document['data_sources'])} 个来源" if document["data_sources"] else "")
            + (f" / {dropped_visuals} 个无法溯源的图表已丢弃" if dropped_visuals else "")
        )

        final_json = json.dumps(document, ensure_ascii=False, indent=2)
        yield build_stream_event("final", replace=True)
        async for chunk in stream_text_incrementally(final_json):
            yield chunk


__all__ = [
    "detect_chart_requirement",
    "parse_time_anchor",
    "stream_deep_research_document",
]
