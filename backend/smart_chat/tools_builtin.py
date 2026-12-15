"""移植自 openhanako 的新工具执行器（后端 Python 执行）。

每个工具执行器返回 (result_text, extra_events)，execute_builtin_tool 统一包装为
(handled, status_events, tool_context_messages)，与 SmartChatService 现有约定一致：
- handled=False 表示这不是本模块负责的工具，主循环应跳出；
- status_events 为发给前端的状态标记（[[STATUS]]...），含审批确认卡片；
- tool_context_messages 为回灌给 LLM 的 [assistant 工具调用, user 工具结果] 消息对。
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from .agentic_utils import (
    build_local_tool_status_marker,
    build_prefixed_tool_result_message,
    build_tool_call_message,
    trim_local_tool_text,
)
from .local_system_policy import (
    classify_local_command_risk,
    is_safe_local_command,
    normalize_local_system_mode,
)
from .memory_store import MemoryStore
from .skill_manager import SkillManager
from runtime_paths import ensure_data_dir

TEXT_READ_SUFFIXES = {
    ".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm",
    ".yaml", ".yml", ".log", ".ini", ".cfg", ".py", ".js", ".ts",
    ".tsx", ".jsx", ".css", ".java", ".go", ".rs", ".c", ".cpp",
    ".h", ".sql", ".sh", ".bat", ".ps1", ".toml",
}

MAX_FILE_READ_CHARS = 8000
MAX_FILE_WRITE_CHARS = 100_000
MAX_LIST_ENTRIES = 300
MAX_SUBAGENT_PARALLEL = 4
MAX_WORKFLOW_STEPS = 10

# 变更操作被拦截时发给前端的确认卡片协议（与 local_system 提权流程一致）
APPROVAL_TITLE = "操作授权"


@dataclass
class BuiltinToolContext:
    """新工具执行所需的外部依赖，由 SmartChatService 注入。"""

    project_root: str
    local_system_mode: str = "auto"
    user_request: str = ""
    skill_manager: Optional[SkillManager] = None
    memory_store: Optional[MemoryStore] = None
    # MCP server 管理器（mcp_servers 工具用；Any 避免循环导入）
    mcp_manager: Optional[Any] = None
    todo_items: list[dict[str, Any]] = field(default_factory=list)
    workflow_dirs: list[Path] = field(default_factory=list)
    # run_command(command, cwd) -> (return_code, output)
    run_command: Optional[Callable[[str, str], Awaitable[tuple[int, str]]]] = None
    # llm_call(messages) -> str；用于 subagent / workflow 内的子任务
    llm_call: Optional[Callable[[list[dict[str, Any]]], Awaitable[str]]] = None


def _resolve_path(raw_path: str, project_root: str) -> Path:
    path = Path(str(raw_path or "").strip().strip('"').strip("'"))
    if not path.is_absolute():
        path = Path(project_root) / path
    return path


def _tool_call_and_result(
    tool_name: str,
    arguments: dict[str, Any],
    reason: str,
    result_text: str,
) -> list[dict[str, Any]]:
    payload = {"type": "tool", "tool": tool_name, "arguments": arguments, "reason": reason}
    return [
        build_tool_call_message(payload),
        build_prefixed_tool_result_message(
            f"以下是 {tool_name} 工具返回的结果，请基于这些结果继续判断：\n",
            result_text,
        ),
    ]


def _status(event_key: str, message: str, status: str, *, title: str = "工具执行") -> str:
    return build_local_tool_status_marker(
        event_key=event_key, message=message, status=status, title=title
    )


def _approval_event(event_key: str, action_desc: str, ctx: BuiltinToolContext) -> str:
    """变更操作被拦截时，生成可交互的授权确认卡片（复用 local_system 提权协议）。"""
    return build_local_tool_status_marker(
        event_key=event_key,
        message=f"{action_desc}属于变更操作，需要授权后才能执行。你可以仅本次允许、对当前会话开启操作模式，或直接拒绝。",
        status="error",
        block_kind="interlude",
        title=APPROVAL_TITLE,
        extra_payload={
            "confirm_action": "switch_local_system_mode",
            "confirm_mode": "operate",
            "confirm_once_label": "仅本次允许",
            "confirm_label": "本对话不再询问",
            "dismiss_label": "拒绝",
            "retry_content": ctx.user_request,
        },
    )


ARTIFACT_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".svg"}


def _artifact_url(path: Path) -> Optional[str]:
    """本地产物路径 -> 前端可访问 URL（仅 uploads / generated_media 挂载目录可映射）。"""
    try:
        resolved = path.resolve()
    except Exception:
        return None
    mounts = ((ensure_data_dir("uploads"), "/uploads"), (ensure_data_dir("generated_media"), "/generated-media"))
    for base, prefix in mounts:
        try:
            relative = resolved.relative_to(base.resolve())
            return f"{prefix}/{'/'.join(relative.parts)}"
        except ValueError:
            continue
    return None


def _artifact_event(path: Path, *, kind: Optional[str] = None) -> Optional[str]:
    """生成"产物"状态事件：前端据此把生成结果直接内联展示（图片）或渲染文件卡片。"""
    if not path.is_file():
        return None
    artifact_kind = kind or ("image" if path.suffix.lower() in ARTIFACT_IMAGE_SUFFIXES else "file")
    payload: dict[str, Any] = {"kind": artifact_kind, "name": path.name, "path": str(path)}
    url = _artifact_url(path)
    if url:
        payload["url"] = url
    return build_local_tool_status_marker(
        event_key=f"artifact:{path.name}",
        message=f"已生成：{path.name}",
        status="done",
        block_kind="status",
        title="产物",
        extra_payload={"artifact": payload},
    )


def _operate_blocked(ctx: BuiltinToolContext) -> bool:
    return normalize_local_system_mode(ctx.local_system_mode) != "operate"


async def _exec_file_read(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    path = _resolve_path(arguments.get("path") or arguments.get("file") or "", ctx.project_root)
    max_chars = int(arguments.get("max_chars") or MAX_FILE_READ_CHARS)
    if not path.is_file():
        return f"工具结果：file_read\n执行状态：失败\n输出：文件不存在：{path}", []
    if path.suffix.lower() not in TEXT_READ_SUFFIXES:
        return (
            f"工具结果：file_read\n执行状态：失败\n"
            f"输出：暂不支持直接读取 {path.suffix or '该类型'} 文件，请改用 local_system 提取内容。"
        ), []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return f"工具结果：file_read\n执行状态：失败\n输出：读取失败：{exc}", []
    return "\n".join(
        [
            "工具结果：file_read",
            f"文件：{path}",
            f"大小：{len(text)} 字符",
            "执行状态：成功",
            f"内容：\n{trim_local_tool_text(text, max_chars=min(max_chars, MAX_FILE_READ_CHARS)) or '（空文件）'}",
        ]
    ), []


async def _exec_file_write(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    path = _resolve_path(arguments.get("path") or arguments.get("file") or "", ctx.project_root)
    content = str(arguments.get("content") or "")
    mode = "append" if str(arguments.get("mode") or "").strip().lower() == "append" else "overwrite"
    if _operate_blocked(ctx):
        return (
            "工具结果：file_write\n执行状态：失败\n"
            "输出：写入文件属于变更操作，等待用户授权；若用户拒绝，请告知无法完成写入。"
        ), [_approval_event("file-write-approval", f"写入文件 {path.name}", ctx)]
    if len(content) > MAX_FILE_WRITE_CHARS:
        content = content[:MAX_FILE_WRITE_CHARS]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with path.open("a", encoding="utf-8") as fh:
                fh.write(content)
        else:
            path.write_text(content, encoding="utf-8")
    except Exception as exc:
        return f"工具结果：file_write\n执行状态：失败\n输出：写入失败：{exc}", []
    artifact_event = _artifact_event(path)
    result_lines = [
        "工具结果：file_write",
        f"文件：{path}",
        f"模式：{mode}",
        f"写入：{len(content)} 字符",
        "执行状态：成功",
    ]
    artifact_url = _artifact_url(path)
    if artifact_url:
        result_lines.append(f"预览URL：{artifact_url}（可在回复中直接引用该链接展示给用户）")
    return "\n".join(result_lines), ([artifact_event] if artifact_event else [])


async def _exec_list_dir(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    path = _resolve_path(arguments.get("path") or ".", ctx.project_root)
    max_entries = min(int(arguments.get("max_entries") or 100), MAX_LIST_ENTRIES)
    if not path.is_dir():
        return f"工具结果：list_dir\n执行状态：失败\n输出：目录不存在：{path}", []
    try:
        entries = sorted(path.iterdir(), key=lambda item: (item.is_file(), item.name.lower()))
    except Exception as exc:
        return f"工具结果：list_dir\n执行状态：失败\n输出：读取目录失败：{exc}", []
    lines = ["工具结果：list_dir", f"目录：{path}", f"条目数：{len(entries)}", "执行状态：成功"]
    for index, entry in enumerate(entries[:max_entries], 1):
        kind = "目录" if entry.is_dir() else "文件"
        lines.append(f"[{index}] [{kind}] {entry.name}")
    if len(entries) > max_entries:
        lines.append(f"...其余 {len(entries) - max_entries} 个条目已省略")
    return "\n".join(lines), []


async def _exec_run_command(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    command = str(arguments.get("command") or "").strip()
    cwd = str(arguments.get("cwd") or ctx.project_root).strip()
    if not command:
        return "工具结果：run_command\n执行状态：失败\n输出：未提供命令", []
    risk = classify_local_command_risk(command)
    if not is_safe_local_command(command, ctx.local_system_mode):
        if risk == "mutation" and _operate_blocked(ctx):
            return (
                f"工具结果：run_command\n命令：{command}\n执行状态：失败\n"
                "输出：该命令属于变更操作，等待用户授权；若用户拒绝，请告知无法执行。"
            ), [_approval_event("run-command-approval", f"执行命令 {command[:60]}", ctx)]
        return (
            f"工具结果：run_command\n命令：{command}\n工作目录：{cwd}\n"
            "执行状态：失败\n输出：该命令被安全策略拒绝执行（危险或无法识别）。"
        ), []
    if ctx.run_command is None:
        return f"工具结果：run_command\n命令：{command}\n执行状态：失败\n输出：命令执行通道不可用", []
    return_code, command_output = await ctx.run_command(command, cwd)
    status = "成功" if return_code == 0 else f"失败（退出码：{return_code}）"
    return "\n".join(
        [
            "工具结果：run_command",
            f"命令：{command}",
            f"工作目录：{cwd}",
            f"执行状态：{status}",
            f"输出：{trim_local_tool_text(command_output or '无输出', max_chars=4000)}",
        ]
    ), []


# 高风险 Python 代码模式：命中后在非 operate 模式下需审批（与 run_command 分级策略一致：
# 普通 python 脚本执行是 safe，删除/系统命令类视为变更）
DANGEROUS_CODE_PATTERNS = [
    r"\bshutil\.rmtree\b",
    r"\bos\.(remove|unlink|rmdir|removedirs|system|popen)\b",
    r"\bshutil\.move\b",
    r"\bsubprocess\b",
    r"\bctypes\b",
]

# import 模块名 -> pip 包名 映射（仅列出二者不一致的常见库；未命中时直接用模块名）
MODULE_TO_PIP_PACKAGE = {
    "docx": "python-docx",
    "pptx": "python-pptx",
    "PIL": "Pillow",
    "yaml": "PyYAML",
    "cv2": "opencv-python",
    "bs4": "beautifulsoup4",
    "fitz": "PyMuPDF",
    "sklearn": "scikit-learn",
    "Crypto": "pycryptodome",
    "magic": "python-magic",
}

_MISSING_MODULE_RE = re.compile(r"ModuleNotFoundError:\s*No module named ['\"]([\w.]+)['\"]")


def _extract_missing_module(output: str) -> Optional[str]:
    """从脚本失败输出中解析缺失的顶层模块名。"""
    match = _MISSING_MODULE_RE.search(output or "")
    if not match:
        return None
    return match.group(1).split(".")[0]


async def _exec_run_python(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    """执行一段 Python 代码——AI 的自我扩展能力：没有现成工具时自己写代码完成任务。

    代码落在数据目录 agent_runs/ 的临时脚本里执行；生成给用户的结果文件后，
    通过 artifacts 参数声明产物路径，产物会以图片/文件卡片直接展示在对话中。
    缺第三方库时自动闭环：operate 模式直接 pip install 后重跑；其他模式发审批卡片，
    授权后（自动切 operate 并重试）同样自动装库完成。
    """
    code = str(arguments.get("code") or "").strip()
    if not code:
        return "工具结果：run_python\n执行状态：失败\n输出：未提供 code 参数", []
    if any(re.search(pattern, code) for pattern in DANGEROUS_CODE_PATTERNS) and _operate_blocked(ctx):
        return (
            "工具结果：run_python\n执行状态：失败\n"
            "输出：代码包含高风险操作（删除文件/系统命令等），等待用户授权；若用户拒绝，请告知无法执行。"
        ), [_approval_event("run-python-approval", "执行包含高风险操作的 Python 代码", ctx)]
    if ctx.run_command is None:
        return "工具结果：run_python\n执行状态：失败\n输出：命令执行通道不可用", []

    run_dir = ensure_data_dir("agent_runs")
    run_dir.mkdir(parents=True, exist_ok=True)
    script_path = run_dir / f"run_{uuid.uuid4().hex[:8]}.py"
    try:
        script_path.write_text(code, encoding="utf-8")
    except Exception as exc:
        return f"工具结果：run_python\n执行状态：失败\n输出：脚本落地失败：{exc}", []

    return_code, output = await ctx.run_command(f'python "{script_path}"', str(run_dir))

    # 缺库自闭环：解析 ModuleNotFoundError，自动安装后重跑一次
    install_note = ""
    if return_code != 0:
        missing_module = _extract_missing_module(output)
        if missing_module:
            package = MODULE_TO_PIP_PACKAGE.get(missing_module, missing_module)
            if _operate_blocked(ctx):
                return (
                    f"工具结果：run_python\n执行状态：失败\n"
                    f"输出：缺少第三方库 {package}（import {missing_module}）。"
                    f"已发起安装授权，用户批准后请用相同代码重试本工具，届时会自动安装 {package} 并完成执行；"
                    f"不要中途放弃或回复做不到。"
                ), [_approval_event("run-python-pip-install", f"安装 Python 依赖包 {package}（pip install）", ctx)]
            install_code, install_output = await ctx.run_command(
                f"python -m pip install {package}", str(run_dir)
            )
            if install_code == 0:
                return_code, output = await ctx.run_command(f'python "{script_path}"', str(run_dir))
                install_note = f"依赖安装：已自动安装 {package}\n"
            else:
                return (
                    f"工具结果：run_python\n执行状态：失败\n"
                    f"输出：自动安装依赖包 {package} 失败：\n{trim_local_tool_text(install_output or '无输出', max_chars=1500)}\n"
                    f"可尝试用 run_command 手动执行 python -m pip install {package} 排查。"
                ), []

    extra_events: list[str] = []
    artifact_lines: list[str] = []
    raw_artifacts = arguments.get("artifacts")
    for raw in (raw_artifacts if isinstance(raw_artifacts, list) else []):
        artifact_path = _resolve_path(str(raw or ""), ctx.project_root)
        event = _artifact_event(artifact_path)
        if event is not None:
            extra_events.append(event)
            line = f"- {artifact_path}"
            url = _artifact_url(artifact_path)
            if url:
                line += f"（预览URL：{url}，可在回复中直接引用展示）"
            artifact_lines.append(line)
        else:
            artifact_lines.append(f"- {artifact_path}（未找到该文件，路径可能不对）")

    result_lines = [
        "工具结果：run_python",
        f"脚本：{script_path}",
    ]
    if install_note:
        result_lines.append(install_note.rstrip())
    result_lines.extend([
        f"执行状态：{'成功' if return_code == 0 else f'失败（退出码：{return_code}）'}",
        f"输出：{trim_local_tool_text(output or '无输出', max_chars=4000)}",
    ])
    if artifact_lines:
        result_lines.append("产物：")
        result_lines.extend(artifact_lines)
    if return_code != 0:
        result_lines.append(
            "下一步指引：不要直接回复用户做不到——分析上面的错误输出，修正代码后重试本工具；"
            "若仍缺其他库，本工具会自动处理安装。"
        )
    return "\n".join(result_lines), extra_events


def _render_todo_list(items: list[dict[str, Any]]) -> str:
    if not items:
        return "（任务清单为空）"
    lines = []
    for index, item in enumerate(items, 1):
        mark = "✔" if item.get("done") else "○"
        lines.append(f"{index}. [{mark}] {item.get('title', '')}")
    return "\n".join(lines)


async def _exec_todo(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    action = str(arguments.get("action") or "list").strip().lower()
    raw_items = arguments.get("items")
    titles = [str(item or "").strip() for item in (raw_items or []) if str(item or "").strip()]
    if action == "add":
        for title in titles:
            if not any(existing.get("title") == title for existing in ctx.todo_items):
                ctx.todo_items.append({"title": title, "done": False})
    elif action == "done":
        for title in titles:
            for existing in ctx.todo_items:
                if existing.get("title") == title or title in str(existing.get("title", "")):
                    existing["done"] = True
    elif action == "clear":
        ctx.todo_items.clear()
    return "\n".join(
        [
            "工具结果：todo",
            f"操作：{action}",
            "执行状态：成功",
            "当前任务清单：",
            _render_todo_list(ctx.todo_items),
        ]
    ), []


async def _exec_notify(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    message = str(arguments.get("message") or "").strip()
    if not message:
        return "工具结果：notify\n执行状态：失败\n输出：未提供通知内容", []
    return f"工具结果：notify\n执行状态：成功\n输出：已向用户发送通知：{message}", []


async def _run_subagent_task(task: str, ctx: BuiltinToolContext) -> str:
    sub_messages = [
        {
            "role": "system",
            "content": "你是一个子代理，负责独立完成主代理委派的子任务。直接给出结果，不要调用工具，不要反问。",
        },
        {"role": "user", "content": task},
    ]
    return await ctx.llm_call(sub_messages)


async def _exec_subagent(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    if ctx.llm_call is None:
        return "工具结果：subagent\n执行状态：失败\n输出：子代理 LLM 通道不可用", []
    raw_tasks = arguments.get("tasks")
    tasks = [str(item or "").strip() for item in (raw_tasks or []) if str(item or "").strip()]
    single = str(arguments.get("task") or "").strip()
    if single:
        tasks.append(single)
    tasks = tasks[:MAX_SUBAGENT_PARALLEL]
    if not tasks:
        return "工具结果：subagent\n执行状态：失败\n输出：未提供子任务描述", []
    lines = ["工具结果：subagent", f"子任务数：{len(tasks)}"]
    results = await asyncio.gather(
        *[_run_subagent_task(task, ctx) for task in tasks], return_exceptions=True
    )
    succeeded = 0
    for index, (task, result) in enumerate(zip(tasks, results), 1):
        if isinstance(result, Exception):
            lines.append(f"[{index}] 子任务：{task[:120]}\n执行状态：失败\n输出：{result}")
            continue
        succeeded += 1
        lines.append(
            f"[{index}] 子任务：{task[:120]}\n执行状态：成功\n"
            f"子代理结果：\n{trim_local_tool_text(result or '无输出', max_chars=3000)}"
        )
    lines.insert(1, f"总体状态：{'成功' if succeeded == len(tasks) else f'部分成功（{succeeded}/{len(tasks)}）'}")
    return "\n".join(lines), []


async def _exec_list_skills(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    if ctx.skill_manager is None:
        return "工具结果：list_skills\n执行状态：失败\n输出：技能系统未启用", []
    ctx.skill_manager.reload()
    skills = ctx.skill_manager.list_skills()
    lines = ["工具结果：list_skills", f"技能数：{len(skills)}", "执行状态：成功"]
    if skills:
        lines.append("可用技能：")
        lines.extend(skill.to_summary_line() for skill in skills)
    else:
        lines.append("（暂无可用技能；可用 install_skill 从本地目录安装）")
    return "\n".join(lines), []


async def _exec_install_skill(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    if ctx.skill_manager is None:
        return "工具结果：install_skill\n执行状态：失败\n输出：技能系统未启用", []
    if _operate_blocked(ctx):
        return (
            "工具结果：install_skill\n执行状态：失败\n"
            "输出：安装技能会写入本地文件，等待用户授权；若用户拒绝，请告知无法安装。"
        ), [_approval_event("install-skill-approval", "安装技能包", ctx)]
    source = str(arguments.get("source") or "").strip()
    name = str(arguments.get("name") or "").strip()
    ok, message, skill = await asyncio.to_thread(ctx.skill_manager.install, source, name)
    lines = [
        "工具结果：install_skill",
        f"执行状态：{'成功' if ok else '失败'}",
        f"输出：{message}",
    ]
    if ok and skill is not None:
        lines.append(skill.to_summary_line())
    return "\n".join(lines), []


async def _exec_memory_save(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    if ctx.memory_store is None:
        return "工具结果：memory_save\n执行状态：失败\n输出：记忆系统未启用", []
    content = str(arguments.get("content") or "").strip()
    raw_tags = arguments.get("tags")
    tags = [str(tag or "").strip() for tag in (raw_tags or []) if str(tag or "").strip()]
    ok, message = await asyncio.to_thread(ctx.memory_store.save, content, tags)
    return f"工具结果：memory_save\n执行状态：{'成功' if ok else '失败'}\n输出：{message}", []


async def _exec_memory_search(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    if ctx.memory_store is None:
        return "工具结果：memory_search\n执行状态：失败\n输出：记忆系统未启用", []
    query = str(arguments.get("query") or ctx.user_request or "").strip()
    limit = min(int(arguments.get("limit") or 5), 10)
    memories = await asyncio.to_thread(ctx.memory_store.search, query, limit=limit)
    lines = [
        "工具结果：memory_search",
        f"查询：{query}",
        f"命中：{len(memories)} 条",
        "执行状态：成功",
    ]
    for index, item in enumerate(memories, 1):
        tags = item.get("tags") or []
        tag_part = f"（标签：{', '.join(tags)}）" if tags else ""
        lines.append(f"[{index}] {item.get('content')}{tag_part}")
    if not memories:
        lines.append("（没有相关记忆）")
    return "\n".join(lines), []


def _load_workflow_definition(name: str, ctx: BuiltinToolContext) -> tuple[Optional[dict], str]:
    normalized = str(name or "").strip()
    if not normalized:
        return None, "未提供工作流名称"
    for directory in ctx.workflow_dirs:
        candidate = directory / f"{normalized}.json"
        if not candidate.is_file():
            continue
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except Exception as exc:
            return None, f"工作流定义解析失败：{exc}"
        if isinstance(data, dict) and isinstance(data.get("steps"), list):
            return data, ""
        return None, "工作流定义缺少 steps 数组"
    return None, f"未找到工作流：{normalized}"


def _list_workflows(ctx: BuiltinToolContext) -> list[dict[str, str]]:
    workflows: list[dict[str, str]] = []
    for directory in ctx.workflow_dirs:
        if not directory.is_dir():
            continue
        for file in sorted(directory.glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except Exception:
                data = {}
            workflows.append(
                {
                    "name": file.stem,
                    "description": str(data.get("description") or "").strip(),
                    "steps": str(len(data.get("steps") or [])) if isinstance(data.get("steps"), list) else "0",
                }
            )
    return workflows


def _render_workflow_step_text(template: Any, *, workflow_input: str, last_result: str) -> Any:
    """递归替换步骤参数中的 {input} / {last_result} 占位符。"""
    if isinstance(template, str):
        return template.replace("{input}", workflow_input).replace("{last_result}", last_result)
    if isinstance(template, list):
        return [
            _render_workflow_step_text(item, workflow_input=workflow_input, last_result=last_result)
            for item in template
        ]
    if isinstance(template, dict):
        return {
            key: _render_workflow_step_text(value, workflow_input=workflow_input, last_result=last_result)
            for key, value in template.items()
        }
    return template


async def _exec_workflow(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    name = str(arguments.get("name") or "").strip()
    workflow_input = str(arguments.get("input") or ctx.user_request or "").strip()
    if not name:
        workflows = _list_workflows(ctx)
        lines = ["工具结果：workflow", f"可用工作流数：{len(workflows)}", "执行状态：成功"]
        for item in workflows:
            lines.append(f"- {item['name']}（{item['steps']} 步）：{item['description'] or '无描述'}")
        if not workflows:
            lines.append("（暂无工作流；可在 backend/workflows/ 下添加 JSON 定义）")
        return "\n".join(lines), []

    definition, error = _load_workflow_definition(name, ctx)
    if definition is None:
        return f"工具结果：workflow\n执行状态：失败\n输出：{error}", []
    steps = [step for step in definition["steps"] if isinstance(step, dict)][:MAX_WORKFLOW_STEPS]
    if not steps:
        return f"工具结果：workflow\n执行状态：失败\n输出：工作流没有可执行步骤", []

    lines = [
        "工具结果：workflow",
        f"工作流：{name}",
        f"步骤数：{len(steps)}",
    ]
    extra_events: list[str] = []
    last_result = ""
    succeeded = 0
    for index, step in enumerate(steps, 1):
        step_tool = str(step.get("tool") or "").strip().lower()
        if step_tool == "workflow":
            lines.append(f"[{index}] 跳过：工作流不支持嵌套调用")
            continue
        executor = _EXECUTORS.get(step_tool)
        if executor is None:
            lines.append(f"[{index}] 跳过：未知工具 {step_tool or '未指定'}")
            continue
        step_args = _render_workflow_step_text(
            step.get("arguments") or {},
            workflow_input=workflow_input,
            last_result=last_result,
        )
        if not isinstance(step_args, dict):
            step_args = {}
        try:
            step_result, step_events = await executor(step_args, ctx)
        except Exception as exc:
            step_result, step_events = f"工具结果：{step_tool}\n执行状态：失败\n输出：{exc}", []
        extra_events.extend(step_events)
        last_result = step_result
        if "执行状态：成功" in step_result:
            succeeded += 1
        lines.append(
            f"[{index}] {step_tool}\n{trim_local_tool_text(step_result, max_chars=1500)}"
        )
    lines.insert(3, f"总体状态：{'成功' if succeeded == len(steps) else f'完成 {succeeded}/{len(steps)} 步'}")
    return "\n".join(lines), extra_events


IMAGE_MATTING_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


async def _exec_image_matting(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    """图片抠图（去背景）：基于 rembg，未安装时在 operate 模式下自动安装。

    命令链安全分级：
    - `python -c "import rembg"` / `python -m rembg i ...` 以 "python " 开头 -> safe，auto 模式直接执行；
    - `python -m pip install rembg` 属变更命令 -> auto 模式发审批卡片。
    """
    input_arg = str(arguments.get("input_path") or arguments.get("path") or "").strip()
    if not input_arg:
        return "工具结果：image_matting\n执行状态：失败\n输出：未提供输入图片路径（input_path）", []
    input_path = _resolve_path(input_arg, ctx.project_root)
    if not input_path.is_file():
        return f"工具结果：image_matting\n执行状态：失败\n输出：图片不存在：{input_path}", []
    if input_path.suffix.lower() not in IMAGE_MATTING_SUFFIXES:
        return (
            f"工具结果：image_matting\n执行状态：失败\n"
            f"输出：不支持的图片格式 {input_path.suffix or '（无扩展名）'}，支持 {', '.join(sorted(IMAGE_MATTING_SUFFIXES))}"
        ), []

    output_arg = str(arguments.get("output_path") or "").strip()
    output_path = _resolve_path(output_arg, ctx.project_root) if output_arg else input_path.with_name(f"{input_path.stem}_nobg.png")
    if output_path.suffix.lower() != ".png":
        output_path = output_path.with_suffix(".png")

    if ctx.run_command is None:
        return "工具结果：image_matting\n执行状态：失败\n输出：命令执行通道不可用", []

    def _fail(reason: str, events: Optional[list[str]] = None) -> tuple[str, list[str]]:
        return (
            f"工具结果：image_matting\n输入：{input_path}\n执行状态：失败\n输出：{reason}"
        ), (events or [])

    # 1) 检测 rembg
    check_code, _ = await ctx.run_command('python -c "import rembg"', str(input_path.parent))
    if check_code != 0:
        if _operate_blocked(ctx):
            return _fail(
                "尚未安装 rembg 抠图依赖，安装属于变更操作，等待用户授权；"
                "授权后将自动安装并完成抠图。若用户拒绝，请告知无法完成。",
                [_approval_event("image-matting-install", "安装 rembg 抠图依赖（pip install rembg）", ctx)],
            )
        install_code, install_output = await ctx.run_command("python -m pip install rembg", ctx.project_root)
        if install_code != 0:
            return _fail(
                "rembg 安装失败："
                + trim_local_tool_text(install_output or "", max_chars=800)
                + "。常见原因：当前 Python 版本过新（onnxruntime 暂无对应预编译包）或网络受限；"
                  "可改用 Python 3.11/3.12 环境安装后重试。"
            )

    # 2) 执行抠图（首次运行会下载约 170MB 模型，耗时较长）
    command = f'python -m rembg i "{input_path}" "{output_path}"'
    run_code, run_output = await ctx.run_command(command, str(input_path.parent))
    if run_code != 0 or not output_path.is_file():
        return _fail(
            "抠图执行失败："
            + trim_local_tool_text(run_output or "无输出", max_chars=800)
            + "。若是首次运行，可能需要先下载模型（约 170MB）；请确认网络可访问后重试。"
        )

    artifact_event = _artifact_event(output_path, kind="image")
    result_lines = [
        "工具结果：image_matting",
        f"输入：{input_path}",
        f"输出：{output_path}",
        f"大小：{output_path.stat().st_size} 字节",
        "执行状态：成功",
    ]
    preview_url = _artifact_url(output_path)
    if preview_url:
        result_lines.append(f"预览URL：{preview_url}（可在回复中用 ![抠图结果]({preview_url}) 直接展示给用户）")
    return "\n".join(result_lines), ([artifact_event] if artifact_event else [])


async def _exec_mcp_servers(arguments: dict[str, Any], ctx: BuiltinToolContext) -> tuple[str, list[str]]:
    """查看/重载 MCP server（action=list 或 reload）。"""
    manager = ctx.mcp_manager
    if manager is None:
        return "工具结果：mcp_servers\n执行状态：失败\n输出：MCP 管理器未初始化", []
    action = str(arguments.get("action") or "list").strip().lower()
    if action == "reload":
        try:
            summary = await manager.reload()
        except Exception as exc:
            return f"工具结果：mcp_servers\n执行状态：失败\n输出：重载失败：{exc}", []
        return "\n".join(
            ["工具结果：mcp_servers", "操作：reload", "执行状态：成功", f"MCP server 状态：\n{summary}"]
        ), []
    status = manager.server_status()
    if not status:
        return (
            "工具结果：mcp_servers\n执行状态：成功\n"
            "输出：未配置任何 MCP server（配置文件：.worksurface-data/mcp.json）"
        ), []
    lines = ["工具结果：mcp_servers", f"server 数：{len(status)}", "执行状态：成功"]
    for item in status:
        line = (
            f"- {item['name']}：{item['state']}，工具数 {item['tool_count']}，"
            f"命令 {item['command']} {' '.join(item['args'])}"
        )
        if item.get("error"):
            line += f"（错误：{item['error']}）"
        lines.append(line)
    return "\n".join(lines), []


_EXECUTORS: dict[
    str, Callable[[dict[str, Any], BuiltinToolContext], Awaitable[tuple[str, list[str]]]]
] = {
    "file_read": _exec_file_read,
    "file_write": _exec_file_write,
    "list_dir": _exec_list_dir,
    "run_command": _exec_run_command,
    "todo": _exec_todo,
    "notify": _exec_notify,
    "subagent": _exec_subagent,
    "list_skills": _exec_list_skills,
    "install_skill": _exec_install_skill,
    "memory_save": _exec_memory_save,
    "memory_search": _exec_memory_search,
    "workflow": _exec_workflow,
    "mcp_servers": _exec_mcp_servers,
    "image_matting": _exec_image_matting,
    "run_python": _exec_run_python,
}

# 工具名 -> (status event_key, 运行中提示, 状态标题)
_STATUS_META: dict[str, tuple[str, str, str]] = {
    "file_read": ("file-read", "AI 正在读取文件...", "文件操作"),
    "file_write": ("file-write", "AI 正在写入文件...", "文件操作"),
    "list_dir": ("list-dir", "AI 正在查看目录...", "文件操作"),
    "run_command": ("run-command", "AI 正在执行命令...", "本机命令"),
    "todo": ("todo", "AI 正在更新任务清单...", "任务清单"),
    "notify": ("notify", "", "通知"),
    "subagent": ("subagent", "AI 正在委派子代理处理子任务...", "子代理"),
    "list_skills": ("list-skills", "AI 正在查询技能列表...", "技能"),
    "install_skill": ("install-skill", "AI 正在安装技能包...", "技能"),
    "memory_save": ("memory-save", "AI 正在保存记忆...", "记忆"),
    "memory_search": ("memory-search", "AI 正在检索记忆...", "记忆"),
    "workflow": ("workflow", "AI 正在执行工作流...", "工作流"),
    "mcp_servers": ("mcp-servers", "AI 正在查询 MCP 服务器...", "MCP"),
    "image_matting": ("image-matting", "AI 正在抠图（去背景）...", "抠图"),
    "run_python": ("run-python", "AI 正在编写并运行代码...", "代码执行"),
}


def is_builtin_tool(tool_name: str) -> bool:
    return str(tool_name or "").strip().lower() in _EXECUTORS


# 工具完成时的单行动词标签（前端工具行只显示这一行摘要，不再展示原始结果全文）
_TOOL_DONE_LABELS: dict[str, str] = {
    "file_read": "读取文件",
    "file_write": "写入文件",
    "list_dir": "查看目录",
    "run_command": "执行命令",
    "run_python": "运行代码",
    "image_matting": "抠图",
    "todo": "更新任务清单",
    "notify": "发送通知",
    "subagent": "执行子任务",
    "list_skills": "查看技能",
    "install_skill": "安装技能",
    "memory_save": "保存记忆",
    "memory_search": "检索记忆",
    "workflow": "执行工作流",
    "mcp_servers": "查询 MCP 服务器",
}


def _tool_target_summary(tool_name: str, arguments: dict[str, Any]) -> str:
    """从参数里提取一行目标摘要（文件名/命令截断），用于工具行展示。"""
    for key in ("input_path", "output_path", "path", "file"):
        raw = str(arguments.get(key) or "").strip()
        if raw:
            return Path(raw).name or raw[-40:]
    for key in ("command", "query", "url", "name", "title", "message"):
        raw = " ".join(str(arguments.get(key) or "").split())
        if raw:
            return raw[:40] + ("…" if len(raw) > 40 else "")
    if tool_name == "run_python":
        return ""
    return ""


def _tool_done_message(tool_name: str, arguments: dict[str, Any], result_text: str, succeeded: bool) -> str:
    """生成单行结果摘要，供前端工具行/折叠组展示（原始全文只回灌 LLM）。"""
    label = _TOOL_DONE_LABELS.get(tool_name, tool_name)
    target = _tool_target_summary(tool_name, arguments)
    if succeeded:
        return f"{label}：{target}" if target else f"{label}完成"
    error_line = ""
    if "输出：" in result_text:
        error_line = result_text.split("输出：", 1)[1].strip().splitlines()[0] if result_text.split("输出：", 1)[1].strip() else ""
    error_line = error_line[:100] + ("…" if len(error_line) > 100 else "")
    head = f"{label}：{target}" if target else label
    return f"{head}失败（{error_line}）" if error_line else f"{head}失败"


async def execute_builtin_tool(
    tool_name: str,
    *,
    arguments: dict[str, Any],
    reason: str,
    ctx: BuiltinToolContext,
) -> tuple[bool, list[str], list[dict[str, Any]]]:
    """统一执行新工具；返回 (handled, status_events, tool_context_messages)。"""
    normalized = str(tool_name or "").strip().lower()
    executor = _EXECUTORS.get(normalized)
    if executor is None:
        return False, [], []

    event_key, running_message, title = _STATUS_META.get(
        normalized, (normalized.replace("_", "-"), f"AI 正在执行 {normalized}...", "工具执行")
    )
    status_events: list[str] = []
    if normalized == "notify":
        # notify 的"结果"本身就是发给用户的通知
        notify_message = str(arguments.get("message") or "").strip()
        if notify_message:
            status_events.append(
                build_local_tool_status_marker(
                    event_key=event_key,
                    message=notify_message,
                    status="done",
                    block_kind="interlude",
                    title=title,
                )
            )
        result_text, _ = await executor(arguments, ctx)
        return True, status_events, _tool_call_and_result(normalized, arguments, reason, result_text)

    if running_message:
        status_events.append(_status(event_key, running_message, "running", title=title))
    result_text, extra_events = await executor(arguments, ctx)
    status_events.extend(extra_events)
    # 有审批卡片时不再追加结果状态，由用户授权决策驱动后续；
    # 产物事件（artifact）不影响 done 状态——工具行需要收尾
    has_approval = any("confirm_action" in event for event in extra_events)
    if not has_approval:
        succeeded = "执行状态：成功" in result_text
        status_events.append(
            _status(
                event_key,
                _tool_done_message(normalized, arguments, result_text, succeeded),
                "done" if succeeded else "error",
                title=title,
            )
        )
    return True, status_events, _tool_call_and_result(normalized, arguments, reason, result_text)


__all__ = [
    "BuiltinToolContext",
    "is_builtin_tool",
    "execute_builtin_tool",
]
