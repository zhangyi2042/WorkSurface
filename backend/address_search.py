"""地址检索降级链：依次尝试百度、360、搜狗、神马、必应等免 Key 搜索引擎，并校验结果。"""
from __future__ import annotations

import asyncio
import re
from typing import Any, Awaitable, Callable, Dict, List

import httpx

from web_research import (
    _fetch_360_search_results,
    _fetch_bing_search_results,
    _fetch_sm_search_results,
    _fetch_sogou_web_results,
    fetch_webpage_excerpt,
)

ADDRESS_KEYS = ("省", "市", "区", "县", "州")
ROAD_TOKENS = (
    "路", "街", "巷", "大道", "村", "小区", "广场", "商铺", "铺面", "号", "楼",
    "幢", "栋", "层", "市场", "大厦", "中心", "园区", "社区", "居民组",
)
# 只写到老地名/片区名的地址（如“曲靖市麒麟区官坡寺”），常见于 AI 摘要与工商登记
LOCALITY_TOKENS = (
    "街道", "社区", "村", "组", "镇", "乡", "寺", "庙", "屯", "寨", "坡", "湾", "坝",
)
VAGUE_SUFFIX_RE = re.compile(r"(一带|附近|周边|片区|辖区)$")
BRAND_SUFFIX_RE = re.compile(r"(大药房|健康药房|药房|药店|药业|医药|连锁)$")
ADDRESS_STOP_TOKENS = (
    "电话", "邮编", "营业", "公交", "附近", "地图", "招聘", "简介", "标签", "评价",
    "注册地址", "经营地址", "单位地址", "统一社会信用代码", "法定代表人", "成立日期",
    "注册资本", "经营范围", "更新时间", "是一家", "成立于", "公司简介", "展开",
    "注销", "吊销", "停业", "该分店", "隶属于", "工商登记", "目前可能",
)

ADDRESS_JUNK_TOKENS = (
    "是一家", "成立于", "注册资本", "经营范围", "法定代表人", "统一社会信用代码",
    "展开", "周末", "带孩子", "路口往", "交叉路口", "约50米", "约100米", "约200米",
    "关注我们", "公众号", "在线留言", "-->", "隶属于", "该分店", "注销", "吊销",
)

ADDRESS_PATTERNS = (
    re.compile(
        r"(?:注册地址|经营地址|单位地址|企业地址|地址|地点|位于|坐落于|地处)[:：\s，,]*"
        r"((?:云南(?:省)?)?[^。；;|\n]{6,90})"
    ),
    re.compile(
        r"((?:云南(?:省)?)?[\u4e00-\u9fa5]{2,10}(?:市|州)[\u4e00-\u9fa5]{1,12}(?:区|县|市)[^。；;|\n]{4,70})"
    ),
)

FetchFn = Callable[..., Awaitable[List[Dict[str, str]]]]


async def _fetch_baidu_search_results(
    client: httpx.AsyncClient, query: str, limit: int = 6
) -> List[Dict[str, str]]:
    """百度网页搜索（免 Key）：电脑版被安全验证拦截时，自动改走手机版百度。"""
    try:
        response = await client.get("https://www.baidu.com/s", params={"wd": query})
        response.raise_for_status()
        results = _parse_baidu_desktop_results(response.text, limit)
        if results:
            return results
    except Exception:
        pass
    try:
        response = await client.get("https://m.baidu.com/s", params={"word": query})
        response.raise_for_status()
        return _parse_baidu_mobile_results(response.text, limit)
    except Exception:
        return []


_BAIDU_SECURITY_HINTS = ("百度安全验证", "wappass.baidu.com", "wappass")


def _baidu_security_page(html_text: str) -> bool:
    return any(hint in (html_text or "") for hint in _BAIDU_SECURITY_HINTS)


def _parse_baidu_desktop_results(html_text: str, limit: int) -> List[Dict[str, str]]:
    if _baidu_security_page(html_text):
        return []

    blocks = re.findall(
        r'<div[^>]+class="result[^"]*"[\s\S]*?(?=<div[^>]+class="result|</body>)',
        html_text,
        flags=re.IGNORECASE,
    )
    results: List[Dict[str, str]] = []
    for block in blocks:
        title_match = re.search(
            r'<h3[^>]*>[\s\S]*?<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>',
            block,
            flags=re.IGNORECASE,
        )
        if not title_match:
            continue
        summary_match = re.search(
            r'<span[^>]+class="[^"]*(?:content-right|text-color|c-abstract)[^"]*"[^>]*>([\s\S]*?)</span>',
            block,
            flags=re.IGNORECASE,
        ) or re.search(r"<div[^>]+class=\"[^\"]*c-abstract[^\"]*\"[^>]*>([\s\S]*?)</div>", block)
        title = _strip_tags(title_match.group(2))
        link = title_match.group(1).strip()
        summary = _strip_tags(summary_match.group(1)) if summary_match else ""
        if title and link:
            results.append(
                {
                    "title": title,
                    "link": link,
                    "published_at": "",
                    "summary": summary,
                    "source": "百度搜索",
                }
            )
        if len(results) >= limit:
            break
    return results


def _parse_baidu_mobile_results(html_text: str, limit: int) -> List[Dict[str, str]]:
    """手机版百度结果页：企业信息卡里的“地址位于……”常能直接抽到注册地址。"""
    if _baidu_security_page(html_text):
        return []

    blocks = re.findall(
        r'<div[^>]+class="[^"]*(?:c-result|result-op)[^"]*"[\s\S]*?(?=<div[^>]+class="[^"]*(?:c-result|result-op)|</body>|$)',
        html_text,
        flags=re.IGNORECASE,
    )
    results: List[Dict[str, str]] = []
    for block in blocks:
        title_match = re.search(
            r'<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>',
            block,
            flags=re.IGNORECASE,
        )
        if not title_match:
            continue
        summary_match = re.search(
            r'<(?:div|span|p)[^>]+class="[^"]*(?:c-abstract|content-right|c-span-last|c-line)[^"]*"[^>]*>([\s\S]*?)</(?:div|span|p)>',
            block,
            flags=re.IGNORECASE,
        )
        title = _strip_tags(title_match.group(2))
        link = title_match.group(1).strip()
        summary = _strip_tags(summary_match.group(1)) if summary_match else _strip_tags(block)
        if title and link:
            results.append(
                {
                    "title": title,
                    "link": link,
                    "published_at": "",
                    "summary": summary[:400],
                    "source": "百度搜索（手机版）",
                }
            )
        if len(results) >= limit:
            break
    return results


def _strip_tags(text: str) -> str:
    import html

    cleaned = html.unescape(text or "")
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


ENGINE_SPECS: List[Dict[str, Any]] = [
    {"key": "baidu", "label": "百度搜索", "fetcher": _fetch_baidu_search_results},
    {"key": "360", "label": "360搜索", "fetcher": _fetch_360_search_results},
    {"key": "sogou", "label": "搜狗搜索", "fetcher": _fetch_sogou_web_results},
    {"key": "shenma", "label": "神马搜索", "fetcher": _fetch_sm_search_results},
    {"key": "bing", "label": "必应搜索", "fetcher": _fetch_bing_search_results},
]


def clean_address_text(raw: str) -> str:
    text = (raw or "").strip()
    text = re.split(r"[。；;|,\n]|[（(](?:注册|经营|单位|附近|来源)", text)[0]
    for token in ADDRESS_STOP_TOKENS:
        index = text.find(token)
        if index > 0:
            text = text[:index]
    text = text.strip(" ，,、:：-—")
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    text = re.sub(r"\s+", "", text)
    # “官坡寺一带”“XX附近”属于范围描述，去掉含糊词只保留可核对的地名
    text = VAGUE_SUFFIX_RE.sub("", text)
    return text[:80]


def _ends_with_locality(text: str) -> bool:
    value = VAGUE_SUFFIX_RE.sub("", (text or "").strip())
    return any(value.endswith(token) for token in LOCALITY_TOKENS)


def _brand_core(brand: str) -> str:
    core = BRAND_SUFFIX_RE.sub("", (brand or "").strip())
    return core if len(core) >= 2 else ""


_COMPANY_SUFFIX_RE = re.compile(r"(?:有限责任公司|股份有限公司|集团有限公司|有限公司|分公司|公司)$")
_REGION_PREFIX_RE = re.compile(r"^[\u4e00-\u9fa5]{1,4}?(?:省|市|州|县|区)")


def brand_tokens(name: str) -> List[str]:
    """公司/门店名的可核对关键词：全名 → 去公司后缀 → 去行政区前缀 → 去行业后缀。

    例：“芒市德壹堂医药有限公司”→ 芒市德壹堂医药 → 德壹堂医药 → 德壹堂。
    """
    brand = _brand_of(name)
    tokens: List[str] = []

    def add(value: str) -> None:
        text = (value or "").strip()
        if len(text) >= 2 and text not in tokens:
            tokens.append(text)

    add(brand)
    add(_COMPANY_SUFFIX_RE.sub("", brand))
    for base in list(tokens):
        stripped = _COMPANY_SUFFIX_RE.sub("", _REGION_PREFIX_RE.sub("", base))
        add(stripped)
        add(_brand_core(stripped))
    return tokens


def looks_like_address(text: str) -> bool:
    text = (text or "").strip()
    if len(text) < 6 or len(text) > 60:
        return False
    if any(token in text for token in ADDRESS_JUNK_TOKENS):
        return False
    if "..." in text or "…" in text:
        return False
    if not any(token in text for token in ADDRESS_KEYS):
        return False
    if not any(token in text for token in ROAD_TOKENS) and not _ends_with_locality(text):
        return False
    return True


def extract_address_from_text(text: str) -> str:
    """从网页标题/摘要/正文中抽取最可能是门店地址的片段。"""
    candidates: List[str] = []
    for pattern in ADDRESS_PATTERNS:
        for match in pattern.finditer(text or ""):
            candidate = clean_address_text(match.group(1))
            if not looks_like_address(candidate):
                continue
            for prefix in ("位于", "地址是", "地址为", "地址：", "地址:"):
                index = candidate.find(prefix)
                if index >= 0:
                    candidate = candidate[index + len(prefix) :]
            candidate = candidate.strip(" ，,、:：-—")
            if looks_like_address(candidate):
                candidates.append(candidate)

    if not candidates:
        return ""

    def score(value: str) -> int:
        points = 0
        if any(token in value for token in ("号", "幢", "栋", "商铺", "铺面", "楼")):
            points += 3
        if any(token in value for token in ("区", "县")):
            points += 2
        if any(token in value for token in ("位于", "素有", "之称", "简称", "公司")):
            points -= 4
        return points

    best = max(candidates, key=lambda item: (score(item), -len(item)))
    return best if score(best) > 0 else ""


def _brand_of(name: str) -> str:
    return re.split(r"[（(]", name)[0].strip() or name.strip()


def _branch_of(name: str) -> str:
    match = re.search(r"[（(]([^）)]+)[）)]", name)
    if not match:
        return ""
    return re.sub(r"(分店|连锁店|门店|店)$", "", match.group(1).strip()).strip()


def _branch_tokens(branch: str) -> List[str]:
    tokens = [token for token in re.split(r"[路街巷]", branch) if len(token) >= 2]
    return tokens or ([branch] if len(branch) >= 2 else [])


PROVINCE_NAMES = (
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江", "上海",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "广西", "海南", "重庆", "四川", "贵州", "云南", "西藏", "陕西",
    "甘肃", "青海", "宁夏", "新疆", "香港", "澳门", "台湾",
)

_PROVINCE_SUFFIXES = (
    "维吾尔自治区", "壮族自治区", "回族自治区", "特别行政区", "自治区", "省", "市",
)


def normalize_province(value: str) -> str:
    """把“云南省”“云南”统一成省名；不是省名时返回空字符串。"""
    text = (value or "").strip()
    for suffix in _PROVINCE_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            text = text[: -len(suffix)].strip()
            break
    return text if text in PROVINCE_NAMES else ""


def foreign_province(address: str, province: str) -> str:
    """省级检索范围：地址明确写到其他省份时返回该省名，否则返回空字符串。"""
    own = normalize_province(province)
    if not own:
        return ""
    text = address or ""
    if own in text:
        return ""
    for name in PROVINCE_NAMES:
        if name != own and name in text:
            return name
    return ""


def _foreign_city(address: str, city: str) -> str:
    if not city:
        return ""
    # 县级市常写作“德宏州芒市……”：地址里出现目标城市就不能算外地
    if city in (address or ""):
        return ""
    if normalize_province(city):
        # 检索范围只到省时，只剔除明确写到其他省份的地址
        return foreign_province(address, city)
    for match in re.finditer(r"([\u4e00-\u9fa5]{2,8}?)(?:市|州)", address or ""):
        found = match.group(1)
        if city in found or found in {"云南", "自治", "中国"}:
            continue
        return found
    return ""


def _branch_ordinal(branch: str) -> str:
    match = re.search(r"([一二三四五六七八九十]+|\d+)$", branch.rstrip("店"))
    return match.group(1) if match else ""


def _has_conflicting_branch(text: str, branch: str) -> bool:
    """来源明确指向同品牌的另一个编号分店时，判定为冲突。"""
    base_branch = branch.rstrip("店")
    ordinal = _branch_ordinal(branch)
    if ordinal:
        base_branch = base_branch[: -len(ordinal)]
    if not base_branch:
        return False
    pattern = re.compile(re.escape(base_branch) + r"([一二三四五六七八九十]+|\d+)?(?:连锁)?店")
    for match in pattern.finditer(text or ""):
        found = match.group(1) or ""
        if found and found != ordinal:
            return True
    return False


def verify_address_candidate(
    address: str, text: str, name: str, city: str
) -> Dict[str, Any] | None:
    """校验候选地址：必须有路段门牌、属于目标城市，且来源文本提到该品牌/分店。"""
    if not address or not looks_like_address(address):
        return None
    brand = _brand_of(name)
    if brand and not any(token in text for token in brand_tokens(name)):
        return None
    foreign_city = _foreign_city(address, city)
    if foreign_city:
        return None

    branch = _branch_of(name)
    if branch and _has_conflicting_branch(text, branch):
        return None

    tokens = _branch_tokens(branch)
    branch_token_match = bool(branch) and (
        branch in text or any(token in text for token in tokens)
    )
    exact_branch = branch if branch.endswith("店") else f"{branch}店"
    branch_exact = bool(branch) and exact_branch in text
    complete = bool(re.search(r"(号|幢|栋|商铺|铺面|楼|层)", address)) and (
        "区" in address or "县" in address
    )
    # 只写到老地名/片区（“官坡寺”）时，允许长度不足，但置信度不升到“高”
    street_level = not complete and _ends_with_locality(address)
    if not complete and not street_level and len(address) < 12:
        return None

    return {
        "confidence": "高" if (branch_exact and complete) else "中",
        "branch_match": branch_exact or branch_token_match,
        "street_level": street_level,
    }


def _collect_candidates(
    results: List[Dict[str, str]], name: str, city: str
) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in results:
        text = " ".join(
            _strip_tags(str(item.get(key) or ""))
            for key in ("title", "summary", "excerpt")
        )
        address = extract_address_from_text(text)
        if not address or address in seen:
            continue
        verification = verify_address_candidate(address, text, name, city)
        if verification is None:
            continue
        seen.add(address)
        candidates.append(
            {
                "address": address,
                "title": str(item.get("title") or "").strip(),
                "link": str(item.get("link") or "").strip(),
                **verification,
            }
        )
    return candidates


async def _enrich_results(
    client: httpx.AsyncClient, results: List[Dict[str, str]], name: str
) -> List[Dict[str, str]]:
    """为最相关的两条结果抓取正文，补充摘要里缺失的地址信息。"""
    brand = _brand_of(name)
    enriched: List[Dict[str, str]] = []
    targets = [
        item
        for item in results
        if item.get("link") and (not brand or brand in str(item.get("title") or ""))
    ][:2]

    async def fetch(item: Dict[str, str]) -> Dict[str, str]:
        try:
            page = await fetch_webpage_excerpt(item["link"], client=client, max_chars=700)
            excerpt = str(page.get("excerpt") or "").strip()
            return {**item, "excerpt": excerpt} if excerpt else item
        except Exception:
            return item

    if not targets:
        return results
    fetched = await asyncio.gather(*(fetch(item) for item in targets))
    fetched_by_link = {item.get("link"): item for item in fetched}
    for item in results:
        enriched.append(fetched_by_link.get(item.get("link"), item))
    return enriched


def _build_evidence(
    spec: Dict[str, Any], results: List[Dict[str, str]]
) -> List[Dict[str, Any]]:
    blocks: List[Dict[str, Any]] = []
    for item in results:
        text = " ".join(
            _strip_tags(str(item.get(key) or ""))
            for key in ("title", "summary", "excerpt")
        ).strip()
        if len(text) < 20:
            continue
        blocks.append(
            {
                "engine": spec["key"],
                "engine_label": spec["label"],
                "title": str(item.get("title") or "").strip(),
                "link": str(item.get("link") or "").strip(),
                "text": text,
            }
        )
    return blocks


def _is_complete_address(address: str) -> bool:
    return bool(re.search(r"(号|幢|栋|铺|铺面|楼|层)", address or "")) and (
        "区" in (address or "") or "县" in (address or "")
    )


async def _run_engine(
    client: httpx.AsyncClient,
    spec: Dict[str, Any],
    name: str,
    city: str,
    query: str,
) -> Dict[str, Any]:
    fetcher: FetchFn = spec["fetcher"]
    try:
        results = await asyncio.wait_for(fetcher(client, query, limit=6), timeout=12)
    except Exception as exc:
        return {
            "engine": spec["key"],
            "label": spec["label"],
            "status": "失败",
            "detail": type(exc).__name__,
            "evidence": [],
        }

    evidence = _build_evidence(spec, results)
    candidates = _collect_candidates(results, name, city)
    if not candidates and results:
        enriched = await _enrich_results(client, results, name)
        evidence = _build_evidence(spec, enriched)
        candidates = _collect_candidates(enriched, name, city)

    if not candidates:
        return {
            "engine": spec["key"],
            "label": spec["label"],
            "status": "无地址",
            "detail": f"返回 {len(results)} 条结果",
            "evidence": evidence,
        }
    candidates.sort(
        key=lambda item: (item["confidence"] == "高", item["branch_match"], len(item["address"])),
        reverse=True,
    )
    return {
        "engine": spec["key"],
        "label": spec["label"],
        "status": "命中",
        "detail": f"候选 {len(candidates)} 条",
        "candidate": candidates[0],
        "evidence": evidence,
    }


def _address_key(address: str) -> str:
    return re.sub(r"[省市区县\s（）()、,，-]", "", address or "")


def _same_address(left: str, right: str) -> bool:
    a, b = _address_key(left), _address_key(right)
    if not a or not b:
        return False
    return a in b or b in a


def _is_better_address(candidate: str, current: str) -> bool:
    candidate_complete = _is_complete_address(candidate)
    current_complete = _is_complete_address(current)
    if candidate_complete and not current_complete:
        return True
    if current_complete and not candidate_complete:
        return False
    return len(candidate) >= len(current) + 3


def _dedupe_evidence(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    unique: List[Dict[str, Any]] = []
    for block in blocks:
        key = (str(block.get("link") or ""), str(block.get("text") or "")[:80])
        if key in seen:
            continue
        seen.add(key)
        unique.append(block)
    return unique


async def search_address_with_engines(
    name: str,
    city: str,
    *,
    client: httpx.AsyncClient | None = None,
    engines: List[str] | None = None,
    use_ai: bool = True,
    vllm_url: str | None = None,
    model: str | None = None,
) -> Dict[str, Any]:
    """按引擎顺序逐个降级检索；规则校验失败或不完整时，交给项目 AI 从原文抽取。"""
    specs = ENGINE_SPECS
    if engines:
        wanted = set(engines)
        specs = [spec for spec in ENGINE_SPECS if spec["key"] in wanted]
    if not specs:
        specs = ENGINE_SPECS

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True)

    query = f"{(city or '').strip()}{name} 地址".strip()
    attempts: List[Dict[str, Any]] = []
    evidence_pool: List[Dict[str, Any]] = []
    candidate: Dict[str, Any] | None = None
    candidate_spec: Dict[str, Any] | None = None
    confidence = ""
    note = ""

    try:
        for index, spec in enumerate(specs):
            attempt = await _run_engine(client, spec, name, city, query)
            evidence_pool.extend(attempt.pop("evidence", []))
            attempts.append(attempt)
            current = attempt.get("candidate")
            if not current:
                continue

            candidate = current
            candidate_spec = spec
            confidence = current["confidence"]
            # 中等置信度时，用下一个引擎交叉核验，避免选到同名异店。
            if confidence != "高" and index + 1 < len(specs):
                check = await _run_engine(client, specs[index + 1], name, city, query)
                evidence_pool.extend(check.pop("evidence", []))
                attempts.append(check)
                other = (check.get("candidate") or {}).get("address")
                if other and _same_address(candidate["address"], other):
                    confidence = "高"
                    note = f"已与{check['label']}交叉核验一致"
                elif other:
                    confidence = "低"
                    note = f"{check['label']}返回不同地址，建议人工确认"
            break

        # 常规搜索没命中时，模拟人工核查：追加注册地址/工商/医保等定向检索
        if candidate is None:
            deep_queries = [
                f"{(city or '').strip()}{name} 注册地址",
                f"{name} 工商注册地址",
                f"{name} 医保定点 地址",
            ]
            deep_specs = [spec for spec in specs if spec["key"] in {"360", "baidu"}] or specs[:2]
            for deep_query in deep_queries:
                for spec in deep_specs:
                    attempt = await _run_engine(client, spec, name, city, deep_query)
                    evidence_pool.extend(attempt.pop("evidence", []))
                    attempts.append({**attempt, "phase": "深度检索"})
                    if attempt.get("candidate"):
                        candidate = attempt["candidate"]
                        candidate_spec = spec
                        confidence = candidate["confidence"]
                        note = "注册地址定向检索命中"
                        break
                if candidate:
                    break
    finally:
        if owns_client:
            await client.aclose()

    ai_used = False
    ai_adopted = False
    ai_reason = ""
    suggested_address = ""
    evidence_pool = _dedupe_evidence(evidence_pool)
    if use_ai and (
        candidate is None or confidence != "高" or not _is_complete_address(candidate["address"])
    ):
        from ai_address import ai_extract_address, ai_suggest_address

        ai_result = None
        if evidence_pool:
            ai_result = await ai_extract_address(
                name, city, evidence_pool, vllm_url=vllm_url, model=model
            )
        if ai_result:
            ai_used = True
            ai_reason = str(ai_result.get("reason") or "")
            if candidate is None or _is_better_address(ai_result["address"], candidate["address"]):
                candidate = {
                    "address": ai_result["address"],
                    "title": ai_result.get("source") or "",
                    "link": ai_result.get("source_url") or "",
                    "confidence": ai_result.get("confidence") or "中",
                    "branch_match": True,
                }
                candidate_spec = {
                    "key": ai_result.get("engine") or "ai",
                    "label": ai_result.get("engine_label") or "AI",
                }
                confidence = candidate["confidence"]
                note = "AI 已从网页原文抽取并校验"
                ai_adopted = True
            elif not note:
                note = "AI 复核后保留原检索结果"
        elif candidate is None:
            # 所有网页都没有地址时，AI 仅给出建议，由用户决定是否采用
            suggested_address = await ai_suggest_address(
                name, city, vllm_url=vllm_url, model=model
            )

    if candidate and candidate_spec:
        return {
            "address": candidate["address"],
            "source": candidate["title"][:80] or candidate_spec["label"],
            "source_url": candidate["link"],
            "confidence": confidence,
            "provider": "AI 抽取" if ai_adopted else candidate_spec["label"],
            "engine": candidate_spec["key"],
            "verified": confidence in {"高", "中"},
            "note": note,
            "ai_used": ai_used,
            "ai_reason": ai_reason,
            "suggested_address": suggested_address,
            "engines_tried": attempts,
        }

    return {
        "address": "",
        "source": "",
        "source_url": "",
        "confidence": "待核实",
        "provider": "",
        "engine": "",
        "verified": False,
        "note": "所有搜索引擎均未检索到可校验的地址",
        "ai_used": ai_used,
        "ai_reason": ai_reason,
        "suggested_address": suggested_address,
        "engines_tried": attempts,
    }
