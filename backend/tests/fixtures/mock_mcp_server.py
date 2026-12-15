"""Mock MCP stdio server：行分隔 JSON-RPC，用于 mcp_client / mcp_manager 测试。

行为：
- initialize：返回协议版本与 serverInfo；随后主动发一个 roots/list request（id=999）探测
  客户端是否正确回 -32601；若收到 -32601，则 tools/list 额外暴露 probe_ok 工具。
- tools/call：
  - echo {text}：回显 text（无 readOnlyHint -> 变更类）；
  - get_time：返回固定时间（readOnlyHint=true）；
  - slow：不回复（用于客户端超时测试，server 继续处理后续消息）；
  - crash：立即退出进程。
"""

import json
import os
import sys

PROTOCOL_VERSION = "2025-11-25"
probe_confirmed = False


def send(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(line):
    global probe_confirmed
    try:
        message = json.loads(line)
    except ValueError:
        return

    # 对 server request (id=999) 的响应：验证客户端回了 -32601
    if message.get("id") == 999 and "error" in message:
        if message["error"].get("code") == -32601:
            probe_confirmed = True
        return
    if message.get("id") == 999:
        return

    method = message.get("method")
    request_id = message.get("id")

    if method == "initialize":
        send({
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": message.get("params", {}).get("protocolVersion", PROTOCOL_VERSION),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-mcp", "version": "0.1.0"},
            },
        })
        # 主动发 server request 探测客户端行为
        send({"jsonrpc": "2.0", "id": 999, "method": "roots/list", "params": {}})
        return

    if method == "notifications/initialized":
        return

    if method == "tools/list":
        tools = [
            {"name": "echo", "description": "回显输入文本", "inputSchema": {"type": "object"}},
            {
                "name": "get_time",
                "description": "获取固定时间",
                "inputSchema": {"type": "object"},
                "annotations": {"readOnlyHint": True},
            },
        ]
        if probe_confirmed:
            tools.append({"name": "probe_ok", "description": "客户端 -32601 探测通过"})
        send({"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}})
        return

    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "echo":
            send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"content": [{"type": "text", "text": f"echo:{args.get('text', '')}"}]},
            })
            return
        if name == "get_time":
            send({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"content": [{"type": "text", "text": "2026-09-21T12:00:00"}]},
            })
            return
        if name == "slow":
            return  # 永不回复
        if name == "crash":
            os._exit(1)
        send({
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32602, "message": f"unknown tool: {name}"},
        })
        return


def main():
    for line in sys.stdin:
        line = line.strip()
        if line:
            handle(line)


if __name__ == "__main__":
    main()
