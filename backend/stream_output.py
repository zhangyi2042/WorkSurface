import asyncio
import json
import re
from typing import AsyncGenerator


STREAM_EVENT_MARKER = "[[STREAM]]"
REASONING_EVENT_MARKER = "[[REASONING]]"

THINK_CLOSE = "</think>"
THINK_OPEN = "<think>"
THINK_START_PATTERNS = [
    "Here's a thinking process",
    "Here is a thinking process",
    "Let me think",
    "Thinking process",
    "My thought process",
    "1. **Analyze",
    "1. **Identify",
    "1. **Understand",
    "1. **Draft",
    "1. **Review",
    "1. **Final",
    "2. **Draft",
    "2. **Review",
    "3. **Final",
]
THINK_LINE_PATTERNS = [
    re.compile(r"^\*[^*]{3,}\*", re.IGNORECASE),
    re.compile(r"^\[.*\]$", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s+\*\*(?:Analyze|Identify|Draft|Drafting|Review|Final Check|Final Polish|Construct Final Response|Output Generation)", re.IGNORECASE),
    re.compile(r"^\s*\*\*(?:Role|Task|Topic|Format|Length|Language|Constraint|Key concepts?|Key points?|Draft|Drafting|Refining|Idea|Result):\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*\*(?:Role|Task|Topic|Format|Length|Language|Constraint|Key concepts?|Key points?|Draft|Drafting|Refining|Idea|Result):\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*(?:Topic|Format|Length|Language|Constraint|Key concepts?|Key points?|Draft|Drafting|Refining|Idea|Result)\*:\s*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*(?:Self-correction|Refinement|Note|Result)\*:\s*.*$", re.IGNORECASE),
    re.compile(r"^(?:output matches|all aligned|all constraints|proceeds?|proceeding|ready to (?:output|generate)|draft is ready|will output|the draft|the response)", re.IGNORECASE),
    re.compile(r"^(?:structure check|format check|content check|quality check|final check|tone check|word count)", re.IGNORECASE),
    re.compile(r"^[-•]\s*(?:para|section|paragraph|part|step)\s*\d", re.IGNORECASE),
    re.compile(r"^\*\(?(?:done|complete|finished|ready)\.?\)\*$", re.IGNORECASE),
    re.compile(r"^->", re.IGNORECASE),
]
FINAL_ANSWER_LINE_PATTERNS = [
    re.compile(r"^\s*(?:text|final answer|answer|output)\s*:\s*(.+)$", re.IGNORECASE),
    re.compile(r"^\s*(?:最终答案|最终输出|正文|回答|输出)\s*[：:]\s*(.+)$", re.IGNORECASE),
]
FINAL_SECTION_PATTERNS = [
    re.compile(
        r"^\s*\d+\.\s+\*\*(?:Final Output(?: Generation)?|Construct Final Response|Final Polish|Final Verification(?: against Constraints)?)\*\.?:?\*?\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    re.compile(r"^\s*(?:output generation|final answer|final output)\.?\s*$", re.IGNORECASE | re.MULTILINE),
]
REASONING_BOOKKEEPING_PATTERNS = [
    re.compile(r"^(?:count(?: check)?|word count(?: check)?|character count|total\s*:)", re.IGNORECASE),
    re.compile(r"^(?:ready\.?|proceeds?\.?|perfect\.?|matches perfectly\.?|all aligned\.?|output matches\.?)$", re.IGNORECASE),
    re.compile(r"^(?:final verification|self-correction|refinement|done|draft generation)", re.IGNORECASE),
    re.compile(r"^\[done\]$", re.IGNORECASE),
]
CHAT_META_LINE_PATTERNS = [
    re.compile(r"^(?:important rules?|determine response strategy)[:：]?\s*$", re.IGNORECASE),
    re.compile(r"^(?:acknowledge the question directly|clarify that as an ai|keep it concise).*", re.IGNORECASE),
    re.compile(r"^(?:do not say|based on your query|just answer directly|i(?:'| a)?m analy[sz]ing).*", re.IGNORECASE),
    re.compile(r"^(?:用户(?:在|正)?询问|用户问询|用户问到|用户问的是).*$"),
    re.compile(r"^(?:根据系统提示|结合系统提示|按照系统提示|依据系统提示).*$"),
    re.compile(r"^(?:我的名字是|身份定位是|我需要直接回答|不要解释思考过程|不要使用markdown标题|不要使用emoji|语气专业客观|构建回答|回答如下|最终回答如下).*$"),
]


def build_stream_event(phase: str, *, replace: bool = False) -> str:
    payload = {"type": "stream_phase", "phase": phase, "replace": replace}
    # 前缀换行：保证标记始终出现在行首，避免前序内容行未以换行结尾时标记被粘连吞掉
    return f"\n{STREAM_EVENT_MARKER}{json.dumps(payload, ensure_ascii=False)}\n"


def build_reasoning_event(content: str, *, replace: bool = False) -> str:
    payload = {"type": "reasoning_delta", "content": content, "replace": replace}
    return f"{REASONING_EVENT_MARKER}{json.dumps(payload, ensure_ascii=False)}\n"


async def stream_text_incrementally(text: str, *, chunk_size: int = 24) -> AsyncGenerator[str, None]:
    normalized = text or ""
    if not normalized:
        return
    safe_chunk_size = max(1, chunk_size)
    for start in range(0, len(normalized), safe_chunk_size):
        yield normalized[start : start + safe_chunk_size]
        await asyncio.sleep(0)


def strip_thinking_output(content: str) -> str:
    text = (content or "").strip()
    if not text:
        return ""

    text = re.sub(r"<think>[\s\S]*?</think>\s*", "", text, flags=re.IGNORECASE)

    if THINK_CLOSE.lower() in text.lower():
        close_match = re.search(r"</think>", text, flags=re.IGNORECASE)
        if close_match:
            text = text[close_match.end():].lstrip()

    stripped = text.lstrip()
    if _starts_with_thinking_preamble(stripped):
        best_candidate = _extract_best_actual_content_candidate(stripped)
        if best_candidate:
            stripped = best_candidate

    return stripped.strip()


def _starts_with_thinking_preamble(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return False

    lowered = stripped.lower()
    for pattern in THINK_START_PATTERNS:
        if lowered.startswith(pattern.lower()):
            return True

    first_non_empty_line = next((line.strip() for line in stripped.splitlines() if line.strip()), "")
    return _is_reasoning_line(first_non_empty_line)


def _is_reasoning_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    return any(pattern.match(stripped) for pattern in THINK_LINE_PATTERNS)


def _is_actual_content_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped or _is_reasoning_line(stripped):
        return False
    if _looks_like_character_count_line(stripped) or _looks_like_bookkeeping_line(stripped):
        return False

    labeled_answer = _extract_labeled_answer_line(stripped)
    if labeled_answer:
        return True

    if re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", stripped):
        return True

    if re.match(r"^[#>\-\*\d]", stripped) and len(stripped) >= 8:
        return True

    if (
        len(stripped) >= 60
        and not re.match(r"^[#>\-\*\d]", stripped)
        and not re.match(r"^[A-Z][a-z]+(?:\s+[A-Za-z][A-Za-z'-]*){0,6}:?$", stripped)
        and not re.search(
            r"\b(?:thinking process|analyze|identify|draft|drafting|review|constraint|final check|final polish|output generation|request|topic|format|language|key concepts?|key points?|internal monologue|self-correction|result)\b",
            stripped,
            re.IGNORECASE,
        )
    ):
        return True

    return False


def _looks_like_character_count_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    if re.search(r"(?:^|[^A-Za-z])\(\d+\)", stripped) and len(re.findall(r"\(\d+\)", stripped)) >= 3:
        return True
    if re.search(r"\b\d+\s*(?:chars?|characters?)\b", stripped, re.IGNORECASE):
        return True
    return False


def _looks_like_bookkeeping_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    return any(pattern.match(stripped) for pattern in REASONING_BOOKKEEPING_PATTERNS)


def _looks_like_chat_meta_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    return any(pattern.match(stripped) for pattern in CHAT_META_LINE_PATTERNS)


def _strip_answer_metadata(text: str) -> str:
    stripped = (text or "").strip()
    if not stripped:
        return ""
    stripped = re.sub(r"\s*\(\s*\d+\s*(?:chars?|characters?)[^)]*\)\s*(?:->.*)?$", "", stripped, flags=re.IGNORECASE)
    stripped = re.sub(r"\s*[\(（]\d+[\)）]\s*$", "", stripped)
    stripped = re.sub(r"\s*->\s*(?:matches perfectly|perfect|all aligned).*$", "", stripped, flags=re.IGNORECASE)
    return stripped.strip(" -:\t")


def _extract_labeled_answer_line(line: str) -> str:
    stripped = (line or "").strip()
    if not stripped:
        return ""
    for pattern in FINAL_ANSWER_LINE_PATTERNS:
        match = pattern.match(stripped)
        if match:
            return _strip_answer_metadata(match.group(1))
    return ""


def _extract_labeled_final_answer(text: str) -> str:
    lines = text.splitlines()
    for index, raw_line in enumerate(lines):
        labeled_answer = _extract_labeled_answer_line(raw_line)
        if not labeled_answer:
            continue

        collected = [labeled_answer]
        for follow_line in lines[index + 1 :]:
            stripped = follow_line.strip()
            if not stripped:
                break
            if _is_reasoning_line(stripped) or _looks_like_bookkeeping_line(stripped) or _looks_like_character_count_line(stripped):
                break
            next_labeled = _extract_labeled_answer_line(stripped)
            if next_labeled:
                collected.append(next_labeled)
                continue
            if _is_actual_content_line(stripped):
                collected.append(_strip_answer_metadata(stripped))
                continue
            break

        candidate = "\n".join(part for part in collected if part).strip()
        if candidate:
            return candidate

    return ""


def _collect_actual_content_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current_block: list[str] = []
    pending_blank = False

    def flush_block() -> None:
        nonlocal current_block, pending_blank
        if not current_block:
            return
        while current_block and not current_block[-1]:
            current_block.pop()
        block = "\n".join(current_block).strip()
        if block:
            blocks.append(block)
        current_block = []
        pending_blank = False

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if current_block:
                pending_blank = True
            continue
        if _is_reasoning_line(stripped) or _looks_like_bookkeeping_line(stripped) or _looks_like_character_count_line(stripped):
            flush_block()
            continue

        if pending_blank and current_block:
            current_block.append("")
            pending_blank = False

        labeled_answer = _extract_labeled_answer_line(stripped)
        if labeled_answer:
            current_block.append(labeled_answer)
            continue
        if _is_actual_content_line(stripped):
            current_block.append(_strip_answer_metadata(stripped))
            continue

        flush_block()

    flush_block()
    return blocks


def _score_actual_content_candidate(text: str) -> float:
    normalized = (text or "").strip()
    if not normalized:
        return float("-inf")

    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    if not lines:
        return float("-inf")

    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", normalized))
    actual_lines = sum(1 for line in lines if _is_actual_content_line(line))
    reasoning_lines = sum(
        1
        for line in lines
        if _is_reasoning_line(line) or _looks_like_bookkeeping_line(line) or _looks_like_character_count_line(line)
    )
    paragraph_breaks = normalized.count("\n\n")
    sentence_breaks = len(re.findall(r"[。！？；.!?;]", normalized))

    score = float(chinese_chars)
    score += len(normalized) * 0.2
    score += actual_lines * 30
    score += paragraph_breaks * 60
    score += sentence_breaks * 8
    score -= reasoning_lines * 160

    if len(lines) == 1:
        score -= 120
    if len(normalized) < 200:
        score -= 240

    return score


def _find_actual_response_start(text: str) -> int:
    lines = text.splitlines(keepends=True)
    offset = 0
    saw_reasoning = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            offset += len(line)
            continue

        if _is_reasoning_line(stripped):
            saw_reasoning = True
            offset += len(line)
            continue

        if saw_reasoning and _is_actual_content_line(stripped):
            return offset

        if not saw_reasoning:
            return 0

        offset += len(line)

    return 0


def _extract_best_actual_content_candidate(text: str) -> str:
    candidates: list[str] = []

    labeled_answer = _extract_labeled_final_answer(text)
    if labeled_answer:
        candidates.append(labeled_answer)

    response_start = _find_actual_response_start(text)
    if response_start > 0:
        candidates.append(text[response_start:].lstrip())

    final_markers: list[re.Match[str]] = []
    for pattern in FINAL_SECTION_PATTERNS:
        final_markers.extend(pattern.finditer(text))
    for marker in final_markers:
        candidate = text[marker.end():].strip()
        if candidate:
            candidates.append(candidate)
        labeled_candidate = _extract_labeled_final_answer(candidate)
        if labeled_candidate:
            candidates.append(labeled_candidate)

    candidates.extend(_collect_actual_content_blocks(text))

    if not candidates:
        return ""

    deduped_candidates: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = candidate.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped_candidates.append(normalized)

    if not deduped_candidates:
        return ""

    best_candidate = max(deduped_candidates, key=_score_actual_content_candidate)
    normalized_blocks = _collect_actual_content_blocks(best_candidate)
    if normalized_blocks:
        return max(normalized_blocks, key=_score_actual_content_candidate)
    return best_candidate


def _collapse_chat_repetition(text: str) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return ""

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", normalized) if part.strip()]
    deduped_paragraphs: list[str] = []
    for paragraph in paragraphs:
        if deduped_paragraphs and deduped_paragraphs[-1] == paragraph:
            continue
        deduped_paragraphs.append(paragraph)

    if len(deduped_paragraphs) % 2 == 0:
        half = len(deduped_paragraphs) // 2
        if deduped_paragraphs[:half] == deduped_paragraphs[half:]:
            deduped_paragraphs = deduped_paragraphs[:half]

    lines = []
    previous_line = ""
    for raw_line in "\n\n".join(deduped_paragraphs).splitlines():
        stripped = raw_line.strip()
        if stripped and stripped == previous_line:
            continue
        lines.append(raw_line)
        previous_line = stripped if stripped else previous_line

    return "\n".join(lines).strip()


def sanitize_chat_final_output(content: str) -> str:
    cleaned = strip_thinking_output(content)
    if not cleaned:
        return ""

    filtered_lines: list[str] = []
    for raw_line in cleaned.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if filtered_lines and filtered_lines[-1] != "":
                filtered_lines.append("")
            continue
        if _looks_like_chat_meta_line(stripped):
            continue
        filtered_lines.append(stripped)

    normalized = "\n".join(filtered_lines).strip()
    if not normalized:
        return ""

    return _collapse_chat_repetition(normalized)


def flush_think_buffer(think_state: dict) -> str:
    buffered = str((think_state or {}).get("buffer") or "").strip()
    if not buffered:
        return ""
    return strip_thinking_output(buffered).strip()


def _is_possible_think_prefix(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return True

    lowered = stripped.lower()
    if THINK_OPEN.lower().startswith(lowered):
        return True

    for pattern in THINK_START_PATTERNS:
        pattern_lower = pattern.lower()
        if pattern_lower.startswith(lowered):
            return True

    first_line = lowered.splitlines()[0].strip() if lowered.splitlines() else lowered
    if any(candidate.lower().startswith(first_line) for candidate in THINK_START_PATTERNS if first_line):
        return True

    if re.match(r"^\d+\.\s+\*\*[a-z\s:_-]*$", first_line):
        return True
    if re.match(r"^[*-]\s+\*\*[a-z\s:_-]*$", first_line):
        return True

    return False


def extract_content_from_chunk(chunk: dict, think_state: dict) -> str:
    delta = chunk.get("choices", [{}])[0].get("delta", {}) if chunk.get("choices") else {}
    if delta.get("reasoning_content"):
        return ""
    text = delta.get("content", "") or ""
    if not text:
        return ""

    phase = think_state.get("phase", "unknown")

    if phase == "yield":
        if THINK_OPEN in text:
            si = text.find(THINK_OPEN)
            before = text[:si]
            after = text[si + len(THINK_OPEN):]
            ei = after.find(THINK_CLOSE)
            if ei != -1:
                return before + after[ei + len(THINK_CLOSE):]
            think_state["phase"] = "skip"
            return before
        return text

    if phase == "skip":
        think_state.setdefault("buffer", "")
        think_state["buffer"] += text
        buffered_text = think_state["buffer"]

        ei = buffered_text.find(THINK_CLOSE)
        if ei != -1:
            think_state["phase"] = "yield"
            think_state["buffer"] = ""
            return buffered_text[ei + len(THINK_CLOSE):]

        return ""

    think_state.setdefault("buffer", "")
    think_state["buffer"] += text
    buf = think_state["buffer"]

    if THINK_OPEN in buf:
        si = buf.find(THINK_OPEN)
        before = buf[:si]
        after = buf[si + len(THINK_OPEN):]
        ei = after.find(THINK_CLOSE)
        if ei != -1:
            think_state["phase"] = "yield"
            think_state["buffer"] = ""
            return before + after[ei + len(THINK_CLOSE):]
        think_state["phase"] = "skip"
        return before

    buf_stripped = buf.lstrip()
    first_non_empty_line = next((line.strip() for line in buf_stripped.splitlines() if line.strip()), "")
    for pattern in THINK_START_PATTERNS:
        if buf_stripped.lower().startswith(pattern.lower()):
            think_state["phase"] = "skip"
            return ""
    if first_non_empty_line and _is_reasoning_line(first_non_empty_line):
        think_state["phase"] = "skip"
        return ""

    if THINK_CLOSE in buf:
        ei = buf.find(THINK_CLOSE)
        think_state["phase"] = "yield"
        think_state["buffer"] = ""
        return buf[ei + len(THINK_CLOSE):]

    if not _is_possible_think_prefix(buf):
        think_state["phase"] = "yield"
        think_state["buffer"] = ""
        return buf

    return ""


__all__ = [
    "build_reasoning_event",
    "build_stream_event",
    "extract_content_from_chunk",
    "flush_think_buffer",
    "sanitize_chat_final_output",
    "stream_text_incrementally",
    "strip_thinking_output",
]
