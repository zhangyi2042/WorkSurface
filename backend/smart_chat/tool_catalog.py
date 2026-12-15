"""工具目录系统（移植自 openhanako core/tool-catalog.ts 的设计）。

职责：
1. 统一注册工具的元数据（名称、描述、参数示例、使用规则、可用性）；
2. 根据可用工具渲染 agent 决策 prompt（替代原先写死的工具列表）；
3. 提供按用户意图的轻量检索（评分排序），供动态匹配工具使用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional

CHAT_WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


@dataclass
class ToolSpec:
    """一个可被 LLM 调用的工具的完整描述。"""

    name: str
    summary: str
    examples: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    # availability(ctx) -> bool；ctx 由调用方提供（例如 {"computer_available": True}）
    availability: Optional[Callable[[dict[str, Any]], bool]] = None
    # 是否为“变更类”工具（写文件/执行变更命令等），用于权限提示
    mutation: bool = False
    # 工具来源标识：内置为 "builtin"，MCP 工具为 "mcp:{server}"（用于按来源批量注销）
    origin: str = "builtin"

    def is_available(self, ctx: Optional[dict[str, Any]] = None) -> bool:
        if self.availability is None:
            return True
        try:
            return bool(self.availability(ctx or {}))
        except Exception:
            return False


class ToolCatalog:
    """工具注册表：register / get / available / search / render_prompt。"""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        name = str(spec.name or "").strip().lower()
        if not name:
            return
        spec.name = name
        self._tools[name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(str(name or "").strip().lower())

    def unregister(self, name: str) -> bool:
        """注销单个工具（如 MCP server 掉线时移除其工具）。"""
        return self._tools.pop(str(name or "").strip().lower(), None) is not None

    def unregister_where(self, predicate: Callable[[ToolSpec], bool]) -> int:
        """按条件批量注销，返回移除数量。"""
        doomed = [name for name, spec in self._tools.items() if predicate(spec)]
        for name in doomed:
            self._tools.pop(name, None)
        return len(doomed)

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def available(self, ctx: Optional[dict[str, Any]] = None) -> list[ToolSpec]:
        return [spec for spec in self._tools.values() if spec.is_available(ctx)]

    def available_names(self, ctx: Optional[dict[str, Any]] = None) -> list[str]:
        return [spec.name for spec in self.available(ctx)]

    def search(self, query: str, *, ctx: Optional[dict[str, Any]] = None, limit: int = 8) -> list[ToolSpec]:
        """按用户意图对工具做轻量评分排序（名称/描述/关键词重合度）。"""
        normalized = str(query or "").strip().lower()
        if not normalized:
            return self.available(ctx)[:limit]
        tokens = [tok for tok in re.split(r"[\s,，。/\\:：;；]+", normalized) if tok]
        # 中文查询通常无空格分词，补充 bigram 提升命中率
        bigrams = {normalized[i : i + 2] for i in range(len(normalized) - 1)}
        scored: list[tuple[int, ToolSpec]] = []
        for spec in self.available(ctx):
            haystack = " ".join(
                [spec.name, spec.summary, " ".join(spec.keywords)]
            ).lower()
            score = 0
            for token in tokens:
                if token and token in haystack:
                    score += 2 if token in spec.name else 1
            if spec.name in normalized:
                score += 3
            if score == 0 and bigrams:
                score += sum(1 for gram in bigrams if gram in haystack)
            if score > 0:
                scored.append((score, spec))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [spec for _, spec in scored[:limit]]

    def render_planner_prompt(
        self,
        current_time: datetime,
        *,
        allowed_tools: Optional[list[str]] = None,
        ctx: Optional[dict[str, Any]] = None,
        prefer_web_search: bool = False,
        tool_limit: Optional[int] = None,
    ) -> str:
        """根据目录中可用工具渲染 agent 决策 prompt（与原文本 JSON 协议兼容）。"""
        if allowed_tools is not None:
            normalized_allowed = {
                str(item or "").strip().lower() for item in allowed_tools if str(item or "").strip()
            }
            specs = [
                self._tools[name] for name in self._tools if name in normalized_allowed
            ]
            specs = [spec for spec in specs if spec.is_available(ctx)]
        else:
            specs = self.available(ctx)

        preference_note = (
            "- 本轮用户偏好更接近“优先联网获取最新资料”；只要存在合理的外部信息价值，就优先使用 `web_search`。"
            if prefer_web_search and any(spec.name == "web_search" for spec in specs)
            else ""
        )

        tool_descriptions: list[str] = []
        tool_examples: list[str] = []
        rules: list[str] = []
        for index, spec in enumerate(specs, 1):
            tool_descriptions.append(f"{index}. {spec.name}：{spec.summary}" if spec.summary else f"{index}. {spec.name}")
            tool_examples.extend(spec.examples)
            rules.extend(spec.rules)

        names = {spec.name for spec in specs}
        if tool_limit is None:
            tool_limit = 12 if "computer_use" in names else 8
        rules.append(f"- 工具调用最多连续 {tool_limit} 次")
        rules.append("- 如果要用 local_system 或 run_command，只传原始任务描述/命令，不要编造执行结果")
        if "run_python" in names:
            rules.append(
                "- 遇到没有现成工具的需求（Office 文档 docx/xlsx/pptx、PDF、图片/音视频处理、格式转换、"
                "数据计算、爬虫、文件批量处理等），禁止直接回答做不到：必须用 run_python 编写并执行 Python 代码完成。"
                "缺第三方库不用担心——run_python 会自动检测缺失并安装（首次可能需用户授权），失败后分析错误输出、"
                "修正代码重试；只有用户明确拒绝授权时才允许说明无法完成"
            )
            rules.append(
                "- 生成给用户的文件（图片/文档/表格等）优先保存到数据目录的 uploads 或 generated_media 下，"
                "并在 run_python 的 artifacts 参数里声明产物路径，让用户能直接在对话中看到结果"
            )
        if preference_note:
            rules.append(preference_note)

        weekday = CHAT_WEEKDAY_NAMES[current_time.weekday()]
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


def build_default_catalog() -> ToolCatalog:
    """注册全部内置工具（含原有 web_search/web_fetch/local_system/computer_use）。"""
    catalog = ToolCatalog()

    catalog.register(
        ToolSpec(
            name="web_search",
            summary="联网搜索最新资料",
            keywords=["搜索", "新闻", "最新", "资料", "search"],
            examples=[
                '{"type":"tool","tool":"web_search","arguments":{"query":"搜索关键词","max_results":5},"reason":"为什么要搜索"}'
            ],
            rules=[
                "- 不知道具体 URL 时先用 web_search，不要直接用 web_fetch",
                "- 用户询问最新动态、新闻、政策、天气、股价、汇率、实时数据时，可以调用网页工具",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="web_fetch",
            summary="抓取指定网页的正文内容",
            keywords=["网页", "抓取", "url", "fetch"],
            examples=[
                '{"type":"tool","tool":"web_fetch","arguments":{"url":"https://example.com"},"reason":"为什么要抓取这个网页"}'
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="local_system",
            summary="规划并执行本机操作（程序、环境、系统状态等）",
            keywords=["本机", "系统", "环境", "程序", "安装", "local"],
            examples=[
                '{"type":"tool","tool":"local_system","arguments":{"task":"检查本机 Python 版本"},"reason":"为什么需要读取或操作本机环境"}'
            ],
            rules=[
                "- local_system 适合启动/查询本机程序、文件、目录、环境、命令和系统状态",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="computer_use",
            summary="操作桌面窗口：查看窗口、读取界面元素、点击/输入/滚动",
            keywords=["窗口", "桌面", "点击", "输入", "界面", "computer"],
            examples=[
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"open_app","target":"记事本"},"reason":"为什么需要先打开应用"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"list_apps"},"reason":"为什么需要先查看已打开窗口"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"focus_app","target":"记事本"},"reason":"为什么需要将后续动作绑定到这个窗口"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"observe_app","target":"微信"},"reason":"为什么需要读取这个窗口"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"微信","action":"click_element","element_id":"uia:12"},"reason":"为什么要点击这个元素"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"微信","action":"click_element","match_text":"发送","role":"button"},"reason":"为什么要点击发送按钮"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"记事本","action":"type_text","element_id":"uia:8","text":"你好"},"reason":"为什么要输入文字"}',
                '{"type":"tool","tool":"computer_use","arguments":{"operation":"act","target":"资源管理器","action":"scroll","element_id":"uia:5","direction":"down","amount":1},"reason":"为什么要滚动"}',
            ],
            rules=[
                "- computer_use 适合查看已打开窗口、读取界面元素，并基于 element_id 执行点击/输入/滚动",
                "- 使用 computer_use 时，通常先 open_app 或 list_apps；如果需要把后续动作绑定到某个窗口，可先 focus_app 或 observe_app，再 act",
                "- act 优先使用 match_text + role 来定位元素；只有在上下文已经给出 element_id 时才直接传 element_id",
                "- 不要输出 input_text、click、scroll 这类旧 operation；统一使用 operation=act + action 字段",
                "- 对于“打开软件后输入文字/点击按钮/滚动界面”这类桌面任务，仅拿到窗口列表、聚焦窗口、读取元素都不算完成；必须继续调用 act，直到真正完成用户动作，或明确说明被权限/界面限制阻塞",
            ],
            availability=lambda ctx: bool(ctx.get("computer_available")),
        )
    )

    # ---- 以下为移植自 openhanako 的新工具 ----
    catalog.register(
        ToolSpec(
            name="file_read",
            summary="读取本地文本文件内容（txt/md/json/csv/py/js 等文本类文件）",
            keywords=["读取", "文件", "查看", "read", "file"],
            examples=[
                '{"type":"tool","tool":"file_read","arguments":{"path":"E:/WORKSPACE/example.txt","max_chars":4000},"reason":"为什么要读取这个文件"}'
            ],
            rules=[
                "- file_read 只读不写；用户要求查看/总结/分析本地文件内容时优先使用",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="file_write",
            summary="写入或追加本地文本文件（会修改磁盘内容）",
            keywords=["写入", "保存", "文件", "write", "save"],
            examples=[
                '{"type":"tool","tool":"file_write","arguments":{"path":"E:/WORKSPACE/notes.md","content":"文件内容","mode":"overwrite"},"reason":"为什么要写入这个文件"}'
            ],
            rules=[
                "- file_write 会修改磁盘文件；用户明确要求保存/生成文本文件时使用，mode 取 overwrite 或 append",
            ],
            mutation=True,
        )
    )
    catalog.register(
        ToolSpec(
            name="list_dir",
            summary="列出本地目录下的文件和子目录",
            keywords=["目录", "列表", "浏览", "list", "dir", "文件夹"],
            examples=[
                '{"type":"tool","tool":"list_dir","arguments":{"path":"E:/WORKSPACE","max_entries":100},"reason":"为什么要查看这个目录"}'
            ],
            rules=[
                "- 用户询问某个目录里有什么文件、或需要先了解目录结构再操作时使用 list_dir",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="run_command",
            summary="直接执行一条 PowerShell 命令（有安全策略限制）",
            keywords=["命令", "执行", "运行", "command", "powershell", "脚本"],
            examples=[
                '{"type":"tool","tool":"run_command","arguments":{"command":"Get-ChildItem E:/WORKSPACE","cwd":"E:/WORKSPACE"},"reason":"为什么要执行这条命令"}'
            ],
            rules=[
                "- run_command 适合执行明确的一条命令；查询类命令直接执行，变更类命令需要操作模式权限",
                "- 需要复杂规划的本机任务（装软件、多步操作）用 local_system，不要用 run_command",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="todo",
            summary="管理本轮任务清单（add/list/done/clear），用于多步骤任务跟踪",
            keywords=["任务", "待办", "清单", "todo", "步骤", "计划"],
            examples=[
                '{"type":"tool","tool":"todo","arguments":{"action":"add","items":["第一步：收集资料","第二步：生成文档"]},"reason":"任务有多个步骤，先建立清单"}',
                '{"type":"tool","tool":"todo","arguments":{"action":"done","items":["第一步：收集资料"]},"reason":"该步骤已完成"}',
            ],
            rules=[
                "- 用户需求包含 3 个及以上步骤时，先用 todo 建立任务清单，再逐步执行并更新状态",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="notify",
            summary="向用户发送一条进度通知（不中断当前回答）",
            keywords=["通知", "提醒", "进度", "notify"],
            examples=[
                '{"type":"tool","tool":"notify","arguments":{"message":"资料已收集完毕，开始生成文档"},"reason":"告知用户当前进度"}'
            ],
            rules=[
                "- 长任务的关键节点可以用 notify 告知用户进度；不要滥用",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="subagent",
            summary="把子任务委派给一个子代理（独立 LLM 调用）处理并返回结果",
            keywords=["子代理", "委派", "翻译", "总结", "起草", "subagent"],
            examples=[
                '{"type":"tool","tool":"subagent","arguments":{"task":"把以下要点扩写成 300 字的项目简介：..."},"reason":"主流程需要一个独立的文案起草子任务"}'
            ],
            rules=[
                "- subagent 适合可独立完成、不需要工具的子任务（起草、翻译、总结、改写）；子任务描述要自包含",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="list_skills",
            summary="列出当前可用的技能包（skill）",
            keywords=["技能", "skill", "能力"],
            examples=[
                '{"type":"tool","tool":"list_skills","arguments":{},"reason":"用户想知道有哪些技能可用"}'
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="install_skill",
            summary="从本地目录安装一个新的技能包（会复制文件到技能目录）",
            keywords=["安装技能", "install", "skill"],
            examples=[
                '{"type":"tool","tool":"install_skill","arguments":{"source":"D:/skills/my-skill","name":"my-skill"},"reason":"用户要求安装这个技能包"}'
            ],
            rules=[
                "- install_skill 的 source 必须是包含 SKILL.md 的本地目录",
            ],
            mutation=True,
        )
    )
    catalog.register(
        ToolSpec(
            name="memory_save",
            summary="保存一条跨会话长期记忆（用户偏好、重要事实、项目约定）",
            keywords=["记住", "记忆", "偏好", "memory"],
            examples=[
                '{"type":"tool","tool":"memory_save","arguments":{"content":"用户偏好：报告默认用中文、A4 版式","tags":["偏好","报告"]},"reason":"用户明确要求记住这个偏好"}'
            ],
            rules=[
                "- 用户说“记住/以后都按...”时，用 memory_save 保存；不要保存闲聊内容",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="memory_search",
            summary="检索跨会话长期记忆",
            keywords=["记忆", "回忆", "以前", "上次", "memory"],
            examples=[
                '{"type":"tool","tool":"memory_search","arguments":{"query":"报告格式偏好","limit":5},"reason":"需要回忆用户之前的要求"}'
            ],
            rules=[
                "- 用户提到“上次/以前/我之前说过”时，先用 memory_search 检索记忆",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="workflow",
            summary="执行预定义的多步骤工作流（不带 name 时列出可用工作流）",
            keywords=["工作流", "workflow", "流程", "模板"],
            examples=[
                '{"type":"tool","tool":"workflow","arguments":{},"reason":"列出可用工作流"}',
                '{"type":"tool","tool":"workflow","arguments":{"name":"meeting-notes","input":"会议记录原文..."},"reason":"用户要求按工作流处理"}',
            ],
            rules=[
                "- 用户需求命中某个工作流的描述时，优先用 workflow 执行；步骤中的 {input} 会被替换为 input 参数",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="run_python",
            summary="编写并执行一段 Python 代码完成任务（没有现成工具时的通用手段）；产物可通过 artifacts 声明并直接展示给用户",
            keywords=["代码", "python", "计算", "转换", "处理", "脚本", "code"],
            examples=[
                '{"type":"tool","tool":"run_python","arguments":{"code":"from PIL import Image\\nimg = Image.open(r\'E:/WORKSPACE/uploads/a.png\')\\nimg.rotate(90).save(r\'E:/WORKSPACE/uploads/a_rotated.png\')","artifacts":["E:/WORKSPACE/uploads/a_rotated.png"]},"reason":"用户要旋转图片，没有现成工具，写代码完成"}'
            ],
            rules=[
                "- 代码要完整可运行；文件路径用绝对路径（r'...' 原始字符串避免转义问题）",
                "- 生成给用户看的文件保存到数据目录的 uploads 或 generated_media 下，并在 artifacts 数组里声明绝对路径",
                "- 删除文件/系统命令等高风险代码需用户授权；普通计算与文件生成直接可执行",
            ],
        )
    )
    catalog.register(
        ToolSpec(
            name="image_matting",
            summary="图片抠图（去除背景，输出透明 PNG），基于 rembg 本地模型",
            keywords=["抠图", "去背景", "透明背景", "抠像", "matting", "remove background"],
            examples=[
                '{"type":"tool","tool":"image_matting","arguments":{"input_path":"E:/WORKSPACE/uploads/photo.png"},"reason":"用户要求去除图片背景"}'
            ],
            rules=[
                "- 用户要求抠图/去背景/换透明底时直接用 image_matting；输出默认在输入同目录生成 *_nobg.png",
                "- 用户上传的图片附件一般在 uploads/ 目录，可先用 list_dir 确认文件名",
                "- 首次使用需要安装依赖或下载模型（约 170MB），耗时较长属正常现象，如实告知用户",
            ],
            mutation=True,
        )
    )
    catalog.register(
        ToolSpec(
            name="mcp_servers",
            summary="查看或重载 MCP 服务器（action=list 查看状态，action=reload 重读配置并重连）",
            keywords=["mcp", "服务器", "工具", "插件", "扩展"],
            examples=[
                '{"type":"tool","tool":"mcp_servers","arguments":{"action":"list"},"reason":"用户想查看 MCP 服务器状态"}',
                '{"type":"tool","tool":"mcp_servers","arguments":{"action":"reload"},"reason":"用户修改了 mcp.json 后要求重载"}',
            ],
            rules=[
                "- 用户询问 MCP 服务器状态、或修改了 .worksurface-data/mcp.json 配置后，使用 mcp_servers",
            ],
        )
    )
    return catalog


_DEFAULT_CATALOG: Optional[ToolCatalog] = None


def get_default_catalog() -> ToolCatalog:
    global _DEFAULT_CATALOG
    if _DEFAULT_CATALOG is None:
        _DEFAULT_CATALOG = build_default_catalog()
    return _DEFAULT_CATALOG


__all__ = [
    "ToolSpec",
    "ToolCatalog",
    "build_default_catalog",
    "get_default_catalog",
]
