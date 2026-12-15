"""MCP server 管理器（移植自 openhanako core/mcp/manager.ts 的精简设计）。

职责：
1. 加载 .worksurface-data/mcp.json 中的 MCP server 配置；
2. 惰性连接 enabled server，把它们的工具注册进 ToolCatalog（命名 mcp__{server}__{tool}）；
3. 主循环通过 is_mcp_tool / execute_mcp_tool 调用 MCP 工具，约定与 execute_builtin_tool 一致；
4. server 掉线时自动注销其工具，避免 LLM 调到死工具；
5. 变更类 MCP 工具（无 readOnlyHint）复用 operate 模式审批闸门。

配置文件示例：
{
  "servers": [
    {"name": "filesystem", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "E:/WORKSPACE"], "enabled": true, "timeout": 30}
  ]
}
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .agentic_utils import trim_local_tool_text
from .mcp_client import McpError, McpStdioClient
from .tool_catalog import ToolCatalog, ToolSpec
from .tools_builtin import (
    BuiltinToolContext,
    _approval_event,
    _operate_blocked,
    _status,
    _tool_call_and_result,
)

MCP_TOOL_NAME_MAX = 64
MCP_TOOL_SUMMARY_MAX = 120
MCP_MAX_TOOLS_PER_SERVER = 8
MCP_RESULT_MAX_CHARS = 4000
MCP_START_BUDGET_SECONDS = 4.0


@dataclass
class McpServerConfig:
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: Optional[str] = None
    enabled: bool = True
    timeout: float = 30.0


def _sanitize_name(raw: str) -> str:
    return re.sub(r"[^\w]", "_", str(raw or "").strip()) or "server"


def _extract_result_text(result: dict[str, Any]) -> str:
    """把 MCP tools/call 的 content 数组拼成纯文本。"""
    content = result.get("content") if isinstance(result, dict) else None
    if not isinstance(content, list):
        return json.dumps(result, ensure_ascii=False, default=str)
    parts: list[str] = []
    for item in content:
        if not isinstance(item, dict):
            parts.append(str(item))
            continue
        item_type = item.get("type")
        if item_type == "text":
            parts.append(str(item.get("text") or ""))
        else:
            parts.append(json.dumps(item, ensure_ascii=False, default=str))
    return "\n".join(part for part in parts if part)


class McpManager:
    """管理全部 MCP server 连接与其工具在 ToolCatalog 中的注册。"""

    def __init__(self, project_root: str, catalog: ToolCatalog) -> None:
        self.project_root = Path(project_root)
        self.catalog = catalog
        self.config_path = self.project_root / ".worksurface-data" / "mcp.json"
        self._clients: dict[str, McpStdioClient] = {}
        # 路由表：mcp 工具名 -> (server 名, 原始工具名)
        self._routes: dict[str, tuple[str, str]] = {}
        self._failed: dict[str, str] = {}
        self._start_lock = asyncio.Lock()
        self._started = False

    # ---------- 配置 ----------

    def load_config(self) -> list[McpServerConfig]:
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except Exception as exc:
            print(f"[WARN] [MCP] mcp.json 解析失败，忽略全部 MCP 配置: {exc}")
            return []
        servers = raw.get("servers") if isinstance(raw, dict) else None
        if not isinstance(servers, list):
            return []
        configs: list[McpServerConfig] = []
        for item in servers:
            if not isinstance(item, dict):
                continue
            name = _sanitize_name(str(item.get("name") or ""))
            command = str(item.get("command") or "").strip()
            if not command:
                continue
            args = item.get("args")
            env = item.get("env")
            configs.append(
                McpServerConfig(
                    name=name,
                    command=command,
                    args=[str(a) for a in args] if isinstance(args, list) else [],
                    env={str(k): str(v) for k, v in env.items()} if isinstance(env, dict) else {},
                    cwd=str(item.get("cwd") or "").strip() or None,
                    enabled=bool(item.get("enabled", True)),
                    timeout=float(item.get("timeout") or 30.0),
                )
            )
        return configs

    # ---------- 生命周期 ----------

    async def ensure_started(self, timeout: float = MCP_START_BUDGET_SECONDS) -> None:
        """惰性启动：首次对话时连接全部 enabled server；整体限时，失败静默降级。"""
        if self._started:
            return
        async with self._start_lock:
            if self._started:
                return
            self._started = True
            try:
                await asyncio.wait_for(self._connect_all(), timeout=timeout)
            except asyncio.TimeoutError:
                print("[WARN] [MCP] MCP server 启动总超时，部分 server 可能未就绪")
            except Exception as exc:
                print(f"[WARN] [MCP] MCP server 启动失败: {exc}")

    async def _connect_all(self) -> None:
        configs = [cfg for cfg in self.load_config() if cfg.enabled]
        if not configs:
            return
        print(f"[INFO] [MCP] 启动 MCP server: {', '.join(f'{c.name}({c.command})' for c in configs)}")
        results = await asyncio.gather(
            *(self._connect_server(cfg) for cfg in configs),
            return_exceptions=True,
        )
        for cfg, outcome in zip(configs, results):
            if isinstance(outcome, Exception):
                self._failed[cfg.name] = str(outcome)
                print(f"[WARN] [MCP] server {cfg.name} 连接失败: {outcome}")

    async def _connect_server(self, cfg: McpServerConfig) -> None:
        client = McpStdioClient(
            cfg.name,
            cfg.command,
            cfg.args,
            env=cfg.env,
            cwd=cfg.cwd,
            timeout=cfg.timeout,
            on_close=lambda reason, expected, server=cfg.name: self._on_server_close(server, reason, expected),
        )
        await client.start()
        tools = await client.list_tools()
        self._clients[cfg.name] = client
        self._failed.pop(cfg.name, None)
        self._register_tools(cfg.name, tools)

    async def reload(self) -> str:
        """停止全部连接 -> 重读配置 -> 重连；返回人类可读摘要。"""
        async with self._start_lock:
            await self._stop_all()
            self._started = True
            try:
                await asyncio.wait_for(self._connect_all(), timeout=MCP_START_BUDGET_SECONDS * 2)
            except asyncio.TimeoutError:
                print("[WARN] [MCP] reload 总超时")
        return self._render_status_text()

    async def shutdown(self) -> None:
        async with self._start_lock:
            await self._stop_all()

    async def _stop_all(self) -> None:
        for server in list(self._clients.keys()):
            self._unregister_tools(server)
        clients = list(self._clients.values())
        self._clients.clear()
        self._routes.clear()
        await asyncio.gather(*(client.stop() for client in clients), return_exceptions=True)

    def _on_server_close(self, server: str, reason: str, expected: bool) -> None:
        if expected:
            return
        print(f"[WARN] [MCP] server {server} 意外断开（{reason}），已移除其工具")
        self._clients.pop(server, None)
        self._unregister_tools(server)

    # ---------- 工具注册 ----------

    def _register_tools(self, server: str, tools: list[dict[str, Any]]) -> None:
        if len(tools) > MCP_MAX_TOOLS_PER_SERVER:
            print(
                f"[WARN] [MCP] server {server} 提供 {len(tools)} 个工具，"
                f"超过上限 {MCP_MAX_TOOLS_PER_SERVER}，仅注册前 {MCP_MAX_TOOLS_PER_SERVER} 个"
            )
            tools = tools[:MCP_MAX_TOOLS_PER_SERVER]
        for tool in tools:
            raw_name = str(tool.get("name") or "").strip()
            if not raw_name:
                continue
            spec_name = f"mcp__{server}__{_sanitize_name(raw_name)}"[:MCP_TOOL_NAME_MAX].lower()
            description = str(tool.get("description") or "").strip()
            summary = f"[MCP:{server}] {description or raw_name}"[:MCP_TOOL_SUMMARY_MAX]
            annotations = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
            read_only = bool(annotations.get("readOnlyHint"))
            self.catalog.register(
                ToolSpec(
                    name=spec_name,
                    summary=summary,
                    examples=[
                        json.dumps(
                            {
                                "type": "tool",
                                "tool": spec_name,
                                "arguments": {},
                                "reason": f"为什么需要调用 MCP server {server} 的 {raw_name}",
                            },
                            ensure_ascii=False,
                        )
                    ],
                    rules=[f"- {spec_name} 来自 MCP server {server}，参数结构以其描述为准"],
                    keywords=["mcp", server, raw_name],
                    mutation=not read_only,
                    origin=f"mcp:{server}",
                )
            )
            self._routes[spec_name] = (server, raw_name)

    def _unregister_tools(self, server: str) -> None:
        origin = f"mcp:{server}"
        doomed = [name for name, (srv, _) in self._routes.items() if srv == server]
        for name in doomed:
            self._routes.pop(name, None)
        self.catalog.unregister_where(lambda spec: spec.origin == origin)

    # ---------- 工具执行 ----------

    def is_mcp_tool(self, tool_name: str) -> bool:
        return str(tool_name or "").strip().lower() in self._routes

    async def execute_mcp_tool(
        self,
        tool_name: str,
        *,
        arguments: dict[str, Any],
        reason: str,
        ctx: BuiltinToolContext,
    ) -> tuple[bool, list[str], list[dict[str, Any]]]:
        normalized = str(tool_name or "").strip().lower()
        route = self._routes.get(normalized)
        if route is None:
            return False, [], []
        server, raw_tool = route

        spec = self.catalog.get(normalized)
        if spec is not None and spec.mutation and _operate_blocked(ctx):
            event = _approval_event("mcp-tool-approval", f"调用 MCP 工具 {normalized}", ctx)
            return True, [event], _tool_call_and_result(
                normalized,
                arguments,
                reason,
                f"工具结果：{normalized}\n执行状态：失败\n输出：变更操作未授权，等待用户确认",
            )

        status_events = [
            _status("mcp-tool", f"AI 正在调用 MCP 工具 {raw_tool}（{server}）...", "running", title="MCP 工具")
        ]
        client = self._clients.get(server)
        if client is None or not client.is_alive:
            client = await self._try_reconnect(server)
        if client is None:
            result_text = f"工具结果：{normalized}\n执行状态：失败\n输出：MCP server {server} 不可用，已移除其工具"
            status_events.append(_status("mcp-tool", result_text, "error", title="MCP 工具"))
            return True, status_events, _tool_call_and_result(normalized, arguments, reason, result_text)

        try:
            result = await client.call_tool(raw_tool, arguments)
            result_text_raw = _extract_result_text(result)
            is_error = bool(result.get("isError")) if isinstance(result, dict) else False
        except McpError as exc:
            result_text = f"工具结果：{normalized}\n执行状态：失败\n输出：{exc}"
            status_events.append(_status("mcp-tool", result_text, "error", title="MCP 工具"))
            return True, status_events, _tool_call_and_result(normalized, arguments, reason, result_text)
        except Exception as exc:
            result_text = f"工具结果：{normalized}\n执行状态：失败\n输出：MCP 调用异常：{exc}"
            status_events.append(_status("mcp-tool", result_text, "error", title="MCP 工具"))
            return True, status_events, _tool_call_and_result(normalized, arguments, reason, result_text)

        status = "失败" if is_error else "成功"
        result_text = "\n".join(
            [
                f"工具结果：{normalized}",
                f"执行状态：{status}",
                f"输出：\n{trim_local_tool_text(result_text_raw, max_chars=MCP_RESULT_MAX_CHARS) or '（无输出）'}",
            ]
        )
        summary = trim_local_tool_text(result_text_raw.splitlines()[0] if result_text_raw else "", max_chars=100)
        done_message = f"{raw_tool}：{summary}" if summary else (f"{raw_tool}完成" if not is_error else f"{raw_tool}失败")
        status_events.append(
            _status("mcp-tool", done_message, "done" if not is_error else "error", title=f"MCP · {server}")
        )
        return True, status_events, _tool_call_and_result(normalized, arguments, reason, result_text)

    async def _try_reconnect(self, server: str) -> Optional[McpStdioClient]:
        configs = {cfg.name: cfg for cfg in self.load_config() if cfg.enabled}
        cfg = configs.get(server)
        if cfg is None:
            self._unregister_tools(server)
            return None
        try:
            await self._connect_server(cfg)
        except Exception as exc:
            self._failed[server] = str(exc)
            self._unregister_tools(server)
            print(f"[WARN] [MCP] server {server} 重连失败: {exc}")
            return None
        return self._clients.get(server)

    # ---------- 状态 ----------

    def server_status(self) -> list[dict[str, Any]]:
        configs = self.load_config()
        status: list[dict[str, Any]] = []
        for cfg in configs:
            client = self._clients.get(cfg.name)
            tool_count = sum(1 for srv, _ in self._routes.values() if srv == cfg.name)
            if not cfg.enabled:
                state = "disabled"
            elif client is not None and client.is_alive:
                state = "connected"
            elif cfg.name in self._failed:
                state = "failed"
            else:
                state = "disconnected"
            status.append(
                {
                    "name": cfg.name,
                    "state": state,
                    "command": cfg.command,
                    "args": cfg.args,
                    "tool_count": tool_count,
                    "error": self._failed.get(cfg.name, ""),
                }
            )
        return status

    def _render_status_text(self) -> str:
        status = self.server_status()
        if not status:
            return "未配置任何 MCP server（配置文件：.worksurface-data/mcp.json）"
        lines = []
        for item in status:
            line = f"- {item['name']}：{item['state']}，工具数 {item['tool_count']}，命令 {item['command']} {' '.join(item['args'])}"
            if item.get("error"):
                line += f"（错误：{item['error']}）"
            lines.append(line)
        return "\n".join(lines)


__all__ = ["McpManager", "McpServerConfig"]
