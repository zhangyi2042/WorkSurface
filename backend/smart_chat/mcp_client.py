"""精简 MCP stdio 客户端（移植自 openhanako core/mcp/clients/stdio-client.ts）。

协议要点：
- 行分隔 JSON-RPC 2.0：每条消息一行 JSON；
- 握手：initialize(protocolVersion, capabilities, clientInfo) -> notifications/initialized；
- 方法：tools/list、tools/call；
- server 主动发来的 request（带 id + method）一律回 -32601 method not found；
- 停止分级：stdin EOF -> 2s 后 terminate -> 再 3s 后 kill。

Windows 兼容：裸命令经 shutil.which 解析；.cmd/.bat 需经 cmd.exe /d /s /c 包装，
否则 asyncio.create_subprocess_exec 无法直接启动。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from typing import Any, Callable, Optional

MCP_PROTOCOL_VERSION = "2025-11-25"
MCP_PROTOCOL_VERSION_FALLBACK = "2024-11-05"

STDIO_GRACEFUL_SECONDS = 2.0
STDIO_FORCE_SECONDS = 3.0


class McpError(Exception):
    """MCP 调用级错误（server 返回 error 或进程异常）。"""


class McpTimeoutError(McpError):
    """MCP 请求超时。"""


def _resolve_windows_spawn(command: str, args: list[str]) -> tuple[str, list[str]]:
    """解析 Windows 下的启动命令；.cmd/.bat shim 需经 cmd.exe 包装。"""
    resolved = shutil.which(command) or command
    lower = resolved.lower()
    needs_cmd = lower.endswith((".cmd", ".bat")) or (
        not lower.endswith(".exe") and os.path.sep not in command and "/" not in command
        and not (len(command) > 1 and command[1] == ":")
    )
    if not needs_cmd:
        return resolved, list(args)
    comspec = os.environ.get("COMSPEC", "cmd.exe")
    quoted = " ".join([_quote_cmd_arg(resolved), *(_quote_cmd_arg(a) for a in args)])
    return comspec, ["/d", "/s", "/c", quoted]


def _quote_cmd_arg(value: str) -> str:
    text = str(value or "")
    if not text:
        return '""'
    if not any(ch in text for ch in ' "&|<>^()%'):
        return text
    return '"' + text.replace('"', '\\"') + '"'


class McpStdioClient:
    """一个 MCP stdio server 的会话：负责握手、请求分发、优雅停止。"""

    def __init__(
        self,
        name: str,
        command: str,
        args: Optional[list[str]] = None,
        *,
        env: Optional[dict[str, str]] = None,
        cwd: Optional[str] = None,
        timeout: float = 30.0,
        on_close: Optional[Callable[[str, bool], None]] = None,
    ) -> None:
        self.name = name
        self.command = command
        self.args = list(args or [])
        self.env = dict(env or {})
        self.cwd = cwd or None
        self.timeout = float(timeout or 30.0)
        # on_close(reason, expected)：expected=True 表示主动 stop
        self.on_close = on_close

        self._proc: Optional[asyncio.subprocess.Process] = None
        self._next_id = 1
        self._pending: dict[int, asyncio.Future] = {}
        self._reader_task: Optional[asyncio.Task] = None
        self._stderr_task: Optional[asyncio.Task] = None
        self._alive = False
        self._stopping = False

    @property
    def is_alive(self) -> bool:
        return bool(
            self._alive
            and self._proc is not None
            and self._proc.returncode is None
        )

    async def start(self) -> None:
        if self.is_alive:
            return
        if not self.command.strip():
            raise McpError("MCP server command 不能为空")

        self._stopping = False
        spawn_env = dict(os.environ)
        spawn_env.update(self.env)
        spawn_env.setdefault("PYTHONUNBUFFERED", "1")

        if sys.platform == "win32":
            spawn_command, spawn_args = _resolve_windows_spawn(self.command, self.args)
        else:
            spawn_command, spawn_args = self.command, list(self.args)

        try:
            self._proc = await asyncio.create_subprocess_exec(
                spawn_command,
                *spawn_args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.cwd or None,
                env=spawn_env,
            )
        except FileNotFoundError as exc:
            raise McpError(f"MCP server 命令不存在：{self.command}") from exc
        except Exception as exc:
            raise McpError(f"MCP server 启动失败：{exc}") from exc

        self._alive = True
        self._reader_task = asyncio.create_task(self._reader_loop())
        self._stderr_task = asyncio.create_task(self._stderr_loop())

        try:
            await self._initialize()
        except Exception:
            await self.stop()
            raise

    async def _initialize(self) -> None:
        try:
            await self._request("initialize", {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "worksurface", "title": "WorkSurface", "version": "0.1.0"},
            })
        except McpError:
            # 协议版本协商失败时回退到旧版本重试一次
            await self._request("initialize", {
                "protocolVersion": MCP_PROTOCOL_VERSION_FALLBACK,
                "capabilities": {},
                "clientInfo": {"name": "worksurface", "title": "WorkSurface", "version": "0.1.0"},
            })
        self._notify("notifications/initialized", {})

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self._request("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        return list(tools) if isinstance(tools, list) else []

    async def call_tool(self, tool: str, arguments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        result = await self._request("tools/call", {
            "name": tool,
            "arguments": dict(arguments or {}),
        })
        return result if isinstance(result, dict) else {"content": result}

    async def stop(self) -> None:
        """优雅停止：先 EOF，再 terminate，最后 kill。"""
        self._stopping = True
        proc = self._proc
        self._alive = False
        self._proc = None
        for task in (self._reader_task, self._stderr_task):
            if task and not task.done():
                task.cancel()
        self._reader_task = None
        self._stderr_task = None
        self._reject_all_pending(McpError(f"MCP server {self.name} 已停止"))
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        if proc.returncode is not None:
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=STDIO_GRACEFUL_SECONDS)
            return
        except asyncio.TimeoutError:
            pass
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=STDIO_FORCE_SECONDS)
            return
        except asyncio.TimeoutError:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=STDIO_FORCE_SECONDS)
        except asyncio.TimeoutError:
            pass

    async def _request(self, method: str, params: dict[str, Any]) -> Any:
        if not self.is_alive:
            raise McpError(f"MCP server {self.name} 未在运行")
        request_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending[request_id] = future
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        try:
            return await asyncio.wait_for(future, timeout=self.timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(request_id, None)
            raise McpTimeoutError(f"MCP 请求 {method} 超时（{self.timeout}s）") from exc

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        if not self.is_alive:
            return
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _send(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            return
        try:
            line = json.dumps(payload, ensure_ascii=False) + "\n"
            proc.stdin.write(line.encode("utf-8"))
        except Exception as exc:
            print(f"[WARN] [MCP:{self.name}] 写入 stdin 失败: {exc}")

    async def _reader_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        close_reason = "stdout EOF"
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    print(f"[WARN] [MCP:{self.name}] 忽略非 JSON 输出行")
                    continue
                self._handle_message(message)
        except asyncio.CancelledError:
            close_reason = "reader cancelled"
            raise
        except Exception as exc:
            close_reason = f"reader error: {exc}"
        finally:
            was_alive = self._alive
            self._alive = False
            self._reject_all_pending(McpError(f"MCP server {self.name} 连接断开"))
            if was_alive or not self._stopping:
                self._report_close(close_reason)

    async def _stderr_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            while True:
                raw = await proc.stderr.readline()
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    print(f"[WARN] [MCP:{self.name}] {text}")
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    def _handle_message(self, message: dict[str, Any]) -> None:
        # server 主动 request（带 id + method）：不支持，回 -32601
        if message.get("method") and message.get("id") is not None:
            self._send({
                "jsonrpc": "2.0",
                "id": message["id"],
                "error": {"code": -32601, "message": f"Method not found: {message.get('method')}"},
            })
            return
        message_id = message.get("id")
        if message_id is None:
            return  # notification，忽略
        future = self._pending.pop(message_id, None)
        if future is None or future.done():
            return
        error = message.get("error")
        if error:
            future.set_exception(McpError(str(error.get("message") or "MCP 请求失败")))
        else:
            future.set_result(message.get("result"))

    def _reject_all_pending(self, exc: Exception) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()

    def _report_close(self, reason: str) -> None:
        if self.on_close is None:
            return
        try:
            self.on_close(reason, self._stopping)
        except Exception:
            pass


__all__ = [
    "McpStdioClient",
    "McpError",
    "McpTimeoutError",
    "MCP_PROTOCOL_VERSION",
]
