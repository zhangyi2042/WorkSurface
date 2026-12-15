from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas

try:
    import openpyxl
except Exception:  # pragma: no cover - 运行环境缺少 openpyxl 时给出明确提示
    openpyxl = None


PAGE_WIDTH = 595.92
PAGE_HEIGHT = 841.92
SUPPORTED_EXTENSIONS = {".xlsx", ".xlsm", ".csv"}
MAX_SCAN_FILES = 200

# 四种品牌模板：配色、封面标题、页面顺序与文案均按参考 PDF 还原
BRAND_TEMPLATES: dict[str, dict[str, Any]] = {
    "guanan": {
        "id": "guanan",
        "name": "冠安祺楚",
        "subtitle": "红 · 任务完成量核定",
        "color": "#C0392B",
        "soft": "#FBEAE8",
        "cover_title": "任务完成量核定报告",
        "cover_style": "guanan",
        "page_order": ["distribution", "weekly", "daily"],
        "titles": {
            "distribution": "问卷调研指标分布",
            "weekly": "问卷周度统计数据",
            "daily": "问卷日度统计数据",
        },
        "overviews": {
            "distribution": "问卷调研指标分布概览",
            "weekly": "问卷周度统计概览",
            "daily": "",
        },
        "chart_colors": ["#E8524A", "#7C4DFF", "#3EC9A7", "#F2A93B", "#4A90D9", "#B0B7C3"],
    },
    "shuyi": {
        "id": "shuyi",
        "name": "书弈",
        "subtitle": "绿 · 任务成果汇报",
        "color": "#1F7A4D",
        "soft": "#E9F4EE",
        "cover_title": "任务成果报告",
        "cover_style": "shuyi",
        "page_order": ["distribution", "weekly", "daily"],
        "titles": {
            "distribution": "问卷调研数据分布",
            "weekly": "问卷调研周报表",
            "daily": "问卷调研日报表",
        },
        "overviews": {
            "distribution": "问卷调研数据分布综述",
            "weekly": "问卷调研周报表综述",
            "daily": "",
        },
        "chart_colors": ["#1F7A4D", "#E8A33D", "#6FBF9B", "#4A90D9", "#C0554D", "#9AA5B1"],
    },
    "fumingchi": {
        "id": "fumingchi",
        "name": "富明驰",
        "subtitle": "默认 · 工作量结论",
        "color": "#2F80ED",
        "soft": "#EAF3FE",
        "cover_title": "工作量结论报告",
        "cover_style": "fumingchi",
        "page_order": ["weekly", "daily", "distribution"],
        "titles": {
            "distribution": "问卷调研分布",
            "weekly": "问卷调研周统计",
            "daily": "问卷调研日统计",
        },
        "overviews": {
            "distribution": "问卷调研分布综述",
            "weekly": "问卷调研周统计综述",
            "daily": "",
        },
        "chart_colors": ["#2F80ED", "#56CCF2", "#27AE60", "#F2994A", "#9B51E0", "#B0B7C3"],
    },
    "yuguo": {
        "id": "yuguo",
        "name": "榆果",
        "subtitle": "蓝 · 项目运营简报",
        "color": "#4A9FD8",
        "soft": "#EAF5FC",
        "cover_title": "项目运营简报",
        "cover_style": "yuguo",
        "page_order": ["weekly", "distribution", "daily"],
        "titles": {
            "distribution": "问卷调研样本分布",
            "weekly": "问卷调研按周汇总",
            "daily": "问卷调研按日汇总",
        },
        "overviews": {
            "distribution": "问卷调研样本分布分析",
            "weekly": "问卷调研周汇总分析",
            "daily": "",
        },
        "chart_colors": ["#4A9FD8", "#6FCF97", "#9B7EDE", "#F2994A", "#56CCF2", "#B0B7C3"],
    },
}

TEMPLATE_ORDER = ["guanan", "shuyi", "fumingchi", "yuguo"]


def list_template_meta() -> list[dict[str, Any]]:
    return [
        {
            "id": brand["id"],
            "name": brand["name"],
            "subtitle": brand["subtitle"],
            "color": brand["color"],
            "cover_title": brand["cover_title"],
        }
        for brand in (BRAND_TEMPLATES[key] for key in TEMPLATE_ORDER)
    ]


def _brand(template_id: str) -> dict[str, Any]:
    brand = BRAND_TEMPLATES.get(str(template_id or "").strip())
    if brand is None:
        raise ValueError("请选择有效的报告模板")
    return brand


# ---------------------------------------------------------------- 数据读取

HEADER_ALIASES: dict[str, list[str]] = {
    "date": ["拜访日期", "服务日期", "问卷日期", "提交日期", "日期"],
    "specialist": ["服务专员", "推广专员", "服务人员", "专员", "代表"],
    "region": ["负责区域", "区域", "地区", "省份"],
    "subject": ["服务主体", "服务商", "执行主体", "主体", "公司"],
    "product": ["通用名", "产品名称", "品种", "产品"],
    "manufacturer": ["生产厂商", "厂商", "厂家"],
    "hospital": ["名称", "医院名称", "机构名称", "医院", "客户名称"],
    "hospital_type": ["类型", "医院类型", "机构类型", "等级"],
    "department": ["科室", "部门"],
    "content": ["服务内容", "拜访内容", "沟通内容", "内容", "备注"],
}


def _normalize_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().lower())


def _match_header_columns(cells: Iterable[Any]) -> dict[str, int]:
    normalized = [_normalize_header(cell) for cell in cells]
    mapping: dict[str, int] = {}
    for field, aliases in HEADER_ALIASES.items():
        alias_set = {_normalize_header(alias) for alias in aliases}
        for index, header in enumerate(normalized):
            if header in alias_set and field not in mapping:
                mapping[field] = index
                break
    return mapping


def _find_header_row(rows: list[list[Any]]) -> tuple[int, dict[str, int]] | tuple[None, dict[str, int]]:
    best_index: Optional[int] = None
    best_mapping: dict[str, int] = {}
    for index, row in enumerate(rows[:12]):
        mapping = _match_header_columns(row)
        if len(mapping) > len(best_mapping):
            best_index = index
            best_mapping = mapping
        if len(mapping) >= 5:
            return index, mapping
    if len(best_mapping) >= 2:
        return best_index, best_mapping
    return None, {}


def _read_csv_rows(path: Path) -> list[list[Any]]:
    raw = path.read_bytes()
    text: Optional[str] = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text))
    return [list(row) for row in reader]


def _read_xlsx_rows(path: Path) -> list[list[Any]]:
    if openpyxl is None:
        raise ValueError("缺少 openpyxl 依赖，无法读取 Excel 文件")
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for worksheet in workbook.worksheets:
            rows: list[list[Any]] = []
            for row in worksheet.iter_rows(values_only=True):
                if row is None:
                    continue
                if all(cell is None or str(cell).strip() == "" for cell in row):
                    continue
                rows.append(list(row))
                if len(rows) >= 200000:
                    break
            if rows:
                return rows
    finally:
        workbook.close()
    return []


def _read_table_rows(path: Path) -> list[list[Any]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _read_csv_rows(path)
    return _read_xlsx_rows(path)


def _parse_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        serial = float(value)
        if 20000 <= serial <= 80000:
            return date(1899, 12, 30) + timedelta(days=serial)
        return None
    text = str(value).strip()
    if not text:
        return None
    matched = re.search(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", text)
    if matched:
        try:
            return date(int(matched.group(1)), int(matched.group(2)), int(matched.group(3)))
        except ValueError:
            return None
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


@dataclass
class VisitRecord:
    date: Optional[date]
    specialist: str
    subject: str
    product: str
    hospital: str
    hospital_type: str
    department: str
    content: str
    source_file: str
    # 来源文件名是否被业务标记为无效（前缀含 无效报告/作废 等）
    file_invalid: bool = False

    @property
    def is_valid(self) -> bool:
        return not self.file_invalid and self.date is not None and bool(self.hospital or self.content)


# 文件名中出现以下任一标记时，视为业务上标记为"无效/作废"的原始数据，跳过不计入统计
_INVALID_FILE_TOKENS = ("无效报告", "无效", "作废", "废弃", "丢弃", "不要", "测试数据")


def _is_invalid_marked_file(path: Path) -> bool:
    stem = path.stem.lower()
    return any(token.lower() in stem for token in _INVALID_FILE_TOKENS)


def _iter_data_files(directory: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        if path.name.startswith("~$"):
            continue
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        files.append(path)
        if len(files) >= MAX_SCAN_FILES:
            break
    return files


def _resolve_directory(path_value: str) -> Path:
    cleaned = str(path_value or "").strip().strip('"')
    if not cleaned:
        raise ValueError("请先选择原始问卷报告数据存放路径")
    directory = Path(cleaned).expanduser()
    if not directory.exists():
        raise ValueError("指定的数据路径不存在，请重新选择")
    if not directory.is_dir():
        raise ValueError("指定路径不是文件夹，请选择数据存放目录")
    return directory


def _rows_to_records(path: Path, rows: list[list[Any]]) -> tuple[list[VisitRecord], int]:
    header_index, mapping = _find_header_row(rows)
    if header_index is None or "date" not in mapping:
        return [], 0
    records: list[VisitRecord] = []
    data_rows = rows[header_index + 1 :]
    file_invalid = _is_invalid_marked_file(path)

    def cell(row: list[Any], field: str) -> str:
        index = mapping.get(field)
        if index is None or index >= len(row):
            return ""
        return _clean_text(row[index])

    for row in data_rows:
        if not row or all(cell_value is None or str(cell_value).strip() == "" for cell_value in row):
            continue
        record = VisitRecord(
            date=_parse_date(row[mapping["date"]]) if mapping["date"] < len(row) else None,
            specialist=cell(row, "specialist"),
            subject=cell(row, "subject"),
            product=cell(row, "product"),
            hospital=cell(row, "hospital"),
            hospital_type=cell(row, "hospital_type"),
            department=cell(row, "department"),
            content=cell(row, "content"),
            source_file=path.name,
            file_invalid=file_invalid,
        )
        records.append(record)
    return records, len(data_rows)


def scan_directory(path_value: str) -> dict[str, Any]:
    directory = _resolve_directory(path_value)
    files: list[dict[str, Any]] = []
    subtotal = 0
    for path in _iter_data_files(directory):
        try:
            rows = _read_table_rows(path)
        except Exception as exc:
            files.append({"name": path.name, "path": str(path), "rows": 0, "error": str(exc)})
            continue
        records, _ = _rows_to_records(path, rows)
        count = len(records)
        mode = "visit"
        if count == 0:
            # 无日期列的问卷明细：按多题目作答识别行数
            survey_header, survey_headers = _find_survey_header(rows)
            if survey_header is not None:
                survey_records, _ = _parse_survey_table(rows, survey_header, survey_headers)
                count = len(survey_records)
                mode = "survey"
        files.append({"name": path.name, "path": str(path), "rows": count, "mode": mode})
        subtotal += count
    return {"dir": str(directory), "files": files, "total_files": len(files), "total_rows": subtotal}


# ---------------------------------------------------------------- 统计分析


def _date_range(start: date, end: date, limit_days: int = 400) -> list[date]:
    days: list[date] = []
    current = start
    while current <= end and len(days) < limit_days:
        days.append(current)
        current += timedelta(days=1)
    return days


def _week_key(value: date) -> tuple[int, int]:
    iso = value.isocalendar()
    return int(iso[0]), int(iso[1])


def _distribution_items(records: list[VisitRecord], denominator: int) -> list[dict[str, Any]]:
    counter: Counter[str] = Counter()
    for record in records:
        label = record.hospital_type or record.department or "大众"
        counter[label] += 1
    total = denominator or sum(counter.values()) or 1
    items = [
        {
            "label": label,
            "count": count,
            "percent": round(count * 100.0 / total, 2),
        }
        for label, count in counter.most_common()
    ]
    return items


def _most_common(values: Iterable[str]) -> str:
    counter = Counter(value for value in values if value)
    if not counter:
        return ""
    return counter.most_common(1)[0][0]


def _format_date(value: Optional[date]) -> str:
    return value.isoformat() if value else ""


# ---------------------------------------------------------------- 问卷型原始数据（无日期、多题目作答）

SURVEY_ID_HEADERS = ("序号", "编号", "答卷编号", "id")
SURVEY_COLLECTOR_HEADERS = ("采集人", "访问员", "调查员", "录入人", "执行人", "调研员")
SURVEY_DATE_HEADERS = ("采集时间", "提交时间", "填写时间", "创建时间", "日期", "答题时间")
# 仅匹配明确的元数据列，避免“用药时长”“患病类型”等题目被误判为元数据
SURVEY_META_HEADERS = (
    "提交时间",
    "填写时间",
    "创建时间",
    "采集时间",
    "采集平台",
    "采集设备",
    "答题时长",
    "开始时间",
    "结束时间",
    "ip",
    "手机",
    "电话",
    "备注",
    "地址",
    "定位",
)
SURVEY_META_EXACT = {"序号", "编号", "答卷编号", "id", "日期"}


def _looks_like_question(header: str) -> bool:
    text = _clean_text(header)
    if not text:
        return False
    return "？" in text or "?" in text or "您" in text or len(text) >= 8


def _find_survey_header(rows: list[list[Any]]) -> tuple[Optional[int], list[str]]:
    for index, row in enumerate(rows[:12]):
        headers = [_clean_text(cell) for cell in row]
        non_empty = [header for header in headers if header]
        questions = [header for header in non_empty if _looks_like_question(header)]
        if len(non_empty) >= 3 and len(questions) >= 2:
            return index, headers
    return None, []


def _answer_text(value: Any) -> str:
    text = _clean_text(value)
    if not text or text in {"-", "--", "—", "/", "未填写", "无"}:
        return ""
    return text


def _pick_column(headers: list[str], keywords: tuple[str, ...]) -> Optional[int]:
    for index, header in enumerate(headers):
        lowered = header.lower()
        if any(keyword.lower() in lowered for keyword in keywords):
            return index
    return None


@dataclass
class SurveyRecord:
    answers: dict[int, str]
    collector: str
    date: Optional[date] = None
    # 来源文件名是否被业务标记为无效（前缀含 无效报告/作废 等）
    file_invalid: bool = False

    @property
    def answered_count(self) -> int:
        return len(self.answers)


def _parse_survey_table(
    rows: list[list[Any]],
    header_index: int,
    headers: list[str],
    file_invalid: bool = False,
) -> tuple[list[SurveyRecord], list[int]]:
    collector_index = _pick_column(headers, SURVEY_COLLECTOR_HEADERS)
    id_index = _pick_column(headers, SURVEY_ID_HEADERS)
    date_index = _pick_column(headers, SURVEY_DATE_HEADERS)
    meta_indexes = {
        index
        for index, header in enumerate(headers)
        if header
        and (
            header.lower() in SURVEY_META_EXACT
            or any(keyword in header.lower() for keyword in SURVEY_META_HEADERS)
        )
    }
    question_indexes = [
        index
        for index, header in enumerate(headers)
        if header and index not in meta_indexes and index != collector_index and index != id_index
    ]
    records: list[SurveyRecord] = []
    for row in rows[header_index + 1 :]:
        if not row or all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        answers: dict[int, str] = {}
        for index in question_indexes:
            if index >= len(row):
                continue
            value = _answer_text(row[index])
            if value:
                answers[index] = value
        if not answers:
            continue
        collector = (
            _clean_text(row[collector_index])
            if collector_index is not None and collector_index < len(row)
            else ""
        )
        records.append(
            SurveyRecord(
                answers=answers,
                collector=collector,
                date=_parse_date(row[date_index]) if date_index is not None and date_index < len(row) else None,
                file_invalid=file_invalid,
            )
        )
    return records, question_indexes


def _shorten(text: str, limit: int = 20) -> str:
    value = str(text or "")
    return value if len(value) <= limit else f"{value[:limit]}…"


def _clean_question_label(question: str) -> str:
    """去掉题目标题末尾的空括号，便于在图表中展示。"""
    return re.sub(r"[（(]\s*[)）]\s*$", "", _clean_text(question)).strip()


def _summarize_survey_questions(
    headers: list[str],
    question_indexes: list[int],
    records: list[SurveyRecord],
) -> list[dict[str, Any]]:
    questions: list[dict[str, Any]] = []
    for index in question_indexes:
        counter: Counter[str] = Counter(
            record.answers.get(index, "") for record in records if record.answers.get(index)
        )
        if not counter:
            continue
        answered = sum(counter.values())
        options = [
            {
                "label": label,
                "count": count,
                "percent": round(count * 100.0 / answered, 2) if answered else 0.0,
            }
            for label, count in counter.most_common()
        ]
        questions.append(
            {
                "question": headers[index],
                "question_label": _clean_question_label(headers[index]),
                "answered": answered,
                "options": options,
                "top_label": options[0]["label"],
                "top_percent": options[0]["percent"],
            }
        )
    return questions


# 文件名开头的无效标记（带分隔符形式），用于在 product 推断时清除前缀
_INVALID_PREFIX_PATTERN = re.compile(
    r"^(?:无效报告|无效|作废|废弃|丢弃|不要|测试数据)[-_\s]*"
)


def _guess_product_name(files: list[Path]) -> str:
    for path in files:
        if _is_invalid_marked_file(path):
            continue
        stem = path.stem
        stem = _INVALID_PREFIX_PATTERN.sub("", stem)
        for marker in ("患者", "调研", "问卷", "明细"):
            if marker in stem:
                stem = stem.split(marker)[0]
        stem = stem.strip(" -_")
        if stem:
            return stem
    return ""


def _analyze_survey(
    directory: Path,
    files: list[Path],
    brand: dict[str, Any],
    report_mode: str = "survey",
    respondent_type: str = "大众",
) -> dict[str, Any]:
    all_records: list[SurveyRecord] = []
    file_rows: list[dict[str, Any]] = []
    headers_ref: list[str] = []
    question_indexes: list[int] = []
    for path in files:
        rows = _read_table_rows(path)
        header_index, headers = _find_survey_header(rows)
        if header_index is None:
            file_rows.append({"name": path.name, "rows": 0})
            continue
        file_invalid = _is_invalid_marked_file(path)
        records, current_questions = _parse_survey_table(rows, header_index, headers, file_invalid=file_invalid)
        all_records.extend(records)
        file_rows.append({"name": path.name, "rows": len(records)})
        if not headers_ref:
            headers_ref = headers
            question_indexes = current_questions
    if not all_records:
        raise ValueError("未在数据文件中识别到有效的问卷作答行")

    total = len(all_records)
    question_count = len(question_indexes)
    minimum_answers = max(1, math.ceil(question_count * 0.5))
    valid = sum(
        1
        for record in all_records
        if not record.file_invalid and record.answered_count >= minimum_answers
    )
    invalid = total - valid
    efficiency = round(valid * 100.0 / total, 1) if total else 0.0

    questions = _summarize_survey_questions(headers_ref, question_indexes, all_records)

    def _question_priority(item: dict[str, Any]) -> int:
        text = item.get("question", "")
        if "整体满意度" in text:
            return 100
        if "满意度" in text:
            return 95
        if "推荐" in text:
            return 85
        if "总体" in text or "整体" in text:
            return 75
        if "评价" in text:
            return 65
        return 0

    key_question = max(questions, key=_question_priority) if questions else None
    if key_question is not None and _question_priority(key_question) == 0:
        key_question = questions[-1]
    distribution = list(key_question["options"]) if key_question else (
        list(questions[0]["options"]) if questions else []
    )

    # 满意度题目按“非常满意→非常不满意”的业务顺序展示，其余题目按占比降序
    if key_question and "满意度" in key_question["question"]:
        def _order_rank(item: dict[str, Any]) -> int:
            label = str(item.get("label") or "")
            if "非常不满意" in label:
                return 7
            if "比较不满意" in label:
                return 5
            if "不太满意" in label:
                return 4
            if "不满意" in label:
                return 6
            if "非常满意" in label:
                return 0
            if "比较满意" in label:
                return 1
            if label.strip() == "满意":
                return 2
            if "一般" in label:
                return 3
            return 9

        distribution = sorted(distribution, key=_order_rank)

    collectors = sorted({record.collector for record in all_records if record.collector})

    dated = sorted(record.date for record in all_records if record.date is not None)
    start = dated[0] if dated else None
    end = dated[-1] if dated else None
    weekly: list[dict[str, Any]] = []
    daily: list[dict[str, Any]] = []
    peak_week = None
    valley_week = None
    peak_day = None
    if start and end:
        week_counts: Counter[tuple[int, int]] = Counter()
        for day in dated:
            week_counts[_week_key(day)] += 1
        week_keys: list[tuple[int, int]] = []
        seen_weeks: set[tuple[int, int]] = set()
        for day in _date_range(start, end):
            weekday = _week_key(day)
            if weekday not in seen_weeks:
                seen_weeks.add(weekday)
                week_keys.append(weekday)
        weekly = [
            {
                "key": f"{year}-W{week:02d}",
                "label": f"第{week}周",
                "count": week_counts.get((year, week), 0),
            }
            for year, week in week_keys
        ]

        day_counts: Counter[date] = Counter(record.date for record in all_records if record.date)
        daily = [
            {
                "date": day.isoformat(),
                "label": day.strftime("%m-%d"),
                "count": day_counts.get(day, 0),
            }
            for day in _date_range(start, end)
        ]
        active_weeks = [item for item in weekly if item["count"] > 0]
        peak_week = max(active_weeks, key=lambda item: item["count"]) if active_weeks else None
        valley_week = min(active_weeks, key=lambda item: item["count"]) if active_weeks else None
        active_days = [item for item in daily if item["count"] > 0]
        peak_day = max(active_days, key=lambda item: item["count"]) if active_days else None

    if report_mode == "visit":
        distribution_lines, weekly_lines = _build_visit_copy(
            valid,
            distribution,
            start,
            end,
            len(collectors),
            total,
            invalid,
            peak_week,
            valley_week,
        )
    else:
        distribution = [{"label": respondent_type, "count": valid or total, "percent": 100.0}]
        distribution_lines, weekly_lines = _build_survey_copy(
            valid,
            respondent_type,
            start,
            end,
            len(collectors),
            total,
            invalid,
            peak_week,
            valley_week,
        )

    product = _guess_product_name(files)
    return {
        "dir": str(directory),
        "template": brand["id"],
        "template_name": brand["name"],
        "mode": report_mode,
        "native_mode": "survey",
        "files": file_rows,
        "total_files": len(file_rows),
        "total_rows": total,
        "total": total,
        "valid": valid,
        "invalid": invalid,
        "efficiency": efficiency,
        "date_start": _format_date(start),
        "date_end": _format_date(end),
        "span_days": len(daily),
        "specialist_count": len(collectors),
        "collector_count": len(collectors),
        "distribution": distribution,
        "weekly": weekly,
        "daily": daily,
        "peak_week": peak_week,
        "valley_week": valley_week,
        "peak_day": peak_day,
        "narratives": {
            "distribution": distribution_lines,
            "weekly": weekly_lines,
            "daily": [],
        },
        "meta": {
            "report_title": brand["cover_title"],
            "project_name": directory.name,
            "product": product,
            "subject": "",
            "source": directory.name,
            "period_text": f"{_format_date(start)} ~ {_format_date(end)}" if start and end else "",
        },
    }


def analyze_directory(
    path_value: str,
    template_id: str = "fumingchi",
    data_type: str = "auto",
    respondent_type: str = "大众",
) -> dict[str, Any]:
    brand = _brand(template_id)
    directory = _resolve_directory(path_value)
    files = _iter_data_files(directory)
    if not files:
        raise ValueError("该目录下未找到可读取的 Excel 或 CSV 数据文件")
    requested_type = _normalize_report_type(data_type)
    respondent = _normalize_respondent(respondent_type)

    # 根据首个可读文件的表头判断数据结构：含日期列按拜访明细，多题目作答按问卷明细
    for path in files:
        rows = _read_table_rows(path)
        if not rows:
            continue
        _, mapping = _find_header_row(rows)
        if "date" in mapping:
            report_mode = "visit" if requested_type == "auto" else requested_type
            return _analyze_visit(directory, files, brand, report_mode, respondent)
        survey_header, _ = _find_survey_header(rows)
        if survey_header is not None:
            report_mode = "survey" if requested_type == "auto" else requested_type
            return _analyze_survey(directory, files, brand, report_mode, respondent)
        break

    raise ValueError(
        "未识别到可分析的数据结构，请确认数据包含“拜访日期”列，或多题目作答的问卷表头"
    )


REPORT_TYPES = ("visit", "survey")
RESPONDENT_TYPES = ("大众", "患者", "医生")


def _normalize_report_type(value: str) -> str:
    cleaned = str(value or "auto").strip().lower()
    if cleaned not in ("auto",) + REPORT_TYPES:
        raise ValueError("数据类型仅支持拜访类或调研类")
    return cleaned


def _normalize_respondent(value: str) -> str:
    cleaned = str(value or "").strip()
    return cleaned if cleaned in RESPONDENT_TYPES else "大众"


def _build_visit_copy(
    valid: int,
    distribution: list[dict[str, Any]],
    start: Optional[date],
    end: Optional[date],
    specialist_count: int,
    total: int,
    invalid: int,
    peak_week: Optional[dict[str, Any]],
    valley_week: Optional[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    distribution_lines: list[str] = [f"任务拜访有效样本数：{valid} 份。"]
    for item in distribution:
        distribution_lines.append(
            f"拜访（{item['label']}）占比为 {item['percent']:.2f}%。"
        )
    weekly_lines: list[str] = []
    if start and end:
        weekly_lines.append(f"该任务拜访数据起始时间：{_format_date(start)} 起至 {_format_date(end)} 止。")
        weekly_lines.append(
            f"负责该品种的推广专员总数 {specialist_count} 人，累计完成拜访 {total} 次，"
            f"其中有效拜访 {valid} 次，无效拜访 {invalid} 次。"
        )
        if peak_week and valley_week:
            weekly_lines.append(
                f"其中：{peak_week['label']}为拜访峰值周 {peak_week['count']} 次，"
                f"{valley_week['label']}为拜访谷值周 {valley_week['count']} 次。"
            )
    return distribution_lines, weekly_lines


def _build_survey_copy(
    valid: int,
    respondent_type: str,
    start: Optional[date],
    end: Optional[date],
    specialist_count: int,
    total: int,
    invalid: int,
    peak_week: Optional[dict[str, Any]],
    valley_week: Optional[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    distribution_lines: list[str] = [
        f"任务调研有效样本数：{valid} 份。",
        f"调研对象（{respondent_type}）占比为 100.00%。",
    ]
    weekly_lines: list[str] = []
    if start and end:
        weekly_lines.append(f"该任务调研数据起始时间：{_format_date(start)} 起至 {_format_date(end)} 止。")
        weekly_lines.append(
            f"参与本次调研的采集人总数 {specialist_count} 人，累计回收问卷 {total} 份，"
            f"其中有效问卷 {valid} 份，无效问卷 {invalid} 份。"
        )
        if peak_week and valley_week:
            weekly_lines.append(
                f"其中：{peak_week['label']}为调研峰值周 {peak_week['count']} 份，"
                f"{valley_week['label']}为调研谷值周 {valley_week['count']} 份。"
            )
    return distribution_lines, weekly_lines


def _analyze_visit(
    directory: Path,
    files: list[Path],
    brand: dict[str, Any],
    report_mode: str = "visit",
    respondent_type: str = "大众",
) -> dict[str, Any]:
    records: list[VisitRecord] = []
    file_rows: list[dict[str, Any]] = []
    for path in files:
        rows = _read_table_rows(path)
        file_records, _ = _rows_to_records(path, rows)
        records.extend(file_records)
        file_rows.append({"name": path.name, "rows": len(file_records)})

    if not records:
        raise ValueError("未在数据文件中识别到有效的数据行，请检查表头是否包含“拜访日期”等字段")

    total = len(records)
    valid_records = [record for record in records if record.is_valid]
    valid = len(valid_records)
    invalid = total - valid
    efficiency = round(valid * 100.0 / total, 1) if total else 0.0

    dated_records = [record for record in records if record.date is not None]
    dates = sorted(record.date for record in dated_records if record.date is not None)
    start = dates[0] if dates else None
    end = dates[-1] if dates else None

    distribution = _distribution_items(records, valid or total)

    weekly: list[dict[str, Any]] = []
    daily: list[dict[str, Any]] = []
    if start and end:
        week_counts: Counter[tuple[int, int]] = Counter()
        for record in dated_records:
            week_counts[_week_key(record.date)] += 1  # type: ignore[arg-type]
        week_keys: list[tuple[int, int]] = []
        seen_weeks: set[tuple[int, int]] = set()
        for day in _date_range(start, end):
            key = _week_key(day)
            if key not in seen_weeks:
                seen_weeks.add(key)
                week_keys.append(key)
        weekly = [
            {
                "key": f"{year}-W{week:02d}",
                "label": f"第{week}周",
                "count": week_counts.get((year, week), 0),
            }
            for year, week in week_keys
        ]

        day_counts: Counter[date] = Counter(record.date for record in dated_records if record.date)
        daily = [
            {
                "date": day.isoformat(),
                "label": day.strftime("%m-%d"),
                "count": day_counts.get(day, 0),
            }
            for day in _date_range(start, end)
        ]

    active_weeks = [item for item in weekly if item["count"] > 0]
    peak_week = max(active_weeks, key=lambda item: item["count"]) if active_weeks else None
    valley_week = min(active_weeks, key=lambda item: item["count"]) if active_weeks else None
    active_days = [item for item in daily if item["count"] > 0]
    peak_day = max(active_days, key=lambda item: item["count"]) if active_days else None

    specialists = sorted({record.specialist for record in records if record.specialist})
    subjects = [record.subject for record in records if record.subject]
    products = [record.product for record in records if record.product]

    subject = _most_common(subjects)
    product = _most_common(products)
    project_name = directory.name
    period_text = f"{_format_date(start)} ~ {_format_date(end)}" if start and end else ""

    if report_mode == "survey":
        distribution = [{"label": respondent_type, "count": valid or total, "percent": 100.0}]
        distribution_lines, weekly_lines = _build_survey_copy(
            valid,
            respondent_type,
            start,
            end,
            len(specialists),
            total,
            invalid,
            peak_week,
            valley_week,
        )
    else:
        distribution_lines, weekly_lines = _build_visit_copy(
            valid,
            distribution,
            start,
            end,
            len(specialists),
            total,
            invalid,
            peak_week,
            valley_week,
        )
    daily_lines: list[str] = []

    return {
        "dir": str(directory),
        "template": brand["id"],
        "template_name": brand["name"],
        "mode": report_mode,
        "native_mode": "visit",
        "files": file_rows,
        "total_files": len(file_rows),
        "total_rows": total,
        "total": total,
        "valid": valid,
        "invalid": invalid,
        "efficiency": efficiency,
        "date_start": _format_date(start),
        "date_end": _format_date(end),
        "span_days": len(daily),
        "specialist_count": len(specialists),
        "distribution": distribution,
        "weekly": weekly,
        "daily": daily,
        "peak_week": peak_week,
        "valley_week": valley_week,
        "peak_day": peak_day,
        "narratives": {
            "distribution": distribution_lines,
            "weekly": weekly_lines,
            "daily": daily_lines,
        },
        "meta": {
            "report_title": brand["cover_title"],
            "project_name": project_name,
            "product": product,
            "subject": subject,
            "source": subject or directory.name,
            "period_text": period_text,
        },
    }


# ---------------------------------------------------------------- PDF 字体


_FONTS_READY = False
FONT_BODY = "Helvetica"
FONT_BOLD = "Helvetica-Bold"
FONT_SERIF = "Helvetica"


def _register_font(name: str, path: str, subfont_index: Optional[int] = None) -> bool:
    candidate = Path(path)
    if not candidate.exists():
        return False
    try:
        if subfont_index is None:
            pdfmetrics.registerFont(TTFont(name, str(candidate)))
        else:
            pdfmetrics.registerFont(TTFont(name, str(candidate), subfontIndex=subfont_index))
        return True
    except Exception:
        return False


def _ensure_fonts() -> None:
    global _FONTS_READY, FONT_BODY, FONT_BOLD, FONT_SERIF
    if _FONTS_READY:
        return
    body_ok = _register_font("QRBody", "C:/Windows/Fonts/msyh.ttc", 0)
    bold_ok = _register_font("QRBold", "C:/Windows/Fonts/msyhbd.ttc", 0)
    serif_ok = _register_font("QRSerif", "C:/Windows/Fonts/simsun.ttc", 0)
    if not body_ok:
        body_ok = _register_font("QRBody", "C:/Windows/Fonts/simhei.ttf")
    if not bold_ok:
        bold_ok = _register_font("QRBold", "C:/Windows/Fonts/simhei.ttf")
    if not serif_ok:
        serif_ok = body_ok
    if body_ok:
        FONT_BODY = "QRBody"
    if bold_ok:
        FONT_BOLD = "QRBold"
    if serif_ok:
        FONT_SERIF = "QRSerif"
    if not body_ok:
        try:
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
            FONT_BODY = "STSong-Light"
            FONT_BOLD = "STSong-Light"
            FONT_SERIF = "STSong-Light"
        except Exception:
            pass
    _FONTS_READY = True


# ---------------------------------------------------------------- PDF 绘制基础


def _c(hex_value: str, alpha: float = 1.0) -> Color:
    color = HexColor(hex_value)
    if alpha >= 1.0:
        return color
    return Color(color.red, color.green, color.blue, alpha=alpha)


def _wrap_text(text: str, font: str, size: float, max_width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for char in str(text or ""):
        if char == "\n":
            lines.append(current)
            current = ""
            continue
        trial = current + char
        if pdfmetrics.stringWidth(trial, font, size) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = char
    if current:
        lines.append(current)
    return lines or [""]


def _fit_text(text: str, font: str, size: float, max_width: float) -> str:
    """按可用宽度截断文本并追加省略号，避免封面信息溢出。"""
    value = str(text or "")
    if pdfmetrics.stringWidth(value, font, size) <= max_width:
        return value
    ellipsis = "…"
    while value and pdfmetrics.stringWidth(value + ellipsis, font, size) > max_width:
        value = value[:-1]
    return value + ellipsis


def _draw_paragraph(
    c: pdfcanvas.Canvas,
    text: str,
    x: float,
    y: float,
    width: float,
    color: str,
    font: Optional[str] = None,
    size: float = 11.5,
    leading: float = 23.0,
) -> float:
    font = font or FONT_BODY
    c.setFont(font, size)
    c.setFillColor(_c(color))
    for line in _wrap_text(text, font, size, width):
        c.drawString(x, y, line)
        y -= leading
    return y


def _draw_footer(c: pdfcanvas.Canvas, page_no: int, total_pages: int = 4) -> None:
    c.setFont(FONT_BODY, 9)
    c.setFillColor(_c("#8A929C"))
    c.drawCentredString(PAGE_WIDTH / 2, 30, f"{page_no} / {total_pages}")


def _draw_centered_page_title(
    c: pdfcanvas.Canvas,
    title: str,
    color: str,
    accent: str,
    y: float = 770,
) -> None:
    c.setFont(FONT_BOLD, 16.5)
    c.setFillColor(_c(color))
    c.drawCentredString(PAGE_WIDTH / 2, y, title)
    c.setStrokeColor(_c(accent))
    c.setLineWidth(2.2)
    c.line(PAGE_WIDTH / 2 - 14, y - 12, PAGE_WIDTH / 2 + 14, y - 12)


def _draw_section_title(c: pdfcanvas.Canvas, title: str, color: str, accent: str, y: float) -> None:
    if not title:
        return
    c.setFont(FONT_BOLD, 14)
    c.setFillColor(_c(color))
    c.drawCentredString(PAGE_WIDTH / 2, y, title)
    c.setStrokeColor(_c(accent))
    c.setLineWidth(2)
    c.line(PAGE_WIDTH / 2 - 11, y - 10, PAGE_WIDTH / 2 + 11, y - 10)


def _draw_dashed_grid(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    ticks: int = 4,
    max_value: float = 1,
) -> None:
    c.setStrokeColor(_c("#E2E6EC"))
    c.setLineWidth(0.6)
    c.setDash(3, 3)
    for index in range(ticks + 1):
        value = max_value * index / ticks
        line_y = y + height * index / ticks
        c.line(x, line_y, x + width, line_y)
        c.setFont(FONT_BODY, 7)
        c.setFillColor(_c("#8A929C"))
        label = f"{value:g}"
        c.drawRightString(x - 6, line_y - 2.5, label)
    c.setDash()
    c.setStrokeColor(_c("#B9C0C9"))
    c.setLineWidth(0.9)
    c.line(x, y, x + width, y)
    c.line(x, y, x, y + height)


def _draw_donut(
    c: pdfcanvas.Canvas,
    cx: float,
    cy: float,
    radius: float,
    ring_width: float,
    items: list[dict[str, Any]],
    colors: list[str],
) -> None:
    total = sum(max(0, int(item.get("count") or 0)) for item in items)
    if total <= 0:
        c.setFont(FONT_BODY, 11)
        c.setFillColor(_c("#8A929C"))
        c.drawCentredString(cx, cy, "暂无分布数据")
        return
    start_angle = 90.0
    for index, item in enumerate(items):
        share = max(0, int(item.get("count") or 0)) / total
        extent = -share * 360.0
        c.setStrokeColor(_c(colors[index % len(colors)]))
        c.setLineWidth(ring_width)
        if len(items) > 1:
            gap = min(1.6, abs(extent) * 0.08)
            c.arc(
                cx - radius,
                cy - radius,
                cx + radius,
                cy + radius,
                start_angle - gap / 2,
                extent + gap,
            )
        else:
            c.circle(cx, cy, radius, stroke=1, fill=0)
        start_angle += extent


def _draw_legend(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    items: list[dict[str, Any]],
    colors: list[str],
    color: str,
) -> None:
    for index, item in enumerate(items[:8]):
        item_y = y - index * 26
        c.setFillColor(_c(colors[index % len(colors)]))
        c.circle(x + 3, item_y + 3, 3.2, stroke=0, fill=1)
        c.setFont(FONT_BODY, 9.5)
        c.setFillColor(_c(color))
        label = _fit_text(
            f"{item['label']}  {item['percent']:.2f}%",
            FONT_BODY,
            9.5,
            PAGE_WIDTH - x - 40,
        )
        c.drawString(x + 14, item_y, label)


def _nice_axis_max(max_count: int) -> int:
    """把坐标轴最大值调整为整齐刻度，避免出现 20.25 这类小数标签。"""
    if max_count <= 4:
        return 4
    step = math.ceil(max_count / 4)
    magnitude = 10 ** math.floor(math.log10(step))
    for multiplier in (1, 2, 2.5, 5, 10):
        candidate = multiplier * magnitude
        if step <= candidate:
            return int(candidate * 4)
    return int(step * 4)


def _draw_bar_chart(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    items: list[dict[str, Any]],
    colors: list[str],
) -> None:
    if not items:
        c.setFont(FONT_BODY, 11)
        c.setFillColor(_c("#8A929C"))
        c.drawCentredString(x + width / 2, y + height / 2, "暂无周度数据")
        return
    max_count = max(int(item.get("count") or 0) for item in items)
    axis_max = _nice_axis_max(max_count)
    _draw_dashed_grid(c, x + 34, y + 34, width - 44, height - 54, 4, axis_max)
    plot_x = x + 34
    plot_y = y + 34
    plot_width = width - 44
    plot_height = height - 54
    count = len(items)
    slot = plot_width / max(1, count)
    bar_width = min(30.0, slot * 0.55)
    label_step = max(1, math.ceil(count / 14))
    for index, item in enumerate(items):
        value = int(item.get("count") or 0)
        bar_height = 0 if axis_max <= 0 else plot_height * value / axis_max
        bar_x = plot_x + slot * index + (slot - bar_width) / 2
        c.setFillColor(_c(colors[index % len(colors)]))
        if bar_height > 0:
            c.roundRect(bar_x, plot_y, bar_width, bar_height, min(3, bar_width / 2), stroke=0, fill=1)
        if index % label_step == 0:
            c.saveState()
            c.setFillColor(_c("#6B7280"))
            c.setFont(FONT_BODY, 7)
            c.translate(bar_x + bar_width / 2, plot_y - 8)
            c.rotate(-52)
            c.drawString(0, 0, str(item.get("label") or ""))
            c.restoreState()


def _draw_line_chart(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    items: list[dict[str, Any]],
    color: str,
) -> None:
    if not items:
        c.setFont(FONT_BODY, 11)
        c.setFillColor(_c("#8A929C"))
        c.drawCentredString(x + width / 2, y + height / 2, "暂无日度数据")
        return
    max_count = max(int(item.get("count") or 0) for item in items)
    axis_max = _nice_axis_max(max_count)
    _draw_dashed_grid(c, x + 34, y + 40, width - 44, height - 60, 4, axis_max)
    plot_x = x + 34
    plot_y = y + 40
    plot_width = width - 44
    plot_height = height - 60
    count = len(items)
    slot = plot_width / max(1, count - 1) if count > 1 else 0
    points: list[tuple[float, float]] = []
    for index, item in enumerate(items):
        value = int(item.get("count") or 0)
        point_x = plot_x + (slot * index if count > 1 else plot_width / 2)
        point_y = plot_y + (plot_height * value / axis_max if axis_max else 0)
        points.append((point_x, point_y))
    c.setStrokeColor(_c(color))
    c.setLineWidth(1.6)
    if len(points) > 1:
        path = c.beginPath()
        path.moveTo(points[0][0], points[0][1])
        for point in points[1:]:
            path.lineTo(point[0], point[1])
        c.drawPath(path, stroke=1, fill=0)
    c.setFillColor(_c(color))
    for point in points:
        c.circle(point[0], point[1], 1.8, stroke=0, fill=1)
    label_step = max(1, math.ceil(count / 16))
    for index, item in enumerate(items):
        if index % label_step != 0:
            continue
        c.saveState()
        c.setFillColor(_c("#6B7280"))
        c.setFont(FONT_BODY, 6.5)
        c.translate(points[index][0], plot_y - 9)
        c.rotate(-55)
        c.drawString(0, 0, str(item.get("label") or ""))
        c.restoreState()


# ---------------------------------------------------------------- 封面


def _draw_stat_breakdown(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    width: float,
    total: int,
    valid: int,
    invalid: int,
    efficiency: float,
    label_color: str,
    value_color: str,
    font: Optional[str] = None,
) -> None:
    labels = ["总报告", "有效", "无效", "有效率"]
    values = [str(total), str(valid), str(invalid), f"{efficiency:.1f}%"]
    cell = width / 4
    for index, (label, value) in enumerate(zip(labels, values)):
        cell_x = x + cell * index
        c.setFont(FONT_BODY, 8.5)
        c.setFillColor(_c(label_color))
        c.drawCentredString(cell_x + cell / 2, y + 24, label)
        c.setFont(font or FONT_BOLD, 12.5)
        c.setFillColor(_c(value_color))
        c.drawCentredString(cell_x + cell / 2, y + 7, value)


def _draw_cover_guanan(
    c: pdfcanvas.Canvas,
    brand: dict[str, Any],
    meta: dict[str, str],
    stats: dict[str, Any],
) -> None:
    accent = brand["color"]
    # 角落浅色装饰方块
    c.setFillColor(_c(accent, 0.06))
    for offset in range(4):
        size = 16 - offset * 2
        c.rect(46 + offset * 20, 800 - offset * 14, size, size, stroke=0, fill=1)
        c.rect(PAGE_WIDTH - 60 - offset * 20, 800 - offset * 14, size, size, stroke=0, fill=1)

    c.setFont(FONT_BOLD, 30)
    c.setFillColor(_c("#1F2329"))
    c.drawCentredString(PAGE_WIDTH / 2, 640, meta["report_title"])
    c.setStrokeColor(_c(accent))
    c.setLineWidth(2.6)
    c.line(PAGE_WIDTH / 2 - 20, 616, PAGE_WIDTH / 2 + 20, 616)

    rows = [
        ("执行主体", meta["subject"]),
        ("产品名称", meta["product"]),
        ("项目名称", meta["project_name"]),
        ("数据来源", meta["source"]),
    ]
    row_y = 520
    for label, value in rows:
        c.setStrokeColor(_c("#E8E8E8"))
        c.setLineWidth(0.8)
        c.line(70, row_y - 16, PAGE_WIDTH - 70, row_y - 16)
        c.setFont(FONT_BODY, 10)
        c.setFillColor(_c("#9AA0A8"))
        c.drawString(96, row_y, label)
        c.setFont(FONT_BOLD, 12)
        c.setFillColor(_c("#1F2329"))
        c.drawString(205, row_y, _fit_text(value or "—", FONT_BOLD, 12, PAGE_WIDTH - 70 - 205))
        row_y -= 58

    card_x, card_y, card_w, card_h = 70, 140, 400, 175
    c.setFillColor(_c("#FFFFFF"))
    c.setStrokeColor(_c("#EFE3E1"))
    c.setLineWidth(1)
    c.roundRect(card_x, card_y, card_w, card_h, 10, stroke=1, fill=1)
    c.setFont(FONT_BOLD, 34)
    c.setFillColor(_c(accent))
    c.drawString(card_x + 24, card_y + 112, str(stats["total"]))
    c.setFont(FONT_BODY, 10)
    c.setFillColor(_c("#6B7280"))
    c.drawString(card_x + 26 + pdfmetrics.stringWidth(str(stats["total"]), FONT_BOLD, 34), card_y + 112, "份")
    c.setFont(FONT_BOLD, 12)
    c.setFillColor(_c("#1F2329"))
    c.drawRightString(card_x + card_w - 26, card_y + 114, meta.get("data_label", "问卷调研"))
    c.setStrokeColor(_c("#F0E5E3"))
    c.line(card_x + 24, card_y + 92, card_x + card_w - 24, card_y + 92)
    _draw_stat_breakdown(
        c,
        card_x + 18,
        card_y + 22,
        card_w - 36,
        stats["total"],
        stats["valid"],
        stats["invalid"],
        stats["efficiency"],
        "#9AA0A8",
        "#1F2329",
    )


def _draw_cover_shuyi(
    c: pdfcanvas.Canvas,
    brand: dict[str, Any],
    meta: dict[str, str],
    stats: dict[str, Any],
) -> None:
    accent = brand["color"]
    orange = "#E8A33D"
    c.setFillColor(_c(accent))
    c.rect(0, PAGE_HEIGHT - 8, PAGE_WIDTH, 8, stroke=0, fill=1)

    badge_w, badge_h = 150, 26
    badge_x = (PAGE_WIDTH - badge_w) / 2
    badge_y = 742
    c.setStrokeColor(_c(accent))
    c.setLineWidth(1)
    c.rect(badge_x, badge_y, badge_w, badge_h, stroke=1, fill=0)
    c.setFont(FONT_BOLD, 10.5)
    c.setFillColor(_c(accent))
    c.drawCentredString(PAGE_WIDTH / 2, badge_y + 8, "任 务 报 告")

    c.setFont(FONT_BOLD, 30)
    c.setFillColor(_c(accent))
    c.drawCentredString(PAGE_WIDTH / 2, 680, meta["report_title"])
    c.setStrokeColor(_c(orange))
    c.setLineWidth(1.4)
    c.line(PAGE_WIDTH / 2 - 78, 646, PAGE_WIDTH / 2 - 12, 646)
    c.line(PAGE_WIDTH / 2 + 12, 646, PAGE_WIDTH / 2 + 78, 646)
    c.setFillColor(_c(orange))
    c.circle(PAGE_WIDTH / 2, 646, 2.6, stroke=0, fill=1)

    grid_rows = [
        ("服 务 机 构", meta["subject"], "服 务 内 容", meta["product"]),
        ("项 目 名 称", meta["project_name"], "项 目 周 期", meta["period_text"]),
    ]
    grid_x, grid_y, grid_w, grid_h = 96, 505, 404, 120
    c.setStrokeColor(_c("#E6E6E6"))
    c.setLineWidth(0.8)
    c.line(grid_x, grid_y + grid_h / 2, grid_x + grid_w, grid_y + grid_h / 2)
    c.line(grid_x + grid_w / 2, grid_y, grid_x + grid_w / 2, grid_y + grid_h)
    for row_index, row in enumerate(grid_rows):
        row_top = grid_y + grid_h - row_index * (grid_h / 2)
        for column in range(2):
            label = row[column * 2]
            value = row[column * 2 + 1]
            text_x = grid_x + 20 + column * (grid_w / 2)
            c.setFont(FONT_BODY, 8.5)
            c.setFillColor(_c("#A0A6AE"))
            c.drawString(text_x, row_top - 24, label)
            c.setFont(FONT_BOLD, 10.5)
            c.setFillColor(_c("#1F2329"))
            c.drawString(text_x, row_top - 46, _fit_text(value or "—", FONT_BOLD, 10.5, grid_w / 2 - 30))

    c.setFillColor(_c(orange))
    c.setLineWidth(1.4)
    c.line(PAGE_WIDTH / 2 - 78, 462, PAGE_WIDTH / 2 - 12, 462)
    c.line(PAGE_WIDTH / 2 + 12, 462, PAGE_WIDTH / 2 + 78, 462)
    c.circle(PAGE_WIDTH / 2, 462, 2.6, stroke=0, fill=1)

    card_x, card_y, card_w, card_h = 160, 300, 356, 140
    c.setFillColor(_c("#EFEFEF"))
    c.roundRect(card_x + 3, card_y - 3, card_w, card_h, 9, stroke=0, fill=1)
    c.setFillColor(_c("#FFFFFF"))
    c.setStrokeColor(_c("#EDEDED"))
    c.setLineWidth(1)
    c.roundRect(card_x, card_y, card_w, card_h, 9, stroke=1, fill=1)
    c.setFillColor(_c(orange))
    c.circle(card_x + 24, card_y + card_h - 26, 3, stroke=0, fill=1)
    c.setFont(FONT_BOLD, 10.5)
    c.setFillColor(_c("#1F2329"))
    c.drawString(card_x + 34, card_y + card_h - 30, meta.get("data_label", "问卷调研"))
    c.setFont(FONT_BOLD, 30)
    c.setFillColor(_c(accent))
    c.drawString(card_x + 22, card_y + 42, str(stats["total"]))
    c.setFont(FONT_BODY, 9)
    c.setFillColor(_c("#8A929C"))
    c.drawString(
        card_x + 24 + pdfmetrics.stringWidth(str(stats["total"]), FONT_BOLD, 30),
        card_y + 42,
        "份",
    )
    c.setStrokeColor(_c("#ECECEC"))
    c.line(card_x + 90, card_y + 20, card_x + 90, card_y + 96)
    metrics = [
        ("总报告", str(stats["total"])),
        ("有效", str(stats["valid"])),
        ("无效", str(stats["invalid"])),
        ("有效率", f"{stats['efficiency']:.1f}%"),
    ]
    for index, (label, value) in enumerate(metrics):
        column = index % 2
        row = index // 2
        item_x = card_x + 110 + column * 118
        item_y = card_y + 70 - row * 32
        c.setFont(FONT_BODY, 8.5)
        c.setFillColor(_c("#9AA0A8"))
        c.drawString(item_x, item_y, label)
        c.setFont(FONT_BOLD, 11)
        c.setFillColor(_c("#1F2329"))
        c.drawString(item_x + 52, item_y, value)

    c.setFont(FONT_BODY, 8.5)
    c.setFillColor(_c("#9AA0A8"))
    c.drawCentredString(PAGE_WIDTH / 2, 92, f"数据来源：{meta['source'] or '—'}")


def _draw_cover_yuguo(
    c: pdfcanvas.Canvas,
    brand: dict[str, Any],
    meta: dict[str, str],
    stats: dict[str, Any],
) -> None:
    accent = brand["color"]
    c.setFont(FONT_BOLD, 28)
    c.setFillColor(_c(accent))
    c.drawCentredString(PAGE_WIDTH / 2, 722, meta["report_title"])

    cards = [
        ("运营商", meta["subject"], "#34B27B"),
        ("运营品类", meta["product"], "#4A9FD8"),
        ("任务名称", meta["project_name"], "#9B7EDE"),
        ("任务周期", meta["period_text"], "#F2994A"),
    ]
    card_w, card_h = 226, 58
    start_x = (PAGE_WIDTH - (card_w * 2 + 14)) / 2
    start_y = 600
    for index, (label, value, bar_color) in enumerate(cards):
        column = index % 2
        row = index // 2
        card_x = start_x + column * (card_w + 14)
        card_y = start_y - row * (card_h + 12)
        c.setFillColor(_c("#F7F9FB"))
        c.roundRect(card_x + 2, card_y - 2, card_w, card_h, 6, stroke=0, fill=1)
        c.setFillColor(_c("#FFFFFF"))
        c.setStrokeColor(_c("#E8ECF1"))
        c.setLineWidth(0.8)
        c.roundRect(card_x, card_y, card_w, card_h, 6, stroke=1, fill=1)
        c.setFillColor(_c(bar_color))
        c.roundRect(card_x, card_y + 6, 3, card_h - 12, 1.5, stroke=0, fill=1)
        c.setFont(FONT_BODY, 8.5)
        c.setFillColor(_c("#9AA0A8"))
        c.drawString(card_x + 16, card_y + 36, label)
        c.setFont(FONT_BOLD, 10.5)
        c.setFillColor(_c("#1F2329"))
        value_lines = _wrap_text(value or "—", FONT_BOLD, 10.5, card_w - 26)
        c.drawString(card_x + 16, card_y + 16, _fit_text(value_lines[0], FONT_BOLD, 10.5, card_w - 26))

    card_x, card_y, card_w, card_h = 225, 376, 240, 128
    c.setFillColor(_c(accent))
    c.roundRect(card_x, card_y, card_w, card_h, 8, stroke=0, fill=1)
    c.setFont(FONT_BOLD, 9.5)
    c.setFillColor(_c("#FFFFFF"))
    c.drawString(card_x + 18, card_y + card_h - 24, meta.get("data_label", "问卷调研"))
    c.setFont(FONT_BOLD, 26)
    c.drawString(card_x + 18, card_y + 54, str(stats["total"]))
    c.setFont(FONT_BODY, 8)
    c.drawString(
        card_x + 20 + pdfmetrics.stringWidth(str(stats["total"]), FONT_BOLD, 26),
        card_y + 54,
        "份",
    )
    c.setStrokeColor(_c("#FFFFFF", 0.5))
    c.setLineWidth(0.8)
    c.line(card_x + 92, card_y + 16, card_x + 92, card_y + 96)
    metrics = [
        f"总报告 {stats['total']} 份",
        f"有效报告 {stats['valid']} 份",
        f"无效报告 {stats['invalid']} 份",
        f"有效率 {stats['efficiency']:.1f}%",
    ]
    for index, text in enumerate(metrics):
        c.setFont(FONT_BODY, 8.5)
        c.setFillColor(_c("#FFFFFF"))
        c.drawString(card_x + 108, card_y + 78 - index * 18, text)

    c.setFont(FONT_BODY, 8.5)
    c.setFillColor(_c("#9AA0A8"))
    c.drawString(52, 78, f"数据来源：{meta['source'] or '—'}")


def _draw_cover_fumingchi(
    c: pdfcanvas.Canvas,
    brand: dict[str, Any],
    meta: dict[str, str],
    stats: dict[str, Any],
) -> None:
    accent = brand["color"]
    # 浅蓝装饰背景
    c.setFillColor(_c("#D6ECFB", 0.45))
    c.circle(PAGE_WIDTH - 20, PAGE_HEIGHT - 20, 150, stroke=0, fill=1)
    c.circle(PAGE_WIDTH + 40, PAGE_HEIGHT - 120, 90, stroke=0, fill=1)
    c.setFillColor(_c("#E8F5FF", 0.55))
    c.circle(-20, 40, 130, stroke=0, fill=1)
    c.circle(80, -30, 80, stroke=0, fill=1)

    c.setFont(FONT_BOLD, 27)
    c.setFillColor(_c(accent))
    c.drawString(66, 632, meta["report_title"])

    lines = [
        f"服务商：{meta['subject'] or '—'}",
        f"品种：{meta['product'] or '—'}",
        f"任务名称：{meta['project_name'] or '—'}",
        meta["period_text"],
        "* 统计数据与报表分析来源：Med平台",
    ]
    line_y = 606
    for line in lines:
        c.setFont(FONT_BODY, 10)
        c.setFillColor(_c("#5B93D6"))
        c.drawString(68, line_y, _fit_text(line, FONT_BODY, 10, PAGE_WIDTH - 68 - 66))
        line_y -= 22

    c.setFillColor(_c(accent))
    icon_x, icon_y = 68, 452
    for row in range(2):
        for column in range(2):
            c.roundRect(icon_x + column * 8, icon_y + row * 8, 5, 5, 1, stroke=0, fill=1)
    c.setFont(FONT_BOLD, 13)
    c.setFillColor(_c(accent))
    c.drawString(icon_x + 22, icon_y, "数据报告")
    c.setStrokeColor(_c("#D6E6F7"))
    c.setLineWidth(1)
    c.line(66, 438, PAGE_WIDTH - 66, 438)

    c.setFont(FONT_BOLD, 17)
    c.setFillColor(_c(accent))
    c.drawCentredString(PAGE_WIDTH / 2, 388, f"{stats['total']} 份")
    c.setFont(FONT_BOLD, 10.5)
    c.setFillColor(_c("#1F2329"))
    c.drawCentredString(PAGE_WIDTH / 2, 366, meta.get("data_label", "问卷调研"))
    c.setFont(FONT_BODY, 9.5)
    c.setFillColor(_c("#5B93D6"))
    c.drawCentredString(
        PAGE_WIDTH / 2,
        330,
        f"有效 {stats['valid']} 份 · 无效 {stats['invalid']} 份 · 有效率 {stats['efficiency']:.1f}%",
    )


COVER_RENDERERS = {
    "guanan": _draw_cover_guanan,
    "shuyi": _draw_cover_shuyi,
    "yuguo": _draw_cover_yuguo,
    "fumingchi": _draw_cover_fumingchi,
}


# ---------------------------------------------------------------- 内容页


def _draw_question_bars(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    questions: list[dict[str, Any]],
    colors: list[str],
) -> None:
    """问卷模式：用横向条形图展示各题目最高频选项的占比。"""
    if not questions:
        c.setFont(FONT_BODY, 11)
        c.setFillColor(_c("#8A929C"))
        c.drawCentredString(x + width / 2, y + height / 2, "暂无题目作答数据")
        return
    rows = questions[:12]
    label_width = 176
    bar_x = x + label_width
    bar_width = width - label_width - 48
    row_height = height / max(1, len(rows))
    for index, item in enumerate(rows):
        row_top = y + height - row_height * (index + 1)
        center_y = row_top + row_height / 2
        label = _fit_text(
            _shorten(item.get("question_label") or item.get("question", ""), 22),
            FONT_BODY,
            7.5,
            label_width - 10,
        )
        c.setFont(FONT_BODY, 7.5)
        c.setFillColor(_c("#4B5563"))
        c.drawRightString(x + label_width - 10, center_y - 2.5, label)
        c.setFillColor(_c("#F1F4F8"))
        c.roundRect(bar_x, center_y - row_height * 0.22, bar_width, row_height * 0.44, 2, stroke=0, fill=1)
        percent = float(item.get("top_percent") or 0)
        bar_length = max(2.0, bar_width * min(100.0, percent) / 100.0)
        c.setFillColor(_c(colors[index % len(colors)]))
        c.roundRect(bar_x, center_y - row_height * 0.22, bar_length, row_height * 0.44, 2, stroke=0, fill=1)
        c.setFont(FONT_BODY, 7)
        c.setFillColor(_c("#6B7280"))
        c.drawString(bar_x + bar_length + 4, center_y - 2.5, f"{percent:.1f}%")
    if len(questions) > 12:
        c.setFont(FONT_BODY, 7.5)
        c.setFillColor(_c("#9AA0A8"))
        c.drawString(x + label_width, y - 10, f"注：共 {len(questions)} 道题目，图中展示前 12 道。")


def _draw_survey_demographics(
    c: pdfcanvas.Canvas,
    x: float,
    y: float,
    width: float,
    height: float,
    demographics: list[dict[str, Any]],
    colors: list[str],
) -> None:
    """问卷模式：并排展示性别、年龄等样本结构环形图。"""
    if not demographics:
        c.setFont(FONT_BODY, 11)
        c.setFillColor(_c("#8A929C"))
        c.drawCentredString(x + width / 2, y + height / 2, "暂无样本结构题目")
        return
    items = demographics[:3]
    column_width = width / len(items)
    radius = 60 if len(items) <= 2 else 44
    ring_width = 19 if len(items) <= 2 else 14
    for index, item in enumerate(items):
        offset = index % len(colors)
        palette = colors[offset:] + colors[:offset]
        cx = x + column_width * (index + 0.5)
        cy = y + height - (112 if len(items) <= 2 else 100)
        c.setFont(FONT_BOLD, 10)
        c.setFillColor(_c("#1F2329"))
        c.drawCentredString(cx, y + height - 18, f"{item['key']}结构")
        _draw_donut(c, cx, cy, radius, ring_width, item.get("options") or [], palette)
        legend_x = cx - (58 if len(items) <= 2 else 48)
        legend_y = cy - (78 if len(items) <= 2 else 62)
        for option_index, option in enumerate((item.get("options") or [])[:5]):
            legend_item_y = legend_y - option_index * 17
            c.setFillColor(_c(palette[option_index % len(palette)]))
            c.circle(legend_x + 2, legend_item_y + 2.5, 2.4, stroke=0, fill=1)
            c.setFont(FONT_BODY, 8)
            c.setFillColor(_c("#3C4249"))
            text = _fit_text(
                f"{option['label']}  {option['percent']:.1f}%",
                FONT_BODY,
                8,
                column_width - 26,
            )
            c.drawString(legend_x + 10, legend_item_y, text)


def _draw_content_page(
    c: pdfcanvas.Canvas,
    brand: dict[str, Any],
    page_kind: str,
    analysis: dict[str, Any],
    page_no: int,
) -> None:
    accent = brand["color"]
    mode = analysis.get("mode") or "visit"
    if mode == "survey":
        titles = brand["titles"]
        overviews = brand["overviews"]
    else:
        titles = {
            key: value.replace("问卷调研", "拜访").replace("问卷", "拜访")
            for key, value in brand["titles"].items()
        }
        overviews = {
            key: value.replace("问卷调研", "拜访").replace("问卷", "拜访")
            for key, value in brand["overviews"].items()
        }
    title = titles[page_kind]
    overview_title = overviews.get(page_kind, "")
    colors_list = brand["chart_colors"]

    if brand["id"] == "fumingchi":
        c.setFont(FONT_BODY, 9)
        c.setFillColor(_c("#8AA6C6"))
        c.drawString(52, 806, "项目总报告")

    _draw_centered_page_title(c, title, "#1F2329", accent, 772)

    distribution = analysis.get("distribution") or []
    weekly = analysis.get("weekly") or []
    daily = analysis.get("daily") or []
    narratives = analysis.get("narratives") or {}

    if page_kind == "distribution":
        chart_items = distribution[:6]
        _draw_donut(c, 185, 575, 82, 24, chart_items, colors_list)
        _draw_legend(c, 315, 640, chart_items, colors_list, "#1F2329")
        body_lines = narratives.get("distribution") or []
    elif page_kind == "weekly":
        _draw_bar_chart(c, 72, 500, 452, 210, weekly, colors_list)
        body_lines = narratives.get("weekly") or []
    else:
        _draw_line_chart(c, 66, 470, 464, 230, daily, accent)
        body_lines = narratives.get("daily") or []

    if overview_title:
        _draw_section_title(c, overview_title, "#1F2329", accent, 392)
        text_y = 352
    else:
        text_y = 404

    for line in body_lines:
        if not line:
            continue
        text_y = _draw_paragraph(c, line, 70, text_y, PAGE_WIDTH - 140, "#3C4249", leading=24) - 4

    _draw_footer(c, page_no)


def build_report_pdf(
    analysis: dict[str, Any],
    template_id: str,
    overrides: Optional[dict[str, Any]] = None,
) -> tuple[bytes, str]:
    _ensure_fonts()
    brand = _brand(template_id)
    overrides = overrides or {}

    meta = dict(analysis.get("meta") or {})
    meta["report_title"] = str(overrides.get("report_title") or brand["cover_title"]).strip()
    for key in ("project_name", "product", "subject", "source", "period_text"):
        value = str(overrides.get(key) or "").strip()
        if value:
            meta[key] = value
    meta.setdefault("source", meta.get("subject") or analysis.get("dir") or "")
    meta["data_label"] = "问卷调研" if analysis.get("mode") == "survey" else "拜访"

    stats = {
        "total": int(analysis.get("total") or 0),
        "valid": int(analysis.get("valid") or 0),
        "invalid": int(analysis.get("invalid") or 0),
        "efficiency": float(analysis.get("efficiency") or 0),
    }

    buffer = io.BytesIO()
    pdf = pdfcanvas.Canvas(buffer, pagesize=(PAGE_WIDTH, PAGE_HEIGHT))
    pdf.setTitle(f"{meta.get('project_name') or '问卷调研'} - 数据报告")

    COVER_RENDERERS[brand["cover_style"]](pdf, brand, meta, stats)
    _draw_footer(pdf, 1)
    pdf.showPage()

    for index, page_kind in enumerate(brand["page_order"]):
        _draw_content_page(pdf, brand, page_kind, analysis, index + 2)
        pdf.showPage()

    pdf.save()
    filename = f"{meta.get('project_name') or '问卷调研'}-{brand['name']}模板-数据报告.pdf"
    return buffer.getvalue(), filename
