from __future__ import annotations

import re
from typing import Optional


def normalize_local_system_mode(mode: Optional[str]) -> str:
    return "operate" if str(mode or "").strip().lower() == "operate" else "auto"


def classify_local_command_risk(command: str) -> str:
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
    mutation_patterns = [r"\badd-printer\b", r"\badd-printerport\b"]
    if any(normalized.startswith(prefix) for prefix in mutation_starters) or any(
        re.search(pattern, normalized) for pattern in mutation_patterns
    ):
        return "mutation"

    return "unknown"


def is_safe_local_command(command: str, local_system_mode: Optional[str] = "auto") -> bool:
    risk = classify_local_command_risk(command)
    mode = normalize_local_system_mode(local_system_mode)
    if risk in {"dangerous", "unknown"}:
        return False
    if mode == "operate":
        return risk in {"safe", "mutation"}
    return risk == "safe"
