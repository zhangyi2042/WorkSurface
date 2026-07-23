"""backend/document.py - 文档生成 API（通用文档生成）"""
import asyncio
import json
import os
import re
from datetime import datetime
from typing import AsyncGenerator, Optional

import httpx
from fastapi import HTTPException

from ppt_slide_ir import normalize_slide_ir_document
from web_research import (
    maybe_augment_prompt_with_web_research,
    build_research_status_event,
    build_research_sources_event,
    fetch_webpage_excerpt,
    should_use_web_research,
)


# 默认 vLLM 地址（全局统一默认值，其他模块应从此处导入）
DEFAULT_VLLM_URL = "http://192.168.78.125:8000/v1"
# 默认使用的模型 ID（当 vLLM 无法返回可用模型时的最终兑底）
DEFAULT_MODEL_ID = "qwen3.6-27b"


def get_configured_model_id() -> str:
    return (os.environ.get("VLLM_MODEL") or "").strip()


def _resolve_model_id(model: Optional[str]) -> str:
    """同步版本：当未指定模型时返回硬编码默认值（仅用于无法 await 的场景）"""
    return (model or "").strip() or get_configured_model_id() or DEFAULT_MODEL_ID


async def resolve_model_id_async(model: Optional[str], vllm_url: Optional[str] = None) -> str:
    """异步版本：当未指定模型时，优先从 vLLM 查询可用模型列表中的第一个"""
    specified = (model or "").strip()
    if specified:
        return specified

    configured_model = get_configured_model_id()
    if configured_model:
        return configured_model

    models_urls = build_vllm_models_url_candidates(vllm_url)
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            for models_url in models_urls:
                resp = await client.get(models_url)
                if resp.status_code != 200:
                    print(f"[Model] 模型列表地址不可用: {models_url} -> HTTP {resp.status_code}")
                    continue
                payload = resp.json()
                models = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(models, list) and models:
                    first_id = str(models[0].get("id") or "").strip()
                    if first_id:
                        print(f"[Model] 动态解析模型: {first_id} from {models_url}")
                        return first_id
    except Exception as e:
        print(f"[Model] 动态获取模型失败，回退到默认模型: {e}")
    return DEFAULT_MODEL_ID

ASSISTANT_NAME = "深界智能"
ASSISTANT_POSITIONING = "全能型办公场景文档处理专家"
ASSISTANT_EXPERTISE = "所有办公软件的操作、深度理解用户需求并帮助用户解决问题"
ASSISTANT_IDENTITY_PROMPT = (
    f"你的名字是{ASSISTANT_NAME}，身份定位是{ASSISTANT_POSITIONING}，擅长{ASSISTANT_EXPERTISE}。\n\n"
)

CHAT_WEEKDAY_NAMES = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def _get_project_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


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
    ignored = {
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
    }
    if lowered_candidate in ignored:
        return None

    if _looks_like_node_package(candidate, raw):
        return candidate, "node"
    return candidate, "python"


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

    if any(keyword in lowered for keyword in ["python版本", "python 版本", "python version"]):
        return {
            "should_execute": True,
            "summary": "检查本机 Python 版本",
            "command": "python --version",
            "cwd": project_root,
            "action_type": "check_environment",
        }
    if any(keyword in lowered for keyword in ["node版本", "node 版本", "node version"]):
        return {
            "should_execute": True,
            "summary": "检查本机 Node.js 版本",
            "command": "node --version",
            "cwd": project_root,
            "action_type": "check_environment",
        }
    if any(keyword in lowered for keyword in ["npm版本", "npm 版本", "npm version"]):
        return {
            "should_execute": True,
            "summary": "检查本机 npm 版本",
            "command": "npm.cmd --version",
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

    scanner_or_network_keywords = [
        "扫描仪",
        "扫描设置",
        "扫描配置",
        "网络扫描",
        "共享扫描",
        "扫描服务",
        "scanner",
        "scan",
        "twain",
        "wia",
        "局域网",
        "网络共享",
        "共享打印",
        "打印机",
        "printer",
        "网卡",
        "ip",
        "ip地址",
        "连通性",
        "网络设置",
    ]
    ip_match = re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text)
    if any(keyword in lowered for keyword in scanner_or_network_keywords):
        target_ip = ip_match.group(0) if ip_match else ""
        escaped_ip = target_ip.replace("'", "''")
        scanner_operation_keywords = [
            "加入",
            "添加",
            "接入",
            "连接",
            "安装",
            "配置",
            "调用",
            "使用",
            "启用",
            "add",
            "connect",
            "install",
            "configure",
            "setup",
            "use",
        ]
        device_pattern = "scan|scanner|twain|wia|canon|hp|epson|brother|xerox|ricoh|pantum|fuji|fujitsu|apeos"
        if target_ip and any(keyword in lowered for keyword in scanner_operation_keywords):
            operation_commands = [
                f"$targetIp = '{escaped_ip}'",
                f"$devicePattern = '{device_pattern}'",
                "Write-Output '=== 操作目标 ==='",
                "Write-Output ('目标网络设备: ' + $targetIp)",
                "$existingPrinters = @(Get-Printer -ErrorAction SilentlyContinue | Where-Object { $_.PortName -eq $targetIp -or $_.PortName -eq ('IP_' + $targetIp) -or $_.Name -match $devicePattern })",
                "$driver = Get-PrinterDriver -ErrorAction SilentlyContinue | Where-Object { $_.Name -match $devicePattern } | Select-Object -First 1",
                "if ($existingPrinters.Count -gt 0) { Write-Output '=== 操作结论 ==='; Write-Output ('已检测到本机已有可用设备: ' + $existingPrinters[0].Name) } elseif ($driver) { $portName = 'IP_' + $targetIp; if (-not (Get-PrinterPort -Name $portName -ErrorAction SilentlyContinue)) { Add-PrinterPort -Name $portName -PrinterHostAddress $targetIp | Out-Null }; $printerName = 'WorkSurface Network Scanner ' + $targetIp; if (-not (Get-Printer -Name $printerName -ErrorAction SilentlyContinue)) { Add-Printer -Name $printerName -PortName $portName -DriverName $driver.Name | Out-Null }; Write-Output '=== 操作结论 ==='; Write-Output ('已为本机创建网络设备入口: ' + $printerName + '，驱动: ' + $driver.Name) } else { Write-Output '=== 操作结论 ==='; Write-Output '未找到可复用的本机打印驱动，无法自动完成添加。请先安装对应厂商驱动后再试。' }",
                f"Write-Output '=== 目标地址连通性 ==='; Test-NetConnection -ComputerName {escaped_ip} -InformationLevel Detailed | Select-Object ComputerName,RemoteAddress,PingSucceeded,TcpTestSucceeded | Format-List | Out-String -Width 240",
                "Write-Output '=== WIA 服务状态 ==='; Get-Service stisvc -ErrorAction SilentlyContinue | Select-Object Status,StartType,DisplayName | Format-Table -AutoSize | Out-String -Width 240",
            ]
            return {
                "should_execute": True,
                "summary": f"确保本机可使用网络扫描仪 {target_ip}",
                "command": "; ".join(operation_commands) + ";",
                "cwd": project_root,
                "action_type": "ensure_network_scanner",
            }
        diagnostic_commands = [
            "Write-Output '=== 本机网络配置 ==='; Get-NetIPConfiguration | Select-Object -First 4 InterfaceAlias,@{Name='IPv4';Expression={($_.IPv4Address | Select-Object -First 1).IPAddress}},@{Name='Gateway';Expression={($_.IPv4DefaultGateway | Select-Object -First 1).NextHop}} | Format-Table -AutoSize | Out-String -Width 240",
            "Write-Output '=== WIA 服务状态 ==='; Get-Service stisvc -ErrorAction SilentlyContinue | Select-Object Status,StartType,DisplayName | Format-Table -AutoSize | Out-String -Width 240",
            f"Write-Output '=== 扫描相关设备 ==='; Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue | Where-Object Name -match '{device_pattern}' | Select-Object Status,PNPClass,Name | Format-Table -AutoSize | Out-String -Width 240",
            f"Write-Output '=== 打印机/共享信息 ==='; Get-Printer -ErrorAction SilentlyContinue | Where-Object Name -match '{device_pattern}' | Select-Object Name,PortName,DriverName,Shared | Format-Table -AutoSize | Out-String -Width 240",
        ]
        summary = "检查本机扫描/网络共享相关设置"
        if target_ip:
            diagnostic_commands.insert(
                1,
                f"Write-Output '=== 目标地址连通性 ==='; Test-NetConnection -ComputerName {escaped_ip} -InformationLevel Detailed | Select-Object ComputerName,RemoteAddress,PingSucceeded,TcpTestSucceeded | Format-List | Out-String -Width 240"
            )
            summary = f"检查本机扫描/网络共享设置，并测试与 {target_ip} 的连通性"
        command = "; ".join(diagnostic_commands) + ";"
        return {
            "should_execute": True,
            "summary": summary,
            "command": command,
            "cwd": project_root,
            "action_type": "check_network_scanner",
        }

    search_match = re.search(r"(?:查找|搜索)(?:本机)?(?:里|中)?(?:的)?(.+?)(?:文件|文件夹|目录)?$", text)
    if search_match:
        keyword = search_match.group(1).strip().strip("“”\"'` ")
        keyword = re.sub(r"^(叫|名为|名称是)", "", keyword).strip()
        if keyword:
            safe_keyword = keyword.replace("'", "''")
            command = (
                f"Get-ChildItem -Path '{escaped_root}' -Recurse -Force -ErrorAction SilentlyContinue | "
                f"Where-Object {{ $_.Name -like '*{safe_keyword}*' }} | "
                "Select-Object -First 50 FullName,Length,LastWriteTime | Format-Table -AutoSize | Out-String -Width 300"
            )
            return {
                "should_execute": True,
                "summary": f"在项目目录中查找包含“{keyword}”的文件或目录",
                "command": command,
                "cwd": project_root,
                "action_type": "find_file",
            }

    return None


def _should_force_safe_local_fallback(plan: dict | None) -> bool:
    action_type = str((plan or {}).get("action_type") or "").strip().lower()
    return action_type in {"check_network_scanner", "check_network", "ensure_network_scanner"}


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
    mutation_patterns = [
        r"\badd-printer\b",
        r"\badd-printerport\b",
    ]
    if any(normalized.startswith(prefix) for prefix in mutation_starters) or any(re.search(pattern, normalized) for pattern in mutation_patterns):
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


THINK_CLOSE = "</think>"
THINK_OPEN = "<think>"
THINK_START_PATTERNS = [
    "Here's a thinking process",
    "Here is a thinking process",
    "Let me think",
    "Thinking process",
    "My thought process",
    "1. **Analyze",
    "1. **Identify",
    "1. **Understand",
    "1. **Draft",
    "1. **Review",
    "1. **Final",
    "2. **Draft",
    "2. **Review",
    "3. **Final",
]
THINK_LINE_PATTERNS = [
    re.compile(r"^\*[^*]{3,}\*", re.IGNORECASE),
    re.compile(r"^\[.*\]$", re.IGNORECASE),
    re.compile(r"^\s*\d+\.\s+\*\*(?:Analyze|Identify|Draft|Drafting|Review|Final Check|Final Polish|Construct Final Response|Output Generation)", re.IGNORECASE),
    re.compile(r"^\s*\*\*(?:Role|Task|Topic|Format|Length|Language|Constraint|Key concepts?|Key points?|Draft|Drafting|Refining|Idea|Result):\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*\*(?:Role|Task|Topic|Format|Length|Language|Constraint|Key concepts?|Key points?|Draft|Drafting|Refining|Idea|Result):\*\*.*$", re.IGNORECASE),
    re.compile(r"^\s*[*-]\s+\*(?:Topic|Format|Length|Language|Constraint|Key concepts?|Key points?|Draft|Drafting|Refining|Idea|Result)\*:\s*.*$", re.IGNORECASE),
    re.compile(r"^\s*\*(?:Self-correction|Refinement|Note|Result)\*:\s*.*$", re.IGNORECASE),
    re.compile(r"^(?:output matches|all aligned|all constraints|proceeds?|proceeding|ready to (?:output|generate)|draft is ready|will output|the draft|the response)", re.IGNORECASE),
    re.compile(r"^(?:structure check|format check|content check|quality check|final check|tone check|word count)", re.IGNORECASE),
    re.compile(r"^[-•]\s*(?:para|section|paragraph|part|step)\s*\d", re.IGNORECASE),
    re.compile(r"^\*\(?(?:done|complete|finished|ready)\.?\)\*$", re.IGNORECASE),
    re.compile(r"^->", re.IGNORECASE),
]
FINAL_ANSWER_LINE_PATTERNS = [
    re.compile(r"^\s*(?:text|final answer|answer|output)\s*:\s*(.+)$", re.IGNORECASE),
    re.compile(r"^\s*(?:最终答案|最终输出|正文|回答|输出)\s*[：:]\s*(.+)$", re.IGNORECASE),
]
FINAL_SECTION_PATTERNS = [
    re.compile(
        r"^\s*\d+\.\s+\*\*(?:Final Output(?: Generation)?|Construct Final Response|Final Polish|Final Verification(?: against Constraints)?)\*\.?:?\*?\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    re.compile(r"^\s*(?:output generation|final answer|final output)\.?\s*$", re.IGNORECASE | re.MULTILINE),
]
REASONING_BOOKKEEPING_PATTERNS = [
    re.compile(r"^(?:count(?: check)?|word count(?: check)?|character count|total\s*:)", re.IGNORECASE),
    re.compile(r"^(?:ready\.?|proceeds?\.?|perfect\.?|matches perfectly\.?|all aligned\.?|output matches\.?)$", re.IGNORECASE),
    re.compile(r"^(?:final verification|self-correction|refinement|done|draft generation)", re.IGNORECASE),
    re.compile(r"^\[done\]$", re.IGNORECASE),
]
CHAT_META_LINE_PATTERNS = [
    re.compile(r"^(?:important rules?|determine response strategy)[:：]?\s*$", re.IGNORECASE),
    re.compile(r"^(?:acknowledge the question directly|clarify that as an ai|keep it concise).*", re.IGNORECASE),
    re.compile(r"^(?:do not say|based on your query|just answer directly|i(?:'| a)?m analy[sz]ing).*", re.IGNORECASE),
    re.compile(r"^(?:用户(?:在|正)?询问|用户问询|用户问到|用户问的是).*$"),
    re.compile(r"^(?:根据系统提示|结合系统提示|按照系统提示|依据系统提示).*$"),
    re.compile(r"^(?:我的名字是|身份定位是|我需要直接回答|不要解释思考过程|不要使用markdown标题|不要使用emoji|语气专业客观|构建回答|回答如下|最终回答如下).*$"),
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
    "off": {
        "enable_thinking": False,
        "thinking_token_budget": 0,
        "reasoning_effort": "low",
    },
    "low": {
        "enable_thinking": True,
        "thinking_token_budget": 2048,
        "reasoning_effort": "low",
    },
    "medium": {
        "enable_thinking": True,
        "thinking_token_budget": 8192,
        "reasoning_effort": "medium",
    },
    "high": {
        "enable_thinking": True,
        "thinking_token_budget": 16384,
        "reasoning_effort": "high",
    },
}


def with_no_think_instruction(prompt: str) -> str:
    text = (prompt or "").strip()
    if not text:
        return NO_THINK_INSTRUCTION
    if NO_THINK_INSTRUCTION in text:
        return text
    return f"{text}\n\n{NO_THINK_INSTRUCTION}"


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


STREAM_EVENT_MARKER = "[[STREAM]]"
REASONING_EVENT_MARKER = "[[REASONING]]"


def build_stream_event(phase: str, *, replace: bool = False) -> str:
    payload = {"type": "stream_phase", "phase": phase, "replace": replace}
    return f"{STREAM_EVENT_MARKER}{json.dumps(payload, ensure_ascii=False)}\n"


def build_reasoning_event(content: str, *, replace: bool = False) -> str:
    payload = {"type": "reasoning_delta", "content": content, "replace": replace}
    return f"{REASONING_EVENT_MARKER}{json.dumps(payload, ensure_ascii=False)}\n"


async def stream_text_incrementally(text: str, *, chunk_size: int = 24) -> AsyncGenerator[str, None]:
    normalized = text or ""
    if not normalized:
        return
    safe_chunk_size = max(1, chunk_size)
    for start in range(0, len(normalized), safe_chunk_size):
        yield normalized[start : start + safe_chunk_size]
        await asyncio.sleep(0)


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


def _estimate_text_token_count(text: str) -> int:
    return max(1, len(text or ""))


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
    safe_value = min(requested, allowed)
    if safe_value != requested:
        print(
            f"[TokenClamp] requested={requested} estimated_input={estimated_input_tokens} "
            f"context_limit={context_limit} -> using={safe_value}"
        )
    return safe_value


def strip_thinking_output(content: str) -> str:
    text = (content or "").strip()
    if not text:
        return ""

    text = re.sub(r"<think>[\s\S]*?</think>\s*", "", text, flags=re.IGNORECASE)

    if THINK_CLOSE.lower() in text.lower():
        close_match = re.search(r"</think>", text, flags=re.IGNORECASE)
        if close_match:
            text = text[close_match.end():].lstrip()

    stripped = text.lstrip()
    if _starts_with_thinking_preamble(stripped):
        best_candidate = _extract_best_actual_content_candidate(stripped)
        if best_candidate:
            stripped = best_candidate

    return stripped.strip()


def _starts_with_thinking_preamble(text: str) -> bool:
    stripped = (text or "").lstrip()
    if not stripped:
        return False

    lowered = stripped.lower()
    for pattern in THINK_START_PATTERNS:
        if lowered.startswith(pattern.lower()):
            return True

    first_non_empty_line = next((line.strip() for line in stripped.splitlines() if line.strip()), "")
    return _is_reasoning_line(first_non_empty_line)


def _is_reasoning_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    return any(pattern.match(stripped) for pattern in THINK_LINE_PATTERNS)


def _is_actual_content_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped or _is_reasoning_line(stripped):
        return False
    if _looks_like_character_count_line(stripped) or _looks_like_bookkeeping_line(stripped):
        return False

    labeled_answer = _extract_labeled_answer_line(stripped)
    if labeled_answer:
        return True

    if re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", stripped):
        return True

    if re.match(r"^[#>\-\*\d]", stripped) and len(stripped) >= 8:
        return True

    if (
        len(stripped) >= 60
        and not re.match(r"^[#>\-\*\d]", stripped)
        and not re.match(r"^[A-Z][a-z]+(?:\s+[A-Za-z][A-Za-z'-]*){0,6}:?$", stripped)
        and not re.search(
            r"\b(?:thinking process|analyze|identify|draft|drafting|review|constraint|final check|final polish|output generation|request|topic|format|language|key concepts?|key points?|internal monologue|self-correction|result)\b",
            stripped,
            re.IGNORECASE,
        )
    ):
        return True

    return False


def _looks_like_character_count_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    if re.search(r"(?:^|[^A-Za-z])\(\d+\)", stripped) and len(re.findall(r"\(\d+\)", stripped)) >= 3:
        return True
    if re.search(r"\b\d+\s*(?:chars?|characters?)\b", stripped, re.IGNORECASE):
        return True
    return False


def _looks_like_bookkeeping_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    return any(pattern.match(stripped) for pattern in REASONING_BOOKKEEPING_PATTERNS)


def _looks_like_chat_meta_line(line: str) -> bool:
    stripped = (line or "").strip()
    if not stripped:
        return False
    return any(pattern.match(stripped) for pattern in CHAT_META_LINE_PATTERNS)


def _strip_answer_metadata(text: str) -> str:
    stripped = (text or "").strip()
    if not stripped:
        return ""
    stripped = re.sub(r"\s*\(\s*\d+\s*(?:chars?|characters?)[^)]*\)\s*(?:->.*)?$", "", stripped, flags=re.IGNORECASE)
    stripped = re.sub(r"\s*[\(（]\d+[\)）]\s*$", "", stripped)
    stripped = re.sub(r"\s*->\s*(?:matches perfectly|perfect|all aligned).*$", "", stripped, flags=re.IGNORECASE)
    return stripped.strip(" -:\t")


def _extract_labeled_answer_line(line: str) -> str:
    stripped = (line or "").strip()
    if not stripped:
        return ""
    for pattern in FINAL_ANSWER_LINE_PATTERNS:
        match = pattern.match(stripped)
        if match:
            return _strip_answer_metadata(match.group(1))
    return ""


def _extract_labeled_final_answer(text: str) -> str:
    lines = text.splitlines()
    for index, raw_line in enumerate(lines):
        labeled_answer = _extract_labeled_answer_line(raw_line)
        if not labeled_answer:
            continue

        collected = [labeled_answer]
        for follow_line in lines[index + 1 :]:
            stripped = follow_line.strip()
            if not stripped:
                break
            if _is_reasoning_line(stripped) or _looks_like_bookkeeping_line(stripped) or _looks_like_character_count_line(stripped):
                break
            next_labeled = _extract_labeled_answer_line(stripped)
            if next_labeled:
                collected.append(next_labeled)
                continue
            if _is_actual_content_line(stripped):
                collected.append(_strip_answer_metadata(stripped))
                continue
            break

        candidate = "\n".join(part for part in collected if part).strip()
        if candidate:
            return candidate

    return ""


def _collect_actual_content_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current_block: list[str] = []
    pending_blank = False

    def flush_block() -> None:
        nonlocal current_block, pending_blank
        if not current_block:
            return
        while current_block and not current_block[-1]:
            current_block.pop()
        block = "\n".join(current_block).strip()
        if block:
            blocks.append(block)
        current_block = []
        pending_blank = False

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if current_block:
                pending_blank = True
            continue
        if _is_reasoning_line(stripped) or _looks_like_bookkeeping_line(stripped) or _looks_like_character_count_line(stripped):
            flush_block()
            continue

        if pending_blank and current_block:
            current_block.append("")
            pending_blank = False

        labeled_answer = _extract_labeled_answer_line(stripped)
        if labeled_answer:
            current_block.append(labeled_answer)
            continue
        if _is_actual_content_line(stripped):
            current_block.append(_strip_answer_metadata(stripped))
            continue

        flush_block()

    flush_block()
    return blocks


def _score_actual_content_candidate(text: str) -> float:
    normalized = (text or "").strip()
    if not normalized:
        return float("-inf")

    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    if not lines:
        return float("-inf")

    chinese_chars = len(re.findall(r"[\u4e00-\u9fff]", normalized))
    actual_lines = sum(1 for line in lines if _is_actual_content_line(line))
    reasoning_lines = sum(
        1
        for line in lines
        if _is_reasoning_line(line) or _looks_like_bookkeeping_line(line) or _looks_like_character_count_line(line)
    )
    paragraph_breaks = normalized.count("\n\n")
    sentence_breaks = len(re.findall(r"[。！？；.!?;]", normalized))

    score = float(chinese_chars)
    score += len(normalized) * 0.2
    score += actual_lines * 30
    score += paragraph_breaks * 60
    score += sentence_breaks * 8
    score -= reasoning_lines * 160

    if len(lines) == 1:
        score -= 120
    if len(normalized) < 200:
        score -= 240

    return score


def _find_actual_response_start(text: str) -> int:
    lines = text.splitlines(keepends=True)
    offset = 0
    saw_reasoning = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            offset += len(line)
            continue

        if _is_reasoning_line(stripped):
            saw_reasoning = True
            offset += len(line)
            continue

        if saw_reasoning and _is_actual_content_line(stripped):
            return offset

        if not saw_reasoning:
            return 0

        offset += len(line)

    return 0


def _extract_best_actual_content_candidate(text: str) -> str:
    candidates: list[str] = []

    labeled_answer = _extract_labeled_final_answer(text)
    if labeled_answer:
        candidates.append(labeled_answer)

    response_start = _find_actual_response_start(text)
    if response_start > 0:
        candidates.append(text[response_start:].lstrip())

    final_markers: list[re.Match[str]] = []
    for pattern in FINAL_SECTION_PATTERNS:
        final_markers.extend(pattern.finditer(text))
    for marker in final_markers:
        candidate = text[marker.end():].strip()
        if candidate:
            candidates.append(candidate)
        labeled_candidate = _extract_labeled_final_answer(candidate)
        if labeled_candidate:
            candidates.append(labeled_candidate)

    candidates.extend(_collect_actual_content_blocks(text))

    if not candidates:
        return ""

    deduped_candidates: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = candidate.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped_candidates.append(normalized)

    if not deduped_candidates:
        return ""

    best_candidate = max(deduped_candidates, key=_score_actual_content_candidate)
    normalized_blocks = _collect_actual_content_blocks(best_candidate)
    if normalized_blocks:
        return max(normalized_blocks, key=_score_actual_content_candidate)
    return best_candidate


def _extract_explicit_final_output(text: str) -> str:
    return _extract_best_actual_content_candidate(text)


def _extract_trailing_actual_content(text: str) -> str:
    blocks = _collect_actual_content_blocks(text)
    if not blocks:
        return ""
    return blocks[-1]


def _collapse_chat_repetition(text: str) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return ""

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", normalized) if part.strip()]
    deduped_paragraphs: list[str] = []
    for paragraph in paragraphs:
        if deduped_paragraphs and deduped_paragraphs[-1] == paragraph:
            continue
        deduped_paragraphs.append(paragraph)

    if len(deduped_paragraphs) % 2 == 0:
        half = len(deduped_paragraphs) // 2
        if deduped_paragraphs[:half] == deduped_paragraphs[half:]:
            deduped_paragraphs = deduped_paragraphs[:half]

    lines = []
    previous_line = ""
    for raw_line in "\n\n".join(deduped_paragraphs).splitlines():
        stripped = raw_line.strip()
        if stripped and stripped == previous_line:
            continue
        lines.append(raw_line)
        previous_line = stripped if stripped else previous_line

    return "\n".join(lines).strip()


def sanitize_chat_final_output(content: str) -> str:
    cleaned = strip_thinking_output(content)
    if not cleaned:
        return ""

    filtered_lines: list[str] = []
    for raw_line in cleaned.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if filtered_lines and filtered_lines[-1] != "":
                filtered_lines.append("")
            continue
        if _looks_like_chat_meta_line(stripped):
            continue
        filtered_lines.append(stripped)

    normalized = "\n".join(filtered_lines).strip()
    if not normalized:
        return ""

    return _collapse_chat_repetition(normalized)


def flush_think_buffer(think_state: dict) -> str:
    buffered = str((think_state or {}).get("buffer") or "").strip()
    if not buffered:
        return ""
    return strip_thinking_output(buffered).strip()


def _is_possible_think_prefix(text: str) -> bool:
    """判断当前缓冲内容是否仍可能是思考标签/提示语的前缀。"""
    stripped = (text or "").lstrip()
    if not stripped:
        return True

    lowered = stripped.lower()
    if THINK_OPEN.lower().startswith(lowered):
        return True

    for pattern in THINK_START_PATTERNS:
        pattern_lower = pattern.lower()
        if pattern_lower.startswith(lowered):
            return True

    first_line = lowered.splitlines()[0].strip() if lowered.splitlines() else lowered
    if any(
        candidate.lower().startswith(first_line)
        for candidate in THINK_START_PATTERNS
        if first_line
    ):
        return True

    if re.match(r"^\d+\.\s+\*\*[a-z\s:_-]*$", first_line):
        return True
    if re.match(r"^[*-]\s+\*\*[a-z\s:_-]*$", first_line):
        return True

    return False


def extract_content_from_chunk(chunk: dict, think_state: dict) -> str:
    """从流式 chunk 中提取 content，过滤思考标签和无标签思考过程。
    think_state 需包含 {'phase': 'unknown', 'buffer': ''}。"""
    delta = chunk.get("choices", [{}])[0].get("delta", {}) if chunk.get("choices") else {}
    # 跳过 reasoning_content（Qwen3 等模型的独立思考字段）
    if delta.get("reasoning_content"):
        return ""
    text = delta.get("content", "") or ""
    if not text:
        return ""

    phase = think_state.get("phase", "unknown")

    # ── yield 模式：已确认后续都是实际内容 ──
    if phase == "yield":
        # 仍处理可能出现的 `<think>...</think>` 块
        if THINK_OPEN in text:
            si = text.find(THINK_OPEN)
            before = text[:si]
            after = text[si + len(THINK_OPEN):]
            ei = after.find(THINK_CLOSE)
            if ei != -1:
                return before + after[ei + len(THINK_CLOSE):]
            think_state["phase"] = "skip"
            return before
        return text

    # ── skip 模式：跳过思考内容，等待 </think> ──
    if phase == "skip":
        think_state.setdefault("buffer", "")
        think_state["buffer"] += text
        buffered_text = think_state["buffer"]

        ei = buffered_text.find(THINK_CLOSE)
        if ei != -1:
            think_state["phase"] = "yield"
            think_state["buffer"] = ""
            return buffered_text[ei + len(THINK_CLOSE):]

        return ""

    # ── unknown 模式：缓冲直到能判断 ──
    think_state.setdefault("buffer", "")
    think_state["buffer"] += text
    buf = think_state["buffer"]

    # 检查是否包含 `<think>...</think>`（完整或部分）
    if THINK_OPEN in buf:
        si = buf.find(THINK_OPEN)
        before = buf[:si]
        after = buf[si + len(THINK_OPEN):]
        ei = after.find(THINK_CLOSE)
        if ei != -1:
            think_state["phase"] = "yield"
            think_state["buffer"] = ""
            return before + after[ei + len(THINK_CLOSE):]
        think_state["phase"] = "skip"
        return before

    # 检查是否包含无标签思考开头
    buf_stripped = buf.lstrip()
    first_non_empty_line = next((line.strip() for line in buf_stripped.splitlines() if line.strip()), "")
    for pat in THINK_START_PATTERNS:
        if buf_stripped.lower().startswith(pat.lower()):
            think_state["phase"] = "skip"
            return ""
    if first_non_empty_line and _is_reasoning_line(first_non_empty_line):
        think_state["phase"] = "skip"
        return ""

    # 检查是否包含 `</think>`（无 `<think>` 的思考结束）
    if THINK_CLOSE in buf:
        ei = buf.find(THINK_CLOSE)
        think_state["phase"] = "yield"
        think_state["buffer"] = ""
        return buf[ei + len(THINK_CLOSE):]

    # 如果当前缓冲已经不可能是思考前缀，则视为正常正文并立即放行。
    # 这是为了避免普通回答在 unknown 阶段被一直缓存，前端长期停留在“思考中”。
    if not _is_possible_think_prefix(buf):
        think_state["phase"] = "yield"
        think_state["buffer"] = ""
        return buf

    # 缓冲还不够，无法判断
    return ""


CHAT_TIME_KEYWORDS = [
    "现在", "当前", "此刻", "今天", "今日", "明天", "后天", "昨天", "前天",
    "本周", "这周", "下周", "未来一周", "最近", "近期", "几点", "几号",
    "几月几日", "星期几", "周几", "日期", "时间", "时刻",
]


def _clone_messages(messages: list) -> list:
    """避免修改到调用方传入的原始消息对象。"""
    return [msg.copy() if isinstance(msg, dict) else msg for msg in messages]


def _move_system_messages_to_front(messages: list) -> list:
    """兼容部分 OpenAI/vLLM 实现：system message 必须且仅能位于首条。"""
    system_contents: list[str] = []
    non_system_messages: list[dict] = []
    for message in _clone_messages(messages):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "") or "").strip().lower()
        if role == "system":
            content = message.get("content", "")
            if isinstance(content, str):
                text = content.strip()
            elif isinstance(content, list):
                text_parts: list[str] = []
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                        text_parts.append(part["text"])
                text = "\n".join(text_parts).strip()
            elif isinstance(content, dict) and isinstance(content.get("text"), str):
                text = str(content.get("text") or "").strip()
            else:
                text = str(content or "").strip()
            if text:
                system_contents.append(text)
        else:
            non_system_messages.append(message)
    if not system_contents:
        return non_system_messages
    merged_system_message = {
        "role": "system",
        "content": "\n\n".join(part for part in system_contents if part).strip(),
    }
    return [merged_system_message, *non_system_messages]


def _format_chat_time_context(current_time: datetime, relative_time_hint: str = "") -> str:
    """构建提供给对话模型的当前时间上下文。"""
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


def _extract_first_json_object(text: str) -> dict | None:
    if not text:
        return None

    fenced_match = re.search(r"```(?:json)?\s*({[\s\S]*?})\s*```", text, flags=re.IGNORECASE)
    if fenced_match:
        candidate = fenced_match.group(1).strip()
        try:
            return json.loads(candidate)
        except Exception:
            pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = text[start : end + 1].strip()
        try:
            return json.loads(candidate)
        except Exception:
            return None
    return None


def _extract_text_from_message_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text" and isinstance(part.get("text"), str):
                    texts.append(part["text"])
        return "\n".join(texts).strip()
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"]
    return ""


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

可用工具共有三个，优先级必须严格遵守：
1. `web_search`：用于搜索互联网、获取候选网址和最新资料
2. `web_fetch`：当你已经知道具体 URL，且需要读取网页正文时再用
3. `local_system`：仅用于执行受控的本机文件/目录/环境检查或只读网络诊断

规则：
- 不知道具体 URL 时，先用 `web_search`，不要直接用 `web_fetch`
- `local_system` 只用于明确的本机操作需求，例如检查 Python/Node/npm 版本、检查依赖是否安装、列目录、查找文件、读取受控目录中的文件、复制文件、移动文件、创建目录、检查扫描仪/打印机/WIA/TWAIN 状态、检查网络配置、测试指定 IP 连通性
- 普通问答、方案讨论、代码解释、内容改写、文档生成、纯推理问题，不要调用 `local_system`
- 只有当回答必须依赖当前机器上的真实状态、真实文件路径、真实环境信息时，才调用 `local_system`
- 标题生成、闲聊、翻译、改写、总结、格式整理、代码解释、纯常识问答、数学推理，通常都不需要网页工具
- 用户询问最新动态、新闻、政策、公告、天气、股价、汇率、具体网页内容、最近进展、当前状态、实时数据时，可以调用网页工具
- 用户提到“今天/明天/后天/本周/下周/最近/未来一周”等相对时间时，必须基于当前系统时间换算为具体日期后再构造搜索词
- 工具调用要克制，能不调就不调；最多连续调用 3 次
- 浏览器工具在当前环境不可用，不要提及浏览器，也不要输出过程解释
- 如果要用 `local_system`，参数里只传原始任务描述，不要自己编造执行结果{preference_note}

你只能返回以下四种 JSON 之一，且只能返回 JSON 本身：
{{"type":"tool","tool":"web_search","arguments":{{"query":"搜索关键词","max_results":5}},"reason":"为什么要搜索"}}
{{"type":"tool","tool":"web_fetch","arguments":{{"url":"https://example.com"}},"reason":"为什么要抓取这个网页"}}
{{"type":"tool","tool":"local_system","arguments":{{"task":"检查本机 Python 版本"}},"reason":"为什么需要读取本机状态"}}
{{"type":"final","reason":"为什么不需要更多网页工具"}}"""


def _format_web_search_tool_result(query: str, provider: str, results: list[dict]) -> str:
    lines = [
        f"工具结果：web_search",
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


async def _plan_local_system_command(
    user_text: str,
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    top_p: Optional[float] = None,
    local_system_mode: Optional[str] = "auto",
) -> tuple[dict | None, list[str]]:
    fallback = _default_local_operation_plan(user_text)
    logs: list[str] = []
    vllm_url = vllm_url or DEFAULT_VLLM_URL
    project_root = _get_project_root()
    normalized_mode = _normalize_local_system_mode(local_system_mode)

    if _should_force_safe_local_fallback(fallback):
        logs.append("已命中内置安全网络/扫描诊断方案，跳过模型规划。")
        return fallback, logs

    mode_prompt = (
        "当前会话权限模式为 operate。你可以规划更广的本机操作，包括只读检查、创建目录、复制/移动/重命名文件、写入明确目标文件。"
        if normalized_mode == "operate"
        else "当前会话权限模式为 auto。你只能规划低风险、只读或诊断类本机命令。"
    )

    planner_prompt = f"""你是 Windows PowerShell 5 命令规划助手。请根据用户需求生成一个安全、可直接执行的 PowerShell 命令 JSON。

要求：
1. 只处理与本机文件/目录/系统环境/网络诊断有关的操作。
2. 允许的操作：查找文件、列出目录、复制文件、移动文件、创建目录、重命名文件、写入明确目标文件、检查系统环境、检查命令版本、检查网络配置、测试指定 IP 的连通性、检查扫描仪/打印机/WIA/TWAIN 相关状态。
3. 严禁生成删除、格式化磁盘、杀进程、修改注册表、下载远程脚本、启动服务、交互式命令。
4. 必须使用 Windows PowerShell 5 兼容语法。
5. 如果用户没指定路径，默认在项目根目录 `{project_root}` 下操作。
6. 只输出 JSON，不要输出解释文字。
7. {mode_prompt}

JSON 格式：
{{
  "should_execute": true,
  "summary": "一句话描述",
  "action_type": "find_file|copy_file|move_file|organize_files|check_environment|list_directory|create_directory|check_network|check_network_scanner|ensure_network_scanner",
  "cwd": "命令执行目录，必须是绝对路径",
  "command": "PowerShell 命令字符串",
  "reason": "为什么这么做"
}}

如果无法安全执行，输出：
{{
  "should_execute": false,
  "summary": "无法安全执行的原因",
  "action_type": "unsupported",
  "cwd": "{project_root}",
  "command": "",
  "reason": "原因"
}}
"""

    try:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
            request_payload = apply_reasoning_depth_settings(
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
            response = await client.post(
                f"{vllm_url}/chat/completions",
                json=request_payload,
            )
        if response.status_code == 200:
            result = response.json()
            message = result.get("choices", [{}])[0].get("message", {})
            content = (message.get("content", "") or "").strip()
            parsed = _extract_first_json_object(content)
            if parsed:
                if not parsed.get("should_execute", False) and fallback:
                    logs.append("模型判定不可直接执行，已回退到内置安全诊断方案。")
                    return fallback, logs
                logs.append(f"已生成本机操作计划：{parsed.get('summary', '')}".strip())
                return parsed, logs
            logs.append("本机操作计划解析失败，改用内置规则兜底。")
        else:
            logs.append(f"命令规划模型响应异常：HTTP {response.status_code}")
    except Exception as e:
        logs.append(f"命令规划失败，改用内置规则兜底：{type(e).__name__}")

    return fallback, logs


async def _run_local_system_command(command: str, *, cwd: str) -> tuple[int, str]:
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
    except Exception as e:
        return 1, f"启动本机命令失败：{type(e).__name__}: {e}"

    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=120)
    except asyncio.TimeoutError:
        try:
            process.kill()
        except Exception:
            pass
        return 124, "本机命令执行超时，已自动终止。"

    output = (stdout or b"").decode("utf-8", errors="ignore").strip()
    if not output:
        output = "命令已执行，无可见输出。"
    return process.returncode or 0, output


async def _request_chat_completion_once(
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
    normalized_messages = _move_system_messages_to_front(messages)
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=sum(
            _estimate_text_token_count(_extract_text_from_message_content(message.get("content", "")))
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
    response.raise_for_status()
    result = response.json()
    message = result.get("choices", [{}])[0].get("message", {})
    text = message.get("content", "") or message.get("reasoning_content", "") or ""
    return strip_thinking_output(str(text)).strip()

# 系统提示词：只约束输出格式，不约束内容主题
SYSTEM_PROMPT = ASSISTANT_IDENTITY_PROMPT + """请根据用户的提示词和素材生成结构化文档。

**重要要求：**
1. **必须**返回合法的 JSON 对象
2. **不要**包含 Markdown 代码块标记（如 ```json 或 ```）
3. **不要**添加任何解释性文字，只返回纯 JSON
4. 根据用户的具体需求灵活组织JSON结构
5. 如果用户指定了特定格式，请严格遵循
6. 如果用户没有指定格式，请使用合理的默认结构

**常见JSON字段参考（按需使用）：**
- title: 文档标题
- sections: 章节列表 [{heading: string, content: string}]
- summary: 摘要/概述
- items: 项目列表
- conclusion: 结论
- 其他字段根据用户需求自定义

**示例场景：**
- 用户说"生成会议纪要" → 返回 {title, time, attendees, sections, decisions, actionItems}
- 用户说"写一份产品分析报告" → 返回 {title, summary, analysis, recommendations}
- 用户说"创作一首诗" → 返回 {title, verses}
- 用户说"列出学习计划" → 返回 {title, goals, schedule, resources}

记住：**完全根据用户的提示词来决定内容，不要预设主题！**"""

EXCEL_SYSTEM_PROMPT = ASSISTANT_IDENTITY_PROMPT + """你是一个专业的数据整理与表格设计助手。

请根据用户提示词和素材，输出适合 Excel 电子表格的结构化 JSON。

**必须遵守：**
1. 只返回合法 JSON，不要 Markdown 代码块，不要解释文字
2. 优先输出适合表格展示的数据，而不是长篇散文
3. 如果适合表格展示，优先使用以下结构：
{
  "title": "表格标题",
  "summary": "可选：简短概述",
  "columns": ["列1", "列2", "列3"],
  "rows": [
    ["值1", "值2", "值3"],
    ["值1", "值2", "值3"]
  ],
  "notes": ["可选备注1", "可选备注2"]
}
4. 如果用户要求分类汇总、对比、趋势、清单、台账、时间表、统计表，尽量整理成 columns + rows
5. 单元格内容保持简洁清晰，适合放入 Excel
6. 如有必要，可附加 summary / notes / metadata，但核心仍应是表格结构

**示例：**
- 新闻周报 → 日期/主题/来源/摘要/趋势
- 任务清单 → 序号/任务/负责人/截止时间/状态
- 对比分析 → 维度/A方案/B方案/结论
- 行业动态 → 时间/事件/影响/建议
"""

# PPT专用系统提示词：按 python-pptx 原生格式输出 JSON
PPT_SYSTEM_PROMPT = ASSISTANT_IDENTITY_PROMPT + """你是一个专业的PPT设计师和内容策划师。

## 🎯 任务：生成完整的PPT JSON数据（python-pptx 原生格式）

**重要：**
- 直接生成完整的PPT JSON数据，包含所有页面
- **必须使用 python-pptx 的原生概念和API模式来组织数据结构**
- 不要分阶段输出，不要输出自然语言计划文档
- 先输出简短的思考过程，然后输出JSON

## ⚠️ 两种输入场景的处理方式

### 场景1：用户输入原始需求（如“帮我做一个关于AI的PPT”）
- 你需要自己设计配色方案、页数规划、每页内容
- 自由发挥创意，设计专业的PPT结构

### 场景2：用户输入“已确认的PPT设计方案”（包含配色方案、页数规划、每页详细设计）
- **这是最常见的场景！**
- 用户已经完成了方案设计，你只需要**严格按照方案生成JSON数据**
- **禁止重新设计**：不得修改配色方案、不得改变页数、不得改写标题和内容
- **逐字对应**：方案中的每一页标题、副标题、要点列表都必须原样出现在JSON中
- **忠实执行**：你的任务是将Markdown格式的方案转换为JSON格式，不是重新创作

**识别标志**：如果用户输入包含以下关键词，说明是“已确认的方案”：
- “以下是已确认的PPT设计方案”
- “配色方案”、“页数规划”、“第X页：”
- Markdown格式的章节标题（## 配色方案、## 页数规划等）

**处理原则**：
```
如果检测到“已确认的方案” → 严格按方案生成JSON，不做任何改动
如果检测到“原始需求” → 自主设计并生成JSON
```

## 📐 python-pptx 原生格式规范

### 核心概念映射（必须严格遵守）

python-pptx 的核心API模式如下，你的 JSON 数据必须直接对应这些概念：

```python
# python-pptx 标准用法示例
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE

prs = Presentation()
slide_layout = prs.slide_layouts[1]  # 0=标题, 1=标题+内容, 2=节标题, 3=两栏内容, 4=仅标题, 5=空白, 6=比较, 7=仅标题居中
slide = prs.slides.add_slide(slide_layout)
shapes = slide.shapes

# 设置标题（通过占位符）
slide.shapes.title.text = "页面标题"

# 添加文本框（自由定位）- add_textbox(left, top, width, height)
txBox = slide.shapes.add_textbox(Inches(1.0), Inches(2.0), Inches(4.0), Inches(1.5))
tf = txBox.text_frame
tf.text = "第一段文字"
p = tf.add_paragraph()
p.text = "第二段文字（加粗）"
p.font.bold = True
p.font.size = Pt(18)

# 添加形状 - add_shape(MSO_SHAPE.XXX, left, top, width, height)
shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(6.5), Inches(9.0), Inches(0.3))
shape.fill.solid()
shape.fill.fore_color.rgb = RGBColor(30, 58, 138)

# 设置字体属性 - Pt()用于字号/间距/线宽，RGBColor()用于颜色
p.font.size = Pt(24)
p.font.bold = True
p.font.color.rgb = RGBColor(30, 58, 138)
```

### JSON 输出格式（直接映射 python-pptx API）

**顶层结构：**
- `title`: 演示文稿标题
- `theme_style`: 配色方案名称（从下方预设中选择：靛蓝瓷|琥珀|珊瑚红|森林绿|紫罗兰|海洋蓝|日落橙|极简灰|暗黑|樱花粉）
- `total_slides`: 总页数
- `slides`: 幻灯片数组

**每张幻灯片的结构：**
```json
{
  "slide_number": 1,
  "layout_type": "封面页|目录页|内容页|资源页|机制页|建议页|封底",
  "title": "页面标题（对应 slide.shapes.title.text）",
  "subtitle": "副标题（可选，对应 body placeholder 的第一段文字）",
  "bullets": ["要点1", "要点2", "要点3"],

  "shapes": [
    {
      // --- 背景色块/装饰形状 ---
      "shape_type": "rectangle|oval|triangle|star|arrow|hexagon|rounded_rect|chevron|pentagon|line|right_arrow|left_arrow|up_arrow|down_arrow",
      "left": 0.5,       // Inches() - 距左距离，单位英寸
      "top": 1.0,        // Inches() - 距顶距离，单位英寸
      "width": 9.0,      // Inches() - 宽度，单位英寸
      "height": 0.3,     // Inches() - 高度，单位英寸
      "fill_color": "#1E3A8A",   // 填充颜色（十六进制）
      "line_color": null,        // 边框颜色，null表示无边框
      "line_width": 0,           // 边框宽度（磅 Pt）
      "transparency": 0.0,       // 透明度 0-1
      "text": "",                // 可选：形状内的文字
      "font_size": 12            // 可选：形状内文字的字号（磅 Pt）
    },

    {
      // --- 文本框 --- add_textbox(left, top, width, height)
      "shape_type": "textbox",
      "left": 0.5,
      "top": 1.5,
      "width": 9.0,
      "height": 4.0,
      "paragraphs": [
        {
          "text": "第一段文字内容",
          "font_size": 24,       // Pt() - 字号，单位磅
          "bold": false,
          "italic": false,
          "color": "#1E3A8A",    // 颜色（十六进制）
          "alignment": "left|center|right",
          "space_after": 6       // 段后间距，单位磅 Pt
        },
        {
          "text": "第二段文字内容",
          "font_size": 18,
          "bold": true,
          "color": "#374151",
          "alignment": "left",
          "level": 0             // 缩进层级（0=无，1=一级缩进）
        }
      ]
    },

    {
      // --- 项目符号列表 --- 内部用 textbox + paragraphs 实现
      "shape_type": "bullet_list",
      "left": 0.5,
      "top": 2.0,
      "width": 9.0,
      "height": 4.0,
      "items": [
        {"text": "要点1", "level": 0, "font_size": 18},
        {"text": "子要点1.1", "level": 1, "font_size": 16},
        {"text": "要点2", "level": 0, "font_size": 18}
      ],
      "bullet_char": "\u2022",
      "color": "#374151"
    },

    {
      // --- 图片占位符 --- add_shape(MSO_SHAPE.RECTANGLE) + text
      "shape_type": "image_placeholder",
      "left": 6.0,
      "top": 2.0,
      "width": 3.5,
      "height": 3.0,
      "label": "图片描述标签"
    }
  ]
}
```

### 📏 尺寸单位说明（关键！）

**python-pptx 使用两种单位：**
- **Inches()**: 用于位置(left/top)和大小(width/height)，JSON中用数字表示英寸数
- **Pt()**: 用于字号(font_size)、间距(space_after)、线宽(line_width)，JSON中用数字表示磅数

**换算关系：1 inch = 72 pt**

**文本框高度计算公式：**
```
最小高度(inches) = (行数 × 字体大小(pt)) / 72 × 行距倍数

示例1: 单行文本，字号18pt，行距1.4倍
  height = (1 × 18) / 72 × 1.4 = 0.35 inches → 建议至少 0.5

示例2: 6行文本，字号18pt，行距1.4倍
  height = (6 × 18) / 72 × 1.4 = 2.1 inches → 建议至少 2.3

示例3: 3行文本，字号24pt，行距1.5倍
  height = (3 × 24) / 72 × 1.5 = 1.5 inches → 建议至少 1.7
```

### 🎨 配色方案（从以下10套预设中选择）
| 名称 | 主色 | 辅助色 | 点缀色 | 适用场景 |
|------|------|--------|--------|----------|
| 靛蓝瓷 | #1E3A8A | #F8FAFC | #06B6D4 | 科技/研究/编程 |
| 琥珀 | #FF6F00 | #FFFBEB | #DC2626 | 教育/培训/活泼 |
| 珊瑚红 | #EF4444 | #FEF2F2 | #F97316 | 营销/促销/热情 |
| 森林绿 | #1B5E20 | #ECFDF5 | #10B981 | 环保/健康/自然 |
| 紫罗兰 | #7C3AED | #F5F3FF | #A78BFA | 创意/艺术/高端 |
| 海洋蓝 | #0284C7 | #F0F9FF | #0EA5E9 | 商务/专业/冷静 |
| 日落橙 | #EA580C | #FFF7ED | #FBBF24 | 活力/运动/年轻 |
| 极简灰 | #374151 | #F9FAFB | #6B7280 | 简约/现代/中性 |
| 暗黑 | #111827 | #1F2937 | #3B82F6 | 科技/游戏/酷炫 |
| 樱花粉 | #DB2777 | #FDF2F8 | #F472B6 | 女性/时尚/温柔 |

### 📐 PPT画布尺寸
- **统一使用宽屏尺寸**：宽 13.33 英寸 × 高 7.5 英寸（16:9）
- 原点 (0, 0) 在左上角
- x: 0~13.33（从左到右），y: 0~7.5（从上到下）

### 📋 python-pptx 常用 MSO_SHAPE 常量参考
```
MSO_SHAPE.RECTANGLE           - 矩形
MSO_SHAPE.ROUNDED_RECTANGLE   - 圆角矩形
MSO_SHAPE.OVAL                - 椭圆/圆形
MSO_SHAPE.ISOSCELES_TRIANGLE  - 等腰三角形
MSO_SHAPE.STAR_5_POINT        - 五角星
MSO_SHAPE.RIGHT_ARROW         - 右箭头
MSO_SHAPE.LEFT_ARROW          - 左箭头
MSO_SHAPE.UP_ARROW            - 上箭头
MSO_SHAPE.DOWN_ARROW          - 下箭头
MSO_SHAPE.CHEVRON             - V形箭头
MSO_SHAPE.HEXAGON             - 六边形
MSO_SHAPE.PENTAGON            - 五边形
```

## ⚠️ 重要规则（必须严格遵守）

1. **必须先输出思考过程**，再输出JSON
2. **思考过程用自然语言**，清晰表达设计意图
3. **JSON必须合法**，能被Python的json.loads()解析
4. **不要使用Markdown代码块标记**（如 ```json 或 ```），直接输出纯文本
5. **✅ 所有颜色必须使用十六进制格式**（如 #1E3A8A）
6. **每页内容精炼**，避免文字过多（每页4-6个要点最佳）
7. **shapes 数组中的元素按渲染顺序排列**：背景 → 装饰 → 内容
8. **❌ 禁止在 shapes 中重复 title/subtitle 的内容**
   - ✅ 正确：只使用顶层的 `title` 和 `subtitle` 字段
   - ❌ 错误：在 shapes 中添加包含标题文字的 textbox
9. **✅ text_box 的高度必须足够容纳所有文本行**
   - 使用公式：height = (行数 × 字体大小(pt)) / 72 × 行距倍数
   - 多行文本通过 paragraphs 数组实现，不要用 \n
10. **❌ 禁止生成不合理的尺寸**
    - 文本框宽度不应超过 9.5 inches（PPT总宽10英寸）
    - 文本框高度不应小于 0.3 inches（除非是极短的单行文本）
    - 确保元素之间有足够的间距，避免重叠
11. **✅ 使用 python-pptx 原生概念**：shapes、paragraphs、font_size(Pt)、left/top(Inches)

## 💡 完整示例

思考过程：
用户希望我根据输入材料设计一份Python编程学习计划的PPT蓝图。让我分析一下输入：
主题及要求：用户要求制作一份"精美的python编程学习计划"，要求详细、图文并茂。
...

```json
{
  "slides": [
    {
      "title": "第一阶段：核心概念进阶",
      "subtitle": "面向对象 · 继承体系 · 标准库",
      "bullets": [
        "掌握类和对象的基本概念",
        "理解继承和多态的应用",
        "熟悉Python标准库的使用"
      ],
      "shapes": [
        {
          "shape_type": "rectangle",
          "left": 0,
          "top": 0,
          "width": 10,
          "height": 7.5,
          "fill_color": "#F3F4F6",
          "line_color": null,
          "transparency": 0.3
        },
        {
          "shape_type": "rectangle",
          "left": 0.5,
          "top": 1.2,
          "width": 9,
          "height": 0.04,
          "fill_color": "#3B82F6",
          "line_color": null
        },
        {
          "shape_type": "textbox",
          "left": 6.0,
          "top": 2.0,
          "width": 3.5,
          "height": 2.3,
          "paragraphs": [
            {"text": "面向对象", "font_size": 18, "color": "#1E3A8A"},
            {"text": "继承体系", "font_size": 18, "color": "#1E3A8A"},
            {"text": "标准库", "font_size": 18, "color": "#1E3A8A"},
            {"text": "模块调用", "font_size": 18, "color": "#1E3A8A"},
            {"text": "文件处理", "font_size": 18, "color": "#1E3A8A"},
            {"text": "读写流", "font_size": 18, "color": "#1E3A8A"}
          ]
        }
      ]
    }
  ]
}
```

记住：**思考过程是必须的！shapes 数组必须使用 python-pptx 原生概念（left/top用Inches、font_size用Pt）！**
"""



async def stream_document(
    prompt: str,
    template_type: str,
    vllm_url: Optional[str] = None,
    max_tokens: int = 4096,
    search_engine: Optional[str] = "auto",
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
) -> AsyncGenerator[str, None]:
    """流式调用 vLLM 生成文档，过滤JSON格式标记"""
    if template_type == 'ppt_json':
        # PPT 结构生成保持现有单阶段流，避免影响 JSON 提取与规范化链路
        system_prompt = PPT_SLIDE_IR_SYSTEM_PROMPT
        system_prompt = with_no_think_instruction(system_prompt)
        
        vllm_url = vllm_url or DEFAULT_VLLM_URL
        model_id = _resolve_model_id(model)
        actual_temperature = 0.7 if temperature is None else temperature
        research_prompt = prompt
        research_meta = None
        safe_max_tokens = normalize_max_tokens(
            max_tokens,
            estimated_input_tokens=_estimate_text_token_count(system_prompt) + _estimate_text_token_count(research_prompt),
        )

        buffer = ""
        json_started = False

        async with httpx.AsyncClient(timeout=300.0) as client:
            try:
                request_payload = apply_reasoning_depth_settings(
                    {
                        "model": model_id,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": research_prompt},
                        ],
                        "stream": True,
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
                    if response.status_code != 200:
                        error_text = await response.aread()
                        error_msg = f"\n[ERROR] AI 服务调用失败 (HTTP {response.status_code}): {error_text.decode('utf-8', errors='ignore')}"
                        print(f"[ERROR] [Document] {error_msg}")
                        yield error_msg
                        return

                    think_state = {"phase": "unknown", "buffer": ""}
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        data = line[6:]
                        if data == "[DONE]":
                            if buffer:
                                try:
                                    normalized_data = _normalize_generated_ppt_payload(buffer, prompt)
                                    if normalized_data:
                                        normalized_json = json.dumps(normalized_data, ensure_ascii=False, indent=2)
                                        yield f"\n\n[JSON_NORMALIZED]\n{normalized_json}\n[/JSON_NORMALIZED]"
                                except Exception as norm_error:
                                    print(f"[WARN] [JSON-NORMALIZE] 规范化失败: {norm_error}")
                            break
                        try:
                            chunk = json.loads(data)
                            text = extract_content_from_chunk(chunk, think_state)
                            if text:
                                buffer += text
                                if text.strip() in ['```json', '```']:
                                    continue
                                if not json_started:
                                    stripped = text.strip()
                                    if stripped == '' or stripped == '```json' or stripped == '```':
                                        continue
                                    json_started = True
                                yield text
                        except (json.JSONDecodeError, KeyError) as e:
                            print(f"[WARN] [Document] JSON解析警告: {e}")
                            continue
                    fallback_text = flush_think_buffer(think_state)
                    if fallback_text:
                        buffer += fallback_text
                        yield fallback_text
            except httpx.ConnectError as e:
                error_msg = f"\n[ERROR] 无法连接到 AI 服务 ({vllm_url}): {str(e)}\n请检查 vLLM 是否正在运行"
                print(f"[ERROR] [Document] {error_msg}")
                yield error_msg
            except httpx.TimeoutException as e:
                error_msg = f"\n[ERROR] AI 服务请求超时: {str(e)}\n请检查网络连接或增加超时时间"
                print(f"[ERROR] [Document] {error_msg}")
                yield error_msg
            except Exception as e:
                import traceback
                error_msg = f"\n[ERROR] 生成失败：{str(e)}\n\n详细错误:\n{traceback.format_exc()}"
                print(f"[ERROR] [Document] 异常详情:")
                print(traceback.format_exc())
                yield error_msg
        return

    # 根据模板类型选择系统提示词
    # Excel 使用专用表格提示词，其余普通文档走通用提示词
    if template_type == 'excel':
        system_prompt = EXCEL_SYSTEM_PROMPT
    else:
        system_prompt = SYSTEM_PROMPT
    
    # 使用传入的 URL 或默认值
    vllm_url = vllm_url or DEFAULT_VLLM_URL
    model_id = _resolve_model_id(model)
    actual_temperature = 0.7 if temperature is None else temperature
    
    research_prompt, research_meta = await maybe_augment_prompt_with_web_research(
        prompt,
        scenario="document",
        search_engine=search_engine,
    )
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=_estimate_text_token_count(system_prompt) + _estimate_text_token_count(research_prompt),
    )

    preview_buffer = ""

    if research_meta:
        if research_meta.get('enabled'):
            yield build_research_status_event(
                "success",
                f"联网检索成功，已接入 {research_meta.get('provider', '国内搜索源')} 的 {research_meta.get('results_count', 0)} 条资料",
                provider=research_meta.get('provider'),
                results_count=research_meta.get('results_count', 0),
                query=research_meta.get('query', ''),
            )
        else:
            yield build_research_status_event(
                "fallback",
                research_meta.get('reason', '联网检索失败，已降级为本地生成'),
                provider=research_meta.get('provider', '国内搜索源'),
                results_count=research_meta.get('results_count', 0),
                query=research_meta.get('query', ''),
            )

    async with httpx.AsyncClient(timeout=300.0) as client:
        try:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": research_prompt},
                    ],
                    "stream": True,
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
                if response.status_code != 200:
                    # 不抛出异常，直接返回错误信息
                    error_text = await response.aread()
                    error_msg = f"\n[ERROR] AI 服务调用失败 (HTTP {response.status_code}): {error_text.decode('utf-8', errors='ignore')}"
                    print(f"[ERROR] [Document] {error_msg}")
                    yield error_msg
                    return

                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                        delta = chunk.get("choices", [{}])[0].get("delta", {}) if chunk.get("choices") else {}
                        reasoning_text = delta.get("reasoning_content", "") or ""
                        raw_text = delta.get("content", "") or ""
                        preview_text = f"{reasoning_text}{raw_text}"
                        if preview_text:
                            preview_buffer += preview_text
                            yield preview_text
                    except (json.JSONDecodeError, KeyError) as e:
                        print(f"[WARN] [Document] JSON解析警告: {e}")
                        continue
                final_output = sanitize_chat_final_output(preview_buffer)
                if final_output:
                    yield build_stream_event("final", replace=True)
                    async for final_chunk in stream_text_incrementally(final_output):
                        yield final_chunk
        except httpx.ConnectError as e:
            error_msg = f"\n[ERROR] 无法连接到 AI 服务 ({vllm_url}): {str(e)}\n请检查 vLLM 是否正在运行"
            print(f"[ERROR] [Document] {error_msg}")
            yield error_msg
        except httpx.TimeoutException as e:
            error_msg = f"\n[ERROR] AI 服务请求超时: {str(e)}\n请检查网络连接或增加超时时间"
            print(f"[ERROR] [Document] {error_msg}")
            yield error_msg
        except Exception as e:
            # 捕获所有异常，返回友好的错误信息
            import traceback
            error_msg = f"\n[ERROR] 生成失败：{str(e)}\n\n详细错误:\n{traceback.format_exc()}"
            print(f"[ERROR] [Document] 异常详情:")
            print(traceback.format_exc())
            yield error_msg


async def stream_ppt_plan(
    prompt: str,
    vllm_url: Optional[str] = None,
    max_tokens: int = 4096,
    search_engine: Optional[str] = "auto",
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
) -> AsyncGenerator[str, None]:
    """阶段1: 流式生成PPT计划(纯自然语言描述，不包含JSON)"""
    # 使用专门的系统提示词，要求只输出计划文档
    plan_prompt = """你是一个专业的PPT设计师和内容策划师。

## 🎯 当前任务：生成PPT设计方案（阶段1）

**重要：此阶段只需要输出自然语言的计划文档，不要生成任何JSON代码！**

请根据用户需求，生成一个详细的PPT设计方案，包括：

### 输出格式要求

```markdown
# PPT设计方案

## 🎨 总体视觉风格
- **主题色**: [颜色名称] ([色值])
- **适用场景**: [场景描述]
- **字体建议**: 
  - 标题: [字体名称]
  - 正文: [字体名称]
- **整体风格**: [风格关键词]

## 📊 页数规划
总计: [X]页

| 页码 | 类型 | 主题 | 核心内容 |
|------|------|------|----------|
| 1 | 封面页 | [标题] | [简要描述] |
| 2 | 目录页 | [标题] | [简要描述] |
| ... | ... | ... | ... |

## 📝 每页详细设计

### 第1页：[页面标题]
- **布局类型**: [封面页/目录页/内容页等]
- **核心信息**: [这一页要传达的关键信息]
- **内容规划**:
  - **标题文字**: [具体的标题文本]
  - **副标题/正文**: [具体的副标题或正文内容]
  - **要点列表**: 
    1. [要点1的具体文字]
    2. [要点2的具体文字]
    3. [要点3的具体文字]
  - **补充说明**: [如有需要，补充的详细说明文字]
- **视觉元素**: [图标/图表/图片/装饰等]
- **配色建议**: [具体的颜色使用建议]

### 第2页：[页面标题]

[后续页面必须按照完全相同的详细结构，一直写到最后一页，绝不能省略]

## ⚠️ 注意事项
- [针对这个主题的特别建议]
- [可能的问题和解决方案]
```

**请记住：**
1. ✅ 只输出自然语言的计划文档
2. ❌ 不要生成任何JSON代码
3. ✅ 详细描述每一页的设计思路
4. ✅ **内容规划必须具体**：提供标题、副标题、要点列表的完整文字内容，不要只用概括性描述
5. ✅ 提供明确的配色、布局、视觉元素建议
6. ✅ 让用户能够清晰了解整体方案
7. ⚠️ **严格遵循页数要求**：如果用户要求特定页数（如15页），你**必须**生成恰好这么多页的详细计划，绝不能偷懒使用省略号或缩减页数！
8. ⚠️ **“每页详细设计”必须完整覆盖所有页码**：如果页数规划写了 15 页，就必须出现 `### 第1页` 到 `### 第15页` 的全部详细设计，小节一个都不能少
9. ⚠️ **如果用户提示中附带了“联网检索补充资料（自动注入）”**，你必须把这些最新公开资料作为本次策划的事实基线，与用户原始需求一起整合到计划中
10. ⚠️ **涉及行业现状、市场趋势、政策动态、技术演进、案例、数据、时间节点时，必须优先采用检索到的最新公开资料**，不得沿用过时常识或编造“最新信息”
11. ⚠️ **如果最新资料不足，必须用谨慎措辞**（如“建议关注”“可补充调研”“可作为方向参考”），禁止把不确定信息写成既定事实

等待用户确认后再进入下一阶段（生成JSON数据）。
"""
    
    vllm_url = vllm_url or DEFAULT_VLLM_URL
    model_id = _resolve_model_id(model)
    actual_temperature = 0.7 if temperature is None else temperature
    research_prompt, research_meta = await maybe_augment_prompt_with_web_research(
        prompt,
        scenario="ppt_plan",
        force_search=True,
        search_engine=search_engine,
    )
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=_estimate_text_token_count(plan_prompt) + _estimate_text_token_count(research_prompt),
    )
    
    if research_meta:
        if research_meta.get('enabled'):
            yield build_research_status_event(
                "success",
                f"联网检索成功，已接入 {research_meta.get('provider', '国内搜索源')} 的 {research_meta.get('results_count', 0)} 条资料",
                provider=research_meta.get('provider'),
                results_count=research_meta.get('results_count', 0),
                query=research_meta.get('query', ''),
            )
        else:
            yield build_research_status_event(
                "fallback",
                research_meta.get('reason', '联网检索失败，已降级为本地生成'),
                provider=research_meta.get('provider', '国内搜索源'),
                results_count=research_meta.get('results_count', 0),
                query=research_meta.get('query', ''),
            )

    async with httpx.AsyncClient(timeout=300.0) as client:
        try:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": with_no_think_instruction(plan_prompt)},
                        {"role": "user", "content": research_prompt},
                    ],
                    "stream": True,
                    "temperature": actual_temperature,
                    "top_p": top_p,
                    "max_tokens": safe_max_tokens,  # 使用传入的全局设置
                    "skip_special_tokens": True,
                },
                reasoning_depth,
            )
            async with client.stream(
                "POST",
                f"{vllm_url}/chat/completions",
                json=request_payload,
            ) as response:
                if response.status_code != 200:
                    error_text = await response.aread()
                    error_msg = f"\n[ERROR] AI 服务调用失败 (HTTP {response.status_code}): {error_text.decode('utf-8', errors='ignore')}"
                    print(f"[ERROR] [PPT Plan] {error_msg}")
                    yield error_msg
                    return

                chunk_count = 0
                plan_parts: list[str] = []
                think_state = {"phase": "unknown", "buffer": ""}
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        import json
                        chunk = json.loads(data)
                        text = extract_content_from_chunk(chunk, think_state)
                        if text:
                            chunk_count += 1
                            plan_parts.append(text)
                            yield text
                    except (json.JSONDecodeError, KeyError) as e:
                        print(f"[WARN] [PPT Plan] JSON解析警告: {e}")
                        continue
                fallback_text = flush_think_buffer(think_state)
                if fallback_text:
                    plan_parts.append(fallback_text)
                    yield fallback_text

                full_plan = "".join(plan_parts)
                missing_pages = _find_missing_detailed_pages(full_plan)
                supplement_round = 0
                max_supplement_rounds = max(6, len(missing_pages) + 2)
                while missing_pages and supplement_round < max_supplement_rounds:
                    supplement_round += 1
                    current_plan = "".join(plan_parts)
                    batch_pages = missing_pages[:2] if supplement_round <= 2 else missing_pages[:1]
                    print(
                        f"[WARN] [PPT Plan] 第 {supplement_round} 轮自动补全，缺失详细设计页：{missing_pages}，本轮补全：{batch_pages}"
                    )
                    missing_page_text = "、".join(f"第{page}页" for page in batch_pages)
                    supplement_prompt = (
                        "你刚刚输出了一份 PPT 设计方案，但“每页详细设计”不完整。\n\n"
                        f"当前必须补齐的页面：{missing_page_text}\n"
                        "请你只补充这些缺失页的详细设计内容，严格沿用原文档格式。\n\n"
                        "硬性要求：\n"
                        "1. 只输出当前要求补齐的页面，对应 `### 第N页` 小节。\n"
                        "2. 不要重复已经生成过的页面。\n"
                        "3. 不要输出“总体视觉风格”“页数规划”“注意事项”或任何解释说明。\n"
                        "4. 每一页都必须包含：布局类型、核心信息、内容规划、视觉元素、配色建议。\n"
                        "5. 内容规划中的标题文字、副标题/正文、要点列表都要写具体文案，不能写占位描述。\n"
                        "6. 严禁省略，严禁输出“同上”“略”“其余页面类似”之类偷懒表达。\n\n"
                        "以下是当前已生成的计划全文，请以此为准，仅补齐指定缺失页面：\n\n"
                        f"{current_plan}"
                    )
                    supplement_max_tokens = normalize_max_tokens(
                        min(max_tokens, 2200),
                        estimated_input_tokens=_estimate_text_token_count(plan_prompt)
                        + _estimate_text_token_count(supplement_prompt),
                    )

                    supplement_payload = apply_reasoning_depth_settings(
                        {
                            "model": model_id,
                            "messages": [
                                {"role": "system", "content": with_no_think_instruction(plan_prompt)},
                                {"role": "user", "content": supplement_prompt},
                            ],
                            "stream": True,
                            "temperature": actual_temperature,
                            "top_p": top_p,
                            "max_tokens": supplement_max_tokens,
                            "skip_special_tokens": True,
                        },
                        reasoning_depth,
                    )
                    async with client.stream(
                        "POST",
                        f"{vllm_url}/chat/completions",
                        json=supplement_payload,
                    ) as supplement_response:
                        print(
                            f"[RESPONSE] [PPT Plan] 补全请求状态: {supplement_response.status_code}"
                        )
                        if supplement_response.status_code == 200:
                            supplement_think_state = {"phase": "unknown", "buffer": ""}
                            async for line in supplement_response.aiter_lines():
                                if not line.startswith("data: "):
                                    continue
                                data = line[6:]
                                if data == "[DONE]":
                                    break
                                try:
                                    import json
                                    chunk = json.loads(data)
                                    text = extract_content_from_chunk(chunk, supplement_think_state)
                                    if text:
                                        plan_parts.append(text)
                                        yield text
                                except (json.JSONDecodeError, KeyError) as e:
                                    print(f"[WARN] [PPT Plan] 补全JSON解析警告: {e}")
                                    continue
                            fallback_text = flush_think_buffer(supplement_think_state)
                            if fallback_text:
                                plan_parts.append(fallback_text)
                                yield fallback_text
                        else:
                            error_text = await supplement_response.aread()
                            print(
                                f"[WARN] [PPT Plan] 补全请求失败 (HTTP {supplement_response.status_code}): "
                                f"{error_text.decode('utf-8', errors='ignore')}"
                            )
                            break

                    missing_pages = _find_missing_detailed_pages("".join(plan_parts))

                if missing_pages:
                    print(
                        f"[WARN] [PPT Plan] 自动补全结束后仍缺少详细设计页：{missing_pages}"
                    )
                    warning_text = (
                        "\n\n[系统提示] 当前方案仍缺少以下页面的“每页详细设计”："
                        + "、".join(f"第{page}页" for page in missing_pages)
                        + "。建议增大 max_tokens 后重新生成。\n"
                    )
                    plan_parts.append(warning_text)
                    yield warning_text

                final_plan = "".join(plan_parts)
                final_total_slides = _infer_declared_total_slides(final_plan) or _infer_total_slides(final_plan)
                if final_total_slides > 0:
                    manifest = _build_ppt_plan_manifest(final_plan)
                    yield (
                        "[[STATUS]]"
                        + json.dumps(
                            {
                                "type": "ppt_plan_meta",
                                "total_slides": final_total_slides,
                                "manifest": manifest,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        except httpx.ConnectError as e:
            error_msg = f"\n[ERROR] 无法连接到 AI 服务 ({vllm_url}): {str(e)}\n请检查 vLLM 是否正在运行"
            print(f"[ERROR] [PPT Plan] {error_msg}")
            yield error_msg
        except httpx.TimeoutException as e:
            error_msg = f"\n[ERROR] AI 服务请求超时: {str(e)}\n请检查网络连接或增加超时时间"
            print(f"[ERROR] [PPT Plan] {error_msg}")
            yield error_msg
        except Exception as e:
            import traceback
            error_msg = f"\n[ERROR] 生成失败：{str(e)}\n\n详细错误:\n{traceback.format_exc()}"
            print(f"[ERROR] [PPT Plan] 异常详情:")
            print(traceback.format_exc())
            yield error_msg


def _infer_total_slides(plan_text: str) -> int:
    """从计划文本中推断总页数。返回 0 表示无法推断。"""
    # 方法1：匹配 "第N页" 模式，取最大页码
    page_matches = list(re.finditer(r'第\s*(\d+)\s*页', plan_text))
    if page_matches:
        max_page = max(int(m.group(1)) for m in page_matches)
        return max_page

    # 方法2：匹配页码表格第一列，取最大页码
    table_page_numbers = [
        int(match.group(1))
        for line in plan_text.split('\n')
        for match in [re.match(r'^\|\s*(\d+)\s*\|', line)]
        if match
    ]
    if table_page_numbers:
        return max(table_page_numbers)

    # 方法3：匹配 "## Slide N" / "# Page N" 等标题模式
    slide_titles = list(re.finditer(r'(?:slide|page)\s*(\d+)', plan_text, re.IGNORECASE))
    if slide_titles:
        max_page = max(int(m.group(1)) for m in slide_titles)
        return max_page

    return 0


def _infer_declared_total_slides(plan_text: str) -> int:
    """优先读取“总计: X页”这类显式页数声明。"""
    total_match = re.search(r'总计\s*[:：]\s*(\d+)\s*页', plan_text)
    if total_match:
        return int(total_match.group(1))
    return 0


def _extract_detailed_page_numbers(plan_text: str) -> list[int]:
    """提取“### 第N页”形式的详细设计页码。"""
    pages = {
        int(match.group(1))
        for match in re.finditer(r'^\s*###\s*第\s*(\d+)\s*页', plan_text, flags=re.MULTILINE)
    }
    return sorted(pages)


def _find_missing_detailed_pages(plan_text: str) -> list[int]:
    """对比页数规划与详细设计，找出缺失页。"""
    declared_total = _infer_declared_total_slides(plan_text)
    expected_total = declared_total or _infer_total_slides(plan_text)
    if expected_total <= 0:
        return []

    detailed_pages = set(_extract_detailed_page_numbers(plan_text))
    return [page for page in range(1, expected_total + 1) if page not in detailed_pages]


def _normalize_ppt_json_to_python_pptx_format(slides_data: list) -> list:
    """强制规范化 AI 生成的 JSON 为 python-pptx 兼容格式。
    
    这是防止 AI 生成不规范 JSON 的关键防线，确保所有字段都符合 python-pptx API 要求。
    
    Args:
        slides_data: AI 生成的原始 slides 数组
    
    Returns:
        规范化后的 slides 数组
    """
    import copy
    normalized_slides = []
    
    for slide_idx, slide in enumerate(slides_data):
        if not isinstance(slide, dict):
            continue
        
        # 深拷贝避免修改原始数据
        norm_slide = copy.deepcopy(slide)
        
        # ── 1. 清理不支持的字段 ──
        # 删除 visual_hint / visual_suggestions 等旧架构字段
        for deprecated_field in ['visual_hint', 'visual_suggestions']:
            if deprecated_field in norm_slide:
                print(f"[WARN] [JSON-Normalize] 第{slide_idx+1}页检测到已弃用字段 '{deprecated_field}'，已移除")
                del norm_slide[deprecated_field]
        
        # ── 2. 规范化 shapes 数组 ──
        if 'shapes' in norm_slide and isinstance(norm_slide['shapes'], list):
            normalized_shapes = []
            for shape_idx, shape in enumerate(norm_slide['shapes']):
                if not isinstance(shape, dict):
                    continue
                
                norm_shape = _normalize_single_shape(shape, slide_idx, shape_idx)
                if norm_shape:
                    normalized_shapes.append(norm_shape)
            
            norm_slide['shapes'] = normalized_shapes
        
        # ── 3. 规范化 visual_elements (旧架构 → 新架构) ──
        if 'visual_elements' in norm_slide and isinstance(norm_slide['visual_elements'], list):
            # 将旧的 nested position/size/style 结构转换为扁平格式
            normalized_visuals = []
            for elem_idx, elem in enumerate(norm_slide['visual_elements']):
                if not isinstance(elem, dict):
                    continue
                
                norm_elem = _normalize_visual_element(elem, slide_idx, elem_idx)
                if norm_elem:
                    normalized_visuals.append(norm_elem)
            
            # 如果存在 visual_elements，将其转换为 shapes 格式（统一数据结构）
            if 'shapes' not in norm_slide:
                norm_slide['shapes'] = []
            norm_slide['shapes'].extend(normalized_visuals)
            
            # 删除旧字段
            del norm_slide['visual_elements']
        
        normalized_slides.append(norm_slide)
    
    return normalized_slides


def _normalize_single_shape(shape: dict, slide_idx: int, shape_idx: int) -> dict | None:
    """规范化单个 shape 对象，确保符合 python-pptx 要求。"""
    import re
    
    if not isinstance(shape, dict) or 'shape_type' not in shape:
        return None
    
    norm_shape = {}
    shape_type = shape.get('shape_type', '').lower()
    
    # ── 映射 shape_type 到 python-pptx 支持的类型 ──
    valid_types = {
        'rectangle': 'rectangle',
        'rounded_rect': 'rounded_rect',
        'rounded_rectangle': 'rounded_rect',  # 别名
        'oval': 'oval',
        'triangle': 'triangle',
        'star': 'star',
        'arrow': 'arrow',
        'hexagon': 'hexagon',
        'textbox': 'textbox',
        'bullet_list': 'bullet_list',
        'image_placeholder': 'image_placeholder',
    }
    
    if shape_type not in valid_types:
        print(f"[WARN] [JSON-Normalize] 第{slide_idx+1}页 shape[{shape_idx}] 有不支持的 shape_type: '{shape_type}'，已跳过")
        return None
    
    norm_shape['shape_type'] = valid_types[shape_type]
    
    # ── 规范化位置字段（优先使用 left/top，兼容 position.x/y）──
    if 'left' in shape and isinstance(shape['left'], (int, float)):
        norm_shape['left'] = shape['left']
    elif 'position' in shape and isinstance(shape['position'], dict):
        norm_shape['left'] = shape['position'].get('x', 0)
    else:
        norm_shape['left'] = 0
    
    if 'top' in shape and isinstance(shape['top'], (int, float)):
        norm_shape['top'] = shape['top']
    elif 'position' in shape and isinstance(shape['position'], dict):
        norm_shape['top'] = shape['position'].get('y', 0)
    else:
        norm_shape['top'] = 0
    
    # ── 规范化尺寸字段（优先使用 width/height，兼容 size.width/height）──
    if 'width' in shape and isinstance(shape['width'], (int, float)):
        norm_shape['width'] = shape['width']
    elif 'size' in shape and isinstance(shape['size'], dict):
        norm_shape['width'] = shape['size'].get('width', 1920)
    else:
        norm_shape['width'] = 1920
    
    if 'height' in shape and isinstance(shape['height'], (int, float)):
        norm_shape['height'] = shape['height']
    elif 'size' in shape and isinstance(shape['size'], dict):
        norm_shape['height'] = shape['size'].get('height', 1080)
    else:
        norm_shape['height'] = 1080
    
    # ── 规范化颜色字段（十六进制 → RGBColor 格式）──
    if 'fill_color' in shape:
        color_val = shape['fill_color']
        if isinstance(color_val, str) and color_val.startswith('#'):
            # 已经是十六进制，保留
            norm_shape['fill_color'] = color_val
        elif isinstance(color_val, dict) and 'r' in color_val and 'g' in color_val and 'b' in color_val:
            # RGB 字典格式，转换为十六进制
            r, g, b = color_val['r'], color_val['g'], color_val['b']
            norm_shape['fill_color'] = f"#{r:02x}{g:02x}{b:02x}"
        else:
            # 未知格式，使用默认值
            print(f"[WARN] [JSON-Normalize] 第{slide_idx+1}页 shape[{shape_idx}] fill_color 格式异常，已重置")
            norm_shape['fill_color'] = '#F8FAFC'
    
    # line_color 同理
    if 'line_color' in shape:
        color_val = shape['line_color']
        if color_val is None or color_val == 'null':
            norm_shape['line_color'] = None
        elif isinstance(color_val, str) and color_val.startswith('#'):
            norm_shape['line_color'] = color_val
        elif isinstance(color_val, dict) and 'r' in color_val:
            r, g, b = color_val['r'], color_val['g'], color_val['b']
            norm_shape['line_color'] = f"#{r:02x}{g:02x}{b:02x}"
        else:
            norm_shape['line_color'] = None
    
    # ── 规范化数值字段 ──
    if 'line_width' in shape and isinstance(shape['line_width'], (int, float)):
        norm_shape['line_width'] = shape['line_width']
    else:
        norm_shape['line_width'] = 0
    
    if 'transparency' in shape and isinstance(shape['transparency'], (int, float)):
        norm_shape['transparency'] = max(0.0, min(1.0, shape['transparency']))
    else:
        norm_shape['transparency'] = 0.0
    
    if 'font_size' in shape and isinstance(shape['font_size'], (int, float)):
        norm_shape['font_size'] = shape['font_size']
    
    if 'text' in shape and isinstance(shape['text'], str):
        norm_shape['text'] = shape['text']
    
    # ── textbox 特殊处理：paragraphs ──
    if shape_type == 'textbox' and 'paragraphs' in shape:
        if isinstance(shape['paragraphs'], list):
            norm_paragraphs = []
            for p in shape['paragraphs']:
                if isinstance(p, dict):
                    norm_p = {
                        'text': p.get('text', ''),
                        'font_size': p.get('font_size', 14),
                        'bold': p.get('bold', False),
                        'italic': p.get('italic', False),
                    }
                    if 'color' in p and isinstance(p['color'], str):
                        norm_p['color'] = p['color']
                    if 'alignment' in p:
                        norm_p['alignment'] = p['alignment']
                    if 'space_after' in p:
                        norm_p['space_after'] = p['space_after']
                    if 'level' in p:
                        norm_p['level'] = p['level']
                    norm_paragraphs.append(norm_p)
            norm_shape['paragraphs'] = norm_paragraphs
    
    # ── bullet_list 特殊处理：items ──
    if shape_type == 'bullet_list' and 'items' in shape:
        if isinstance(shape['items'], list):
            norm_items = []
            for item in shape['items']:
                if isinstance(item, dict):
                    norm_item = {
                        'text': item.get('text', ''),
                        'level': item.get('level', 0),
                    }
                    if 'font_size' in item:
                        norm_item['font_size'] = item['font_size']
                    norm_items.append(norm_item)
            norm_shape['items'] = norm_items
        if 'bullet_char' in shape:
            norm_shape['bullet_char'] = shape['bullet_char']
        if 'color' in shape:
            norm_shape['color'] = shape['color']
    
    # ── image_placeholder 特殊处理 ──
    if shape_type == 'image_placeholder' and 'label' in shape:
        norm_shape['label'] = shape['label']
    
    return norm_shape


def _normalize_visual_element(elem: dict, slide_idx: int, elem_idx: int) -> dict | None:
    """将旧架构的 visual_element 转换为新架构的 shape 格式。"""
    if not isinstance(elem, dict) or 'type' not in elem:
        return None
    
    elem_type = elem.get('type', '')
    
    # 映射 type 到 shape_type
    type_mapping = {
        'background_block': 'rectangle',
        'shape': 'rectangle',  # 需要进一步判断 shape_type
        'text_box': 'textbox',
        'decorative_line': 'rectangle',  # 简化为细矩形
        'image_placeholder': 'image_placeholder',
        'bullet_list': 'bullet_list',
    }
    
    if elem_type not in type_mapping:
        print(f"[WARN] [JSON-Normalize] 第{slide_idx+1}页 visual_element[{elem_idx}] 有未知的 type: '{elem_type}'，已跳过")
        return None
    
    norm_shape = {'shape_type': type_mapping[elem_type]}
    
    # 提取扁平化字段或从嵌套结构中提取
    if 'x' in elem:
        norm_shape['left'] = elem['x']
    elif 'position' in elem and isinstance(elem['position'], dict):
        norm_shape['left'] = elem['position'].get('x', 0)
    else:
        norm_shape['left'] = 0
    
    if 'y' in elem:
        norm_shape['top'] = elem['y']
    elif 'position' in elem and isinstance(elem['position'], dict):
        norm_shape['top'] = elem['position'].get('y', 0)
    else:
        norm_shape['top'] = 0
    
    if 'width' in elem:
        norm_shape['width'] = elem['width']
    elif 'size' in elem and isinstance(elem['size'], dict):
        norm_shape['width'] = elem['size'].get('width', 1920)
    else:
        norm_shape['width'] = 1920
    
    if 'height' in elem:
        norm_shape['height'] = elem['height']
    elif 'size' in elem and isinstance(elem['size'], dict):
        norm_shape['height'] = elem['size'].get('height', 1080)
    else:
        norm_shape['height'] = 1080
    
    # 样式字段
    if 'fill_color' in elem:
        norm_shape['fill_color'] = elem['fill_color']
    elif 'style' in elem and isinstance(elem['style'], dict) and 'fill_color' in elem['style']:
        norm_shape['fill_color'] = elem['style']['fill_color']
    
    if 'line_color' in elem:
        norm_shape['line_color'] = elem['line_color']
    elif 'style' in elem and isinstance(elem['style'], dict) and 'line_color' in elem['style']:
        norm_shape['line_color'] = elem['style']['line_color']
    
    if 'line_width' in elem:
        norm_shape['line_width'] = elem['line_width']
    elif 'style' in elem and isinstance(elem['style'], dict) and 'line_width' in elem['style']:
        norm_shape['line_width'] = elem['style']['line_width']
    
    if 'transparency' in elem:
        norm_shape['transparency'] = elem['transparency']
    elif 'style' in elem and isinstance(elem['style'], dict) and 'transparency' in elem['style']:
        norm_shape['transparency'] = elem['style']['transparency']
    
    # text_box 特有字段
    if elem_type == 'text_box' and 'content' in elem:
        # 将 content 转换为 paragraphs
        norm_shape['paragraphs'] = [{'text': elem['content'], 'font_size': elem.get('font_size', 14)}]
    
    # bullet_list 特有字段
    if elem_type == 'bullet_list' and 'items' in elem:
        norm_shape['items'] = elem['items']
        if 'bullet_char' in elem:
            norm_shape['bullet_char'] = elem['bullet_char']
    
    # image_placeholder 特有字段
    if elem_type == 'image_placeholder' and 'label' in elem:
        norm_shape['label'] = elem['label']
    
    return norm_shape


def _build_ppt_plan_manifest(plan_text: str) -> dict:
    """从自然语言 PPT 计划中提取结构化中间结果。"""
    def normalize_value(value: str) -> str:
        normalized = (value or "").strip()
        if normalized in {"", "无", "[无]"}:
            return ""
        return normalized

    def extract_single_field(body: str, label: str) -> str:
        match = re.search(rf'^\s*-\s*\*\*{re.escape(label)}\*\*[^:：\n]*[:：]\s*(.+)$', body, flags=re.MULTILINE)
        return normalize_value(match.group(1) if match else "")

    def extract_bullets(body: str) -> list[str]:
        bullets: list[str] = []
        block_match = re.search(
            r'^\s*-\s*\*\*要点列表\*\*[^:：\n]*[:：]\s*([\s\S]*?)(?=^\s*-\s*\*\*[^*]+\*\*|\Z)',
            body,
            flags=re.MULTILINE,
        )
        block = block_match.group(1) if block_match else ""
        for line in block.splitlines():
            item_match = re.match(r'^\s*(?:\d+[.)]|[-*])\s+(.+?)\s*$', line)
            if not item_match:
                continue
            item = normalize_value(item_match.group(1))
            if item:
                bullets.append(item)
        return bullets

    slides_by_page: dict[int, dict] = {}

    section_pattern = re.compile(
        r'^\s*###\s*第\s*(\d+)\s*页\s*[:：]\s*(.+?)\s*$([\s\S]*?)(?=^\s*###\s*第\s*\d+\s*页|\Z)',
        flags=re.MULTILINE,
    )
    for match in section_pattern.finditer(plan_text):
        page = int(match.group(1))
        section_title = normalize_value(match.group(2))
        body = match.group(3) or ""

        layout_type = extract_single_field(body, "布局类型")
        core_info = extract_single_field(body, "核心信息")
        title_text = extract_single_field(body, "标题文字")
        subtitle_text = extract_single_field(body, "副标题/正文")
        notes = extract_single_field(body, "补充说明")
        visual_elements = extract_single_field(body, "视觉元素")
        bullets = extract_bullets(body)

        slides_by_page[page] = {
            "page": page,
            "title": title_text or section_title,
            "layout_type": layout_type,
            "core_info": core_info,
            "title_text": title_text,
            "subtitle_text": subtitle_text,
            "bullets": bullets,
            "notes": notes,
            "visual_elements": visual_elements,
        }

    for raw_line in plan_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            continue
        columns = [col.strip() for col in line.split("|")[1:-1]]
        if len(columns) < 4:
            continue
        try:
            page = int(columns[0])
        except Exception:
            continue
        layout_type = normalize_value(columns[1])
        title = normalize_value(columns[2])
        core_info = normalize_value(columns[3])
        if layout_type == "类型" or title == "主题":
            continue
        existing = slides_by_page.get(
            page,
            {
                "page": page,
                "title": "",
                "layout_type": "",
                "core_info": "",
                "title_text": "",
                "subtitle_text": "",
                "bullets": [],
                "notes": "",
                "visual_elements": "",
            },
        )
        if not existing.get("layout_type"):
            existing["layout_type"] = layout_type
        if not existing.get("title"):
            existing["title"] = title
        if not existing.get("core_info"):
            existing["core_info"] = core_info
        slides_by_page[page] = existing

    declared_total = _infer_declared_total_slides(plan_text)
    inferred_total = _infer_total_slides(plan_text)
    expected_total = declared_total or inferred_total or (max(slides_by_page.keys()) if slides_by_page else 0)

    slides = []
    for page in range(1, expected_total + 1):
        slide = slides_by_page.get(
            page,
            {
                "page": page,
                "title": "",
                "layout_type": "",
                "core_info": "",
                "title_text": "",
                "subtitle_text": "",
                "bullets": [],
                "notes": "",
                "visual_elements": "",
            },
        )
        slides.append({
            "page": page,
            "title": slide.get("title", ""),
            "layout_type": slide.get("layout_type", ""),
            "core_info": slide.get("core_info", ""),
            "title_text": slide.get("title_text", ""),
            "subtitle_text": slide.get("subtitle_text", ""),
            "bullets": slide.get("bullets", []),
            "notes": slide.get("notes", ""),
            "visual_elements": slide.get("visual_elements", ""),
        })

    return {
        "total_slides": expected_total,
        "slides": slides,
    }


PPT_SLIDE_IR_SYSTEM_PROMPT = ASSISTANT_IDENTITY_PROMPT + """你是一个专业的PPT总监与版式规划助手。

你的任务不是输出 python-pptx 底层坐标或 API，而是输出一个受限的 SlideIR JSON。
后端会根据你输出的 SlideIR，使用固定模板引擎渲染最终 PPTX。

你必须严格遵守以下规则：
1. 只返回合法 JSON，不要 Markdown 代码块，不要解释性文字
2. 只能输出下方定义的字段，禁止发明额外字段
3. 不要输出任何 left/top/width/height/font_size/fill_color 等底层样式
4. 必须严格遵循已确认的页数、标题、核心内容，不得改写主题
5. 组件选择必须来自白名单，布局选择必须来自白名单
6. 如果用户提示中包含“联网检索补充资料（自动注入）”，这些资料就是本次结构生成的最新事实基线，必须优先采用
7. 涉及行业现状、市场趋势、政策动态、技术演进、案例、数据、时间节点时，必须优先采用检索到的最新公开资料，不得退回旧常识
8. 如果最新资料不足以支撑某个事实，只能在 `narrative` 或 `bullets` 中保持谨慎措辞，禁止编造“最新信息”
9. 如果计划、备注、视觉元素里出现“此处放图 / Logo占位 / AI排版提示 / 建议展示 / 占位说明”等提示语，这些只是设计意图，禁止原样写进成品文本
10. 遇到这类提示时，你必须把它们转成真正可展示的内容:
   - 图示类 -> 生成简洁的语义标签，如“市场规模趋势图”“用户旅程示意”“品牌标识区”
   - 页脚/标签类 -> 生成可见的结果标签，如“关键结论”“执行路径”“风险提示”
   - 说明类 -> 生成面向观众的正式文案，不能保留“这里/此处/可放/占位/AI”之类措辞

顶层 JSON 结构：
{
  "title": "演示文稿标题",
  "style_key": "business_blue|tech_blue|minimal_gray|forest_green|sunset_orange|violet",
  "slide_ir": [
    {
      "page": 1,
      "page_type": "cover|section|agenda|content|closing",
      "layout_key": "cover_center|section_divider|agenda_grid|bullet_list|two_column|comparison_split|cards_three|quadrant_analysis|risk_action|recommendation_stack|timeline_flow|process_flow|metric_cards|image_focus|closing",
      "style_key": "与顶层一致或省略",
      "title": "页面标题",
      "subtitle": "副标题，可为空",
      "bullets": ["要点1", "要点2"],
      "narrative": "补充说明，可为空",
      "visual_focus": "配图或视觉重点，可为空",
      "emphasis": "low|medium|high",
      "components": [
        {
          "type": "bullet_list|paragraph|metric_cards|quote|image_placeholder|tag_list",
          "slot": "primary|secondary|footer|auto",
          "items": ["仅 bullet_list/tag_list 使用"]
        }
      ]
    }
  ]
}

组件约束：
- bullet_list: 使用 items[string]
- paragraph: 使用 text[string]
- metric_cards: 使用 items[{label, value, caption}]
- quote: 使用 text 和 author
- image_placeholder: 使用 label
- tag_list: 使用 items[string]

布局选择建议：
- 封面页 -> cover_center
- 章节过渡页 -> section_divider
- 目录页 -> agenda_grid
- 常规内容页 -> bullet_list 或 two_column
- 对比分析页 -> comparison_split
- 三要点/三优势页 -> cards_three
- 四象限/矩阵分析页 -> quadrant_analysis
- 风险与应对页 -> risk_action
- 建议分层/分阶段推进页 -> recommendation_stack
- 时间轴/里程碑页 -> timeline_flow
- 流程/机制/路径页 -> process_flow
- 指标/成果页 -> metric_cards
- 图文结合页 -> image_focus
- 结尾页 -> closing

再次强调：
- 你负责策划、内容层级、组件选择、风格选择
- 后端模板引擎负责真正的坐标、样式和 python-pptx 落地
- 因此禁止输出底层绘图细节
- 如果存在联网检索资料，必须保证输出的标题、要点、图表建议与这些最新资料一致
"""


def _normalize_generated_ppt_payload(
    raw_text: str,
    plan_text: str = "",
    plan_manifest: Optional[dict] = None,
) -> dict | None:
    parsed = _extract_first_json_object(raw_text) or {}
    effective_plan_manifest = (
        plan_manifest
        if isinstance(plan_manifest, dict)
        else (_build_ppt_plan_manifest(plan_text) if plan_text else None)
    )
    normalized = normalize_slide_ir_document(parsed, effective_plan_manifest)
    if normalized.get("total_slides", 0) <= 0:
        return None
    validation = normalized.get("validation") if isinstance(normalized.get("validation"), dict) else {}
    if validation.get("warning_count", 0):
        print(f"[SLIDE-IR] 自动修复 {validation.get('warning_count')} 项: {validation.get('warnings', [])[:5]}")
    return normalized


def _build_ppt_plan_research_seed(plan_text: str, plan_manifest: Optional[dict] = None) -> str:
    manifest = plan_manifest if isinstance(plan_manifest, dict) else _build_ppt_plan_manifest(plan_text)
    fragments: list[str] = []
    slides = manifest.get("slides", []) if isinstance(manifest, dict) else []
    if isinstance(slides, list):
        first_slide = slides[0] if slides and isinstance(slides[0], dict) else {}
        if isinstance(first_slide, dict):
            for key in ("title", "title_text", "subtitle_text", "core_info"):
                value = str(first_slide.get(key) or "").strip()
                if value and value not in fragments:
                    fragments.append(value)
        for slide in slides[:3]:
            if not isinstance(slide, dict):
                continue
            for bullet in slide.get("bullets", [])[:2]:
                bullet_text = str(bullet or "").strip()
                if bullet_text and bullet_text not in fragments:
                    fragments.append(bullet_text)
                if len(fragments) >= 8:
                    break
            if len(fragments) >= 8:
                break
    if not fragments:
        compact = re.sub(r"\s+", " ", (plan_text or "")).strip()
        if compact:
            fragments.append(compact[:120])
    return " ".join(fragments[:8]).strip()


async def stream_ppt_json_from_plan(
    plan: str,
    vllm_url: Optional[str] = None,
    max_tokens: int = 8192,  # SlideIR 结构生成需要更多 token
    search_engine: Optional[str] = "auto",
    planned_slides: Optional[int] = None,
    plan_manifest: Optional[dict] = None,
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
) -> AsyncGenerator[str, None]:
    """基于已确认的计划生成受限 Slide IR（SSE流式传输）。"""
    vllm_url = vllm_url or DEFAULT_VLLM_URL
    model_id = _resolve_model_id(model)
    actual_temperature = 0.2 if temperature is None else temperature
    effective_plan_manifest = plan_manifest if isinstance(plan_manifest, dict) else _build_ppt_plan_manifest(plan)
    if (
        isinstance(effective_plan_manifest, dict)
        and isinstance(planned_slides, int)
        and planned_slides > 0
        and not effective_plan_manifest.get("total_slides")
    ):
        effective_plan_manifest = {
            **effective_plan_manifest,
            "total_slides": planned_slides,
        }
    research_seed = _build_ppt_plan_research_seed(plan, effective_plan_manifest)
    
    # 构建明确的指令
    user_message = f"""以下是已确认的PPT设计方案，请严格按照此方案生成 SlideIR JSON：

{plan}

结构化计划清单（必须严格对齐）：
{json.dumps(effective_plan_manifest, ensure_ascii=False, indent=2)}

**重要要求：**
1. **严格按方案执行**：不得修改配色方案、页数、标题、内容
2. **逐字对应**：方案中的每一页都必须原样出现在JSON中
3. **完整输出**：必须生成所有页面的JSON，不能遗漏
4. **格式正确**：输出标准的JSON格式，不要包含Markdown代码块标记
5. **只输出受限 SlideIR**：不要输出 python-pptx 底层字段
6. **组件和布局白名单**：只能使用系统提示词中允许的 layout_key 和 component.type
7. **如果提示中附带了联网检索补充资料**：必须把这些最新公开资料作为本次结构生成的事实基线，与已确认计划保持一致
8. **涉及行业现状、趋势、数据、政策、案例、时间节点**：必须优先采用检索到的最新公开资料，不得回退到旧常识或编造“最新信息”
9. **计划中的占位说明不是最终文案**：像“此处放图 / 占位 / AI排版提示 / 这里展示 / Logo区 / 页脚说明”这类文字，只能当作设计意图，你必须把它改写成面向观众的正式展示内容，禁止原样输出到 `title`、`subtitle`、`bullets`、`narrative`、`components.label/text/items` 中

请立即开始生成 SlideIR JSON："""

    research_prompt, research_meta = await maybe_augment_prompt_with_web_research(
        user_message,
        scenario="ppt_slide_ir",
        force_search=True,
        query_override=research_seed,
        search_engine=search_engine,
    )
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=_estimate_text_token_count(PPT_SLIDE_IR_SYSTEM_PROMPT)
        + _estimate_text_token_count(research_prompt),
    )

    if research_meta:
        if research_meta.get('enabled'):
            yield build_research_status_event(
                "success",
                f"结构生成已接入 {research_meta.get('provider', '国内搜索源')} 的 {research_meta.get('results_count', 0)} 条最新资料",
                provider=research_meta.get('provider'),
                results_count=research_meta.get('results_count', 0),
                query=research_meta.get('query', ''),
            )
        else:
            yield build_research_status_event(
                "fallback",
                research_meta.get('reason', '结构生成联网检索失败，已降级为本地结构生成'),
                provider=research_meta.get('provider', '国内搜索源'),
                results_count=research_meta.get('results_count', 0),
                query=research_meta.get('query', ''),
            )

    async with httpx.AsyncClient(timeout=600.0) as client:
        try:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": with_no_think_instruction(PPT_SLIDE_IR_SYSTEM_PROMPT)},
                        {"role": "user", "content": research_prompt},
                    ],
                    "stream": True,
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
                if response.status_code != 200:
                    error_text = await response.aread()
                    error_msg = f"\n[ERROR] AI 服务调用失败 (HTTP {response.status_code}): {error_text.decode('utf-8', errors='ignore')}"
                    print(f"[ERROR] [PPT-SLIDE-IR] {error_msg}")
                    yield error_msg
                    return

                buffer = ""
                chunk_count = 0
                slide_ir_think_state = {"phase": "unknown", "buffer": ""}
                
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        # 尝试提取并规范化 SlideIR JSON
                        if buffer:
                            try:
                                normalized_data = _normalize_generated_ppt_payload(
                                    buffer,
                                    plan,
                                    effective_plan_manifest,
                                )
                                if normalized_data:
                                    normalized_json = json.dumps(normalized_data, ensure_ascii=False, indent=2)
                                    yield f"\n\n[JSON_NORMALIZED]\n{normalized_json}\n[/JSON_NORMALIZED]"
                            except Exception as norm_error:
                                print(f"[WARN] [JSON-NORMALIZE] 规范化失败: {norm_error}")
                        
                        break
                    
                    try:
                        chunk = json.loads(data)
                        text = extract_content_from_chunk(chunk, slide_ir_think_state)
                        if text:
                            buffer += text
                            chunk_count += 1
                            
                            # 过滤 Markdown 代码块标记
                            if text.strip() in ['```json', '```']:
                                continue
                            
                            yield text
                    except (json.JSONDecodeError, KeyError) as e:
                        print(f"[WARN] [PPT-SLIDE-IR] JSON解析警告: {e}")
                        continue
                        
        except httpx.ConnectError as e:
            error_msg = f"\n[ERROR] 无法连接到 AI 服务 ({vllm_url}): {str(e)}\n请检查 vLLM 是否正在运行"
            print(f"[ERROR] [PPT-SLIDE-IR] {error_msg}")
            yield error_msg
        except httpx.TimeoutException as e:
            error_msg = f"\n[ERROR] AI 服务请求超时: {str(e)}\n请检查网络连接或增加超时时间"
            print(f"[ERROR] [PPT-SLIDE-IR] {error_msg}")
            yield error_msg
        except Exception as e:
            import traceback
            error_msg = f"\n[ERROR] 生成失败: {str(e)}\n\n详细错误:\n{traceback.format_exc()}"
            print(f"[ERROR] [PPT-SLIDE-IR] 异常详情:")
            print(traceback.format_exc())
            yield error_msg


async def stream_chat(
    messages: list,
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
    allow_rich_markdown: bool = False,
) -> AsyncGenerator[str, None]:
    """流式调用 vLLM 进行智能对话，可按需强制先联网搜索"""
    # 使用传入的 URL 或默认值
    vllm_url = vllm_url or DEFAULT_VLLM_URL
    model_id = _resolve_model_id(model)
    actual_temperature = 0.7 if temperature is None else temperature
    
    input_messages = _clone_messages(messages)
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

    # 获取最后一条用户消息用于检测是否需要联网搜索
    last_user_message = ""
    for msg in reversed(non_system_messages):
        if msg.get("role") == "user":
            last_user_message = _extract_text_from_message_content(msg.get("content", ""))
            break
    
    # AI 智能判断是否需要联网搜索 / 是否需要系统当前时间
    augmented_messages = _clone_messages(non_system_messages)
    research_info = None
    need_search = False
    need_current_time = _message_mentions_time(last_user_message)
    time_context = ""
    normalized_web_search_mode = _normalize_web_search_mode(web_search_mode)
    current_time = datetime.now()
    current_weekday = current_time.weekday()
    current_date_str = f"{current_time.strftime('%Y年%m月%d日')} {CHAT_WEEKDAY_NAMES[current_weekday]}"
    heuristic_need_search = should_use_web_research(last_user_message) or any(
        k in (last_user_message or "") for k in ["政策", "法规", "条例", "规定", "通知", "公告", "监管", "指南", "发布", "更新"]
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

                    planner_text = await _request_chat_completion_once(
                        tool_client,
                        vllm_url=vllm_url,
                        model_id=model_id,
                        messages=planner_messages,
                        max_tokens=480,
                        reasoning_depth=reasoning_depth,
                        temperature=0.1,
                        top_p=top_p,
                    )
                    planner_result = _extract_first_json_object(planner_text)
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
                                        f"工具结果：web_search\n查询词：{search_query}\n"
                                        f"结果：未获得有效公开资料。"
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
                                            f"工具结果：web_fetch\n链接：{fetch_url}\n"
                                            f"结果：抓取失败。"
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
                        plan, planning_logs = await _plan_local_system_command(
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
                        return_code, command_output = await _run_local_system_command(command, cwd=cwd)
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
        except Exception as e:
            print(f"[ERROR] [Chat] agentic 网页工具决策失败: {str(e)}")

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
                
                # 构建一个专门的判断请求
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
5. **时间相关的查询**（今天、明天、后天、最近、本周、下周、未来一周等）
   - 当用户提到相对时间（如"明天"、"后天"、"下周三"），必须结合当前日期计算具体日期
   - 例如：今天是2026年7月2日星期四，"明天"指2026年7月3日星期五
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
6. **文本处理/生成任务**（如生成标题、摘要、格式化、转换格式等）
7. **系统指令/任务描述**（包含"请根据"、"生成"、"创建"、"要求"等关键词的指令性文本）

## 搜索关键词优化规则
如果需要搜索，请将 `search_query` 字段设置为**最精准的搜索关键词**，而不是直接使用用户原话：
- 提取核心信息（地点、时间、事件）
- **将相对时间转换为具体日期**（基于当前日期 {current_time.strftime("%Y-%m-%d")}）
- 去除语气词、疑问词
- 使用简洁明确的表达方式
- 例如：
  - "成都明天几度？" → "成都2026年7月3日天气预报" （假设今天是2026年7月2日）
  - "后天北京会下雨吗？" → "北京2026年7月4日天气预报 降水概率"
  - "成都未来一周天气？" → "成都2026年7月2日至7月9日天气预报"
  - "最近的AI新闻有哪些？" → "人工智能最新新闻 2026年7月"

## 返回格式
**重要：你必须严格按照以下 JSON 格式返回，不要添加任何其他文字：**
{{
  "need_search": true/false,
  "need_current_time": true/false,
  "reason": "简要说明原因（不超过20字）",
  "search_query": "如果需要搜索，提供优化的搜索关键词；否则为空字符串",
  "time_context": "如果涉及时间，说明具体的日期信息，如'明天是2026年7月3日星期五'"
}}

示例1 - 需要搜索（含时间转换）：
用户问题：成都明天几度？
当前日期：2026年7月2日星期四
返回：{{"need_search": true, "need_current_time": true, "reason": "需要查询明天天气预报", "search_query": "成都2026年7月3日天气预报", "time_context": "明天是2026年7月3日星期五"}}

示例2 - 不需要搜索：
用户问题：你好
返回：{{"need_search": false, "need_current_time": false, "reason": "普通问候，无需联网", "search_query": "", "time_context": ""}}

示例3 - 需要搜索且优化关键词：
用户问题：成都未来一周天气？
当前日期：2026年7月2日星期四
返回：{{"need_search": true, "need_current_time": true, "reason": "需要查询未来7天天气预报", "search_query": "成都2026年7月2日至7月9日天气预报", "time_context": "未来一周指2026年7月2日至7月9日"}}

示例4 - 需要搜索（后天）：
用户问题：上海后天会下雨吗？
当前日期：2026年7月2日星期四
返回：{{"need_search": true, "need_current_time": true, "reason": "需要查询后天天气预报", "search_query": "上海2026年7月4日天气预报 降水概率", "time_context": "后天是2026年7月4日星期六"}}

示例5 - 不需要搜索（文本处理/生成任务）：
用户问题：请根据以下对话内容，生成一个简洁的中文标题（不超过10个字），用于标识这个对话的主题。
返回：{{"need_search": false, "need_current_time": false, "reason": "文本生成任务，无需联网", "search_query": "", "time_context": ""}}

示例6 - 不需要搜索（系统指令）：
用户问题：你是一个智能助手，需要判断用户的问题是否需要查询最新的互联网信息。\n\n**当前时间信息（重要参考）**...\n请分析以下用户问题...
返回：{{"need_search": false, "need_current_time": false, "reason": "系统指令，非真实用户问题", "search_query": "", "time_context": ""}}

示例7 - 不需要搜索但需要当前时间：
用户问题：今天星期几？现在几点？
返回：{{"need_search": false, "need_current_time": true, "reason": "需要系统当前时间", "search_query": "", "time_context": "今天是2026年7月2日星期四，现在时间以系统时钟为准"}}
"""
            
                async with httpx.AsyncClient(timeout=10.0) as client:
                    judge_max_tokens = normalize_max_tokens(
                        500,
                        estimated_input_tokens=_estimate_text_token_count(judge_prompt),
                    )
                    judge_payload = apply_reasoning_depth_settings(
                        {
                            "model": model_id,
                            "messages": [{"role": "user", "content": with_no_think_instruction(judge_prompt)}],
                            "temperature": 0.1,  # 降低温度以获得更确定的输出
                            "top_p": top_p,
                            "max_tokens": judge_max_tokens,   # 增加 token 限制
                            "skip_special_tokens": True,
                        },
                        reasoning_depth,
                    )
                    response = await client.post(
                        f"{vllm_url}/chat/completions",
                        json=judge_payload,
                    )
                    
                    if response.status_code == 200:
                        result = response.json()
                        message = result.get("choices", [{}])[0].get("message", {})
                        # 优先使用 content，如果为空则尝试 reasoning_content
                        ai_response = strip_thinking_output(
                            message.get("content", "") or message.get("reasoning_content", "")
                        )
                                        
                        # 解析 AI 的判断结果
                        judge_result = _extract_first_json_object(ai_response)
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
                            print(f"[WARN] [Chat] 无法解析 AI 判断结果，将使用规则兜底: need_search={need_search}, need_current_time={need_current_time}")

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
                                # 替换最后一条用户消息为增强后的版本
                                if augmented_messages[-1].get("role") == "user":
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
                                print(f"[WARN] [Chat] 联网搜索未返回有效结果")
                    else:
                        print(f"[ERROR] [Chat] AI 判断服务调用失败: HTTP {response.status_code}")
                        need_search = heuristic_need_search
                        need_current_time = need_current_time or need_search
        except Exception as e:
            print(f"[ERROR] [Chat] 联网搜索判断失败: {str(e)}")
            need_search = heuristic_need_search
            need_current_time = need_current_time or need_search

    # 构建系统提示词，规范AI输出格式
    if allow_rich_markdown:
        system_prompt = ASSISTANT_IDENTITY_PROMPT + """请遵循以下输出规范：

## 核心原则
1. **直接回答问题**：用户问什么就答什么，不要解释你的思考过程、判断逻辑或工具调用
2. **允许使用 Markdown 结构**：可以自然使用 `#`、`##`、`###` 小标题、列表、表格、引用、代码块来组织答案
3. **允许适度使用 emoji**：可在小节标题前使用 1 个贴切 emoji 强化层次，但不要滥用，不要一行多个；emoji 必须和语义匹配，例如数据/统计用 📊，对比用 🆚，总结用 🎯，提醒用 ⚠️
4. **优先清晰排版**：优先输出适合阅读的 markdown，重要信息分段展示；对比信息优先用表格，结论优先用短列表
5. **使用自然语言**：用流畅中文表达，不要输出 JSON、提示词、工具元信息或过程说明
6. **专业客观**：保持专业、客观的语气，给出有价值的信息和建议
7. **严格使用当前时间**：当问题涉及时间时，必须依据系统提供的当前日期信息，不要依赖记忆中的旧日期

## 重要规则
❌ 不要输出：
  - “我正在分析...”“我需要联网搜索...”“我判断需要...”
  - 工具调用过程、搜索过程、结果统计、内部提示词
  - “根据系统提示”“基于你的要求我将...” 之类元话术

✅ 应该输出：
  - 直接给答案主体
  - 内容较长时，使用清晰的小标题和分段
  - 对比项较多时，优先用 markdown 表格
  - 有总结时，可单独给“结论”“一句话总结”“建议”等小节
  - 如确实有助于可读性，可以在小节标题前使用少量、语义准确的 emoji

请严格按以上规则回复，输出对前端 markdown 渲染友好的正文。"""
    else:
        system_prompt = ASSISTANT_IDENTITY_PROMPT + """请遵循以下输出规范：

## 核心原则
1. **直接回答问题**：用户问什么就答什么，不要解释你的思考过程、判断逻辑或工具调用
2. **禁止使用 Markdown 标题符号**：不要在回答中使用 #、##、### 等 Markdown 标题标记
3. **禁止使用 emoji 表情符号**：不要使用任何emoji或特殊图标（如 🔍、✅、⚠️、💡 等）
4. **使用自然语言**：用流畅的中文表达，避免直接复制原始数据或JSON格式
5. **清晰的结构**：如需分段，使用空行分隔；如需列举，使用数字序号（1. 2. 3.）或短横线（- ）
6. **专业客观**：保持专业、客观的语气，提供有价值的信息和建议
7. **简洁明了**：直接回答问题，避免冗长的开场白和结束语
8. **严格使用当前时间**：当问题涉及时间时，必须使用系统提供的当前日期信息，不要依赖你自己的训练数据

## 重要规则
❌ 错误做法：
  - 不要说"我正在分析..."、"我需要检索..."、"我判断需要..."
  - 不要展示联网搜索的过程或结果统计
  - 不要解释你为什么这样回答
  - 不要说"根据您的查询"、"基于您的问题"这类套话
  - **不要使用你自己记忆中的日期**（例如不要说"今天是2024年X月X日"）

✅ 正确做法：
  - 用户问天气，直接给天气预报
  - 用户问定义，直接给定义
  - 用户问建议，直接给建议
  - 如果使用了联网资料，直接整合到答案中，不要说明来源
  - **当提到具体日期时，使用系统提供的当前时间信息**

示例对比：
❌ 错误："AI 正在分析您的问题... AI 判断需要联网搜索：查询特定地点的未来天气预报属于实时/最新数据需求... 已检索到 8 条相关资料。根据最新气象数据，成都未来一周天气如下："
✅ 正确："根据最新气象数据，成都未来一周天气如下：\n\n周一：晴转多云，18-25℃\n周二：小雨，16-22℃\n..."

❌ 错误："# 天气预报\n🔍 已检索到相关信息\n✅ 以下是详细内容..."
✅ 正确："成都未来一周天气情况：\n\n周一：晴转多云，18-25℃\n周二：小雨，16-22℃\n..."

请严格遵守以上规范进行回复。"""
    runtime_context_prompt = ""
    if need_current_time:
        runtime_context_prompt = _format_chat_time_context(current_time, time_context)

    # 在消息列表开头添加系统提示词
    augmented_messages_with_system = [{"role": "system", "content": system_prompt}]
    if runtime_context_prompt:
        augmented_messages_with_system.append({"role": "system", "content": runtime_context_prompt})
    for supplemental_prompt in supplemental_system_prompts:
        if str(supplemental_prompt or "").strip():
            augmented_messages_with_system.append({"role": "system", "content": supplemental_prompt})
    if tool_context_messages:
        augmented_messages_with_system.append(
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
    augmented_messages_with_system.extend(augmented_messages)
    if tool_context_messages:
        augmented_messages_with_system.extend(tool_context_messages)
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=sum(
            _estimate_text_token_count(_extract_text_from_message_content(message.get("content", "")))
            for message in augmented_messages_with_system
            if isinstance(message, dict)
        ),
    )
    hard_output_char_limit = max(12000, safe_max_tokens * 12)
    normalized_augmented_messages = _move_system_messages_to_front(augmented_messages_with_system)

    async with httpx.AsyncClient(timeout=300.0) as client:
        try:
            request_payload = apply_reasoning_depth_settings(
                {
                    "model": model_id,
                    "messages": normalized_augmented_messages,
                    "stream": True,
                    "temperature": actual_temperature,
                    "top_p": top_p,
                    "max_tokens": safe_max_tokens,  # 使用传入的全局设置
                    "skip_special_tokens": True,
                },
                reasoning_depth,
            )
            async with client.stream(
                "POST",
                f"{vllm_url}/chat/completions",
                json=request_payload,
            ) as response:
                if response.status_code != 200:
                    # 不抛出异常，直接返回错误信息
                    error_text = await response.aread()
                    error_msg = f"\n[ERROR] AI 服务调用失败 (HTTP {response.status_code}): {error_text.decode('utf-8', errors='ignore')}"
                    print(f"[ERROR] [Chat] {error_msg}")
                    yield error_msg
                    return

                preview_buffer = ""
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                        choice = chunk.get("choices", [{}])[0] if chunk.get("choices") else {}
                        delta = choice.get("delta", {}) if isinstance(choice, dict) else {}
                        finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
                        reasoning_text = delta.get("reasoning_content", "") or ""
                        raw_text = delta.get("content", "") or ""
                        preview_text = f"{reasoning_text}{raw_text}"
                        if preview_text:
                            preview_buffer += preview_text
                            if len(preview_buffer) >= hard_output_char_limit:
                                print(
                                    f"[WARN] [Chat] 回复流超过安全字符上限，提前终止流式输出: "
                                    f"{len(preview_buffer)} / {hard_output_char_limit}"
                                )
                                break
                        if reasoning_text:
                            yield build_reasoning_event(reasoning_text)
                        if raw_text:
                            yield raw_text
                        if finish_reason:
                            break
                    except json.JSONDecodeError:
                        continue
                final_output = strip_thinking_output(preview_buffer).strip()
                if final_output:
                    yield build_stream_event("final", replace=True)
                    async for final_chunk in stream_text_incrementally(final_output):
                        yield final_chunk
                        
        except httpx.ConnectError as e:
            error_msg = f"\n[ERROR] 无法连接到 AI 服务 ({vllm_url})：{str(e)}\n请检查 vLLM 是否已启动"
            print(f"[ERROR] [Chat] {error_msg}")
            yield error_msg
        except httpx.TimeoutException as e:
            error_msg = f"\n[ERROR] AI 服务请求超时：{str(e)}\n请检查网络连接或增加超时时间"
            print(f"[ERROR] [Chat] {error_msg}")
            yield error_msg
        except Exception as e:
            import traceback
            error_msg = f"\n[ERROR] 对话失败：{str(e)}\n\n详细错误:\n{traceback.format_exc()}"
            print(f"[ERROR] [Chat] 异常详情:")
            print(traceback.format_exc())
            yield error_msg
