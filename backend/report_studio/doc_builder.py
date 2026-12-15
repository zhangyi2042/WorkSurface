import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path
from typing import Any


EXPORT_FONT_NAME = "Microsoft YaHei"
EXPORT_FONT_NAME_EAST_ASIA = "微软雅黑"
CHART_REF_PATTERN = re.compile(
    r"【/\s*(?:\d+\s*[、,，.．:：)\]）】]\s*)?图表位置：(.+?)(?:/)?】|/\s*(?:\d+\s*[、,，.．:：)\]）】]\s*)?图表位置：(.+?)/?|\[图表[:：]\s*(.+?)\]",
    re.IGNORECASE,
)
QUESTION_NUMBER_PATTERN = re.compile(r"^(\d+)\s*(?:[)、．]|[.](?!\d))\s*")
CHART_FILE_NUMBER_PATTERN = re.compile(r"(?:chart|图表)[_ -]?0*(\d+)", re.IGNORECASE)
MIN_CHART_MATCH_SCORE = 30


def build_report_docx_bytes(
    *,
    report_title: str,
    sections: list[dict[str, Any]],
    charts: list[dict[str, Any]] | None = None,
    questionnaire_documents: list[dict[str, str]] | None = None,
    cover_image: str | None = None,
    background_image: str | None = None,
    insert_charts: bool = True,
    questionnaire_horizontal: bool = True,
) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    from docx.enum.section import WD_SECTION

    doc = Document()
    _enable_update_fields_on_open(doc)
    normal_style = doc.styles["Normal"]
    normal_style.font.name = EXPORT_FONT_NAME
    normal_style.font.size = Pt(11)

    enabled_sections = [section for section in sections if section.get("enabled", True)]
    cover_path = Path(cover_image).expanduser() if cover_image else None
    background_path = Path(background_image).expanduser() if background_image else None
    has_cover = bool(cover_path and cover_path.exists())
    has_background = bool(background_path and background_path.exists())
    toc_section_index = 1 if has_cover else 0

    if has_cover:
      cover_section = doc.sections[0]
      cover_section.different_first_page_header_footer = True
      _add_page_background_image(cover_section.first_page_header, str(cover_path))

      for _ in range(6):
          spacer = doc.add_paragraph("")
          _configure_paragraph(spacer, no_first_line_indent=True)

      title = doc.add_paragraph(report_title or "调研分析报告")
      title.alignment = WD_ALIGN_PARAGRAPH.CENTER
      title_run = title.runs[0] if title.runs else title.add_run()
      title_run.font.name = EXPORT_FONT_NAME
      title_run.font.size = Pt(36)
      title_run.font.bold = True

      for _ in range(6):
          spacer = doc.add_paragraph("")
          _configure_paragraph(spacer, no_first_line_indent=True)

      doc.add_page_break()
      doc.add_section(WD_SECTION.NEW_PAGE)
      content_section = doc.sections[1]
      content_section.header.is_linked_to_previous = False
      content_section.first_page_header.is_linked_to_previous = False
      content_section.footer.is_linked_to_previous = False

      if has_background:
          content_section.different_first_page_header_footer = False
          _add_page_background_image(content_section.header, str(background_path))
    elif has_background:
      _add_page_background_image(doc.sections[0].header, str(background_path))

    _add_page_numbers(doc, start_section_index=toc_section_index, start_page_number=1)

    toc_heading = doc.add_heading("目 录", level=0)
    toc_heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _configure_paragraph(toc_heading, no_first_line_indent=True)
    for run in toc_heading.runs:
        run.font.name = EXPORT_FONT_NAME
        run.font.size = Pt(22)
        run.font.bold = True

    doc.add_paragraph("")
    _add_table_of_contents(doc, levels="1-3")
    if enabled_sections or questionnaire_documents:
        doc.add_page_break()

    for index, section in enumerate(enabled_sections):
        if not section.get("enabled", True):
            continue
        if index > 0:
            doc.add_page_break()
        heading = doc.add_heading(str(section.get("title") or "未命名章节"), level=1)
        heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _append_markdown_content(doc, str(section.get("content") or ""), charts or [], insert_charts)

    if questionnaire_documents:
        doc.add_page_break()
        doc.add_heading("附：调研问卷样本", level=1)
        for index, questionnaire in enumerate(questionnaire_documents, start=1):
            doc.add_heading(f"问卷样本{index}：{questionnaire.get('name', '未命名文件')}", level=2)
            _append_questionnaire_document(doc, questionnaire, questionnaire_horizontal)

    _apply_docx_global_font(doc)
    # #region debug-point A:docx-font-state
    try:
        _dbg_emit(
            "A",
            "doc_builder.py:build_report_docx_bytes",
            "[DEBUG] report docx font snapshot before save",
            _collect_doc_font_snapshot(doc),
        )
    except Exception:
        pass
    # #endregion
    buf = io.BytesIO()
    doc.save(buf)
    return _force_docx_package_font(buf.getvalue())


def finalize_docx_for_wps(docx_bytes: bytes) -> bytes:
    try:
        import tempfile
        from pathlib import Path

        import pythoncom
        import win32com.client
    except Exception:
        return docx_bytes

    temp_dir = Path(tempfile.mkdtemp(prefix="worksurface-docx-"))
    input_path = temp_dir / "report.docx"
    input_path.write_bytes(docx_bytes)

    pythoncom.CoInitialize()
    app = None
    doc = None
    try:
        for prog_id in ("kwps.Application", "Kingsoft.Writer.Application", "Word.Application"):
            try:
                app = win32com.client.DispatchEx(prog_id)
                break
            except Exception:
                app = None
        if app is None:
            return docx_bytes

        try:
            app.Visible = False
        except Exception:
            pass
        try:
            app.DisplayAlerts = 0
        except Exception:
            pass

        doc = app.Documents.Open(str(input_path))
        try:
            doc.Repaginate()
        except Exception:
            pass
        try:
            doc.Fields.Update()
        except Exception:
            pass
        try:
            if getattr(doc, "TablesOfContents", None) is not None and doc.TablesOfContents.Count >= 1:
                doc.TablesOfContents(1).Update()
        except Exception:
            pass
        try:
            doc.Save()
        except Exception:
            pass
        try:
            doc.Close(False)
        except Exception:
            pass
        doc = None
        try:
            app.Quit()
        except Exception:
            pass
        app = None

        updated = input_path.read_bytes()
        return updated if updated else docx_bytes
    finally:
        try:
            if doc is not None:
                doc.Close(False)
        except Exception:
            pass
        try:
            if app is not None:
                app.Quit()
        except Exception:
            pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
        try:
            input_path.unlink(missing_ok=True)  # type: ignore[arg-type]
        except Exception:
            try:
                if input_path.exists():
                    input_path.unlink()
            except Exception:
                pass
        try:
            for item in temp_dir.iterdir():
                try:
                    item.unlink()
                except Exception:
                    pass
            temp_dir.rmdir()
        except Exception:
            pass


def _enable_update_fields_on_open(doc: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    settings = doc.settings.element
    update_fields = settings.find(qn("w:updateFields"))
    if update_fields is None:
        update_fields = OxmlElement("w:updateFields")
        settings.append(update_fields)
    update_fields.set(qn("w:val"), "true")


def _add_table_of_contents(doc: Any, levels: str = "1-3") -> Any:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    paragraph = doc.add_paragraph()
    _configure_paragraph(paragraph, no_first_line_indent=True)

    fld_simple = OxmlElement("w:fldSimple")
    fld_simple.set(qn("w:instr"), f'TOC \\o "{levels}" \\h \\z \\u')
    paragraph._p.append(fld_simple)

    placeholder_run = OxmlElement("w:r")
    placeholder_text = OxmlElement("w:t")
    placeholder_text.set(qn("xml:space"), "preserve")
    placeholder_text.text = " "
    placeholder_run.append(placeholder_text)
    fld_simple.append(placeholder_run)
    return paragraph


def _add_page_numbers(doc: Any, *, start_section_index: int, start_page_number: int = 1) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    for idx, section in enumerate(doc.sections):
        if idx < start_section_index:
            continue
        if idx == start_section_index:
            try:
                section.footer.is_linked_to_previous = False
            except Exception:
                pass
            _set_section_page_number_start(section, start_page_number)
        else:
            try:
                section.footer.is_linked_to_previous = True
            except Exception:
                pass
        _ensure_footer_page_field(section)
        for paragraph in section.footer.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _set_section_page_number_start(section: Any, start: int) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    sect_pr = section._sectPr
    pg_num_type = sect_pr.find(qn("w:pgNumType"))
    if pg_num_type is None:
        pg_num_type = OxmlElement("w:pgNumType")
        sect_pr.append(pg_num_type)
    pg_num_type.set(qn("w:start"), str(int(start)))


def _ensure_footer_page_field(section: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    footer = section.footer
    paragraph = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    paragraph.text = ""
    fld_simple = OxmlElement("w:fldSimple")
    fld_simple.set(qn("w:instr"), "PAGE")
    paragraph._p.append(fld_simple)

    placeholder_run = OxmlElement("w:r")
    placeholder_text = OxmlElement("w:t")
    placeholder_text.set(qn("xml:space"), "preserve")
    placeholder_text.text = "1"
    placeholder_run.append(placeholder_text)
    fld_simple.append(placeholder_run)


def _apply_docx_global_font(doc: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    def set_rfonts_attrs(rfonts: Any) -> None:
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            try:
                del rfonts.attrib[qn(attr)]
            except Exception:
                pass
        rfonts.set(qn("w:ascii"), EXPORT_FONT_NAME)
        rfonts.set(qn("w:hAnsi"), EXPORT_FONT_NAME)
        rfonts.set(qn("w:eastAsia"), EXPORT_FONT_NAME_EAST_ASIA)
        rfonts.set(qn("w:cs"), EXPORT_FONT_NAME)

    def ensure_rfonts(target: Any) -> None:
        try:
            rpr = target.get_or_add_rPr()
            rfonts = rpr.rFonts
            if rfonts is None:
                rfonts = OxmlElement("w:rFonts")
                rpr.append(rfonts)
            set_rfonts_attrs(rfonts)
        except Exception:
            pass

    def ensure_doc_defaults() -> None:
        try:
            styles_element = doc.styles.element
            doc_defaults = styles_element.find(qn("w:docDefaults"))
            if doc_defaults is None:
                doc_defaults = OxmlElement("w:docDefaults")
                styles_element.insert(0, doc_defaults)

            rpr_default = doc_defaults.find(qn("w:rPrDefault"))
            if rpr_default is None:
                rpr_default = OxmlElement("w:rPrDefault")
                doc_defaults.append(rpr_default)

            rpr = rpr_default.find(qn("w:rPr"))
            if rpr is None:
                rpr = OxmlElement("w:rPr")
                rpr_default.append(rpr)

            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                rfonts = OxmlElement("w:rFonts")
                rpr.append(rfonts)
            set_rfonts_attrs(rfonts)
        except Exception:
            pass

    ensure_doc_defaults()

    for style in doc.styles:
        try:
            style.font.name = EXPORT_FONT_NAME
            ensure_rfonts(style._element)
        except Exception:
            continue

    def apply_runs(paragraphs: list[Any]) -> None:
        for paragraph in paragraphs:
            try:
                paragraph.style.font.name = EXPORT_FONT_NAME
            except Exception:
                pass
            for run in paragraph.runs:
                try:
                    run.font.name = EXPORT_FONT_NAME
                    ensure_rfonts(run._element)
                except Exception:
                    continue

    apply_runs(list(doc.paragraphs))
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                apply_runs(list(cell.paragraphs))
    for section in doc.sections:
        apply_runs(list(section.header.paragraphs))
        apply_runs(list(section.footer.paragraphs))
        apply_runs(list(section.first_page_header.paragraphs))
        apply_runs(list(section.first_page_footer.paragraphs))


def _dbg_emit(hypothesis_id: str, location: str, msg: str, data: dict[str, Any]) -> None:
    url = "http://127.0.0.1:7777/event"
    session_id = "report-font-not-applied"
    env_path = Path(".dbg/report-font-not-applied.env")
    try:
        if env_path.exists():
            content = env_path.read_text(encoding="utf-8")
            for line in content.splitlines():
                if line.startswith("DEBUG_SERVER_URL="):
                    url = line.split("=", 1)[1].strip() or url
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
        "data": data,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=2).read()


def _collect_doc_font_snapshot(doc: Any) -> dict[str, Any]:
    from docx.oxml.ns import qn

    def get_rfonts_attrs(node: Any) -> dict[str, str]:
        attrs: dict[str, str] = {}
        try:
            rfonts = node.find(qn("w:rFonts"))
            if rfonts is None:
                return attrs
            for key in ("ascii", "hAnsi", "eastAsia", "cs"):
                value = rfonts.get(qn(f"w:{key}"))
                if value:
                    attrs[key] = value
        except Exception:
            pass
        return attrs

    snapshot: dict[str, Any] = {"doc_defaults": {}, "styles": {}, "paragraphs": [], "headers": [], "table_cells": []}
    try:
        doc_defaults = doc.styles.element.find(qn("w:docDefaults"))
        if doc_defaults is not None:
            rpr_default = doc_defaults.find(qn("w:rPrDefault"))
            if rpr_default is not None:
                rpr = rpr_default.find(qn("w:rPr"))
                if rpr is not None:
                    snapshot["doc_defaults"] = get_rfonts_attrs(rpr)
    except Exception:
        pass

    for style_name in ("Normal", "Heading 1", "Heading 2", "List Number"):
        try:
            style = doc.styles[style_name]
            snapshot["styles"][style_name] = {
                "font_name": style.font.name,
                "rfonts": get_rfonts_attrs(style._element.get_or_add_rPr()),
            }
        except Exception:
            continue

    for paragraph in list(doc.paragraphs)[:6]:
        first_run = paragraph.runs[0] if paragraph.runs else None
        snapshot["paragraphs"].append(
            {
                "text": (paragraph.text or "")[:80],
                "style": getattr(paragraph.style, "name", ""),
                "run_font": getattr(getattr(first_run, "font", None), "name", None) if first_run else None,
                "run_rfonts": get_rfonts_attrs(first_run._element.get_or_add_rPr()) if first_run else {},
            }
        )

    for section in list(doc.sections)[:2]:
        for paragraph in list(section.header.paragraphs)[:2] + list(section.first_page_header.paragraphs)[:2]:
            first_run = paragraph.runs[0] if paragraph.runs else None
            snapshot["headers"].append(
                {
                    "text": (paragraph.text or "")[:80],
                    "run_font": getattr(getattr(first_run, "font", None), "name", None) if first_run else None,
                    "run_rfonts": get_rfonts_attrs(first_run._element.get_or_add_rPr()) if first_run else {},
                }
            )

    if doc.tables:
        first_table = doc.tables[0]
        for row in first_table.rows[:1]:
            for cell in row.cells[:2]:
                paragraph = cell.paragraphs[0] if cell.paragraphs else None
                first_run = paragraph.runs[0] if paragraph and paragraph.runs else None
                snapshot["table_cells"].append(
                    {
                        "text": (cell.text or "")[:80],
                        "run_font": getattr(getattr(first_run, "font", None), "name", None) if first_run else None,
                        "run_rfonts": get_rfonts_attrs(first_run._element.get_or_add_rPr()) if first_run else {},
                    }
                )
    return snapshot


def _force_docx_package_font(content: bytes) -> bytes:
    import xml.etree.ElementTree as ET

    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    word_xml_prefixes = ("word/",)
    theme_attrs = (
        "{%s}asciiTheme" % ns_w,
        "{%s}hAnsiTheme" % ns_w,
        "{%s}eastAsiaTheme" % ns_w,
        "{%s}cstheme" % ns_w,
    )

    source = io.BytesIO(content)
    target = io.BytesIO()
    with zipfile.ZipFile(source, "r") as zin, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith(word_xml_prefixes) and item.filename.endswith(".xml"):
                try:
                    root = ET.fromstring(data)
                    changed = False
                    for node in root.iter():
                        if node.tag == "{%s}rFonts" % ns_w:
                            for attr in theme_attrs:
                                if attr in node.attrib:
                                    del node.attrib[attr]
                                    changed = True
                            node.set("{%s}ascii" % ns_w, EXPORT_FONT_NAME)
                            node.set("{%s}hAnsi" % ns_w, EXPORT_FONT_NAME)
                            node.set("{%s}eastAsia" % ns_w, EXPORT_FONT_NAME_EAST_ASIA)
                            node.set("{%s}cs" % ns_w, EXPORT_FONT_NAME)
                            changed = True
                        elif item.filename == "word/theme/theme1.xml":
                            if node.tag in {"{%s}latin" % ns_a, "{%s}ea" % ns_a, "{%s}cs" % ns_a}:
                                node.set("typeface", EXPORT_FONT_NAME_EAST_ASIA if node.tag == "{%s}ea" % ns_a else EXPORT_FONT_NAME)
                                changed = True
                    if changed:
                        data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                except Exception:
                    pass
            zout.writestr(item, data)
    return target.getvalue()


def _add_page_background_image(header: Any, image_path: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches
    from lxml import etree
    from PIL import Image as PILImage

    if not image_path:
        return

    path = Path(image_path).expanduser()
    if not path.exists():
        return

    sect_pr = header._sectPr
    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns_wp = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"

    pg_sz = sect_pr.find(f"{{{ns_w}}}pgSz")
    page_width = int(pg_sz.get("w", "12240")) / 1440.0 if pg_sz is not None else 8.5
    page_height = int(pg_sz.get("h", "15840")) / 1440.0 if pg_sz is not None else 11.0
    page_width_emu = int(page_width * 914400)
    page_height_emu = int(page_height * 914400)

    image_to_use = str(path)
    temp_image_path: Path | None = None
    try:
        with PILImage.open(path) as img:
            img_width, img_height = img.size
            if img_width > 0 and img_height > 0:
                img_ratio = img_width / img_height
                page_ratio = page_width / page_height
                if img_ratio > page_ratio:
                    crop_width = int(img_height * page_ratio)
                    crop_height = img_height
                    left = max(0, (img_width - crop_width) // 2)
                    top = 0
                else:
                    crop_width = img_width
                    crop_height = int(img_width / page_ratio)
                    left = 0
                    top = max(0, (img_height - crop_height) // 2)

                img_cropped = img.crop((left, top, left + crop_width, top + crop_height))
                temp_image_path = path.with_name(f"{path.stem}_temp_bg.jpg")
                img_cropped.save(temp_image_path, "JPEG", quality=95)
                image_to_use = str(temp_image_path)
    except Exception:
        image_to_use = str(path)

    try:
        para = header.paragraphs[0] if header.paragraphs else header.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = para.add_run()
        run.add_picture(image_to_use, width=Inches(page_width), height=Inches(page_height))

        drawing_elem = run._element.find(f"{{{ns_w}}}drawing")
        if drawing_elem is None:
            return
        inline_elem = drawing_elem.find(f"{{{ns_wp}}}inline")
        if inline_elem is None:
            return

        extent = inline_elem.find(f"{{{ns_wp}}}extent")
        cx = extent.get("cx") if extent is not None else str(page_width_emu)
        cy = extent.get("cy") if extent is not None else str(page_height_emu)

        doc_pr = inline_elem.find(f"{{{ns_wp}}}docPr")
        pr_id = doc_pr.get("id", "1") if doc_pr is not None else "1"
        pr_name = doc_pr.get("name", "Background") if doc_pr is not None else "Background"

        graphic_elem = inline_elem.find(f"{{{ns_a}}}graphic")
        if graphic_elem is None:
            return

        anchor_xml = (
            '<wp:anchor distT="0" distB="0" distL="0" distR="0"'
            ' simplePos="0" relativeHeight="0" behindDoc="1"'
            ' locked="0" layoutInCell="1" allowOverlap="1"'
            ' xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
            ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
            ' xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<wp:simplePos x="0" y="0"/>'
            '<wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>'
            '<wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{cx}" cy="{cy}"/>'
            '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
            '<wp:wrapNone/>'
            f'<wp:docPr id="{pr_id}" name="{pr_name}"/>'
            '<wp:cNvGraphicFramePr/>'
            f'{etree.tostring(graphic_elem, encoding="unicode")}'
            '</wp:anchor>'
        )
        anchor_elem = etree.fromstring(anchor_xml.encode("utf-8"))
        drawing_elem.append(anchor_elem)
        drawing_elem.remove(inline_elem)
    finally:
        if temp_image_path and temp_image_path.exists():
            try:
                temp_image_path.unlink()
            except Exception:
                pass


def _append_markdown_content(
    doc: Any,
    markdown_text: str,
    charts: list[dict[str, Any]],
    insert_charts: bool,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches

    if not markdown_text.strip():
        doc.add_paragraph("（暂无内容）")
        return

    last_question_number: int | None = None
    last_inserted_chart_key: str | None = None
    for line_index, raw_line in enumerate(markdown_text.splitlines(), start=1):
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            continue

        question_number = _extract_question_number(stripped)
        if question_number is not None:
            last_question_number = question_number

        chart_match = CHART_REF_PATTERN.search(stripped)
        if chart_match:
            if insert_charts:
                reference = _extract_chart_reference(chart_match)
                chart = _match_chart(reference, charts, last_question_number=last_question_number)
                if chart:
                    chart_path = Path(str(chart.get("filepath") or ""))
                    chart_key = str(chart_path).strip().lower()
                    if chart_path.exists() and chart_key != last_inserted_chart_key:
                        try:
                            pic_para = doc.add_paragraph()
                            _configure_paragraph(pic_para, centered=True, no_first_line_indent=True)
                            run = pic_para.add_run()
                            run.add_picture(str(chart_path), width=Inches(5.5))
                            spacer = doc.add_paragraph("")
                            _configure_paragraph(spacer, no_first_line_indent=True)
                            last_inserted_chart_key = chart_key
                        except Exception:
                            pass
            continue

        last_inserted_chart_key = None

        if stripped.startswith("### "):
            heading = doc.add_heading(stripped[4:].strip(), level=3)
            _configure_paragraph(heading, no_first_line_indent=True)
            continue
        if stripped.startswith("## "):
            heading = doc.add_heading(stripped[3:].strip(), level=2)
            _configure_paragraph(heading, no_first_line_indent=True)
            continue
        if stripped.startswith("# "):
            heading = doc.add_heading(stripped[2:].strip(), level=2)
            _configure_paragraph(heading, no_first_line_indent=True)
            continue
        if re.match(r"^\d+[.)、]\s+", stripped):
            paragraph = doc.add_paragraph(style="List Number")
            _configure_paragraph(paragraph, no_first_line_indent=True)
            _append_inline_runs(paragraph, _strip_leading_list_number(stripped))
            continue
        if stripped.startswith(("- ", "* ")):
            paragraph = doc.add_paragraph(stripped[2:].strip(), style="List Bullet")
            _configure_paragraph(paragraph, no_first_line_indent=True)
            continue

        paragraph = doc.add_paragraph()
        _configure_paragraph(paragraph)
        _append_inline_runs(paragraph, stripped)


def _append_inline_runs(paragraph: Any, text: str) -> None:
    cursor = 0
    for match in re.finditer(r"\*\*(.+?)\*\*", text):
        if match.start() > cursor:
            paragraph.add_run(text[cursor:match.start()])
        run = paragraph.add_run(match.group(1))
        run.bold = True
        cursor = match.end()
    if cursor < len(text):
        paragraph.add_run(text[cursor:])


def _strip_leading_list_number(text: str) -> str:
    return re.sub(r"^\d+[.)、．]\s*", "", text or "").strip()


def _extract_chart_reference(match: re.Match[str]) -> str:
    return next((group for group in match.groups() if group), "").strip()


def _extract_question_number(text: str) -> int | None:
    normalized_text = re.sub(r"^#{1,6}\s*", "", text or "").strip()
    match = QUESTION_NUMBER_PATTERN.match(normalized_text)
    if not match:
        return None
    try:
        return int(match.group(1))
    except Exception:
        return None


def _match_chart(
    reference: str,
    charts: list[dict[str, Any]],
    *,
    last_question_number: int | None = None,
) -> dict[str, Any] | None:
    reference_candidates = _build_reference_candidates(reference)
    reference_question_number = _extract_question_number(reference)
    effective_question_number = reference_question_number or last_question_number
    if not reference_candidates and effective_question_number is None:
        return None

    best_chart: dict[str, Any] | None = None
    best_score = -1
    for chart in charts:
        chart_candidates = _build_chart_candidates(chart)
        if not chart_candidates:
            continue
        score = _score_chart_match(reference_candidates, chart_candidates)
        if score > best_score:
            best_score = score
            best_chart = chart

    if best_chart and best_score >= 60:
        return best_chart

    if effective_question_number is not None:
        number_matched_chart = _match_chart_by_number(charts, effective_question_number)
        if number_matched_chart:
            return number_matched_chart

    if best_score < MIN_CHART_MATCH_SCORE:
        return None
    return best_chart


def _normalize_keyword(value: str) -> str:
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "", value or "").lower()


def _simplify_question_text(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    text = re.sub(r"\s*/\s*\d+\s*$", "", text).strip()
    text = re.sub(r"[（(]\s*第?\s*\d+\s*页\s*[)）]", "", text).strip()
    text = re.sub(r"^[：:、.\-_\s]+", "", text).strip()
    text = re.sub(r"^\d+\s*[、.．:：]\s*", "", text).strip()
    text = re.sub(r"^[Qq]\d+\s*[、.．:：-]?\s*", "", text).strip()
    text = re.sub(r"[（(]\s*(单选题|多选题|填空题|排序题|矩阵题)\s*[)）]\s*$", "", text).strip()
    text = re.sub(r"[？?]$", "", text).strip()
    text = re.sub(r"(是|为)$", "", text).strip()
    text = re.sub(r"^(您的|您目前的|您是否|您对|您会|您在)\s*", "", text).strip()
    text = re.sub(r"\s+", " ", text).strip("：:;；,.，。 ")
    return text


def _build_reference_candidates(reference: str) -> list[str]:
    raw = (reference or "").strip()
    simplified = _simplify_question_text(raw)
    candidates: list[str] = []
    for item in [raw, simplified]:
        normalized = _normalize_keyword(item)
        if normalized and normalized not in candidates:
            candidates.append(normalized)
    if simplified:
        shorter = _normalize_keyword(re.sub(r"(是什么|如何|情况|阶段)$", "", simplified).strip())
        if shorter and shorter not in candidates:
            candidates.append(shorter)
    return candidates


def _build_chart_candidates(chart: dict[str, Any]) -> list[str]:
    raw_values = [
        str(chart.get("title") or ""),
        str(chart.get("raw_title") or ""),
    ]
    aliases = chart.get("aliases") or []
    raw_values.extend(str(alias) for alias in aliases)

    candidates: list[str] = []
    for value in raw_values:
        simplified = _simplify_question_text(value)
        for item in [value, simplified]:
            normalized = _normalize_keyword(item)
            if normalized and normalized not in candidates:
                candidates.append(normalized)
    return candidates


def _extract_chart_number(chart: dict[str, Any]) -> int | None:
    page_num = chart.get("page_num")
    if isinstance(page_num, int) and page_num > 0:
        return page_num

    raw_values = [
        str(chart.get("filename") or ""),
        str(chart.get("title") or ""),
        str(chart.get("raw_title") or ""),
    ]
    for value in raw_values:
        match = CHART_FILE_NUMBER_PATTERN.search(value)
        if match:
            try:
                return int(match.group(1))
            except Exception:
                continue
        prefix_match = re.match(r"^0*(\d+)", value.strip())
        if prefix_match:
            try:
                return int(prefix_match.group(1))
            except Exception:
                continue
    return None


def _match_chart_by_number(charts: list[dict[str, Any]], question_number: int) -> dict[str, Any] | None:
    for chart in charts:
        chart_number = _extract_chart_number(chart)
        if chart_number is not None and chart_number == question_number:
            return chart
    return None


def _score_chart_match(reference_candidates: list[str], chart_candidates: list[str]) -> int:
    best_score = -1
    for ref in reference_candidates:
        for candidate in chart_candidates:
            if len(candidate) <= 2 and ref != candidate:
                continue
            score = 0
            if ref == candidate:
                score += 120
            if len(ref) >= 4 and len(candidate) >= 4 and (ref in candidate or candidate in ref):
                score += 60
            shared = len(set(ref) & set(candidate))
            score += shared
            if ref[:4] and candidate.startswith(ref[: min(8, len(ref))]):
                score += 15
            best_score = max(best_score, score)
    return best_score


def _configure_paragraph(
    paragraph: Any,
    *,
    centered: bool = False,
    no_first_line_indent: bool = False,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    fmt = paragraph.paragraph_format
    fmt.line_spacing = 1.5
    if no_first_line_indent:
        fmt.first_line_indent = None
    if centered:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def _split_paragraphs(text: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"\n\s*\n", text or "")]
    return [part for part in parts if part]


def _append_questionnaire_content(doc: Any, text: str, is_horizontal: bool) -> None:
    option_buffer: list[str] = []

    def flush_options() -> None:
        nonlocal option_buffer
        if not option_buffer:
            return
        if is_horizontal:
            doc.add_paragraph("    ".join(option_buffer))
        else:
            for option in option_buffer:
                doc.add_paragraph(option)
        option_buffer = []

    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            flush_options()
            continue

        is_question = bool("?" in line or "？" in line or re.match(r"^\d+[、.．]", line))
        is_option = bool(re.match(r"^[A-Za-z][、.．\s：:]", line))
        is_answer = bool(re.match(r"^已选择", line))

        if is_question:
            flush_options()
            paragraph = doc.add_paragraph()
            run = paragraph.add_run(line)
            run.bold = True
            continue
        if is_option:
            option_buffer.append(line)
            continue
        if is_answer:
            flush_options()
            doc.add_paragraph(line)
            continue

        flush_options()
        doc.add_paragraph(line)

    flush_options()


def _append_questionnaire_document(doc: Any, questionnaire: dict[str, str], is_horizontal: bool) -> None:
    path = Path(str(questionnaire.get("path") or "")).expanduser()
    suffix = path.suffix.lower()
    if path.exists():
        if suffix == ".pdf":
            if _append_pdf_questionnaire(doc, path, is_horizontal):
                return
        elif suffix in {".docx", ".doc"}:
            if _append_word_questionnaire(doc, path, is_horizontal):
                return
    text = questionnaire.get("text") or "（无法提取文本内容）"
    _append_questionnaire_content(doc, text, is_horizontal)


def _append_pdf_questionnaire(doc: Any, q_path: Path, is_horizontal: bool) -> bool:
    try:
        import pdfplumber
    except Exception:
        return False
    try:
        all_text: list[str] = []
        with pdfplumber.open(str(q_path)) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    all_text.append(text)
        if not all_text:
            return False
        _append_structured_questionnaire_lines(doc, "\n".join(all_text).splitlines(), is_horizontal)
        return True
    except Exception:
        return False


def _append_word_questionnaire(doc: Any, q_path: Path, is_horizontal: bool) -> bool:
    try:
        from docx import Document as DocxDocument
    except Exception:
        return False
    try:
        q_doc = DocxDocument(str(q_path))
        lines = [para.text for para in q_doc.paragraphs if para.text and para.text.strip()]
        if not lines:
            return False
        _append_structured_questionnaire_lines(doc, lines, is_horizontal)
        return True
    except Exception:
        return False


def _append_structured_questionnaire_lines(doc: Any, raw_lines: list[str], is_horizontal: bool) -> None:
    skip_header_done = False
    current_question: str | None = None
    options_buffer: list[str] = []

    def flush_current() -> None:
        nonlocal current_question, options_buffer
        if not current_question:
            return
        q_para = doc.add_paragraph()
        q_run = q_para.add_run(current_question)
        q_run.bold = True
        if options_buffer:
            normalized_options: list[str] = []
            for option in options_buffer:
                normalized_options.extend(_split_combined_options(option))
            if is_horizontal:
                doc.add_paragraph("    ".join(normalized_options))
            else:
                for option in normalized_options:
                    doc.add_paragraph(option)
        current_question = None
        options_buffer = []

    for raw_line in raw_lines:
        line = (raw_line or "").strip()
        if not line:
            continue
        if _is_page_number_line(line):
            continue
        if not skip_header_done and _is_questionnaire_header_line(line):
            continue
        if not skip_header_done:
            skip_header_done = True

        is_question = bool("?" in line or "？" in line or re.match(r"^\d+[\.、．]", line))
        is_answer = bool(re.match(r"^已选择", line))
        is_option = _is_questionnaire_option_line(line)

        if is_question:
            flush_current()
            current_question = line
            continue
        if is_answer:
            flush_current()
            doc.add_paragraph(line)
            continue
        if is_option and current_question:
            options_buffer.append(line)
            continue

        flush_current()
        doc.add_paragraph(line)

    flush_current()


def _is_questionnaire_header_line(text: str) -> bool:
    header_keywords = [
        "采集人",
        "采集时间",
        "采集平台",
        "调查人",
        "调查时间",
        "调查平台",
        "填写人",
        "填写时间",
        "填表人",
        "填表时间",
    ]
    if any(keyword in text for keyword in header_keywords):
        return True
    if re.match(r".*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}.*", text):
        return True
    device_keywords = ["Harmony", "iOS", "Android", "Windows", "Mac", "iPhone", "iPad"]
    return any(keyword in text for keyword in device_keywords) and bool(re.search(r"\d{4}-\d{2}-\d{2}", text))


def _is_page_number_line(text: str) -> bool:
    return bool(
        re.match(r"^\d+\s*/\s*\d+$|^Page\s+\d+\s+of\s+\d+$|^第\s*\d+\s*页.*共\s*\d+\s*页$", text, re.IGNORECASE)
    )


def _is_questionnaire_option_line(text: str) -> bool:
    if re.match(r"^[A-Za-z][、.\.\s：:]", text):
        return True
    return (
        len(text) < 60
        and not any(p in text for p in ["?", "？", "。", "！"])
        and not re.match(r"^\d+[\.、．]\s*\w", text)
    )


def _split_combined_options(text: str) -> list[str]:
    matches = list(re.finditer(r"([A-Za-z][、.\.\s：:])([^A-Za-z]*)", text))
    if len(matches) <= 1:
        stripped = text.strip()
        return [stripped] if stripped else []
    options: list[str] = []
    for index, match in enumerate(matches):
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        option_text = text[start:end].strip()
        if option_text:
            options.append(option_text)
    return options
