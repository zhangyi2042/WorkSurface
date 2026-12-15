#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
import os

prs = Presentation()
prs.slide_width = Emu(1920 * 12700)  # 1920px (16:9)
prs.slide_height = Emu(1080 * 12700)  # 1080px

# ========== 颜色定义 ==========
BG_DARK = RGBColor(0x0A, 0x0E, 0x27)
BG_LIGHT = RGBColor(0x1A, 0x1A, 0x3E)
ACCENT_BLUE = RGBColor(0x00, 0x7B, 0xFF)
ACCENT_PURPLE = RGBColor(0x8B, 0x5C, 0xF6)
TEXT_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
TEXT_GRAY = RGBColor(0x99, 0x99, 0x99)
TEXT_LIGHT = RGBColor(0xCC, 0xCC, 0xCC)
CARD_BG = RGBColor(0x15, 0x15, 0x35)
CARD_BORDER = RGBColor(0x2A, 0x2A, 0x5A)

def add_bg(slide, color=BG_DARK):
    """添加深色背景"""
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    # 返回背景形状以便后续调整z-order
    return shape

def add_gradient_bg(slide):
    """添加渐变背景"""
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, 0, 0, prs.slide_width, prs.slide_height
    )
    fill = shape.fill
    fill.background()  # 尝试使用背景填充
    shape.line.fill.background()
    return shape

def add_accent_bar(slide, y=None):
    """添加底部蓝色渐变条"""
    if y is None:
        y = prs.slide_height - Emu(3 * 12700)
    bar = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, 0, y, prs.slide_width, Emu(3 * 12700)
    )
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT_BLUE
    bar.line.fill.background()
    return bar

def add_logo(slide, x, y):
    """添加Logo区域"""
    # Logo图标
    icon = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, Emu(32 * 12700), Emu(32 * 12700)
    )
    icon.fill.solid()
    icon.fill.fore_color.rgb = ACCENT_BLUE
    icon.line.fill.background()
    
    tf = icon.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = "界"
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    # Logo文字
    txBox = slide.shapes.add_textbox(
        x + Emu(40 * 12700), y, Emu(200 * 12700), Emu(32 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = "深界智能 DeepFrontier AI"
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    return icon

def add_page_number(slide, num, total=21):
    """添加页码"""
    txBox = slide.shapes.add_textbox(
        prs.slide_width - Emu(120 * 12700),
        prs.slide_height - Emu(40 * 12700),
        Emu(100 * 12700),
        Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = f"{num:02d} / {total:02d}"
    p.font.size = Pt(12)
    p.font.color.rgb = TEXT_GRAY
    p.alignment = PP_ALIGN.RIGHT

def add_title(slide, text, subtitle=None, y_offset=0):
    """添加主标题"""
    txBox = slide.shapes.add_textbox(
        Emu(80 * 12700),
        Emu(100 * 12700) + y_offset,
        prs.slide_width - Emu(160 * 12700),
        Emu(80 * 12700)
    )
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(40)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    
    if subtitle:
        p2 = tf.add_paragraph()
        p2.text = subtitle
        p2.font.size = Pt(20)
        p2.font.color.rgb = TEXT_GRAY
        p2.font.name = "Microsoft YaHei"
        p2.alignment = PP_ALIGN.CENTER
        p2.space_before = Pt(10)

def add_card(slide, x, y, width, height, icon_text, title, desc, border_color=None):
    """添加卡片"""
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, width, height
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = CARD_BG
    
    if border_color:
        shape.line.color.rgb = border_color
        shape.line.width = Pt(1.5)
    else:
        shape.line.color.rgb = CARD_BORDER
        shape.line.width = Pt(1)
    
    # Icon
    icon = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, 
        x + Emu(16 * 12700), y + Emu(16 * 12700),
        Emu(48 * 12700), Emu(48 * 12700)
    )
    icon.fill.solid()
    icon.fill.fore_color.rgb = ACCENT_BLUE
    icon.line.fill.background()
    
    tf = icon.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = icon_text
    p.font.size = Pt(24)
    p.font.color.rgb = TEXT_WHITE
    p.alignment = PP_ALIGN.CENTER
    
    # Title
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(72 * 12700),
        width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Description
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(108 * 12700),
        width - Emu(32 * 12700), Emu(60 * 12700)
    )
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = desc
    p.font.size = Pt(12)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    p.line_spacing = Pt(18)

def add_stat(slide, x, y, number, label, width=Inches(3)):
    """添加统计数据"""
    # Number
    txBox = slide.shapes.add_textbox(x, y, width, Emu(50 * 12700))
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = number
    p.font.size = Pt(44)
    p.font.color.rgb = ACCENT_BLUE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    
    # Label
    txBox = slide.shapes.add_textbox(x, y + Emu(55 * 12700), width, Emu(30 * 12700))
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = label
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER

def add_tag(slide, x, y, text, width=Emu(100*12700)):
    """添加标签"""
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, width, Emu(28 * 12700)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor(0x1A, 0x3A, 0x5A)
    shape.line.color.rgb = ACCENT_BLUE
    shape.line.width = Pt(0.5)
    
    tf = shape.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(11)
    p.font.color.rgb = TEXT_WHITE
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    tf.paragraphs[0].space_before = Pt(2)
    tf.paragraphs[0].space_after = Pt(2)
    return shape


# ========== Slide 1: 封面 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])  # 空白布局
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))

# 主标题
txBox = slide.shapes.add_textbox(
    Emu(80 * 12700), Emu(250 * 12700),
    prs.slide_width - Emu(160 * 12700), Emu(120 * 12700)
)
tf = txBox.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "深界智能"
p.font.size = Pt(64)
p.font.color.rgb = TEXT_WHITE
p.font.bold = True
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

p2 = tf.add_paragraph()
p2.text = "DeepFrontier AI"
p2.font.size = Pt(36)
p2.font.color.rgb = RGBColor(0xA8, 0xB4, 0xFF)
p2.font.name = "Microsoft YaHei"
p2.alignment = PP_ALIGN.CENTER
p2.space_before = Pt(8)

# 副标题
txBox = slide.shapes.add_textbox(
    Emu(80 * 12700), Emu(400 * 12700),
    prs.slide_width - Emu(160 * 12700), Emu(50 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "企业级本地AI部署解决方案"
p.font.size = Pt(24)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

# 数据统计
stats_y = Emu(520 * 12700)
stats_x = [Emu(350 * 12700), Emu(650 * 12700), Emu(950 * 12700)]
add_stat(slide, stats_x[0], stats_y, "100+", "交付项目")
add_stat(slide, stats_x[1], stats_y, "99.9%", "服务可用性")
add_stat(slide, stats_x[2], stats_y, "24/7", "全天候运维")

# 底部装饰条
add_accent_bar(slide)
add_page_number(slide, 1)


# ========== Slide 2: 目录 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "目录 CONTENTS")

toc_items = [
    ("01", "公司简介与使命"),
    ("02", "市场痛点与需求"),
    ("03", "核心服务体系"),
    ("04", "技术架构详解"),
    ("05", "硬件配置方案"),
    ("06", "技术生态与合作伙伴"),
    ("07", "使用端应用场景"),
    ("08", "Agent Skills 生态"),
    ("09", "行业标杆客户"),
    ("10", "核心优势与合作"),
]

y_start = Emu(220 * 12700)
col1_x = Emu(120 * 12700)
col2_x = Emu(750 * 12700)

for i, (num, text) in enumerate(toc_items):
    if i < 5:
        x = col1_x
        y = y_start + Emu(i * 70 * 12700)
    else:
        x = col2_x
        y = y_start + Emu((i - 5) * 70 * 12700)
    
    # 数字圆圈
    circle = slide.shapes.add_shape(
        MSO_SHAPE.OVAL, x, y + Emu(8 * 12700), Emu(36 * 12700), Emu(36 * 12700)
    )
    circle.fill.solid()
    circle.fill.fore_color.rgb = ACCENT_BLUE
    circle.line.fill.background()
    
    tf = circle.text_frame
    p = tf.paragraphs[0]
    p.text = num
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    # 文字
    txBox = slide.shapes.add_textbox(
        x + Emu(48 * 12700), y + Emu(8 * 12700),
        Emu(400 * 12700), Emu(36 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(18)
    p.font.color.rgb = TEXT_LIGHT
    p.font.name = "Microsoft YaHei"

add_accent_bar(slide)
add_page_number(slide, 2)


# ========== Slide 3: 公司简介 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "关于深界智能", "ABOUT US")

# 描述
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(220 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(60 * 12700)
)
tf = txBox.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "深界智能成立于 2023 年，专注于帮助企业实现 AI 的本地化部署与应用"
p.font.size = Pt(20)
p.font.color.rgb = TEXT_LIGHT
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

# 数据统计
stats_y = Emu(330 * 12700)
stats_x = [Emu(350 * 12700), Emu(650 * 12700), Emu(950 * 12700)]
add_stat(slide, stats_x[0], stats_y, "100+", "交付项目")
add_stat(slide, stats_x[1], stats_y, "10+", "专项技术专家")
add_stat(slide, stats_x[2], stats_y, "99.9%", "客户满意度")

# 使命
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(500 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(80 * 12700)
)
tf = txBox.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "🎯 我们的使命：让每一家企业都能更安全高效地使用 AI"
p.font.size = Pt(20)
p.font.color.rgb = ACCENT_BLUE
p.font.bold = True
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 3)


# ========== Slide 4: 市场痛点 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "企业AI化面临的核心挑战")

card_data = [
    ("🔒", "数据安全危机", "金融、医疗、政务等行业数据敏感\n公有云方案存在数据出境风险\n合规要求日益严格"),
    ("💰", "成本不可控", "公有云Token成本持续攀升\n长期使用费用远超本地部署\n缺乏成本预测与优化手段"),
    ("🔧", "集成困难", "AI能力与企业现有系统割裂\n缺乏标准化集成方案\n技术团队AI能力不足"),
]

card_width = Emu(500 * 12700)
card_height = Emu(280 * 12700)
card_y = Emu(250 * 12700)
card_spacing = Emu(40 * 12700)
total_width = 3 * card_width + 2 * card_spacing
start_x = (prs.slide_width - total_width) // 2

for i, (icon, title, desc) in enumerate(card_data):
    x = start_x + i * (card_width + card_spacing)
    add_card(slide, x, card_y, card_width, card_height, icon, title, desc)

# 底部强调
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(580 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "💡 数据安全 是不可妥协的底线"
p.font.size = Pt(18)
p.font.color.rgb = RGBColor(0xFF, 0x99, 0x99)
p.font.name = "Microsoft YaHei"
p.font.bold = True
p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 4)


# ========== Slide 5: 解决方案总览 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "一站式本地AI部署方案", "从评估到落地，从部署到运维，全链路覆盖企业AI转型")

services = [
    ("🏗️", "私有化部署", "大模型完整部署于\n企业自有服务器"),
    ("📚", "知识库建立", "基于专属数据\n打造领域AI系统"),
    ("🔗", "系统集成", "无缝嵌入\nOA/CRM/ERP"),
    ("🛡️", "安全合规", "全本地化运行\n+沙箱环境"),
    ("🎨", "全栈定制", "高度定制\n专属AI场景"),
    ("🎓", "培训赋能", "系统化培训\n让AI能力沉淀"),
]

card_width = Emu(320 * 12700)
card_height = Emu(200 * 12700)
card_y = Emu(280 * 12700)
row1_x = Emu(120 * 12700)
row2_x = Emu(460 * 12700)

for i, (icon, title, desc) in enumerate(services):
    if i < 3:
        x = row1_x + i * (card_width + Emu(30 * 12700))
        y = card_y
    else:
        x = row2_x + (i - 3) * (card_width + Emu(30 * 12700))
        y = card_y + Emu(230 * 12700)
    add_card(slide, x, y, card_width, card_height, icon, title, desc)

add_accent_bar(slide)
add_page_number(slide, 5)


# ========== Slide 6: 私有化部署 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "私有化部署", "将大语言模型、多模态模型完整部署于企业自有服务器")

features = [
    ("🤖", "全模型支持", "支持市面上所有主流\n开源模型，自由选择"),
    ("⚡", "GPU自动调度", "GPU集群自动调度\n资源利用率最大化"),
    ("💎", "零Token成本", "无需任何Token成本\n一次部署，长期受益"),
]

card_width = Emu(420 * 12700)
card_height = Emu(250 * 12700)
card_y = Emu(280 * 12700)
total_width = 3 * card_width + Emu(80 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (icon, title, desc) in enumerate(features):
    x = start_x + i * (card_width + Emu(40 * 12700))
    add_card(slide, x, card_y, card_width, card_height, icon, title, desc)

# 底部特性
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(600 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "✅ 数据完全本地化处理  |  ✅ 无需任何云端依赖  |  ✅ 数据主权完全可控"
p.font.size = Pt(16)
p.font.color.rgb = RGBColor(0x66, 0xFF, 0x66)
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 6)


# ========== Slide 7: 知识库建立 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "知识库建立", "基于企业专属数据，对基础模型进行领域适配")

kb_features = [
    ("📄", "全格式支持", "知识库随意更改调整\n主流文档格式全支持"),
    ("🔄", "自动化处理", "自动化数据清洗与构建\n高效生成知识图谱"),
    ("🎯", "领域适配", "领域知识注入与对齐\n打造真正懂你业务的AI"),
    ("💾", "本地化存储", "知识库文件全本地化保存\n数据不出企业边界"),
]

card_width = Emu(420 * 12700)
card_height = Emu(220 * 12700)
row1_x = Emu(120 * 12700)
row2_x = Emu(580 * 12700)

for i, (icon, title, desc) in enumerate(kb_features):
    if i < 2:
        x = row1_x + i * (card_width + Emu(40 * 12700))
        y = Emu(280 * 12700)
    else:
        x = row2_x + (i - 2) * (card_width + Emu(40 * 12700))
        y = Emu(530 * 12700)
    add_card(slide, x, y, card_width, card_height, icon, title, desc)

add_accent_bar(slide)
add_page_number(slide, 7)


# ========== Slide 8: 系统集成 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "系统集成", "将AI能力无缝嵌入企业现有系统，开箱即用")

int_features = [
    ("🔌", "API接口", "RESTful API / gRPC接口\n标准化集成方案"),
    ("🔑", "单点登录", "与企业单点登录集成\n统一身份认证"),
    ("📋", "权限审计", "权限与审计体系对接\n完整操作追溯"),
]

card_width = Emu(420 * 12700)
card_height = Emu(220 * 12700)
card_y = Emu(280 * 12700)
total_width = 3 * card_width + Emu(80 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (icon, title, desc) in enumerate(int_features):
    x = start_x + i * (card_width + Emu(40 * 12700))
    add_card(slide, x, card_y, card_width, card_height, icon, title, desc)

# 标签区域
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(540 * 12700),
    Emu(200 * 12700), Emu(30 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "支持的集成场景"
p.font.size = Pt(14)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"

tags = ["OA系统", "CRM", "ERP", "知识库", "企业微信", "钉钉"]
tag_y = Emu(580 * 12700)
tag_x_start = Emu(200 * 12700)
for i, tag in enumerate(tags):
    add_tag(slide, tag_x_start + i * Emu(150 * 12700), tag_y, tag)

add_accent_bar(slide)
add_page_number(slide, 8)


# ========== Slide 9: 安全合规 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "安全合规", "从服务端到使用端全本地化运行，沙箱工作环境")

sec_features = [
    ("🔐", "数据加密", "全链路数据加密传输\n严格的访问控制机制"),
    ("🛡️", "内容安全", "智能内容审核机制\n多层级安全防护"),
    ("📊", "审计日志", "完整的操作审计日志\n全链路追溯能力"),
]

card_width = Emu(420 * 12700)
card_height = Emu(250 * 12700)
card_y = Emu(280 * 12700)
total_width = 3 * card_width + Emu(80 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (icon, title, desc) in enumerate(sec_features):
    x = start_x + i * (card_width + Emu(40 * 12700))
    add_card(slide, x, card_y, card_width, card_height, icon, title, desc)

# 底部
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(600 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "🏆 数据不出域，智能触手可及"
p.font.size = Pt(20)
p.font.color.rgb = RGBColor(0xFF, 0xD7, 0x00)
p.font.name = "Microsoft YaHei"
p.font.bold = True
p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 9)


# ========== Slide 10: 全栈定制与培训 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "全栈定制开发 & 培训赋能")

# 左卡片
card_width = Emu(600 * 12700)
card_height = Emu(350 * 12700)
card_y = Emu(250 * 12700)

# 定制开发
card = slide.shapes.add_shape(
    MSO_SHAPE.ROUNDED_RECTANGLE,
    Emu(120 * 12700), card_y, card_width, card_height
)
card.fill.solid()
card.fill.fore_color.rgb = CARD_BG
card.line.color.rgb = CARD_BORDER
card.line.width = Pt(1)

txBox = slide.shapes.add_textbox(
    Emu(140 * 12700), card_y + Emu(20 * 12700),
    card_width - Emu(40 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "🎨 全栈定制开发"
p.font.size = Pt(22)
p.font.color.rgb = TEXT_WHITE
p.font.bold = True
p.font.name = "Microsoft YaHei"

items = ["✅ SOP全定制", "✅ 场景和功能完全自由", "✅ 不借用任何三方平台"]
for j, item in enumerate(items):
    txBox = slide.shapes.add_textbox(
        Emu(140 * 12700), card_y + Emu(80 * 12700) + j * Emu(40 * 12700),
        card_width - Emu(40 * 12700), Emu(35 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = item
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_LIGHT
    p.font.name = "Microsoft YaHei"

txBox = slide.shapes.add_textbox(
    Emu(140 * 12700), card_y + Emu(240 * 12700),
    card_width - Emu(40 * 12700), Emu(60 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "针对企业实际需求，高度定制专属AI使用场景和数字架构"
p.font.size = Pt(14)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"

# 右卡片
card = slide.shapes.add_shape(
    MSO_SHAPE.ROUNDED_RECTANGLE,
    Emu(780 * 12700), card_y, card_width, card_height
)
card.fill.solid()
card.fill.fore_color.rgb = CARD_BG
card.line.color.rgb = CARD_BORDER
card.line.width = Pt(1)

txBox = slide.shapes.add_textbox(
    Emu(800 * 12700), card_y + Emu(20 * 12700),
    card_width - Emu(40 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "🎓 培训赋能"
p.font.size = Pt(22)
p.font.color.rgb = TEXT_WHITE
p.font.bold = True
p.font.name = "Microsoft YaHei"

items = ["✅ 定制化培训课程", "✅ 实操工作坊", "✅ 持续技术支援"]
for j, item in enumerate(items):
    txBox = slide.shapes.add_textbox(
        Emu(800 * 12700), card_y + Emu(80 * 12700) + j * Emu(40 * 12700),
        card_width - Emu(40 * 12700), Emu(35 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = item
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_LIGHT
    p.font.name = "Microsoft YaHei"

txBox = slide.shapes.add_textbox(
    Emu(800 * 12700), card_y + Emu(240 * 12700),
    card_width - Emu(40 * 12700), Emu(60 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "让AI能力真正沉淀在组织内部"
p.font.size = Pt(14)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"

add_accent_bar(slide)
add_page_number(slide, 10)


# ========== Slide 11: 技术架构 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "系统架构 · 四层架构设计")

layers = [
    ("🌐 应用层", ["API网关", "会话管理", "安全审计", "监控告警"]),
    ("⚡ 推理层", ["vLLM推理引擎", "TensorRT-LLM", "模型路由", "负载均衡"]),
    ("📚 知识层", ["向量数据库", "文档处理引擎", "Embedding服务", "缓存系统"]),
    ("🖥️ 基础设施层", ["GPU集群", "分布式存储", "网络互联", "容器编排"]),
]

layer_height = Emu(100 * 12700)
layer_y_start = Emu(240 * 12700)
layer_x = Emu(120 * 12700)
layer_width = prs.slide_width - Emu(240 * 12700)

for i, (title, items) in enumerate(layers):
    y = layer_y_start + i * (layer_height + Emu(15 * 12700))
    
    # Layer background
    layer = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, layer_x, y, layer_width, layer_height
    )
    layer.fill.solid()
    layer.fill.fore_color.rgb = CARD_BG
    layer.line.color.rgb = CARD_BORDER
    layer.line.width = Pt(1)
    
    # Title
    txBox = slide.shapes.add_textbox(
        layer_x + Emu(20 * 12700), y + Emu(10 * 12700),
        layer_width - Emu(40 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(18)
    p.font.color.rgb = ACCENT_BLUE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Items
    item_y = y + Emu(40 * 12700)
    for j, item in enumerate(items):
        item_x = layer_x + Emu(20 * 12700) + j * Emu(220 * 12700)
        tag = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            item_x, item_y, Emu(200 * 12700), Emu(40 * 12700)
        )
        tag.fill.solid()
        tag.fill.fore_color.rgb = RGBColor(0x0A, 0x2A, 0x4A)
        tag.line.color.rgb = ACCENT_BLUE
        tag.line.width = Pt(0.5)
        
        tf = tag.text_frame
        p = tf.paragraphs[0]
        p.text = item
        p.font.size = Pt(12)
        p.font.color.rgb = TEXT_WHITE
        p.font.name = "Microsoft YaHei"
        p.alignment = PP_ALIGN.CENTER
        tf.paragraphs[0].space_before = Pt(4)
        tf.paragraphs[0].space_after = Pt(4)

add_accent_bar(slide)
add_page_number(slide, 11)


# ========== Slide 12: 硬件配置 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "硬件配置方案", "根据企业规模，提供从单机到百卡集群的弹性部署方案")

hw_configs = [
    ("小型企业", "1-30人", [("GPU数量", "1-4卡"), ("显存配置", "64GB × N"), ("适用模型", "30B-80B"), ("推理吞吐", "~200 tok/s")]),
    ("中型企业", "30-100人", [("GPU数量", "8-16卡"), ("显存配置", "96GB × N"), ("适用模型", "80B-300B"), ("推理吞吐", "~1000 tok/s")]),
    ("大型企业", "100人以上", [("GPU数量", "32-128卡"), ("显存配置", "120GB × N"), ("适用模型", "500B+"), ("推理吞吐", "~5000+ tok/s")]),
]

card_width = Emu(450 * 12700)
card_height = Emu(320 * 12700)
card_y = Emu(260 * 12700)
total_width = 3 * card_width + Emu(80 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (title, subtitle, specs) in enumerate(hw_configs):
    x = start_x + i * (card_width + Emu(40 * 12700))
    
    # Card
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, card_y, card_width, card_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    if i == 1:  # Highlight middle card
        card.line.color.rgb = ACCENT_BLUE
        card.line.width = Pt(2)
    else:
        card.line.color.rgb = CARD_BORDER
        card.line.width = Pt(1)
    
    # Title
    txBox = slide.shapes.add_textbox(
        x + Emu(20 * 12700), card_y + Emu(20 * 12700),
        card_width - Emu(40 * 12700), Emu(80 * 12700)
    )
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(20)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    
    p2 = tf.add_paragraph()
    p2.text = subtitle
    p2.font.size = Pt(14)
    p2.font.color.rgb = TEXT_GRAY
    p2.font.name = "Microsoft YaHei"
    p2.alignment = PP_ALIGN.CENTER
    
    # Specs
    spec_y = card_y + Emu(110 * 12700)
    for j, (label, value) in enumerate(specs):
        sy = spec_y + j * Emu(50 * 12700)
        
        txBox = slide.shapes.add_textbox(
            x + Emu(20 * 12700), sy, Emu(150 * 12700), Emu(35 * 12700)
        )
        tf = txBox.text_frame
        p = tf.paragraphs[0]
        p.text = label
        p.font.size = Pt(13)
        p.font.color.rgb = TEXT_GRAY
        p.font.name = "Microsoft YaHei"
        
        txBox = slide.shapes.add_textbox(
            x + Emu(170 * 12700), sy, card_width - Emu(190 * 12700), Emu(35 * 12700)
        )
        tf = txBox.text_frame
        p = tf.paragraphs[0]
        p.text = value
        p.font.size = Pt(13)
        p.font.color.rgb = TEXT_WHITE
        p.font.name = "Microsoft YaHei"
        p.alignment = PP_ALIGN.RIGHT

add_accent_bar(slide)
add_page_number(slide, 12)


# ========== Slide 13: 性能指标 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "关键性能指标")

perf_items = [
    ("99.9%", "系统可用性"),
    ("毫秒级", "首字延迟"),
    ("高并发", "并发处理能力"),
    ("24/7", "全天候运维"),
]

perf_y = Emu(280 * 12700)
perf_spacing = Emu(250 * 12700)
total_width = 4 * Emu(200 * 12700) + 3 * perf_spacing
start_x = (prs.slide_width - total_width) // 2

for i, (value, label) in enumerate(perf_items):
    x = start_x + i * (Emu(200 * 12700) + perf_spacing)
    
    # Value
    txBox = slide.shapes.add_textbox(x, perf_y, Emu(200 * 12700), Emu(60 * 12700))
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = value
    p.font.size = Pt(44)
    p.font.color.rgb = ACCENT_BLUE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    
    # Label
    txBox = slide.shapes.add_textbox(x, perf_y + Emu(70 * 12700), Emu(200 * 12700), Emu(30 * 12700))
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = label
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER

# 底部
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(550 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(80 * 12700)
)
tf = txBox.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "📊 成本全可控的企业级AI服务端部署方案"
p.font.size = Pt(18)
p.font.color.rgb = TEXT_LIGHT
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

p2 = tf.add_paragraph()
p2.text = "部署成本全可控 · 数据全本地化 · 不出境、不注入"
p2.font.size = Pt(14)
p2.font.color.rgb = TEXT_GRAY
p2.font.name = "Microsoft YaHei"
p2.alignment = PP_ALIGN.CENTER
p2.space_before = Pt(8)

add_accent_bar(slide)
add_page_number(slide, 13)


# ========== Slide 14: 技术生态 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "技术生态", "强大的技术平台支撑，全栈式AI基础设施")

ecosystem = [
    ("NVIDIA", "专业CUDA加速平台", RGBColor(0x76, 0xB9, 0x00)),
    ("Hugging Face", "市面主流开源大模型", RGBColor(0xFF, 0xD2, 0x1F)),
    ("vLLM", "本地大模型驱动平台", ACCENT_BLUE),
    ("Milvus", "高性能向量数据库", ACCENT_PURPLE),
    ("Electron + Python", "专属办公场景全栈架构", RGBColor(0xF7, 0xDF, 0x1E)),
    ("AI-Agent", "多场景Agent应用框架", ACCENT_BLUE),
]

card_width = Emu(320 * 12700)
card_height = Emu(180 * 12700)
row1_y = Emu(280 * 12700)
row2_y = Emu(500 * 12700)
row1_x = Emu(120 * 12700)
row2_x = Emu(480 * 12700)

for i, (name, desc, color) in enumerate(ecosystem):
    if i < 3:
        x = row1_x + i * (card_width + Emu(30 * 12700))
        y = row1_y
    else:
        x = row2_x + (i - 3) * (card_width + Emu(30 * 12700))
        y = row2_y
    
    # Card
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, card_width, card_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)
    
    # Name
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(16 * 12700),
        card_width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = name
    p.font.size = Pt(16)
    p.font.color.rgb = color
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Desc
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(55 * 12700),
        card_width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = desc
    p.font.size = Pt(12)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"

add_accent_bar(slide)
add_page_number(slide, 14)


# ========== Slide 15: 应用场景 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "六大核心应用场景", "覆盖企业核心业务场景，开箱即用")

scenes = [
    ("💬", "智能对话", "AI客服系统，7×24小时自动应答", ["多轮对话", "知识检索", "人工接管"]),
    ("📄", "文档处理", "智能文档助手，多格式全支持", ["多格式支持", "精准引用", "摘要生成"]),
    ("📊", "数据分析", "自然语言查询，自动生成报表", ["自然语言查询", "自动可视化", "趋势预测"]),
    ("💻", "开发辅助", "AI编程助手，效率提升3倍+", ["代码补全", "代码审查", "多语言"]),
    ("🎨", "视觉处理", "智能多媒体内容生成编辑", ["图片生成", "图片编辑", "视频处理"]),
    ("🔗", "系统集成", "AI能力嵌入OA/CRM/ERP", ["API集成", "单点登录", "权限对接"]),
]

card_width = Emu(350 * 12700)
card_height = Emu(250 * 12700)
row1_y = Emu(280 * 12700)
row2_y = Emu(560 * 12700)
row1_x = Emu(100 * 12700)
row2_x = Emu(480 * 12700)

for i, (icon, title, desc, features) in enumerate(scenes):
    if i < 3:
        x = row1_x + i * (card_width + Emu(30 * 12700))
        y = row1_y
    else:
        x = row2_x + (i - 3) * (card_width + Emu(30 * 12700))
        y = row2_y
    
    # Card
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, card_width, card_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)
    
    # Icon
    icon_shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        x + Emu(16 * 12700), y + Emu(16 * 12700),
        Emu(40 * 12700), Emu(40 * 12700)
    )
    icon_shape.fill.solid()
    icon_shape.fill.fore_color.rgb = ACCENT_BLUE
    icon_shape.line.fill.background()
    
    tf = icon_shape.text_frame
    p = tf.paragraphs[0]
    p.text = icon
    p.font.size = Pt(20)
    p.font.color.rgb = TEXT_WHITE
    p.alignment = PP_ALIGN.CENTER
    
    # Title
    txBox = slide.shapes.add_textbox(
        x + Emu(65 * 12700), y + Emu(16 * 12700),
        card_width - Emu(81 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Desc
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(65 * 12700),
        card_width - Emu(32 * 12700), Emu(40 * 12700)
    )
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = desc
    p.font.size = Pt(12)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    
    # Features
    feature_y = y + Emu(115 * 12700)
    for j, feat in enumerate(features):
        fx = x + Emu(16 * 12700) + j * Emu(105 * 12700)
        tag = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, fx, feature_y, Emu(95 * 12700), Emu(24 * 12700)
        )
        tag.fill.solid()
        tag.fill.fore_color.rgb = RGBColor(0x0A, 0x2A, 0x4A)
        tag.line.fill.background()
        
        tf = tag.text_frame
        p = tf.paragraphs[0]
        p.text = feat
        p.font.size = Pt(10)
        p.font.color.rgb = TEXT_WHITE
        p.font.name = "Microsoft YaHei"
        p.alignment = PP_ALIGN.CENTER
        tf.paragraphs[0].space_before = Pt(2)
        tf.paragraphs[0].space_after = Pt(2)

add_accent_bar(slide)
add_page_number(slide, 15)


# ========== Slide 16: 模型切换 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "模型即时切换", "不同工作场景自由切换模型，一键切换，无需手动配置")

# Model tags
models = ["🔵 DeepSeek R1", "🔵 Qwen-Max", "🟣 Llama 3.3", "🟡 GLM-4-Plus", "🟢 Yi-1.5-34B"]
model_y = Emu(260 * 12700)
model_x_start = Emu(200 * 12700)

for i, model in enumerate(models):
    tag = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        model_x_start + i * Emu(180 * 12700), model_y,
        Emu(160 * 12700), Emu(36 * 12700)
    )
    tag.fill.solid()
    tag.fill.fore_color.rgb = RGBColor(0x1A, 0x3A, 0x5A)
    tag.line.color.rgb = ACCENT_BLUE
    tag.line.width = Pt(1)
    
    tf = tag.text_frame
    p = tf.paragraphs[0]
    p.text = model
    p.font.size = Pt(13)
    p.font.color.rgb = TEXT_WHITE
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    tf.paragraphs[0].space_before = Pt(4)
    tf.paragraphs[0].space_after = Pt(4)

# Smart routing box
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(340 * 12700),
    Emu(300 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "🎯 场景 → 模型 智能路由"
p.font.size = Pt(20)
p.font.color.rgb = TEXT_WHITE
p.font.bold = True
p.font.name = "Microsoft YaHei"

# Routing items
routing_items = [
    ("代码补全", "代码审查"), ("单元测试", "Bug修复"),
    ("架构设计", "创意写作"), ("数据分析", "图像生成")
]
routing_y = Emu(400 * 12700)
for i, (item1, item2) in enumerate(routing_items):
    y = routing_y + i * Emu(45 * 12700)
    
    txBox = slide.shapes.add_textbox(
        Emu(120 * 12700), y, Emu(400 * 12700), Emu(35 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = f"✅ {item1}"
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_LIGHT
    p.font.name = "Microsoft YaHei"
    
    txBox = slide.shapes.add_textbox(
        Emu(540 * 12700), y, Emu(400 * 12700), Emu(35 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = f"✅ {item2}"
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_LIGHT
    p.font.name = "Microsoft YaHei"

add_accent_bar(slide)
add_page_number(slide, 16)


# ========== Slide 17: Agent Skills ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "Agent Skills 生态", "100+ 专业 Agent Skills，按需加载、即插即用")

skills = [
    ("20", "文档处理", "PDF/Word/Excel/PPT智能解析"),
    ("20", "代码工程", "代码补全/生成/审查/重构"),
    ("15", "数据分析", "自然语言查询/自动可视化"),
    ("10", "图像生成", "文生图/图生图/风格迁移"),
    ("10", "视频制作", "文生视频/图生视频/剪辑"),
    ("8", "知识检索", "RAG增强/精准引用/多源聚合"),
    ("5", "自动化工作流", "任务编排/条件触发/定时执行"),
    ("5", "多语言翻译", "100+语种互译/实时翻译"),
]

skill_width = Emu(280 * 12700)
skill_height = Emu(150 * 12700)
col_count = 4
row1_y = Emu(280 * 12700)
row2_y = Emu(470 * 12700)
total_width = col_count * skill_width + (col_count - 1) * Emu(20 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (count, name, desc) in enumerate(skills):
    if i < col_count:
        x = start_x + i * (skill_width + Emu(20 * 12700))
        y = row1_y
    else:
        x = start_x + (i - col_count) * (skill_width + Emu(20 * 12700))
        y = row2_y
    
    # Card
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, skill_width, skill_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)
    
    # Count
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(16 * 12700),
        Emu(60 * 12700), Emu(40 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = count
    p.font.size = Pt(28)
    p.font.color.rgb = ACCENT_BLUE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Name
    txBox = slide.shapes.add_textbox(
        x + Emu(80 * 12700), y + Emu(16 * 12700),
        skill_width - Emu(96 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = name
    p.font.size = Pt(14)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Desc
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(65 * 12700),
        skill_width - Emu(32 * 12700), Emu(40 * 12700)
    )
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = desc
    p.font.size = Pt(11)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"

add_accent_bar(slide)
add_page_number(slide, 17)


# ========== Slide 18: 三方集成 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "三方集成生态", "深度集成 60+ 主流AI模型与服务，灵活选择，自由切换")

integration_data = [
    ("🤖 AI对话模型", ["ChatGPT", "Gemini", "Claude", "DeepSeek", "文心一言", "通义千问", "Kimi", "智谱清言"]),
    ("🔍 AI搜索", ["Google", "百度AI搜索", "秘塔AI搜索", "Perplexity", "Poe", "Grok/X"]),
    ("⚙️ 开发&自动化", ["GitHub Copilot", "Coze", "Dify", "n8n", "WPS灵犀"]),
    ("🌐 浏览器助手", ["Monica", "NotebookLM", "HuggingChat"]),
]

card_width = Emu(500 * 12700)
card_height = Emu(200 * 12700)
row1_y = Emu(280 * 12700)
row2_y = Emu(510 * 12700)

for i, (category, items) in enumerate(integration_data):
    if i < 2:
        x = Emu(120 * 12700) + i * (card_width + Emu(40 * 12700))
        y = row1_y
    else:
        x = Emu(120 * 12700) + (i - 2) * (card_width + Emu(40 * 12700))
        y = row2_y
    
    # Card
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, card_width, card_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)
    
    # Category title
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(16 * 12700),
        card_width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = category
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    
    # Tags
    tag_y = y + Emu(55 * 12700)
    for j, tag_text in enumerate(items):
        col = j % 4
        row = j // 4
        tag_x = x + Emu(16 * 12700) + col * Emu(120 * 12700)
        tag_item_y = tag_y + row * Emu(32 * 12700)
        
        tag = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            tag_x, tag_item_y, Emu(110 * 12700), Emu(26 * 12700)
        )
        tag.fill.solid()
        tag.fill.fore_color.rgb = RGBColor(0x1A, 0x3A, 0x5A)
        tag.line.fill.background()
        
        tf = tag.text_frame
        p = tf.paragraphs[0]
        p.text = tag_text
        p.font.size = Pt(10)
        p.font.color.rgb = TEXT_WHITE
        p.font.name = "Microsoft YaHei"
        p.alignment = PP_ALIGN.CENTER
        tf.paragraphs[0].space_before = Pt(2)
        tf.paragraphs[0].space_after = Pt(2)

add_accent_bar(slide)
add_page_number(slide, 18)


# ========== Slide 19: 无缝集成 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "无缝集成 · 全渠道接入", "AI能力已深度集成到企业最常用的沟通平台，员工无需切换工具即可使用")

platforms = ["Telegram", "Discord", "Slack", "企业微信", "钉钉"]
platform_y = Emu(350 * 12700)
platform_width = Emu(200 * 12700)
platform_height = Emu(80 * 12700)
total_width = 5 * platform_width + 4 * Emu(30 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, platform in enumerate(platforms):
    x = start_x + i * (platform_width + Emu(30 * 12700))
    
    tag = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, platform_y, platform_width, platform_height
    )
    tag.fill.solid()
    tag.fill.fore_color.rgb = CARD_BG
    tag.line.color.rgb = ACCENT_BLUE
    tag.line.width = Pt(1.5)
    
    tf = tag.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = platform
    p.font.size = Pt(18)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    tf.paragraphs[0].space_before = Pt(15)
    tf.paragraphs[0].space_after = Pt(15)

# 底部
txBox = slide.shapes.add_textbox(
    Emu(120 * 12700), Emu(600 * 12700),
    prs.slide_width - Emu(240 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "🎯 触达每一个工作场景，AI能力随时可用"
p.font.size = Pt(20)
p.font.color.rgb = ACCENT_BLUE
p.font.name = "Microsoft YaHei"
p.font.bold = True
p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 19)


# ========== Slide 20: 客户 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))
add_title(slide, "行业标杆客户", "众多头部企业的信赖之选")

clients = [
    ("平安集团", "金融 · 保险"),
    ("微众银行", "银行 · 金融科技"),
    ("中科院", "科研 · 学术"),
    ("中国社会科学院", "科研 · 学术"),
    ("麦当劳", "餐饮 · 连锁经营"),
    ("汇付天下", "支付 · 金融科技"),
    ("良信电器", "电气 · 智能制造"),
    ("南方电网", "电力 · 能源"),
    ("恒瑞医药", "医药 · 生物科技"),
    ("迈克生物", "医疗 · 生物技术"),
    ("华住会", "酒店 · 生活服务"),
    ("智慧芽", "知识产权 · 科技服务"),
]

card_width = Emu(280 * 12700)
card_height = Emu(100 * 12700)
col_count = 4
row1_y = Emu(280 * 12700)
row2_y = Emu(410 * 12700)
row3_y = Emu(540 * 12700)
total_width = col_count * card_width + (col_count - 1) * Emu(20 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (name, industry) in enumerate(clients):
    if i < col_count:
        x = start_x + i * (card_width + Emu(20 * 12700))
        y = row1_y
    elif i < col_count * 2:
        x = start_x + (i - col_count) * (card_width + Emu(20 * 12700))
        y = row2_y
    else:
        x = start_x + (i - col_count * 2) * (card_width + Emu(20 * 12700))
        y = row3_y
    
    # Card
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, card_width, card_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)
    
    # Name
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(16 * 12700),
        card_width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = name
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    
    # Industry
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), y + Emu(52 * 12700),
        card_width - Emu(32 * 12700), Emu(25 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = industry
    p.font.size = Pt(11)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 20)


# ========== Slide 21: 结尾 ==========
slide = prs.slides.add_slide(prs.slide_layouts[6])
add_bg(slide)
add_logo(slide, Emu(40 * 12700), Emu(30 * 12700))

# 标题
txBox = slide.shapes.add_textbox(
    Emu(80 * 12700), Emu(150 * 12700),
    prs.slide_width - Emu(160 * 12700), Emu(80 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "准备好开启AI转型了吗？"
p.font.size = Pt(44)
p.font.color.rgb = TEXT_WHITE
p.font.bold = True
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

# 副标题
txBox = slide.shapes.add_textbox(
    Emu(80 * 12700), Emu(250 * 12700),
    prs.slide_width - Emu(160 * 12700), Emu(40 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "即刻预约技术咨询，我们的专家将为您量身定制方案"
p.font.size = Pt(20)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

# 四大优势
advantages = [
    ("🔒", "数据主权可控", "所有数据在本地闭环处理"),
    ("📦", "开箱即用", "全链路完整定制化交付"),
    ("📈", "弹性扩展", "从单GPU到百卡集群"),
    ("👥", "专业团队", "来自一线AI实验室"),
]

adv_width = Emu(280 * 12700)
adv_height = Emu(150 * 12700)
adv_y = Emu(330 * 12700)
total_width = 4 * adv_width + 3 * Emu(30 * 12700)
start_x = (prs.slide_width - total_width) // 2

for i, (icon, title, desc) in enumerate(advantages):
    x = start_x + i * (adv_width + Emu(30 * 12700))
    
    card = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, adv_y, adv_width, adv_height
    )
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_BG
    card.line.color.rgb = CARD_BORDER
    card.line.width = Pt(1)
    
    # Icon
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), adv_y + Emu(16 * 12700),
        adv_width - Emu(32 * 12700), Emu(36 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = icon
    p.font.size = Pt(28)
    p.alignment = PP_ALIGN.CENTER
    
    # Title
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), adv_y + Emu(60 * 12700),
        adv_width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(16)
    p.font.color.rgb = TEXT_WHITE
    p.font.bold = True
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER
    
    # Desc
    txBox = slide.shapes.add_textbox(
        x + Emu(16 * 12700), adv_y + Emu(95 * 12700),
        adv_width - Emu(32 * 12700), Emu(30 * 12700)
    )
    tf = txBox.text_frame
    p = tf.paragraphs[0]
    p.text = desc
    p.font.size = Pt(12)
    p.font.color.rgb = TEXT_GRAY
    p.font.name = "Microsoft YaHei"
    p.alignment = PP_ALIGN.CENTER

# 联系方式
contact_y = Emu(520 * 12700)

# 电话
txBox = slide.shapes.add_textbox(
    Emu(350 * 12700), contact_y, Emu(200 * 12700), Emu(60 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "电话咨询"
p.font.size = Pt(12)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

p2 = tf.add_paragraph()
p2.text = "180-3477-0728"
p2.font.size = Pt(18)
p2.font.color.rgb = TEXT_WHITE
p2.font.bold = True
p2.font.name = "Microsoft YaHei"
p2.alignment = PP_ALIGN.CENTER
p2.space_before = Pt(8)

# 地址
txBox = slide.shapes.add_textbox(
    Emu(650 * 12700), contact_y, Emu(300 * 12700), Emu(60 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "公司地址"
p.font.size = Pt(12)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

p2 = tf.add_paragraph()
p2.text = "成都市高新区梓州大道4111号"
p2.font.size = Pt(16)
p2.font.color.rgb = TEXT_WHITE
p2.font.name = "Microsoft YaHei"
p2.alignment = PP_ALIGN.CENTER
p2.space_before = Pt(8)

# 网站
txBox = slide.shapes.add_textbox(
    Emu(1050 * 12700), contact_y, Emu(200 * 12700), Emu(60 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "官方网站"
p.font.size = Pt(12)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

p2 = tf.add_paragraph()
p2.text = "https://sjai.top"
p2.font.size = Pt(16)
p2.font.color.rgb = ACCENT_BLUE
p2.font.name = "Microsoft YaHei"
p2.alignment = PP_ALIGN.CENTER
p2.space_before = Pt(8)

# 底部版权
txBox = slide.shapes.add_textbox(
    Emu(80 * 12700), prs.slide_height - Emu(80 * 12700),
    prs.slide_width - Emu(160 * 12700), Emu(30 * 12700)
)
tf = txBox.text_frame
p = tf.paragraphs[0]
p.text = "© 2026 深界智能 DeepFrontier AI. 保留所有权利。"
p.font.size = Pt(12)
p.font.color.rgb = TEXT_GRAY
p.font.name = "Microsoft YaHei"
p.alignment = PP_ALIGN.CENTER

add_accent_bar(slide)
add_page_number(slide, 21)


# ========== 保存 ==========
output_path = r"E:\WORKSPACE\WorkSurface\深界智能介绍.pptx"
prs.save(output_path)
print(f"✅ PPT已生成: {output_path}")
print(f"📊 共 21 页")