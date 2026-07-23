"""PPT Code Exporter - 安全执行的 python-pptx 代码生成器

架构定位：
- Phase 2 AI 逐页生成 Python 代码片段（每页一个函数）
- 前端累积所有代码片段
- Phase 3 导出时在沙箱中安全执行，生成 PPTX 文件

安全策略（三层防护）：
1. AST 预检查：扫描危险操作（import、open、eval 等）
2. 受限命名空间：只允许 python-pptx API 白名单
3. 超时控制：线程限制执行时间上限
"""
import ast
import io
import re
import threading
from collections import Counter
from typing import List


PREDEFINED_COLOR_CONSTANTS = {
    "VITAL_TEAL": (6, 182, 212),
    "PRIMARY_BLUE": (59, 130, 246),
    "DEEP_NAVY": (30, 58, 138),
    "ACCENT_ORANGE": (249, 115, 22),
    "ACCENT_RED": (239, 68, 68),
    "ACCENT_GREEN": (16, 185, 129),
    "ACCENT_PURPLE": (128, 0, 255),
    "TEXT_DARK": (44, 62, 80),
    "TEXT_GRAY": (107, 114, 128),
    "BG_WHITE": (255, 255, 255),
    "BG_LIGHT": (243, 244, 246),
    "BG_DARK": (30, 30, 30),
}

EXPORT_FONT_NAME = "Microsoft YaHei"


def _apply_ppt_global_font(prs) -> None:
    def apply_to_shape(shape) -> None:
        child_shapes = getattr(shape, "shapes", None)
        if child_shapes:
            for child in child_shapes:
                apply_to_shape(child)

        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                try:
                    paragraph.font.name = EXPORT_FONT_NAME
                except Exception:
                    pass
                for run in paragraph.runs:
                    try:
                        run.font.name = EXPORT_FONT_NAME
                    except Exception:
                        continue

        if getattr(shape, "has_chart", False):
            try:
                shape.chart.category_axis.tick_labels.font.name = EXPORT_FONT_NAME
            except Exception:
                pass
            try:
                shape.chart.value_axis.tick_labels.font.name = EXPORT_FONT_NAME
            except Exception:
                pass

    for slide in prs.slides:
        for shape in slide.shapes:
            apply_to_shape(shape)


class _LengthProxy(int):
    """兼容 AI 错误写法的长度代理：既是整数长度，也允许访问 left/top/width/height 等属性。"""

    EMU_PER_INCH = 914400
    EMU_PER_CM = 360000
    EMU_PER_MM = 36000
    EMU_PER_PT = 12700

    def __new__(cls, value):
        return int.__new__(cls, int(value))

    @property
    def left(self):
        return self

    @property
    def top(self):
        return self

    @property
    def width(self):
        return self

    @property
    def height(self):
        return self

    @property
    def x(self):
        return self

    @property
    def y(self):
        return self

    @property
    def inches(self):
        return float(self) / self.EMU_PER_INCH

    @property
    def cm(self):
        return float(self) / self.EMU_PER_CM

    @property
    def mm(self):
        return float(self) / self.EMU_PER_MM

    @property
    def pt(self):
        return float(self) / self.EMU_PER_PT

    @property
    def emu(self):
        return int(self)


class _PointProxy(int):
    """字号/线宽代理，兼容少量错误属性访问。"""

    def __new__(cls, value):
        return int.__new__(cls, int(value))

    @property
    def font_size(self):
        return self

    @property
    def width(self):
        return self

    @property
    def height(self):
        return self


class _NoOpColor:
    """兼容错误的 line.font.color.rgb 写法，忽略赋值。"""

    def __init__(self):
        self.rgb = None


class _NoOpFont:
    """兼容 AI 把 LineFormat 当成文字对象时的 font 访问。"""

    def __init__(self):
        self.color = _NoOpColor()
        self.size = None
        self.bold = None
        self.italic = None
        self.name = None


class _SafeLookupDict(dict):
    """用于替代 AI 代码里的 globals()/locals() 访问，缺失键时不抛异常。"""

    def __missing__(self, key):
        return _SAFE_MISSING

    def get(self, key, default=None):
        if key in self:
            return super().get(key)
        return _SAFE_MISSING if default is None else default


class _SafeMissing:
    """吞掉 AI 生成的无意义反射调用，避免在 exec 阶段因 NoneType/KeyError 中断。"""

    def __call__(self, *args, **kwargs):
        return None

    def __getattr__(self, name):
        return self

    def __getitem__(self, key):
        return self

    def get(self, key, default=None):
        return self if default is None else default

    def __bool__(self):
        return False

    def __iter__(self):
        return iter(())

    def __repr__(self):
        return "None"


_SAFE_MISSING = _SafeMissing()


def _report_debug_event(hypothesis_id: str, location: str, msg: str, data=None):
    """调试上报失败时静默，绝不影响业务导出。"""
    try:
        import json
        import time
        import urllib.request

        env_path = ".dbg/ppt-lineformat-font.env"
        debug_url = "http://127.0.0.1:7777/event"
        session_id = "ppt-lineformat-font"

        try:
            with open(env_path, encoding="utf-8") as env_file:
                env_content = env_file.read()
            for line in env_content.splitlines():
                if line.startswith("DEBUG_SERVER_URL="):
                    debug_url = line.split("=", 1)[1].strip() or debug_url
                elif line.startswith("DEBUG_SESSION_ID="):
                    session_id = line.split("=", 1)[1].strip() or session_id
        except Exception:
            pass

        payload = {
            "sessionId": session_id,
            "runId": "pre-fix",
            "hypothesisId": hypothesis_id,
            "location": location,
            "msg": msg,
            "data": data or {},
            "ts": time.time_ns() // 1_000_000,
        }
        request = urllib.request.Request(
            debug_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=0.2).read()
    except Exception:
        pass


def _contains_placeholder_marker(text: str, marker: str) -> bool:
    """更精确地检测占位符，避免把脱敏手机号里的 XXXX 误判成 XXX。"""
    normalized_text = text.lower()
    normalized_marker = marker.lower()

    exact_markers = {
        "placeholder",
        "演示文稿总标题",
        "页面标题",
        "副标题",
        "标题文本",
        "title here",
        "slide title",
        "your title",
        "示例文本",
        "lorem ipsum",
        "测试内容",
        "sample text",
        "example content",
        "demo text",
        "test content",
        "在此处添加",
        "请替换为",
        "填写具体内容",
        "add content here",
        "replace with",
        "insert text",
        "二维码占位区",
        "logo占位",
        "图片占位",
        "图表占位",
        "[图片]",
        "[图表]",
        "[二维码]",
        "默认邮箱",
    }
    if normalized_marker in exact_markers:
        return normalized_text == normalized_marker

    regex_rules = {
        "XXX": r"(?<![A-Za-z0-9])[Xx]{3}(?![A-Za-z0-9])",
        "xxx": r"(?<![A-Za-z0-9])[Xx]{3}(?![A-Za-z0-9])",
        "XxX": r"(?<![A-Za-z0-9])[Xx]{3}(?![A-Za-z0-9])",
        "xXx": r"(?<![A-Za-z0-9])[Xx]{3}(?![A-Za-z0-9])",
        "***": r"(?<!\w)\*{3,}(?!\w)",
        "???": r"(?<!\w)\?{3,}(?!\w)",
        "___": r"(?<!\w)_{3,}(?!\w)",
    }
    rule = regex_rules.get(marker)
    if rule:
        return re.search(rule, text) is not None

    return normalized_marker in normalized_text


def _install_line_format_font_guard():
    """给 python-pptx 的 LineFormat 增加只读空 font，避免导出时崩溃。

    python-pptx 的 LineFormat 表示线条样式，正常没有 font 属性。AI 代码偶尔会生成
    shape.line.font.size 或 shape.line.font.color.rgb 这类错误写法。静态修复能覆盖
    大部分情况，但别名变量（如 border = shape.line; border.font...）仍可能漏掉。
    """
    try:
        from pptx.dml.line import LineFormat
    except Exception as e:
        # #region debug-point A:guard-import-failed
        _report_debug_event("A", "backend/ppt_code_exporter.py:_install_line_format_font_guard", "[DEBUG] LineFormat 兼容层导入失败", {"error": str(e)})
        # #endregion
        print(f"[WARN] 无法安装 LineFormat.font 兼容层: {e}")
        return

    if hasattr(LineFormat, "font"):
        # #region debug-point A:guard-already-present
        _report_debug_event("A", "backend/ppt_code_exporter.py:_install_line_format_font_guard", "[DEBUG] LineFormat 已自带 font 属性或已被打补丁", {"module": getattr(LineFormat, "__module__", ""), "name": getattr(LineFormat, "__name__", ""), "has_font": hasattr(LineFormat, "font")})
        # #endregion
        return

    def _get_noop_font(self):
        return _NoOpFont()

    LineFormat.font = property(_get_noop_font)
    # #region debug-point A:guard-installed
    _report_debug_event("A", "backend/ppt_code_exporter.py:_install_line_format_font_guard", "[DEBUG] 已安装 LineFormat.font 兼容层", {"module": getattr(LineFormat, "__module__", ""), "name": getattr(LineFormat, "__name__", ""), "has_font": hasattr(LineFormat, "font")})
    # #endregion
    print("[AUTO-FIX] 已安装 LineFormat.font 兼容层")


# ─── 安全异常类 ──────────────────────────────────────

class SecurityError(Exception):
    """安全检查失败时抛出"""
    pass


class TimeoutError(Exception):
    """代码执行超时"""
    pass


# ─── AST 安全检查器 ──────────────────────────────────

class SafetyChecker(ast.NodeVisitor):
    """AST 预检查：扫描危险操作"""

    # 禁止的内置函数
    FORBIDDEN_BUILTINS = {
        'open', 'eval', 'exec', 'compile', '__import__',
        'getattr', 'setattr', 'delattr', 'globals', 'locals',
        'input', 'exit', 'quit', 'breakpoint',
    }

    # 禁止导入的模块前缀（允许 pptx.*）
    FORBIDDEN_MODULES = {
        'os', 'sys', 'subprocess', 'socket', 'requests',
        'urllib', 'http', 'shutil', 'pathlib', 'ctypes',
        'pickle', 'marshal', 'code', 'dis', 'inspect',
    }

    def __init__(self):
        self.errors: List[str] = []

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            module_name = alias.name.split('.')[0]
            if module_name in self.FORBIDDEN_MODULES:
                self.errors.append(f"禁止导入模块：{alias.name}")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        if node.module:
            module_name = node.module.split('.')[0]
            if module_name in self.FORBIDDEN_MODULES:
                self.errors.append(f"禁止从模块导入：{node.module}")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call):
        func_name = self._get_call_name(node)
        if func_name and func_name in self.FORBIDDEN_BUILTINS:
            self.errors.append(f"禁止调用危险函数：{func_name}")
        self.generic_visit(node)

    @staticmethod
    def _get_call_name(node: ast.Call) -> str:
        """提取函数调用名称"""
        if isinstance(node.func, ast.Name):
            return node.func.id
        if isinstance(node.func, ast.Attribute):
            return node.func.attr
        return ""


def safety_check(code: str):
    """对代码进行 AST 安全检查，发现危险操作则抛出 SecurityError"""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise SecurityError(f"语法错误：{e}")

    checker = SafetyChecker()
    checker.visit(tree)

    if checker.errors:
        raise SecurityError("安全检查失败：" + "；".join(checker.errors))


# ─── 安全执行器 ──────────────────────────────────────

def _thread_target(code: str, namespace: dict, result: dict):
    """在子线程中执行代码（用于超时控制）"""
    try:
        exec(code, namespace)
        result['success'] = True
        result['error'] = None
    except Exception as e:
        result['success'] = False
        result['error'] = str(e)


# ─── 主导出器 ──────────────────────────────────────

class PPTCodeExporter:
    """接收 AI 生成的 python-pptx 代码字符串，安全执行生成 PPTX"""

    # python-pptx API 白名单
    ALLOWED_APIS = {
        'Presentation', 'Inches', 'Pt',
        'RGBColor', 'PP_ALIGN', 'MSO_SHAPE',
    }

    def __init__(self, code_strings: List[str], plan: str = "", plan_manifest: dict | None = None):
        self.code_strings = code_strings
        self.plan = plan  # Phase 1 设计方案，用于跨阶段验证
        self.plan_manifest = plan_manifest or {}

    @staticmethod
    def _normalize_page_title(text: str) -> str:
        normalized = (text or "").strip()
        normalized = normalized.strip("`'\"“”‘’[]()（）")
        normalized = re.sub(r'^添加第\s*\d+\s*页\s*[:：\-—]*', '', normalized)
        normalized = re.sub(r'^第\s*\d+\s*页\s*[:：\-—]*', '', normalized)
        normalized = re.sub(r'^(封面页|封面)\s*[:：\-—–|｜]\s*', '封面', normalized)
        normalized = re.sub(r'^(目录页|目录)\s*[:：\-—–|｜]\s*', '目录', normalized)
        normalized = re.sub(r'^(封底页|封底|结束页|结束)\s*[:：\-—–|｜]\s*', '封底', normalized)
        normalized = normalized.replace("——", "").replace("--", "")
        normalized = re.sub(r'[:：\-—–|｜]', '', normalized)
        normalized = re.sub(r'\s+', '', normalized)
        normalized = normalized.replace("封面页", "封面")
        normalized = normalized.replace("目录页", "目录")
        normalized = normalized.replace("封底页", "封底")
        normalized = normalized.replace("结束页", "结束")
        if normalized.endswith("页") and len(normalized) > 2 and normalized not in {"封面页", "目录页", "封底页", "结束页"}:
            normalized = normalized[:-1]
        return normalized.lower()

    @classmethod
    def _page_titles_match(cls, plan_title: str, code_title: str) -> bool:
        plan_normalized = cls._normalize_page_title(plan_title)
        code_normalized = cls._normalize_page_title(code_title)
        if not plan_normalized or not code_normalized:
            return False
        return (
            plan_normalized == code_normalized
            or plan_normalized in code_normalized
            or code_normalized in plan_normalized
        )

    @staticmethod
    def _extract_plan_page_titles(plan: str) -> dict[int, str]:
        plan_titles = {}

        for match in re.finditer(r'^\s*###\s*第\s*(\d+)\s*页\s*[:：]\s*(.+?)\s*$', plan, flags=re.MULTILINE):
            page_num = int(match.group(1))
            title = match.group(2).strip()
            if title:
                plan_titles[page_num] = title

        for line in plan.splitlines():
            table_match = re.match(r'^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|', line)
            if not table_match:
                continue
            page_num = int(table_match.group(1))
            title = table_match.group(3).strip()
            if title and title != "主题" and page_num not in plan_titles:
                plan_titles[page_num] = title

        return plan_titles

    @staticmethod
    def _extract_manifest_page_titles(plan_manifest: dict) -> dict[int, str]:
        plan_titles = {}
        slides = plan_manifest.get("slides") if isinstance(plan_manifest, dict) else None
        if not isinstance(slides, list):
            return plan_titles

        for slide in slides:
            if not isinstance(slide, dict):
                continue
            page = slide.get("page")
            title = str(slide.get("title") or "").strip()
            if isinstance(page, int) and title:
                plan_titles[page] = title
        return plan_titles

    @staticmethod
    def _extract_manifest_total_slides(plan_manifest: dict) -> int | None:
        if not isinstance(plan_manifest, dict):
            return None

        total_slides = plan_manifest.get("total_slides")
        if isinstance(total_slides, int) and total_slides > 0:
            return total_slides

        slides = plan_manifest.get("slides")
        if not isinstance(slides, list):
            return None

        pages = []
        for slide in slides:
            if not isinstance(slide, dict):
                continue
            page = slide.get("page")
            if isinstance(page, int) and page > 0:
                pages.append(page)

        return max(pages) if pages else None

    @staticmethod
    def _extract_manifest_page_layouts(plan_manifest: dict) -> dict[int, str]:
        plan_layouts = {}
        slides = plan_manifest.get("slides") if isinstance(plan_manifest, dict) else None
        if not isinstance(slides, list):
            return plan_layouts

        for slide in slides:
            if not isinstance(slide, dict):
                continue
            page = slide.get("page")
            layout_type = str(slide.get("layout_type") or "").strip()
            if isinstance(page, int) and layout_type:
                plan_layouts[page] = layout_type
        return plan_layouts

    @staticmethod
    def _is_generic_docstring_title(text: str) -> bool:
        normalized = (text or "").strip()
        if not normalized:
            return True
        return bool(
            re.match(r'^添加第\s*\d+\s*页(?:幻灯片)?(?:[:：].*)?$', normalized)
            or re.match(r'^第\s*\d+\s*页(?:幻灯片)?$', normalized)
        )

    @staticmethod
    def _extract_code_layout_indexes(code: str) -> dict[int, int]:
        layout_indexes = {}
        blocks = re.finditer(
            r'def\s+add_slide_(\d+)\s*\(prs\)\s*:[\s\S]*?(?=\ndef\s+add_slide_|\Z)',
            code,
        )
        for block_match in blocks:
            page_num = int(block_match.group(1))
            block = block_match.group(0)
            layout_match = re.search(r'slide_layout\s*=\s*prs\.slide_layouts\[(\d+)\]', block)
            if layout_match:
                layout_indexes[page_num] = int(layout_match.group(1))
        return layout_indexes

    @staticmethod
    def _layout_type_matches(layout_type: str, layout_index: int) -> bool:
        normalized = re.sub(r'\s+', '', (layout_type or "")).lower()
        if not normalized:
            return True

        allowed_indexes = None
        if "封面" in normalized:
            allowed_indexes = {0, 4, 5, 7}
        elif "目录" in normalized:
            allowed_indexes = {4, 5, 7}
        elif "封底" in normalized or "结束" in normalized or "致谢" in normalized or "q&a" in normalized:
            allowed_indexes = {0, 4, 5, 7}
        elif (
            "内容" in normalized
            or "机制" in normalized
            or "建议" in normalized
            or "资源" in normalized
            or "分析" in normalized
            or "总结" in normalized
        ):
            allowed_indexes = {1, 3, 4, 5, 6}

        if allowed_indexes is None:
            return True
        return layout_index in allowed_indexes

    @staticmethod
    def _extract_code_page_titles(code: str) -> dict[int, str]:
        code_titles = {}
        blocks = re.finditer(
            r'def\s+add_slide_(\d+)\s*\(prs\)\s*:[\s\S]*?(?=\ndef\s+add_slide_|\Z)',
            code,
        )
        for block_match in blocks:
            page_num = int(block_match.group(1))
            block = block_match.group(0)
            title = ""

            docstring_match = re.search(r'"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\'', block)
            if docstring_match:
                docstring_text = (docstring_match.group(1) or docstring_match.group(2) or "").strip()
                if docstring_text:
                    docstring_title = docstring_text.splitlines()[0].strip()
                    if not PPTCodeExporter._is_generic_docstring_title(docstring_title):
                        title = docstring_title

            if not title:
                title_match = re.search(
                    r'(?:title|subtitle)\.text\s*=\s*(?:f?["“”]([^"\n“”]+)["“”]|f"([^"\n]+)")',
                    block,
                )
                if title_match:
                    title = (title_match.group(1) or title_match.group(2) or "").strip()

            if title:
                code_titles[page_num] = title

        return code_titles

    @classmethod
    def _validate_plan_alignment(cls, code: str, plan: str, plan_manifest: dict | None = None) -> dict:
        """跨阶段验证：检查生成的代码是否偏离了已确认的设计方案。

        返回:
            {
                "hard": [...],  # 明确不应放行的偏差
                "soft": [...],  # 仅告警的偏差
            }
        """
        result = {"hard": [], "soft": []}

        if not plan and not plan_manifest:
            return result

        # ── 1. 提取方案中的配色方案名称 ──
        theme_match = re.search(r'主题色.*?([^\s\|]+)', plan, re.IGNORECASE)
        if not theme_match:
            theme_match = re.search(r'配色方案.*?([^\s\|]+)', plan, re.IGNORECASE)
        if not theme_match:
            theme_match = re.search(r'(靛蓝瓷|琥珀|珊瑚红|森林绿|紫罗兰|海洋蓝|日落橙|极简灰|暗黑|樱花粉)', plan)

        scheme_name = theme_match.group(1).strip() if theme_match else None

        # 方案颜色映射
        SCHEME_COLORS = {
            '靛蓝瓷': {'bg': (248, 250, 252), 'text': (30, 58, 138), 'accent': (6, 182, 212)},
            '琥珀':   {'bg': (255, 251, 235), 'text': (255, 111, 0),   'accent': (220, 38, 38)},
            '珊瑚红': {'bg': (254, 242, 242), 'text': (239, 68, 68),   'accent': (249, 115, 22)},
            '森林绿': {'bg': (236, 253, 245), 'text': (27, 94, 32),    'accent': (16, 185, 129)},
            '紫罗兰': {'bg': (245, 240, 250), 'text': (60, 40, 80),    'accent': (128, 0, 255)},
            '海洋蓝': {'bg': (240, 249, 255), 'text': (2, 132, 199),   'accent': (14, 165, 233)},
            '日落橙': {'bg': (255, 247, 237), 'text': (234, 88, 12),   'accent': (251, 191, 36)},
            '极简灰': {'bg': (249, 250, 251), 'text': (55, 65, 81),    'accent': (107, 114, 128)},
            '暗黑':   {'bg': (17, 24, 39),    'text': (243, 244, 246), 'accent': (59, 130, 246)},
            '樱花粉': {'bg': (253, 242, 248), 'text': (219, 39, 119),  'accent': (244, 114, 182)},
        }

        scheme_colors = SCHEME_COLORS.get(scheme_name) if scheme_name else None

        # ── 2. 提取代码中使用的 RGBColor 值 ──
        rgb_pattern = r'RGBColor\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)'
        code_colors = re.findall(rgb_pattern, code)

        if scheme_colors:
            # 检查代码中是否使用了方案指定的颜色
            bg_color = (scheme_colors['bg'][0], scheme_colors['bg'][1], scheme_colors['bg'][2])
            text_color = (scheme_colors['text'][0], scheme_colors['text'][1], scheme_colors['text'][2])
            accent_color = (scheme_colors['accent'][0], scheme_colors['accent'][1], scheme_colors['accent'][2])

            # 检查是否有方案颜色出现在代码中（允许偏差，因为AI可能用不同方式表达）
            found_bg = any(c == bg_color for c in code_colors)
            found_text = any(c == text_color for c in code_colors)
            found_accent = any(c == accent_color for c in code_colors)

            if not found_bg and not found_text:
                result["soft"].append(
                    f"配色方案「{scheme_name}」未检测到：代码中未发现背景色 RGBColor({bg_color[0]},{bg_color[1]},{bg_color[2]}) "
                    f"或文字色 RGBColor({text_color[0]},{text_color[1]},{text_color[2]})"
                )

        # ── 3. 检查计划页码与页标题一致性 ──
        plan_titles = cls._extract_manifest_page_titles(plan_manifest or {}) or cls._extract_plan_page_titles(plan)
        plan_layouts = cls._extract_manifest_page_layouts(plan_manifest or {})
        code_titles = cls._extract_code_page_titles(code)
        code_layout_indexes = cls._extract_code_layout_indexes(code)

        if plan_titles and not code_titles:
            result["soft"].append("代码中未能提取到任何页标题，无法完成方案标题对齐校验")

        code_pages = {int(m.group(1)) for m in re.finditer(r'def\s+add_slide_(\d+)\(prs\)', code)}
        missing_pages = sorted(page for page in plan_titles if page not in code_pages)
        if missing_pages:
            result["hard"].append("计划中的以下页码未在代码中生成函数：" + "、".join(f"第{page}页" for page in missing_pages))

        for page_num, plan_title in sorted(plan_titles.items()):
            code_title = code_titles.get(page_num)
            if not code_title:
                result["soft"].append(f"第{page_num}页未能从代码中稳定提取标题，无法校验是否与方案标题“{plan_title}”一致")
                continue
            if not cls._page_titles_match(plan_title, code_title):
                result["soft"].append(
                    f"第{page_num}页标题与方案不一致：方案为“{plan_title}”，代码为“{code_title}”"
                )

        for page_num, layout_type in sorted(plan_layouts.items()):
            layout_index = code_layout_indexes.get(page_num)
            if layout_index is None:
                result["soft"].append(f"第{page_num}页未能稳定提取 slide_layout，无法校验是否符合方案布局“{layout_type}”")
                continue
            if not cls._layout_type_matches(layout_type, layout_index):
                result["hard"].append(
                    f"第{page_num}页布局与方案不一致：方案为“{layout_type}”，代码使用了 layout[{layout_index}]"
                )

        return result

    @staticmethod
    def _auto_fix_fill_solid(code: str) -> str:
        """自动修复 fill.solid() 相关错误：
        
        python-pptx 中 .solid() 返回 None，不能链式调用。
        AI 常犯两种错误：
        1. 忘记调用 .solid() → xxx.fill.fore_color.xxx = ... （缺少 .solid()）
        2. 链式调用 → xxx.fill.solid().fore_color.xxx = ... （.solid() 返回 None，不能继续 .fore_color）
        """
        import re
        lines = code.split('\n')
        result_lines = []
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                result_lines.append(line)
                continue

            # 情况2：链式调用 xxx.fill.solid().fore_color.xxx = ... → 拆成两行
            m_chain = re.search(r'(\s*)([\w.]+)\.fill\.solid\(\)\.fore_color(\.[\w.]+\s*=\s*.*)', line)
            if m_chain:
                indent, obj_ref, eq_and_rest = m_chain.group(1), m_chain.group(2), m_chain.group(3)
                result_lines.append(f'{indent}{obj_ref}.fill.solid()')
                result_lines.append(f'{indent}{obj_ref}.fill.fore_color{eq_and_rest}')
                continue

            # 情况1：缺少 .solid() → xxx.fill.fore_color.xxx = ... → 注入 .solid()
            m_missing = re.search(r'(\s*)([\w.]+)\.fill\.fore_color(\.[\w.]+\s*=\s*.*)', line)
            if m_missing:
                indent, obj_ref, eq_and_rest = m_missing.group(1), m_missing.group(2), m_missing.group(3)
                result_lines.append(f'{indent}{obj_ref}.fill.solid()')
                result_lines.append(f'{indent}{obj_ref}.fill.fore_color{eq_and_rest}')
            else:
                result_lines.append(line)
        return '\n'.join(result_lines)

    @staticmethod
    def _auto_fix_indentation(code: str) -> str:
        """自动修复缩进问题。
        
        策略：按函数拆分 → 逐个标准化缩进 → 重新拼接。
        每个函数的 body 相对于第一行非空内容做相对缩进归一化。"""
        import re
        
        # Step 1: 按 def add_slide_N(prs): 拆分代码块
        func_pattern = r'(def\s+add_slide_\d+\(prs\):[\s\S]*?)(?=\n\s*def\s+add_slide_|$)'
        matches = list(re.finditer(func_pattern, code))
        
        if not matches:
            # 退而求其次：按任意 def 拆分
            func_pattern = r'(def\s+\w+\([^)]*\):[\s\S]*?)(?=\n\s*def\s+|\nclass\s+|$)'
            matches = list(re.finditer(func_pattern, code))
        
        if not matches:
            return code  # 没有函数，直接返回
        
        fixed_parts = []
        for match in matches:
            func_code = match.group(1)
            fixed_func = PPTCodeExporter._normalize_function(func_code)
            fixed_parts.append(fixed_func)
        
        return '\n\n'.join(fixed_parts)
    
    @staticmethod
    def _normalize_function(func_code: str) -> str:
        """标准化单个函数的缩进。
        
        策略：
        1. 提取函数签名（def ...）
        2. 提取函数体所有行
        3. 检测嵌套块（if/for/with等），对块内内容做二级缩进
        4. 函数体直接内容统一为一级缩进（4空格）
        5. 如果函数体为空或只有空行/注释，插入 pass"""
        import re
        
        lines = func_code.split('\n')
        if not lines:
            return 'def dummy():\n    pass'
        
        # 找到函数签名行
        sig_idx = None
        for i, line in enumerate(lines):
            if re.match(r'^\s*def\s+', line.strip()):
                sig_idx = i
                break
        
        if sig_idx is None:
            return func_code  # 没有签名，原样返回
        
        sig_line = lines[sig_idx].strip()
        body_lines = lines[sig_idx + 1:]
        
        # 去除前导空行
        while body_lines and not body_lines[0].strip():
            body_lines.pop(0)
        
        # 如果函数体为空，添加 pass
        if not body_lines:
            return sig_line + '\n    pass'
        
        # 检查是否所有非空行都是纯注释/文档字符串（没有实际代码）
        has_code = False
        for bl in body_lines:
            stripped = bl.strip()
            if stripped and not stripped.startswith('#') and not stripped.startswith('"""'):
                has_code = True
                break
        
        # 如果只有注释/空行，添加 pass
        if not has_code:
            comment_lines = [bl for bl in body_lines if bl.strip()]
            result = [sig_line]
            for cl in comment_lines:
                result.append('    ' + cl.lstrip())
            result.append('    pass')
            return '\n'.join(result)
        
        # 归一化缩进：检测嵌套块，对块内内容做二级缩进
        fixed_body = []
        block_depth = 0  # 当前嵌套深度（0=函数体直接层，1=if/for/with等内部）
        
        for bl in body_lines:
            if not bl.strip():
                fixed_body.append('')
                continue
            stripped = bl.lstrip()
            
            # 检测是否是块开始行（if/for/while/with/try/else/elif/except）
            is_block_start = bool(re.match(r'^(if |for |while |with |elif |else:|try:|except[(:]|finally:)', stripped))
            
            # 检测是否是 dedent（缩进比之前少，说明块结束了）
            raw_indent = len(bl) - len(stripped)
            expected_indent = (1 + block_depth) * 4
            if raw_indent < expected_indent and block_depth > 0:
                # 缩进减少了，需要回退深度
                # 计算应该回退到哪个层级
                new_depth = max(0, raw_indent // 4 - 1)
                if new_depth < block_depth:
                    block_depth = new_depth
            
            indent_level = 1 + block_depth
            fixed_body.append(' ' * (indent_level * 4) + stripped)
            
            # 如果当前行是块开始，深度+1
            if is_block_start:
                block_depth += 1
        
        return sig_line + '\n' + '\n'.join(fixed_body)

    @staticmethod
    def _auto_fix_length_property_access(code: str) -> str:
        """自动修复 AI 把 Inches()/Pt() 误当成带属性的长度对象的错误写法。"""
        import re
        fixed = code
        patterns = [
            (r'Inches\(([^\n\r\)]*)\)\.(left|top|width|height|x|y|inches|cm|mm|pt|emu)\b', r'Inches(\1)'),
            (r'Pt\(([^\n\r\)]*)\)\.(left|top|width|height|font_size)\b', r'Pt(\1)'),
            (r'([A-Za-z_][\w\.\[\]]*)\.emu\b', r'_safe_length_emu(\1)'),
            (r'([A-Za-z_][\w\.\[\]]*)\.inches\b', r'_safe_length_inches(\1)'),
            (r'([A-Za-z_][\w\.\[\]]*)\.cm\b', r'_safe_length_cm(\1)'),
            (r'([A-Za-z_][\w\.\[\]]*)\.mm\b', r'_safe_length_mm(\1)'),
            (r'([A-Za-z_][\w\.\[\]]*)\.pt\b', r'_safe_length_pt(\1)'),
        ]
        for pattern, replacement in patterns:
            fixed = re.sub(pattern, replacement, fixed)
        return fixed

    @staticmethod
    def _auto_fix_paragraph_color(code: str) -> str:
        """自动修复段落颜色 API 错误。
        
        常见错误：
        1. paragraph.color.rgb = ... → paragraph.font.color.rgb = ...
        2. para.color.rgb = ... → para.font.color.rgb = ...
        
        python-pptx 中，Paragraph 对象没有 color 属性，必须通过 font.color 访问。
        """
        import re
        lines = code.split('\n')
        result_lines = []
        for line in lines:
            # 匹配：xxx.color.rgb = ... （其中 xxx 是段落变量）
            # 排除已经是 xxx.font.color.rgb 的情况
            if '.font.color.rgb' not in line and re.search(r'\w+\.color\.rgb\s*=', line):
                # 将 .color.rgb 替换为 .font.color.rgb
                fixed_line = re.sub(r'(\w+)\.color\.rgb(\s*=)', r'\1.font.color.rgb\2', line)
                result_lines.append(fixed_line)
            else:
                result_lines.append(line)
        return '\n'.join(result_lines)

    @staticmethod
    def _auto_fix_line_font_access(code: str) -> str:
        """自动修复 LineFormat 对象的 font 属性访问错误。
        
        常见错误：
        1. shape.line.font.size = Pt(12) → 应该删除或改为 shape.line.width
        2. line_format.font.color.rgb = ... → 应该删除（线条没有字体属性）
        3. xxx.line.font.xxx = ... → 任何 .line.font. 的访问都是错误的
        4. line.font.xxx = ... → 直接使用 line 变量时的错误
        5. line_xxx.font.xxx / xxx_line.font.xxx → 包含line的变量名的font访问
        
        python-pptx 中，LineFormat 对象表示线条样式，没有 font 属性。
        这类代码通常是 AI 混淆了文本框和线条的 API。
        """
        import re
        lines = code.split('\n')
        result_lines = []
        fixed_count = 0
        line_aliases = set()
        
        # ── 调试：打印所有包含 .font. 的行 ──
        print("\n[DEBUG] 扫描所有包含 .font. 的代码行：")
        for i, line in enumerate(lines):
            if '.font.' in line and not line.strip().startswith('#'):
                try:
                    print(f"  行{i+1}: {line.strip()[:100]}")
                except UnicodeEncodeError:
                    # Windows GBK 编码问题，跳过无法打印的行
                    print(f"  行{i+1}: [包含特殊字符，已跳过]")
        print()
        
        for line in lines:
            stripped = line.strip()
            # 跳过空行和注释行
            if not stripped or stripped.startswith('#'):
                result_lines.append(line)
                continue

            # 记录由 `.line` 派生出来的别名变量，避免后续 `border.font` 之类漏网。
            direct_alias_match = re.match(r'^\s*([A-Za-z_]\w*)\s*=\s*.+?\.line\s*$', line)
            if direct_alias_match:
                line_aliases.add(direct_alias_match.group(1))

            alias_copy_match = re.match(r'^\s*([A-Za-z_]\w*)\s*=\s*([A-Za-z_]\w*)\s*$', line)
            if alias_copy_match and alias_copy_match.group(2) in line_aliases:
                line_aliases.add(alias_copy_match.group(1))
                
            # 检测各种可能的错误模式
            has_error = False
            error_pattern = ""
            
            # 模式1: .line.font. (最明显)
            if re.search(r'\.line\.font\.', line):
                has_error = True
                error_pattern = ".line.font."
            
            # 模式2: .line.font (后面有空格或其他字符)
            elif re.search(r'\.line\.font\s', line):
                has_error = True
                error_pattern = ".line.font "
            
            # 模式3: line.font. (直接以line开头的变量)
            elif re.search(r'\bline\.font\.', line):
                has_error = True
                error_pattern = "line.font."
            
            # 模式4: xxx_line.font. / line_xxx.font. (包含line的变量名)
            # 匹配模式：任意单词字符 + line + 可选的下划线和单词字符 + .font.
            elif re.search(r'\w*line\w*\.font\.', line):
                has_error = True
                error_pattern = "xxx_line.font."
            
            # 模式5: line_format.font. / lineFormat.font. 等常见命名
            elif re.search(r'line[_\w]*\.font\.', line, re.IGNORECASE):
                has_error = True
                error_pattern = "line_format.font."
            
            # 模式6（兜底）: 任何 .line 变量的 .font 访问
            # 匹配: variable.line.font.xxx 或 line_var.font.xxx
            # 关键：检测是否有 .line 后面跟着 .font
            elif re.search(r'\.line\.\w*\.font\.', line) or re.search(r'\b\w*line\w*\.font\.', line):
                has_error = True
                error_pattern = "variable.line.font."
            
            # 模式7（最强兜底）: 任何 xxx.line.font.yyy 模式
            # 不管变量名是什么，只要有 .line.font. 就注释掉
            elif '.line.font.' in line:
                has_error = True
                error_pattern = ".line.font. (literal)"

            # 模式8：别名变量来自 `.line`，随后访问 `.font`
            elif line_aliases:
                alias_pattern = r'\b(?:' + '|'.join(re.escape(alias) for alias in sorted(line_aliases)) + r')\.font(?:\.|\s|$)'
                if re.search(alias_pattern, line):
                    has_error = True
                    error_pattern = "line_alias.font."
            
            if has_error:
                # 策略：直接注释掉该行，并添加说明
                indent = line[: len(line) - len(line.lstrip())]
                sanitized_original = stripped.replace("*/", "* /")
                noop_line = (
                    f"{indent}pass  # [AUTO-FIX] 已禁用 LineFormat.font 访问: "
                    f"{sanitized_original}"
                )
                result_lines.append(noop_line)
                print(f"    [AUTO-FIX] [{error_pattern}] 已禁用: {stripped[:80]}")
                fixed_count += 1
            else:
                result_lines.append(line)
        
        if fixed_count > 0:
            print(f"    [AUTO-FIX] 共修复 {fixed_count} 处 line.font 错误")
        # #region debug-point B:line-font-fix-summary
        _report_debug_event("B", "backend/ppt_code_exporter.py:_auto_fix_line_font_access", "[DEBUG] line/font 静态修复摘要", {"fixed_count": fixed_count, "line_aliases": sorted(line_aliases)[:20]})
        # #endregion
        
        return '\n'.join(result_lines)

    @staticmethod
    def _auto_fix_common_errors(code: str) -> str:
        """自动修复其他常见的 python-pptx 错误。
        
        包括：
        1. text_frame.paragraphs[i].color → text_frame.paragraphs[i].font.color
        2. shape.text_frame.color → shape.text_frame.paragraphs[0].font.color
        3. 明确的模板日期占位符 → 置空字符串
        4. 其他常见的属性访问错误
        """
        import re
        lines = code.split('\n')
        result_lines = []
        
        for line in lines:
            fixed_line = line
            
            # 修复1: paragraph.color → paragraph.font.color
            # 匹配模式: .paragraphs[X].color 或 .paragraph.color
            if re.search(r'\.paragraphs?\[?\d*\]?\.color', fixed_line):
                fixed_line = re.sub(
                    r'(\.paragraphs?\[?\d*\]?)\.color',
                    r'\1.font.color',
                    fixed_line
                )
                if fixed_line != line:
                    print(f"    [AUTO-FIX] 修复 paragraph.color → paragraph.font.color")
            
            # 修复2: text_frame.color → text_frame.paragraphs[0].font.color
            if re.search(r'\.text_frame\.color', fixed_line) and '.paragraphs' not in fixed_line:
                fixed_line = re.sub(
                    r'(\.text_frame)\.color',
                    r'\1.paragraphs[0].font.color',
                    fixed_line
                )
                if fixed_line != line:
                    print(f"    [AUTO-FIX] 修复 text_frame.color → text_frame.paragraphs[0].font.color")
            
            # 修复3: shape.color → shape.fill.fore_color (对于形状填充颜色)
            # 注意：这个需要谨慎，因为 shape 可能有多种颜色属性
            # 只在明显是填充颜色的情况下修复
            if re.search(r'shape\.color\s*=', fixed_line) and 'fill' not in fixed_line:
                fixed_line = re.sub(
                    r'shape\.color\s*=',
                    'shape.fill.fore_color.rgb =',
                    fixed_line
                )
                if fixed_line != line:
                    print(f"    [AUTO-FIX] 修复 shape.color → shape.fill.fore_color.rgb")

            # 修复4: 明确的日期模板占位符 → 置空，避免因“日期：2024年X月”这类模板残留导致导出失败
            placeholder_date_patterns = [
                r'([\'"])\s*日期[：:]\s*(?:2024年X月|XXXX年XX月|XXXX年X月|202X年XX月)\s*\1',
                r'([\'"])\s*(?:2024年X月|XXXX年XX月|XXXX年X月|202X年XX月)\s*\1',
            ]
            original_after_shape_fix = fixed_line
            for pattern in placeholder_date_patterns:
                fixed_line = re.sub(pattern, '""', fixed_line)
            if fixed_line != original_after_shape_fix:
                print("    [AUTO-FIX] 修复模板日期占位符 → 空字符串")
            
            result_lines.append(fixed_line)
        
        return '\n'.join(result_lines)

    @staticmethod
    def _auto_fix_forbidden_runtime_access(code: str) -> str:
        """清理 AI 生成的元编程/反射式访问，避免命中安全检查。

        常见场景是模型为了“安全判断颜色常量是否存在”而生成 globals()/locals()。
        这些在当前受限执行环境里没有必要，因为白名单常量已预注入命名空间。
        """
        import re

        fixed = code

        # 颜色白名单常量：直接引用即可，不需要 globals()/locals() 检查
        constant_names = "|".join(re.escape(name) for name in PREDEFINED_COLOR_CONSTANTS.keys())

        patterns = [
            (rf'globals\(\)\.get\(\s*["\']({constant_names})["\']\s*,\s*([^)]+?)\)', r'\1'),
            (rf'locals\(\)\.get\(\s*["\']({constant_names})["\']\s*,\s*([^)]+?)\)', r'\1'),
            (rf'globals\(\)\[\s*["\']({constant_names})["\']\s*\]', r'\1'),
            (rf'locals\(\)\[\s*["\']({constant_names})["\']\s*\]', r'\1'),
            (rf'["\']({constant_names})["\']\s+in\s+globals\(\)', 'True'),
            (rf'["\']({constant_names})["\']\s+in\s+locals\(\)', 'True'),
        ]

        for pattern, replacement in patterns:
            fixed = re.sub(pattern, replacement, fixed)

        # 对于非白名单的 globals/locals 显式访问，直接置为安全默认值，避免进入 AST 拦截。
        fixed = re.sub(r'globals\(\)\.get\(\s*["\'][^"\']+["\']\s*,\s*([^)]+?)\)', r'\1', fixed)
        fixed = re.sub(r'locals\(\)\.get\(\s*["\'][^"\']+["\']\s*,\s*([^)]+?)\)', r'\1', fixed)
        fixed = re.sub(r'["\'][^"\']+["\']\s+in\s+globals\(\)', 'False', fixed)
        fixed = re.sub(r'["\'][^"\']+["\']\s+in\s+locals\(\)', 'False', fixed)

        # 兜底：如果还有残留的 globals()/locals()，统一替换成安全查表对象，
        # 既避免 AST 命中危险函数，也避免后续 `['key']` 访问抛 KeyError。
        fixed = re.sub(r'\bglobals\(\)', '_SAFE_GLOBALS', fixed)
        fixed = re.sub(r'\blocals\(\)', '_SAFE_GLOBALS', fixed)

        return fixed

    @staticmethod
    def _aggressive_indent_fix(code: str, error_msg: str) -> str:
        """激进的缩进修复：当标准修复失败时使用。
        
        策略：
        1. 按函数拆分
        2. 对每个函数，重新标准化所有行的缩进
        3. 确保每个函数体至少有 pass 语句
        4. 处理常见的 AI 生成错误模式
        """
        import re
        import ast
        
        print("  [AGGRESSIVE-FIX] 开始激进缩进修复...")
        
        # 按函数拆分
        func_pattern = r'(def\s+add_slide_\d+\(prs\):[\s\S]*?)(?=\n\s*def\s+add_slide_|$)'
        matches = list(re.finditer(func_pattern, code))
        
        if not matches:
            print("  [AGGRESSIVE-FIX] 未找到任何函数定义，返回原代码")
            return code
        
        fixed_funcs = []
        for match in matches:
            func_code = match.group(1).strip()
            fixed_func = PPTCodeExporter._normalize_function_aggressive(func_code)
            fixed_funcs.append(fixed_func)
        
        result = '\n\n'.join(fixed_funcs)
        print(f"  [AGGRESSIVE-FIX] 修复完成，共 {len(fixed_funcs)} 个函数")
        return result
    
    @staticmethod
    def _normalize_function_aggressive(func_code: str) -> str:
        """激进的函数标准化：强制统一缩进，但保留控制流结构的嵌套关系。"""
        import re
        
        lines = func_code.split('\n')
        if not lines:
            return 'def dummy():\n    pass'
        
        # 找到函数签名
        sig_idx = None
        for i, line in enumerate(lines):
            if re.match(r'^\s*def\s+', line.strip()):
                sig_idx = i
                break
        
        if sig_idx is None:
            return func_code
        
        sig_line = lines[sig_idx].strip()
        body_lines = lines[sig_idx + 1:]
        
        # 去除前导空行
        while body_lines and not body_lines[0].strip():
            body_lines.pop(0)
        
        # 如果函数体为空，添加 pass
        if not body_lines:
            return sig_line + '\n    pass'
        
        # 智能缩进修复：识别控制流关键字并保持嵌套结构
        fixed_body = []
        indent_stack = [1]  # 当前缩进级别栈（以4空格为单位）
        control_keywords = {'for', 'if', 'while', 'try', 'with', 'elif', 'else', 'except', 'finally'}
        
        for bl in body_lines:
            stripped = bl.strip()
            if not stripped:
                fixed_body.append('')
                continue
            
            # 检测是否是控制流语句的结尾（减少缩进）
            # 简单启发式：如果行首有 dedent 关键字（如 else, elif, except, finally）
            first_word = stripped.split()[0] if stripped.split() else ''
            if first_word in {'else', 'elif', 'except', 'finally'} and len(indent_stack) > 1:
                indent_stack.pop()
            
            # 计算当前缩进
            current_indent = indent_stack[-1] * 4
            fixed_body.append(' ' * current_indent + stripped)
            
            # 检测是否是控制流语句的开始（增加缩进）
            # 检查是否以控制流关键字开头并以冒号结尾
            if any(stripped.startswith(kw + ' ') or stripped.startswith(kw + '(') for kw in control_keywords):
                if stripped.endswith(':'):
                    indent_stack.append(current_indent // 4 + 1)
        
        # 检查是否只有注释/空行
        has_code = any(bl.strip() and not bl.strip().startswith('#') for bl in body_lines)
        if not has_code:
            fixed_body.append('    pass')
        
        return sig_line + '\n' + '\n'.join(fixed_body)
    
    def _print_error_context(self, code: str, error: SyntaxError):
        """打印语法错误附近的代码上下文。"""
        try:
            lines = code.split('\n')
            error_line = error.lineno if error.lineno else 0
            start = max(0, error_line - 5)
            end = min(len(lines), error_line + 5)
            
            print(f"\n[ERROR CONTEXT] 错误发生在第 {error_line} 行附近：")
            for i in range(start, end):
                marker = ">>> " if i == error_line - 1 else "    "
                print(f"{marker}{i+1:4d} | {lines[i]}")
        except:
            pass

    @staticmethod
    def _apply_custom_theme(prs):
        """为演示文稿应用自定义主题（配色 + 字体 + 背景样式）"""
        from pptx.oxml.ns import qn
        from lxml import etree
        
        # 获取或创建主题部分
        try:
            theme_part = prs.part.related_parts.get('http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme')
        except:
            theme_part = None
        
        if theme_part is None:
            # 创建自定义主题 XML
            theme_xml = etree.fromstring(b'''<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="CustomTheme">
                <a:themeElements>
                    <a:clrScheme name="Custom">
                        <a:dk1><a:srgbClr val="1E3A8A"/></a:dk1>
                        <a:lt1><a:srgbClr val="F8FAFC"/></a:lt1>
                        <a:dk2><a:srgbClr val="06B6D4"/></a:dk2>
                        <a:lt2><a:srgbClr val="E0F2FE"/></a:lt2>
                        <a:accent1><a:srgbClr val="0A5C8C"/></a:accent1>
                        <a:accent2><a:srgbClr val="2EC4B6"/></a:accent2>
                        <a:accent3><a:srgbClr val="F59E0B"/></a:accent3>
                        <a:accent4><a:srgbClr val="8B5CF6"/></a:accent4>
                        <a:hlink><a:srgbClr val="3B82F6"/></a:hlink>
                        <a:folHlink><a:srgbClr val="A78BFA"/></a:folHlink>
                    </a:clrScheme>
                    <a:fontScheme name="Custom">
                        <a:majorFont>
                            <a:latin typeface="Microsoft YaHei"/>
                            <a:ea typeface="Microsoft YaHei"/>
                        </a:majorFont>
                        <a:minorFont>
                            <a:latin typeface="Microsoft YaHei"/>
                            <a:ea typeface="Microsoft YaHei"/>
                        </a:minorFont>
                    </a:fontScheme>
                </a:themeElements>
            </a:theme>''')
            theme_part = prs.part.relate_to(theme_xml, 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme')
        
        print("  [THEME] 已应用自定义主题（靛蓝瓷配色 + 微软雅黑字体）")

    def generate_ppt(self, planned_slides: int = None) -> bytes:
        """安全执行代码并生成 PPTX 字节流

        Args:
            planned_slides: 计划页数（来自 Phase 1 的设计方案）。如果提供，会在导出前校验实际收到的代码片段数量。
        """
        # ── 第1层：AST 预检查 + 自动修复（缩进、.fill.solid()、Inches/Pt属性）──
        # 先清理每个代码片段：去除行尾空白，确保函数定义从行首开始
        cleaned_strings = []
        for cs in self.code_strings:
            lines = cs.split('\n')
            fixed_lines = []
            for line in lines:
                if line.lstrip().startswith('def add_slide_'):
                    # 确保函数定义从行首开始
                    fixed_lines.append(line.lstrip())
                else:
                    # 去除行尾空白（包括 \r, trailing spaces/tabs）
                    fixed_lines.append(line.rstrip())
            cleaned_strings.append('\n'.join(fixed_lines).rstrip())  # 去除末尾空行/空白
        full_code = '\n\n'.join(cleaned_strings)
        
        # ── 第0步：校验代码片段数量、函数编号连续性与计划页数是否一致 ──
        actual_count = len(self.code_strings)
        defined_numbers = [int(num) for num in re.findall(r'def\s+add_slide_(\d+)\(prs\):', full_code)]
        number_counter = Counter(defined_numbers)
        unique_numbers = sorted(number_counter.keys())
        duplicate_numbers = sorted(num for num, count in number_counter.items() if count > 1)
        manifest_total = self._extract_manifest_total_slides(self.plan_manifest)
        effective_planned_slides = planned_slides if planned_slides is not None else manifest_total
        expected_total = effective_planned_slides if effective_planned_slides is not None else actual_count
        expected_numbers = list(range(1, expected_total + 1))
        missing_numbers = [num for num in expected_numbers if num not in number_counter]
        unexpected_numbers = [num for num in unique_numbers if num < 1 or num > expected_total]

        print(
            f"\n[SLIDE-CHECK] 计划页数: {planned_slides}, manifest页数: {manifest_total}, "
            f"生效页数: {effective_planned_slides}, 实际收到代码片段数: {actual_count}"
        )
        print(f"[SLIDE-CHECK] 代码中定义的页号: {unique_numbers}")

        if effective_planned_slides is not None and actual_count < effective_planned_slides:
            missing = effective_planned_slides - actual_count
            raise RuntimeError(
                f"PPT 页数不足：期望 {effective_planned_slides} 页，但只收到 {actual_count} 页的代码片段。"
                f"缺失 {missing} 页（第{actual_count + 1}页到第{effective_planned_slides}页）。"
                f"\n可能原因：AI 在生成代码时提前停止，没有完成所有页面的输出。\n"
                f"请重新生成 PPT 代码。"
            )

        numbering_issues = []
        if duplicate_numbers:
            numbering_issues.append(f"存在重复页函数编号：{duplicate_numbers}")
        if missing_numbers:
            numbering_issues.append(f"缺少页函数编号：{missing_numbers}")
        if unexpected_numbers:
            numbering_issues.append(f"存在超出范围的页函数编号：{unexpected_numbers}")

        if numbering_issues:
            raise RuntimeError(
                "PPT 页函数编号校验失败：" + "；".join(numbering_issues) +
                f"。期望页号范围为 1..{expected_total}，请重新生成 PPT 代码。"
            )

        # ── 第1步：先进行缩进修复（在 AST 检查之前）──
        full_code = self._auto_fix_forbidden_runtime_access(full_code)
        safety_check(full_code)
        
        # ── 验证缩进修复后的代码是否可以被 Python 解析 ──
        parse_errors = []
        try:
            ast.parse(full_code)
        except SyntaxError as e:
            parse_errors.append(f"第一次解析失败：{e}")
            print(f"[WARN] {parse_errors[-1]}")
        
        # ── 调试：打印修复后的代码结构 ──
        print(f"\n[DEBUG] 修复后代码总行数: {len(full_code.split(chr(10)))}")
        lines = full_code.split('\n')
        for i, line in enumerate(lines):
            if 'def add_slide_' in line:
                # 打印函数签名及后面5行
                print(f"\n[DEBUG] === {line.strip()} ===")
                for j in range(i+1, min(i+6, len(lines))):
                    marker = ">>> " if lines[j].strip() else "    "
                    print(f"{marker}{j+1:4d} | {lines[j]}")
        
        # ── 调试：打印修复前的关键代码片段 ──
        print("\n[AUTO-FIX] === 开始自动修复流程 ===")
        
        full_code = self._auto_fix_fill_solid(full_code)
        full_code = self._auto_fix_length_property_access(full_code)
        full_code = self._auto_fix_paragraph_color(full_code)
        
        # ── 调试：在 line.font 修复前，检查是否有 .line.font. 模式 ──
        import re as debug_re
        line_font_before = debug_re.findall(r'\w*\.?line\.font\.\w+', full_code)
        if line_font_before:
            print(f"\n[DEBUG-BEFORE] 发现 {len(line_font_before)} 处 .line.font. 模式：")
            for match in line_font_before[:5]:
                print(f"  - {match}")
        else:
            print("\n[DEBUG-BEFORE] 未发现 .line.font. 模式（可能被前面的修复移除了）")
        
        full_code = self._auto_fix_line_font_access(full_code)
        full_code = self._auto_fix_common_errors(full_code)
        
        # ── 二次验证：如果缩进修复后仍有语法错误，尝试更激进的修复 ──
        try:
            ast.parse(full_code)
            print("[OK] 代码语法检查通过")
        except SyntaxError as e:
            print(f"[WARN] 代码仍有语法错误，尝试激进修复: {e}")
            full_code = self._aggressive_indent_fix(full_code, str(e))
            
            # 再次验证
            try:
                ast.parse(full_code)
                print("[OK] 激进修复后语法检查通过")
            except SyntaxError as e2:
                print(f"[ERROR] 激进修复仍失败: {e2}")
                # 打印错误附近的代码上下文
                self._print_error_context(full_code, e2)
        
        # ── 调试：打印修复后的关键代码片段 ──
        print("\n[AUTO-FIX] === 自动修复流程完成 ===")
        
        # 检查是否还有残留的 .line.font. 模式（跳过注释行）
        import re as regex_module
        remaining_line_font = []
        for line in full_code.split('\n'):
            stripped = line.strip()
            # 跳过纯注释行
            if stripped.startswith('#'):
                continue
            # 对于包含注释的代码行，只检查注释前的部分
            if '#' in line:
                code_part = line.split('#')[0]
                # 更严格的模式：必须包含 .line.font. 或 xxx_line.font.
                matches = regex_module.findall(r'\w*\.line\.font\.\w+', code_part)
                matches += regex_module.findall(r'\b\w*line\w*\.font\.\w+', code_part)
                remaining_line_font.extend(matches)
            else:
                # 更严格的模式：必须包含 .line.font. 或 xxx_line.font.
                matches = regex_module.findall(r'\w*\.line\.font\.\w+', line)
                matches += regex_module.findall(r'\b\w*line\w*\.font\.\w+', line)
                remaining_line_font.extend(matches)
        
        if remaining_line_font:
            print(f"\n[WARNING] 检测到 {len(remaining_line_font)} 处未被修复的 line.font 错误：")
            for match in remaining_line_font[:10]:  # 最多显示10个
                print(f"  - {match}")
            print("\n[AUTO-FIX-DEBUG] 这些错误可能是由于变量名不包含 'line' 导致的")
            print("[AUTO-FIX-DEBUG] 建议：在AI提示词中明确禁止使用 .line.font. 模式")

        # 质量检查：检测占位符/模板残留内容
        banned_markers = [
            # 通用占位符（大小写变体）
            'XXX', 'xxx', 'XxX', 'xXx', '***', '???', '___',
            # 日期相关（多种格式）
            '2024年X月', 'XXXX年XX月', 'XXXX年X月', '202X年XX月',
            '日期：XXX', '时间：XXX', 'Date: XXX', 'Time: XXX',
            # 人员信息（多种表述）
            '汇报人：XXX', '作者：XXX', '演讲者：XXX', '讲师：XXX',
            '姓名：XXX', 'Name: XXX', 'Presenter: XXX',
            # 区域占位
            '二维码占位区', 'LOGO占位', '图片占位', '图表占位',
            'Placeholder', '[图片]', '[图表]', '[二维码]',
            # 邮箱模式（更全面的检测）
            'contact@', 'email@', '@example.com', '默认邮箱',
            'your@email', 'info@', 'support@', 'admin@',
            # 标题占位（多种表述）
            '演示文稿总标题', '页面标题', '副标题', '标题文本',
            'Title Here', 'Slide Title', 'Your Title',
            # 示例内容（多语言）
            '示例文本', 'Lorem ipsum', '测试内容', 'Sample Text',
            'Example Content', 'Demo Text', 'Test Content',
            # 联系方式占位
            '联系电话：XXX', '电话：XXX', 'Phone: XXX',
            '地址：XXX', 'Address: XXX', '网址：XXX', 'Website: XXX',
            # 其他常见占位符
            '在此处添加', '请替换为', '填写具体内容',
            'Add content here', 'Replace with', 'Insert text',
        ]
        
        # 质量检查：只检查非注释行的代码，并且只检查字符串字面量中的内容
        code_lines_for_check = []
        for line in full_code.split('\n'):
            stripped = line.strip()
            # 跳过空行和纯注释行
            if not stripped or stripped.startswith('#'):
                continue
            # 对于包含注释的代码行，只检查注释前的部分
            if '#' in line:
                code_part = line.split('#')[0]
                code_lines_for_check.append(code_part)
            else:
                code_lines_for_check.append(line)
        
        code_content = '\n'.join(code_lines_for_check)
        
        # 提取所有字符串字面量，并附带所在页函数线索
        import re as regex_module
        string_entries = []
        current_page = None
        string_pattern = regex_module.compile(r'"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\'|([\'"])(.*?)\3')

        for line in code_content.split('\n'):
            page_match = regex_module.match(r'\s*def\s+add_slide_(\d+)\(prs\):', line)
            if page_match:
                current_page = int(page_match.group(1))

            for match in string_pattern.finditer(line):
                text = next(
                    (
                        group for group in match.groups()
                        if isinstance(group, str) and group and group not in {"'", '"'}
                    ),
                    ""
                )
                cleaned_text = text.strip()
                if not cleaned_text:
                    continue
                string_entries.append({
                    "text": cleaned_text,
                    "page": current_page,
                })
        
        # 在字符串字面量中检测占位符
        hit_markers = []
        hit_details = []
        for marker in banned_markers:
            for entry in string_entries:
                text = entry["text"]
                matched = _contains_placeholder_marker(text, marker)
                if matched:
                    if marker not in hit_markers:
                        hit_markers.append(marker)
                    if len(hit_details) < 6:
                        snippet = text if len(text) <= 60 else text[:57] + "..."
                        page_hint = f"第{entry['page']}页附近" if entry["page"] is not None else "页码未定位"
                        hit_details.append(f"{page_hint}：命中“{marker}” -> “{snippet}”")
                    break
        
        if hit_markers:
            detail_text = ""
            if hit_details:
                detail_text = "\n命中线索：\n- " + "\n- ".join(hit_details)
            raise RuntimeError(
                'PPT 质量检查未通过：检测到占位符/模板残留内容：' + '、'.join(hit_markers) +
                '。请重新生成，确保严格按照确认方案输出真实内容。' + detail_text
            )

        # ── 跨阶段验证：检查代码是否偏离已确认的设计方案 ──
        plan_alignment = self._validate_plan_alignment(full_code, self.plan, self.plan_manifest)
        hard_deviations = plan_alignment.get("hard", [])
        soft_deviations = plan_alignment.get("soft", [])
        if hard_deviations:
            raise RuntimeError(
                "PPT 方案对齐校验未通过：\n- " + "\n- ".join(hard_deviations)
            )
        if soft_deviations:
            deviation_msg = "PPT 设计方案校验警告（非致命）：\n" + "\n".join(f"  - {d}" for d in soft_deviations)
            print(f"\n[PLAN-CHECK] {deviation_msg}")

        # ── 第2层：受限命名空间 ──
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor
        from pptx.enum.text import PP_ALIGN
        from pptx.enum.shapes import MSO_SHAPE

        # 安装 LineFormat.font 兼容层，兜底 AI 生成的错误 line/font 访问。
        _install_line_format_font_guard()
        # #region debug-point A:guard-status-before-exec
        from pptx.dml.line import LineFormat as _DebugLineFormat
        _report_debug_event("A", "backend/ppt_code_exporter.py:generate_ppt", "[DEBUG] 进入 exec 前兼容层状态", {"has_font": hasattr(_DebugLineFormat, "font"), "module": getattr(_DebugLineFormat, "__module__", ""), "planned_slides": planned_slides, "code_string_count": len(self.code_strings)})
        # #endregion

        def safe_inches(value):
            return _LengthProxy(Inches(value))

        def safe_pt(value):
            return _PointProxy(Pt(value))

        def _unwrap_length_like(value):
            if isinstance(value, (tuple, list)):
                if not value:
                    return 0
                return _unwrap_length_like(value[0])
            return value

        def _safe_length_emu(value):
            value = _unwrap_length_like(value)
            if hasattr(value, 'emu'):
                return int(value.emu)
            try:
                return int(value)
            except Exception:
                return 0

        def _safe_length_inches(value):
            value = _unwrap_length_like(value)
            if hasattr(value, 'inches'):
                return float(value.inches)
            try:
                return float(value) / _LengthProxy.EMU_PER_INCH
            except Exception:
                return 0.0

        def _safe_length_cm(value):
            value = _unwrap_length_like(value)
            if hasattr(value, 'cm'):
                return float(value.cm)
            try:
                return float(value) / _LengthProxy.EMU_PER_CM
            except Exception:
                return 0.0

        def _safe_length_mm(value):
            value = _unwrap_length_like(value)
            if hasattr(value, 'mm'):
                return float(value.mm)
            try:
                return float(value) / _LengthProxy.EMU_PER_MM
            except Exception:
                return 0.0

        def _safe_length_pt(value):
            value = _unwrap_length_like(value)
            if hasattr(value, 'pt'):
                return float(value.pt)
            try:
                return float(value) / _LengthProxy.EMU_PER_PT
            except Exception:
                return 0.0

        safe_globals = _SafeLookupDict()

        prs = Presentation()
        prs.slide_width = safe_inches(13.333)
        prs.slide_height = safe_inches(7.5)
        
        # 应用自定义主题
        # self._apply_custom_theme(prs)

        # ── 预定义白名单颜色常量：与提示词保持一致，只允许这组有限常量 ──
        color_namespace = {
            name: RGBColor(*rgb) for name, rgb in PREDEFINED_COLOR_CONSTANTS.items()
        }

        namespace = {
            'Presentation': Presentation,
            'Inches': safe_inches,
            'Pt': safe_pt,
            'RGBColor': RGBColor,
            'PP_ALIGN': PP_ALIGN,
            'MSO_SHAPE': MSO_SHAPE,
            'prs': prs,
            '_safe_length_emu': _safe_length_emu,
            '_safe_length_inches': _safe_length_inches,
            '_safe_length_cm': _safe_length_cm,
            '_safe_length_mm': _safe_length_mm,
            '_safe_length_pt': _safe_length_pt,
            '_SAFE_GLOBALS': safe_globals,
        }
        namespace.update(color_namespace)
        safe_globals.update(namespace)

        # ── 第3层：超时执行（线程方式） ──
        result = {'success': False, 'error': None}
        thread = threading.Thread(target=_thread_target, args=(full_code, namespace, result))
        thread.daemon = True
        thread.start()
        thread.join(timeout=30)  # 30秒超时

        if thread.is_alive():
            raise TimeoutError("代码执行超时（超过30秒），可能存在死循环")

        if not result['success']:
            error_msg = result['error']
            # 如果是缩进错误，尝试打印问题行
            if 'unindent' in error_msg or 'indent' in error_msg.lower():
                lines = full_code.split('\n')
                try:
                    line_num = int(error_msg.split('line')[1].split(',')[0])
                    start = max(0, line_num - 5)
                    end = min(len(lines), line_num + 3)
                    context = '\n'.join(f'  {i+1:4d} | {lines[i]}' for i in range(start, end))
                    print(f"\n[INDENT ERROR] 缩进问题上下文（line ~{line_num}）：")
                    print(context)
                except:
                    pass
            undefined_name_match = re.search(r"name '([A-Z][A-Z0-9_]+)' is not defined", error_msg)
            if undefined_name_match:
                undefined_name = undefined_name_match.group(1)
                allowed_names = "、".join(PREDEFINED_COLOR_CONSTANTS.keys())
                raise RuntimeError(
                    f"代码执行失败：检测到未定义常量 `{undefined_name}`。\n"
                    f"颜色请优先直接使用 RGBColor(r, g, b)；如果必须复用颜色，只允许以下白名单常量：{allowed_names}。"
                )
            raise RuntimeError(f"代码执行失败：{error_msg}")

        # ── 调用各页函数 ──
        slide_count = 0
        numbers_to_execute = expected_numbers if expected_numbers else unique_numbers
        for page_num in numbers_to_execute:
            func_name = f'add_slide_{page_num}'
            if func_name not in namespace:
                raise RuntimeError(f"缺少 {func_name} 定义，无法继续导出完整 PPT。")
            try:
                namespace[func_name](prs)
                slide_count += 1
                print(f"  [OK] 已执行 {func_name}，添加第 {slide_count} 页")
            except AttributeError as e:
                # #region debug-point D:attribute-error
                _report_debug_event("D", "backend/ppt_code_exporter.py:generate_ppt", "[DEBUG] 执行 add_slide_N 时发生 AttributeError", {"page_num": page_num, "func_name": func_name, "error": str(e)})
                # #endregion
                # 特殊处理：形状常量不存在
                if 'MSO_SHAPE' in str(e):
                    raise RuntimeError(
                        f"第{page_num}页代码错误：使用了不存在的 MSO_SHAPE 常量。\n"
                        f"错误详情：{e}\n"
                        f"提示：请检查 AI 生成的代码，只使用有效的形状常量（如 RECTANGLE、OVAL、HEXAGON 等）"
                    ) from e
                if "LineFormat" in str(e) and "font" in str(e):
                    raise RuntimeError(
                        f"第{page_num}页代码错误：检测到线条对象被错误地当作文字对象使用。\n"
                        f"错误详情：{e}\n"
                        "提示：请检查该页是否存在 `shape.line.font`、`border.font`、`divider.font` 等写法，"
                        "线条对象只能设置 color/width，不能设置 font。"
                    ) from e
                raise
            except Exception as e:
                raise RuntimeError(f"执行 {func_name} 失败：{e}") from e

        if slide_count != len(numbers_to_execute):
            raise RuntimeError(
                f"PPT 实际导出页数异常：预期执行 {len(numbers_to_execute)} 页，实际只生成 {slide_count} 页。"
            )
        
        # ── 第4层：自动增强每页视觉效果 ──
        return self._enhance_slide_visuals(prs)

    def _enhance_slide_visuals(self, prs):
        """为每页幻灯片自动添加视觉增强元素（背景、装饰线、点缀图形）"""
        from pptx.oxml.ns import qn
        from lxml import etree
        
        for slide_idx, slide in enumerate(prs.slides):
            # 获取页面类型（通过标题判断）
            title_text = ""
            try:
                if hasattr(slide.shapes, 'title') and slide.shapes.title:
                    title_text = slide.shapes.title.text or ""
            except:
                pass
            
            is_cover = (slide_idx == 0) or ('封面' in title_text or '标题' in title_text)
            is_end = (slide_idx == len(prs.slides) - 1) or ('封底' in title_text or '谢谢' in title_text or '结束' in title_text)
            
            # ── 为每页添加顶部装饰条（除封面和封底外）──
            if not is_cover and not is_end:
                try:
                    header_bar = slide.shapes.add_shape(
                        MSO_SHAPE.RECTANGLE,
                        safe_inches(0), safe_inches(0),
                        prs.slide_width, safe_inches(0.08)
                    )
                    header_bar.fill.solid()
                    header_bar.fill.fore_color.rgb = RGBColor(10, 92, 140)  # 靛蓝主题色
                    # header_bar.line.color.rgb = header_bar.fill.fore_color.rgb
                except:
                    pass  # 忽略添加失败
            
            # ── 封面页：添加渐变背景效果（用半透明矩形模拟）──
            if is_cover:
                try:
                    # 左上角装饰圆
                    deco_circle = slide.shapes.add_shape(
                        MSO_SHAPE.OVAL,
                        safe_inches(9.5), safe_inches(-1),
                        safe_inches(4), safe_inches(4)
                    )
                    deco_circle.fill.solid()
                    deco_circle.fill.fore_color.rgb = RGBColor(6, 182, 212)  # 青色
                    deco_circle.fill.transparency = 0.7
                    # deco_circle.line.color.rgb = deco_circle.fill.fore_color.rgb
                    
                    # 右下角装饰圆
                    deco_circle2 = slide.shapes.add_shape(
                        MSO_SHAPE.OVAL,
                        safe_inches(8), safe_inches(5),
                        safe_inches(3), safe_inches(3)
                    )
                    deco_circle2.fill.solid()
                    deco_circle2.fill.fore_color.rgb = RGBColor(10, 92, 140)  # 靛蓝
                    deco_circle2.fill.transparency = 0.6
                    # deco_circle2.line.color.rgb = deco_circle2.fill.fore_color.rgb
                except:
                    pass
            
            # ── 封底页：添加居中装饰元素──
            if is_end:
                try:
                    # 底部装饰线
                    footer_line = slide.shapes.add_shape(
                        MSO_SHAPE.RECTANGLE,
                        safe_inches(4), safe_inches(5.5),
                        safe_inches(5.333), safe_inches(0.05)
                    )
                    footer_line.fill.solid()
                    footer_line.fill.fore_color.rgb = RGBColor(6, 182, 212)
                    # footer_line.line.color.rgb = footer_line.fill.fore_color.rgb
                except:
                    pass
            
            print(f"    [ENHANCE] 第 {slide_idx + 1} 页视觉增强完成")

        # ── 保存字节流 ──
        _apply_ppt_global_font(prs)
        buffer = io.BytesIO()
        prs.save(buffer)
        buffer.seek(0)
        return buffer.getvalue()
