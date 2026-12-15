"""联网资料检索增强：在提示词涉及新闻/当下/最近/未来一周等时，自动补充最新公开资料。"""
from __future__ import annotations

import html
import ipaddress
import json
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

TIME_SENSITIVE_KEYWORDS = [
    # 新闻资讯类
    "新闻", "资讯", "时讯", "热点", "热搜", "舆情", "动态", "进展", "最新", "近期", "最近",
    # 政策法规/监管类
    "政策", "法规", "条例", "规定", "通知", "公告", "意见", "指南", "监管",
    # 时间状态类
    "当下", "当前", "目前", "现状", "实时", "今日", "今天", "本周", "这周", "近一周", "过去一周",
    # 未来预测类
    "未来一周", "下周", "未来", "趋势", "预测", "展望", "明天", "后天", "将来", "即将",
    # 搜索动作类
    "搜索", "检索", "查一下", "搜一下", "互联网", "网上", "联网", "查询", "查找",
    # 天气相关（需要实时数据）
    "天气", "气温", "温度", "预报", "气象", "降水", "降雨", "降雪",
    # 英文关键词
    "news", "latest", "recent", "current", "today", "tomorrow", "this week", "next week",
    "weather", "forecast", "temperature", "climate",
]

REAL_DATA_VISUAL_KEYWORDS = [
    "真实数据", "最新数据", "联网数据", "公开数据", "统计数据", "权威数据",
    "图表", "饼图", "柱状图", "条形图", "表格", "数据可视化",
    "市场分析", "市场环境分析", "行业分析", "竞品分析", "市场规模", "市场份额",
    "增长率", "同比", "环比", "渗透率", "用户画像", "人口结构", "经济环境",
    "real data", "chart", "charts", "visualization", "market analysis", "market size",
]

FUTURE_LOOKING_KEYWORDS = ["未来一周", "下周", "未来", "预测", "趋势", "展望"]

SearchFetcher = Callable[[httpx.AsyncClient, str, int], Any]

NOISE_PATTERNS = [
    r"请帮我", r"帮我", r"请", r"生成", r"写一份", r"整理成", r"输出", r"导出", r"word", r"pdf", r"excel",
    r"文档", r"报告", r"总结", r"json", r"格式", r"模板", r"一篇", r"一份",
]

SEARCH_PROVIDER_SPECS: List[Dict[str, Any]] = [
    {"key": "360", "label": "360搜索", "fetcher": lambda client, query, limit=4: _fetch_360_search_results(client, query, limit=limit)},
    {"key": "sogou", "label": "搜狗搜索", "fetcher": lambda client, query, limit=4: _fetch_sogou_web_results(client, query, limit=limit)},
    {"key": "bing", "label": "必应搜索", "fetcher": lambda client, query, limit=4: _fetch_bing_search_results(client, query, limit=limit)},
    {"key": "shenma", "label": "神马搜索", "fetcher": lambda client, query, limit=4: _fetch_sm_search_results(client, query, limit=limit)},
]

SEARCH_ENGINE_OPTIONS: List[Dict[str, str]] = [
    {"value": "auto", "label": "自动"},
    {"value": "360", "label": "360搜索"},
    {"value": "sogou", "label": "搜狗搜索"},
    {"value": "bing", "label": "必应搜索"},
    {"value": "shenma", "label": "神马搜索"},
]


def should_use_web_research(prompt: str) -> bool:
    lowered = prompt.lower()
    return any(keyword.lower() in lowered for keyword in TIME_SENSITIVE_KEYWORDS + REAL_DATA_VISUAL_KEYWORDS)


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _strip_html(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return _normalize_whitespace(text)


def _extract_topic(prompt: str) -> str:
    topic = _normalize_whitespace(prompt)
    for pattern in NOISE_PATTERNS:
        topic = re.sub(pattern, " ", topic, flags=re.IGNORECASE)
    topic = re.sub(r'[【】\[\]()（）{}<>“”‘’"\':：,，。！？!?;；]', " ", topic)
    topic = _normalize_whitespace(topic)
    return topic or _normalize_whitespace(prompt)


def _build_queries(prompt: str) -> List[str]:
    topic = _extract_topic(prompt)
    queries: List[str] = []
    candidates = [
        topic,
        f"{topic} 最新动态",
        f"{topic} 新闻",
    ]
    for candidate in candidates:
        candidate = _normalize_whitespace(candidate)
        if not candidate:
            continue
        if candidate not in queries:
            queries.append(candidate[:120])
        if len(queries) >= 2:
            break
    return queries or [_normalize_whitespace(prompt)[:120]]


def _build_research_query(prompt: str, *, scenario: str, force_search: bool = False, now: Optional[datetime] = None) -> str:
    current_time = now or datetime.now()
    query = _build_queries(prompt)[0]
    if scenario == "ppt_plan" or force_search:
        freshness_tokens: List[str] = []
        if not re.search(r"(20\d{2}年|\b20\d{2}\b)", query):
            freshness_tokens.append(f"{current_time.year}年")
        if "最新" not in query and "近期" not in query and "最近" not in query:
            freshness_tokens.append("最新")
        if freshness_tokens:
            query = _normalize_whitespace(f"{query} {' '.join(freshness_tokens)}")
    return query[:120]


def _extract_html_results(
    html_text: str,
    *,
    block_patterns: List[str],
    title_patterns: List[str],
    summary_patterns: List[str],
    source_patterns: List[str],
    default_source: str,
    base_url: str,
    limit: int,
) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    blocks: List[str] = []
    for pattern in block_patterns:
        blocks = re.findall(pattern, html_text, flags=re.IGNORECASE)
        if blocks:
            break

    for block in blocks:
        title_match = None
        for pattern in title_patterns:
            title_match = re.search(pattern, block, flags=re.IGNORECASE)
            if title_match:
                break
        if not title_match:
            continue

        summary_match = None
        for pattern in summary_patterns:
            summary_match = re.search(pattern, block, flags=re.IGNORECASE)
            if summary_match:
                break

        source_match = None
        for pattern in source_patterns:
            source_match = re.search(pattern, block, flags=re.IGNORECASE)
            if source_match:
                break

        link = _normalize_whitespace(html.unescape(title_match.group(1)))
        if link:
            link = urljoin(base_url, link)
        title = _strip_html(title_match.group(2))
        summary = _strip_html(summary_match.group(1)) if summary_match else ""
        source = _strip_html(source_match.group(1)) if source_match else default_source
        if title and link:
            results.append({
                "title": title,
                "link": link,
                "published_at": "",
                "summary": summary,
                "source": source or default_source,
            })
        if len(results) >= limit:
            break

    return results


async def _fetch_360_search_results(client: httpx.AsyncClient, query: str, limit: int = 6) -> List[Dict[str, str]]:
    """360搜索 - 第一优先级"""
    response = await client.get("https://www.so.com/s", params={"q": query})
    response.raise_for_status()
    return _extract_html_results(
        response.text,
        block_patterns=[
            r'<li[^>]+class="[^"]*res-list[^"]*"[\s\S]*?</li>',
            r'<div[^>]+class="[^"]*result[^"]*"[\s\S]*?</div>',
        ],
        title_patterns=[
            r'<a[^>]+(?:data-mdurl|href)="([^"]+)"[^>]*>([\s\S]*?)</a>',
        ],
        summary_patterns=[
            r'<p[^>]*class="[^"]*(?:res-desc|mh-detail|str-text)[^"]*"[^>]*>([\s\S]*?)</p>',
            r'<div[^>]*class="[^"]*mh-detail[^"]*"[^>]*>([\s\S]*?)</div>',
        ],
        source_patterns=[
            r'(?:来源|媒体|网站)[:：]?\s*</span>?\s*<span[^>]*>([^<]+)<',
        ],
        default_source="360搜索",
        base_url=str(response.url),
        limit=limit,
    )


async def _fetch_sogou_web_results(client: httpx.AsyncClient, query: str, limit: int = 6) -> List[Dict[str, str]]:
    """搜狗搜索 - 第二优先级"""
    response = await client.get("https://www.sogou.com/web", params={"query": query})
    response.raise_for_status()
    return _extract_html_results(
        response.text,
        block_patterns=[
            r'<div[^>]+class="[^"]*vrwrap[^"]*"[\s\S]*?</div>\s*</div>',
            r'<li[^>]+class="[^"]*rb[^"]*"[\s\S]*?</li>',
        ],
        title_patterns=[
            r'<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>',
        ],
        summary_patterns=[
            r'<p[^>]*class="[^"]*(?:str_info|text-layout|ft)[^"]*"[^>]*>([\s\S]*?)</p>',
            r'<div[^>]*class="[^"]*text-layout[^"]*"[^>]*>([\s\S]*?)</div>',
        ],
        source_patterns=[
            r'<span[^>]*class="[^"]*(?:citeurl|citeurl-green|citeurlc)[^"]*"[^>]*>([\s\S]*?)</span>',
        ],
        default_source="搜狗搜索",
        base_url=str(response.url),
        limit=limit,
    )


async def _fetch_bing_search_results(client: httpx.AsyncClient, query: str, limit: int = 6) -> List[Dict[str, str]]:
    """必应搜索 - 第三优先级（微软）"""
    response = await client.get("https://cn.bing.com/search", params={"q": query})
    response.raise_for_status()
    return _extract_html_results(
        response.text,
        block_patterns=[
            r'<li[^>]+class="[^"]*b_algo[^"]*"[\s\S]*?</li>',
            r'<div[^>]+class="[^"]*b_algo[^"]*"[\s\S]*?</div>',
        ],
        title_patterns=[
            r'<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a></h2>',
        ],
        summary_patterns=[
            r'<p[^>]*class="[^"]*b_caption[^"]*"[^>]*>([\s\S]*?)</p>',
            r'<div[^>]*class="[^"]*b_caption[^"]*"[^>]*>([\s\S]*?)</div>',
        ],
        source_patterns=[
            r'<cite[^>]*>([\s\S]*?)</cite>',
            r'<span[^>]*class="[^"]*b_urlpath[^"]*"[^>]*>([\s\S]*?)</span>',
        ],
        default_source="必应搜索",
        base_url=str(response.url),
        limit=limit,
    )


async def _fetch_sm_search_results(client: httpx.AsyncClient, query: str, limit: int = 6) -> List[Dict[str, str]]:
    """神马搜索 - 第四优先级（阿里UC）"""
    response = await client.get("https://yz.m.sm.cn/s", params={"q": query})
    response.raise_for_status()
    return _extract_html_results(
        response.text,
        block_patterns=[
            r'<article[\s\S]*?</article>',
            r'<div[^>]+class="[^"]*result[^"]*"[\s\S]*?</div>\s*</div>',
        ],
        title_patterns=[
            r'<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>',
        ],
        summary_patterns=[
            r'<div[^>]*class="[^"]*(?:desc|summary|content)[^"]*"[^>]*>([\s\S]*?)</div>',
            r'<p[^>]*>([\s\S]*?)</p>',
        ],
        source_patterns=[
            r'(?:来源|媒体)[:：]?\s*([^<\s]+)',
        ],
        default_source="神马搜索",
        base_url=str(response.url),
        limit=limit,
    )


def _dedupe_results(items: List[Dict[str, str]], limit: int = 6) -> List[Dict[str, str]]:
    unique: List[Dict[str, str]] = []
    seen: set[Tuple[str, str]] = set()
    for item in items:
        key = (item.get("title", ""), item.get("link", ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


def _truncate_text(text: str, limit: int = 800) -> str:
    normalized = _normalize_whitespace(text)
    if len(normalized) <= limit:
        return normalized
    return normalized[:limit].rstrip() + "..."


def _normalize_public_url(url: str) -> str:
    normalized = str(url or "").strip()
    while len(normalized) >= 2:
        first = normalized[0]
        last = normalized[-1]
        wrapped_by_pair = (
            (first == "`" and last == "`")
            or (first == '"' and last == '"')
            or (first == "'" and last == "'")
            or (first == "<" and last == ">")
        )
        if not wrapped_by_pair:
            break
        normalized = normalized[1:-1].strip()

    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("仅支持 http/https 网页地址")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("无效的网页地址")
    if hostname in {"localhost"} or hostname.endswith(".local"):
        raise ValueError("不允许访问本地地址")

    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        ip = None

    if ip and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast):
        raise ValueError("不允许访问内网地址")

    path = parsed.path or "/"
    return urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, parsed.query, ""))


def _extract_html_title(html_text: str) -> str:
    matched = re.search(r"<title[^>]*>([\s\S]*?)</title>", html_text or "", flags=re.IGNORECASE)
    if not matched:
        return ""
    return _strip_html(matched.group(1))


def _extract_primary_html_fragment(html_text: str) -> str:
    for pattern in [
        r"<article[^>]*>([\s\S]*?)</article>",
        r"<main[^>]*>([\s\S]*?)</main>",
        r"<body[^>]*>([\s\S]*?)</body>",
    ]:
        matched = re.search(pattern, html_text or "", flags=re.IGNORECASE)
        if matched:
            return matched.group(1)
    return html_text or ""


def _html_fragment_to_text(fragment: str) -> str:
    text = fragment or ""
    text = re.sub(r"<(script|style|noscript|svg)[^>]*>[\s\S]*?</\1>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|section|article|main|header|footer|aside|blockquote|table|tr|h[1-6])>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<li[^>]*>", "- ", text, flags=re.IGNORECASE)
    text = re.sub(r"</(li|ul|ol)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return _normalize_whitespace(text.replace("\r", " ").replace("\t", " "))


async def fetch_webpage_excerpt(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    max_chars: int = 1200,
) -> Dict[str, str]:
    normalized_url = _normalize_public_url(url)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    own_client = client is None
    async_client = client or httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True)
    try:
        response = await async_client.get(normalized_url)
        response.raise_for_status()
        content_type = (response.headers.get("content-type", "").split(";")[0] or "").lower()
        final_url = str(response.url)

        if "json" in content_type or content_type.startswith("text/plain"):
            text_content = _truncate_text(response.text, max_chars)
            title = final_url
        else:
            html_text = response.text
            title = _extract_html_title(html_text) or final_url
            main_fragment = _extract_primary_html_fragment(html_text)
            text_content = _truncate_text(_html_fragment_to_text(main_fragment), max_chars)

        return {
            "url": final_url,
            "title": title,
            "content": text_content,
            "excerpt": text_content,
            "content_type": content_type or "text/html",
        }
    finally:
        if own_client:
            await async_client.aclose()


async def _enrich_results_with_excerpts(
    client: httpx.AsyncClient,
    results: List[Dict[str, str]],
    *,
    excerpt_limit: int = 2,
) -> List[Dict[str, str]]:
    enriched: List[Dict[str, str]] = []
    for index, item in enumerate(results):
        next_item = dict(item)
        link = str(item.get("link", "")).strip()
        if index < excerpt_limit and link:
            try:
                page = await fetch_webpage_excerpt(link, client=client, max_chars=900)
                if page.get("excerpt"):
                    next_item["excerpt"] = page["excerpt"]
            except Exception as exc:
                print(f"[WARN] [Web Research] 页面摘录失败: {type(exc).__name__}: {str(exc)[:120]}")
        enriched.append(next_item)
    return enriched


def build_research_status_event(status: str, message: str, **extra: Any) -> str:
    payload = {"type": "web_research_status", "status": status, "message": message, **extra}
    return f"[[STATUS]]{json.dumps(payload, ensure_ascii=False)}\n"


def build_research_sources_event(query: str, provider: str, results: List[Dict[str, str]]) -> str:
    payload = {
        "type": "web_research_sources",
        "query": query,
        "provider": provider,
        "sources": [
            {
                "title": item.get("title", ""),
                "link": item.get("link", ""),
                "source": item.get("source", ""),
                "summary": item.get("summary", ""),
                "excerpt": item.get("excerpt", ""),
                "published_at": item.get("published_at", ""),
            }
            for item in results
            if item.get("title") and item.get("link")
        ],
    }
    return f"[[SOURCES]]{json.dumps(payload, ensure_ascii=False)}\n"


def _format_research_context(prompt: str, query: str, results: List[Dict[str, str]]) -> str:
    now_text = datetime.now().strftime("%Y-%m-%d %H:%M")
    future_note = "\n- 如果用户要求“未来一周/下周/趋势/预测”，只能基于以下最近公开资料做趋势判断和建议，不能伪造未来已发生事实。" if any(k in prompt for k in FUTURE_LOOKING_KEYWORDS) else ""

    lines = [
        "=== 联网检索补充资料（自动注入） ===",
        f"检索时间：{now_text}",
        f"检索主题：{query}",
        "请优先结合以下最新公开资料生成内容；如果资料不足，请在内容中保持谨慎，不要编造实时事实。",
        future_note.strip(),
        "",
    ]

    for index, item in enumerate(results, 1):
        lines.extend([
            f"[{index}] 标题：{item.get('title', '')}",
            f"来源：{item.get('source', '') or '未知来源'}",
            f"时间：{item.get('published_at', '') or '未标注'}",
            f"摘要：{item.get('summary', '') or '无摘要'}",
            f"网页摘录：{item.get('excerpt', '') or '未抓取到正文摘录'}",
            f"链接：{item.get('link', '') or '无链接'}",
            "",
        ])

    return "\n".join(line for line in lines if line is not None)


def _build_research_generation_requirements(scenario: str) -> str:
    common_lines = [
        "- 请仔细阅读上述联网检索到的最新公开资料。",
        "- 将这些资料整合到你的回答中，用自然流畅的语言表达，不要直接复制粘贴原始数据。",
        "- 如果检索资料与原始素材有冲突，请优先采用更近期、可验证的公开资料，并保持表述谨慎。",
        "- 回答时不要使用任何emoji表情符号或特殊图标。",
        "- 保持专业、客观的语气，提供有价值的信息和建议。",
    ]
    if scenario == "ppt_plan":
        common_lines = [
            "- 这批联网检索资料是本次 PPT 计划生成的强制最新信息基线，必须结合用户提示词一起使用。",
            "- 计划中凡涉及行业现状、市场趋势、政策动向、技术发展、案例、数据、时间节点的内容，都必须优先依据上述最新公开资料来策划。",
            "- 如果最新资料不足以支持某个结论，只能用“建议关注/建议补充调研/可作为方向参考”等谨慎表述，禁止伪造最新事实。",
            "- 保留用户原始目标、受众、页数、表达重点，但信息背景必须尽量更新到检索时间附近。",
            "- 不要在计划中暴露“联网检索”过程本身，而是直接把最新信息自然融入方案。",
        ] + common_lines
    return "\n".join(common_lines)


def _resolve_search_providers(search_engine: str | None) -> Tuple[str, List[Tuple[str, SearchFetcher]]]:
    normalized = (search_engine or "auto").strip().lower()
    if normalized == "baidu":
        normalized = "auto"
    if normalized == "auto":
        return "自动", [
            (str(spec["label"]), spec["fetcher"])
            for spec in SEARCH_PROVIDER_SPECS
        ]

    for spec in SEARCH_PROVIDER_SPECS:
        if str(spec["key"]).lower() == normalized:
            return str(spec["label"]), [(str(spec["label"]), spec["fetcher"])]

    supported = ", ".join(option["value"] for option in SEARCH_ENGINE_OPTIONS)
    raise ValueError(f"不支持的搜索引擎：{search_engine}，可选值：{supported}")


async def collect_research_results(
    queries: List[str],
    *,
    search_engine: str | None = None,
    per_query_limit: int = 3,
    excerpt_limit_per_query: int = 1,
    max_total: int = 10,
    excerpt_chars: int = 900,
) -> Dict[str, Any]:
    """面向深度调研流水线的多查询检索：逐条查询词执行搜索引擎降级链，合并去重并抓取正文摘录。

    与 maybe_augment_prompt_with_web_research 的单查询整段注入不同，本函数返回结构化结果，
    供调用方按章节组织事实提取。任何查询失败都会记录并继续，不抛出异常。
    """
    normalized_queries: List[str] = []
    for raw in queries:
        query = _normalize_whitespace(str(raw or ""))[:120]
        if query and query not in normalized_queries:
            normalized_queries.append(query)
    if not normalized_queries:
        return {"results": [], "used_providers": [], "errors": [], "queries_tried": 0}

    selected_provider_label, providers = _resolve_search_providers(search_engine)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    all_results: List[Dict[str, str]] = []
    used_providers: List[str] = []
    provider_errors: List[str] = []

    try:
        async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:
            for query in normalized_queries:
                query_results: List[Dict[str, str]] = []
                for idx, (provider_name, fetcher) in enumerate(providers):
                    try:
                        fetched = await fetcher(client, query, limit=per_query_limit)
                        if fetched:
                            for item in fetched:
                                item["query"] = query
                            query_results.extend(fetched)
                            if provider_name not in used_providers:
                                used_providers.append(provider_name)
                            break
                        provider_errors.append(f"{provider_name}({query[:20]}): 无结果")
                    except Exception as exc:
                        provider_errors.append(f"{provider_name}({query[:20]}): {type(exc).__name__}: {str(exc)[:80]}")
                        continue
                if not query_results:
                    continue
                deduped = _dedupe_results(query_results, limit=per_query_limit)
                # 每个查询只给排名前 N 的链接抓正文摘录，控制整体耗时
                enriched: List[Dict[str, str]] = []
                for index, item in enumerate(deduped):
                    next_item = dict(item)
                    link = str(item.get("link", "")).strip()
                    if index < excerpt_limit_per_query and link:
                        try:
                            page = await fetch_webpage_excerpt(link, client=client, max_chars=excerpt_chars)
                            if page.get("excerpt"):
                                next_item["excerpt"] = page["excerpt"]
                        except Exception as exc:
                            print(f"[WARN] [Deep Research] 页面摘录失败: {type(exc).__name__}: {str(exc)[:120]}")
                    enriched.append(next_item)
                all_results.extend(enriched)

            results = _dedupe_results(all_results, limit=max_total)
            return {
                "results": results,
                "used_providers": used_providers,
                "errors": provider_errors,
                "queries_tried": len(normalized_queries),
                "provider": selected_provider_label,
            }
    except Exception as exc:
        return {
            "results": _dedupe_results(all_results, limit=max_total),
            "used_providers": used_providers,
            "errors": [*provider_errors, f"主流程异常: {type(exc).__name__}: {str(exc)[:100]}"],
            "queries_tried": len(normalized_queries),
            "provider": selected_provider_label,
        }


async def maybe_augment_prompt_with_web_research(
    prompt: str,
    *,
    scenario: str,
    force_search: bool = False,
    query_override: str | None = None,
    search_engine: str | None = None,
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """按需自动检索互联网资料，并把结果拼接进 prompt。失败时自动降级。"""
    if not force_search and not should_use_web_research(prompt):
        return prompt, None

    query_source = _normalize_whitespace(query_override or prompt)
    query = _build_research_query(query_source, scenario=scenario, force_search=force_search)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }

    selected_provider_label, providers = _resolve_search_providers(search_engine)

    all_results: List[Dict[str, str]] = []
    provider_errors: List[str] = []
    used_providers: List[str] = []
    fallback_providers: List[str] = []  # 记录备用的搜索源

    try:
        async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:
            for idx, (provider_name, fetcher) in enumerate(providers):
                try:
                    print(f"[SEARCH] [Web Research] 尝试使用 {provider_name}（优先级{idx+1}）...")
                    provider_results = await fetcher(client, query, limit=4)
                    if provider_results:
                        print(f"[OK] [Web Research] {provider_name} 成功检索到 {len(provider_results)} 条结果")
                        all_results.extend(provider_results)
                        used_providers.append(provider_name)
                        # 如果从第一或第二优先级获取到结果，就停止尝试后续源
                        if idx < 2 and len(all_results) >= 6:
                            print(f"[INFO] [Web Research] 已从高优先级源获取足够结果，跳过剩余搜索源")
                            break
                    else:
                        print(f"[WARN] [Web Research] {provider_name} 未返回有效结果，尝试下一个搜索源")
                        fallback_providers.append(provider_name)
                except Exception as exc:
                    error_msg = f"{provider_name}: {type(exc).__name__}: {str(exc)[:100]}"
                    provider_errors.append(error_msg)
                    print(f"[ERROR] [Web Research] {error_msg}")
                    # 继续尝试下一个搜索源（逐级备用）
            
            results = _dedupe_results(all_results, limit=8)
            if results:
                results = await _enrich_results_with_excerpts(client, results, excerpt_limit=2)
            
            if not results and provider_errors:
                # 所有搜索源都失败，记录详细信息
                print(f"[ERROR] [Web Research] 所有搜索源均失败，共 {len(provider_errors)} 个错误")
    except Exception as exc:
        return prompt, {
            "enabled": False,
            "reason": f"联网检索失败，已自动降级：{type(exc).__name__}: {repr(exc)}",
            "scenario": scenario,
            "query": query,
            "results_count": 0,
            "provider": selected_provider_label,
            "fallback_info": {
                "used_providers": [],
                "fallback_providers": [],
                "errors": [f"主流程异常: {type(exc).__name__}: {str(exc)[:100]}"]
            }
        }

    if not results:
        return prompt, {
            "enabled": False,
            "reason": f"{selected_provider_label} 未检索到可用公开资料，已降级为本地生成。尝试了 {len(used_providers) + len(fallback_providers)} 个搜索源：{', '.join(used_providers + fallback_providers) or '无'}。失败原因：{' | '.join(provider_errors[:3]) if provider_errors else '未知'}",
            "scenario": scenario,
            "query": query,
            "results_count": 0,
            "provider": selected_provider_label,
            "sources": used_providers,
            "fallback_info": {
                "used_providers": used_providers,
                "fallback_providers": fallback_providers,
                "errors": provider_errors
            }
        }

    research_context = _format_research_context(prompt, query, results)
    augmented_prompt = (
        f"{prompt}\n\n"
        f"{research_context}\n"
        "=== 生成要求补充 ===\n"
        f"{_build_research_generation_requirements(scenario)}"
    )
    return augmented_prompt, {
        "enabled": True,
        "scenario": scenario,
        "query": query,
        "results_count": len(results),
        "results": results,
        "sources": [item.get("source", "") for item in results],
        "provider": selected_provider_label,
        "used_providers": used_providers,
        "fallback_info": {
            "used_providers": used_providers,
            "fallback_providers": fallback_providers,
            "errors": provider_errors
        }
    }
