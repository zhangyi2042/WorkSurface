from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime
from typing import Any, Optional

from stream_output import strip_thinking_output


CHAT_WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

COMPUTER_USE_LEGACY_ACTION_ALIASES = {
    "input_text": "type_text",
    "type_text": "type_text",
    "click": "click_element",
    "click_element": "click_element",
    "double_click": "double_click",
    "scroll": "scroll",
}

COMPUTER_USE_LEGACY_OPERATION_ALIASES = {
    "focus_window": "focus_app",
    "observe_window": "observe_app",
    "list_windows": "list_apps",
    "open_application": "open_app",
}


def build_local_tool_status_marker(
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


def trim_local_tool_text(text: str, *, max_chars: int = 2400) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return ""
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars].rstrip() + "\n...(输出已截断)"


def normalize_computer_use_call(
    operation: str,
    arguments: dict[str, Any],
    *,
    fallback_target: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    normalized_operation = str(operation or "").strip().lower()
    normalized_operation = COMPUTER_USE_LEGACY_OPERATION_ALIASES.get(normalized_operation, normalized_operation)
    normalized_arguments = deepcopy(arguments) if isinstance(arguments, dict) else {}
    legacy_action = COMPUTER_USE_LEGACY_ACTION_ALIASES.get(normalized_operation)
    if not legacy_action:
        return normalized_operation, normalized_arguments

    raw_target = str(
        normalized_arguments.get("target")
        or normalized_arguments.get("element_id")
        or normalized_arguments.get("elementId")
        or ""
    ).strip()
    window_target: Any = (
        normalized_arguments.get("window")
        or normalized_arguments.get("app")
        or normalized_arguments.get("windowId")
        or normalized_arguments.get("appId")
        or normalized_arguments.get("processId")
        or fallback_target
    )
    normalized_arguments["action"] = legacy_action
    if raw_target.startswith("uia:"):
        normalized_arguments["element_id"] = raw_target
        if window_target is not None:
            normalized_arguments["target"] = window_target
        else:
            normalized_arguments.pop("target", None)
    elif not normalized_arguments.get("target") and window_target is not None:
        normalized_arguments["target"] = window_target

    return "act", normalized_arguments


def extract_computer_target_ref(arguments: dict[str, Any], fallback_target: dict[str, Any] | None = None) -> Any:
    if not isinstance(arguments, dict):
        return fallback_target
    direct_target = arguments.get("target") or arguments.get("app") or arguments.get("window")
    if direct_target not in (None, ""):
        return direct_target
    target: dict[str, Any] = {}
    window_id = arguments.get("windowId") or arguments.get("window_id")
    app_id = arguments.get("appId") or arguments.get("app_id")
    process_id = arguments.get("processId") or arguments.get("process_id") or arguments.get("pid")
    app_name = arguments.get("appName") or arguments.get("app_name") or arguments.get("name")
    try:
        if window_id not in (None, ""):
            target["windowId"] = int(window_id)
    except Exception:
        pass
    if app_id not in (None, ""):
        target["appId"] = str(app_id)
    try:
        if process_id not in (None, ""):
            target["processId"] = int(process_id)
    except Exception:
        pass
    if app_name not in (None, ""):
        target["appName"] = str(app_name)
    if target:
        return target
    return fallback_target


def sanitize_assistant_final_output(text: str) -> str:
    content = strip_thinking_output(text or "").strip()
    if not content:
        return ""
    normalized = (
        content.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    decoder = json.JSONDecoder()
    chunks: list[str] = []
    cursor = 0
    while cursor < len(normalized):
        start = normalized.find("{", cursor)
        if start == -1:
            chunks.append(normalized[cursor:])
            break
        chunks.append(normalized[cursor:start])
        try:
            parsed, offset = decoder.raw_decode(normalized[start:])
        except Exception:
            chunks.append(normalized[start])
            cursor = start + 1
            continue
        if isinstance(parsed, dict) and str(parsed.get("type") or "").strip().lower() == "tool":
            cursor = start + offset
            continue
        chunks.append(normalized[start : start + offset])
        cursor = start + offset

    cleaned = "".join(chunks)
    cleaned = re.sub(r'(?m)^\s*["“”]+\s*$', "", cleaned)
    cleaned = re.sub(r'\s*["“”]\s*(?=\{)', " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip(" \n\t\"“”")


def computer_use_request_needs_action(text: str) -> bool:
    normalized = str(text or "").strip().lower()
    if not normalized:
        return False
    action_keywords = [
        "输入",
        "填写",
        "点击",
        "双击",
        "选择",
        "滚动",
        "发送",
        "勾选",
        "切换",
        "type",
        "input",
        "click",
        "scroll",
        "select",
    ]
    return any(keyword in normalized for keyword in action_keywords)


def computer_use_goal_completion_hint(text: str) -> str:
    normalized = str(text or "").strip()
    if not normalized:
        return "用户目标尚未完成。"
    if any(keyword in normalized for keyword in ["输入", "填写", "type", "input"]):
        return "用户目标还没有完成，当前只拿到了窗口/元素信息，下一步应继续调用 computer_use，并使用 act + type_text 把目标文字真正输入到界面里。"
    if any(keyword in normalized for keyword in ["点击", "双击", "选择", "发送", "click", "select"]):
        return "用户目标还没有完成，当前只拿到了窗口/元素信息，下一步应继续调用 computer_use，并使用 act 执行点击或选择动作。"
    if any(keyword in normalized for keyword in ["滚动", "scroll"]):
        return "用户目标还没有完成，当前只拿到了窗口/元素信息，下一步应继续调用 computer_use，并使用 act 执行滚动动作。"
    return "用户目标尚未完成；拿到窗口列表或界面元素不算完成，除非已经真正执行了所需 act 动作。"


def extract_requested_input_text(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    for pattern in [
        r'[“"](.*?)[”"]',
        r"[‘'](.*?)[’']",
        r"输入(?:文字|内容|文本)?[:：]?\s*(.+)$",
        r"填写(?:文字|内容|文本)?[:：]?\s*(.+)$",
    ]:
        match = re.search(pattern, raw, re.IGNORECASE | re.DOTALL)
        if not match:
            continue
        candidate = str(match.group(1) or "").strip()
        if candidate:
            return candidate[:500]
    return ""


def normalize_web_search_mode(web_search_mode: Optional[str]) -> str:
    normalized = str(web_search_mode or "").strip().lower()
    if normalized in {"agentic", "tool", "tools", "agent"}:
        return "agentic"
    if normalized in {"disabled", "disable", "off", "none", "false"}:
        return "disabled"
    return "legacy"


def normalize_web_source_item(item: dict | None) -> dict | None:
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


def merge_web_sources(existing: list[dict], incoming: list[dict]) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for raw in [*(existing or []), *(incoming or [])]:
        item = normalize_web_source_item(raw)
        if not item:
            continue
        key = item["link"] or item["title"]
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def build_agentic_web_tool_prompt(
    current_time: datetime,
    *,
    prefer_web_search: bool = False,
    allowed_tools: Optional[list[str]] = None,
) -> str:
    weekday = CHAT_WEEKDAY_NAMES[current_time.weekday()]
    preference_note = (
        "\n- 本轮用户偏好更接近“优先联网获取最新资料”；只要存在合理的外部信息价值，就优先使用 `web_search`。"
        if prefer_web_search
        else ""
    )
    normalized_allowed_tools = {
        str(item or "").strip().lower()
        for item in (allowed_tools or ["web_search", "web_fetch", "local_system", "computer_use"])
        if str(item or "").strip()
    }
    tool_descriptions: list[str] = []
    tool_examples: list[str] = []
    if "web_search" in normalized_allowed_tools:
        tool_descriptions.append("1. web_search")
        tool_examples.append('{"type":"tool","tool":"web_search","arguments":{"query":"搜索关键词","max_results":5},"reason":"为什么要搜索"}')
    if "web_fetch" in normalized_allowed_tools:
        tool_descriptions.append(f"{len(tool_descriptions) + 1}. web_fetch")
        tool_examples.append('{"type":"tool","tool":"web_fetch","arguments":{"url":"https://example.com"},"reason":"为什么要抓取这个网页"}')
    if "local_system" in normalized_allowed_tools:
        tool_descriptions.append(f"{len(tool_descriptions) + 1}. local_system")
        tool_examples.append('{"type":"tool","tool":"local_system","arguments":{"task":"检查本机 Python 版本"},"reason":"为什么需要读取或操作本机环境"}')
    if "computer_use" in normalized_allowed_tools:
        tool_descriptions.append(f"{len(tool_descriptions) + 1}. computer_use")
        tool_examples.extend(
            [
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"open_app","target":"记事本"},"reason":"为什么需要先打开应用"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"list_apps"},"reason":"为什么需要先查看已打开窗口"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"focus_app","target":"记事本"},"reason":"为什么需要将后续动作绑定到这个窗口"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"observe_app","target":"微信"},"reason":"为什么需要读取这个窗口"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"微信","action":"click_element","element_id":"uia:12"},"reason":"为什么要点击这个元素"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"微信","action":"click_element","match_text":"发送","role":"button"},"reason":"为什么要点击发送按钮"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"记事本","action":"type_text","element_id":"uia:8","text":"你好"},"reason":"为什么要输入文字"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"资源管理器","action":"scroll","element_id":"uia:5","direction":"down","amount":1},"reason":"为什么要滚动"}',
            ]
        )
    tool_limit = 8 if "computer_use" in normalized_allowed_tools else 3
    rules: list[str] = []
    if "web_search" in normalized_allowed_tools:
        rules.append("- 不知道具体 URL 时先用 web_search，不要直接用 web_fetch")
    if "local_system" in normalized_allowed_tools:
        rules.append("- local_system 适合启动/查询本机程序、文件、目录、环境、命令和系统状态")
    if "computer_use" in normalized_allowed_tools:
        rules.append("- computer_use 适合查看已打开窗口、读取界面元素，并基于 element_id 执行点击/输入/滚动")
        rules.append("- 使用 computer_use 时，通常先 open_app 或 list_apps；如果需要把后续动作绑定到某个窗口，可先 focus_app 或 observe_app，再 act")
        rules.append("- act 优先使用 match_text + role 来定位元素；只有在上下文已经给出 element_id 时才直接传 element_id")
        rules.append("- 不要输出 input_text、click、scroll 这类旧 operation；统一使用 operation=act + action 字段")
        rules.append("- 对于“打开软件后输入文字/点击按钮/滚动界面”这类桌面任务，仅拿到窗口列表、聚焦窗口、读取元素都不算完成；必须继续调用 act，直到真正完成用户动作，或明确说明被权限/界面限制阻塞")
    if "web_search" in normalized_allowed_tools or "web_fetch" in normalized_allowed_tools:
        rules.append("- 用户询问最新动态、新闻、政策、天气、股价、汇率、实时数据时，可以调用网页工具")
    rules.extend(
        [
            "- 普通问答、代码解释、文档生成、内容改写不要调用本机工具",
            f"- 工具调用最多连续 {tool_limit} 次",
            f"- 如果要用 local_system，只传原始任务描述，不要编造执行结果{preference_note}",
        ]
    )
    return f"""你正在为当前这一轮智能对话决定是否调用工具。

当前系统时间：
- 日期：{current_time.strftime('%Y年%m月%d日')}
- 星期：{weekday}
- 时间：{current_time.strftime('%H:%M:%S')}

可用工具如下：
{chr(10).join(tool_descriptions)}

规则：
{chr(10).join(rules)}

你只能返回以下 JSON 之一：
{chr(10).join(tool_examples)}
{{"type":"final","reason":"为什么不需要更多工具"}}"""


def format_web_search_tool_result(query: str, provider: str, results: list[dict]) -> str:
    lines = [
        "工具结果：web_search",
        f"查询词：{query}",
        f"搜索源：{provider or '自动'}",
        f"结果数：{len(results)}",
        "以下是可供后续回答使用的最新网页资料：",
    ]
    for index, item in enumerate(results, 1):
        normalized = normalize_web_source_item(item)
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


def format_web_fetch_tool_result(page: dict) -> str:
    return "\n".join(
        [
            "工具结果：web_fetch",
            f"标题：{str(page.get('title', '') or '').strip() or '未获取到标题'}",
            f"链接：{str(page.get('url', '') or '').strip()}",
            f"正文摘录：{str(page.get('content', '') or page.get('excerpt', '') or '').strip() or '未获取到正文'}",
        ]
    ).strip()


def build_tool_call_message(tool_call_payload: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": json.dumps(tool_call_payload, ensure_ascii=False)}


def build_prefixed_tool_result_message(prefix: str, result_text: str) -> dict[str, Any]:
    return {"role": "user", "content": f"{prefix}{result_text}"}


def build_web_search_tool_context_message(
    query: str,
    provider: str,
    results: list[dict],
    *,
    intro: str = "以下是 web_search 工具返回的结果，请基于这些结果继续判断：\n",
) -> dict[str, Any]:
    return build_prefixed_tool_result_message(
        intro,
        format_web_search_tool_result(query, provider, results),
    )


def build_web_fetch_tool_context_message(
    page: dict,
    *,
    intro: str = "以下是 web_fetch 工具返回的结果，请基于这些网页正文继续回答：\n",
) -> dict[str, Any]:
    return build_prefixed_tool_result_message(
        intro,
        format_web_fetch_tool_result(page),
    )


def format_local_system_tool_result(
    *,
    user_request: str,
    plan: Optional[dict],
    command: str,
    cwd: str,
    output: str,
    return_code: Optional[int],
    planning_logs: Optional[list[str]] = None,
    project_root: str = "",
) -> str:
    summary = str((plan or {}).get("summary") or (plan or {}).get("reason") or "").strip()
    lines = [
        "工具结果：local_system",
        f"原始任务：{user_request or '未提供'}",
        f"计划摘要：{summary or '未生成计划'}",
        f"工作目录：{cwd or project_root}",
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
    lines.append(f"输出：{trim_local_tool_text(output or '无输出', max_chars=4000) or '无输出'}")
    return "\n".join(lines).strip()


def build_local_system_tool_context_message(
    *,
    user_request: str,
    plan: Optional[dict],
    command: str,
    cwd: str,
    output: str,
    return_code: Optional[int],
    planning_logs: Optional[list[str]] = None,
    project_root: str = "",
    intro: str = "以下是 local_system 工具返回的结果，请基于这些结果继续判断：\n",
) -> dict[str, Any]:
    return build_prefixed_tool_result_message(
        intro,
        format_local_system_tool_result(
            user_request=user_request,
            plan=plan,
            command=command,
            cwd=cwd,
            output=output,
            return_code=return_code,
            planning_logs=planning_logs,
            project_root=project_root,
        ),
    )


def format_computer_app_list(apps: list[dict], *, max_items: int = 25) -> str:
    if not apps:
        return "未找到可操作的已打开窗口。"
    lines = []
    for index, app in enumerate(apps[:max_items], 1):
        windows = app.get("windows") if isinstance(app, dict) else []
        first_window = windows[0] if isinstance(windows, list) and windows else {}
        lines.append(
            f"[{index}] 名称：{str(app.get('name') or '').strip() or '未命名窗口'} | "
            f"appId：{str(app.get('appId') or '').strip() or '未知'} | "
            f"windowId：{str(first_window.get('windowId') or '').strip() or '未知'}"
        )
    if len(apps) > max_items:
        lines.append(f"...其余 {len(apps) - max_items} 个窗口已省略")
    return "\n".join(lines)


def format_computer_elements(snapshot: dict[str, Any], *, max_items: int = 60) -> str:
    elements = snapshot.get("elements") if isinstance(snapshot, dict) else []
    if not isinstance(elements, list) or not elements:
        return "未识别到可用界面元素。"
    lines = []
    for index, item in enumerate(elements[:max_items], 1):
        label = str(item.get("label") or "").strip() or "无标签"
        role = str(item.get("role") or "").strip() or "未知角色"
        element_id = str(item.get("elementId") or "").strip() or "未知ID"
        patterns = ",".join(str(pattern) for pattern in (item.get("patterns") or [])[:4]) or "无"
        value = str(item.get("value") or "").strip()
        value_part = f" | value：{value[:60]}" if value else ""
        lines.append(f"[{index}] {element_id} | role：{role} | label：{label[:80]} | patterns：{patterns}{value_part}")
    if len(elements) > max_items:
        lines.append(f"...其余 {len(elements) - max_items} 个元素已省略")
    return "\n".join(lines)


def build_computer_use_tool_result(
    *,
    operation: str,
    target: Optional[dict[str, Any]] = None,
    apps: Optional[list[dict[str, Any]]] = None,
    snapshot: Optional[dict[str, Any]] = None,
    action: Optional[dict[str, Any]] = None,
    action_result: Optional[dict[str, Any]] = None,
    error_message: str = "",
) -> str:
    lines = [
        "工具结果：computer_use",
        f"操作：{operation}",
    ]
    if target:
        lines.append(f"目标：{json.dumps(target, ensure_ascii=False)}")
    if apps is not None:
        lines.append("窗口列表：")
        lines.append(format_computer_app_list(apps))
    if snapshot:
        provider_state = snapshot.get("providerState") if isinstance(snapshot, dict) else {}
        if isinstance(provider_state, dict) and provider_state:
            lines.append(f"当前窗口：{json.dumps(provider_state, ensure_ascii=False)}")
        lines.append("界面元素：")
        lines.append(format_computer_elements(snapshot))
    if action:
        lines.append(f"动作：{json.dumps(action, ensure_ascii=False)}")
    if action_result:
        lines.append(f"动作结果：{json.dumps(action_result, ensure_ascii=False)}")
    if error_message:
        lines.append(f"结果说明：{error_message}")
    return "\n".join(lines).strip()


def build_computer_use_tool_context_message(
    *,
    operation: str,
    target: Optional[dict[str, Any]] = None,
    apps: Optional[list[dict[str, Any]]] = None,
    snapshot: Optional[dict[str, Any]] = None,
    action: Optional[dict[str, Any]] = None,
    action_result: Optional[dict[str, Any]] = None,
    error_message: str = "",
) -> dict[str, Any]:
    text = (
        "以下是 computer_use 工具返回的结果，请基于这些桌面界面信息继续判断：\n"
        + build_computer_use_tool_result(
            operation=operation,
            target=target,
            apps=apps,
            snapshot=snapshot,
            action=action,
            action_result=action_result,
            error_message=error_message,
        )
    )
    return {"role": "user", "content": text}


__all__ = [
    "build_agentic_web_tool_prompt",
    "build_computer_use_tool_context_message",
    "build_computer_use_tool_result",
    "build_local_system_tool_context_message",
    "build_local_tool_status_marker",
    "build_prefixed_tool_result_message",
    "build_tool_call_message",
    "build_web_fetch_tool_context_message",
    "build_web_search_tool_context_message",
    "computer_use_goal_completion_hint",
    "computer_use_request_needs_action",
    "extract_computer_target_ref",
    "extract_requested_input_text",
    "format_computer_app_list",
    "format_computer_elements",
    "format_local_system_tool_result",
    "format_web_fetch_tool_result",
    "format_web_search_tool_result",
    "merge_web_sources",
    "normalize_computer_use_call",
    "normalize_web_search_mode",
    "normalize_web_source_item",
    "sanitize_assistant_final_output",
    "trim_local_tool_text",
]
