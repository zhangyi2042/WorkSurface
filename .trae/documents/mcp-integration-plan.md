# MCP 客户端接入实施计划

## Context

本项目 AI 对话（backend/smart_chat）已完成 openhanako 核心 agent 能力的移植（工具目录、内置工具、技能、记忆、工作流、子代理、权限闸门），但工具体系封闭——只有 16 个内置工具。openhanako 的工具体系以 MCP 为生态入口，接入后可复用海量第三方 MCP server（文件系统、数据库、GitHub 等）。

**已定决策**：仅支持 stdio 传输；自研精简 JSON-RPC 客户端（零新依赖，对齐 openhanako stdio-client.ts）；配置存 `.worksurface-data/mcp.json` + 对话内管理工具；前端零改动。

## 新增文件

### 1. `backend/smart_chat/mcp_client.py`（约 200 行）

精简 stdio MCP 客户端，对齐 openhanako `core/mcp/clients/stdio-client.ts`：

```python
class McpStdioClient:
    def __init__(self, name, command, args, env, cwd, timeout=30.0)
    async def start()        # spawn + initialize 握手 + tools/list 缓存
    async def stop()         # stdin EOF -> 2s terminate -> 3s kill 三级停止
    async def list_tools() -> list[dict]
    async def call_tool(tool, arguments) -> dict
    @property is_alive -> bool
```

要点：
- 行分隔 JSON-RPC 2.0；`_reader_loop` 按 `id` 分发到 pending Future 表；server 主动 request 回 `-32601`；notification 忽略
- 握手：`initialize(protocolVersion="2025-11-25", capabilities={}, clientInfo)`，协商失败回退 `"2024-11-05"`；成功后发 `notifications/initialized`
- Windows：裸命令经 `shutil.which` + PATHEXT 解析；`.cmd/.bat` 用 `cmd.exe /d /s /c` 包装
- 每请求 `asyncio.wait_for(timeout)`；stderr 独立 task 进 WARN 日志；进程 EOF → 拒绝全部 pending + `is_alive=False`

### 2. `backend/smart_chat/mcp_manager.py`（约 260 行）

```python
@dataclass McpServerConfig: name/command/args/env/cwd/enabled/timeout

class McpManager:
    def __init__(self, project_root, catalog: ToolCatalog)
    def load_config()                    # 读 .worksurface-data/mcp.json，缺失/坏 JSON 返回 []
    async def ensure_started(timeout=4.0)  # 惰性幂等（Lock），并发连接 enabled server，总超时 4s 不拖慢对话
    async def reload()                   # 全停 -> 重读配置 -> 重连
    async def shutdown()                 # 服务退出清理子进程
    def is_mcp_tool(name) -> bool        # "mcp__" 前缀且在路由表
    async def execute_mcp_tool(tool_name, *, arguments, reason, ctx)
        -> (handled, status_events, tool_context_messages)   # 与 execute_builtin_tool 同约定
    def server_status() -> list[dict]    # 供 mcp_servers 工具
```

要点：
- 工具注册：`mcp__{server}__{tool}` 命名；ToolSpec.summary 带 `[MCP:server]` 前缀（截断 120 字符）；`mutation = not annotations.readOnlyHint`；每 server 最多注册 8 个工具防 prompt 膨胀
- 动态注销：server 掉线/重载时按 `mcp__{server}__` 前缀从 catalog 批量移除，避免 LLM 调到死工具；call 时发现掉线尝试一次性重连
- 变更类闸门：mutation 且非 operate 模式 → 复用 tools_builtin 的 `_approval_event`（confirm_action=switch_local_system_mode，前端已有渲染）
- 回灌/状态/截断：复用 tools_builtin 的 `_tool_call_and_result` / `_status` / `_operate_blocked` 与 agentic_utils 的 `trim_local_tool_text`（结果截 4000 字符）

## 修改文件

### 3. `backend/smart_chat/tool_catalog.py`
- `ToolCatalog` 新增 `unregister(name)` 与 `unregister_where(predicate)`（支持按前缀批量注销）
- `ToolSpec` 新增 `origin: str = "builtin"` 字段（MCP 工具标 `f"mcp:{server}"`）

### 4. `backend/smart_chat/service.py`（3 处集成）
- `__init__`（L1117 后）：`self.mcp_manager = McpManager(_get_project_root(), self.tool_catalog)`
- `build_agentic_planner_state`（L1989 前）：`await self.mcp_manager.ensure_started()`，try/except 吞掉仅 WARN
- 主循环 `is_builtin_tool` 分支前（L3151 前）：插入 `is_mcp_tool` 分支（yield status、extend tool_context、continue），builtin_ctx 补传 `mcp_manager=self.mcp_manager`

### 5. `backend/smart_chat/tools_builtin.py`
- `BuiltinToolContext` 加 `mcp_manager: Optional[Any] = None`
- 新增 `_exec_mcp_servers`：`action=list` 渲染各 server 状态（connected/failed/disabled/工具数/命令）；`action=reload` 触发重连。只读，不过闸门
- 注册进 `_EXECUTORS` / `_STATUS_META`；catalog 的 `build_default_catalog()` 注册对应 ToolSpec

### 6. `backend/smart_chat/module.py`
- `register_smart_chat_routes` 中挂 `app.add_event_handler("shutdown", service.mcp_manager.shutdown)` 防子进程泄漏

## 配置格式（.worksurface-data/mcp.json）

```json
{
  "servers": [
    {
      "name": "filesystem",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "E:/WORKSPACE"],
      "env": {},
      "enabled": true,
      "timeout": 30
    }
  ]
}
```

首次加载时 INFO 日志列出将启动的命令（信任边界提示）。

## 测试（backend/tests/）

- `fixtures/mock_mcp_server.py`：`python -u` 起的 mock server，响应 initialize/tools/list（echo 无 readOnlyHint、get_time 有）/tools/call（echo 回显；`slow` 参数长 sleep；`crash` 参数退出进程）；主动发一个带 id 的 request 验证 -32601 回包
- `test_mcp_client.py`：握手+list、call 回显、超时后 client 仍可用、crash 后 is_alive=False、Windows .cmd shim 解析
- `test_mcp_manager.py`：配置缺失/坏 JSON 静默降级、工具注册与 `mcp__` 命名、mutation 工具在 auto 模式被拦（断言审批卡片事件）、operate 模式放行、reload 后工具列表刷新

## 端到端验证

1. 跑 `pytest backend/tests/test_mcp_client.py backend/tests/test_mcp_manager.py`
2. 写一份 mcp.json 指向 mock server，启动后端，发 agentic 对话「用 MCP 工具回显 hello」→ 观察 `mcp__mock__echo` 被调用、`[[STATUS]]` 状态正常
3. 对话中调 `mcp_servers` 工具验证 list/reload
4. 后端重启后确认无残留子进程

## 风险

- **prompt 膨胀**：summary 截断 + 每 server 8 工具上限 + 超量 WARN
- **子进程泄漏**：shutdown 钩子 + 三级停止
- **Windows 兼容**：.cmd 包装、argv list 传参（不走 shell 字符串）、mock 测试用 `python -u`
- **首次对话延迟**：ensure_started 总超时 4s 封顶，失败静默降级不影响对话
