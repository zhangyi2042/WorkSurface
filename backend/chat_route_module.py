from __future__ import annotations

from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel


class ChatRequest(BaseModel):
    messages: list
    vllm_url: Optional[str] = None
    model: Optional[str] = None
    reasoning_depth: Optional[str] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    max_tokens: int = 4096
    attachments: list = []
    search_engine: Optional[str] = "auto"
    force_web_search: bool = False
    local_system_mode: Optional[str] = "auto"


@dataclass
class ChatRouteDeps:
    resolve_model_id_async: Any
    find_pending_install_context: Any
    resolve_effective_chat_attachments: Any
    classify_chat_intent: Any
    install_python_packages: Any
    verify_installed_packages: Any
    plan_local_system_command: Any
    is_safe_local_command: Any
    get_project_root: Any
    stream_powershell_command: Any
    extract_install_target: Any
    plan_install_command: Any
    stream_exec_command: Any
    collect_missing_components_for_request: Any
    prepare_chat_messages_with_attachments: Any
    detect_chat_export_format: Any
    generate_chat_export_artifact: Any
    format_chat_file_marker: Any
    stream_chat: Any


async def _build_chat_response(req: ChatRequest, deps: ChatRouteDeps) -> StreamingResponse:
    if not req.messages or len(req.messages) == 0:
        raise HTTPException(status_code=400, detail="请提供对话消息")

    resolved_model = await deps.resolve_model_id_async(req.model, req.vllm_url)
    req.model = resolved_model

    messages = req.messages
    attachments = req.attachments or []

    last_user_text = ""
    pending_install_context = None
    if isinstance(messages, list):
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, str):
                    last_user_text = content
                break
        pending_install_context = deps.find_pending_install_context(messages)

    effective_attachments = deps.resolve_effective_chat_attachments(messages, attachments)

    intent_result, _intent_logs = await deps.classify_chat_intent(
        last_user_text,
        attachments=effective_attachments,
        has_pending_install_context=bool(pending_install_context),
        vllm_url=req.vllm_url,
        model=req.model,
        reasoning_depth=req.reasoning_depth,
        top_p=req.top_p,
    )
    chat_intent = str(intent_result.get("intent") or "general_chat")
    install_target_from_intent = str(intent_result.get("install_target") or "").strip()

    if chat_intent == "install_confirmation" and pending_install_context:
        packages_to_install, original_user_text, original_attachments, original_user_index, _install_prompt_index = pending_install_context

        async def install_stream() -> AsyncGenerator[str, None]:
            yield f"正在安装缺失组件：{', '.join(packages_to_install)}\n"
            ok, install_output = deps.install_python_packages(packages_to_install)
            if not ok:
                yield f"安装失败：\n{install_output}\n"
                return

            still_missing = deps.verify_installed_packages(packages_to_install)
            if still_missing:
                yield (
                    "安装命令已执行，但当前后端进程仍未检测到这些组件："
                    f"{', '.join(still_missing)}\n"
                    "这通常表示组件被安装到了别的 Python 环境，或当前进程需要重载模块缓存。\n"
                    "我已停止自动续跑，避免再次进入缺失依赖提示。"
                )
                if install_output:
                    yield f"\n安装输出：\n{install_output}\n"
                return

            yield "安装完成，继续处理你之前的需求...\n"

            resumed_messages = []
            if isinstance(messages, list):
                resumed_messages = list(messages[:original_user_index])
            resumed_messages.append(
                {
                    "role": "user",
                    "content": original_user_text,
                    "attachments": original_attachments,
                }
            )
            resumed_messages.append(
                {
                    "role": "system",
                    "content": "上一轮缺失组件已安装完成。请直接处理刚才那条真实用户需求，不要再次进入安装确认流程。",
                }
            )

            resumed_request = ChatRequest(
                messages=resumed_messages,
                vllm_url=req.vllm_url,
                model=req.model,
                reasoning_depth=req.reasoning_depth,
                temperature=req.temperature,
                top_p=req.top_p,
                max_tokens=req.max_tokens,
                attachments=original_attachments,
                search_engine=req.search_engine,
                force_web_search=req.force_web_search,
                local_system_mode=req.local_system_mode,
            )

            response = await _build_chat_response(resumed_request, deps)
            async for chunk in response.body_iterator:
                if isinstance(chunk, bytes):
                    yield chunk.decode("utf-8", errors="ignore")
                else:
                    yield str(chunk)

        return StreamingResponse(content=install_stream(), media_type="text/plain; charset=utf-8")

    if chat_intent == "local_system":
        async def local_system_stream() -> AsyncGenerator[str, None]:
            yield "正在分析本机操作需求...\n"
            plan, planning_logs = await deps.plan_local_system_command(
                last_user_text,
                req.vllm_url,
                model=req.model,
                reasoning_depth=req.reasoning_depth,
                top_p=req.top_p,
                local_system_mode=req.local_system_mode,
            )
            for item in planning_logs:
                item = (item or "").strip()
                if item:
                    yield item + "\n"

            if not plan:
                yield "没有生成可执行的本机操作计划，请补充更明确的路径、文件名或目标。\n"
                return

            if not plan.get("should_execute", False):
                summary = str(plan.get("summary") or plan.get("reason") or "当前请求不适合直接执行本机命令。")
                yield summary + "\n"
                return

            command = str(plan.get("command") or "").strip()
            cwd = str(plan.get("cwd") or deps.get_project_root()).strip()
            summary = str(plan.get("summary") or "执行本机操作").strip()

            if not deps.is_safe_local_command(command, req.local_system_mode):
                yield "当前会话模式下已拒绝执行该本机命令。你可以切换到“操作模式”后再试，或换成更明确的安全命令。\n"
                return

            yield f"执行计划：{summary}\n"
            yield f"工作目录：{cwd}\n"
            yield f"命令：{command}\n"
            yield "正在启动终端执行...\n"

            async for chunk in deps.stream_powershell_command(command, cwd=cwd):
                yield chunk

        return StreamingResponse(content=local_system_stream(), media_type="text/plain; charset=utf-8")

    if chat_intent == "install_request":
        install_target = install_target_from_intent or deps.extract_install_target(last_user_text)

        async def direct_install_stream() -> AsyncGenerator[str, None]:
            if not install_target:
                yield "没有识别到明确的安装目标，请直接说“帮我安装 包名/软件名”。\n"
                return

            yield f"正在分析安装目标：{install_target}\n"
            plan, planning_logs = await deps.plan_install_command(install_target, last_user_text)
            for item in planning_logs:
                item = (item or "").strip()
                if item:
                    yield item + "\n"

            if not plan:
                yield (
                    "没有为当前目标找到可执行的安装命令。\n"
                    "你可以补充说明它是 Python 包、Node 包，还是系统软件。"
                )
                return

            yield f"已选择安装命令：{plan['display_command']}\n"
            yield "正在启动终端执行安装...\n"

            async for chunk in deps.stream_exec_command(plan["exec_args"]):
                yield chunk

        return StreamingResponse(content=direct_install_stream(), media_type="text/plain; charset=utf-8")

    missing_packages, missing_external = deps.collect_missing_components_for_request("", effective_attachments)
    if missing_packages:
        async def missing_dependency_stream() -> AsyncGenerator[str, None]:
            yield (
                f"当前环境缺少以下可安装组件：{', '.join(missing_packages)}。\n"
                "如果你确认安装，请直接回复“安装”或“确认安装”，我会先自动安装，再继续处理你的需求。"
            )
            if missing_external:
                yield f"\n另外当前能力还依赖这些外部组件：{', '.join(missing_external)}。"

        return StreamingResponse(content=missing_dependency_stream(), media_type="text/plain; charset=utf-8")

    messages = await deps.prepare_chat_messages_with_attachments(
        messages,
        effective_attachments,
        req.vllm_url,
        model=req.model,
    )

    export_format = deps.detect_chat_export_format(last_user_text)
    if chat_intent == "general_chat" and export_format:
        async def export_stream() -> AsyncGenerator[str, None]:
            yield f"正在整理内容并生成{export_format.upper()}文件，请稍候...\n"
            try:
                summary, attachment = await deps.generate_chat_export_artifact(
                    messages,
                    last_user_text,
                    export_format,
                    vllm_url=req.vllm_url,
                    model=req.model,
                    reasoning_depth=req.reasoning_depth,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    max_tokens=req.max_tokens,
                )
                yield summary + "\n"
                yield deps.format_chat_file_marker(attachment) + "\n"
            except HTTPException as exc:
                detail = exc.detail if isinstance(exc.detail, str) else "导出失败"
                yield f"[ERROR] {detail}"
            except Exception as exc:
                yield f"[ERROR] 导出失败：{type(exc).__name__}: {exc}"

        return StreamingResponse(content=export_stream(), media_type="text/plain; charset=utf-8")

    async def event_stream() -> AsyncGenerator[str, None]:
        try:
            async for chunk in deps.stream_chat(
                messages,
                req.vllm_url,
                req.max_tokens,
                req.search_engine,
                force_web_search=req.force_web_search,
                model=req.model,
                reasoning_depth=req.reasoning_depth,
                temperature=req.temperature,
                top_p=req.top_p,
                local_system_mode=req.local_system_mode,
            ):
                yield chunk
        except Exception as exc:
            yield f"\n[ERROR] 对话失败：{exc}"

    return StreamingResponse(content=event_stream(), media_type="text/plain; charset=utf-8")


def register_chat_routes(app: FastAPI, deps: ChatRouteDeps) -> None:
    router = APIRouter(tags=["chat"])

    @router.post("/chat")
    async def chat(req: ChatRequest, request: Request):
        _ = request
        return await _build_chat_response(req, deps)

    app.include_router(router)
