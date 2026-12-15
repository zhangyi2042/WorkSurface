# Word 图表生成：由固定格式改为 AI 按数据语义选型

## Context

文档生成模块导出 Word 时，只要用户需求命中图表类关键词，产出永远是"饼图 + 柱状图 + 表格"的固定组合，与文档数据本身无关。根因有两处：

1. 前端 [DocumentGenerator.tsx](file:///e:/WORKSPACE/WorkSurface/components/DocumentGenerator.tsx#L2803-L2809) 在关键词命中后向提示词注入"图表类型仅使用 pie、bar、horizontal_bar、table"，把选型空间钉死。
2. 后端 [document.py](file:///e:/WORKSPACE/WorkSurface/backend/document.py#L781-L785) 的 SYSTEM_PROMPT 以固定列举 4 种结构的方式描述图表，模型倾向于每种各产一个。

此外渲染管线 [export_generator.py](file:///e:/WORKSPACE/WorkSurface/backend/export_generator.py#L197) 只白名单支持 `pie / bar / horizontal_bar / table`，其它类型会被静默丢弃。

目标（已与用户确认）：
- 图表的**数量与类型由 AI 根据数据关系自主判断**（占比→饼图、对比→柱状图、排名→条形图、趋势→折线图、多维明细→表格），禁止固定组合。
- 渲染管线**扩展现有 4 种 + 折线图（line）**，覆盖趋势类数据。
- 前端关键词触发逻辑保持现状，仅把注入指令语义化。

## 修改内容

### 1. `backend/export_generator.py` — 渲染管线支持 line

- `VISUAL_TYPE_ALIASES`（L87-102）：增加 `"line": "line"`、`"line_chart": "line"`。
- `_normalize_visual_item`（L197）：白名单改为 `{"pie", "bar", "horizontal_bar", "line", "table"}`。
- `_render_chart_image`（L429-430）：类型判断加入 `line`；新增折线绘制分支，复用现有柱状图分支的坐标轴、网格、字体、`CHART_PALETTE` 配色——每个系列绘制 polyline + 数据点 + 数值标注，多系列时画图例。
- `_append_visuals_to_excel`（L654-731）：从 `openpyxl.chart` 增导 `LineChart`，在 pie/bar 分支旁新增 line 分支（数据引用结构与 BarChart 相同）。
- Word 路径 `_append_visuals_to_word`（L564-570）与 PDF 路径 `_append_visuals_to_pdf`（L622-627）对非 table 图表统一走 `_render_chart_image`，**自动获得 line 支持，无需改动**。

### 2. `backend/document.py` — SYSTEM_PROMPT 语义化（L776-787）

将第 9 条"固定结构列举"改写为"选型指引"：

- 先分析每份数据的关系再选型：占比/构成 → `pie`；类别对比 → `bar`；排名/长标签 → `horizontal_bar`；随时间变化/趋势 → `line`；多维明细/精确数值 → `table`。
- 明确禁止机械输出"饼图+柱状图+表格"固定组合；图表数量由数据决定——可以只有 1 个，资料不足时不生成并在 `note`/`data_sources` 说明。
- 结构示例保留（含新增 line 示例），但注明是**字段格式**而非需要全部输出的类型清单。

### 3. `components/DocumentGenerator.tsx` — 前端注入指令（L2803-2809）

- `图表类型仅使用 pie、bar、horizontal_bar、table` 改为：`图表类型可选 pie / bar / horizontal_bar / line / table，请根据每份数据的关系选择最合适的一种（占比→pie、对比→bar、排名→horizontal_bar、趋势→line、多维明细→table）；图表数量与类型由数据决定，不要固定输出多种图表`。
- L2784 的关键词触发正则保持不变。

### 4. `backend/tests/test_export_generator_visuals.py`

沿用现有测试数据结构，新增一个 `line` 类型 visual（如"近三年 GDP 增速趋势"），断言：
- `_collect_visuals` 能归一化 line 类型且不被丢弃；
- `generate_word()` 产物 docx 中嵌入图表媒体（`word/media/`）；
- `generate_excel()` 产物主表中出现 LineChart（`main_sheet._charts`）。

## 验证

1. 运行后端测试：
   ```
   cd backend && python -m pytest tests/test_export_generator_visuals.py -v
   ```
2. 端到端：前端发起含"市场规模变化趋势"类需求的 Word 生成请求，导出 docx，确认趋势数据渲染为折线图而非固定饼图/柱状图。
