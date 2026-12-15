"""backend/report.py - 报告生成 API（项目报告/分析报告）"""
import json
from typing import AsyncGenerator, Optional

import httpx

from reasoning_utils import apply_reasoning_depth_settings, normalize_max_tokens
from shared_vllm import DEFAULT_VLLM_URL, resolve_model_id as _resolve_model_id
from stream_output import extract_content_from_chunk, flush_think_buffer
from web_research import maybe_augment_prompt_with_web_research, build_research_status_event

SYSTEM_PROMPTS = {
    "project": """你是一个专业的项目管理助手。请将以下内容整理为正式的项目进展报告。

**输出规范：**
1. 提取项目名称和整体概述 (summary)
2. 列出已完成的关键任务 (achievements)
3. 指出当前风险和阻碍 (issues)
4. 规划下一步行动计划 (nextSteps)
5. **禁止使用 Markdown 标题符号**：不要在回答中使用 #、##、### 等标记
6. **禁止使用 emoji 表情符号**：不要使用任何emoji或特殊图标
7. **使用自然语言**：用流畅的中文表达，避免直接复制原始数据或JSON格式
8. **清晰的结构**：如需分段，使用空行分隔；如需列举，使用数字序号（1. 2. 3.）或短横线（- ）
9. **专业客观**：保持专业、客观的语气，提供有价值的信息和建议

请严格遵守以上规范进行回复。""",

    "analysis": """你是一个专业的数据分析助手。请将以下内容整理为正式的分析报告。

**输出规范：**
1. 提取分析主题和核心结论 (summary)
2. 列出关键发现和数据洞察 (achievements)
3. 指出数据异常或需要注意的问题 (issues)
4. 提出改进建议和未来方向 (nextSteps)
5. **禁止使用 Markdown 标题符号**：不要在回答中使用 #、##、### 等标记
6. **禁止使用 emoji 表情符号**：不要使用任何emoji或特殊图标
7. **使用自然语言**：用流畅的中文表达，避免直接复制原始数据或JSON格式
8. **清晰的结构**：如需分段，使用空行分隔；如需列举，使用数字序号（1. 2. 3.）或短横线（- ）
9. **专业客观**：保持专业、客观的语气，提供有价值的信息和建议

请严格遵守以上规范进行回复。""",
}


async def stream_report(
    prompt: str,
    report_type: str,
    max_tokens: int = 4096,
    search_engine: str | None = "auto",
    vllm_url: Optional[str] = None,
    model: Optional[str] = None,
    reasoning_depth: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
) -> AsyncGenerator[str, None]:
    """流式调用 vLLM 生成报告"""
    vllm_url = (vllm_url or DEFAULT_VLLM_URL).strip().rstrip("/")
    model_id = _resolve_model_id(model)
    actual_temperature = 0.7 if temperature is None else temperature
    actual_top_p = 0.95 if top_p is None else top_p
    system_prompt = SYSTEM_PROMPTS.get(report_type, SYSTEM_PROMPTS["project"])
    research_prompt, research_meta = await maybe_augment_prompt_with_web_research(
        prompt,
        scenario="report",
        search_engine=search_engine,
    )
    safe_max_tokens = normalize_max_tokens(
        max_tokens,
        estimated_input_tokens=len(system_prompt or "") + len(research_prompt or ""),
    )

    print(f"\n{'='*80}")
    print(f"[INFO] [Report] 开始生成报告")
    print(f"   报告类型: {report_type}")
    print(f"   原始提示词长度: {len(prompt)} 字符")
    print(f"   联网增强后长度: {len(research_prompt)} 字符")
    if research_meta:
        print(f"   联网检索状态: {'启用' if research_meta.get('enabled') else '未启用'}")
        print(f"   检索主题: {research_meta.get('query', '')}")
        print(f"   检索结果数: {research_meta.get('results_count', 0)}")
        if research_meta.get('reason'):
            print(f"   检索备注: {research_meta.get('reason')}")
    print(f"{'='*80}\n")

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
        request_payload = apply_reasoning_depth_settings(
            {
                "model": model_id,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": research_prompt},
                ],
                "stream": True,
                "temperature": actual_temperature,
                "top_p": actual_top_p,
                "max_tokens": safe_max_tokens,
            },
            reasoning_depth,
        )
        async with client.stream(
            "POST",
            f"{vllm_url}/chat/completions",
            json=request_payload,
        ) as response:
            if response.status_code != 200:
                raise httpx.HTTPStatusError(
                    f"vLLM 请求失败：{response.status_code}",
                    request=response.request,
                    response=response,
                )

            think_state = {"phase": "unknown", "buffer": ""}
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    text = extract_content_from_chunk(chunk, think_state)
                    if text:
                        yield text
                except (json.JSONDecodeError, KeyError):
                    continue
            fallback_text = flush_think_buffer(think_state)
            if fallback_text:
                yield fallback_text
