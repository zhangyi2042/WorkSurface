from __future__ import annotations

import os
from pathlib import Path
from typing import Any


FONT_NAME = "Microsoft YaHei"
FONT_NAME_EAST_ASIA = "微软雅黑"


def _qn(tag: str) -> str:
    from docx.oxml.ns import qn

    return qn(tag)


def _set_run_font(run: Any, *, size_pt: int | None = None, bold: bool | None = None) -> None:
    from docx.shared import Pt

    run.font.name = FONT_NAME
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold is not None:
        run.font.bold = bold
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        from docx.oxml import OxmlElement

        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(_qn("w:ascii"), FONT_NAME)
    rfonts.set(_qn("w:hAnsi"), FONT_NAME)
    rfonts.set(_qn("w:eastAsia"), FONT_NAME_EAST_ASIA)
    rfonts.set(_qn("w:cs"), FONT_NAME)


def _set_paragraph_font(paragraph: Any, *, size_pt: int | None = None, bold: bool | None = None) -> None:
    for run in paragraph.runs:
        _set_run_font(run, size_pt=size_pt, bold=bold)


def _add_title(doc: Any, text: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    _set_run_font(run, size_pt=26, bold=True)


def _add_subtitle(doc: Any, text: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text)
    _set_run_font(run, size_pt=12, bold=False)


def _add_h1(doc: Any, text: str) -> Any:
    p = doc.add_heading(text, level=1)
    _set_paragraph_font(p, size_pt=16, bold=True)
    return p


def _add_h2(doc: Any, text: str) -> Any:
    p = doc.add_heading(text, level=2)
    _set_paragraph_font(p, size_pt=14, bold=True)
    return p


def _add_h3(doc: Any, text: str) -> Any:
    p = doc.add_heading(text, level=3)
    _set_paragraph_font(p, size_pt=12, bold=True)
    return p


def _add_p(doc: Any, text: str) -> Any:
    p = doc.add_paragraph(text)
    _set_paragraph_font(p, size_pt=11, bold=False)
    return p


def _add_bullets(doc: Any, items: list[str]) -> None:
    for item in items:
        p = doc.add_paragraph(item, style="List Bullet")
        _set_paragraph_font(p, size_pt=11, bold=False)


def _add_numbered(doc: Any, items: list[str]) -> None:
    for item in items:
        p = doc.add_paragraph(item, style="List Number")
        _set_paragraph_font(p, size_pt=11, bold=False)


def _apply_doc_defaults(doc: Any) -> None:
    from docx.shared import Pt
    from docx.oxml import OxmlElement

    normal_style = doc.styles["Normal"]
    normal_style.font.name = FONT_NAME
    normal_style.font.size = Pt(11)

    styles_element = doc.styles.element
    doc_defaults = styles_element.find(_qn("w:docDefaults"))
    if doc_defaults is None:
        doc_defaults = OxmlElement("w:docDefaults")
        styles_element.insert(0, doc_defaults)
    rpr_default = doc_defaults.find(_qn("w:rPrDefault"))
    if rpr_default is None:
        rpr_default = OxmlElement("w:rPrDefault")
        doc_defaults.append(rpr_default)
    rpr = rpr_default.find(_qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        rpr_default.append(rpr)
    rfonts = rpr.find(_qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(_qn("w:ascii"), FONT_NAME)
    rfonts.set(_qn("w:hAnsi"), FONT_NAME)
    rfonts.set(_qn("w:eastAsia"), FONT_NAME_EAST_ASIA)
    rfonts.set(_qn("w:cs"), FONT_NAME)


def build_manual() -> bytes:
    from docx import Document

    doc = Document()
    _apply_doc_defaults(doc)

    _add_title(doc, "WorkSurface 项目使用说明书")
    _add_subtitle(doc, "（适用于 Windows 桌面安装版，推荐使用 WPS 打开）")
    doc.add_paragraph("")

    _add_h1(doc, "1. 产品概览")
    _add_p(
        doc,
        "WorkSurface 是一款基于 Electron + 本地后端服务的桌面应用，聚焦“智能对话 / 文档生成 / 多媒体生成 / 报告生成”四大模块。软件默认在本机运行后端服务，并通过你配置的 AI 模型服务（如 LM Studio）完成内容生成。",
    )
    _add_bullets(
        doc,
        [
            "核心使用方式：上传/选择素材 → 输入 AI 指令 → 生成 → 预览/导出/保存。",
            "推荐联网搜索引擎选择“自动”，可在不可用时自动回退。",
            "多媒体生成依赖 ComfyUI 服务；报告生成支持图表提取与 Word 导出。",
        ],
    )

    _add_h1(doc, "2. 安装与首次启动")
    _add_h2(doc, "2.1 安装")
    _add_bullets(
        doc,
        [
            "双击安装包 WorkSurface-Setup-*.exe。",
            "建议安装到非系统盘路径，便于管理。",
            "若安装器提示安装 LibreOffice：按提示完成安装（用于处理旧版 .xls 等兼容场景）。",
        ],
    )
    _add_h2(doc, "2.2 首次启动默认主题")
    _add_p(doc, "首次启动默认主题为“暖白（奶白）”。你可在【软件设置 → 界面主题】中切换。")

    _add_h2(doc, "2.3 后端服务启动")
    _add_bullets(
        doc,
        [
            "启动应用后，底部状态栏会显示后端状态（如：后端服务就绪）。",
            "若提示后端未运行：通常为首次启动初始化或端口占用导致，建议先关闭同类服务后重启应用。",
        ],
    )

    _add_h1(doc, "3. 主界面与通用功能")
    _add_h2(doc, "3.1 顶部四大模块入口")
    _add_bullets(doc, ["智能对话", "文档生成", "多媒体生成", "报告生成"])

    _add_h2(doc, "3.2 底部状态栏")
    _add_bullets(
        doc,
        [
            "显示：当前状态文案、字符/词统计、进度条。",
            "任务完成/失败后会自动回到“就绪”。",
        ],
    )

    _add_h2(doc, "3.3 软件设置（右上角齿轮）")
    _add_p(doc, "设置项会自动保存（本地缓存 + 落盘）。常用设置如下：")
    _add_bullets(
        doc,
        [
            "AI 模型服务地址（LM Studio）：后端调用大模型的地址。",
            "联网搜索引擎：自动 / 360 / 搜狗 / 必应 / 神马 / 百度。",
            "界面主题：靛紫 / 浅灰 / 棕黄 / 湛蓝 / 翠绿 / 纯黑 / 暖白。",
            "AI 最大生成 Token 数：控制单次输出上限。",
        ],
    )
    _add_p(doc, "隐藏设置：在设置弹窗打开时按 Ctrl+F11 可显示/隐藏 ComfyUI 地址配置。")

    _add_h1(doc, "4. 智能对话模块（Chat）")
    _add_h2(doc, "4.1 功能入口")
    _add_p(doc, "点击顶部“智能对话”。左侧为对话历史，右侧为对话内容与输入区。")
    _add_h2(doc, "4.2 新建/管理对话")
    _add_bullets(
        doc,
        [
            "点击“新建对话”创建新会话。",
            "会话列表支持删除（删除后不可恢复）。",
        ],
    )
    _add_h2(doc, "4.3 发送消息与附件")
    _add_bullets(
        doc,
        [
            "输入框：Enter 发送，Shift+Enter 换行。",
            "点击回形针上传文件，或直接拖拽文件到窗口。",
            "图片附件：双击查看原图；非图片附件：双击打开文件。",
            "生成中可点击“停止”中断。",
        ],
    )
    _add_h2(doc, "4.4 常见问题")
    _add_bullets(
        doc,
        [
            "连接 AI 服务失败：检查 LM Studio 是否已启动、地址是否正确、模型是否加载。",
            "提示“操作本机文件有风险”：属于安全提醒，建议备份重要文件后再让 AI 执行文件操作。",
        ],
    )

    _add_h1(doc, "5. 文档生成模块（Document）")
    _add_h2(doc, "5.1 功能入口与结构")
    _add_bullets(
        doc,
        [
            "左侧：文档列表（按路径/搜索过滤）。",
            "中间：上传素材 + AI 指令 + 生成按钮。",
            "右侧：结果预览（含 AI 思考与规划、生成结果）。",
        ],
    )
    _add_h2(doc, "5.2 文档类型")
    _add_bullets(doc, ["WORD", "PPT", "PDF", "EXCEL"])
    _add_h2(doc, "5.3 上传素材与引用")
    _add_bullets(
        doc,
        [
            "点击或拖拽文件到“上传素材”区域。",
            "上传后会显示“引用：[文件1] [文件2] …”，你可在 AI 指令中直接引用这些标记。",
            "可逐个删除已上传素材。",
        ],
    )
    _add_h2(doc, "5.4 生成流程")
    _add_numbered(
        doc,
        [
            "选择文档类型（WORD/PPT/PDF/EXCEL）。",
            "上传素材（可选）。",
            "在“AI 指令”中描述目标、格式、结构与重点。",
            "点击开始生成。",
        ],
    )
    _add_h3(doc, "PPT 特殊说明（两阶段）")
    _add_bullets(
        doc,
        [
            "阶段 1：生成 PPT 设计方案（可取消）。",
            "阶段 2：确认并按计划生成 PPT；也可选择重新生成计划。",
        ],
    )
    _add_h2(doc, "5.5 文档列表设置")
    _add_bullets(
        doc,
        [
            "打开“文档列表设置”管理文档路径。",
            "支持为路径设置显示名称，用于路径下拉筛选展示。",
        ],
    )

    _add_h1(doc, "6. 多媒体生成模块（Media）")
    _add_h2(doc, "6.1 依赖与准备")
    _add_bullets(
        doc,
        [
            "多媒体生成依赖 ComfyUI 服务。",
            "在“软件设置”里按 Ctrl+F11 显示 ComfyUI 地址并配置。",
        ],
    )
    _add_h2(doc, "6.2 生成模式")
    _add_bullets(doc, ["文生图：只用提示词生成图片。", "图生图：上传参考图并描述改动。"])
    _add_h2(doc, "6.3 提示词与参数")
    _add_bullets(
        doc,
        [
            "主提示词：描述画面内容/风格/构图，可点“自动扩写”。",
            "负向提示词：描述不希望出现的元素或瑕疵（可选）。",
            "尺寸：宽度/高度。",
        ],
    )
    _add_h2(doc, "6.4 图生图参考图（最多 3 张）")
    _add_bullets(
        doc,
        [
            "点击选择参考图，或拖拽到参考图区。",
            "提示词里可提及“参考图1/2/3”。",
            "可逐个移除参考图。",
        ],
    )
    _add_h2(doc, "6.5 结果与图库")
    _add_bullets(
        doc,
        [
            "生成结果会显示在右侧预览区。",
            "结果会缓存到左侧“已生成图库”，可双击预览原图。",
            "任务信息会显示模式/尺寸/比例/文件大小/生成时间。",
        ],
    )

    _add_h1(doc, "7. 报告生成模块（Report Studio）")
    _add_h2(doc, "7.1 核心能力")
    _add_bullets(
        doc,
        [
            "章节模板管理：启用/停用、增删、保存。",
            "主数据文件解析：支持 PDF、DOCX、TXT、XLSX（含旧版 XLS）。",
            "图表提取与插入：可按开关决定是否插入图表。",
            "问卷样本附录：可上传多个问卷样本文件并在导出时附加。",
            "导出 Word：一键组装生成最终报告 .docx。",
        ],
    )
    _add_h2(doc, "7.2 章节模板")
    _add_bullets(
        doc,
        [
            "左侧“章节模板列表”支持：新增模板、保存模板、启用/停用、删除。",
            "“已生成/未生成”用于标记该章节是否已生成内容。",
        ],
    )
    _add_h2(doc, "7.3 封面与底图图库")
    _add_bullets(
        doc,
        [
            "封面：左键打开封面图库，右键移除当前封面图。",
            "底图：左键打开底图库，右键移除当前底图。",
            "安装版已内置默认图库，首次启动会自动初始化到本地图库目录。",
        ],
    )
    _add_h2(doc, "7.4 素材上传与识别")
    _add_numbered(
        doc,
        [
            "上传主数据文件（PDF/DOCX/TXT/XLSX）。",
            "等待解析完成后查看：识别文本字数、图表提取数量、问题识别数量。",
            "根据需要上传问卷样本文件（导出时可附在末尾）。",
            "填写“报告标题”（用于导出文件名与生成上下文）。",
        ],
    )
    _add_h2(doc, "7.5 生成与导出")
    _add_bullets(
        doc,
        [
            "生成全部章节：会按已启用的章节逐章生成。",
            "导出 Word：会组装封面/目录/章节正文/图表/附录，并输出 .docx。",
            "WPS 目录页码：导出阶段会自动刷新目录与页码，确保 WPS 打开可直接显示目录。",
        ],
    )
    _add_h2(doc, "7.6 开关说明")
    _add_bullets(
        doc,
        [
            "使用原数据：生成时优先使用主数据文件解析文本。",
            "插入图表：导出 Word 时将提取到的图表插入对应位置。",
            "样本横排：问卷附录横向排版开关。",
            "问卷样本：导出时是否附加问卷样本。",
        ],
    )

    _add_h1(doc, "8. 常见问题排查（FAQ）")
    _add_h2(doc, "8.1 AI 服务不可用")
    _add_bullets(doc, ["确认 LM Studio 已启动并加载模型。", "确认设置中的 LM Studio 地址可访问。"])
    _add_h2(doc, "8.2 多媒体生成失败")
    _add_bullets(doc, ["确认 ComfyUI 已启动且地址配置正确。", "确认网络/防火墙未拦截本机端口。"])
    _add_h2(doc, "8.3 报告导出目录/页码问题")
    _add_bullets(
        doc,
        [
            "推荐使用 WPS 打开导出的 docx。",
            "若目录仍未显示：在 WPS 中对目录区域执行“更新目录/更新域”。",
        ],
    )

    _add_h1(doc, "9. 快捷键与效率建议")
    _add_bullets(
        doc,
        [
            "设置弹窗打开时：Ctrl+F11 显示/隐藏 ComfyUI 设置项。",
            "对话输入：Enter 发送，Shift+Enter 换行。",
            "多媒体图库：双击预览原图。",
        ],
    )

    _add_h1(doc, "10. 版本与支持")
    _add_p(doc, "本说明书用于当前 WorkSurface Windows 安装版功能说明。若后续版本 UI 文案或流程有调整，请以软件界面为准。")

    output = Path(os.path.expanduser("~")) / "Desktop" / "WorkSurface_项目使用说明书.docx"
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))
    return output.read_bytes()


def main() -> None:
    build_manual()


if __name__ == "__main__":
    main()

