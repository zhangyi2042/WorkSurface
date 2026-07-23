import asyncio
import importlib
import importlib.util
import io
import json
import locale
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any, AsyncGenerator, Optional

import httpx
from fastapi import HTTPException

from document import strip_thinking_output
from export_generator import ExportGenerator
from web_research import (
    build_research_sources_event,
    build_research_status_event,
    fetch_webpage_excerpt,
    maybe_augment_prompt_with_web_research,
    should_use_web_research,
)


TEXT_LIKE_EXTENSIONS = {
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".xml",
    ".html",
    ".htm",
    ".yaml",
    ".yml",
    ".log",
    ".ini",
    ".cfg",
}

DEFAULT_VLLM_URL = "http://192.168.78.125:8000/v1"
DEFAULT_MODEL_ID = "qwen3.6-27b"
ASSISTANT_NAME = "深界智能"
ASSISTANT_POSITIONING = "全能型办公场景文档处理专家"
ASSISTANT_EXPERTISE = "所有办公软件的操作、深度理解用户需求并帮助用户解决问题"
ASSISTANT_IDENTITY_PROMPT = (
    f"你的名字是{ASSISTANT_NAME}，身份定位是{ASSISTANT_POSITIONING}，擅长{ASSISTANT_EXPERTISE}。\n\n"
)
CHAT_WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
CHAT_TIME_KEYWORDS = [
    "现在",
    "当前",
    "此刻",
    "今天",
    "今日",
    "明天",
    "后天",
    "昨天",
    "前天",
    "本周",
    "这周",
    "下周",
    "未来一周",
    "最近",
    "近期",
    "几点",
    "几号",
    "几月几日",
    "星期几",
    "周几",
    "日期",
    "时间",
    "时刻",
]
DEFAULT_VLLM_CONTEXT_LIMIT = 196000
DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN = 2048
DEFAULT_MIN_OUTPUT_TOKENS = 256
NO_THINK_INSTRUCTION = (
    "Do not output any thinking process, reasoning trace, self-correction notes, or <think> tags. "
    "Reply directly with the final answer only."
)
DEFAULT_REASONING_DEPTH = "medium"
REASONING_DEPTH_OPTIONS = {
    "off": {"enable_thinking": False, "thinking_token_budget": 0, "reasoning_effort": "low"},
    "low": {"enable_thinking": True, "thinking_token_budget": 2048, "reasoning_effort": "low"},
    "medium": {"enable_thinking": True, "thinking_token_budget": 8192, "reasoning_effort": "medium"},
    "high": {"enable_thinking": True, "thinking_token_budget": 16384, "reasoning_effort": "high"},
}
STREAM_EVENT_MARKER = "[[STREAM]]"
REASONING_EVENT_MARKER = "[[REASONING]]"
USAGE_EVENT_MARKER = "[[USAGE]]"


def _get_project_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


# #region debug-point A:debug-emit
def _debug_emit(hypothesis_id: str, location: str, msg: str, data: Optional[dict] = None, *, run_id: str = "pre-fix") -> None:
    _env_path = os.path.join(_get_project_root(), ".dbg", "smart-chat-404.env")
    _url = "http://127.0.0.1:7777/event"
    _session_id = "smart-chat-404"
    try:
        with open(_env_path, "r", encoding="utf-8") as _env_file:
            _env_content = _env_file.read()
        for _line in _env_content.splitlines():
            if _line.startswith("DEBUG_SERVER_URL="):
                _url = _line.split("=", 1)[1].strip() or _url
            elif _line.startswith("DEBUG_SESSION_ID="):
                _session_id = _line.split("=", 1)[1].strip() or _session_id
    except Exception:
        pass
    try:
        urllib.request.urlopen(
            urllib.request.Request(
                _url,
                data=json.dumps(
                    {
                        "sessionId": _session_id,
                        "runId": run_id,
                        "hypothesisId": hypothesis_id,
                        "location": location,
                        "msg": f"[DEBUG] {msg}",
                        "data": data or {},
                        "ts": int(datetime.now().timestamp() * 1000),
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            ),
            timeout=0.8,
        ).read()
    except Exception:
        pass
# #endregion


def get_configured_model_id() -> str:
    return (os.environ.get("VLLM_MODEL") or "").strip()


def normalize_vllm_base_url(vllm_url: Optional[str] = None) -> str:
    raw = (vllm_url or DEFAULT_VLLM_URL).strip().rstrip("/")
    if not raw:
        raw = DEFAULT_VLLM_URL.rstrip("/")
    if raw.endswith("/models"):
        return raw[:-len("/models")]
    if raw.endswith("/chat/completions"):
        return raw[:-len("/chat/completions")]
    if raw.endswith("/completions"):
        return raw[:-len("/completions")]
    return raw


def build_vllm_models_url_candidates(vllm_url: Optional[str] = None) -> list[str]:
    base_url = normalize_vllm_base_url(vllm_url)
    candidates: list[str] = []
    if base_url.endswith("/v1"):
        candidates.append(f"{base_url}/models")
    else:
        candidates.append(f"{base_url}/v1/models")
        candidates.append(f"{base_url}/models")

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = candidate.rstrip("/")
        if normalized and normalized not in seen:
            seen.add(normalized)
            deduped.append(normalized)
    return deduped


async def resolve_model_id_async(model: Optional[str], vllm_url: Optional[str] = None) -> str:
    specified = (model or "").strip()
    if specified:
        return specified

    configured_model = get_configured_model_id()
    if configured_model:
        return configured_model

    models_urls = build_vllm_models_url_candidates(vllm_url)
    # #region debug-point B:model-resolve-start
    _debug_emit("B", "service.py:resolve_model_id_async", "开始解析模型列表地址", {"requested_vllm_url": vllm_url, "models_urls": models_urls})
    # #endregion
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            for models_url in models_urls:
                resp = await client.get(models_url)
                # #region debug-point B:model-resolve-response
                _debug_emit("B", "service.py:resolve_model_id_async", "模型列表接口返回", {"models_url": models_url, "status_code": resp.status_code})
                # #endregion
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                models = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(models, list) and models:
                    first_id = str(models[0].get("id") or "").strip()
                    if first_id:
                        return first_id
    except Exception:
        # #region debug-point B:model-resolve-exception
        _debug_emit("B", "service.py:resolve_model_id_async", "模型列表解析异常", {"requested_vllm_url": vllm_url})
        # #endregion
        pass
    return DEFAULT_MODEL_ID


def _clone_messages(messages: list) -> list:
    return [msg.copy() if isinstance(msg, dict) else msg for msg in messages]


def _extract_text_from_message_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts: list[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
        return "\n".join(texts).strip()
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"]
    return ""


def _move_system_messages_to_front(messages: list) -> list:
    system_contents: list[str] = []
    non_system_messages: list[dict] = []
    for message in _clone_messages(messages):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "") or "").strip().lower()
        if role == "system":
            text = _extract_text_from_message_content(message.get("content", "")).strip()
            if text:
                system_contents.append(text)
        else:
            non_system_messages.append(message)
    if not system_contents:
        return non_system_messages
    return [{"role": "system", "content": "\n\n".join(system_contents).strip()}, *non_system_messages]


def normalize_reasoning_depth(reasoning_depth: Optional[str]) -> str:
    normalized = str(reasoning_depth or "").strip().lower()
    if normalized in REASONING_DEPTH_OPTIONS:
        return normalized
    return DEFAULT_REASONING_DEPTH


def apply_reasoning_depth_settings(
    payload: dict,
    reasoning_depth: Optional[str],
    *,
    include_reasoning: bool = True,
) -> dict:
    outbound_messages = payload.get("messages")
    if isinstance(outbound_messages, list):
        normalized_messages = _move_system_messages_to_front(outbound_messages)
        payload["messages"] = normalized_messages
        role_sequence = [
            str(message.get("role", "") or "").strip().lower()
            for message in normalized_messages
            if isinstance(message, dict)
        ]
        if role_sequence:
            print(f"[ChatPayloadRoles] {role_sequence}")
    config = REASONING_DEPTH_OPTIONS[normalize_reasoning_depth(reasoning_depth)]
    chat_template_kwargs = payload.get("chat_template_kwargs")
    if not isinstance(chat_template_kwargs, dict):
        chat_template_kwargs = {}
    chat_template_kwargs["enable_thinking"] = config["enable_thinking"]
    payload["chat_template_kwargs"] = chat_template_kwargs
    payload["reasoning_effort"] = config["reasoning_effort"]
    payload["thinking_token_budget"] = config["thinking_token_budget"]
    payload["include_reasoning"] = bool(include_reasoning and config["enable_thinking"])
    return payload


def with_no_think_instruction(prompt: str) -> str:
    text = (prompt or "").strip()
    if not text:
        return NO_THINK_INSTRUCTION
    if NO_THINK_INSTRUCTION in text:
        return text
    return f"{text}\n\n{NO_THINK_INSTRUCTION}"


def build_stream_event(phase: str, *, replace: bool = False) -> str:
    payload = {"type": "stream_phase", "phase": phase, "replace": replace}
    return f"{STREAM_EVENT_MARKER}{json.dumps(payload, ensure_ascii=False)}\n"


def build_reasoning_event(content: str, *, replace: bool = False) -> str:
    payload = {"type": "reasoning_delta", "content": content, "replace": replace}
    return f"{REASONING_EVENT_MARKER}{json.dumps(payload, ensure_ascii=False)}\n"


def _normalize_usage_payload(usage: object) -> dict | None:
    if not isinstance(usage, dict):
        return None

    prompt_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion_tokens = usage.get("completion_tokens", usage.get("output_tokens", usage.get("generated_tokens")))
    total_tokens = usage.get("total_tokens")

    try:
        prompt_tokens = int(prompt_tokens) if prompt_tokens is not None else None
    except (TypeError, ValueError):
        prompt_tokens = None
    try:
        completion_tokens = int(completion_tokens) if completion_tokens is not None else None
    except (TypeError, ValueError):
        completion_tokens = None
    try:
        total_tokens = int(total_tokens) if total_tokens is not None else None
    except (TypeError, ValueError):
        total_tokens = None

    if total_tokens is None and (prompt_tokens is not None or completion_tokens is not None):
        total_tokens = int(prompt_tokens or 0) + int(completion_tokens or 0)

    if prompt_tokens is None and completion_tokens is None and total_tokens is None:
        return None

    return {
        "type": "usage",
        "prompt_tokens": max(0, prompt_tokens or 0),
        "completion_tokens": max(0, completion_tokens or 0),
        "total_tokens": max(0, total_tokens or 0),
    }


def build_usage_event(usage: object) -> str:
    normalized = _normalize_usage_payload(usage)
    if not normalized:
        return ""
    return f"{USAGE_EVENT_MARKER}{json.dumps(normalized, ensure_ascii=False)}\n"


async def stream_text_incrementally(text: str, *, chunk_size: int = 24) -> AsyncGenerator[str, None]:
    normalized = text or ""
    if not normalized:
        return
    safe_chunk_size = max(1, chunk_size)
    for start in range(0, len(normalized), safe_chunk_size):
        yield normalized[start : start + safe_chunk_size]
        await asyncio.sleep(0)


def normalize_max_tokens(
    requested_max_tokens: Optional[int],
    *,
    estimated_input_tokens: int,
    context_limit: int = DEFAULT_VLLM_CONTEXT_LIMIT,
    safety_margin: int = DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN,
    min_output_tokens: int = DEFAULT_MIN_OUTPUT_TOKENS,
) -> int:
    try:
        requested = int(requested_max_tokens or 0)
    except (TypeError, ValueError):
        requested = 0
    if requested <= 0:
        requested = 4096

    remaining = context_limit - max(estimated_input_tokens, 0) - safety_margin
    allowed = max(min_output_tokens, remaining)
    return min(requested, allowed)


def _format_chat_time_context(current_time: datetime, relative_time_hint: str = "") -> str:
    weekday = CHAT_WEEKDAY_NAMES[current_time.weekday()]
    lines = [
        "以下是系统提供的当前时间信息，回答涉及时间的问题时必须严格以此为准：",
        f"- 当前日期：{current_time.strftime('%Y年%m月%d日')}",
        f"- 当前星期：{weekday}",
        f"- 当前时间：{current_time.strftime('%H:%M:%S')}",
        f"- 当前完整时间：{current_time.strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    if relative_time_hint:
        lines.append(f"- 相对时间换算：{relative_time_hint}")
    return "\n".join(lines)


def _message_mentions_time(message: str) -> bool:
    text = (message or "").strip().lower()
    if not text:
        return False
    if any(keyword in text for keyword in CHAT_TIME_KEYWORDS):
        return True
    return bool(re.search(r"(周[一二三四五六日天])|(星期[一二三四五六日天])|(\d{1,2}点)", text))


def _replace_text_in_message_content(content: object, new_text: str) -> object:
    if isinstance(content, str):
        return new_text
    if isinstance(content, list):
        updated = []
        replaced = False
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                updated.append({**part, "text": new_text})
                replaced = True
            else:
                updated.append(part)
        if not replaced:
            updated.insert(0, {"type": "text", "text": new_text})
        return updated
    if isinstance(content, dict):
        return {**content, "text": new_text}
    return new_text


def _inject_text_into_last_user_message(messages: list, new_text: str) -> bool:
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, dict) and message.get("role") == "user":
            message["content"] = _replace_text_in_message_content(message.get("content", ""), new_text)
            return True
    return False


def _build_status_marker(
    *,
    event_type: str,
    event_key: str,
    message: str,
    block_kind: str = "interlude",
    status: str = "running",
    label: Optional[str] = None,
    title: Optional[str] = None,
    extra_payload: Optional[dict] = None,
) -> str:
    payload = {
        "type": event_type,
        "event_key": event_key,
        "message": message,
        "block_kind": block_kind,
        "status": status,
    }
    if label:
        payload["label"] = label
    if title:
        payload["title"] = title
    if isinstance(extra_payload, dict):
        payload.update(extra_payload)
    return "[[STATUS]]" + json.dumps(payload, ensure_ascii=False) + "\n"


def _build_local_tool_status_marker(
    *,
    event_key: str,
    message: str,
    status: str,
    block_kind: str = "tool",
    title: str = "本机操作",
    extra_payload: Optional[dict] = None,
) -> str:
    payload = {
        "type": "smart_chat_tool" if block_kind == "tool" else "smart_chat_interlude",
        "event_key": event_key,
        "message": message,
        "block_kind": block_kind,
        "status": status,
    }
    if block_kind == "tool":
        payload["title"] = title
    else:
        payload["label"] = title
    if isinstance(extra_payload, dict):
        payload.update(extra_payload)
    return "[[STATUS]]" + json.dumps(payload, ensure_ascii=False) + "\n"


def _trim_local_tool_text(text: str, *, max_chars: int = 2400) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return ""
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars].rstrip() + "\n...(输出已截断)"


def _extract_json_object(text: str) -> dict | None:
    content = (text or "").strip()
    if not content:
        return None

    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", content, flags=re.IGNORECASE)
    if fenced:
        content = fenced.group(1).strip()

    lines = [line for line in content.splitlines() if line.strip()]
    if lines and lines[0].strip().lower() == "json":
        content = "\n".join(lines[1:]).strip()

    content = (
        content.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("：", ":")
        .replace("，", ",")
    )

    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None

    fragment = re.sub(r",\s*([}\]])", r"\1", content[start : end + 1])
    try:
        parsed = json.loads(fragment)
    except Exception:
        try:
            parsed = json.loads(fragment.replace("'", '"'))
        except Exception:
            return None
    return parsed if isinstance(parsed, dict) else None


def _normalize_excel_export_payload(payload: dict, *, fallback_title: str) -> dict:
    title = str(payload.get("title") or fallback_title).strip() or fallback_title
    raw_sheets = payload.get("sheets")
    if not isinstance(raw_sheets, list) or not raw_sheets:
        return {"title": title, "sheets": []}

    sheets: list[dict] = []
    for sheet in raw_sheets:
        if not isinstance(sheet, dict):
            continue
        name = str(sheet.get("name") or "Sheet1").strip() or "Sheet1"
        columns = sheet.get("columns")
        if not isinstance(columns, list) or not columns:
            columns = ["内容"]
        columns = [str(col) for col in columns]

        rows = sheet.get("rows")
        if isinstance(rows, str):
            rows_str = rows.strip()
            if rows_str:
                try:
                    rows_str = (
                        rows_str.replace("\u201c", '"')
                        .replace("\u201d", '"')
                        .replace("：", ":")
                        .replace("，", ",")
                    )
                    rows_str = re.sub(r",\s*([}\]])", r"\1", rows_str)
                    parsed_rows = json.loads(rows_str)
                    if isinstance(parsed_rows, list):
                        rows = parsed_rows
                except Exception:
                    rows = [[rows_str]]
            else:
                rows = []

        normalized_rows: list[list[str]] = []
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list):
                    normalized_rows.append(["" if cell is None else str(cell) for cell in row])
                elif isinstance(row, str):
                    normalized_rows.append([row.strip()])
                elif isinstance(row, dict):
                    normalized_rows.append([str(row.get(col, "")) for col in columns])
                else:
                    normalized_rows.append([str(row)])

        sheets.append({"name": name, "columns": columns, "rows": normalized_rows})

    return {"title": title, "sheets": sheets}


def _looks_like_node_package(target: str, text: str) -> bool:
    normalized_target = (target or "").strip().lower()
    normalized_text = (text or "").lower()
    explicit_signals = ["node", "npm", "javascript", "typescript", "前端包", "node包", "node 包"]
    if any(signal in normalized_text for signal in explicit_signals):
        return True
    return normalized_target.startswith("@") or normalized_target in {
        "vite",
        "pnpm",
        "yarn",
        "typescript",
        "eslint",
        "prettier",
        "create-react-app",
    }


def _extract_package_check_target(text: str) -> tuple[str, str] | None:
    raw = (text or "").strip()
    if not raw:
        return None

    lowered = raw.lower()
    intent_signals = ["有", "有没有", "装了", "安装了", "是否安装", "在不在", "存在", "能不能找到"]
    package_signals = ["python-", "pip", "node", "npm", "@", "包", "依赖", "模块", "库"]
    if not any(signal in lowered for signal in intent_signals):
        return None
    if not any(signal in lowered for signal in package_signals):
        return None

    match = re.search(r"([@a-zA-Z0-9][@a-zA-Z0-9._\-]{1,80})", raw)
    if not match:
        return None

    candidate = match.group(1).strip("。！？!?,，；;：:'\"`()[]{}<> ")
    if not candidate:
        return None

    lowered_candidate = candidate.lower()
    if lowered_candidate in {
        "python",
        "node",
        "npm",
        "pip",
        "windows",
        "worksurface",
        "docx",
        "pptx",
        "xlsx",
        "电脑",
        "本机",
    }:
        return None

    if _looks_like_node_package(candidate, raw):
        return candidate, "node"
    return candidate, "python"


def _is_install_confirmation(text: str) -> bool:
    normalized = re.sub(r"\s+", "", (text or "").lower())
    if not normalized:
        return False
    keywords = ["安装", "确认安装", "开始安装", "自动安装", "安装吧", "装吧", "可以安装", "同意安装"]
    return any(keyword in normalized for keyword in keywords)


def _is_explicit_install_request(text: str) -> bool:
    if not text or not text.strip():
        return False
    return bool(
        re.match(
            r"^\s*(?:帮我|请|麻烦你|给我|替我)?\s*(?:自动)?\s*(?:安装|装)\s+.+$",
            text.strip(),
            flags=re.IGNORECASE,
        )
    )


def _extract_install_target(text: str) -> str:
    if not text:
        return ""
    match = re.match(
        r"^\s*(?:帮我|请|麻烦你|给我|替我)?\s*(?:自动)?\s*(?:安装|装)\s+(.+?)\s*$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        return ""
    target = match.group(1).strip().strip("。！？!?,，；;：:").strip()
    target = re.sub(r"(一下|一下子|吧|呢|可以吗|行吗|谢谢)$", "", target).strip()
    return target.strip("'\"`")


def _is_local_system_request(text: str) -> bool:
    normalized = (text or "").strip().lower()
    if not normalized or _is_explicit_install_request(normalized):
        return False

    if any(keyword in normalized for keyword in ["本机", "电脑", "系统环境", "环境变量", "磁盘", "盘符", "桌面", "下载", "路径", "worksurface", "powershell", "cmd"]):
        return True
    if re.search(r"[a-zA-Z]:\\", normalized):
        return True

    action_pattern = r"(查找|搜索|复制|拷贝|归类|移动|列出|检查|查看|创建)"
    target_pattern = r"(文件|文件夹|目录|环境|环境变量|版本|路径|盘符)"
    if re.search(fr"{action_pattern}.{{0,12}}{target_pattern}", normalized):
        return True
    if re.search(fr"{target_pattern}.{{0,12}}{action_pattern}", normalized):
        return True
    if re.search(r"(python|node|npm|powershell)\s*版本", normalized):
        return True
    return False


def _build_chat_intent_fallback(
    user_text: str,
    *,
    attachments: list | None = None,
    has_pending_install_context: bool = False,
) -> dict:
    if has_pending_install_context and _is_install_confirmation(user_text):
        return {
            "intent": "install_confirmation",
            "confidence": 0.6,
            "reason": "命中安装确认兜底规则",
            "install_target": "",
        }

    if _is_explicit_install_request(user_text):
        install_target = _extract_install_target(user_text)
        if install_target:
            return {
                "intent": "install_request",
                "confidence": 0.7,
                "reason": "命中安装请求兜底规则",
                "install_target": install_target,
            }

    if attachments:
        return {
            "intent": "general_chat",
            "confidence": 0.65,
            "reason": "附件任务默认走普通对话",
            "install_target": "",
        }

    if _is_local_system_request(user_text):
        return {
            "intent": "local_system",
            "confidence": 0.6,
            "reason": "命中本机操作兜底规则",
            "install_target": "",
        }

    return {
        "intent": "general_chat",
        "confidence": 0.5,
        "reason": "默认普通对话",
        "install_target": "",
    }


def _resolve_effective_chat_attachments(messages: list, explicit_attachments: list | None = None) -> list:
    if explicit_attachments:
        return list(explicit_attachments)
    if not isinstance(messages, list):
        return []
    for msg in reversed(messages):
        if isinstance(msg, dict) and msg.get("role") == "user":
            msg_attachments = msg.get("attachments", []) or []
            if msg_attachments:
                return list(msg_attachments)
    return []


def _find_pending_install_context(messages: list) -> tuple[list[str], str, list, int, int] | None:
    if not isinstance(messages, list) or len(messages) < 2:
        return None

    install_prompt_index = -1
    packages: list[str] = []
    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        content = str(msg.get("content", "") or "")
        match = re.search(r"当前环境缺少以下可安装组件：([^\n。]+)", content)
        if match:
            packages = [item.strip() for item in re.split(r"[、,，]", match.group(1)) if item.strip()]
            install_prompt_index = idx
            break

    if install_prompt_index <= 0 or not packages:
        return None

    for idx in range(install_prompt_index - 1, -1, -1):
        msg = messages[idx]
        if isinstance(msg, dict) and msg.get("role") == "user":
            return packages, str(msg.get("content", "") or ""), msg.get("attachments", []) or [], idx, install_prompt_index
    return None


def _has_module(module_name: str) -> bool:
    try:
        importlib.invalidate_caches()
        if importlib.util.find_spec(module_name) is not None:
            return True
    except Exception:
        pass
    try:
        __import__(module_name)
        return True
    except Exception:
        return False


def _package_to_module_name(package_name: str) -> str:
    mapping = {
        "python-docx": "docx",
        "python-pptx": "pptx",
        "pymupdf": "fitz",
        "pywin32": "win32com",
    }
    normalized = (package_name or "").strip().lower()
    return mapping.get(normalized, normalized.replace("-", "_"))


def _verify_installed_packages(packages: list[str]) -> list[str]:
    missing: list[str] = []
    for package_name in packages:
        if not _has_module(_package_to_module_name(package_name)):
            missing.append(package_name)
    return missing


def _collect_missing_components_for_request(text: str, attachments: list) -> tuple[list[str], list[str]]:
    required_packages: set[str] = set()
    external_components: list[str] = []
    for item in attachments or []:
        if not isinstance(item, dict):
            continue
        filename = str(item.get("filename") or item.get("stored_name") or "")
        lowered = filename.lower()
        if lowered.endswith(".docx") and not _has_module("docx"):
            required_packages.add("python-docx")
        elif lowered.endswith(".pptx") and not _has_module("pptx"):
            required_packages.add("python-pptx")
        elif lowered.endswith((".xlsx", ".xls")) and not _has_module("openpyxl"):
            required_packages.add("openpyxl")
        elif lowered.endswith(".pdf"):
            if not _has_module("fitz"):
                required_packages.add("pymupdf")
            if not _has_module("pypdf"):
                required_packages.add("pypdf")

        if lowered.endswith(".xls"):
            if not _has_module("win32com"):
                required_packages.add("pywin32")
            external_components.append("Microsoft Excel 或 LibreOffice")

    return sorted(required_packages), list(dict.fromkeys(external_components))


def _install_python_packages(packages: list[str]) -> tuple[bool, str]:
    if not packages:
        return True, "没有需要安装的组件。"
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", *packages],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=600,
            check=False,
        )
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
    return result.returncode == 0, output[:4000]


def _resolve_executable(*candidates: str) -> str | None:
    import shutil

    for candidate in candidates:
        if not candidate:
            continue
        if os.path.isabs(candidate) and os.path.exists(candidate):
            return candidate
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    return None


def _looks_like_python_package(target: str, text: str) -> bool:
    normalized_target = (target or "").strip().lower()
    normalized_text = (text or "").lower()
    explicit_signals = ["python", "pip", "python包", "python 包", "依赖", "模块", "库"]
    known_packages = {
        "pydantic",
        "reportlab",
        "fastapi",
        "uvicorn",
        "httpx",
        "python-docx",
        "python-pptx",
        "openpyxl",
        "pypdf",
        "pymupdf",
        "pywin32",
        "numpy",
        "pandas",
        "matplotlib",
        "requests",
        "flask",
        "django",
    }
    return any(signal in normalized_text for signal in explicit_signals) or normalized_target in known_packages


async def _run_command_capture(args: list[str], *, timeout: int = 60) -> tuple[int, str]:
    try:
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as exc:
        return 1, f"{type(exc).__name__}: {exc}"
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            process.kill()
        except Exception:
            pass
        return 124, "命令执行超时"
    return process.returncode or 0, (stdout or b"").decode("utf-8", errors="ignore")


def _looks_like_search_hit(output: str) -> bool:
    text = (output or "").strip().lower()
    if not text:
        return False
    negative_signals = ["no package found", "未找到", "找不到", "0 packages found", "no results", "没有匹配"]
    return not any(signal in text for signal in negative_signals)


async def _plan_install_command(target: str, user_text: str) -> tuple[dict | None, list[str]]:
    logs: list[str] = []
    pip_exec = sys.executable
    npm_exec = _resolve_executable("npm.cmd", "npm")
    winget_exec = _resolve_executable("winget")
    choco_exec = _resolve_executable("choco.exe", "choco")

    if _looks_like_python_package(target, user_text):
        logs.append(f"已识别为 Python 依赖，计划使用 pip 安装：{target}")
        return {
            "manager": "pip",
            "display_command": f"{sys.executable} -m pip install {target}",
            "exec_args": [pip_exec, "-m", "pip", "install", target],
        }, logs

    if _looks_like_node_package(target, user_text) and npm_exec:
        logs.append(f"已识别为 Node 包，先用 npm 检查：{target}")
        check_code, check_output = await _run_command_capture([npm_exec, "view", target, "version"], timeout=45)
        logs.append(check_output.strip()[:600] or f"npm view 返回码：{check_code}")
        if check_code == 0:
            return {
                "manager": "npm",
                "display_command": f"{npm_exec} install -g {target}",
                "exec_args": [npm_exec, "install", "-g", target],
            }, logs

    if winget_exec:
        logs.append(f"正在用 winget 搜索可安装项：{target}")
        search_code, search_output = await _run_command_capture([winget_exec, "search", target], timeout=60)
        snippet = (search_output or "").strip()[:1200]
        if snippet:
            logs.append(snippet)
        if search_code == 0 and _looks_like_search_hit(search_output):
            return {
                "manager": "winget",
                "display_command": f'{winget_exec} install --name "{target}" --accept-package-agreements --accept-source-agreements',
                "exec_args": [
                    winget_exec,
                    "install",
                    "--name",
                    target,
                    "--accept-package-agreements",
                    "--accept-source-agreements",
                ],
            }, logs

    if choco_exec:
        logs.append(f"正在用 Chocolatey 搜索可安装项：{target}")
        search_code, search_output = await _run_command_capture([choco_exec, "search", target], timeout=60)
        snippet = (search_output or "").strip()[:1200]
        if snippet:
            logs.append(snippet)
        if search_code == 0 and _looks_like_search_hit(search_output):
            return {
                "manager": "choco",
                "display_command": f"{choco_exec} install {target} -y",
                "exec_args": [choco_exec, "install", target, "-y"],
            }, logs

    if npm_exec:
        logs.append(f"正在尝试把 {target} 作为 npm 包检索")
        check_code, check_output = await _run_command_capture([npm_exec, "view", target, "version"], timeout=45)
        logs.append((check_output or "").strip()[:600] or f"npm view 返回码：{check_code}")
        if check_code == 0:
            return {
                "manager": "npm",
                "display_command": f"{npm_exec} install -g {target}",
                "exec_args": [npm_exec, "install", "-g", target],
            }, logs

    if re.fullmatch(r"[A-Za-z0-9_.\-]+", target):
        logs.append(f"未检索到系统安装器结果，回退尝试 pip 安装：{target}")
        return {
            "manager": "pip",
            "display_command": f"{sys.executable} -m pip install {target}",
            "exec_args": [pip_exec, "-m", "pip", "install", target],
        }, logs

    return None, logs


async def _stream_exec_command(exec_args: list[str]) -> AsyncGenerator[str, None]:
    try:
        process = await asyncio.create_subprocess_exec(
            *exec_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except Exception as exc:
        yield f"启动安装进程失败：{type(exc).__name__}: {exc}\n"
        return

    assert process.stdout is not None
    while True:
        line = await process.stdout.readline()
        if not line:
            break
        yield line.decode("utf-8", errors="ignore")

    return_code = await process.wait()
    if return_code == 0:
        yield "\n安装完成。\n"
    else:
        yield f"\n安装失败，退出码：{return_code}\n"


def _normalize_local_system_mode(mode: Optional[str]) -> str:
    return "operate" if str(mode or "").strip().lower() == "operate" else "auto"


def _classify_local_command_risk(command: str) -> str:
    normalized = (command or "").strip().lower()
    if not normalized:
        return "unknown"

    blocked_patterns = [
        r"\bremove-item\b",
        r"\bdel\b",
        r"\berase\b",
        r"\brd\b",
        r"\bformat(?:\.com)?\s+(?:[a-z]:|/fs:)",
        r"\bshutdown\b",
        r"\brestart-computer\b",
        r"\bstop-process\b",
        r"\btaskkill\b",
        r"\bset-executionpolicy\b",
        r"\binvoke-webrequest\b",
        r"\binvoke-restmethod\b",
        r"\bcurl\b",
        r"\bwget\b",
        r"\bstart-process\b",
        r"\bcmd(\.exe)?\b",
        r"\bpowershell\s+-encodedcommand\b",
        r"\bgit\s+reset\b",
        r"\bgit\s+clean\b",
        r"\bscp\b",
        r"\bssh\b",
        r"\bnet\s+user\b",
        r"\breg\s+add\b",
        r"\breg\s+delete\b",
    ]
    for pattern in blocked_patterns:
        if re.search(pattern, normalized):
            return "dangerous"

    safe_starters = [
        "get-childitem",
        "get-item",
        "get-location",
        "test-path",
        "get-command",
        "where.exe",
        "python ",
        "python.exe ",
        "node ",
        "node.exe ",
        "npm.cmd ",
        "npm ",
        "$env:",
        "[environment]::",
        "dir ",
        "resolve-path",
        "get-content",
        "get-netipconfiguration",
        "get-netadapter",
        "test-netconnection",
        "ping ",
        "get-pnpdevice",
        "get-printer",
        "get-service",
        "get-ciminstance",
        "write-output",
        "select-string",
        "arp ",
        "get-smbshare",
        "get-smbmapping",
        "get-wmiobject",
        "gwmi ",
        "ipconfig",
        "nslookup",
        "net view",
        "git status",
        "git diff",
        "git log",
        "git show",
    ]
    if any(normalized.startswith(prefix) for prefix in safe_starters):
        return "safe"

    mutation_starters = [
        "copy-item",
        "move-item",
        "new-item",
        "rename-item",
        "set-content",
        "add-content",
        "ni ",
        "mkdir ",
        "md ",
        "copy ",
        "move ",
        "robocopy ",
        "net use ",
        "git checkout ",
        "git switch ",
    ]
    mutation_patterns = [r"\badd-printer\b", r"\badd-printerport\b"]
    if any(normalized.startswith(prefix) for prefix in mutation_starters) or any(
        re.search(pattern, normalized) for pattern in mutation_patterns
    ):
        return "mutation"

    return "unknown"


def _is_safe_local_command(command: str, local_system_mode: Optional[str] = "auto") -> bool:
    risk = _classify_local_command_risk(command)
    mode = _normalize_local_system_mode(local_system_mode)
    if risk in {"dangerous", "unknown"}:
        return False
    if mode == "operate":
        return risk in {"safe", "mutation"}
    return risk == "safe"


def _default_local_operation_plan(user_text: str) -> dict | None:
    text = (user_text or "").strip()
    lowered = text.lower()
    project_root = _get_project_root()
    escaped_root = project_root.replace("'", "''")

    package_check = _extract_package_check_target(text)
    if package_check:
        package_name, package_type = package_check
        if package_type == "node":
            return {
                "should_execute": True,
                "summary": f"检查本机是否已安装 Node 包 {package_name}",
                "command": f"npm.cmd list -g {package_name} --depth=0",
                "cwd": project_root,
                "action_type": "check_environment",
            }
        return {
            "should_execute": True,
            "summary": f"检查本机 Python 环境是否已安装 {package_name}",
            "command": f"python -m pip show {package_name}",
            "cwd": project_root,
            "action_type": "check_environment",
        }

    version_keywords = {
        ("python版本", "python 版本", "python version"): "python --version",
        ("node版本", "node 版本", "node version"): "node --version",
        ("npm版本", "npm 版本", "npm version"): "npm.cmd --version",
    }
    for keywords, command in version_keywords.items():
        if any(keyword in lowered for keyword in keywords):
            return {
                "should_execute": True,
                "summary": f"检查本机 {command.split()[0]} 版本",
                "command": command,
                "cwd": project_root,
                "action_type": "check_environment",
            }

    if "系统环境" in lowered or ("检查" in lowered and "环境" in lowered):
        return {
            "should_execute": True,
            "summary": "检查本机 Python、Node、npm 等环境",
            "command": "Get-Command python,node,npm -ErrorAction SilentlyContinue | Select-Object Name,Source | Format-Table -AutoSize | Out-String -Width 300",
            "cwd": project_root,
            "action_type": "check_environment",
        }

    if any(keyword in lowered for keyword in ["安装路径", "安装目录", "装在哪", "安装在哪", "程序路径"]):
        return {
            "should_execute": True,
            "summary": "检查 WorkSurface 当前程序路径与项目目录",
            "command": (
                f"Write-Output ('项目目录: {escaped_root}'); "
                f"$projectRoot = '{escaped_root}'; "
                "$paths = @(); "
                "$proc = Get-Process -Name WorkSurface -ErrorAction SilentlyContinue | Select-Object -First 1; "
                "if ($proc -and $proc.Path) { $paths += ('运行程序路径: ' + $proc.Path) }; "
                "if (-not $paths -or $paths.Count -eq 0) { $paths += '未检测到已安装的 WorkSurface 进程，当前可确认的是项目源码目录。' }; "
                "$paths | Out-String -Width 300"
            ),
            "cwd": project_root,
            "action_type": "check_environment",
        }

    if any(keyword in lowered for keyword in ["操作系统版本", "系统版本号", "windows版本", "win版本", "操作系统的版本号", "系统版本"]):
        return {
            "should_execute": True,
            "summary": "查询本机操作系统版本信息",
            "command": "Get-CimInstance -ClassName Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber | Format-Table -AutoSize | Out-String -Width 300",
            "cwd": project_root,
            "action_type": "check_environment",
        }

    search_match = re.search(r"(?:查找|搜索)(?:本机)?(?:里|中)?(?:的)?(.+?)(?:文件|文件夹|目录)?$", text)
    if search_match:
        keyword = re.sub(r"^(叫|名为|名称是)", "", search_match.group(1).strip().strip("“”\"'` ")).strip()
        if keyword:
            safe_keyword = keyword.replace("'", "''")
            return {
                "should_execute": True,
                "summary": f"在项目目录中查找包含“{keyword}”的文件或目录",
                "command": (
                    f"Get-ChildItem -Path '{escaped_root}' -Recurse -Force -ErrorAction SilentlyContinue | "
                    f"Where-Object {{ $_.Name -like '*{safe_keyword}*' }} | "
                    "Select-Object -First 50 FullName,Length,LastWriteTime | Format-Table -AutoSize | Out-String -Width 300"
                ),
                "cwd": project_root,
                "action_type": "find_file",
            }

    return None


def _should_force_safe_local_fallback(plan: dict | None) -> bool:
    action_type = str((plan or {}).get("action_type") or "").strip().lower()
    return action_type in {"check_network_scanner", "check_network", "ensure_network_scanner"}


def _normalize_web_search_mode(web_search_mode: Optional[str]) -> str:
    normalized = str(web_search_mode or "").strip().lower()
    if normalized in {"agentic", "tool", "tools", "agent"}:
        return "agentic"
    if normalized in {"disabled", "disable", "off", "none", "false"}:
        return "disabled"
    return "legacy"


def _normalize_web_source_item(item: dict | None) -> dict | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("title", "") or "").strip()
    link = str(item.get("link", "") or item.get("url", "") or "").strip()
    if not title or not link:
        return None
    return {
        "title": title,
        "link": link,
        "source": str(item.get("source", "") or "").strip(),
        "summary": str(item.get("summary", "") or "").strip(),
        "excerpt": str(item.get("excerpt", "") or item.get("content", "") or "").strip(),
        "published_at": str(item.get("published_at", "") or "").strip(),
    }


def _merge_web_sources(existing: list[dict], incoming: list[dict]) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for raw in [*(existing or []), *(incoming or [])]:
        item = _normalize_web_source_item(raw)
        if not item:
            continue
        key = item["link"] or item["title"]
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def _build_agentic_web_tool_prompt(current_time: datetime, *, prefer_web_search: bool = False) -> str:
    weekday = CHAT_WEEKDAY_NAMES[current_time.weekday()]
    preference_note = (
        "\n- 本轮用户偏好更接近“优先联网获取最新资料”；只要存在合理的外部信息价值，就优先使用 `web_search`。"
        if prefer_web_search
        else ""
    )
    return f"""你正在为当前这一轮智能对话决定是否调用工具。

当前系统时间：
- 日期：{current_time.strftime('%Y年%m月%d日')}
- 星期：{weekday}
- 时间：{current_time.strftime('%H:%M:%S')}

可用工具共有三个：
1. web_search
2. web_fetch
3. local_system

规则：
- 不知道具体 URL 时先用 web_search，不要直接用 web_fetch
- local_system 只用于明确的本机文件、目录、环境、命令版本检查
- 普通问答、代码解释、文档生成、内容改写不要调用 local_system
- 用户询问最新动态、新闻、政策、天气、股价、汇率、实时数据时，可以调用网页工具
- 工具调用最多连续 3 次
- 如果要用 local_system，只传原始任务描述，不要编造执行结果{preference_note}

你只能返回以下 JSON 之一：
{{"type":"tool","tool":"web_search","arguments":{{"query":"搜索关键词","max_results":5}},"reason":"为什么要搜索"}}
{{"type":"tool","tool":"web_fetch","arguments":{{"url":"https://example.com"}},"reason":"为什么要抓取这个网页"}}
{{"type":"tool","tool":"local_system","arguments":{{"task":"检查本机 Python 版本"}},"reason":"为什么需要读取本机状态"}}
{{"type":"final","reason":"为什么不需要更多工具"}}"""


def _format_web_search_tool_result(query: str, provider: str, results: list[dict]) -> str:
    lines = [
        "工具结果：web_search",
        f"查询词：{query}",
        f"搜索源：{provider or '自动'}",
        f"结果数：{len(results)}",
        "以下是可供后续回答使用的最新网页资料：",
    ]
    for index, item in enumerate(results, 1):
        normalized = _normalize_web_source_item(item)
        if not normalized:
            continue
        lines.extend(
            [
                f"[{index}] 标题：{normalized['title']}",
                f"链接：{normalized['link']}",
                f"来源：{normalized['source'] or '未知来源'}",
                f"摘要：{normalized['summary'] or '无摘要'}",
                f"摘录：{normalized['excerpt'] or '无摘录'}",
                "",
            ]
        )
    return "\n".join(lines).strip()


def _format_web_fetch_tool_result(page: dict) -> str:
    return "\n".join(
        [
            "工具结果：web_fetch",
            f"标题：{str(page.get('title', '') or '').strip() or '未获取到标题'}",
            f"链接：{str(page.get('url', '') or '').strip()}",
            f"正文摘录：{str(page.get('content', '') or page.get('excerpt', '') or '').strip() or '未获取到正文'}",
        ]
    ).strip()


def _format_local_system_tool_result(
    *,
    user_request: str,
    plan: Optional[dict],
    command: str,
    cwd: str,
    output: str,
    return_code: Optional[int],
    planning_logs: Optional[list[str]] = None,
) -> str:
    summary = str((plan or {}).get("summary") or (plan or {}).get("reason") or "").strip()
    lines = [
        "工具结果：local_system",
        f"原始任务：{user_request or '未提供'}",
        f"计划摘要：{summary or '未生成计划'}",
        f"工作目录：{cwd or _get_project_root()}",
        f"命令：{command or '未执行'}",
    ]
    if planning_logs:
        joined_logs = " | ".join(item.strip() for item in planning_logs if str(item or "").strip())
        if joined_logs:
            lines.append(f"规划备注：{joined_logs}")
    if return_code is None:
        lines.append("执行状态：未执行")
    elif return_code == 0:
        lines.append("执行状态：成功")
    else:
        lines.append(f"执行状态：失败（退出码：{return_code}）")
    lines.append(f"输出：{_trim_local_tool_text(output or '无输出', max_chars=4000) or '无输出'}")
    return "\n".join(lines).strip()


@dataclass
class SmartChatRouteDeps:
    get_uploads_dir: Any
    safe_filename: Any
    guess_kind: Any
    extract_docx_text_and_images: Any
    extract_office_text: Any
    extract_pptx_text_and_images: Any
    extract_xlsx_text: Any
    extract_txt_text: Any
    extract_pdf_text: Any
    get_chat_history_dir: Any
    find_uploaded_file_path: Any
    mime_type_from_filename: Any
    file_to_data_url: Any
    extract_video_via_vision: Any
    extract_pdf_via_vision: Any
    convert_xls_to_xlsx_path: Any
    convert_with_soffice: Any


class SmartChatService:
    def __init__(self, deps: SmartChatRouteDeps) -> None:
        self.deps = deps

    async def classify_chat_intent(
        self,
        user_text: str,
        *,
        attachments: list | None = None,
        has_pending_install_context: bool = False,
        vllm_url: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_depth: Optional[str] = None,
        top_p: Optional[float] = None,
    ) -> tuple[dict, list[str]]:
        # #region debug-point C:intent-entry
        _debug_emit("C", "service.py:classify_chat_intent", "进入意图分类", {"user_text": (user_text or "")[:120], "attachments_count": len(attachments or []), "has_pending_install_context": has_pending_install_context, "vllm_url": vllm_url})
        # #endregion
        fallback = _build_chat_intent_fallback(
            user_text,
            attachments=attachments,
            has_pending_install_context=has_pending_install_context,
        )
        logs: list[str] = []
        text = (user_text or "").strip()
        if not text:
            logs.append("用户消息为空，按普通对话处理。")
            return fallback, logs

        attachment_names: list[str] = []
        for item in attachments or []:
            if isinstance(item, dict):
                name = str(item.get("filename") or item.get("stored_name") or item.get("attachment_id") or "").strip()
                if name:
                    attachment_names.append(name)

        classifier_prompt = f"""你是聊天路由意图分类器。你的任务不是回答用户，而是判断当前这条用户消息应该进入哪一种后端执行分支。

可选 intent 只有以下 4 个：
1. general_chat
2. local_system
3. install_request
4. install_confirmation

分类规则：
- general_chat：默认选项。凡是普通问答、写作、总结、翻译、代码问题、内容整理、基于附件做 OCR/识别/提取/总结/改写/生成文档内容、让 AI 帮忙分析，都归这个。
- local_system：只有当用户明确要操作本机文件、目录、路径、环境变量、磁盘、命令版本、网络共享/局域网设备/扫描仪/打印机诊断，或明确要求在电脑上执行本机命令时才选这个。
- install_request：只有当用户明确要求在本机安装某个软件、包、依赖、模块时才选这个。
- install_confirmation：只有当当前消息是在回应“是否安装缺失组件”的上下文，并且用户明确表示同意安装时才选这个。

重要约束：
- 如果不确定，必须返回 general_chat。
- 只要请求的核心是“理解附件内容再完成任务”，无论附件是什么，都必须返回 general_chat。
- 只有在确实涉及“本机执行”时才能返回 local_system。
- 只有在确实涉及“安装到本机环境”时才能返回 install_request。

当前上下文：
- 用户消息：{text}
- 是否存在待确认安装上下文：{"是" if has_pending_install_context else "否"}
- 当前请求是否带附件：{"是" if attachments else "否"}
- 附件数量：{len(attachments or [])}
- 附件示例：{"、".join(attachment_names[:6]) if attachment_names else "无"}

请严格只输出 JSON：
{{"intent":"general_chat|local_system|install_request|install_confirmation","confidence":0.0,"reason":"不超过20字","install_target":"仅当 intent=install_request 时填写"}}"""

        vllm_url = vllm_url or DEFAULT_VLLM_URL
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                payload = apply_reasoning_depth_settings(
                    {
                        "model": (model or "").strip() or DEFAULT_MODEL_ID,
                        "messages": [{"role": "user", "content": classifier_prompt}],
                        "temperature": 0.1,
                        "top_p": top_p,
                        "max_tokens": 220,
                        "skip_special_tokens": True,
                    },
                    reasoning_depth,
                )
                response = await client.post(f"{vllm_url}/chat/completions", json=payload)
            # #region debug-point C:intent-response
            _debug_emit("C", "service.py:classify_chat_intent", "意图分类接口返回", {"url": f"{vllm_url}/chat/completions", "status_code": response.status_code})
            # #endregion
            if response.status_code == 200:
                result = response.json()
                content = (result.get("choices", [{}])[0].get("message", {}).get("content", "") or "").strip()
                parsed = _extract_json_object(content)
                if parsed and str(parsed.get("intent") or "") in {"general_chat", "local_system", "install_request", "install_confirmation"}:
                    intent = str(parsed.get("intent") or "general_chat")
                    if intent == "install_confirmation" and not has_pending_install_context:
                        logs.append("AI 将其判为安装确认，但当前无待确认安装上下文，已回退普通对话。")
                        return fallback, logs
                    install_target = ""
                    if intent == "install_request":
                        install_target = str(parsed.get("install_target") or "").strip() or _extract_install_target(text)
                        if not install_target:
                            logs.append("AI 判为安装请求，但未提取到安装目标，已回退普通对话。")
                            return fallback, logs
                    try:
                        confidence = float(parsed.get("confidence", 0.0))
                    except Exception:
                        confidence = 0.0
                    logs.append(f"AI 意图分类：{intent}")
                    return {
                        "intent": intent,
                        "confidence": max(0.0, min(1.0, confidence)),
                        "reason": str(parsed.get("reason") or "").strip()[:50],
                        "install_target": install_target,
                    }, logs
                logs.append("AI 分类结果解析失败，改用规则兜底。")
            else:
                logs.append(f"AI 分类模型响应异常：HTTP {response.status_code}")
        except Exception as exc:
            # #region debug-point C:intent-exception
            _debug_emit("C", "service.py:classify_chat_intent", "意图分类异常", {"error_type": type(exc).__name__, "error": str(exc), "vllm_url": vllm_url})
            # #endregion
            logs.append(f"AI 分类失败，改用规则兜底：{type(exc).__name__}")

        return fallback, logs

    async def plan_local_system_command(
        self,
        user_text: str,
        vllm_url: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_depth: Optional[str] = None,
        top_p: Optional[float] = None,
        local_system_mode: Optional[str] = "auto",
    ) -> tuple[dict | None, list[str]]:
        # #region debug-point D:plan-entry
        _debug_emit("D", "service.py:plan_local_system_command", "进入本机命令规划", {"user_text": (user_text or "")[:120], "vllm_url": vllm_url, "local_system_mode": local_system_mode})
        # #endregion
        fallback = _default_local_operation_plan(user_text)
        logs: list[str] = []
        vllm_url = vllm_url or DEFAULT_VLLM_URL
        project_root = _get_project_root()
        normalized_mode = _normalize_local_system_mode(local_system_mode)

        if _should_force_safe_local_fallback(fallback):
            logs.append("已命中内置安全诊断方案，跳过模型规划。")
            return fallback, logs

        mode_prompt = (
            "当前会话权限模式为 operate。你可以规划更广的本机操作，包括创建目录、复制/移动/重命名文件、写入明确目标文件。"
            if normalized_mode == "operate"
            else "当前会话权限模式为 auto。你只能规划低风险、只读或诊断类本机命令。"
        )
        planner_prompt = f"""你是 Windows PowerShell 5 命令规划助手。请根据用户需求生成一个安全、可直接执行的 PowerShell 命令 JSON。

要求：
1. 只处理与本机文件/目录/系统环境/网络诊断有关的操作。
2. 严禁生成删除、格式化磁盘、杀进程、修改注册表、下载远程脚本、启动服务、交互式命令。
3. 必须使用 Windows PowerShell 5 兼容语法。
4. 如果用户没指定路径，默认在项目根目录 `{project_root}` 下操作。
5. 只输出 JSON，不要输出解释文字。
6. {mode_prompt}

JSON 格式：
{{"should_execute":true,"summary":"一句话描述","action_type":"find_file|copy_file|move_file|check_environment|list_directory|create_directory","cwd":"绝对路径","command":"PowerShell 命令字符串","reason":"为什么这么做"}}

如果无法安全执行，输出：
{{"should_execute":false,"summary":"无法安全执行的原因","action_type":"unsupported","cwd":"{project_root}","command":"","reason":"原因"}}"""

        try:
            async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
                payload = apply_reasoning_depth_settings(
                    {
                        "model": (model or "").strip() or DEFAULT_MODEL_ID,
                        "messages": [
                            {"role": "system", "content": planner_prompt},
                            {"role": "user", "content": user_text},
                        ],
                        "temperature": 0.1,
                        "top_p": top_p,
                        "max_tokens": 500,
                    },
                    reasoning_depth,
                )
                response = await client.post(f"{vllm_url}/chat/completions", json=payload)
            # #region debug-point D:plan-response
            _debug_emit("D", "service.py:plan_local_system_command", "本机命令规划接口返回", {"url": f"{vllm_url}/chat/completions", "status_code": response.status_code})
            # #endregion
            if response.status_code == 200:
                result = response.json()
                content = (result.get("choices", [{}])[0].get("message", {}).get("content", "") or "").strip()
                parsed = _extract_json_object(content)
                if parsed:
                    if not parsed.get("should_execute", False) and fallback:
                        logs.append("模型判定不可直接执行，已回退到内置安全方案。")
                        return fallback, logs
                    logs.append(f"已生成本机操作计划：{parsed.get('summary', '')}".strip())
                    return parsed, logs
                logs.append("本机操作计划解析失败，改用内置规则兜底。")
            else:
                logs.append(f"命令规划模型响应异常：HTTP {response.status_code}")
        except Exception as exc:
            # #region debug-point D:plan-exception
            _debug_emit("D", "service.py:plan_local_system_command", "本机命令规划异常", {"error_type": type(exc).__name__, "error": str(exc), "vllm_url": vllm_url})
            # #endregion
            logs.append(f"命令规划失败，改用内置规则兜底：{type(exc).__name__}")
        return fallback, logs

    async def stream_powershell_command(self, command: str, *, cwd: str) -> AsyncGenerator[str, None]:
        workdir = cwd if cwd and os.path.isabs(cwd) else _get_project_root()
        decode_candidates: list[str] = []
        for encoding in [locale.getpreferredencoding(False), "utf-8", "gb18030", "gbk"]:
            if encoding and encoding not in decode_candidates:
                decode_candidates.append(encoding)
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command,
                cwd=workdir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception as exc:
            yield f"启动本机命令失败：{type(exc).__name__}: {exc}\n"
            return

        assert process.stdout is not None
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            decoded_line = None
            for encoding in decode_candidates:
                try:
                    decoded_line = line.decode(encoding)
                    break
                except UnicodeDecodeError:
                    continue
            yield decoded_line if decoded_line is not None else line.decode("utf-8", errors="ignore")

        return_code = await process.wait()
        if return_code == 0:
            yield "\n本机操作执行完成。\n"
        else:
            yield f"\n本机操作执行失败，退出码：{return_code}\n"

    async def run_local_system_command(self, command: str, *, cwd: str) -> tuple[int, str]:
        workdir = cwd if cwd and os.path.isabs(cwd) else _get_project_root()
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command,
                cwd=workdir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception as exc:
            return 1, f"启动本机命令失败：{type(exc).__name__}: {exc}"

        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=120)
        except asyncio.TimeoutError:
            try:
                process.kill()
            except Exception:
                pass
            return 124, "本机命令执行超时，已自动终止。"

        output = (stdout or b"").decode("utf-8", errors="ignore").strip() or "命令已执行，无可见输出。"
        return process.returncode or 0, output

    async def request_chat_completion_once(
        self,
        client: httpx.AsyncClient,
        *,
        vllm_url: str,
        model_id: str,
        messages: list,
        max_tokens: int,
        reasoning_depth: Optional[str],
        temperature: Optional[float],
        top_p: Optional[float],
    ) -> str:
        text, _usage = await self.request_chat_completion_with_usage(
            client,
            vllm_url=vllm_url,
            model_id=model_id,
            messages=messages,
            max_tokens=max_tokens,
            reasoning_depth=reasoning_depth,
            temperature=temperature,
            top_p=top_p,
        )
        return text

    async def request_chat_completion_with_usage(
        self,
        client: httpx.AsyncClient,
        *,
        vllm_url: str,
        model_id: str,
        messages: list,
        max_tokens: int,
        reasoning_depth: Optional[str],
        temperature: Optional[float],
        top_p: Optional[float],
    ) -> tuple[str, dict | None]:
        # #region debug-point E:single-completion-request
        _debug_emit("E", "service.py:request_chat_completion_once", "发起单次聊天补全请求", {"vllm_url": vllm_url, "max_tokens": max_tokens, "message_count": len(messages or [])})
        # #endregion
        normalized_messages = _move_system_messages_to_front(messages)
        safe_max_tokens = normalize_max_tokens(
            max_tokens,
            estimated_input_tokens=sum(
                len(_extract_text_from_message_content(message.get("content", "")))
                for message in normalized_messages
                if isinstance(message, dict)
            ),
        )
        payload = apply_reasoning_depth_settings(
            {
                "model": model_id,
                "messages": normalized_messages,
                "temperature": 0.2 if temperature is None else temperature,
                "top_p": top_p,
                "max_tokens": safe_max_tokens,
                "skip_special_tokens": True,
            },
            reasoning_depth,
            include_reasoning=False,
        )
        response = await client.post(f"{vllm_url}/chat/completions", json=payload)
        # #region debug-point E:single-completion-response
        _debug_emit("E", "service.py:request_chat_completion_once", "单次聊天补全返回", {"url": f"{vllm_url}/chat/completions", "status_code": response.status_code})
        # #endregion
        response.raise_for_status()
        result = response.json()
        message = result.get("choices", [{}])[0].get("message", {})
        text = message.get("content", "") or message.get("reasoning_content", "") or ""
        return strip_thinking_output(str(text)).strip(), _normalize_usage_payload(result.get("usage"))

    async def summarize_local_system_result(
        self,
        *,
        user_text: str,
        formatted_tool_result: str,
        vllm_url: Optional[str],
        model: Optional[str],
        reasoning_depth: Optional[str],
        temperature: Optional[float],
        top_p: Optional[float],
        max_tokens: int,
    ) -> tuple[str, dict | None]:
        resolved_vllm_url = vllm_url or DEFAULT_VLLM_URL
        resolved_model = await resolve_model_id_async(model, resolved_vllm_url)
        prompt_messages = [
            {
                "role": "system",
                "content": (
                    ASSISTANT_IDENTITY_PROMPT
                    + "你已经获得一次真实的本机操作结果。"
                    "请基于该结果直接回答用户原始问题，不要再描述工具调用过程，不要要求用户自己看日志。"
                    "如果结果不足以完全回答，就明确说明目前能确认的部分。"
                ),
            },
            {"role": "user", "content": f"用户原始问题：{user_text}\n\n以下是本机操作结果：\n{formatted_tool_result}"},
        ]
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            return await self.request_chat_completion_with_usage(
                client,
                vllm_url=resolved_vllm_url,
                model_id=resolved_model,
                messages=prompt_messages,
                max_tokens=max_tokens,
                reasoning_depth=reasoning_depth,
                temperature=temperature,
                top_p=top_p,
            )

    async def prepare_chat_messages_with_attachments(
        self,
        messages: list,
        attachments: list,
        vllm_url: Optional[str],
        model: Optional[str] = None,
    ) -> list:
        if not attachments or not isinstance(messages, list):
            return messages

        last_index = None
        for index in range(len(messages) - 1, -1, -1):
            if isinstance(messages[index], dict) and messages[index].get("role") == "user":
                last_index = index
                break
        if last_index is None:
            return messages

        last = messages[last_index]
        user_text = last.get("content", "") if isinstance(last, dict) else ""
        if not isinstance(user_text, str):
            user_text = _extract_text_from_message_content(user_text)
        parts: list[dict] = [{"type": "text", "text": user_text}]

        for ref in attachments:
            attachment_id = str(ref.get("attachment_id") or "").strip() if isinstance(ref, dict) else ""
            if not attachment_id:
                continue
            path = self.deps.find_uploaded_file_path(attachment_id)
            if not path:
                continue

            filename = path.split("__", 1)[-1]
            kind = self.deps.guess_kind(filename, "")
            mime_type = self.deps.mime_type_from_filename(filename)

            if kind == "image":
                parts.append({"type": "image_url", "image_url": {"url": self.deps.file_to_data_url(path, mime_type)}})
                continue

            if kind == "audio":
                import base64

                try:
                    size = os.path.getsize(path)
                except Exception:
                    size = 0
                if size > 18 * 1024 * 1024:
                    parts.append({"type": "text", "text": f"用户上传了音频文件：{filename}（文件过大，未直接内嵌音频内容）。"})
                    continue
                with open(path, "rb") as file:
                    audio_b64 = base64.b64encode(file.read()).decode("ascii")
                ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "wav"
                parts.append({"type": "input_audio", "input_audio": {"data": audio_b64, "format": "mp4" if ext == "m4a" else ext}})
                continue

            if kind == "video":
                extracted = await self.deps.extract_video_via_vision(path, filename, vllm_url, model=model)
                parts.append({"type": "text", "text": f"附件《{filename}》视频关键帧理解：\n{extracted}" if extracted else f"用户上传了视频文件：{filename}（暂无法抽取关键帧内容）。"})
                continue

            if kind == "document":
                lowered = filename.lower()
                extracted = ""
                if lowered.endswith(".pdf"):
                    extracted = await self.deps.extract_pdf_via_vision(path, filename, vllm_url, model=model)
                    if extracted:
                        parts.append({"type": "text", "text": f"附件《{filename}》视觉识别结果如下：\n{extracted}\n请基于这份识别结果回答用户问题；如果金额字段存在歧义，请明确说明不确定。"})
                        continue
                    extracted = self.deps.extract_pdf_text(path)
                elif lowered.endswith(".docx"):
                    doc_text, doc_images = self.deps.extract_docx_text_and_images(path)
                    if doc_text:
                        parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{doc_text}"})
                    for idx, image_part in enumerate(doc_images, start=1):
                        parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                        parts.append(image_part)
                    if doc_text or doc_images:
                        continue
                    extracted = self.deps.extract_office_text(path)
                elif lowered.endswith(".pptx"):
                    ppt_text, ppt_images = self.deps.extract_pptx_text_and_images(path)
                    if ppt_text:
                        parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{ppt_text}"})
                    for idx, image_part in enumerate(ppt_images, start=1):
                        parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                        parts.append(image_part)
                    if ppt_text or ppt_images:
                        continue
                    extracted = self.deps.extract_office_text(path)
                elif lowered.endswith(".xlsx"):
                    sheet_text = self.deps.extract_xlsx_text(path)
                    if sheet_text:
                        parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{sheet_text}"})
                        continue
                    extracted = self.deps.extract_office_text(path)
                elif lowered.endswith(tuple(TEXT_LIKE_EXTENSIONS)):
                    txt_text = self.deps.extract_txt_text(path)
                    if txt_text:
                        parts.append({"type": "text", "text": f"附件《{filename}》内容：\n{txt_text}"})
                        continue
                elif lowered.endswith(".xls"):
                    temp_dir = os.path.join(self.deps.get_uploads_dir(), f"chat_convert_{attachment_id}")
                    try:
                        os.makedirs(temp_dir, exist_ok=True)
                        converted = self.deps.convert_xls_to_xlsx_path(
                            path,
                            uploads_dir=temp_dir,
                            out_basename=os.path.splitext(os.path.basename(path))[0],
                        )
                        if converted:
                            sheet_text = self.deps.extract_xlsx_text(converted) or self.deps.extract_office_text(converted)
                            if sheet_text:
                                parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{sheet_text}"})
                                continue
                    finally:
                        import shutil

                        shutil.rmtree(temp_dir, ignore_errors=True)
                elif lowered.endswith(".doc"):
                    temp_dir = os.path.join(self.deps.get_uploads_dir(), f"chat_convert_{attachment_id}")
                    try:
                        os.makedirs(temp_dir, exist_ok=True)
                        converted = self.deps.convert_with_soffice(path, target_ext="docx", uploads_dir=temp_dir)
                        if converted:
                            doc_text, doc_images = self.deps.extract_docx_text_and_images(converted)
                            if doc_text:
                                parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{doc_text}"})
                            for idx, image_part in enumerate(doc_images, start=1):
                                parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                                parts.append(image_part)
                            if doc_text or doc_images:
                                continue
                            extracted = self.deps.extract_office_text(converted)
                    finally:
                        import shutil

                        shutil.rmtree(temp_dir, ignore_errors=True)
                elif lowered.endswith(".ppt"):
                    temp_dir = os.path.join(self.deps.get_uploads_dir(), f"chat_convert_{attachment_id}")
                    try:
                        os.makedirs(temp_dir, exist_ok=True)
                        converted = self.deps.convert_with_soffice(path, target_ext="pptx", uploads_dir=temp_dir)
                        if converted:
                            ppt_text, ppt_images = self.deps.extract_pptx_text_and_images(converted)
                            if ppt_text:
                                parts.append({"type": "text", "text": f"附件《{filename}》内容提取：\n{ppt_text}"})
                            for idx, image_part in enumerate(ppt_images, start=1):
                                parts.append({"type": "text", "text": f"附件《{filename}》图片 {idx}："})
                                parts.append(image_part)
                            if ppt_text or ppt_images:
                                continue
                            extracted = self.deps.extract_office_text(converted)
                    finally:
                        import shutil

                        shutil.rmtree(temp_dir, ignore_errors=True)

                parts.append({"type": "text", "text": f"附件《{filename}》内容（自动提取）：\n{extracted}" if extracted else f"用户上传了文件：{filename}"})
                continue

            parts.append({"type": "text", "text": f"用户上传了文件：{filename}"})

        normalized_messages = messages.copy()
        normalized_messages[last_index] = {**last, "content": parts}
        return normalized_messages

    def detect_chat_export_format(self, user_text: str) -> str | None:
        text = (user_text or "").strip().lower()
        if not text:
            return None
        action_pattern = r"(整理|汇总|提取|生成|做成|输出|导出|保存|发送|发我|给我|制作|写成|形成)"
        if re.search(fr"{action_pattern}.{{0,12}}(word|docx|word文档|word 文件)", text) or re.search(fr"(word|docx|word文档|word 文件).{{0,8}}{action_pattern}", text):
            return "word"
        if re.search(fr"{action_pattern}.{{0,12}}(pdf)", text) or re.search(fr"(pdf).{{0,8}}{action_pattern}", text):
            return "pdf"
        if re.search(fr"{action_pattern}.{{0,12}}(excel|xlsx|表格)", text) or re.search(fr"(excel|xlsx|表格).{{0,8}}{action_pattern}", text):
            return "excel"
        return None

    def _build_chat_export_title(self, user_text: str, export_format: str) -> str:
        raw = re.sub(r"\s+", " ", (user_text or "").strip()).strip("。！？!?,，；;：:")
        raw = re.sub(r"(整理|汇总|提取|生成|做成|输出|导出|保存|发送|发我|给我|制作|写成|形成).{0,12}(word|docx|pdf|excel|xlsx|表格|文档)", "", raw, flags=re.IGNORECASE).strip()
        if raw:
            return raw[:40]
        return {"word": "智能对话整理结果", "pdf": "智能对话整理结果", "excel": "智能对话整理结果"}.get(export_format, "智能对话整理结果")

    def _build_chat_export_attachment(self, filename: str, content: bytes, mime_type: str) -> dict:
        from uuid import uuid4

        uploads_dir = self.deps.get_uploads_dir()
        attachment_id = f"{int(datetime.now().timestamp() * 1000)}-{uuid4().hex[:8]}"
        safe_name = self.deps.safe_filename(filename)
        stored_name = f"{attachment_id}__{safe_name}"
        out_path = os.path.join(uploads_dir, stored_name)
        with open(out_path, "wb") as file:
            file.write(content)
        return {
            "attachment_id": attachment_id,
            "filename": safe_name,
            "mime_type": mime_type,
            "kind": "document",
            "size": len(content),
            "stored_name": stored_name,
            "download_url": f"/uploads/{stored_name}",
        }

    def format_chat_file_marker(self, attachment: dict) -> str:
        return "[[FILE]]" + json.dumps(attachment, ensure_ascii=False)

    async def generate_chat_export_artifact(
        self,
        messages: list,
        user_text: str,
        export_format: str,
        *,
        vllm_url: Optional[str],
        model: Optional[str],
        reasoning_depth: Optional[str],
        temperature: Optional[float],
        top_p: Optional[float],
        max_tokens: int,
    ) -> tuple[str, dict]:
        export_title = self._build_chat_export_title(user_text, export_format)
        vllm_url = vllm_url or DEFAULT_VLLM_URL
        if export_format == "excel":
            export_prompt = (
                "你是多模态内容整理助手。请基于完整对话和附件内容，直接产出适合导出为 Excel 的结构化 JSON。"
                '{"title":"标题","sheets":[{"name":"工作表名","columns":["列1","列2"],"rows":[["值1","值2"]]}]}'
            )
        else:
            export_prompt = (
                "你是多模态内容整理助手。请基于完整对话和附件内容，直接产出适合导出文件的结构化 JSON。"
                '{"title":"标题","sections":[{"heading":"章节标题","content":"章节正文"}]}'
            )

        async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
            payload = apply_reasoning_depth_settings(
                {
                    "model": (model or "").strip() or DEFAULT_MODEL_ID,
                    "messages": [{"role": "system", "content": export_prompt}, *messages],
                    "temperature": 0.2 if temperature is None else temperature,
                    "top_p": top_p,
                    "max_tokens": min(max_tokens, 5000),
                    "skip_special_tokens": True,
                },
                reasoning_depth,
            )
            response = await client.post(f"{vllm_url}/chat/completions", json=payload)
        if response.status_code != 200:
            raise HTTPException(status_code=502, detail=f"导出内容生成失败：HTTP {response.status_code}")

        result = response.json()
        message = result.get("choices", [{}])[0].get("message", {})
        raw_content = (message.get("content", "") or message.get("reasoning_content", "") or "").strip()
        parsed = _extract_json_object(raw_content) or {}

        if export_format == "excel":
            if not parsed:
                parsed = {"title": export_title, "sheets": [{"name": "Sheet1", "columns": ["内容"], "rows": [[line.strip()] for line in raw_content.splitlines() if line.strip()]}]}
            normalized_payload = _normalize_excel_export_payload(parsed, fallback_title=export_title)
            title = str(normalized_payload.get("title") or export_title).strip() or export_title
            from openpyxl import Workbook

            wb = Workbook()
            ws = wb.active
            ws.title = str((normalized_payload.get("sheets") or [{"name": "Sheet1"}])[0].get("name") or "Sheet1")[:31]
            for idx, sheet in enumerate(normalized_payload.get("sheets") or []):
                if idx > 0:
                    ws = wb.create_sheet(title=str(sheet.get("name") or f"Sheet{idx+1}")[:31])
                columns = sheet.get("columns") or []
                rows = sheet.get("rows") or []
                if columns:
                    ws.append([str(col) for col in columns])
                for row in rows:
                    ws.append([("" if cell is None else str(cell)) for cell in row])
            buffer = io.BytesIO()
            wb.save(buffer)
            content_bytes = buffer.getvalue()
            filename = f"{title}.xlsx"
            mime_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            summary = f"已根据对话内容整理并生成 Excel 文件《{title}》。"
        else:
            sections = parsed.get("sections") if isinstance(parsed.get("sections"), list) else None
            if not sections:
                sections = [{"heading": "内容", "content": raw_content or "未生成可导出内容。"}]
            title = str(parsed.get("title") or export_title).strip() or export_title
            generator = ExportGenerator(data={"title": title, "sections": sections}, doc_type="meeting")
            if export_format == "pdf":
                content_bytes = generator.generate_pdf()
                filename = f"{title}.pdf"
                mime_type = "application/pdf"
                summary = f"已根据对话内容整理并生成 PDF 文件《{title}》。"
            else:
                content_bytes = generator.generate_word()
                filename = f"{title}.docx"
                mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                summary = f"已根据对话内容整理并生成 Word 文件《{title}》。"

        return summary, self._build_chat_export_attachment(filename, content_bytes, mime_type)

    async def stream_smart_chat(
        self,
        messages: list,
        *,
        vllm_url: Optional[str] = None,
        max_tokens: int = 4096,
        search_engine: Optional[str] = "auto",
        force_web_search: bool = False,
        web_search_mode: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_depth: Optional[str] = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        local_system_mode: Optional[str] = "auto",
        allow_rich_markdown: bool = True,
    ) -> AsyncGenerator[str, None]:
        # #region debug-point F:stream-entry
        _debug_emit("F", "service.py:stream_smart_chat", "进入流式智能对话", {"vllm_url": vllm_url, "max_tokens": max_tokens, "web_search_mode": web_search_mode, "local_system_mode": local_system_mode, "message_count": len(messages or [])})
        # #endregion
        vllm_url = vllm_url or DEFAULT_VLLM_URL
        model_id = await resolve_model_id_async(model, vllm_url)
        actual_temperature = 0.7 if temperature is None else temperature

        input_messages = [msg.copy() if isinstance(msg, dict) else msg for msg in messages]
        inbound_system_prompts: list[str] = []
        non_system_messages: list[dict] = []
        for msg in input_messages:
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role", "") or "").strip().lower()
            if role == "system":
                content_text = _extract_text_from_message_content(msg.get("content", ""))
                if content_text.strip():
                    inbound_system_prompts.append(content_text.strip())
                continue
            non_system_messages.append(msg)

        last_user_message = ""
        for msg in reversed(non_system_messages):
            if msg.get("role") == "user":
                last_user_message = _extract_text_from_message_content(msg.get("content", ""))
                break

        augmented_messages = [msg.copy() if isinstance(msg, dict) else msg for msg in non_system_messages]
        research_info = None
        need_search = False
        need_current_time = _message_mentions_time(last_user_message)
        time_context = ""
        normalized_web_search_mode = _normalize_web_search_mode(web_search_mode)
        current_time = datetime.now()
        current_weekday = current_time.weekday()
        current_date_str = f"{current_time.strftime('%Y年%m月%d日')} {CHAT_WEEKDAY_NAMES[current_weekday]}"
        heuristic_need_search = should_use_web_research(last_user_message) or any(
            keyword in (last_user_message or "") for keyword in ["政策", "法规", "条例", "规定", "通知", "公告", "监管", "指南", "发布", "更新"]
        )
        heuristic_search_query = (last_user_message or "").strip()

        tool_context_messages: list[dict] = []
        supplemental_system_prompts: list[str] = list(inbound_system_prompts)
        collected_web_sources: list[dict] = []

        if last_user_message and normalized_web_search_mode == "agentic":
            try:
                async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as tool_client:
                    for tool_round in range(3):
                        planner_messages = [
                            {
                                "role": "system",
                                "content": _build_agentic_web_tool_prompt(
                                    current_time,
                                    prefer_web_search=force_web_search,
                                ),
                            }
                        ]
                        if need_current_time:
                            planner_messages.append(
                                {
                                    "role": "system",
                                    "content": _format_chat_time_context(current_time, time_context),
                                }
                            )
                        planner_messages.extend(augmented_messages)
                        planner_messages.extend(tool_context_messages)

                        planner_text = await self.request_chat_completion_once(
                            tool_client,
                            vllm_url=vllm_url,
                            model_id=model_id,
                            messages=planner_messages,
                            max_tokens=480,
                            reasoning_depth=reasoning_depth,
                            temperature=0.1,
                            top_p=top_p,
                        )
                        planner_result = _extract_json_object(planner_text)
                        if not isinstance(planner_result, dict):
                            break

                        result_type = str(planner_result.get("type", "") or "").strip().lower()
                        if result_type == "final":
                            break
                        if result_type != "tool":
                            break

                        tool_name = str(planner_result.get("tool", "") or "").strip().lower()
                        arguments = planner_result.get("arguments", {})
                        reason = str(planner_result.get("reason", "") or "").strip()
                        if not isinstance(arguments, dict):
                            arguments = {}

                        if tool_name == "web_search":
                            search_query = str(arguments.get("query") or last_user_message or "").strip()
                            if not search_query:
                                break
                            max_results = max(1, min(8, int(arguments.get("max_results") or 5)))
                            yield build_research_status_event(
                                "running",
                                "AI 正在联网检索最新资料...",
                                query=search_query,
                                tool="web_search",
                                round=tool_round + 1,
                            )
                            _augmented_prompt, search_meta = await maybe_augment_prompt_with_web_research(
                                last_user_message,
                                scenario="chat",
                                force_search=True,
                                query_override=search_query,
                                search_engine=search_engine,
                            )
                            search_meta = search_meta or {}
                            search_results = list(search_meta.get("results") or [])[:max_results]
                            provider = str(search_meta.get("provider", "") or "")
                            if search_meta.get("enabled") and search_results:
                                need_search = True
                                collected_web_sources = _merge_web_sources(collected_web_sources, search_results)
                                research_info = {
                                    "enabled": True,
                                    "provider": provider,
                                    "query": search_meta.get("query", search_query),
                                    "results_count": len(collected_web_sources),
                                    "results": collected_web_sources,
                                }
                                yield build_research_status_event(
                                    "success",
                                    f"AI 通过 web_search 获取到 {len(search_results)} 条最新资料",
                                    query=search_meta.get("query", search_query),
                                    provider=provider,
                                    results_count=len(search_results),
                                    tool="web_search",
                                    reason=reason,
                                )
                                yield build_research_sources_event(
                                    search_meta.get("query", search_query),
                                    provider,
                                    collected_web_sources,
                                )
                                tool_context_messages.extend(
                                    [
                                        {
                                            "role": "assistant",
                                            "content": json.dumps(
                                                {
                                                    "type": "tool",
                                                    "tool": "web_search",
                                                    "arguments": {"query": search_query, "max_results": max_results},
                                                    "reason": reason,
                                                },
                                                ensure_ascii=False,
                                            ),
                                        },
                                        {
                                            "role": "user",
                                            "content": (
                                                "以下是 web_search 工具返回的结果，请基于这些结果继续判断是否还需要更多网页工具：\n"
                                                + _format_web_search_tool_result(
                                                    search_meta.get("query", search_query),
                                                    provider,
                                                    search_results,
                                                )
                                            ),
                                        },
                                    ]
                                )
                                continue

                            yield build_research_status_event(
                                "fallback",
                                search_meta.get("reason", "联网检索失败，已降级为本地生成"),
                                query=search_meta.get("query", search_query),
                                provider=provider or "自动",
                                results_count=0,
                                tool="web_search",
                                reason=reason,
                            )
                            tool_context_messages.extend(
                                [
                                    {
                                        "role": "assistant",
                                        "content": json.dumps(
                                            {
                                                "type": "tool",
                                                "tool": "web_search",
                                                "arguments": {"query": search_query, "max_results": max_results},
                                                "reason": reason,
                                            },
                                            ensure_ascii=False,
                                        ),
                                    },
                                    {
                                        "role": "user",
                                        "content": (
                                            f"以下是 web_search 工具返回的结果，请基于这些结果继续判断：\n"
                                            f"工具结果：web_search\n查询词：{search_query}\n结果：未获得有效公开资料。"
                                            f"\n原因：{search_meta.get('reason', '未知')}"
                                        ),
                                    },
                                ]
                            )
                            break

                        if tool_name == "web_fetch":
                            fetch_url = str(arguments.get("url") or "").strip()
                            if not fetch_url:
                                break
                            yield build_research_status_event(
                                "running",
                                "AI 正在抓取网页正文...",
                                url=fetch_url,
                                tool="web_fetch",
                                round=tool_round + 1,
                            )
                            try:
                                page = await fetch_webpage_excerpt(fetch_url, client=tool_client, max_chars=1800)
                            except Exception as fetch_exc:
                                yield build_research_status_event(
                                    "fallback",
                                    f"网页抓取失败，已跳过：{type(fetch_exc).__name__}: {str(fetch_exc)[:160]}",
                                    url=fetch_url,
                                    tool="web_fetch",
                                    reason=reason,
                                )
                                tool_context_messages.extend(
                                    [
                                        {
                                            "role": "assistant",
                                            "content": json.dumps(
                                                {
                                                    "type": "tool",
                                                    "tool": "web_fetch",
                                                    "arguments": {"url": fetch_url},
                                                    "reason": reason,
                                                },
                                                ensure_ascii=False,
                                            ),
                                        },
                                        {
                                            "role": "user",
                                            "content": (
                                                f"以下是 web_fetch 工具返回的结果，请基于这些结果继续判断：\n"
                                                f"工具结果：web_fetch\n链接：{fetch_url}\n结果：抓取失败。"
                                            ),
                                        },
                                    ]
                                )
                                break

                            need_search = True
                            fetched_source = {
                                "title": page.get("title", "") or fetch_url,
                                "link": page.get("url", fetch_url),
                                "source": "网页抓取",
                                "summary": "",
                                "excerpt": page.get("content", "") or page.get("excerpt", ""),
                                "published_at": "",
                            }
                            collected_web_sources = _merge_web_sources(collected_web_sources, [fetched_source])
                            research_info = {
                                "enabled": True,
                                "provider": "网页抓取",
                                "query": fetch_url,
                                "results_count": len(collected_web_sources),
                                "results": collected_web_sources,
                            }
                            yield build_research_status_event(
                                "success",
                                "AI 已读取网页正文",
                                url=page.get("url", fetch_url),
                                title=page.get("title", ""),
                                tool="web_fetch",
                                reason=reason,
                            )
                            yield build_research_sources_event(
                                last_user_message or fetch_url,
                                "网页抓取",
                                collected_web_sources,
                            )
                            tool_context_messages.extend(
                                [
                                    {
                                        "role": "assistant",
                                        "content": json.dumps(
                                            {
                                                "type": "tool",
                                                "tool": "web_fetch",
                                                "arguments": {"url": fetch_url},
                                                "reason": reason,
                                            },
                                            ensure_ascii=False,
                                        ),
                                    },
                                    {
                                        "role": "user",
                                        "content": (
                                            "以下是 web_fetch 工具返回的结果，请基于这些网页正文继续回答：\n"
                                            + _format_web_fetch_tool_result(page)
                                        ),
                                    },
                                ]
                            )
                            continue

                        if tool_name == "local_system":
                            local_task = str(arguments.get("task") or arguments.get("goal") or last_user_message or "").strip()
                            if not local_task:
                                break
                            tool_call_payload = {
                                "type": "tool",
                                "tool": "local_system",
                                "arguments": {"task": local_task},
                                "reason": reason,
                            }
                            yield _build_local_tool_status_marker(
                                event_key="local-system-plan",
                                message="AI 正在规划本机操作...",
                                status="running",
                            )
                            plan, planning_logs = await self.plan_local_system_command(
                                local_task,
                                vllm_url=vllm_url,
                                model=model_id,
                                reasoning_depth=reasoning_depth,
                                top_p=top_p,
                                local_system_mode=local_system_mode,
                            )
                            if not plan:
                                failure_message = "没有生成可执行的本机操作计划，请补充更明确的路径、文件名或目标。"
                                yield _build_local_tool_status_marker(
                                    event_key="local-system-plan",
                                    message=failure_message,
                                    status="error",
                                )
                                tool_context_messages.extend(
                                    [
                                        {"role": "assistant", "content": json.dumps(tool_call_payload, ensure_ascii=False)},
                                        {
                                            "role": "user",
                                            "content": (
                                                "以下是 local_system 工具返回的结果，请基于这些结果继续判断：\n"
                                                + _format_local_system_tool_result(
                                                    user_request=local_task,
                                                    plan=None,
                                                    command="",
                                                    cwd=_get_project_root(),
                                                    output=failure_message,
                                                    return_code=None,
                                                    planning_logs=planning_logs,
                                                )
                                            ),
                                        },
                                    ]
                                )
                                continue

                            if not plan.get("should_execute", False):
                                summary = str(plan.get("summary") or plan.get("reason") or "当前请求不适合直接执行本机命令。").strip()
                                yield _build_local_tool_status_marker(
                                    event_key="local-system-plan",
                                    message=summary,
                                    status="done",
                                    block_kind="interlude",
                                )
                                tool_context_messages.extend(
                                    [
                                        {"role": "assistant", "content": json.dumps(tool_call_payload, ensure_ascii=False)},
                                        {
                                            "role": "user",
                                            "content": (
                                                "以下是 local_system 工具返回的结果，请基于这些结果继续判断：\n"
                                                + _format_local_system_tool_result(
                                                    user_request=local_task,
                                                    plan=plan,
                                                    command="",
                                                    cwd=str(plan.get("cwd") or _get_project_root()).strip(),
                                                    output=summary,
                                                    return_code=None,
                                                    planning_logs=planning_logs,
                                                )
                                            ),
                                        },
                                    ]
                                )
                                continue

                            command = str(plan.get("command") or "").strip()
                            cwd = str(plan.get("cwd") or _get_project_root()).strip()
                            summary = str(plan.get("summary") or "执行本机操作").strip()
                            command_preview = f"{summary}\n工作目录：{cwd}\n命令：{command}"
                            risk = _classify_local_command_risk(command)

                            if not _is_safe_local_command(command, local_system_mode):
                                if risk == "mutation" and _normalize_local_system_mode(local_system_mode) != "operate":
                                    failure_message = "这个请求需要更高的本机操作权限。你可以仅本次允许、对当前会话开启操作模式，或直接拒绝。"
                                    yield _build_local_tool_status_marker(
                                        event_key="local-system-upgrade",
                                        message=failure_message,
                                        status="error",
                                        block_kind="interlude",
                                        title="本机操作授权",
                                        extra_payload={
                                            "confirm_action": "switch_local_system_mode",
                                            "confirm_mode": "operate",
                                            "confirm_once_label": "仅本次允许",
                                            "confirm_label": "本对话不再询问",
                                            "dismiss_label": "拒绝",
                                            "retry_content": local_task,
                                        },
                                    )
                                    tool_context_messages.extend(
                                        [
                                            {"role": "assistant", "content": json.dumps(tool_call_payload, ensure_ascii=False)},
                                            {
                                                "role": "user",
                                                "content": (
                                                    "以下是 local_system 工具返回的结果，请基于这些结果继续判断：\n"
                                                    + _format_local_system_tool_result(
                                                        user_request=local_task,
                                                        plan=plan,
                                                        command=command,
                                                        cwd=cwd,
                                                        output=failure_message,
                                                        return_code=1,
                                                        planning_logs=planning_logs,
                                                    )
                                                ),
                                            },
                                        ]
                                    )
                                    continue
                                failure_message = "当前会话模式下已拒绝执行该本机命令。你可以切换到“操作模式”后再试，或换成更明确的安全命令。"
                                yield _build_local_tool_status_marker(
                                    event_key="local-system-run",
                                    message=failure_message,
                                    status="error",
                                )
                                tool_context_messages.extend(
                                    [
                                        {"role": "assistant", "content": json.dumps(tool_call_payload, ensure_ascii=False)},
                                        {
                                            "role": "user",
                                            "content": (
                                                "以下是 local_system 工具返回的结果，请基于这些结果继续判断：\n"
                                                + _format_local_system_tool_result(
                                                    user_request=local_task,
                                                    plan=plan,
                                                    command=command,
                                                    cwd=cwd,
                                                    output=failure_message,
                                                    return_code=1,
                                                    planning_logs=planning_logs,
                                                )
                                            ),
                                        },
                                    ]
                                )
                                continue

                            yield _build_local_tool_status_marker(
                                event_key="local-system-run",
                                message=command_preview,
                                status="running",
                            )
                            return_code, command_output = await self.run_local_system_command(command, cwd=cwd)
                            output_preview = _trim_local_tool_text(command_output)
                            completion_message = command_preview
                            if output_preview:
                                completion_message += f"\n输出：{output_preview}"
                            yield _build_local_tool_status_marker(
                                event_key="local-system-run",
                                message=completion_message,
                                status="done" if return_code == 0 else "error",
                            )
                            tool_context_messages.extend(
                                [
                                    {"role": "assistant", "content": json.dumps(tool_call_payload, ensure_ascii=False)},
                                    {
                                        "role": "user",
                                        "content": (
                                            "以下是 local_system 工具返回的结果，请基于这些本机执行结果继续判断或直接回答：\n"
                                            + _format_local_system_tool_result(
                                                user_request=local_task,
                                                plan=plan,
                                                command=command,
                                                cwd=cwd,
                                                output=command_output,
                                                return_code=return_code,
                                                planning_logs=planning_logs,
                                            )
                                        ),
                                    },
                                ]
                            )
                            continue

                        break
            except Exception as exc:
                print(f"[ERROR] [SmartChat] agentic 工具决策失败: {exc}")

        elif last_user_message and normalized_web_search_mode != "disabled":
            try:
                if force_web_search:
                    need_search = True
                    need_current_time = True
                    search_query = (last_user_message or "").strip()
                    yield "AI 正在联网检索最新资料...\n\n"
                    augmented_prompt, research_info = await maybe_augment_prompt_with_web_research(
                        search_query,
                        scenario="chat",
                        force_search=True,
                        search_engine=search_engine,
                    )
                    if research_info and research_info.get("enabled"):
                        yield build_research_status_event(
                            "success",
                            "联网检索成功，已优先接入最新公开资料",
                            provider=research_info.get("provider"),
                            results_count=research_info.get("results_count", 0),
                            query=research_info.get("query", ""),
                        )
                        if research_info.get("results"):
                            yield build_research_sources_event(
                                research_info.get("query", ""),
                                research_info.get("provider", ""),
                                research_info.get("results", []),
                            )
                        injected = _inject_text_into_last_user_message(augmented_messages, augmented_prompt)
                        if injected:
                            supplemental_system_prompts.append(
                                "以下联网检索资料是本轮回答的最新事实基线。"
                                "凡涉及当前动态、政策、数据、现状、趋势、时间点的表述，必须优先依据这些资料回答；"
                                "如果资料不足，请明确保持谨慎，不要用过时记忆覆盖最新资料。"
                            )
                    else:
                        yield build_research_status_event(
                            "fallback",
                            research_info.get("reason", "联网检索失败，已降级为本地生成") if research_info else "联网检索失败，已降级为本地生成",
                            provider=research_info.get("provider", "国内搜索源") if research_info else "国内搜索源",
                            results_count=research_info.get("results_count", 0) if research_info else 0,
                            query=research_info.get("query", search_query) if research_info else search_query,
                        )
                else:
                    yield "AI 正在分析您的问题...\n\n"
                    judge_prompt = f"""你是一个智能助手，需要判断用户的问题是否需要查询最新的互联网信息。

**当前时间信息（重要参考）：**
- 当前日期：{current_date_str}
- 当前星期：{CHAT_WEEKDAY_NAMES[current_weekday]}
- 当前时间：{current_time.strftime("%H:%M:%S")}
- 今天是：{current_time.strftime("%Y-%m-%d")}

请分析以下用户问题，分别判断：
1. 是否需要联网搜索最新资料
2. 是否需要把系统当前时间信息提供给回答模型

用户问题：{last_user_message}

## 判断标准
**需要联网搜索的情况：**
1. 需要实时/最新数据（如天气、新闻、股票、政策、汇率等）
2. 涉及具体事件、人物、地点的最新情况
3. 询问当前状态、现状、趋势预测
4. 要求查找、检索、查询某类信息
5. 时间相关的查询（今天、明天、后天、最近、本周、下周、未来一周等）
6. 超出训练数据范围的内容

**需要提供系统当前时间信息的情况：**
1. 用户直接询问当前日期、星期、时间、时刻
2. 用户提到今天、明天、后天、本周、下周、最近、未来一周等相对时间
3. 用户虽然不需要联网，但答案必须以“现在是哪一天/几点”为基准

**不需要联网搜索的情况：**
1. 常识性问题、定义解释
2. 逻辑推理、数学计算
3. 创作类任务（写作、翻译、总结等）
4. 代码编写、技术问题解答
5. 普通问候、闲聊
6. 文本处理/生成任务
7. 系统指令/任务描述

## 返回格式
{{"need_search": true/false, "need_current_time": true/false, "reason": "简要说明原因（不超过20字）", "search_query": "如果需要搜索，提供优化的搜索关键词；否则为空字符串", "time_context": "如果涉及时间，说明具体的日期信息"}}"""

                    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                        judge_max_tokens = normalize_max_tokens(
                            500,
                            estimated_input_tokens=len(judge_prompt),
                        )
                        judge_payload = apply_reasoning_depth_settings(
                            {
                                "model": model_id,
                                "messages": [{"role": "user", "content": with_no_think_instruction(judge_prompt)}],
                                "temperature": 0.1,
                                "top_p": top_p,
                                "max_tokens": judge_max_tokens,
                                "skip_special_tokens": True,
                            },
                            reasoning_depth,
                        )
                        response = await client.post(
                            f"{vllm_url}/chat/completions",
                            json=judge_payload,
                        )
                    # #region debug-point F:judge-response
                    _debug_emit("F", "service.py:stream_smart_chat", "联网判断接口返回", {"url": f"{vllm_url}/chat/completions", "status_code": response.status_code})
                    # #endregion

                    if response.status_code == 200:
                        result = response.json()
                        message = result.get("choices", [{}])[0].get("message", {})
                        ai_response = strip_thinking_output(message.get("content", "") or message.get("reasoning_content", ""))
                        judge_result = _extract_json_object(ai_response)
                        if isinstance(judge_result, dict):
                            need_search = bool(judge_result.get("need_search", False))
                            need_current_time = bool(judge_result.get("need_current_time", False)) or need_current_time
                            search_reason = judge_result.get("reason", "")
                            search_query = (judge_result.get("search_query", "") or last_user_message).strip()
                            time_context = (judge_result.get("time_context", "") or "").strip()
                            if time_context:
                                need_current_time = True
                        else:
                            need_search = heuristic_need_search
                            need_current_time = need_current_time or need_search
                            search_query = heuristic_search_query or last_user_message
                            search_reason = ""

                        if need_search:
                            augmented_prompt, research_info = await maybe_augment_prompt_with_web_research(
                                search_query,
                                scenario="chat",
                                search_engine=search_engine,
                            )
                            if research_info and research_info.get("enabled"):
                                yield build_research_status_event(
                                    "success",
                                    f"AI 判断需要联网：{search_reason or '已获取最新资料'}",
                                    provider=research_info.get("provider"),
                                    results_count=research_info.get("results_count", 0),
                                    query=research_info.get("query", search_query),
                                )
                                if research_info.get("results"):
                                    yield build_research_sources_event(
                                        research_info.get("query", search_query),
                                        research_info.get("provider", ""),
                                        research_info.get("results", []),
                                    )
                                if augmented_messages and augmented_messages[-1].get("role") == "user":
                                    augmented_messages[-1]["content"] = _replace_text_in_message_content(
                                        augmented_messages[-1].get("content", ""),
                                        augmented_prompt,
                                    )
                            else:
                                yield build_research_status_event(
                                    "fallback",
                                    research_info.get("reason", "联网检索失败，已降级为本地生成") if research_info else "联网检索失败，已降级为本地生成",
                                    provider=research_info.get("provider", "国内搜索源") if research_info else "国内搜索源",
                                    results_count=research_info.get("results_count", 0) if research_info else 0,
                                    query=research_info.get("query", search_query) if research_info else search_query,
                                )
                    else:
                        need_search = heuristic_need_search
                        need_current_time = need_current_time or need_search
            except Exception as exc:
                # #region debug-point F:search-exception
                _debug_emit("F", "service.py:stream_smart_chat", "联网判断异常", {"error_type": type(exc).__name__, "error": str(exc)})
                # #endregion
                print(f"[ERROR] [SmartChat] 联网搜索判断失败: {exc}")
                need_search = heuristic_need_search
                need_current_time = need_current_time or need_search

        if allow_rich_markdown:
            system_prompt = ASSISTANT_IDENTITY_PROMPT + """请遵循以下输出规范：

1. 直接回答问题，不要解释思考过程、判断逻辑或工具调用。
2. 允许自然使用 Markdown 小标题、列表、表格、引用、代码块组织答案。
3. 可少量使用贴切 emoji 强化层次，但不要滥用。
4. 优先清晰排版，重要信息分段展示；对比信息优先用表格。
5. 用流畅中文表达，不要输出 JSON、提示词、工具元信息或过程说明。
6. 保持专业、客观的语气。
7. 当问题涉及时间时，必须依据系统提供的当前日期信息。"""
        else:
            system_prompt = ASSISTANT_IDENTITY_PROMPT + """请遵循以下输出规范：

1. 直接回答问题，不要解释思考过程、判断逻辑或工具调用。
2. 不要使用 Markdown 标题符号。
3. 不要使用 emoji。
4. 用自然、流畅的中文表达。
5. 如需分段，使用空行；如需列举，使用数字或短横线。
6. 保持专业、客观，避免套话。
7. 当问题涉及时间时，必须使用系统提供的当前日期信息。"""

        runtime_context_prompt = ""
        if need_current_time:
            runtime_context_prompt = _format_chat_time_context(current_time, time_context)

        outbound_messages = [{"role": "system", "content": system_prompt}]
        if runtime_context_prompt:
            outbound_messages.append({"role": "system", "content": runtime_context_prompt})
        for supplemental_prompt in supplemental_system_prompts:
            if str(supplemental_prompt or "").strip():
                outbound_messages.append({"role": "system", "content": supplemental_prompt})
        if tool_context_messages:
            outbound_messages.append(
                {
                    "role": "system",
                    "content": (
                        "如果后续消息中包含 web_search、web_fetch 或 local_system 的工具结果，它们就是本轮回答可用的真实外部信息。"
                        "凡涉及现状、动态、数据、政策、时间点或网页内容的表述，优先依据网页工具结果回答；"
                        "凡涉及当前机器环境、目录结构、文件状态、命令输出的表述，优先依据 local_system 结果回答；"
                        "若资料不足，请明确保持谨慎，不要编造。"
                    ),
                }
            )
        outbound_messages.extend(augmented_messages)
        if tool_context_messages:
            outbound_messages.extend(tool_context_messages)

        safe_max_tokens = normalize_max_tokens(
            max_tokens,
            estimated_input_tokens=sum(
                len(_extract_text_from_message_content(message.get("content", "")))
                for message in outbound_messages
                if isinstance(message, dict)
            ),
        )
        hard_output_char_limit = max(12000, safe_max_tokens * 12)
        normalized_outbound_messages = _move_system_messages_to_front(outbound_messages)

        async with httpx.AsyncClient(timeout=300.0, follow_redirects=True) as client:
            try:
                # #region debug-point G:stream-request
                _debug_emit("G", "service.py:stream_smart_chat", "发起主流式聊天请求", {"url": f"{vllm_url}/chat/completions", "message_count": len(normalized_outbound_messages or []), "safe_max_tokens": safe_max_tokens})
                # #endregion
                request_payload = apply_reasoning_depth_settings(
                    {
                        "model": model_id,
                        "messages": normalized_outbound_messages,
                        "stream": True,
                        "stream_options": {"include_usage": True},
                        "temperature": actual_temperature,
                        "top_p": top_p,
                        "max_tokens": safe_max_tokens,
                        "skip_special_tokens": True,
                    },
                    reasoning_depth,
                )
                async with client.stream(
                    "POST",
                    f"{vllm_url}/chat/completions",
                    json=request_payload,
                ) as response:
                    # #region debug-point G:stream-response
                    _debug_emit("G", "service.py:stream_smart_chat", "主流式聊天接口返回", {"url": f"{vllm_url}/chat/completions", "status_code": response.status_code})
                    # #endregion
                    if response.status_code != 200:
                        error_text = await response.aread()
                        yield f"\n[ERROR] AI 服务调用失败 (HTTP {response.status_code}): {error_text.decode('utf-8', errors='ignore')}"
                        return

                    preview_buffer = ""
                    usage_payload = None
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        data = line[6:]
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        normalized_usage = _normalize_usage_payload(chunk.get("usage"))
                        if normalized_usage:
                            usage_payload = normalized_usage
                        choice = chunk.get("choices", [{}])[0] if chunk.get("choices") else {}
                        delta = choice.get("delta", {}) if isinstance(choice, dict) else {}
                        finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
                        reasoning_text = delta.get("reasoning_content", "") or ""
                        raw_text = delta.get("content", "") or ""
                        preview_text = f"{reasoning_text}{raw_text}"
                        if preview_text:
                            preview_buffer += preview_text
                            if len(preview_buffer) >= hard_output_char_limit:
                                break
                        if reasoning_text:
                            yield build_reasoning_event(reasoning_text)
                        if raw_text:
                            yield raw_text
                        if finish_reason:
                            break

                    final_output = strip_thinking_output(preview_buffer).strip()
                    if final_output:
                        yield build_stream_event("final", replace=True)
                        async for final_chunk in stream_text_incrementally(final_output):
                            yield final_chunk
                    usage_event = build_usage_event(usage_payload)
                    if usage_event:
                        yield usage_event
            except httpx.ConnectError as exc:
                # #region debug-point G:stream-connect-error
                _debug_emit("G", "service.py:stream_smart_chat", "主流式聊天连接失败", {"error_type": type(exc).__name__, "error": str(exc), "vllm_url": vllm_url})
                # #endregion
                yield f"\n[ERROR] 无法连接到 AI 服务 ({vllm_url})：{str(exc)}\n请检查 vLLM 是否已启动"
            except httpx.TimeoutException as exc:
                # #region debug-point G:stream-timeout
                _debug_emit("G", "service.py:stream_smart_chat", "主流式聊天超时", {"error_type": type(exc).__name__, "error": str(exc), "vllm_url": vllm_url})
                # #endregion
                yield f"\n[ERROR] AI 服务请求超时：{str(exc)}\n请检查网络连接或增加超时时间"
            except Exception as exc:
                import traceback

                # #region debug-point G:stream-exception
                _debug_emit("G", "service.py:stream_smart_chat", "主流式聊天异常", {"error_type": type(exc).__name__, "error": str(exc), "vllm_url": vllm_url})
                # #endregion
                yield f"\n[ERROR] 对话失败：{str(exc)}\n\n详细错误:\n{traceback.format_exc()}"

    async def process_chat(
        self,
        *,
        messages: list,
        vllm_url: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_depth: Optional[str] = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        max_tokens: int = 4096,
        attachments: Optional[list] = None,
        search_engine: Optional[str] = "auto",
        force_web_search: bool = False,
        web_search_mode: Optional[str] = None,
        local_system_mode: Optional[str] = "auto",
    ) -> AsyncGenerator[str, None]:
        # #region debug-point H:process-entry
        _debug_emit("H", "service.py:process_chat", "进入智能对话主入口", {"vllm_url": vllm_url, "attachments_count": len(attachments or []), "search_engine": search_engine, "force_web_search": force_web_search, "web_search_mode": web_search_mode, "local_system_mode": local_system_mode, "message_count": len(messages or [])})
        # #endregion
        if not messages:
            raise HTTPException(status_code=400, detail="请提供对话消息")

        resolved_model = await resolve_model_id_async(model, vllm_url)
        attachments = attachments or []
        last_user_text = ""
        pending_install_context = None
        if isinstance(messages, list):
            for msg in reversed(messages):
                if isinstance(msg, dict) and msg.get("role") == "user":
                    content = msg.get("content", "")
                    last_user_text = content if isinstance(content, str) else _extract_text_from_message_content(content)
                    break
            pending_install_context = _find_pending_install_context(messages)

        effective_attachments = _resolve_effective_chat_attachments(messages, attachments)
        intent_result, _intent_logs = await self.classify_chat_intent(
            last_user_text,
            attachments=effective_attachments,
            has_pending_install_context=bool(pending_install_context),
            vllm_url=vllm_url,
            model=resolved_model,
            reasoning_depth=reasoning_depth,
            top_p=top_p,
        )
        chat_intent = str(intent_result.get("intent") or "general_chat")
        install_target_from_intent = str(intent_result.get("install_target") or "").strip()
        # #region debug-point H:intent-result
        _debug_emit("H", "service.py:process_chat", "意图分类完成", {"chat_intent": chat_intent, "install_target": install_target_from_intent, "last_user_text": last_user_text[:120]})
        # #endregion

        if chat_intent == "install_confirmation" and pending_install_context:
            packages_to_install, original_user_text, original_attachments, original_user_index, _install_prompt_index = pending_install_context
            yield _build_status_marker(event_type="smart_chat_tool", event_key="install-confirmation", title="依赖安装", message=f"正在安装缺失组件：{', '.join(packages_to_install)}", block_kind="tool", status="running")
            ok, install_output = _install_python_packages(packages_to_install)
            if not ok:
                yield _build_status_marker(event_type="smart_chat_tool", event_key="install-confirmation", title="依赖安装", message=f"安装失败：{install_output}" if install_output else "安装失败", block_kind="tool", status="error")
                return
            still_missing = _verify_installed_packages(packages_to_install)
            if still_missing:
                yield _build_status_marker(event_type="smart_chat_tool", event_key="install-confirmation", title="依赖安装", message=f"安装命令已执行，但当前后端进程仍未检测到这些组件：{', '.join(still_missing)}。", block_kind="tool", status="error")
                return
            yield _build_status_marker(event_type="smart_chat_tool", event_key="install-confirmation", title="依赖安装", message="安装完成，继续处理你之前的需求。", block_kind="tool", status="done")
            resumed_messages = list(messages[:original_user_index]) if isinstance(messages, list) else []
            resumed_messages.append({"role": "user", "content": original_user_text, "attachments": original_attachments})
            resumed_messages.append({"role": "system", "content": "上一轮缺失组件已安装完成。请直接处理刚才那条真实用户需求，不要再次进入安装确认流程。"})
            async for chunk in self.process_chat(
                messages=resumed_messages,
                vllm_url=vllm_url,
                model=resolved_model,
                reasoning_depth=reasoning_depth,
                temperature=temperature,
                top_p=top_p,
                max_tokens=max_tokens,
                attachments=original_attachments,
                search_engine=search_engine,
                force_web_search=force_web_search,
                web_search_mode=web_search_mode,
                local_system_mode=local_system_mode,
            ):
                yield chunk
            return

        if chat_intent == "local_system":
            yield _build_status_marker(event_type="smart_chat_tool", event_key="local-system-plan", title="本机操作", message="正在分析本机操作需求。", block_kind="tool", status="running")
            plan, planning_logs = await self.plan_local_system_command(last_user_text, vllm_url, model=resolved_model, reasoning_depth=reasoning_depth, top_p=top_p, local_system_mode=local_system_mode)
            for item in planning_logs:
                item = (item or "").strip()
                if item:
                    yield _build_status_marker(event_type="smart_chat_interlude", event_key="local-system-plan-log", label="本机操作", message=item, block_kind="interlude", status="done")
            if not plan:
                yield _build_status_marker(event_type="smart_chat_tool", event_key="local-system-plan", title="本机操作", message="没有生成可执行的本机操作计划，请补充更明确的路径、文件名或目标。", block_kind="tool", status="error")
                return
            if not plan.get("should_execute", False):
                yield _build_status_marker(event_type="smart_chat_interlude", event_key="local-system-plan", label="本机操作", message=str(plan.get("summary") or plan.get("reason") or "当前请求不适合直接执行本机命令。"), block_kind="interlude", status="done")
                return
            command = str(plan.get("command") or "").strip()
            cwd = str(plan.get("cwd") or _get_project_root()).strip()
            summary = str(plan.get("summary") or "执行本机操作").strip()
            risk = _classify_local_command_risk(command)
            if not _is_safe_local_command(command, local_system_mode):
                safe_fallback_plan = _default_local_operation_plan(last_user_text)
                if safe_fallback_plan and safe_fallback_plan.get("should_execute", False):
                    fallback_command = str(safe_fallback_plan.get("command") or "").strip()
                    if fallback_command and _is_safe_local_command(fallback_command, local_system_mode):
                        plan = safe_fallback_plan
                        command = fallback_command
                        cwd = str(plan.get("cwd") or _get_project_root()).strip()
                        summary = str(plan.get("summary") or "执行本机操作").strip()
                        risk = _classify_local_command_risk(command)
                if risk == "mutation" and _normalize_local_system_mode(local_system_mode) != "operate":
                    yield _build_status_marker(event_type="smart_chat_permission_prompt", event_key="local-system-upgrade", title="本机操作授权", message="这个请求需要更高的本机操作权限。你可以仅本次允许、对当前会话开启操作模式，或直接拒绝。", block_kind="interlude", status="error", extra_payload={"confirm_action": "switch_local_system_mode", "confirm_mode": "operate", "confirm_once_label": "仅本次允许", "confirm_label": "本对话不再询问", "dismiss_label": "拒绝", "retry_content": last_user_text})
                    return
                if not _is_safe_local_command(command, local_system_mode):
                    yield _build_status_marker(event_type="smart_chat_tool", event_key="local-system-run", title="本机操作", message="当前会话模式下已拒绝执行该本机命令。你可以切换到“操作模式”后再试，或换成更明确的安全命令。", block_kind="tool", status="error")
                    return
            yield _build_status_marker(event_type="smart_chat_tool", event_key="local-system-run", title="本机操作", message=f"{summary}\n工作目录：{cwd}\n命令：{command}", block_kind="tool", status="running")
            return_code, command_output = await self.run_local_system_command(command, cwd=cwd)
            output_preview = _trim_local_tool_text(command_output)
            completion_message = f"{summary}\n工作目录：{cwd}\n命令：{command}"
            if output_preview:
                completion_message += f"\n输出：{output_preview}"
            yield _build_status_marker(
                event_type="smart_chat_tool",
                event_key="local-system-run",
                title="本机操作",
                message=completion_message,
                block_kind="tool",
                status="done" if return_code == 0 else "error",
            )
            formatted_tool_result = _format_local_system_tool_result(
                user_request=last_user_text,
                plan=plan,
                command=command,
                cwd=cwd,
                output=command_output,
                return_code=return_code,
                planning_logs=planning_logs,
            )
            if return_code == 0:
                summary_text, summary_usage = await self.summarize_local_system_result(
                    user_text=last_user_text,
                    formatted_tool_result=formatted_tool_result,
                    vllm_url=vllm_url,
                    model=resolved_model,
                    reasoning_depth=reasoning_depth,
                    temperature=temperature,
                    top_p=top_p,
                    max_tokens=max_tokens,
                )
                if summary_text:
                    yield build_stream_event("final", replace=False)
                    async for final_chunk in stream_text_incrementally(summary_text):
                        yield final_chunk
                usage_event = build_usage_event(summary_usage)
                if usage_event:
                    yield usage_event
            return

        if chat_intent == "install_request":
            install_target = install_target_from_intent or _extract_install_target(last_user_text)
            if not install_target:
                yield _build_status_marker(event_type="smart_chat_tool", event_key="install-request", title="安装任务", message="没有识别到明确的安装目标，请直接说“帮我安装 包名/软件名”。", block_kind="tool", status="error")
                return
            yield _build_status_marker(event_type="smart_chat_tool", event_key="install-request", title="安装任务", message=f"正在分析安装目标：{install_target}", block_kind="tool", status="running")
            plan, planning_logs = await _plan_install_command(install_target, last_user_text)
            for item in planning_logs:
                if (item or "").strip():
                    yield item + "\n"
            if not plan:
                yield _build_status_marker(event_type="smart_chat_tool", event_key="install-request", title="安装任务", message="没有为当前目标找到可执行的安装命令。你可以补充说明它是 Python 包、Node 包，还是系统软件。", block_kind="tool", status="error")
                return
            yield _build_status_marker(event_type="smart_chat_tool", event_key="install-request", title="安装任务", message=f"已选择安装命令：{plan['display_command']}", block_kind="tool", status="running")
            async for chunk in _stream_exec_command(plan["exec_args"]):
                yield chunk
            return

        missing_packages, missing_external = _collect_missing_components_for_request("", effective_attachments)
        if missing_packages:
            yield _build_status_marker(event_type="smart_chat_interlude", event_key="missing-dependencies", label="环境检测", message=f"当前环境缺少以下可安装组件：{', '.join(missing_packages)}。如果你确认安装，请直接回复“安装”或“确认安装”，我会先自动安装，再继续处理你的需求。", block_kind="interlude", status="error")
            if missing_external:
                yield _build_status_marker(event_type="smart_chat_interlude", event_key="missing-external", label="环境检测", message=f"另外当前能力还依赖这些外部组件：{', '.join(missing_external)}。", block_kind="interlude", status="error")
            return

        messages = await self.prepare_chat_messages_with_attachments(messages, effective_attachments, vllm_url, model=resolved_model)
        export_format = self.detect_chat_export_format(last_user_text)
        if chat_intent == "general_chat" and export_format:
            yield _build_status_marker(event_type="smart_chat_tool", event_key="export-artifact", title="导出生成", message=f"正在整理内容并生成{export_format.upper()}文件，请稍候。", block_kind="tool", status="running")
            try:
                summary, attachment = await self.generate_chat_export_artifact(
                    messages,
                    last_user_text,
                    export_format,
                    vllm_url=vllm_url,
                    model=resolved_model,
                    reasoning_depth=reasoning_depth,
                    temperature=temperature,
                    top_p=top_p,
                    max_tokens=max_tokens,
                )
                yield _build_status_marker(event_type="smart_chat_tool", event_key="export-artifact", title="导出生成", message=summary, block_kind="tool", status="done")
                yield self.format_chat_file_marker(attachment) + "\n"
            except HTTPException as exc:
                detail = exc.detail if isinstance(exc.detail, str) else "导出失败"
                yield _build_status_marker(event_type="smart_chat_tool", event_key="export-artifact", title="导出生成", message=detail, block_kind="tool", status="error")
            except Exception as exc:
                yield _build_status_marker(event_type="smart_chat_tool", event_key="export-artifact", title="导出生成", message=f"导出失败：{type(exc).__name__}: {exc}", block_kind="tool", status="error")
            return

        resolved_web_search_mode = str(web_search_mode or "agentic").strip().lower() or "agentic"
        async for chunk in self.stream_smart_chat(
            messages,
            vllm_url=vllm_url,
            max_tokens=max_tokens,
            search_engine=search_engine,
            force_web_search=force_web_search,
            web_search_mode=resolved_web_search_mode,
            model=resolved_model,
            reasoning_depth=reasoning_depth,
            temperature=temperature,
            top_p=top_p,
            local_system_mode=local_system_mode,
            allow_rich_markdown=True,
        ):
            yield chunk
