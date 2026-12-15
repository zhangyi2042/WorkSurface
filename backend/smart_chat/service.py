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
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

import httpx
from fastapi import HTTPException

from export_generator import ExportGenerator
from reasoning_utils import (
    DEFAULT_MIN_OUTPUT_TOKENS,
    DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN,
    DEFAULT_VLLM_CONTEXT_LIMIT,
    apply_reasoning_depth_settings as _shared_apply_reasoning_depth_settings,
    clone_messages as _clone_messages,
    extract_text_from_message_content as _extract_text_from_message_content,
    move_system_messages_to_front as _move_system_messages_to_front,
    normalize_max_tokens as _shared_normalize_max_tokens,
    with_no_think_instruction,
)
from stream_output import (
    build_reasoning_event,
    build_stream_event,
    stream_text_incrementally,
    strip_thinking_output,
)
from .agentic_utils import (
    build_agentic_web_tool_prompt as _build_agentic_web_tool_prompt,
    build_computer_use_tool_context_message as _build_computer_use_tool_context_message,
    build_computer_use_tool_result as _build_computer_use_tool_result,
    build_local_system_tool_context_message as _shared_build_local_system_tool_context_message,
    build_local_tool_status_marker as _build_local_tool_status_marker,
    build_prefixed_tool_result_message as _build_prefixed_tool_result_message,
    build_tool_call_message as _build_tool_call_message,
    build_web_fetch_tool_context_message as _build_web_fetch_tool_context_message,
    build_web_search_tool_context_message as _build_web_search_tool_context_message,
    computer_use_goal_completion_hint as _computer_use_goal_completion_hint,
    computer_use_request_needs_action as _computer_use_request_needs_action,
    extract_computer_target_ref as _extract_computer_target_ref,
    extract_requested_input_text as _extract_requested_input_text,
    format_computer_app_list as _format_computer_app_list,
    format_computer_elements as _format_computer_elements,
    format_local_system_tool_result as _shared_format_local_system_tool_result,
    format_web_fetch_tool_result as _format_web_fetch_tool_result,
    format_web_search_tool_result as _format_web_search_tool_result,
    merge_web_sources as _merge_web_sources,
    normalize_computer_use_call as _normalize_computer_use_call,
    normalize_web_search_mode as _normalize_web_search_mode,
    sanitize_assistant_final_output as _sanitize_assistant_final_output,
    trim_local_tool_text as _trim_local_tool_text,
)
from .computer_use import ComputerUseError, WindowsComputerUse
from .local_system_policy import (
    classify_local_command_risk as _classify_local_command_risk,
    is_safe_local_command as _is_safe_local_command,
    normalize_local_system_mode as _normalize_local_system_mode,
)
from .memory_store import MemoryStore, render_memories_prompt
from .mcp_manager import McpManager
from .skill_manager import SkillManager
from .tool_catalog import get_default_catalog
from .tools_builtin import BuiltinToolContext, execute_builtin_tool, is_builtin_tool
from .vllm import (
    DEFAULT_MODEL_ID,
    DEFAULT_VLLM_URL,
    build_vllm_models_url_candidates,
    get_configured_model_id,
    normalize_vllm_base_url,
    resolve_model_id_async,
)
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
USAGE_EVENT_MARKER = "[[USAGE]]"


def _get_project_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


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
    return _shared_format_local_system_tool_result(
        user_request=user_request,
        plan=plan,
        command=command,
        cwd=cwd,
        output=output,
        return_code=return_code,
        planning_logs=planning_logs,
        project_root=_get_project_root(),
    )


def _build_local_system_tool_context_message(
    *,
    user_request: str,
    plan: Optional[dict],
    command: str,
    cwd: str,
    output: str,
    return_code: Optional[int],
    planning_logs: Optional[list[str]] = None,
    intro: str = "以下是 local_system 工具返回的结果，请基于这些结果继续判断：\n",
) -> dict[str, Any]:
    return _shared_build_local_system_tool_context_message(
        user_request=user_request,
        plan=plan,
        command=command,
        cwd=cwd,
        output=output,
        return_code=return_code,
        planning_logs=planning_logs,
        project_root=_get_project_root(),
        intro=intro,
    )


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


def apply_reasoning_depth_settings(
    payload: dict,
    reasoning_depth: Optional[str],
    *,
    include_reasoning: bool = True,
) -> dict:
    return _shared_apply_reasoning_depth_settings(
        payload,
        reasoning_depth,
        include_reasoning=include_reasoning,
        log=print,
    )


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


def normalize_max_tokens(
    requested_max_tokens: Optional[int],
    *,
    estimated_input_tokens: int,
    context_limit: int = DEFAULT_VLLM_CONTEXT_LIMIT,
    safety_margin: int = DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN,
    min_output_tokens: int = DEFAULT_MIN_OUTPUT_TOKENS,
) -> int:
    return _shared_normalize_max_tokens(
        requested_max_tokens,
        estimated_input_tokens=estimated_input_tokens,
        context_limit=context_limit,
        safety_margin=safety_margin,
        min_output_tokens=min_output_tokens,
    )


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
    if _is_computer_use_request(normalized):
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


def _is_computer_use_request(text: str) -> bool:
    normalized = (text or "").strip().lower()
    if not normalized:
        return False
    strong_keywords = [
        "打开",
        "切换到",
        "点击",
        "双击",
        "输入",
        "填写",
        "滚动",
        "窗口",
        "界面",
        "按钮",
        "菜单",
        "软件",
        "应用",
        "微信",
        "qq",
        "浏览器",
        "记事本",
        "资源管理器",
        "控制电脑",
        "操作电脑",
        "操作本地电脑",
    ]
    if any(keyword in normalized for keyword in strong_keywords):
        return True
    if re.search(r"(打开|点击|输入|填写|滚动|切换).{0,12}(软件|应用|窗口|界面|按钮|菜单)", normalized):
        return True
    if re.search(r"(软件|应用|窗口|界面|按钮|菜单).{0,12}(打开|点击|输入|填写|滚动|切换)", normalized):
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

    if _is_computer_use_request(user_text):
        return {
            "intent": "general_chat",
            "confidence": 0.66,
            "reason": "桌面控制请求交给 agentic 工具",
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


@dataclass
class AgenticPlannerState:
    supplemental_system_prompts: list[str] = field(default_factory=list)
    tool_context_messages: list[dict[str, Any]] = field(default_factory=list)
    collected_web_sources: list[dict[str, Any]] = field(default_factory=list)
    research_info: dict[str, Any] | None = None
    need_search: bool = False
    last_computer_target: dict[str, Any] | None = None
    last_computer_snapshot: dict[str, Any] | None = None
    computer_goal_requires_action: bool = False
    computer_goal_completed: bool = False
    computer_force_continue_count: int = 0
    computer_tool_enabled: bool = False
    agentic_tools: list[str] = field(default_factory=list)
    todo_items: list[dict[str, Any]] = field(default_factory=list)


class SmartChatService:
    def __init__(self, deps: SmartChatRouteDeps) -> None:
        self.deps = deps
        self.computer_use = WindowsComputerUse()
        self.tool_catalog = get_default_catalog()
        self.skill_manager = SkillManager.from_default_roots(
            Path(__file__).resolve().parent.parent,
            Path(_get_project_root()),
        )
        self.memory_store = MemoryStore(
            Path(_get_project_root()) / ".worksurface-data" / "agent_memory.json"
        )
        self.mcp_manager = McpManager(_get_project_root(), self.tool_catalog)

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
- general_chat：凡是“打开某个软件/窗口、点击按钮、在界面里输入文字、查看桌面窗口内容、控制本地电脑界面”这类桌面控制请求，也归 general_chat，后续会由 agentic 工具决定是否调用 computer_use。
- local_system：只有当用户明确要操作本机文件、目录、路径、环境变量、磁盘、命令版本、网络共享/局域网设备/扫描仪/打印机诊断，或明确要求执行 PowerShell/cmd/终端命令时才选这个。
- install_request：只有当用户明确要求在本机安装某个软件、包、依赖、模块时才选这个。
- install_confirmation：只有当当前消息是在回应“是否安装缺失组件”的上下文，并且用户明确表示同意安装时才选这个。

重要约束：
- 如果不确定，必须返回 general_chat。
- 只要请求的核心是“理解附件内容再完成任务”，无论附件是什么，都必须返回 general_chat。
- 只要请求核心是“控制图形界面上的软件或窗口”，不要返回 local_system，要返回 general_chat。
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

    def _is_deep_report_request(self, user_text: str, export_format: str | None) -> bool:
        """识别需要深度调研流水线的长文报告需求。

        判定：导出格式为 word/pdf，主题是报告/调研/分析类，
        且（明确字数 ≥2000 或 属于市场调研类且要求联网/真实数据/图表）。
        普通的"把对话整理成 word"仍走轻量导出路径。
        """
        if export_format not in {"word", "pdf"}:
            return False
        text = (user_text or "").strip()
        if not text:
            return False
        if not re.search(r"(报告|调研|白皮书|研究|分析)", text):
            return False
        try:
            from document import _extract_requested_word_count

            word_count = _extract_requested_word_count(text)
        except Exception:
            word_count = None
        if word_count and word_count >= 2000:
            return True
        if re.search(r"(市场调研|研究报告|调研报告|行业报告|行业分析|深度分析|可行性研究|竞品分析)", text) and re.search(
            r"(联网|真实|互联网|最新|数据|图表)", text
        ):
            return True
        return False

    async def _run_deep_report_export(
        self,
        user_text: str,
        export_format: str,
        *,
        vllm_url: Optional[str],
        model: Optional[str],
        reasoning_depth: Optional[str],
        temperature: Optional[float],
        top_p: Optional[float],
        search_engine: Optional[str],
    ) -> AsyncGenerator[str, None]:
        """调用深度调研流水线生成报告文档并导出为文件附件（流式输出进度与结果）。"""
        yield _build_status_marker(
            event_type="smart_chat_tool",
            event_key="deep-report",
            title="深度调研报告",
            message="已识别为深度调研报告需求，正在规划大纲与检索策略...",
            block_kind="tool",
            status="running",
        )
        try:
            from deep_research import stream_deep_research_document
            from document import _extract_first_json_object, _extract_requested_section_count, _extract_requested_word_count
        except Exception as exc:
            yield _build_status_marker(
                event_type="smart_chat_tool",
                event_key="deep-report",
                title="深度调研报告",
                message=f"深度调研模块加载失败：{type(exc).__name__}: {exc}",
                block_kind="tool",
                status="error",
            )
            return

        full_text = ""
        status_cursor = 0
        try:
            async for chunk in stream_deep_research_document(
                user_text,
                vllm_url=vllm_url or DEFAULT_VLLM_URL,
                model_id=model or DEFAULT_MODEL_ID,
                search_engine=search_engine,
                reasoning_depth=reasoning_depth,
                temperature=temperature,
                top_p=top_p,
                target_word_count=_extract_requested_word_count(user_text),
                section_count=_extract_requested_section_count(user_text),
            ):
                full_text += chunk
                # 增量提取流水线进度事件，转成对话状态标记实时展示
                while True:
                    marker_index = full_text.find("[[STATUS]]", status_cursor)
                    if marker_index < 0:
                        break
                    line_end = full_text.find("\n", marker_index)
                    if line_end < 0:
                        break
                    status_cursor = line_end + 1
                    try:
                        payload = json.loads(full_text[marker_index + len("[[STATUS]]"):line_end])
                    except Exception:
                        continue
                    if payload.get("type") == "web_research_status":
                        yield _build_status_marker(
                            event_type="smart_chat_tool",
                            event_key="deep-report",
                            title="深度调研报告",
                            message=str(payload.get("message") or "处理中..."),
                            block_kind="tool",
                            status="running",
                        )
        except Exception as exc:
            yield _build_status_marker(
                event_type="smart_chat_tool",
                event_key="deep-report",
                title="深度调研报告",
                message=f"报告生成失败：{type(exc).__name__}: {exc}",
                block_kind="tool",
                status="error",
            )
            return

        # 最终文档 JSON 位于 [[STREAM]] final 标记之后
        final_text = full_text
        stream_marker_index = full_text.rfind("[[STREAM]]")
        if stream_marker_index >= 0:
            marker_line_end = full_text.find("\n", stream_marker_index)
            if marker_line_end >= 0:
                final_text = full_text[marker_line_end + 1:]
        document_data = _extract_first_json_object(final_text)
        if not isinstance(document_data, dict) or not document_data.get("sections"):
            yield _build_status_marker(
                event_type="smart_chat_tool",
                event_key="deep-report",
                title="深度调研报告",
                message="报告生成失败：未能解析出有效的文档内容，请重试。",
                block_kind="tool",
                status="error",
            )
            return

        try:
            title = str(document_data.get("title") or "深度调研报告").strip() or "深度调研报告"
            generator = ExportGenerator(data=document_data, doc_type="report")
            if export_format == "pdf":
                content_bytes = generator.generate_pdf()
                filename = f"{title}.pdf"
                mime_type = "application/pdf"
            else:
                content_bytes = generator.generate_word()
                filename = f"{title}.docx"
                mime_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            attachment = self._build_chat_export_attachment(filename, content_bytes, mime_type)
        except Exception as exc:
            yield _build_status_marker(
                event_type="smart_chat_tool",
                event_key="deep-report",
                title="深度调研报告",
                message=f"文件导出失败：{type(exc).__name__}: {exc}",
                block_kind="tool",
                status="error",
            )
            return

        sections = document_data.get("sections") if isinstance(document_data.get("sections"), list) else []
        visuals = document_data.get("visuals") if isinstance(document_data.get("visuals"), list) else []
        data_sources = document_data.get("data_sources") if isinstance(document_data.get("data_sources"), list) else []
        char_count = len(str(document_data.get("summary") or "")) + sum(
            len(str(section.get("content") or "")) for section in sections if isinstance(section, dict)
        )
        yield _build_status_marker(
            event_type="smart_chat_tool",
            event_key="deep-report",
            title="深度调研报告",
            message=f"报告《{title}》已生成：共 {len(sections)} 章、约 {char_count} 字、{len(visuals)} 个图表、{len(data_sources)} 个数据来源。",
            block_kind="tool",
            status="done",
        )
        yield self.format_chat_file_marker(attachment) + "\n"
        yield (
            f"已完成深度调研报告《{title}》。\n\n"
            f"- 规模：{len(sections)} 章，约 {char_count} 字\n"
            f"- 图表：{len(visuals)} 个（数据均来自联网检索事实）\n"
            f"- 来源：{len(data_sources)} 个公开数据来源，已在文末列出\n\n"
            f"文件已生成，点击上方附件即可下载。"
        )

    async def build_agentic_planner_state(
        self,
        *,
        last_user_message: str,
        inbound_system_prompts: list[str],
    ) -> AgenticPlannerState:
        computer_status = await self.computer_use.get_status()
        computer_tool_enabled = bool(computer_status.get("available"))
        try:
            await self.mcp_manager.ensure_started()
        except Exception as exc:
            print(f"[WARN] [SmartChat] MCP server 启动失败（忽略，不影响对话）: {exc}")
        agentic_tools = self.tool_catalog.available_names(
            {"computer_available": computer_tool_enabled}
        )
        supplemental_system_prompts = list(inbound_system_prompts)
        try:
            self.skill_manager.reload()
            matched_skills = self.skill_manager.match(last_user_message)
            skill_prompt = self.skill_manager.render_skill_prompt(matched_skills)
            if skill_prompt:
                supplemental_system_prompts.append(skill_prompt)
        except Exception as exc:
            print(f"[WARN] [SmartChat] 技能匹配失败: {exc}")
        try:
            related_memories = self.memory_store.search(last_user_message, limit=3)
            memory_prompt = render_memories_prompt(related_memories)
            if memory_prompt:
                supplemental_system_prompts.append(memory_prompt)
        except Exception as exc:
            print(f"[WARN] [SmartChat] 记忆检索失败: {exc}")
        return AgenticPlannerState(
            supplemental_system_prompts=supplemental_system_prompts,
            computer_goal_requires_action=_computer_use_request_needs_action(last_user_message),
            computer_tool_enabled=computer_tool_enabled,
            agentic_tools=agentic_tools,
        )

    def build_agentic_planner_messages(
        self,
        *,
        planner_state: AgenticPlannerState,
        augmented_messages: list[dict[str, Any]],
        current_time: datetime,
        need_current_time: bool,
        time_context: str,
        force_web_search: bool,
    ) -> list[dict[str, Any]]:
        planner_messages = [
            {
                "role": "system",
                "content": self.tool_catalog.render_planner_prompt(
                    current_time,
                    allowed_tools=planner_state.agentic_tools,
                    ctx={"computer_available": planner_state.computer_tool_enabled},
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
        for supplemental_prompt in planner_state.supplemental_system_prompts:
            if str(supplemental_prompt or "").strip():
                planner_messages.append({"role": "system", "content": str(supplemental_prompt).strip()})
        planner_messages.extend(augmented_messages)
        planner_messages.extend(planner_state.tool_context_messages)
        return planner_messages

    async def _compact_tool_context_if_needed(
        self,
        planner_state: AgenticPlannerState,
        client: httpx.AsyncClient,
        *,
        vllm_url: str,
        model_id: str,
        reasoning_depth: Optional[str],
        top_p: Optional[float],
    ) -> None:
        """会话压缩（移植自 openhanako session-compactor 的思路）：
        工具上下文过长时，用 LLM 把早期的工具调用记录压缩成摘要，保留最近一轮原文。"""
        messages = planner_state.tool_context_messages
        if len(messages) <= 4:
            return
        total_chars = sum(len(str(msg.get("content") or "")) for msg in messages)
        if total_chars <= 12000:
            return
        old_messages, keep_messages = messages[:-2], messages[-2:]
        digest_source = "\n\n".join(
            str(msg.get("content") or "")[:2000] for msg in old_messages
        )
        try:
            summary = await self.request_chat_completion_once(
                client,
                vllm_url=vllm_url,
                model_id=model_id,
                messages=[
                    {
                        "role": "system",
                        "content": "你是上下文压缩器。把以下工具调用与结果压缩成一份简洁摘要（不超过600字），保留关键事实、数据、路径、结论，丢弃过程性细节。",
                    },
                    {"role": "user", "content": digest_source},
                ],
                max_tokens=800,
                reasoning_depth=reasoning_depth,
                temperature=0.2,
                top_p=top_p,
            )
        except Exception as exc:
            print(f"[WARN] [SmartChat] 工具上下文压缩失败: {exc}")
            return
        summary = (summary or "").strip()
        if not summary:
            return
        planner_state.tool_context_messages = [
            {"role": "user", "content": f"【此前工具执行摘要】\n{summary}"},
            *keep_messages,
        ]

    async def execute_agentic_web_search_tool(
        self,
        *,
        arguments: dict[str, Any],
        reason: str,
        tool_round: int,
        last_user_message: str,
        search_engine: Optional[str],
        planner_state: AgenticPlannerState,
    ) -> tuple[bool, bool, list[str]]:
        search_query = str(arguments.get("query") or last_user_message or "").strip()
        if not search_query:
            return True, False, []
        try:
            max_results = max(1, min(8, int(arguments.get("max_results") or 5)))
        except Exception:
            max_results = 5
        status_events = [
            build_research_status_event(
                "running",
                "AI 正在联网检索最新资料...",
                query=search_query,
                tool="web_search",
                round=tool_round + 1,
            )
        ]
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
            planner_state.need_search = True
            planner_state.collected_web_sources = _merge_web_sources(planner_state.collected_web_sources, search_results)
            planner_state.research_info = {
                "enabled": True,
                "provider": provider,
                "query": search_meta.get("query", search_query),
                "results_count": len(planner_state.collected_web_sources),
                "results": planner_state.collected_web_sources,
            }
            status_events.extend(
                [
                    build_research_status_event(
                        "success",
                        f"AI 通过 web_search 获取到 {len(search_results)} 条最新资料",
                        query=search_meta.get("query", search_query),
                        provider=provider,
                        results_count=len(search_results),
                        tool="web_search",
                        reason=reason,
                    ),
                    build_research_sources_event(
                        search_meta.get("query", search_query),
                        provider,
                        planner_state.collected_web_sources,
                    ),
                ]
            )
            planner_state.tool_context_messages.extend(
                [
                    _build_tool_call_message(
                        {
                            "type": "tool",
                            "tool": "web_search",
                            "arguments": {"query": search_query, "max_results": max_results},
                            "reason": reason,
                        }
                    ),
                    _build_web_search_tool_context_message(
                        search_meta.get("query", search_query),
                        provider,
                        search_results,
                        intro="以下是 web_search 工具返回的结果，请基于这些结果继续判断是否还需要更多网页工具：\n",
                    ),
                ]
            )
            return True, True, status_events

        planner_state.tool_context_messages.extend(
            [
                _build_tool_call_message(
                    {
                        "type": "tool",
                        "tool": "web_search",
                        "arguments": {"query": search_query, "max_results": max_results},
                        "reason": reason,
                    }
                ),
                _build_prefixed_tool_result_message(
                    "以下是 web_search 工具返回的结果，请基于这些结果继续判断：\n",
                    (
                        f"工具结果：web_search\n查询词：{search_query}\n结果：未获得有效公开资料。"
                        f"\n原因：{search_meta.get('reason', '未知')}"
                    ),
                ),
            ]
        )
        status_events.append(
            build_research_status_event(
                "fallback",
                search_meta.get("reason", "联网检索失败，已降级为本地生成"),
                query=search_meta.get("query", search_query),
                provider=provider or "自动",
                results_count=0,
                tool="web_search",
                reason=reason,
            )
        )
        return True, False, status_events

    async def execute_agentic_web_fetch_tool(
        self,
        *,
        arguments: dict[str, Any],
        reason: str,
        tool_round: int,
        last_user_message: str,
        tool_client: httpx.AsyncClient,
        planner_state: AgenticPlannerState,
    ) -> tuple[bool, bool, list[str]]:
        fetch_url = str(arguments.get("url") or "").strip()
        if not fetch_url:
            return True, False, []
        status_events = [
            build_research_status_event(
                "running",
                "AI 正在抓取网页正文...",
                url=fetch_url,
                tool="web_fetch",
                round=tool_round + 1,
            )
        ]
        try:
            page = await fetch_webpage_excerpt(fetch_url, client=tool_client, max_chars=1800)
        except Exception as fetch_exc:
            planner_state.tool_context_messages.extend(
                [
                    _build_tool_call_message(
                        {
                            "type": "tool",
                            "tool": "web_fetch",
                            "arguments": {"url": fetch_url},
                            "reason": reason,
                        }
                    ),
                    _build_prefixed_tool_result_message(
                        "以下是 web_fetch 工具返回的结果，请基于这些结果继续判断：\n",
                        f"工具结果：web_fetch\n链接：{fetch_url}\n结果：抓取失败。",
                    ),
                ]
            )
            status_events.append(
                build_research_status_event(
                    "fallback",
                    f"网页抓取失败，已跳过：{type(fetch_exc).__name__}: {str(fetch_exc)[:160]}",
                    url=fetch_url,
                    tool="web_fetch",
                    reason=reason,
                )
            )
            return True, False, status_events

        planner_state.need_search = True
        fetched_source = {
            "title": page.get("title", "") or fetch_url,
            "link": page.get("url", fetch_url),
            "source": "网页抓取",
            "summary": "",
            "excerpt": page.get("content", "") or page.get("excerpt", ""),
            "published_at": "",
        }
        planner_state.collected_web_sources = _merge_web_sources(planner_state.collected_web_sources, [fetched_source])
        planner_state.research_info = {
            "enabled": True,
            "provider": "网页抓取",
            "query": fetch_url,
            "results_count": len(planner_state.collected_web_sources),
            "results": planner_state.collected_web_sources,
        }
        status_events.extend(
            [
                build_research_status_event(
                    "success",
                    "AI 已读取网页正文",
                    url=page.get("url", fetch_url),
                    title=page.get("title", ""),
                    tool="web_fetch",
                    reason=reason,
                ),
                build_research_sources_event(
                    last_user_message or fetch_url,
                    "网页抓取",
                    planner_state.collected_web_sources,
                ),
            ]
        )
        planner_state.tool_context_messages.extend(
            [
                _build_tool_call_message(
                    {
                        "type": "tool",
                        "tool": "web_fetch",
                        "arguments": {"url": fetch_url},
                        "reason": reason,
                    }
                ),
                _build_web_fetch_tool_context_message(page),
            ]
        )
        return True, True, status_events

    async def execute_agentic_local_system_tool(
        self,
        *,
        arguments: dict[str, Any],
        last_user_message: str,
        reason: str,
        vllm_url: str,
        model_id: str,
        reasoning_depth: Optional[str],
        top_p: Optional[float],
        local_system_mode: Optional[str],
    ) -> tuple[bool, list[str], list[dict[str, Any]]]:
        local_task = str(arguments.get("task") or arguments.get("goal") or last_user_message or "").strip()
        if not local_task:
            return False, [], []

        status_events: list[str] = []
        tool_context_messages: list[dict[str, Any]] = []
        tool_call_payload = {
            "type": "tool",
            "tool": "local_system",
            "arguments": {"task": local_task},
            "reason": reason,
        }
        status_events.append(
            _build_local_tool_status_marker(
                event_key="local-system-plan",
                message="AI 正在规划本机操作...",
                status="running",
            )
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
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="local-system-plan",
                    message=failure_message,
                    status="error",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_local_system_tool_context_message(
                        user_request=local_task,
                        plan=None,
                        command="",
                        cwd=_get_project_root(),
                        output=failure_message,
                        return_code=None,
                        planning_logs=planning_logs,
                    ),
                ]
            )
            return True, status_events, tool_context_messages

        if not plan.get("should_execute", False):
            summary = str(plan.get("summary") or plan.get("reason") or "当前请求不适合直接执行本机命令。").strip()
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="local-system-plan",
                    message=summary,
                    status="done",
                    block_kind="interlude",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_local_system_tool_context_message(
                        user_request=local_task,
                        plan=plan,
                        command="",
                        cwd=str(plan.get("cwd") or _get_project_root()).strip(),
                        output=summary,
                        return_code=None,
                        planning_logs=planning_logs,
                    ),
                ]
            )
            return True, status_events, tool_context_messages

        command = str(plan.get("command") or "").strip()
        cwd = str(plan.get("cwd") or _get_project_root()).strip()
        summary = str(plan.get("summary") or "执行本机操作").strip()
        command_preview = f"{summary}\n工作目录：{cwd}\n命令：{command}"
        risk = _classify_local_command_risk(command)

        if not _is_safe_local_command(command, local_system_mode):
            if risk == "mutation" and _normalize_local_system_mode(local_system_mode) != "operate":
                failure_message = "这个请求需要更高的本机操作权限。你可以仅本次允许、对当前会话开启操作模式，或直接拒绝。"
                status_events.append(
                    _build_local_tool_status_marker(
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
                )
                tool_context_messages.extend(
                    [
                        _build_tool_call_message(tool_call_payload),
                        _build_local_system_tool_context_message(
                            user_request=local_task,
                            plan=plan,
                            command=command,
                            cwd=cwd,
                            output=failure_message,
                            return_code=1,
                            planning_logs=planning_logs,
                        ),
                    ]
                )
                return True, status_events, tool_context_messages

            failure_message = "当前会话模式下已拒绝执行该本机命令。你可以切换到“操作模式”后再试，或换成更明确的安全命令。"
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="local-system-run",
                    message=failure_message,
                    status="error",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_local_system_tool_context_message(
                        user_request=local_task,
                        plan=plan,
                        command=command,
                        cwd=cwd,
                        output=failure_message,
                        return_code=1,
                        planning_logs=planning_logs,
                    ),
                ]
            )
            return True, status_events, tool_context_messages

        status_events.append(
            _build_local_tool_status_marker(
                event_key="local-system-run",
                message=command_preview,
                status="running",
            )
        )
        return_code, command_output = await self.run_local_system_command(command, cwd=cwd)
        output_preview = _trim_local_tool_text(command_output)
        completion_message = command_preview
        if output_preview:
            completion_message += f"\n输出：{output_preview}"
        status_events.append(
            _build_local_tool_status_marker(
                event_key="local-system-run",
                message=completion_message,
                status="done" if return_code == 0 else "error",
            )
        )
        tool_context_messages.extend(
            [
                _build_tool_call_message(tool_call_payload),
                _build_local_system_tool_context_message(
                    user_request=local_task,
                    plan=plan,
                    command=command,
                    cwd=cwd,
                    output=command_output,
                    return_code=return_code,
                    planning_logs=planning_logs,
                    intro="以下是 local_system 工具返回的结果，请基于这些本机执行结果继续判断或直接回答：\n",
                ),
            ]
        )
        return True, status_events, tool_context_messages

    async def execute_agentic_computer_use_tool(
        self,
        *,
        arguments: dict[str, Any],
        reason: str,
        computer_tool_enabled: bool,
        last_user_message: str,
        computer_goal_requires_action: bool,
        computer_goal_completed: bool,
        last_computer_target: dict[str, Any] | None,
        last_computer_snapshot: dict[str, Any] | None,
    ) -> tuple[bool, list[str], list[dict[str, Any]], dict[str, Any]]:
        status_events: list[str] = []
        tool_context_messages: list[dict[str, Any]] = []
        state_updates = {
            "last_computer_target": last_computer_target,
            "last_computer_snapshot": last_computer_snapshot,
            "computer_goal_completed": computer_goal_completed,
            "supplemental_system_prompts": [],
        }
        tool_call_payload = {
            "type": "tool",
            "tool": "computer_use",
            "arguments": arguments,
            "reason": reason,
        }
        if not computer_tool_enabled:
            failure_message = "当前环境不可用桌面控制能力，无法执行 computer_use。"
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-unavailable",
                    message=failure_message,
                    status="error",
                    title="桌面控制",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_computer_use_tool_context_message(
                        operation="unavailable",
                        error_message=failure_message,
                    ),
                ]
            )
            return True, status_events, tool_context_messages, state_updates

        operation = str(arguments.get("operation") or "").strip().lower()
        operation, arguments = _normalize_computer_use_call(
            operation,
            arguments,
            fallback_target=last_computer_target,
        )
        tool_call_payload["arguments"] = arguments
        if not operation:
            failure_message = "computer_use 缺少 operation 参数。"
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-invalid",
                    message=failure_message,
                    status="error",
                    title="桌面控制",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_computer_use_tool_context_message(
                        operation="invalid",
                        error_message=failure_message,
                    ),
                ]
            )
            return True, status_events, tool_context_messages, state_updates

        try:
            if operation == "open_app":
                app_ref = arguments.get("target") or arguments.get("app") or arguments.get("name") or ""
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-open-app",
                        message=f"AI 正在打开应用：{str(app_ref or '').strip() or '未命名应用'}",
                        status="running",
                        title="桌面控制",
                    )
                )
                launch_result = await self.computer_use.open_app(app_ref)
                resolved_target = launch_result.get("target") if isinstance(launch_result.get("target"), dict) else None
                snapshot = None
                if resolved_target:
                    try:
                        snapshot = await self.computer_use.get_app_state(resolved_target)
                        state_updates["last_computer_target"] = resolved_target
                        state_updates["last_computer_snapshot"] = snapshot
                    except ComputerUseError:
                        snapshot = None
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-open-app",
                        message=f"已尝试打开应用：{str(app_ref or '').strip() or '未命名应用'}",
                        status="done",
                        title="桌面控制",
                    )
                )
                tool_context_messages.extend(
                    [
                        _build_tool_call_message(tool_call_payload),
                        _build_computer_use_tool_context_message(
                            operation="open_app",
                            target=resolved_target,
                            snapshot=snapshot,
                            action_result=launch_result if isinstance(launch_result, dict) else None,
                            error_message=str(launch_result.get("warning") or "") if isinstance(launch_result, dict) else "",
                        ),
                    ]
                )
                return True, status_events, tool_context_messages, state_updates

            if operation == "list_apps":
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-list-apps",
                        message="AI 正在读取当前已打开窗口...",
                        status="running",
                        title="桌面控制",
                    )
                )
                apps = await self.computer_use.list_apps()
                state_updates["last_computer_snapshot"] = None
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-list-apps",
                        message="已读取当前桌面窗口列表。",
                        status="done",
                        title="桌面控制",
                    )
                )
                tool_context_messages.extend(
                    [
                        _build_tool_call_message(tool_call_payload),
                        _build_computer_use_tool_context_message(
                            operation="list_apps",
                            apps=apps,
                        ),
                    ]
                )
                return True, status_events, tool_context_messages, state_updates

            if operation == "observe_app":
                target_ref = _extract_computer_target_ref(arguments, fallback_target=last_computer_target)
                resolved_target = await self.computer_use.resolve_target(target_ref, fallback_target=last_computer_target)
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-observe",
                        message=f"AI 正在读取窗口：{json.dumps(resolved_target, ensure_ascii=False)}",
                        status="running",
                        title="桌面控制",
                    )
                )
                snapshot = await self.computer_use.get_app_state(resolved_target)
                state_updates["last_computer_target"] = resolved_target
                state_updates["last_computer_snapshot"] = snapshot
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-observe",
                        message="已读取窗口状态和界面元素。",
                        status="done",
                        title="桌面控制",
                    )
                )
                tool_context_messages.extend(
                    [
                        _build_tool_call_message(tool_call_payload),
                        _build_computer_use_tool_context_message(
                            operation="observe_app",
                            target=resolved_target,
                            snapshot=snapshot,
                        ),
                    ]
                )
                if computer_goal_requires_action and not computer_goal_completed:
                    state_updates["supplemental_system_prompts"].append(_computer_use_goal_completion_hint(last_user_message))
                return True, status_events, tool_context_messages, state_updates

            if operation == "focus_app":
                target_ref = _extract_computer_target_ref(arguments, fallback_target=last_computer_target)
                resolved_target = await self.computer_use.resolve_target(target_ref, fallback_target=last_computer_target)
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-focus",
                        message=f"AI 正在切换桌面操作上下文：{json.dumps(resolved_target, ensure_ascii=False)}",
                        status="running",
                        title="桌面控制",
                    )
                )
                snapshot = await self.computer_use.get_app_state(resolved_target)
                state_updates["last_computer_target"] = resolved_target
                state_updates["last_computer_snapshot"] = snapshot
                focus_result = {
                    "ok": True,
                    "mode": "background",
                    "note": "已将目标窗口设为当前桌面操作上下文；当前 provider 不会主动抢占前台焦点。",
                }
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-focus",
                        message="已切换桌面操作上下文。",
                        status="done",
                        title="桌面控制",
                    )
                )
                tool_context_messages.extend(
                    [
                        _build_tool_call_message(tool_call_payload),
                        _build_computer_use_tool_context_message(
                            operation="focus_app",
                            target=resolved_target,
                            snapshot=snapshot,
                            action_result=focus_result,
                        ),
                    ]
                )
                if computer_goal_requires_action and not computer_goal_completed:
                    state_updates["supplemental_system_prompts"].append(_computer_use_goal_completion_hint(last_user_message))
                return True, status_events, tool_context_messages, state_updates

            if operation == "act":
                target_ref = _extract_computer_target_ref(arguments, fallback_target=last_computer_target)
                resolved_target = await self.computer_use.resolve_target(target_ref, fallback_target=last_computer_target)
                action_type = str(arguments.get("action") or "").strip()
                if not action_type:
                    raise ComputerUseError("ACTION_BLOCKED_BY_POLICY", "computer_use act 缺少 action 参数。")
                current_snapshot = last_computer_snapshot
                if not current_snapshot or resolved_target != last_computer_target:
                    current_snapshot = await self.computer_use.get_app_state(resolved_target)
                    state_updates["last_computer_target"] = resolved_target
                    state_updates["last_computer_snapshot"] = current_snapshot
                action_payload = {"type": action_type}
                element_id = str(arguments.get("element_id") or arguments.get("elementId") or "").strip()
                match_text = str(
                    arguments.get("match_text")
                    or arguments.get("matchText")
                    or arguments.get("label")
                    or arguments.get("text_query")
                    or arguments.get("query")
                    or ""
                ).strip()
                role_hint = str(arguments.get("role") or arguments.get("role_hint") or arguments.get("roleHint") or "").strip()
                if element_id or match_text or role_hint:
                    snapshot_element = self.computer_use.resolve_snapshot_element(
                        current_snapshot,
                        element_id=element_id,
                        match_text=match_text,
                        role_hint=role_hint,
                    )
                    action_payload["elementId"] = str(snapshot_element.get("elementId") or element_id)
                    action_payload["snapshotElement"] = snapshot_element
                if current_snapshot and isinstance(current_snapshot.get("display"), dict):
                    action_payload["snapshotDisplay"] = deepcopy(current_snapshot["display"])
                if "text" in arguments:
                    action_payload["text"] = str(arguments.get("text") or "")
                if "direction" in arguments:
                    action_payload["direction"] = str(arguments.get("direction") or "")
                if "amount" in arguments:
                    try:
                        action_payload["amount"] = int(arguments.get("amount"))
                    except Exception:
                        action_payload["amount"] = 1
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-act",
                        message=f"AI 正在执行桌面动作：{action_type}",
                        status="running",
                        title="桌面控制",
                    )
                )
                action_result = await self.computer_use.perform_action(resolved_target, action_payload)
                if isinstance(action_result, dict) and action_result.get("ok") and action_type in {
                    "type_text",
                    "click_element",
                    "double_click",
                    "scroll",
                }:
                    state_updates["computer_goal_completed"] = True
                refreshed_snapshot = await self.computer_use.get_app_state(resolved_target)
                state_updates["last_computer_target"] = resolved_target
                state_updates["last_computer_snapshot"] = refreshed_snapshot
                status_events.append(
                    _build_local_tool_status_marker(
                        event_key="computer-use-act",
                        message=f"桌面动作已完成：{action_type}",
                        status="done",
                        title="桌面控制",
                    )
                )
                tool_context_messages.extend(
                    [
                        _build_tool_call_message(tool_call_payload),
                        _build_computer_use_tool_context_message(
                            operation="act",
                            target=resolved_target,
                            snapshot=refreshed_snapshot,
                            action={
                                "type": action_type,
                                **({"elementId": action_payload.get("elementId")} if action_payload.get("elementId") else {}),
                                **({"matchText": match_text} if match_text else {}),
                                **({"role": role_hint} if role_hint else {}),
                                **({"text": action_payload.get("text")} if "text" in action_payload else {}),
                                **({"direction": action_payload.get("direction")} if "direction" in action_payload else {}),
                                **({"amount": action_payload.get("amount")} if "amount" in action_payload else {}),
                            },
                            action_result=action_result,
                        ),
                    ]
                )
                return True, status_events, tool_context_messages, state_updates

            failure_message = f"暂不支持的 computer_use 操作：{operation}"
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-invalid",
                    message=failure_message,
                    status="error",
                    title="桌面控制",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_computer_use_tool_context_message(
                        operation=operation,
                        error_message=failure_message,
                    ),
                ]
            )
            return True, status_events, tool_context_messages, state_updates
        except ComputerUseError as exc:
            failure_message = f"{exc.code}: {str(exc)}"
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-error",
                    message=failure_message,
                    status="error",
                    title="桌面控制",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(tool_call_payload),
                    _build_computer_use_tool_context_message(
                        operation=operation,
                        target=state_updates["last_computer_target"],
                        snapshot=state_updates["last_computer_snapshot"],
                        error_message=failure_message,
                    ),
                ]
            )
            return True, status_events, tool_context_messages, state_updates

    async def execute_computer_use_auto_act_fallback(
        self,
        *,
        last_user_message: str,
        last_computer_target: dict[str, Any] | None,
        last_computer_snapshot: dict[str, Any] | None,
    ) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
        status_events: list[str] = []
        tool_context_messages: list[dict[str, Any]] = []
        state_updates = {
            "last_computer_snapshot": last_computer_snapshot,
            "computer_goal_completed": False,
        }
        fallback_input_text = _extract_requested_input_text(last_user_message)
        if not (fallback_input_text and last_computer_target and last_computer_snapshot):
            return status_events, tool_context_messages, state_updates

        try:
            snapshot_element = self.computer_use.resolve_snapshot_element(
                last_computer_snapshot,
                role_hint="edit",
            )
            action_payload = {
                "type": "type_text",
                "elementId": str(snapshot_element.get("elementId") or ""),
                "snapshotElement": snapshot_element,
                "text": fallback_input_text,
            }
            if isinstance(last_computer_snapshot.get("display"), dict):
                action_payload["snapshotDisplay"] = deepcopy(last_computer_snapshot["display"])
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-auto-act",
                    message=f"AI 正在补全未完成的输入动作：{fallback_input_text}",
                    status="running",
                    title="桌面控制",
                )
            )
            action_result = await self.computer_use.perform_action(last_computer_target, action_payload)
            refreshed_snapshot = await self.computer_use.get_app_state(last_computer_target)
            state_updates["last_computer_snapshot"] = refreshed_snapshot
            state_updates["computer_goal_completed"] = bool(isinstance(action_result, dict) and action_result.get("ok"))
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-auto-act",
                    message=f"已自动补全输入动作：{fallback_input_text}",
                    status="done" if state_updates["computer_goal_completed"] else "error",
                    title="桌面控制",
                )
            )
            tool_context_messages.extend(
                [
                    _build_tool_call_message(
                        {
                            "type": "tool",
                            "tool": "computer_use",
                            "arguments": {
                                "operation": "act",
                                "target": last_computer_target,
                                "action": "type_text",
                                "element_id": action_payload["elementId"],
                                "text": fallback_input_text,
                            },
                            "reason": "planner 未完成最终输入动作，后端根据当前窗口快照执行兜底补全。",
                        }
                    ),
                    _build_computer_use_tool_context_message(
                        operation="act",
                        target=last_computer_target,
                        snapshot=refreshed_snapshot,
                        action={
                            "type": "type_text",
                            "elementId": action_payload["elementId"],
                            "role": "edit",
                            "text": fallback_input_text,
                        },
                        action_result=action_result if isinstance(action_result, dict) else None,
                    ),
                ]
            )
        except ComputerUseError as exc:
            status_events.append(
                _build_local_tool_status_marker(
                    event_key="computer-use-auto-act",
                    message=f"自动补全输入失败：{exc.code}: {str(exc)}",
                    status="error",
                    title="桌面控制",
                )
            )
        return status_events, tool_context_messages, state_updates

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

        planner_state = await self.build_agentic_planner_state(
            last_user_message=last_user_message,
            inbound_system_prompts=inbound_system_prompts,
        )

        if last_user_message and normalized_web_search_mode == "agentic":
            try:
                async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as tool_client:
                    for tool_round in range(12 if planner_state.computer_tool_enabled else 8):
                        await self._compact_tool_context_if_needed(
                            planner_state,
                            tool_client,
                            vllm_url=vllm_url,
                            model_id=model_id,
                            reasoning_depth=reasoning_depth,
                            top_p=top_p,
                        )
                        planner_messages = self.build_agentic_planner_messages(
                            planner_state=planner_state,
                            augmented_messages=augmented_messages,
                            current_time=current_time,
                            need_current_time=need_current_time,
                            time_context=time_context,
                            force_web_search=force_web_search,
                        )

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
                            if (
                                planner_state.computer_tool_enabled
                                and planner_state.computer_goal_requires_action
                                and planner_state.tool_context_messages
                                and not planner_state.computer_goal_completed
                                and planner_state.computer_force_continue_count < 2
                            ):
                                planner_state.supplemental_system_prompts.append(_computer_use_goal_completion_hint(last_user_message))
                                planner_state.computer_force_continue_count += 1
                                continue
                            break
                        if result_type != "tool":
                            break

                        tool_name = str(planner_result.get("tool", "") or "").strip().lower()
                        arguments = planner_result.get("arguments", {})
                        reason = str(planner_result.get("reason", "") or "").strip()
                        if not isinstance(arguments, dict):
                            arguments = {}

                        if tool_name == "web_search":
                            handled, should_continue, status_events = await self.execute_agentic_web_search_tool(
                                arguments=arguments,
                                reason=reason,
                                tool_round=tool_round,
                                last_user_message=last_user_message,
                                search_engine=search_engine,
                                planner_state=planner_state,
                            )
                            if not handled:
                                break
                            for status_event in status_events:
                                yield status_event
                            if should_continue:
                                continue
                            break

                        if tool_name == "web_fetch":
                            handled, should_continue, status_events = await self.execute_agentic_web_fetch_tool(
                                arguments=arguments,
                                reason=reason,
                                tool_round=tool_round,
                                last_user_message=last_user_message,
                                tool_client=tool_client,
                                planner_state=planner_state,
                            )
                            if not handled:
                                break
                            for status_event in status_events:
                                yield status_event
                            if should_continue:
                                continue
                            continue

                        if tool_name == "local_system":
                            handled, status_events, new_tool_context_messages = await self.execute_agentic_local_system_tool(
                                arguments=arguments,
                                last_user_message=last_user_message,
                                reason=reason,
                                vllm_url=vllm_url,
                                model_id=model_id,
                                reasoning_depth=reasoning_depth,
                                top_p=top_p,
                                local_system_mode=local_system_mode,
                            )
                            if not handled:
                                break
                            for status_event in status_events:
                                yield status_event
                            planner_state.tool_context_messages.extend(new_tool_context_messages)
                            continue

                        if tool_name == "computer_use":
                            handled, status_events, new_tool_context_messages, computer_state = await self.execute_agentic_computer_use_tool(
                                arguments=arguments,
                                reason=reason,
                                computer_tool_enabled=planner_state.computer_tool_enabled,
                                last_user_message=last_user_message,
                                computer_goal_requires_action=planner_state.computer_goal_requires_action,
                                computer_goal_completed=planner_state.computer_goal_completed,
                                last_computer_target=planner_state.last_computer_target,
                                last_computer_snapshot=planner_state.last_computer_snapshot,
                            )
                            if not handled:
                                break
                            for status_event in status_events:
                                yield status_event
                            planner_state.tool_context_messages.extend(new_tool_context_messages)
                            planner_state.last_computer_target = computer_state.get("last_computer_target")
                            planner_state.last_computer_snapshot = computer_state.get("last_computer_snapshot")
                            planner_state.computer_goal_completed = bool(computer_state.get("computer_goal_completed"))
                            planner_state.supplemental_system_prompts.extend(computer_state.get("supplemental_system_prompts") or [])
                            continue

                        if self.mcp_manager.is_mcp_tool(tool_name):
                            mcp_ctx = BuiltinToolContext(
                                project_root=_get_project_root(),
                                local_system_mode=local_system_mode or "auto",
                                user_request=last_user_message,
                                mcp_manager=self.mcp_manager,
                            )
                            handled, status_events, new_tool_context_messages = await self.mcp_manager.execute_mcp_tool(
                                tool_name,
                                arguments=arguments,
                                reason=reason,
                                ctx=mcp_ctx,
                            )
                            if not handled:
                                break
                            for status_event in status_events:
                                yield status_event
                            planner_state.tool_context_messages.extend(new_tool_context_messages)
                            continue

                        if is_builtin_tool(tool_name):
                            builtin_ctx = BuiltinToolContext(
                                project_root=_get_project_root(),
                                local_system_mode=local_system_mode or "auto",
                                user_request=last_user_message,
                                skill_manager=self.skill_manager,
                                memory_store=self.memory_store,
                                mcp_manager=self.mcp_manager,
                                workflow_dirs=[
                                    Path(__file__).resolve().parent.parent / "workflows",
                                    Path(_get_project_root()) / ".worksurface-data" / "workflows",
                                ],
                                todo_items=planner_state.todo_items,
                                run_command=lambda command, cwd: self.run_local_system_command(command, cwd=cwd),
                                llm_call=lambda sub_messages: self.request_chat_completion_once(
                                    tool_client,
                                    vllm_url=vllm_url,
                                    model_id=model_id,
                                    messages=sub_messages,
                                    max_tokens=1200,
                                    reasoning_depth=reasoning_depth,
                                    temperature=actual_temperature,
                                    top_p=top_p,
                                ),
                            )
                            handled, status_events, new_tool_context_messages = await execute_builtin_tool(
                                tool_name,
                                arguments=arguments,
                                reason=reason,
                                ctx=builtin_ctx,
                            )
                            if not handled:
                                break
                            for status_event in status_events:
                                yield status_event
                            planner_state.tool_context_messages.extend(new_tool_context_messages)
                            continue

                        break
            except Exception as exc:
                print(f"[ERROR] [SmartChat] agentic 工具决策失败: {exc}")

            if (
                planner_state.computer_tool_enabled
                and planner_state.computer_goal_requires_action
                and not planner_state.computer_goal_completed
                and planner_state.last_computer_target
                and planner_state.last_computer_snapshot
            ):
                status_events, new_tool_context_messages, computer_state = await self.execute_computer_use_auto_act_fallback(
                    last_user_message=last_user_message,
                    last_computer_target=planner_state.last_computer_target,
                    last_computer_snapshot=planner_state.last_computer_snapshot,
                )
                for status_event in status_events:
                    yield status_event
                planner_state.tool_context_messages.extend(new_tool_context_messages)
                planner_state.last_computer_snapshot = computer_state.get("last_computer_snapshot")
                planner_state.computer_goal_completed = bool(computer_state.get("computer_goal_completed"))

            research_info = planner_state.research_info
            need_search = planner_state.need_search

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
                            planner_state.supplemental_system_prompts.append(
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
        for supplemental_prompt in planner_state.supplemental_system_prompts:
            if str(supplemental_prompt or "").strip():
                outbound_messages.append({"role": "system", "content": supplemental_prompt})
        if planner_state.tool_context_messages:
            outbound_messages.append(
                {
                    "role": "system",
                    "content": (
                        "如果后续消息中包含 web_search、web_fetch、local_system 或 computer_use 的工具结果，它们就是本轮回答可用的真实外部信息。"
                        "凡涉及现状、动态、数据、政策、时间点或网页内容的表述，优先依据网页工具结果回答；"
                        "凡涉及当前机器环境、目录结构、文件状态、命令输出的表述，优先依据 local_system 结果回答；"
                        "凡涉及桌面窗口、界面元素、输入结果、按钮状态的表述，优先依据 computer_use 结果回答；"
                        "不要复述、引用或输出之前消息里的工具 JSON。"
                        "若资料不足，请明确保持谨慎，不要编造。"
                    ),
                }
            )
        outbound_messages.extend(augmented_messages)
        if planner_state.tool_context_messages:
            outbound_messages.extend(planner_state.tool_context_messages)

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
                    suppress_raw_stream = bool(planner_state.tool_context_messages)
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
                        if raw_text and not suppress_raw_stream:
                            yield raw_text
                        if finish_reason:
                            break

                    final_output = _sanitize_assistant_final_output(preview_buffer)
                    if not final_output and planner_state.tool_context_messages:
                        final_output = "已根据工具结果完成本轮处理。"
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
        # 长文报告类导出需求（如"3万字市场调研报告+联网真实数据+导出word"）走深度调研流水线：
        # 规划 → 分章联网检索 → 事实提取 → 分章写作 → 组装导出，而非把对话内容做单次整理导出
        if chat_intent == "general_chat" and export_format and self._is_deep_report_request(last_user_text, export_format):
            async for chunk in self._run_deep_report_export(
                last_user_text,
                export_format,
                vllm_url=vllm_url,
                model=resolved_model,
                reasoning_depth=reasoning_depth,
                temperature=temperature,
                top_p=top_p,
                search_engine=search_engine,
            ):
                yield chunk
            return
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
