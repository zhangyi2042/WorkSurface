"""照片名单识别：按照片文件名识别门店，联网核实真实地址，并按日期规则生成拍摄时间。"""
from __future__ import annotations

import asyncio
import difflib
import json
import os
import random
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from runtime_paths import ensure_data_dir
from address_search import (
    PROVINCE_NAMES,
    brand_tokens,
    foreign_province,
    looks_like_address,
    normalize_province,
    search_address_with_engines,
)
from ai_address import ai_resolve_holidays

SUPPORTED_PHOTO_SUFFIXES = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp"}

AMAP_TEXT_SEARCH_URL = "https://restapi.amap.com/v3/place/text"
AMAP_KEY_ENV_NAMES = ("AMAP_WEB_KEY", "AMAP_KEY", "GAODE_KEY")
DEFAULT_AMAP_KEY = "015f2ea3f742f093321abef355c92cf9"

BAIDU_PLACE_SEARCH_URL = "https://api.map.baidu.com/place/v2/search"
BAIDU_PLACE_SUGGEST_URL = "https://api.map.baidu.com/place/v2/suggestion"
BAIDU_KEY_ENV_NAMES = ("BAIDU_MAP_KEY", "BAIDU_AK", "BAIDU_WEB_KEY")
DEFAULT_BAIDU_KEY = "sEsMLCBgg6afmAq7gMBCcLCLg3XJC37R"

_DUP_SUFFIX_RE = re.compile(r"\s*[\(（]\d{1,2}[\)）]\s*$")
_COPY_SUFFIX_RE = re.compile(r"\s*[-_]\s*副本\s*$")
_GLUED_INDEX_RE = re.compile(r"(?<=[\u4e00-\u9fa5])[1-9](?=[（(])")
# “药一点健康药房(大都会)1”“一心堂(中医院店)2”：括号后的序号是多张照片的编号，不是分店名
_TRAILING_PHOTO_INDEX_RE = re.compile(r"(?<=[）)])\s*[1-9]\d{0,2}$")
# “官坡寺”“XX村”“XX镇”等只到地名/片区的地址：可采用，但缺门牌号需人工核实
_VAGUE_SUFFIX_RE = re.compile(r"(一带|附近|周边|片区|辖区)$")
_INCOMPLETE_ADDRESS_RE = re.compile(
    r"(路|街|巷|道|大道|寺|庙|镇|乡|街道|社区|村|组|屯|寨|坡|湾|坝|园|苑|小区)$"
)


def normalize_photo_name(stem: str) -> str:
    """照片文件名转门店名称：去掉扩展名残留的重复序号，不改动真实分店名。"""
    name = (stem or "").strip()
    name = _DUP_SUFFIX_RE.sub("", name)
    name = _COPY_SUFFIX_RE.sub("", name)
    name = _TRAILING_PHOTO_INDEX_RE.sub("", name)
    name = _GLUED_INDEX_RE.sub("", name)
    # 文件名漏写右括号时补齐，避免同一门店被拆成两条
    if name.count("（") > name.count("）"):
        name = name + "）" * (name.count("（") - name.count("）"))
    return name.strip()


def _brand_of(name: str) -> str:
    return re.split(r"[（(]", name)[0].strip() or name.strip()


def _branch_of(name: str) -> str:
    match = re.search(r"[（(]([^）)]+)[）)]", name)
    if not match:
        return ""
    branch = match.group(1).strip()
    return re.sub(r"(分店|连锁店|门店|店)$", "", branch).strip()


def _scan_photos(source_dir: str) -> list[Path]:
    directory = Path((source_dir or "").strip())
    if not directory.exists() or not directory.is_dir():
        raise ValueError("原始照片存放位置不存在，或不是文件夹")

    photos: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_PHOTO_SUFFIXES:
            continue
        if path.name.startswith(".") or path.name.startswith("~$"):
            continue
        photos.append(path)
    if not photos:
        raise ValueError("该目录下未找到可识别的照片文件")
    return photos


# 照片名是哈希值、截图名或相机默认名时，改用所在文件夹名识别门店
_GENERIC_PHOTO_NAME_RE = re.compile(
    r"^(?:img|dsc|dscn|dji|gopr|mvimg|pxl|p)[-_ ]?\d+"
    r"|^screen[-_ ]?shot"
    r"|^微信(图片|截图)"
    r"|^mmexport"
    r"|^content_media"
    r"|^\d+$"
    r"|^[\da-f]{16,}(?:[_\-.].*)?$",
    re.IGNORECASE,
)
_GENERIC_FOLDER_TOKENS = (
    "新建文件夹", "未命名", "无标题", "照片", "图片", "原图", "素材", "门头照", "输出结果", "批量水印",
)


def _looks_like_generic_photo_name(name: str) -> bool:
    text = (name or "").strip()
    return not text or bool(_GENERIC_PHOTO_NAME_RE.match(text))


def _is_generic_folder_name(name: str) -> bool:
    text = (name or "").strip()
    if not text or text.isdigit():
        return True
    if text.lower() in {"new folder", "output", "out", "result", "results", "temp", "tmp"}:
        return True
    if re.fullmatch(r"\d{4}[-_.年]\d{1,2}[-_.月]\d{1,2}日?", text):
        return True
    return any(token in text for token in _GENERIC_FOLDER_TOKENS)


def _is_region_folder_name(name: str) -> bool:
    """“曲靖”“云南省”“大理市”这类行政区目录不是门店名。"""
    text = (name or "").strip()
    if not text:
        return False
    if normalize_province(text):
        return True
    if text in _YUNNAN_PREFECTURES:
        return True
    return bool(re.fullmatch(r"[\u4e00-\u9fa5]{2,4}(?:市|州|区|县)", text))


def _folder_store_name(path: Path, source_dir: Path) -> str:
    """从照片所在文件夹里取门店名：由近到远，跳过通用目录与行政区目录。"""
    try:
        folders = path.relative_to(source_dir).parts[:-1]
    except ValueError:
        return ""
    for folder in reversed(folders):
        name = normalize_photo_name(folder)
        if not name or _is_generic_folder_name(name) or _is_region_folder_name(name):
            continue
        return name
    return ""


def _store_name_for_photo(path: Path, source_dir: Path) -> str:
    """照片名能识别门店就用照片名，否则用按公司/药店命名的文件夹名。"""
    stem = normalize_photo_name(path.stem)
    if not _looks_like_generic_photo_name(stem):
        return stem
    folder_name = _folder_store_name(path, source_dir)
    if folder_name:
        return folder_name
    parent_name = normalize_photo_name(source_dir.name)
    if parent_name and not _is_generic_folder_name(parent_name):
        return parent_name
    return stem


def _cache_path() -> Path:
    # v3：v2 缓存可能把网页导航文字、外地地址当作建议地址，换文件名强制重识别
    return ensure_data_dir() / "photo_roster_cache_v3.json"


def _load_cache() -> dict[str, Any]:
    path = _cache_path()
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _save_cache(cache: dict[str, Any]) -> None:
    try:
        _cache_path().write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _as_text(value: Any) -> str:
    if isinstance(value, list):
        return ""
    return str(value or "").strip()


def _amap_key_from_env() -> str:
    for env_name in AMAP_KEY_ENV_NAMES:
        value = (os.environ.get(env_name) or "").strip()
        if value:
            return value
    return ""


def _baidu_key_from_env() -> str:
    for env_name in BAIDU_KEY_ENV_NAMES:
        value = (os.environ.get(env_name) or "").strip()
        if value:
            return value
    return ""


_BAIDU_LOCK = asyncio.Lock()
_BAIDU_LAST_CALL = 0.0
_BAIDU_MIN_INTERVAL = 0.35
_BAIDU_DISABLED = False
_BAIDU_CALL_COUNT = 0


async def _baidu_get(
    client: httpx.AsyncClient,
    params: dict[str, Any],
    url: str = BAIDU_PLACE_SEARCH_URL,
) -> dict[str, Any]:
    """百度地图 Web 服务：串行限速，服务被禁用/配额超限时停止后续请求。"""
    global _BAIDU_LAST_CALL, _BAIDU_DISABLED, _BAIDU_CALL_COUNT
    if _BAIDU_DISABLED:
        return {"status": 240, "message": "APP 服务被禁用", "results": []}

    async with _BAIDU_LOCK:
        wait = _BAIDU_MIN_INTERVAL - (time.monotonic() - _BAIDU_LAST_CALL)
        if wait > 0:
            await asyncio.sleep(wait)
        response = await client.get(url, params=params)
        _BAIDU_LAST_CALL = time.monotonic()
        _BAIDU_CALL_COUNT += 1
    response.raise_for_status()
    payload = response.json()
    status = payload.get("status")
    if status != 0:
        # 301/302 配额超限、401 并发超限、240 服务被禁用
        if status in (240, 301, 302, 401):
            _BAIDU_DISABLED = True
        return {"status": status, "message": payload.get("message"), "results": []}
    return payload


def _baidu_address(item: dict[str, Any]) -> str:
    address = _as_text(item.get("address"))
    if not address:
        return ""
    if any(key in address for key in ("省", "市", "区", "县")):
        return address
    prefix = "".join(
        _as_text(item.get(key)) for key in ("province", "city", "area")
    )
    return f"{prefix}{address}" if prefix else address


def _baidu_best(results: list[Any], name: str, city: str) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_score = 0
    branch = _branch_of(name)
    for item in results:
        if not isinstance(item, dict):
            continue
        poi_name = _as_text(item.get("name"))
        address = _baidu_address(item)
        if not poi_name or not address or not looks_like_address(address):
            continue
        score = _score_candidate(name, poi_name, f"{poi_name}{address}")
        tag = _as_text((item.get("detail_info") or {}).get("tag"))
        if "药店" in tag or "医药" in tag:
            score += 1
        if score > best_score:
            best_score = score
            best = {
                "address": _display_address(address, city),
                "source": f"百度地图 POI：{poi_name}",
                "source_url": "https://map.baidu.com/search/" + quote(name),
                "confidence": "高" if branch and branch in poi_name else "中",
                "provider": "百度地图",
                "engine": "baidu_map",
                "note": "百度地图 POI 检索命中",
            }
    return best if best_score >= 2 else None


def _baidu_suggest_best(
    results: list[Any], name: str, city: str
) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_score = 0
    branch = _branch_of(name)
    for item in results:
        if not isinstance(item, dict):
            continue
        poi_name = _as_text(item.get("name"))
        address = _VAGUE_SUFFIX_RE.sub("", re.sub(r"-+", "", _as_text(item.get("address"))))
        if not poi_name or not address or not looks_like_address(address):
            continue
        score = _score_candidate(name, poi_name, f"{poi_name}{address}")
        if score > best_score:
            best_score = score
            best = {
                "address": _display_address(address, city),
                "source": f"百度地图联想：{poi_name}",
                "source_url": "https://map.baidu.com/search/" + quote(name),
                "confidence": "高" if branch and branch in poi_name else "中",
                "provider": "百度地图",
                "engine": "baidu_map",
                "note": "百度地图输入提示命中",
            }
    return best if best_score >= 2 else None


async def _search_baidu(
    client: httpx.AsyncClient,
    name: str,
    city: str,
    key: str,
) -> dict[str, Any] | None:
    params: dict[str, Any] = {
        "query": name,
        "region": city or "全国",
        "output": "json",
        "ak": key,
        "scope": 2,
        "page_size": 10,
        "page_num": 0,
        "city_limit": "true" if city else "false",
    }
    payload = await _baidu_get(client, params)
    results = payload.get("results") if isinstance(payload, dict) else None
    best = _baidu_best(results, name, city) if isinstance(results, list) else None
    if best:
        return best

    brand = _brand_of(name)
    branch_core = re.sub(r"(小区|分店|连锁店|门店|店)$", "", _branch_of(name))
    if brand and branch_core and branch_core != brand:
        params["query"] = f"{brand}{branch_core}"
        payload = await _baidu_get(client, params)
        results = payload.get("results") if isinstance(payload, dict) else None
        if isinstance(results, list):
            best = _baidu_best(results, name, city)
            if best:
                return best

    # 地点检索索引里没有的门店，地点输入提示接口往往能按关键字命中
    suggest_query = f"{brand}{branch_core}" if brand and branch_core else name
    suggest_payload = await _baidu_get(
        client,
        {"query": suggest_query, "region": city or "全国", "output": "json", "ak": key},
        url=BAIDU_PLACE_SUGGEST_URL,
    )
    suggestions = suggest_payload.get("result") if isinstance(suggest_payload, dict) else None
    if isinstance(suggestions, list):
        return _baidu_suggest_best(suggestions, name, city)
    return None


# 最后一层兜底：只认道路/地名/商圈这类地标，避免把“家乐福超市”当成门店位置
_LOCALITY_TAG_HINTS = ("道路", "地名", "商圈", "行政地标", "村庄", "乡镇", "住宅", "小区", "公寓")
_LOCALITY_NAME_SUFFIX_RE = re.compile(r"-?(?:道路|地名|商圈|公交车站|车站)$")


def _locality_keywords(name: str) -> list[str]:
    """从门店名里提取可用于定位的地名，如“百姓仁大药房（官坡寺店）” → 官坡寺。"""
    branch = _branch_of(name)
    keywords: list[str] = []
    for candidate in (
        branch,
        re.sub(r"(小区|分店|连锁店|门店|店)$", "", branch),
        _road_key(name),
    ):
        text = (candidate or "").strip()
        if len(text) >= 2 and text not in keywords:
            keywords.append(text)
    return keywords[:3]


def _locality_name(poi_name: str, keyword: str) -> str:
    """只接受与地名关键字同名、或“关键字+街/路”等短后缀的地标名称。"""
    name = _LOCALITY_NAME_SUFFIX_RE.sub("", _as_text(poi_name)).strip()
    if name == keyword:
        return name
    if name.startswith(keyword) and len(name) <= len(keyword) + 4:
        return name
    return ""


def _is_locality_tag(tag: str) -> bool:
    return any(hint in (tag or "") for hint in _LOCALITY_TAG_HINTS)


def _pick_locality(
    items: list[Any], keyword: str, city: str, *, suggest: bool
) -> dict[str, Any] | None:
    """在地图返回结果里挑出地名级地址，拼成“省+市+区+地名”。"""
    best: dict[str, Any] | None = None
    best_rank = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        poi_name = _as_text(item.get("name"))
        if suggest:
            tag = f"{_as_text(item.get('tag'))};{_as_text(item.get('classified_poi_tag'))}"
            district = _as_text(item.get("district"))
        else:
            detail = item.get("detail_info") or {}
            tag = f"{_as_text(detail.get('tag'))};{_as_text(detail.get('classified_poi_tag'))}"
            district = _as_text(item.get("area"))
        if not _is_locality_tag(tag):
            continue
        name_part = _locality_name(poi_name, keyword)
        if not name_part:
            continue
        address = "".join(
            part
            for part in (
                _as_text(item.get("province")),
                _as_text(item.get("city")),
                district,
                name_part,
            )
            if part
        )
        if not looks_like_address(address) or (city and not _belongs_to_city(address, city)):
            continue
        # 与关键字完全同名的地名（官坡寺）优先于“官坡寺街”这类延伸写法
        rank = 2 if name_part == keyword else 1
        if rank > best_rank:
            best_rank = rank
            best = {
                "address": address,
                "source": f"百度地图地名：{poi_name}",
                "source_url": "https://map.baidu.com/search/" + quote(keyword),
                "confidence": "待核实",
                "provider": "百度地图",
                "engine": "locality",
                "note": f"按门店名中的“{keyword}”在城市内定位，仅到道路/地名",
            }
    return best


async def _amap_locality(
    client: httpx.AsyncClient, keyword: str, city: str, key: str
) -> dict[str, Any] | None:
    params: dict[str, Any] = {
        "key": key,
        "keywords": keyword,
        "offset": 10,
        "page": 1,
        "extensions": "base",
    }
    if city:
        params["city"] = city
        params["citylimit"] = "true"
    payload = await _amap_get(client, params)
    pois = payload.get("pois") if isinstance(payload, dict) else None
    best: dict[str, Any] | None = None
    best_rank = 0
    for poi in pois or []:
        if not isinstance(poi, dict):
            continue
        # 190000 段为“地名地址信息”，只认这类结果
        if not _as_text(poi.get("typecode")).startswith("19"):
            continue
        name_part = _locality_name(_as_text(poi.get("name")), keyword)
        if not name_part:
            continue
        address = "".join(
            part
            for part in (
                _as_text(poi.get("pname")),
                _as_text(poi.get("cityname")),
                _as_text(poi.get("adname")),
                name_part,
            )
            if part
        )
        if not looks_like_address(address) or (city and not _belongs_to_city(address, city)):
            continue
        rank = 2 if name_part == keyword else 1
        if rank > best_rank:
            best_rank = rank
            best = {
                "address": address,
                "source": f"高德地名：{_as_text(poi.get('name'))}",
                "source_url": "https://www.amap.com/search?query=" + quote(keyword),
                "confidence": "待核实",
                "provider": "高德地图",
                "engine": "locality",
                "note": f"按门店名中的“{keyword}”在城市内定位，仅到道路/地名",
            }
    return best


async def _search_locality_by_name(
    client: httpx.AsyncClient,
    name: str,
    city: str,
    amap_key: str,
    baidu_key: str,
) -> dict[str, Any] | None:
    """所有地址检索都失败时，用门店名里的地名在城市内定位到道路/片区。"""
    for keyword in _locality_keywords(name):
        if baidu_key and not _BAIDU_DISABLED:
            try:
                payload = await _baidu_get(
                    client,
                    {"query": keyword, "region": city or "全国", "output": "json", "ak": baidu_key},
                    url=BAIDU_PLACE_SUGGEST_URL,
                )
                items = payload.get("result") if isinstance(payload, dict) else None
                found = _pick_locality(items or [], keyword, city, suggest=True)
                if found:
                    return found
                payload = await _baidu_get(
                    client,
                    {
                        "query": keyword,
                        "region": city or "全国",
                        "output": "json",
                        "ak": baidu_key,
                        "scope": 2,
                        "page_size": 10,
                        "page_num": 0,
                        "city_limit": "true" if city else "false",
                    },
                )
                items = payload.get("results") if isinstance(payload, dict) else None
                found = _pick_locality(items or [], keyword, city, suggest=False)
                if found:
                    return found
            except Exception:
                pass
        if amap_key and not _AMAP_QUOTA_EXHAUSTED:
            try:
                found = await _amap_locality(client, keyword, city, amap_key)
            except Exception:
                found = None
            if found:
                return found
    return None


def _amap_address(poi: dict[str, Any], city: str) -> str:
    address = _as_text(poi.get("address"))
    province = _as_text(poi.get("pname"))
    city_name = _as_text(poi.get("cityname"))
    district = _as_text(poi.get("adname"))
    if not address:
        return ""
    if any(key in address for key in ("省", "市", "自治区")):
        return address
    prefix = "".join(part for part in (province, city_name, district) if part)
    return f"{prefix}{address}" if prefix else address


def _display_address(address: str, city: str) -> str:
    text = (address or "").strip()
    if text and city and city not in text and not any(key in text for key in ("省", "市", "州")):
        return f"{city}{text}"
    return text


def _char_overlap(source: str, target: str) -> float:
    if not source:
        return 0.0
    chars = set(source)
    if not chars:
        return 0.0
    return sum(1 for char in chars if char in target) / len(chars)


def _score_candidate(name: str, candidate_name: str, text: str) -> int:
    """品牌必须命中；有分店时，分店也必须对得上，避免同名不同店张冠李戴。"""
    brand = _brand_of(name)
    branch = _branch_of(name)
    if not brand:
        return 0
    # 工商登记名常写成“芒市德壹堂医药有限公司”，按品牌关键词（德壹堂）核对即可
    if not any(token in text for token in brand_tokens(name)):
        return 0
    score = 4
    if not branch:
        return score
    branch_core = re.sub(r"(小区|分店|连锁店|门店|店)$", "", branch)
    if branch in text:
        return score + 4
    if branch_core and branch_core in text:
        return score + 3
    # 方位词不同（南宁北路 vs 南宁西路）直接判为不同门店
    direction = set("东西南北中")
    branch_dirs = direction & set(branch_core)
    candidate_dirs = direction & set(candidate_name)
    if branch_dirs and candidate_dirs and branch_dirs != candidate_dirs:
        return 0
    # 近似匹配兼容“水电家园/水电佳园”这类同音或错字
    if branch_core and _char_overlap(branch_core, candidate_name) >= 0.7:
        return score + 2
    return 0


_PROVINCE_NAMES = PROVINCE_NAMES

_PROVINCE_PREFIX_SUFFIXES = (
    "维吾尔自治区", "壮族自治区", "回族自治区", "特别行政区", "自治区", "省",
)
_CITY_SUFFIXES = ("自治州", "地区", "市", "州")


def _strip_region_suffix(text: str, suffixes: tuple[str, ...]) -> str:
    for suffix in suffixes:
        if text.endswith(suffix) and len(text) > len(suffix) + 1:
            return text[: -len(suffix)].strip()
    return text.strip()


def _split_region(value: str) -> tuple[str, str]:
    """拆解用户填写的地域：“云南省”→("云南","")，“云南曲靖”“云南省曲靖市”→("云南","曲靖")。"""
    text = (value or "").strip()
    if not text or text.isdigit():
        return "", text
    for province in _PROVINCE_NAMES:
        if not text.startswith(province):
            continue
        rest = text[len(province) :].strip()
        for suffix in _PROVINCE_PREFIX_SUFFIXES:
            if rest.startswith(suffix):
                rest = rest[len(suffix) :].strip()
                break
        city = _strip_region_suffix(rest, _CITY_SUFFIXES)
        return province, city if len(city) >= 2 else ""
    city = _strip_region_suffix(text, _CITY_SUFFIXES)
    return "", city if len(city) >= 2 else ""


def _normalize_city(value: str) -> str:
    """把“云南省曲靖市”“云南曲靖”统一成高德可识别的“曲靖”；只写省名时返回空。"""
    return _split_region(value)[1]


def _region_from_path(source_dir: str) -> tuple[str, str]:
    """从“云南曲靖”“云南省”这类目录名推断 (省, 市)；目录只写到省时市级为空。"""
    segments = [segment for segment in re.split(r"[\\/]+", source_dir or "") if segment]
    for segment in reversed(segments):
        for province in _PROVINCE_NAMES:
            if not segment.startswith(province):
                continue
            rest = segment[len(province) :]
            for suffix in _PROVINCE_PREFIX_SUFFIXES:
                if rest.startswith(suffix):
                    rest = rest[len(suffix) :]
                    break
            rest = _strip_region_suffix(rest.strip(), _CITY_SUFFIXES)
            if not rest:
                return province, ""
            if 2 <= len(rest) <= 4 and not rest.isdigit():
                return province, rest
    return "", ""


def _city_from_path(source_dir: str) -> str:
    """从“云南曲靖”这类目录名推断城市，用于检索时限定范围。"""
    return _region_from_path(source_dir)[1]


def _city_of(address: str) -> str:
    for match in re.finditer(r"(?=([\u4e00-\u9fa5]{2,4})(?:市|州))", address or ""):
        token = match.group(1)
        if "省" in token or "自治" in token or token in {"云南", "中国"}:
            continue
        return token
    return ""


# 地级市下辖的县级市/区，避免把“宣威市”误判为外地
_CITY_SUBDISTRICTS = {
    "曲靖": {"麒麟", "沾益", "马龙", "陆良", "师宗", "罗平", "富源", "会泽", "宣威"},
    "昆明": {
        "五华", "盘龙", "官渡", "西山", "呈贡", "晋宁", "安宁", "富民",
        "宜良", "石林", "嵩明", "禄劝", "寻甸", "东川",
    },
}


_YUNNAN_PREFECTURES = {
    "昆明", "曲靖", "玉溪", "保山", "昭通", "丽江", "普洱", "临沧",
    "楚雄", "红河", "文山", "西双版纳", "大理", "德宏", "怒江", "迪庆",
}


def _belongs_to_city(address: str, city: str) -> bool:
    text = address or ""
    if not city:
        return True
    if normalize_province(city):
        # 省级检索范围：只剔除明确写到其他省份的地址
        return not foreign_province(text, city)
    if city in text:
        return True
    # 写明云南省但不是目标城市，说明是省内其他州市
    if "云南" in text:
        return False
    # 其他省级行政区/直辖市
    for province in _PROVINCE_NAMES:
        if province in text and province != city:
            return False
    # 以其他州市名开头（如“昆明经济技术开发区”）
    if city in _YUNNAN_PREFECTURES:
        for name in _YUNNAN_PREFECTURES:
            if name != city and text.startswith(name):
                return False
    token = _city_of(text)
    if not token or token == city:
        return True
    return token in _CITY_SUBDISTRICTS.get(city, set())


def _store_key(name: str) -> str:
    """同名门店归并键：统一全/半角括号和空白，避免同一家店被拆成多条。"""
    text = normalize_photo_name(name)
    for full, half in (("（", "("), ("）", ")"), ("【", "["), ("】", "]"), ("　", "")):
        text = text.replace(full, half)
    return re.sub(r"\s+", "", text)


def _fill_missing_addresses(address_map: dict[str, dict[str, Any]]) -> None:
    """同店名的照片共用已核实地址：一张识别到地址后，另一张不再空着。"""
    groups: dict[str, list[str]] = {}
    for name in address_map:
        groups.setdefault(_store_key(name), []).append(name)
    for names in groups.values():
        if len(names) < 2:
            continue
        source = next(
            (
                address_map[name]
                for name in names
                if str(address_map[name].get("address") or "").strip()
            ),
            None,
        )
        if not source:
            continue
        for name in names:
            info = address_map[name]
            if str(info.get("address") or "").strip():
                continue
            address_map[name] = {
                **info,
                "address": source.get("address") or "",
                "source": source.get("source") or "",
                "source_url": source.get("source_url") or "",
                "confidence": source.get("confidence") or "中",
                "engine": source.get("engine") or "",
                "provider": source.get("provider") or "",
                "suggested_address": "",
                "note": "与同店名照片共用已核实地址",
            }


def _infer_city(source_dir: str, address_map: dict[str, dict[str, Any]]) -> str:
    segments = [segment for segment in re.split(r"[\\/]+", source_dir or "") if segment]
    path_matches: dict[str, int] = {}
    all_counts: dict[str, int] = {}
    for info in address_map.values():
        token = _city_of(str(info.get("address") or ""))
        if not token:
            continue
        all_counts[token] = all_counts.get(token, 0) + 1
        if any(token in segment for segment in segments):
            path_matches[token] = path_matches.get(token, 0) + 1
    pool = path_matches or all_counts
    if not pool:
        return ""
    return max(pool.items(), key=lambda item: item[1])[0]


_AMAP_LOCK = asyncio.Lock()
_AMAP_LAST_CALL = 0.0
_AMAP_MIN_INTERVAL = 0.45
_AMAP_QUOTA_EXHAUSTED = False
_AMAP_CALL_COUNT = 0


async def _amap_get(client: httpx.AsyncClient, params: dict[str, Any]) -> dict[str, Any]:
    """高德免费 Key 有并发 QPS 和每日配额限制，这里串行限速、超限重试、配额耗尽即停。"""
    global _AMAP_LAST_CALL, _AMAP_QUOTA_EXHAUSTED, _AMAP_CALL_COUNT
    if _AMAP_QUOTA_EXHAUSTED:
        return {"status": "0", "info": "USER_DAILY_QUERY_OVER_LIMIT", "pois": []}

    last_info = ""
    for attempt in range(3):
        async with _AMAP_LOCK:
            wait = _AMAP_MIN_INTERVAL - (time.monotonic() - _AMAP_LAST_CALL)
            if wait > 0:
                await asyncio.sleep(wait)
            response = await client.get(AMAP_TEXT_SEARCH_URL, params=params)
            _AMAP_LAST_CALL = time.monotonic()
            _AMAP_CALL_COUNT += 1
        response.raise_for_status()
        payload = response.json()
        info = str(payload.get("info") or "")
        last_info = info
        upper = info.upper()
        if "DAILY" in upper or "QUOTA" in upper:
            _AMAP_QUOTA_EXHAUSTED = True
            return {"status": "0", "info": info, "pois": []}
        if "LIMIT" in upper or "QPS" in upper:
            await asyncio.sleep(1.0 + attempt)
            continue
        return payload
    return {"status": "0", "info": last_info, "pois": []}


def _amap_best(
    pois: list[Any], name: str, city: str
) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    best_score = 0
    branch = _branch_of(name)
    for poi in pois:
        if not isinstance(poi, dict):
            continue
        poi_name = _as_text(poi.get("name"))
        address = _amap_address(poi, city)
        if not poi_name or not address or not looks_like_address(address):
            continue
        score = _score_candidate(name, poi_name, f"{poi_name}{address}")
        if _as_text(poi.get("typecode")).startswith("0906"):
            score += 1
        if score > best_score:
            best_score = score
            best = {
                "address": _display_address(address, city),
                "source": f"高德地图 POI：{poi_name}",
                "source_url": "https://www.amap.com/search?query=" + quote(name),
                "confidence": "高" if branch and branch in poi_name else "中",
                "provider": "高德地图",
                "engine": "amap",
                "note": "高德 POI 检索命中",
            }
    return best if best_score >= 2 else None


async def _search_amap(
    client: httpx.AsyncClient,
    name: str,
    city: str,
    key: str,
) -> dict[str, Any] | None:
    params: dict[str, Any] = {
        "key": key,
        "keywords": name,
        "offset": 10,
        "page": 1,
        "extensions": "base",
    }
    if city:
        params["city"] = city
        params["citylimit"] = "true"

    payload = await _amap_get(client, params)
    pois = payload.get("pois") if isinstance(payload, dict) else None
    best = _amap_best(pois, name, city) if isinstance(pois, list) else None
    if best:
        return best

    # 分店名与地图 POI 名称常不完全一致（如“家乐福小区分店” vs “家乐福店”），用品类+简称再查一次
    brand = _brand_of(name)
    branch_core = re.sub(r"(小区|分店|连锁店|门店|店)$", "", _branch_of(name))
    if brand and branch_core and branch_core != brand:
        params["keywords"] = f"{brand}{branch_core}"
        payload = await _amap_get(client, params)
        pois = payload.get("pois") if isinstance(payload, dict) else None
        if isinstance(pois, list):
            return _amap_best(pois, name, city)
    return None


def _keyword_queries(name: str) -> list[str]:
    """关键字命中用的检索词：分店关键字+品类；公司名则用去后缀的品牌词。"""
    branch_core = re.sub(r"(小区|分店|连锁店|门店|店)$", "", _branch_of(name))
    if len(branch_core) >= 2:
        return [f"{branch_core}药店", f"{branch_core}大药房"]
    # “芒市德壹堂医药有限公司”这类公司名：用“芒市德壹堂医药”“德壹堂医药”再检索一次地图
    return [token for token in brand_tokens(name)[1:3] if 2 <= len(token) <= 12]


async def _search_by_keywords(
    client: httpx.AsyncClient,
    name: str,
    city: str,
    amap_key: str,
    baidu_key: str,
) -> dict[str, Any] | None:
    """关键字命中：用分店关键字检索地图，命中同品牌同分店即采用其完整地址。"""
    for query in _keyword_queries(name):
        if amap_key and not _AMAP_QUOTA_EXHAUSTED:
            params: dict[str, Any] = {
                "key": amap_key,
                "keywords": query,
                "offset": 10,
                "page": 1,
                "extensions": "base",
            }
            if city:
                params["city"] = city
                params["citylimit"] = "true"
            try:
                payload = await _amap_get(client, params)
                pois = payload.get("pois") if isinstance(payload, dict) else None
                found = _amap_best(pois or [], name, city)
            except Exception:
                found = None
            if found:
                found["note"] = f"{found.get('note') or '地图检索命中'}（关键字命中）"
                return found

        if baidu_key and not _BAIDU_DISABLED:
            try:
                payload = await _baidu_get(
                    client,
                    {
                        "query": query,
                        "region": city or "全国",
                        "output": "json",
                        "ak": baidu_key,
                        "scope": 2,
                        "page_size": 10,
                        "page_num": 0,
                        "city_limit": "true" if city else "false",
                    },
                )
                results = payload.get("results") if isinstance(payload, dict) else None
                found = _baidu_best(results or [], name, city)
                if not found:
                    suggest_payload = await _baidu_get(
                        client,
                        {
                            "query": query,
                            "region": city or "全国",
                            "output": "json",
                            "ak": baidu_key,
                        },
                        url=BAIDU_PLACE_SUGGEST_URL,
                    )
                    items = (
                        suggest_payload.get("result")
                        if isinstance(suggest_payload, dict)
                        else None
                    )
                    found = _baidu_suggest_best(items or [], name, city)
            except Exception:
                found = None
            if found:
                found["note"] = f"{found.get('note') or '地图检索命中'}（关键字命中）"
                return found
    return None


async def _search_web(
    name: str, city: str, use_ai: bool = True, vllm_url: str = ""
) -> dict[str, Any] | None:
    """免 Key 搜索引擎降级链：百度 → 360 → 搜狗 → 神马 → 必应，AI 兜底抽取。"""
    result = await search_address_with_engines(
        name, city, use_ai=use_ai, vllm_url=vllm_url or None
    )
    return result if isinstance(result, dict) else None


async def _resolve_address(
    client: httpx.AsyncClient,
    name: str,
    city: str,
    amap_key: str,
    baidu_key: str,
    cache: dict[str, Any],
    force_refresh: bool,
    use_ai: bool = True,
    vllm_url: str = "",
) -> dict[str, Any]:
    cache_key = f"{city}::{name}"
    if not force_refresh:
        cached = cache.get(cache_key)
        # 旧版本缓存没有记录检索引擎，命中后重新走新的降级链更可靠
        if isinstance(cached, dict) and cached.get("address") and cached.get("engine"):
            return cached

    resolved: dict[str, Any] | None = None
    if amap_key:
        try:
            resolved = await _search_amap(client, name, city, amap_key)
        except Exception:
            resolved = None
    if resolved is None and baidu_key:
        try:
            resolved = await _search_baidu(client, name, city, baidu_key)
        except Exception:
            resolved = None
    if resolved is None:
        try:
            resolved = await _search_web(name, city, use_ai=use_ai, vllm_url=vllm_url)
        except Exception:
            resolved = None

    # 关键字命中：用分店关键字检索地图，命中同品牌同分店即采用其完整地址
    if not (resolved or {}).get("address"):
        try:
            keyword_hit = await _search_by_keywords(client, name, city, amap_key, baidu_key)
        except Exception:
            keyword_hit = None
        if keyword_hit:
            resolved = keyword_hit

    # 关键字也没命中的话，用门店名里的地名在城市内定位（如“官坡寺”）
    if not (resolved or {}).get("address"):
        try:
            locality = await _search_locality_by_name(
                client, name, city, amap_key, baidu_key
            )
        except Exception:
            locality = None
        if locality:
            resolved = locality

    if resolved and resolved.get("address"):
        # 名称兜底结果只到道路/地名，后续重跑仍优先尝试更完整的来源
        if resolved.get("engine") != "locality":
            cache[cache_key] = {
                key: value for key, value in resolved.items() if key != "engines_tried"
            }
        return resolved

    suggested = (resolved or {}).get("suggested_address") or ""
    if suggested and (
        not looks_like_address(suggested)
        or (city and not _belongs_to_city(suggested, city))
    ):
        suggested = ""
    return {
        "address": "",
        "source": "",
        "source_url": "",
        "confidence": "待核实",
        "provider": "",
        "engine": "",
        "note": "",
        "suggested_address": suggested,
    }


def _parse_clock(value: str, fallback: str) -> str:
    text = (value or "").strip()
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", text):
        return text
    return fallback


CLUSTER_WINDOW_MINUTES = 150
PHOTO_WINDOW_MINUTES = 25


def _road_key(name: str) -> str:
    """提取门店名里的道路/小区关键词，用于把同一条路上的门店聚成一类。"""
    match = re.search(
        r"([\u4e00-\u9fa5]{2,8}(?:大道|路|街|巷|道|小区|广场|大厦|市场))", name or ""
    )
    return match.group(1) if match else ""


def _cluster_store_names(names: list[str]) -> list[list[str]]:
    parent = {name: name for name in names}

    def find(value: str) -> str:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    def union(left: str, right: str) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            road_left, road_right = _road_key(left), _road_key(right)
            if road_left and road_left == road_right:
                union(left, right)
                continue
            if difflib.SequenceMatcher(None, left, right).ratio() >= 0.9:
                union(left, right)

    groups: dict[str, list[str]] = {}
    for name in names:
        groups.setdefault(find(name), []).append(name)
    return list(groups.values())


def _is_workday(day: date, holidays: set[str], makeup_workdays: set[str]) -> bool:
    """按 AI 联网核实到的节假日结果判断是否工作日。"""
    iso = day.isoformat()
    if iso in makeup_workdays:
        return True
    if iso in holidays:
        return False
    return day.weekday() < 5


def _executor_label(index: int) -> str:
    return f"执行人{chr(ord('A') + index)}" if index < 26 else f"执行人{index + 1}"


def _random_datetime(
    start_text: str,
    end_text: str,
    daily_start: str,
    daily_end: str,
    rng: random.Random,
    *,
    workdays_only: bool = False,
    holidays: set[str] | None = None,
    makeup_workdays: set[str] | None = None,
) -> datetime:
    try:
        start_date = datetime.strptime((start_text or "").strip(), "%Y-%m-%d").date()
        end_date = datetime.strptime((end_text or "").strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError("请设置正确的日期范围（格式：YYYY-MM-DD）") from exc
    if end_date < start_date:
        raise ValueError("结束日期不能早于开始日期")

    start_clock = datetime.strptime(_parse_clock(daily_start, "09:00"), "%H:%M").time()
    end_clock = datetime.strptime(_parse_clock(daily_end, "18:00"), "%H:%M").time()
    if end_clock <= start_clock:
        raise ValueError("每天的结束时间必须晚于开始时间")

    day = start_date + timedelta(days=rng.randint(0, (end_date - start_date).days))
    if workdays_only:
        holiday_set = holidays or set()
        makeup_set = makeup_workdays or set()
        workdays = [
            start_date + timedelta(days=offset)
            for offset in range((end_date - start_date).days + 1)
            if _is_workday(start_date + timedelta(days=offset), holiday_set, makeup_set)
        ]
        if not workdays:
            raise ValueError("日期范围内没有可用工作日，请调整日期范围或取消跳过工作日")
        day = rng.choice(workdays)
    span = int(
        (datetime.combine(day, end_clock) - datetime.combine(day, start_clock)).total_seconds()
    )
    return datetime.combine(day, start_clock) + timedelta(seconds=rng.randint(0, max(0, span)))


async def recognize_photo_roster(
    *,
    source_dir: str,
    city: str = "",
    date_start: str = "",
    date_end: str = "",
    daily_start: str = "09:00",
    daily_end: str = "18:00",
    amap_key: str = "",
    baidu_key: str = "",
    force_refresh: bool = False,
    use_ai: bool = True,
    vllm_url: str = "",
    executor_count: int = 1,
    skip_workdays: bool = False,
) -> dict[str, Any]:
    """识别目录内全部照片，按文件名核实门店地址，生成带随机时间的照片名单。"""
    global _AMAP_CALL_COUNT, _BAIDU_CALL_COUNT
    _AMAP_CALL_COUNT = 0
    _BAIDU_CALL_COUNT = 0
    photos = _scan_photos(source_dir)
    province_name, city_name = _split_region(city)
    inferred_city = ""
    inferred_province = ""
    if not city_name and not province_name:
        province_name, city_name = _region_from_path(source_dir)
        if city_name:
            inferred_city = city_name
        elif province_name:
            inferred_province = province_name
    # 城市级优先；只有省名时按省级范围检索
    region_name = city_name or province_name
    resolved_key = (
        (amap_key or "").strip() or _amap_key_from_env() or DEFAULT_AMAP_KEY
    )
    resolved_baidu_key = (
        (baidu_key or "").strip() or _baidu_key_from_env() or DEFAULT_BAIDU_KEY
    )

    grouped: dict[str, list[Path]] = {}
    source_root = Path((source_dir or "").strip())
    for path in photos:
        grouped.setdefault(_store_name_for_photo(path, source_root), []).append(path)

    cache = _load_cache()
    semaphore = asyncio.Semaphore(4)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        )
    }

    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:
        async def resolve(name: str) -> tuple[str, dict[str, Any]]:
            async with semaphore:
                return name, await _resolve_address(
                    client,
                    name,
                    region_name,
                    resolved_key,
                    resolved_baidu_key,
                    cache,
                    force_refresh,
                    use_ai=use_ai,
                    vllm_url=vllm_url,
                )

        resolved_pairs = await asyncio.gather(*(resolve(name) for name in grouped))
    _save_cache(cache)

    address_map = dict(resolved_pairs)
    # 地域范围只采用用户输入或目录名推断，不从搜索结果反推，避免单个错误结果导致地址被整体误删

    removed_foreign = 0
    if region_name:
        for store_name, info in list(address_map.items()):
            address = str(info.get("address") or "")
            if not address or _belongs_to_city(address, region_name):
                continue
            address_map[store_name] = {
                **info,
                "address": "",
                "confidence": "待核实",
                "note": f"检索到外地地址（{address}），已剔除",
                "suggested_address": "",
            }
            removed_foreign += 1

    _fill_missing_addresses(address_map)

    rng = random.Random()
    rows: list[dict[str, Any]] = []
    unresolved: list[str] = []

    # 勾选“跳过工作日”时，先让项目 AI 联网核实该日期范围内的法定节假日与调休上班日
    holidays: set[str] = set()
    makeup_workdays: set[str] = set()
    holiday_source = ""
    holiday_note = ""
    if skip_workdays:
        holiday_info = await ai_resolve_holidays(date_start, date_end, vllm_url=vllm_url)
        if holiday_info is None:
            holiday_source = "weekend_only"
            holiday_note = "AI 节假日查询不可用，仅跳过周末"
        else:
            holidays = set(holiday_info.get("holidays") or [])
            makeup_workdays = set(holiday_info.get("makeup_workdays") or [])
            holiday_source = "ai"
            holiday_note = str(holiday_info.get("note") or "")

    store_times: dict[str, datetime] = {}
    clusters = _cluster_store_names(sorted(grouped))
    for cluster in clusters:
        base = _random_datetime(
            date_start,
            date_end,
            daily_start,
            daily_end,
            rng,
            workdays_only=skip_workdays,
            holidays=holidays,
            makeup_workdays=makeup_workdays,
        )
        end_dt = datetime.combine(
            base.date(),
            datetime.strptime(_parse_clock(daily_end, "18:00"), "%H:%M").time(),
        )
        available = int(max(0, (end_dt - base).total_seconds() // 60))
        for name in cluster:
            offset = rng.randint(0, min(CLUSTER_WINDOW_MINUTES, available))
            store_times[name] = base + timedelta(minutes=offset)

    # 执行人按门店街区（cluster）分配，保证同一街区同一执行人，且各执行人照片数量尽量平均
    executor_total = max(1, int(executor_count))
    executor_labels = [_executor_label(index) for index in range(executor_total)]
    cluster_of = {
        name: index for index, cluster in enumerate(clusters) for name in cluster
    }
    cluster_load = [0] * executor_total
    cluster_executor: dict[int, str] = {}
    cluster_sizes = sorted(
        ((index, sum(len(grouped[name]) for name in cluster)) for index, cluster in enumerate(clusters)),
        key=lambda item: item[1],
        reverse=True,
    )
    for cluster_index, size in cluster_sizes:
        target = min(range(executor_total), key=lambda index: (cluster_load[index], index))
        cluster_executor[cluster_index] = executor_labels[target]
        cluster_load[target] += size

    name_executor = {
        store_name: cluster_executor.get(index, executor_labels[0])
        for store_name, index in cluster_of.items()
    }

    for name in sorted(grouped):
        info = address_map.get(name, {})
        address = _VAGUE_SUFFIX_RE.sub("", str(info.get("address") or "").strip())
        confidence = info.get("confidence") or "待核实"
        note = info.get("note") or ""
        if address and _INCOMPLETE_ADDRESS_RE.search(address):
            confidence = "待核实"
            hint = "仅有街道/地名，缺少门牌号"
            note = f"{note}；{hint}" if note else hint
        if not address and name not in unresolved:
            unresolved.append(name)
        store_time = store_times.get(name) or _random_datetime(
            date_start,
            date_end,
            daily_start,
            daily_end,
            rng,
            workdays_only=skip_workdays,
            holidays=holidays,
            makeup_workdays=makeup_workdays,
        )
        for path in grouped[name]:
            end_dt = datetime.combine(
                store_time.date(),
                datetime.strptime(_parse_clock(daily_end, "18:00"), "%H:%M").time(),
            )
            available = int(max(0, (end_dt - store_time).total_seconds() // 60))
            assigned = store_time + timedelta(
                minutes=rng.randint(0, min(PHOTO_WINDOW_MINUTES, available))
            )
            rows.append(
                {
                    "name": name,
                    "address": address,
                    "time": assigned.strftime("%Y-%m-%d %H:%M:%S"),
                    "file_name": path.stem,
                    "executor": name_executor.get(name, executor_labels[0]),
                    "source": info.get("source") or "",
                    "source_url": info.get("source_url") or "",
                    "confidence": confidence,
                    "engine": info.get("engine") or "",
                    "note": note,
                    "ai_used": bool(info.get("ai_used")),
                    "suggested_address": info.get("suggested_address") or "",
                }
            )

    rows.sort(key=lambda item: item["file_name"])
    engine_counts: dict[str, int] = {}
    for row in rows:
        engine = row.get("engine") or ""
        if engine:
            engine_counts[engine] = engine_counts.get(engine, 0) + 1
    return {
        "success": True,
        "rows": rows,
        "photo_count": len(photos),
        "store_count": len(grouped),
        "unresolved": unresolved,
        "unresolved_count": len(unresolved),
        "city": city_name,
        "province": province_name,
        "region": region_name,
        "scope": "province" if province_name and not city_name else ("city" if city_name else ""),
        "inferred_city": inferred_city,
        "inferred_province": inferred_province,
        "executor_count": executor_total,
        "skip_workdays": skip_workdays,
        "holiday_source": holiday_source,
        "holiday_dates": sorted(holidays),
        "holiday_note": holiday_note,
        "removed_foreign": removed_foreign,
        "provider": "amap+engines+ai" if resolved_key else "engines+ai",
        "engine_counts": engine_counts,
        "engines": ["baidu", "360", "sogou", "shenma", "bing"],
        "ai_used_count": sum(1 for row in rows if row.get("ai_used")),
        "ai_suggested_count": sum(1 for row in rows if row.get("suggested_address")),
        "amap_quota_exhausted": _AMAP_QUOTA_EXHAUSTED,
        "amap_calls": _AMAP_CALL_COUNT,
        "baidu_calls": _BAIDU_CALL_COUNT,
        "baidu_disabled": _BAIDU_DISABLED,
    }


def export_photo_roster(rows: list[dict[str, Any]], output_path: str) -> dict[str, Any]:
    """把识别结果导出为“名称/地址/时间/文件名称”四列的 Excel 名单。"""
    if not rows:
        raise ValueError("名单为空，无法导出")

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    except ImportError as exc:  # pragma: no cover
        raise ValueError("导出 Excel 需要安装 openpyxl") from exc

    target = Path((output_path or "").strip())
    if not target.suffix:
        target = target.with_suffix(".xlsx")
    if target.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("名单只支持导出为 xlsx 文件")
    if not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"

    headers = ("名称", "地址", "时间", "文件名称", "执行人", "核实状态")
    sheet.append(list(headers))
    header_font = Font(name="宋体", size=11, bold=True)
    body_font = Font(name="宋体", size=11)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for column, width in zip("ABCDEF", (33.6, 50.5, 27.4, 35.3, 14.0, 18.0)):
        sheet.column_dimensions[column].width = width
    for cell in sheet[1]:
        cell.font = header_font
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.fill = PatternFill("solid", start_color="F2F2F2")

    for row in rows:
        address = str(row.get("address") or "").strip()
        suggested = str(row.get("suggested_address") or "").strip()
        if address:
            status = str(row.get("confidence") or "已核实")
        elif suggested:
            status = "AI建议，待核实"
        else:
            status = "未找到"
        sheet.append(
            [
                str(row.get("name") or ""),
                address or suggested,
                str(row.get("time") or ""),
                str(row.get("file_name") or ""),
                str(row.get("executor") or ""),
                status,
            ]
        )
        for cell in sheet[sheet.max_row]:
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(vertical="center", wrap_text=True)

    for index in range(2, sheet.max_row + 1):
        value = sheet.cell(index, 3).value
        try:
            parsed = datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
            sheet.cell(index, 3).value = parsed
            sheet.cell(index, 3).number_format = "yyyy-mm-dd hh:mm:ss"
        except ValueError:
            sheet.cell(index, 3).number_format = "@"

    sheet.freeze_panes = "A2"
    try:
        workbook.save(target)
    except (PermissionError, OSError) as exc:
        # 文件被 Excel 占用或目录不可写时，退回到应用数据目录，确保用户能拿到文件
        fallback_dir = ensure_data_dir("photo_rosters")
        fallback = fallback_dir / (target.stem + ".xlsx")
        try:
            workbook.save(fallback)
        except OSError as fallback_exc:
            raise ValueError(f"导出失败：{exc}；备用路径也写入失败：{fallback_exc}") from fallback_exc
        return {
            "success": True,
            "output_path": str(fallback),
            "count": len(rows),
            "note": f"原路径无法写入（可能文件正被 Excel 打开），已改存到 {fallback}",
        }
    return {"success": True, "output_path": str(target), "count": len(rows), "note": ""}
