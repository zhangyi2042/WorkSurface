from __future__ import annotations

from typing import Any, Callable, Optional


DEFAULT_VLLM_CONTEXT_LIMIT = 145000
DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN = 2048
DEFAULT_MIN_OUTPUT_TOKENS = 256
NO_THINK_INSTRUCTION = (
    "Do not output any thinking process, reasoning trace, self-correction notes, or <think> tags. "
    "Reply directly with the final answer only."
)
DEFAULT_REASONING_DEPTH = "medium"
REASONING_DEPTH_OPTIONS = {
    "off": {"enable_thinking": False, "thinking_token_budget": 0, "reasoning_effort": "low"},
    "low": {"enable_thinking": True, "thinking_token_budget": 2048, "reasoning_effort": "low"},
    "medium": {"enable_thinking": True, "thinking_token_budget": 8192, "reasoning_effort": "medium"},
    "high": {"enable_thinking": True, "thinking_token_budget": 16384, "reasoning_effort": "high"},
}


def clone_messages(messages: list) -> list:
    return [msg.copy() if isinstance(msg, dict) else msg for msg in messages]


def extract_text_from_message_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts: list[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
        return "\n".join(texts).strip()
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"]
    return ""


def move_system_messages_to_front(messages: list) -> list:
    system_contents: list[str] = []
    non_system_messages: list[dict] = []
    for message in clone_messages(messages):
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "") or "").strip().lower()
        if role == "system":
            text = extract_text_from_message_content(message.get("content", "")).strip()
            if text:
                system_contents.append(text)
        else:
            non_system_messages.append(message)
    if not system_contents:
        return non_system_messages
    return [{"role": "system", "content": "\n\n".join(system_contents).strip()}, *non_system_messages]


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
    log: Callable[[str], Any] | None = None,
) -> dict:
    outbound_messages = payload.get("messages")
    if isinstance(outbound_messages, list):
        normalized_messages = move_system_messages_to_front(outbound_messages)
        payload["messages"] = normalized_messages
        role_sequence = [
            str(message.get("role", "") or "").strip().lower()
            for message in normalized_messages
            if isinstance(message, dict)
        ]
        if role_sequence and callable(log):
            log(f"[ChatPayloadRoles] {role_sequence}")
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


def with_no_think_instruction(prompt: str) -> str:
    text = (prompt or "").strip()
    if not text:
        return NO_THINK_INSTRUCTION
    if NO_THINK_INSTRUCTION in text:
        return text
    return f"{text}\n\n{NO_THINK_INSTRUCTION}"


def estimate_text_token_count(text: str) -> int:
    return max(1, len(text or ""))


def normalize_max_tokens(
    requested_max_tokens: Optional[int],
    *,
    estimated_input_tokens: int,
    context_limit: int = DEFAULT_VLLM_CONTEXT_LIMIT,
    safety_margin: int = DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN,
    min_output_tokens: int = DEFAULT_MIN_OUTPUT_TOKENS,
    log: Callable[[str], Any] | None = None,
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
    if safe_value != requested and callable(log):
        log(
            f"[TokenClamp] requested={requested} estimated_input={estimated_input_tokens} "
            f"context_limit={context_limit} -> using={safe_value}"
        )
    return safe_value


__all__ = [
    "DEFAULT_MIN_OUTPUT_TOKENS",
    "DEFAULT_OUTPUT_TOKEN_SAFETY_MARGIN",
    "DEFAULT_REASONING_DEPTH",
    "DEFAULT_VLLM_CONTEXT_LIMIT",
    "NO_THINK_INSTRUCTION",
    "REASONING_DEPTH_OPTIONS",
    "apply_reasoning_depth_settings",
    "clone_messages",
    "estimate_text_token_count",
    "extract_text_from_message_content",
    "move_system_messages_to_front",
    "normalize_max_tokens",
    "normalize_reasoning_depth",
    "with_no_think_instruction",
]
