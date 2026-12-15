import copy
import json
import re
from pathlib import Path
from typing import Any

from runtime_paths import ensure_data_dir, get_resource_path

TEMPLATES_FILE = ensure_data_dir("report_studio") / "chapter_templates.json"
DEFAULT_TEMPLATES_FILE = get_resource_path("report_studio", "chapter_templates.json")
QUESTION_PREFIX_PATTERN = re.compile(
    r"^\s*(?:(?:问题(?:标题)?)\s*[:：]?\s*)?(?:[Qq]\s*)?(\d{1,3})\s*[、,，.．:：)\]）】]\s*(?!\d)(.*)$"
)
OPTION_LINE_PATTERN = re.compile(r"^\s*[A-HＡ-Ｈ][、,，.．:：)\]）】]\s*")
NOISE_LINE_PATTERN = re.compile(r"^\s*(第?\d+\s*(页|题)?|样本量|有效样本|占比|比例|报告统计)\s*$")
CHART_PLACEHOLDER_PATTERN = re.compile(
    r"(?:【/\s*(?:\d+\s*[、,，.．:：)\]）】]\s*)?图表位置：.+?(?:/)?】|/\s*(?:\d+\s*[、,，.．:：)\]）】]\s*)?图表位置：.+?/?|\[图表[:：]\s*.+?\])",
    re.IGNORECASE,
)
QUESTION_OPTION_ROW_PATTERN = re.compile(r"^\s*\d+\s+(.+?)\s+(\d+)\s+([\d.]+)\s*$")
BRACKETED_SECTION_MARKER_PATTERN = re.compile(r"^[\[\(【].{1,40}[\]\)】]\s*$")

_DEFAULT_SECTIONS = [
    {
        "id": "background",
        "title": "一、调研背景",
        "word_count_range": [800, None],
        "description": "详细围绕调研主题展开背景说明",
        "enabled": True,
        "prompt_template": "请根据原始调研数据报告撰写{section_title}部分的正文内容。\n重要要求：\n1. 严格基于以下原始调研数据中体现的主题展开，不要凭空编造\n2. 从调研主题的必要性背景展开，不要结合具体调研结果数据（结论性内容留到后面章节）\n3. 调研主题必须从下面的原始数据中提取，比如产品名称、调研对象等\n4. 内容要充实丰富，总字数至少1000字（可以超过，不设上限）\n5. 包括调研的行业背景、市场现状、发展趋势等\n6. 语言正式、专业、客观\n7. 可以直接使用加粗（文字）来强调重点\n\n【原始调研数据】\n{data_text}",
    },
    {
        "id": "purpose",
        "title": "二、调研目的",
        "word_count_range": [1300, None],
        "description": "详细阐述调研主题的目的",
        "enabled": True,
        "sub_sections": 5,
        "sub_section_word_min": 200,
        "summary_word_min": 300,
        "prompt_template": "请根据原始调研数据报告撰写{section_title}部分的正文内容。\n重要要求：\n1. 严格基于以下原始调研数据展开，调研主题必须从数据中提取\n2. 内容要充实丰富，总字数至少1000字（可以超过，不设上限）\n3. 综述部分至少300字，概述本次调研的整体目的和意义\n4. 可以分为5-8个小节，每个小节至少250字\n5. 详细阐述调研主题{research_topic}的目的和意义\n6. 每个小节聚焦一个具体的调研目的维度（如：了解市场现状、分析用户需求、评估竞争格局等）\n\n【原始调研数据】\n{data_text}",
    },
    {
        "id": "results",
        "title": "三、调研结果与分析",
        "word_count_range": [200, None],
        "description": "所有问题都要做；提供原始调研结果数据和针对性的数据分析",
        "enabled": True,
        "question_word_min": 550,
        "question_word_max": 700,
        "data_summary_max": 100,
        "discussion_min": 500,
        "prompt_template": "请根据原始调研数据报告文件撰写{section_title}部分的正文内容。\n重要要求：\n不要输出章节标题，只输出正文内容\n总字数不设上限，内容越充实越好\n必须对每个问题都进行单独分析（所有问题都要做，一个都不能少）\n综述部分至少200字，概述本次调研的整体发现\n每个问题都必须严格按以下固定结构输出一次，不能先写示例再重复正式内容，也不能对同一批问题重复生成第二遍：\n- 问题标题\n- 【调研结果数据】\n- 【分析与讨论】\n- 【/图表位置：完整列出该调研问题的内容/】\n重要提醒：\n每个问题都要按照上述格式完整分析，不要遗漏任何问题\n每个问题的分析必须独立、完整，包含标题、原始数据引用、数据分析、图表位置四个部分\n全文只允许覆盖全部问题一轮，禁止在完成最后一个问题后再次从第1题重新开始。",
    },
    {
        "id": "conclusion_suggestion",
        "title": "四、结论与建议",
        "word_count_range": [3000, None],
        "description": "结论1500字以上、建议1500字以上（建议可分5-8个小节）",
        "enabled": True,
        "conclusion_min": 1500,
        "suggestion_min": 1500,
        "suggestion_sub_sections": 5,
        "prompt_template": "请根据原始调研数据报告撰写{section_title}部分的正文内容。\n重要要求：\n1. 严格基于以下原始调研数据展开，所有内容必须与数据相关\n2. 内容要充实丰富，总字数至少2500字（可以超过，不设上限）\n3. 分为两个主要部分：\n【结论】（加上标题，1200字以上）- 基于前面的数据分析总结核心发现，提炼关键洞察和趋势判断\n【建议】（加上标题，1200字以上）- 针对调研发现的问题提出具体、可操作的建议\n4. 可以分小节（5-8个小节），每个建议小节至少300字，要结合实际数据支撑\n\n【原始调研数据】\n{data_text}",
    },
    {
        "id": "summary",
        "title": "五、总结",
        "word_count_range": [1200, None],
        "description": "总体调研总结",
        "enabled": True,
        "prompt_template": "请根据原始调研数据报告，撰写{section_title}部分的正文内容。\n重要要求：\n1. 严格基于以下原始调研数据展开\n2. 内容要充实丰富，字数至少1200字（可以超过，不设上限）\n3. 对整份调研报告进行全面、精炼的总结\n4. 回顾主要发现、核心结论\n5. 展望未来发展趋势\n6. 语言高度概括、有洞察力\n\n【原始调研数据】\n{data_text}",
    },
]


def _normalize_section(section: dict[str, Any]) -> dict[str, Any]:
    normalized = copy.deepcopy(section)
    normalized["enabled"] = bool(normalized.get("enabled", True))
    word_range = normalized.get("word_count_range") or [0, None]
    if not isinstance(word_range, list) or len(word_range) < 2:
        word_range = [0, None]
    normalized["word_count_range"] = [int(word_range[0] or 0), word_range[1]]
    normalized["title"] = str(normalized.get("title", "")).strip()
    normalized["description"] = str(normalized.get("description", "")).strip()
    normalized["prompt_template"] = str(normalized.get("prompt_template", "")).strip()
    return normalized


def _load_template_sections_from_file(file_path: Path) -> list[dict[str, Any]]:
    if not file_path.exists():
        return []
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    sections = data.get("sections") or []
    if not isinstance(sections, list) or not sections:
        return []
    return [_normalize_section(section) for section in sections]


def _persist_template_sections(sections: list[dict[str, Any]]) -> None:
    payload = {"version": "1.0", "sections": sections}
    TEMPLATES_FILE.parent.mkdir(parents=True, exist_ok=True)
    TEMPLATES_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_templates() -> list[dict[str, Any]]:
    user_sections = _load_template_sections_from_file(TEMPLATES_FILE)
    if user_sections:
        return user_sections

    default_sections = _load_template_sections_from_file(DEFAULT_TEMPLATES_FILE)
    if not default_sections:
        default_sections = [_normalize_section(section) for section in _DEFAULT_SECTIONS]

    try:
        # 首次启动或用户模板损坏时，将默认模板落盘到用户数据目录，
        # 避免安装环境后续再依赖资源目录读取。
        _persist_template_sections(default_sections)
    except Exception:
        pass
    return default_sections


def save_templates(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized_sections = [_normalize_section(section) for section in sections]
    _persist_template_sections(normalized_sections)
    return normalized_sections


def get_section(section_id: str) -> dict[str, Any] | None:
    for section in load_templates():
        if section.get("id") == section_id:
            return section
    return None


def get_system_prompt() -> str:
    return """你是一个专业的市场调研分析师，擅长撰写高质量的调研分析报告。

你的任务是：根据用户提供的调研数据，按照指定的章节结构和要求，生成专业、客观、深入的报告内容。

重要规则：
- 绝对不要输出章节标题（如“一、调研背景”“二、调研目的”等）
- 只输出正文内容，章节标题由程序统一添加
- 可以使用加粗（**文字**）来强调重点
- 所有分析必须基于用户给出的原始调研数据或联网补充资料
- 不要使用 emoji 或无关说明

输出要求：
- 使用 Markdown 格式
- 段落清晰，必要时使用小标题和列表
- 语言正式、专业、客观
- 避免空泛总结，尽量结合数据细节展开"""


def build_prompt(
    section: dict[str, Any],
    research_topic: str,
    data_text: str,
    charts: list[dict[str, Any]] | None = None,
    questions: list[str] | None = None,
    analysis_plan: str = "",
    custom_template: str | None = None,
) -> str:
    charts = charts or []
    questions = questions or []
    min_words, max_words = section.get("word_count_range", [0, None])
    charts_info = build_charts_info(charts, questions)
    questions_text = format_questions_list(questions)

    # 始终附带足够的原始数据上下文，避免模板未引用 {data_text} 时脱离主数据写作。
    truncated_data = data_text[:12000] + ("…" if len(data_text) > 12000 else "")

    format_params = {
        "section_title": section.get("title", ""),
        "research_topic": research_topic or "本次调研",
        "data_text": truncated_data or "（暂无调研数据）",
        "charts_info": charts_info or "（暂无图表）",
        "questions_list": questions_text,
        "min_words": min_words,
        "max_words": max_words if max_words is not None else "不限",
        "sub_sections": section.get("sub_sections", 5),
        "sub_section_word_min": section.get("sub_section_word_min", 200),
        "summary_word_min": section.get("summary_word_min", 300),
        "question_word_min": section.get("question_word_min", 550),
        "question_word_max": section.get("question_word_max", 700),
        "data_summary_max": section.get("data_summary_max", 100),
        "discussion_min": section.get("discussion_min", 500),
        "conclusion_min": section.get("conclusion_min", 1500),
        "suggestion_min": section.get("suggestion_min", 1500),
        "suggestion_sub_sections": section.get("suggestion_sub_sections", 5),
        "analysis_plan": f"\n\n【AI 分析报告规划】\n{analysis_plan}" if analysis_plan else "",
    }
    template = custom_template if custom_template is not None else section.get("prompt_template", "")

    mandatory_prefix = "=== 重要要求 ===\n"
    mandatory_prefix += "1. 所有内容必须严格基于以下【原始调研数据】展开\n"
    mandatory_prefix += "2. 当前唯一允许使用的主题锚点，是主数据文件对应的调研主题，不要泛化到其他行业或宏观经济套话\n"
    mandatory_prefix += "3. 产品名称、药品名称、患者对象、问卷主题等必须从原始数据或文件主题中提取，不要凭空编造\n"
    mandatory_prefix += "4. 如果是背景/目的等章节，虽然不直接使用结果数据，但必须围绕数据中体现的具体主题展开\n\n"

    prompt = mandatory_prefix + template.format(**format_params)
    prompt += (
        "\n\n=== 固定上下文（必须使用）===\n"
        f"【文件主题】\n{research_topic or '本次调研'}\n\n"
        f"【原始调研数据】\n{truncated_data or '（暂无调研数据）'}\n\n"
        f"【调研问题列表】\n{questions_text}\n\n"
        f"【可用图表】\n{charts_info or '（暂无图表）'}"
    )

    if section.get("id") == "results":
        prompt += build_results_section_requirements(
            questions=questions,
            charts=charts,
            data_text=data_text,
            question_word_min=int(section.get("question_word_min", 550) or 550),
            question_word_max=section.get("question_word_max"),
            data_summary_max=int(section.get("data_summary_max", 100) or 100),
            discussion_min=int(section.get("discussion_min", 500) or 500),
            analysis_plan=analysis_plan,
        )
    return prompt


def build_charts_info(charts: list[dict[str, Any]], questions: list[str] | None = None) -> str:
    if not charts:
        return ""
    lines: list[str] = []
    for index, chart in enumerate(charts[:30], start=1):
        title = _resolve_chart_reference_title(chart, questions or [], index)
        page = chart.get("page_num")
        page_text = f"（第{page}页）" if page else ""
        lines.append(f"{index}. {title}{page_text}")
    return "\n".join(lines)


def extract_questions_from_text(text: str) -> list[str]:
    if not text:
        return []

    lines = [raw_line.strip() for raw_line in text.splitlines()]
    report_stats_index = next((index for index, line in enumerate(lines) if "报告统计" in line), None)

    primary_scope = lines[:report_stats_index] if report_stats_index is not None else lines
    for scope in (primary_scope, lines):
        for extractor in (
            _extract_question_blocks,
            _extract_questions_from_summary_lines,
            _extract_questions_from_title_blocks,
        ):
            questions = extractor(scope)
            if questions:
                return questions
    return []


def _strip_question_prefix(text: str) -> str:
    matched = QUESTION_PREFIX_PATTERN.match((text or "").strip())
    if not matched:
        return _clean_question_text(text)
    return _clean_question_text(matched.group(2))


def _build_question_number_map(questions: list[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    if not questions:
        return mapping
    for index, question in enumerate(questions, start=1):
        number, content = _normalize_question_item(question, index)
        if number and content:
            mapping[number] = content
    return mapping


def _normalize_question_item(question: str, fallback_number: int) -> tuple[int, str]:
    number = _extract_question_number_from_text(question) or fallback_number
    content = _strip_question_prefix(question)
    return number, content


def format_questions_list(questions: list[str]) -> str:
    if not questions:
        return "（请从调研数据中自行识别所有问题）"
    lines: list[str] = []
    for index, question in enumerate(questions[:50], start=1):
        number, content = _normalize_question_item(question, index)
        if content:
            lines.append(f"{number}. {content}")
    return "\n".join(lines)


def build_results_section_requirements(
    *,
    questions: list[str] | None,
    charts: list[dict[str, Any]] | None,
    data_text: str,
    question_word_min: int,
    question_word_max: int | None,
    data_summary_max: int,
    discussion_min: int,
    analysis_plan: str = "",
) -> str:
    question_text = format_questions_list(questions or [])
    charts_info = build_charts_info(charts or [], questions or []) or "（暂无图表，可根据问题名称保留占位标记）"
    data_excerpts = build_results_question_data_excerpts(data_text, questions or [])
    question_word_text = (
        f"{question_word_min}-{question_word_max}字" if question_word_max else f"{question_word_min}字以上"
    )
    block = f"""

【第三章强制生成规则】
你正在生成“调研结果与分析”章节，以下要求必须全部满足：

1. 必须先写一段至少 200 字的整体综述，概述本次调研的核心发现。
2. 必须覆盖下面列出的每一个调研问题，一个都不能漏。
3. 每个问题必须严格使用以下四段结构，顺序不可改变：
   1）问题标题：直接写完整问题内容，保留编号更好
   2）【调研结果数据】：控制在 {data_summary_max} 字以内，只概括关键数据和统计结果
   3）【分析与讨论】：至少 {discussion_min} 字，深入解释趋势、原因、含义、对业务的启示
   4）【/图表位置：完整问题内容/】：保留这一行占位，用完整问题内容作为图表匹配依据
4. 每个问题的整体分析建议达到 {question_word_text}，内容宁可更充分，不要过短。
5. 任何百分比、样本量、统计数值必须与“原始数据逐题摘录”完全一致（包含小数位），禁止改写或自行推算不同结果。
6. 不要虚构不存在的问题；问题名称必须优先来自下方“调研问题列表”。
6. 如果某个问题暂时没有可用图表，也仍然保留 `【/图表位置：完整问题内容/】` 占位，导出阶段会自动尝试匹配。
7. “可用图表列表”仅用于辅助匹配图表，绝不能直接照抄其中的截断标题作为问题标题；若二者不一致，以“调研问题列表”为准。

【调研问题列表】
{question_text}

{data_excerpts}

【可用图表列表】
{charts_info}
"""
    return block


def _extract_question_blocks(lines: list[str]) -> list[str]:
    questions: list[str] = []
    seen_numbers: set[int] = set()
    current_number: int | None = None
    current_parts: list[str] = []

    def flush_current() -> None:
        nonlocal current_number, current_parts
        if current_number is None:
            return
        merged = _clean_question_text(" ".join(part for part in current_parts if part).strip())
        if merged and current_number not in seen_numbers:
            seen_numbers.add(current_number)
            questions.append(f"{current_number}、{merged}")
        current_number = None
        current_parts = []

    for line in lines:
        if not line or NOISE_LINE_PATTERN.match(line):
            continue

        matched = QUESTION_PREFIX_PATTERN.match(line)
        if matched:
            flush_current()
            current_number = int(matched.group(1))
            initial_text = _clean_question_text(matched.group(2))
            current_parts = [initial_text] if initial_text else []
            continue

        if current_number is not None and _should_append_to_question(line):
            current_parts.append(line)
            continue

        if current_number is not None and current_parts:
            flush_current()

    flush_current()
    return questions


def _should_append_to_question(line: str) -> bool:
    value = line.strip()
    if not value:
        return False
    if QUESTION_PREFIX_PATTERN.match(value):
        return False
    if OPTION_LINE_PATTERN.match(value):
        return False
    if NOISE_LINE_PATTERN.match(value):
        return False
    if len(value) > 120:
        return False
    if re.search(r"(有效样本|样本量|统计|百分比|占比|比例)", value) and any(ch.isdigit() for ch in value):
        return False
    if re.fullmatch(r"[\d\s%./-]+", value):
        return False
    return True


def _clean_question_text(text: str) -> str:
    value = (text or "").strip()
    if not value:
        return ""
    value = value.replace("\n", " ")
    value = re.sub(r"\s*/\s*\d+\s*$", "", value).strip()
    value = re.sub(r"（\s*第?\d+\s*页\s*）$", "", value).strip()
    value = re.sub(r"[（(]\s*(单选题|多选题|填空题|排序题|矩阵题)\s*[)）]\s*$", "", value).strip()
    value = re.sub(r"^针对于", "", value).strip()
    value = re.sub(r"\s*这(?:一|次)调研.*$", "", value).strip()
    value = re.sub(r"^[：:、,，.．\-\s]+", "", value).strip()
    value = re.sub(r"\b([A-Za-z])\s+([0-9]+)\b", r"\1\2", value)
    value = re.sub(r"\b([0-9]+)\s+([A-Za-z])\b", r"\1\2", value)
    value = re.sub(r"\s+([？?：:；;，。,.)）】])", r"\1", value)
    value = re.sub(r"([（(【])\s+", r"\1", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def _extract_questions_from_summary_lines(lines: list[str]) -> list[str]:
    questions: list[str] = []
    seen: set[str] = set()
    for block in _split_summary_blocks(lines):
        normalized_block = re.sub(r"\s+", " ", block).strip()
        if not normalized_block:
            continue
        matched = re.search(r"针对于\s*(.+?)\s*这\s*(?:一|次)\s*调\s*研", normalized_block)
        if not matched:
            continue
        cleaned = _clean_question_text(matched.group(1))
        if not cleaned:
            continue
        normalized = re.sub(r"\s+", "", cleaned)
        if normalized in seen:
            continue
        seen.add(normalized)
        questions.append(cleaned)
    return questions


def _split_summary_blocks(lines: list[str]) -> list[str]:
    blocks: list[str] = []
    current_parts: list[str] = []
    collecting = False

    def flush_current() -> None:
        nonlocal current_parts, collecting
        merged = " ".join(part for part in current_parts if part).strip()
        if merged:
            blocks.append(merged)
        current_parts = []
        collecting = False

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        if "针对于" in line:
            if collecting and current_parts:
                flush_current()
            collecting = True
            current_parts = [line]
            if ";" in line:
                flush_current()
            continue

        if not collecting:
            continue

        if re.fullmatch(r"\d+\s*/\s*\d+", line):
            flush_current()
            continue

        current_parts.append(line)
        if ";" in line:
            flush_current()

    if collecting and current_parts:
        flush_current()

    return blocks


def _extract_questions_from_title_blocks(lines: list[str]) -> list[str]:
    questions: list[str] = []
    seen: set[str] = set()
    for index, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or "单选题" not in line and "多选题" not in line and "填空题" not in line:
            continue
        if "序号 选项名称" in line or "针对于" in line:
            continue
        candidate = line
        if index + 1 < len(lines):
            next_line = lines[index + 1].strip()
            if re.fullmatch(r"\d+\s+[A-Za-z0-9][A-Za-z0-9\s/+-]*", next_line):
                suffix = re.sub(r"^\d+\s*", "", next_line).strip()
                if suffix:
                    candidate = f"{candidate} {suffix}"
        cleaned = _clean_question_text(candidate)
        if not cleaned:
            continue
        normalized = re.sub(r"\s+", "", cleaned)
        if normalized in seen:
            continue
        seen.add(normalized)
        questions.append(cleaned)
    return questions


def _extract_question_number_from_text(text: str) -> int | None:
    matched = QUESTION_PREFIX_PATTERN.match((text or "").strip())
    if not matched:
        return None
    try:
        return int(matched.group(1))
    except Exception:
        return None


def _looks_like_truncated_chart_title(title: str, question: str) -> bool:
    clean_title = _clean_question_text(re.sub(r"^\s*(?:[Qq]\s*)?\d{1,3}\s*[、,，.．:：)\]）】]\s*", "", title or ""))
    clean_question = _clean_question_text(question)
    if not clean_title:
        return True
    if len(clean_title) <= 6:
        return True
    if "?" in clean_title or "？" in clean_title:
        return True
    if clean_question and clean_title not in clean_question and len(clean_title) < max(8, int(len(clean_question) * 0.45)):
        return True
    return False


def _resolve_chart_reference_title(chart: dict[str, Any], questions: list[str], index: int) -> str:
    raw_title = str(chart.get("raw_title") or "").strip()
    title = str(chart.get("title") or raw_title or chart.get("filename") or f"图表{index}").strip()
    question_number = _extract_question_number_from_text(raw_title) or _extract_question_number_from_text(title)
    question_map = _build_question_number_map(questions)
    if question_number and question_number in question_map:
        mapped_question = _clean_question_text(question_map.get(question_number) or "")
        if mapped_question and _looks_like_truncated_chart_title(title or raw_title, mapped_question):
            return f"{question_number}、{mapped_question}"
    return title


def _normalize_question_compare_text(text: str) -> str:
    value = _clean_question_text(text)
    if not value:
        return ""
    value = re.sub(r"[\W_]+", "", value, flags=re.UNICODE)
    return value.lower()


def _looks_like_same_question_title(candidate: str, canonical: str) -> bool:
    candidate_normalized = _normalize_question_compare_text(candidate)
    canonical_normalized = _normalize_question_compare_text(canonical)
    if not candidate_normalized or not canonical_normalized:
        return False
    if candidate_normalized == canonical_normalized:
        return True
    shorter, longer = sorted((candidate_normalized, canonical_normalized), key=len)
    if len(shorter) < 4:
        return False
    return shorter in longer


def _looks_like_results_block_marker(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    if CHART_PLACEHOLDER_PATTERN.search(stripped):
        return True
    return bool(BRACKETED_SECTION_MARKER_PATTERN.match(stripped))


def _is_results_question_header(
    lines: list[str],
    index: int,
    question_map: dict[int, str] | None = None,
) -> bool:
    header = (lines[index] or "").strip()
    matched = QUESTION_PREFIX_PATTERN.match(header)
    if not matched:
        return False

    try:
        question_number = int(matched.group(1))
    except Exception:
        return False

    header_title = _clean_question_text(matched.group(2))
    canonical_title = _clean_question_text((question_map or {}).get(question_number) or "")
    marker_count = 0
    lookahead_limit = min(len(lines), index + 8)
    for offset in range(index + 1, lookahead_limit):
        if _looks_like_results_block_marker(lines[offset]):
            marker_count += 1

    if canonical_title:
        if header_title:
            return _looks_like_same_question_title(header_title, canonical_title)
        return marker_count >= 2

    return marker_count >= 2


def _find_results_question_indexes(lines: list[str], questions: list[str] | None = None) -> list[int]:
    question_map = _build_question_number_map(questions or [])
    return [
        index
        for index, _line in enumerate(lines)
        if _is_results_question_header(lines, index, question_map)
    ]


def _extract_results_question_blocks(
    content: str,
    questions: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not content.strip():
        return []
    lines = content.splitlines()
    question_indexes = _find_results_question_indexes(lines, questions)
    if not question_indexes:
        return []

    question_map = _build_question_number_map(questions or [])
    blocks: list[dict[str, Any]] = []
    for block_index, start in enumerate(question_indexes):
        end = question_indexes[block_index + 1] if block_index + 1 < len(question_indexes) else len(lines)
        block_lines = list(lines[start:end])
        header = block_lines[0].strip() if block_lines else ""
        matched = QUESTION_PREFIX_PATTERN.match(header)
        if not matched:
            continue
        try:
            question_number = int(matched.group(1))
        except Exception:
            continue
        header_title = _clean_question_text(matched.group(2))
        canonical_question = _clean_question_text(question_map.get(question_number) or "") or header_title
        blocks.append(
            {
                "number": question_number,
                "question": canonical_question,
                "lines": block_lines,
                "start": start,
                "end": end,
            }
        )
    return blocks


def extract_results_question_analyses(
    content: str,
    questions: list[str] | None = None,
) -> dict[int, str]:
    analyses: dict[int, str] = {}
    for block in _extract_results_question_blocks(content, questions):
        block_lines = list(block["lines"])
        analysis_marker_index = next(
            (index for index, line in enumerate(block_lines) if line.strip().startswith("【分析与讨论】")),
            None,
        )
        if analysis_marker_index is None:
            continue
        placeholder_index = next(
            (index for index, line in enumerate(block_lines) if CHART_PLACEHOLDER_PATTERN.search(line.strip())),
            None,
        )
        analysis_lines = block_lines[analysis_marker_index + 1 : placeholder_index]
        analysis_text = "\n".join(line for line in analysis_lines if line.strip()).strip()
        if analysis_text:
            analyses[int(block["number"])] = analysis_text
    return analyses


def find_results_questions_missing_analysis(
    content: str,
    questions: list[str] | None = None,
) -> list[dict[str, Any]]:
    existing = extract_results_question_analyses(content, questions)
    missing: list[dict[str, Any]] = []
    for block in _extract_results_question_blocks(content, questions):
        number = int(block["number"])
        if existing.get(number):
            continue
        missing.append({"number": number, "question": str(block["question"])})
    return missing


def append_missing_results_question_blocks(
    content: str,
    questions: list[str] | None = None,
) -> str:
    normalized_content = (content or "").strip()
    normalized_questions = [str(question or "").strip() for question in questions or [] if str(question or "").strip()]
    if not normalized_questions:
        return normalized_content

    existing_numbers = {int(block["number"]) for block in _extract_results_question_blocks(normalized_content, questions)}
    appended_lines: list[str] = []
    for index, question in enumerate(normalized_questions, start=1):
        number, title = _normalize_question_item(question, index)
        if not title or number in existing_numbers:
            continue
        if appended_lines:
            appended_lines.append("")
        appended_lines.extend(
            [
                f"{number}、{title}",
                "【调研结果数据】",
                "【分析与讨论】",
                f"【/图表位置：{title}/】",
            ]
        )

    if not appended_lines:
        return normalized_content

    appended_content = "\n".join(appended_lines).strip()
    if not normalized_content:
        return appended_content
    return f"{normalized_content}\n\n{appended_content}".strip()


def merge_results_question_analyses(
    content: str,
    analysis_map: dict[int, str],
    questions: list[str] | None = None,
) -> str:
    if not content.strip() or not analysis_map:
        return content.strip()

    lines = content.splitlines()
    question_indexes = _find_results_question_indexes(lines, questions)
    if not question_indexes:
        return content.strip()

    rebuilt: list[str] = lines[: question_indexes[0]]
    for block_index, start in enumerate(question_indexes):
        end = question_indexes[block_index + 1] if block_index + 1 < len(question_indexes) else len(lines)
        block_lines = list(lines[start:end])
        header = block_lines[0].strip() if block_lines else ""
        matched = QUESTION_PREFIX_PATTERN.match(header)
        if not matched:
            rebuilt.extend(block_lines)
            continue

        try:
            question_number = int(matched.group(1))
        except Exception:
            rebuilt.extend(block_lines)
            continue

        analysis_text = (analysis_map.get(question_number) or "").strip()
        if not analysis_text:
            rebuilt.extend(block_lines)
            continue

        analysis_lines = analysis_text.splitlines()
        analysis_marker_index = next(
            (index for index, line in enumerate(block_lines) if line.strip().startswith("【分析与讨论】")),
            None,
        )
        placeholder_index = next(
            (index for index, line in enumerate(block_lines) if CHART_PLACEHOLDER_PATTERN.search(line.strip())),
            None,
        )

        if analysis_marker_index is None:
            insert_at = placeholder_index if placeholder_index is not None else len(block_lines)
            block_lines = block_lines[:insert_at] + ["【分析与讨论】", *analysis_lines, ""] + block_lines[insert_at:]
        else:
            suffix = block_lines[placeholder_index:] if placeholder_index is not None else []
            block_lines = block_lines[: analysis_marker_index + 1] + analysis_lines + [""] + suffix

        rebuilt.extend(block_lines)

    return "\n".join(rebuilt).strip()


def ensure_results_placeholders(content: str, questions: list[str] | None = None) -> str:
    if not content.strip():
        return content.strip()

    lines = content.splitlines()
    question_indexes = _find_results_question_indexes(lines, questions)
    if not question_indexes:
        return content.strip()

    question_map = _build_question_number_map(questions or [])
    rebuilt: list[str] = lines[: question_indexes[0]]
    for block_index, start in enumerate(question_indexes):
        end = question_indexes[block_index + 1] if block_index + 1 < len(question_indexes) else len(lines)
        block_lines = list(lines[start:end])
        if not any(CHART_PLACEHOLDER_PATTERN.search(line.strip()) for line in block_lines):
            header = block_lines[0].strip() if block_lines else ""
            matched = QUESTION_PREFIX_PATTERN.match(header)
            question_number = int(matched.group(1)) if matched else None
            header_title = _clean_question_text(matched.group(2)) if matched else ""
            canonical_question = ""
            if question_number:
                canonical_question = _clean_question_text(question_map.get(question_number) or "")
            if not canonical_question:
                canonical_question = header_title
            if canonical_question:
                while block_lines and not block_lines[-1].strip():
                    block_lines.pop()
                if block_lines:
                    block_lines.append("")
                block_lines.append(f"【/图表位置：{canonical_question}/】")
                block_lines.append("")
        rebuilt.extend(block_lines)

    return "\n".join(rebuilt).strip()


def _extract_question_data_blocks(text: str) -> dict[int, str]:
    if not text:
        return {}
    lines = [raw_line.rstrip() for raw_line in text.splitlines()]
    report_stats_index = next((index for index, line in enumerate(lines) if "报告统计" in line), None)
    scope = lines[:report_stats_index] if report_stats_index is not None else lines
    blocks: dict[int, list[str]] = {}
    current_number: int | None = None
    previous_non_empty = ""
    for raw_line in scope:
        line = raw_line.strip()
        if not line:
            continue
        matched = QUESTION_PREFIX_PATTERN.match(line)
        if matched:
            try:
                current_number = int(matched.group(1))
            except Exception:
                current_number = None
            blocks.setdefault(current_number or -1, [])
            previous_non_empty = line
            continue
        if re.fullmatch(r"\d{1,3}", line):
            previous_title = previous_non_empty.strip()
            if (
                previous_title
                and "序号" not in previous_title
                and "选项名称" not in previous_title
                and any(keyword in previous_title for keyword in ("单选", "多选", "填空", "排序", "矩阵", "您的", "您对", "若"))
            ):
                try:
                    current_number = int(line)
                except Exception:
                    current_number = None
                blocks.setdefault(current_number or -1, [])
                previous_non_empty = line
                continue
            continue
        if (
            current_number is not None
            and ("单选题" in line or "多选题" in line or "填空题" in line or line.endswith("（单选") or line.endswith("(单选"))
            and "序号" not in line
            and "选项名称" not in line
        ):
            previous_non_empty = line
            current_number = None
            continue
        if current_number is not None:
            blocks.setdefault(current_number, []).append(raw_line)
        previous_non_empty = line
    normalized: dict[int, str] = {}
    for number, parts in blocks.items():
        if number <= 0:
            continue
        merged = "\n".join(part for part in parts if str(part).strip()).strip()
        if merged:
            normalized[number] = merged
    return normalized


def _extract_question_option_rows(block: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if not block:
        return rows
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line or "序号" in line or "选项名称" in line:
            continue
        matched = QUESTION_OPTION_ROW_PATTERN.match(line)
        if not matched:
            continue
        label = _clean_question_text(matched.group(1))
        count = matched.group(2).strip()
        percent = matched.group(3).strip()
        if not label or not count or not percent:
            continue
        rows.append(
            {
                "label": label,
                "count": count,
                "percent": percent,
            }
        )
    return rows


def build_results_data_summary_map(data_text: str, questions: list[str]) -> dict[int, str]:
    blocks = _extract_question_data_blocks(data_text)
    question_map = _build_question_number_map(questions)
    summaries: dict[int, str] = {}
    for number in sorted(question_map.keys()):
        block = blocks.get(number, "")
        option_rows = _extract_question_option_rows(block)
        if not option_rows:
            continue
        option_text = "，".join(
            f"{row['label']}{row['count']}人（{row['percent']}%）" for row in option_rows
        )
        summaries[number] = f"本题原始数据为：{option_text}。"
    return summaries


def build_results_question_context_map(data_text: str, questions: list[str]) -> dict[int, dict[str, str]]:
    blocks = _extract_question_data_blocks(data_text)
    question_map = _build_question_number_map(questions)
    summary_map = build_results_data_summary_map(data_text, questions)
    contexts: dict[int, dict[str, str]] = {}
    for number in sorted(question_map.keys()):
        excerpt = str(blocks.get(number) or "").strip()
        contexts[number] = {
            "question": _clean_question_text(question_map.get(number) or ""),
            "summary": str(summary_map.get(number) or "").strip(),
            "excerpt": excerpt,
        }
    return contexts


def build_results_question_data_excerpts(data_text: str, questions: list[str]) -> str:
    blocks = _extract_question_data_blocks(data_text)
    if not blocks:
        return ""
    question_map = _build_question_number_map(questions)
    if not question_map:
        return ""
    lines: list[str] = []
    lines.append("【原始数据逐题摘录】")
    lines.append("以下片段直接截取自原始调研数据，第三章引用的任何数值必须与此完全一致。")
    for number in sorted(question_map.keys()):
        excerpt = blocks.get(number)
        if not excerpt:
            continue
        trimmed = excerpt.strip()
        if len(trimmed) > 900:
            trimmed = trimmed[:900].rstrip() + "…"
        lines.append(f"\n{number}. {_clean_question_text(question_map[number])}")
        lines.append(trimmed)
    return "\n".join(lines).strip()


def enforce_results_data_consistency(content: str, data_text: str, questions: list[str] | None = None) -> str:
    if not content.strip():
        return content.strip()

    lines = content.splitlines()
    question_indexes = _find_results_question_indexes(lines, questions)
    if not question_indexes:
        return content.strip()

    data_summary_map = build_results_data_summary_map(data_text, questions or [])
    if not data_summary_map:
        return content.strip()

    rebuilt: list[str] = lines[: question_indexes[0]]
    for block_index, start in enumerate(question_indexes):
        end = question_indexes[block_index + 1] if block_index + 1 < len(question_indexes) else len(lines)
        block_lines = list(lines[start:end])
        header = block_lines[0].strip() if block_lines else ""
        matched = QUESTION_PREFIX_PATTERN.match(header)
        if not matched:
            rebuilt.extend(block_lines)
            continue

        try:
            question_number = int(matched.group(1))
        except Exception:
            rebuilt.extend(block_lines)
            continue

        canonical_summary = data_summary_map.get(question_number)
        if not canonical_summary:
            rebuilt.extend(block_lines)
            continue

        data_marker_index = next(
            (index for index, line in enumerate(block_lines) if line.strip().startswith("【调研结果数据】")),
            None,
        )
        analysis_marker_index = next(
            (index for index, line in enumerate(block_lines) if line.strip().startswith("【分析与讨论】")),
            None,
        )

        if data_marker_index is None:
            insert_at = 1
            if analysis_marker_index is not None:
                block_lines = (
                    block_lines[:insert_at]
                    + ["【调研结果数据】", canonical_summary, ""]
                    + block_lines[insert_at:]
                )
            else:
                block_lines = block_lines + ["", "【调研结果数据】", canonical_summary]
        else:
            prefix = block_lines[: data_marker_index + 1]
            if analysis_marker_index is not None:
                suffix = block_lines[analysis_marker_index:]
                block_lines = prefix + [canonical_summary, ""] + suffix
            else:
                trailing_lines = block_lines[data_marker_index + 1 :]
                trailing_non_empty = [line for line in trailing_lines if line.strip()]
                if trailing_non_empty:
                    block_lines = prefix + [canonical_summary, "", "【分析与讨论】"] + trailing_lines
                else:
                    block_lines = prefix + [canonical_summary, ""]

        rebuilt.extend(block_lines)

    return "\n".join(rebuilt).strip()


def dedupe_results_question_blocks(content: str, questions: list[str] | None = None) -> str:
    if not content.strip():
        return content.strip()

    lines = content.splitlines()
    question_indexes = _find_results_question_indexes(lines, questions)
    if not question_indexes:
        return content.strip()

    rebuilt: list[str] = lines[: question_indexes[0]]
    seen_numbers: set[int] = set()

    for block_index, start in enumerate(question_indexes):
        end = question_indexes[block_index + 1] if block_index + 1 < len(question_indexes) else len(lines)
        block_lines = list(lines[start:end])
        header = block_lines[0].strip() if block_lines else ""
        matched = QUESTION_PREFIX_PATTERN.match(header)
        if not matched:
            rebuilt.extend(block_lines)
            continue

        question_number = int(matched.group(1))
        if question_number in seen_numbers:
            continue

        seen_numbers.add(question_number)
        rebuilt.extend(block_lines)

    return "\n".join(rebuilt).strip()


def get_report_structure_summary(sections: list[dict[str, Any]] | None = None) -> str:
    lines = ["固定报告结构："]
    for section in sections or load_templates():
        min_w, max_w = section.get("word_count_range", [0, None])
        word_info = f"{min_w}字以上" if not max_w else f"{min_w}-{max_w}字"
        lines.append(f"{section.get('title', '未命名章节')} | 字数要求：{word_info} | {section.get('description', '')}")
    return "\n".join(lines)


def build_analysis_plan_prompt(
    *,
    report_title: str,
    data_text: str,
    sections: list[dict[str, Any]] | None = None,
) -> str:
    template_summary = get_report_structure_summary(sections)
    return f"""请仔细阅读以下调研报告模板和原始调研数据，完成两项任务：

【任务一】提取调研问题
从原始调研数据中提取所有编号的调研问题，完整列出每个问题的标题。

【任务二】分析生成需求
根据模板要求和调研数据，为后续报告生成提供详细指导。

【调研报告模板】
{template_summary}

【调研主题】
{report_title or '本次调研'}

【原始调研数据（完整）】
{data_text or '（暂无调研数据）'}

请输出以下分析报告规划：

## 一、调研问题列表
列出所有从原始数据中提取到的编号问题。

## 二、各章节写作要点
针对模板中的每个章节，详细说明：
- 该章节需要涵盖的核心内容
- 哪些调研数据可以用于支撑论述
- 需要注意的关键点

## 三、数据来源映射
明确指出每部分数据将用于哪个章节的论述。

重要：只输出分析规划，不要生成报告正文内容。"""


def count_total_chars(text: str) -> int:
    clean_text = re.sub(r"[#*_\[\]()~>`]", "", text or "")
    return len(clean_text.strip())


def get_ai_quality_check_prompt(section: dict[str, Any], content: str, questions_list: list[str] | None = None) -> str:
    min_words, _ = section.get("word_count_range", [0, None])
    check_requirements = f"""请作为质检专家，对以下报告章节内容进行严格的质量检查。

【章节要求】
- 章节标题：{section.get('title', '')}
- 字数要求：至少 {min_words} 字（可以超过，不设上限）
- 具体要求：{section.get('description', '无特殊要求')}
"""

    section_id = section.get("id")
    if section_id == "purpose":
        check_requirements += f"""- 必须分为 {section.get('sub_sections', 5)} 个小节（5-8 个均可）
- 综述部分至少 {section.get('summary_word_min', 300)} 字
- 每个小节至少 {section.get('sub_section_word_min', 200)} 字"""
    elif section_id == "results":
        check_requirements += f"""- 综述部分至少 {min_words} 字
- 必须对每个问题进行单独分析（所有问题都要做，一个都不能少）
- 对每个问题的分析必须包含四个部分：
  1. 原始问题
  2. 调研结果数据（100字以内）
  3. 分析与讨论（500字以上）
  4. 原图表引用
- 图表引用必须采用 `【/图表位置：问题名称/】` 或兼容格式
- 必须逐一核对每个问题是否都有对应分析
"""
        if questions_list:
            check_requirements += f"\n【待检查的问题列表】（共 {len(questions_list)} 个问题）\n"
            for index, question in enumerate(questions_list[:30], start=1):
                check_requirements += f"{index}. {question}\n"
    elif section_id == "conclusion_suggestion":
        check_requirements += f"""- 结论部分至少 {section.get('conclusion_min', 1500)} 字
- 建议部分至少 {section.get('suggestion_min', 1500)} 字，分 {section.get('suggestion_sub_sections', 5)} 个小节（5-8 个）"""

    check_requirements += f"""

【待检查内容】
{content}

请严格按照以下格式输出检查结果：

## 一、字数统计
当前总字数：XXX 字（要求至少 {min_words} 字）
[达标/不达标]

## 二、结构检查
[列出所有结构要求，逐项检查是否满足]

## 三、内容质量检查
[检查内容的专业性、逻辑性、数据支撑等]

## 四、最终结论
- 通过：如果所有内容都符合要求
- 不通过：如果有任何一项不符合要求

## 五、修改建议（仅在不通过时提供）
[列出具体的修改建议和需要补充的内容]

重要：请客观公正地检查，不要放水。如果内容不达标，必须明确指出问题所在。"""
    return check_requirements


def generate_retry_prompt(
    section: dict[str, Any],
    issues: list[str],
    original_data_text: str,
    charts: list[dict[str, Any]] | None = None,
    questions: list[str] | None = None,
    analysis_plan: str = "",
) -> str:
    issue_lines = "\n".join(f"{index}. {issue}" for index, issue in enumerate(issues, start=1))
    question_text = format_questions_list(questions or [])
    charts_info = build_charts_info(charts or []) or "（暂无图表）"
    retry_template = f"""你之前生成的【{section.get('title', '')}】内容未通过质量检查，请根据以下质检专家的反馈重新生成。

重要要求：
1. 不要输出章节标题，只输出正文内容
2. 必须解决以下所有问题：

【质检专家指出的问题】
{issue_lines}

【章节要求回顾】
- 字数要求：至少 {section.get('word_count_range', [0, None])[0]} 字（可以超过，不设上限）
- 具体要求：{section.get('description', '无特殊要求')}
"""

    if section.get("id") == "results":
        retry_template += f"""
- 必须对以下每个问题都进行单独分析（所有问题都要做，一个都不能少）：
{question_text}
- 对每个问题的分析必须包含四个部分：原始问题、调研结果数据、分析与讨论、原图表引用
"""

    retry_template += f"""

重新生成要求：
- 严格按照上述质检专家指出的问题逐一修改
- 确保字数达标、结构完整
- 语言正式、专业、客观
- 使用 Markdown 格式，段落清晰

【原始调研数据】
{original_data_text}

【可用图表】
{charts_info}
"""
    if analysis_plan:
        retry_template += f"\n\n【AI 分析报告规划】\n{analysis_plan}"
    if section.get("id") == "results":
        retry_template += build_results_section_requirements(
            questions=questions,
            charts=charts,
            question_word_min=int(section.get("question_word_min", 550) or 550),
            question_word_max=section.get("question_word_max"),
            data_summary_max=int(section.get("data_summary_max", 100) or 100),
            discussion_min=int(section.get("discussion_min", 500) or 500),
        )
    return retry_template
