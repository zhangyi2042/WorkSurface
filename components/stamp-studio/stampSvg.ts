export type StampShape = "circle" | "square" | "oval" | "rect" | "legal";
export type StampKind = "official" | "finance" | "contract" | "acceptance";

export type StampCenterMark = "star" | "none";

/** 底部自定义文字单项（共 3 个槽位，可分别启用；全部未启用时显示编号） */
export interface StampBottomTextItem {
  /** 是否启用 */
  enabled?: boolean;
  /** 自定义文字内容 */
  text?: string;
  /** 文字大小缩放百分比（30-130，缺省 100） */
  size?: number;
  /** 纵向位置（200 视窗下的 y 坐标，128-182，缺省 155.5） */
  y?: number;
  /** 字间距（-10 到 10，缺省 4；负值字符收紧） */
  spacing?: number;
  /** 横向宽度缩放百分比（50-160，缺省 100） */
  width?: number;
  /** 纵向拉伸百分比（80-160，缺省 110） */
  stretch?: number;
}

export const STAMP_BOTTOM_TEXT_COUNT = 3;

/** 方形章文字行单项（共 3 个槽位，参数逐行独立；旧存档缺省时按 companyName 拆行派生） */
export interface RectLineItem {
  /** 是否启用 */
  enabled?: boolean;
  /** 该行文字内容 */
  text?: string;
  /** 文字大小缩放百分比（30-500，缺省 100） */
  size?: number;
  /** 字间距缩放百分比（60-160，缺省 100；<100 字符收紧） */
  spacing?: number;
  /** 横向宽度缩放百分比（50-160，缺省 100） */
  width?: number;
  /** 纵向拉伸百分比（80-160，缺省 100） */
  stretch?: number;
  /** 文字高度位置（200 视窗 y 坐标，group 空间，缺省按 RECT_LINE_DEFAULT_Y 逐行取） */
  y?: number;
  /** 字体选项 key（见 STAMP_FONT_OPTIONS，缺省 default） */
  font?: string;
  /** 水平偏移（-50 到 50，缺省 0；负数左移，正数右移） */
  xOffset?: number;
}

export const RECT_LINE_COUNT = 3;

export const RECT_LINE_LABEL = ["行一", "行二", "行三"];

/** 三行文字默认 Y 位置（200 视窗，group 空间；rectLines[i].y 可逐行覆盖） */
export const RECT_LINE_DEFAULT_Y = [58, 94, 130];

/** 方形章底部编号默认 Y 位置（200 视窗，group 空间；spec.bottomDigitsY 可覆盖） */
export const RECT_DIGITS_DEFAULT_Y = 158;

/** 椭圆章·中部横排文字（税号）默认 Y 位置（200 视窗） */
export const OVAL_CENTER_DEFAULT_Y = 102;
/** 椭圆章·下部横排文字（发票专用章）默认 Y 位置（200 视窗） */
export const OVAL_FOOTER_DEFAULT_Y = 135;
/** 椭圆章·中部横排文字默认纵向拉伸（%）：参考图税号为瘦高字形 */
export const OVAL_CENTER_DEFAULT_STRETCH = 145;
/** 椭圆章·下部横排文字默认纵向拉伸（%）：参考图章种名明显高于普通字号 */
export const OVAL_FOOTER_DEFAULT_STRETCH = 130;
/** 椭圆章·下部横排文字默认内容 */
export const OVAL_FOOTER_DEFAULT_TEXT = "发票专用章";

/**
 * 椭圆章中部/下部横排文字单项（中部税号、下部发票专用章各一套）。
 * 中部横排内容取 spec.taxNumber，本项仅承载缩放/位置参数；下部横排内容取本项 text。
 */
export interface OvalTextItem {
  /** 是否启用（中部税号默认启用；下部可关） */
  enabled?: boolean;
  /** 文字内容（仅下部横排使用；中部横排内容取 spec.taxNumber） */
  text?: string;
  /** 字号缩放百分比（30-130，缺省 100） */
  size?: number;
  /** 字距（-10 到 10，缺省 0；中部/下部横排为 px 字距） */
  spacing?: number;
  /** 横向宽度缩放百分比（50-160，缺省 100） */
  width?: number;
  /** 纵向拉伸百分比（80-160，缺省 100） */
  stretch?: number;
  /** 纵向位置（200 视窗 y 坐标，中部缺省 102，下部缺省 135） */
  y?: number;
}

export interface StampSpec {
  shape: StampShape;
  kind: StampKind;
  companyName: string;
  taxNumber: string;
  stampNumber: string;
  centerMark: StampCenterMark;
  distressed: boolean;
  /** 底部自定义文字（3 个槽位，可分别启用；全部未启用时显示编号）；旧存档缺省视为均未启用 */
  bottomTexts?: StampBottomTextItem[];
  /** 方形章三行文字（3 个槽位，可分别启用）；缺省按 companyName 拆行派生 */
  rectLines?: RectLineItem[];
  /** 公司名称（顶部/环绕文字）字号缩放百分比（30-130，缺省 100） */
  topTextSize?: number;
  /** 公司名称字距缩放百分比（椭圆章 20-300，缺省 100；弧排跨度随内容长度自适应，圆形/方形仍按 60-160 限制） */
  topTextSpacing?: number;
  /** 公司名称横向宽度缩放百分比（50-160，缺省 100） */
  topTextWidth?: number;
  /** 公司名称纵向拉伸百分比（80-160，缺省 100；100% 对应内置默认高矮比例） */
  topTextStretch?: number;
  /** 椭圆章·中部横排文字（公司税号，内容取 spec.taxNumber；本项为缩放/位置参数） */
  ovalCenter?: OvalTextItem;
  /** 椭圆章·下部横排文字（发票专用章，内容默认“发票专用章”） */
  ovalFooter?: OvalTextItem;
  /** 整体形状：印章高度比例（宽度不变，50-130，缺省 100；<100 偏横向宽章，>100 偏竖向高章；方形页） */
  overallHeight?: number;
  /** 文字字体选项 key（见 STAMP_FONT_OPTIONS，缺省 default） */
  textFont?: string;
  /** 底部数字字号缩放百分比（30-130，缺省 100） */
  bottomDigitsSize?: number;
  /** 底部数字字距偏移（椭圆章 -9~30，每 10 单位 = 100% 字距，缺省 0；弧排跨度随编号长度自适应） */
  bottomDigitsSpacing?: number;
  /** 底部数字横向宽度缩放百分比（50-160，缺省 100） */
  bottomDigitsWidth?: number;
  /** 底部数字纵向拉伸百分比（80-160，缺省 100） */
  bottomDigitsStretch?: number;
  /** 底部数字上下位置（200 视窗 y 坐标，group 空间，缺省按 RECT_DIGITS_DEFAULT_Y） */
  bottomDigitsY?: number;
  /** 底部数字字体选项 key（见 STAMP_FONT_OPTIONS，缺省 default） */
  bottomDigitsFont?: string;
}

export interface StampCustomStroke {
  /** 手画防伪线轨迹（SVG path 的 d 属性，viewBox 坐标系） */
  d: string;
  /** 画笔粗细（viewBox 单位） */
  width: number;
}

export const STAMP_KIND_LABEL: Record<StampKind, string> = {
  official: "公章",
  finance: "财务章",
  contract: "合同章",
  acceptance: "验收章",
};

/** 文字字体选项（key 存 spec.textFont，family 用于 SVG 渲染） */
export interface StampFontOption {
  key: string;
  label: string;
  family: string;
}

export const STAMP_FONT_OPTIONS: StampFontOption[] = [
  { key: "default", label: "默认", family: "var(--stamp-text-font, var(--stamp-font))" },
  { key: "song", label: "宋体", family: "SimSun, NSimSun, 'Songti SC', serif" },
  { key: "hei", label: "黑体", family: "SimHei, 'Heiti SC', 'Microsoft YaHei', sans-serif" },
  { key: "kai", label: "楷体", family: "KaiTi, 'Kaiti SC', STKaiti, serif" },
  { key: "fang", label: "仿宋", family: "FangSong, 'STFangsong', 'FangSong SC', serif" },
  { key: "li", label: "隶书", family: "LiSu, 'LiSu SC', serif" },
];

export const getStampFontFamily = (key?: string): string =>
  STAMP_FONT_OPTIONS.find((option) => option.key === key)?.family ?? STAMP_FONT_OPTIONS[0].family;

export const STAMP_KIND_DEFAULT_FOOTER_TEXT: Record<StampKind, string> = {
  official: "123456",
  finance: "123456",
  contract: "123456",
  acceptance: "123456",
};

export const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

/** 补齐底部自定义文字到 3 个槽位 */
export const normalizeBottomTexts = (items?: StampBottomTextItem[]): StampBottomTextItem[] => {
  return Array.from({ length: STAMP_BOTTOM_TEXT_COUNT }, (_, i) => items?.[i] ?? { enabled: false, text: "" });
};

/** 补齐方形章三行文字到 3 个槽位；未设置过 rectLines 时按 companyName 拆行派生（≤8 字一行，>8 字均拆两行，第三行空） */
export const normalizeRectLines = (lines?: RectLineItem[], companyName = ""): RectLineItem[] => {
  if (lines) return Array.from({ length: RECT_LINE_COUNT }, (_, i) => lines[i] ?? { enabled: false, text: "" });
  const chars = Array.from((companyName ?? "").replace(/\s+/g, ""));
  const mid = Math.ceil(chars.length / 2);
  const derived = chars.length > 8 ? [chars.slice(0, mid).join(""), chars.slice(mid).join("")] : [chars.join("")];
  return [
    { enabled: true, text: derived[0] ?? "" },
    { enabled: (derived[1] ?? "") !== "", text: derived[1] ?? "" },
    { enabled: false, text: "" },
  ];
};

export const starPolygonPoints = ({
  cx,
  cy,
  outerR,
  innerR,
  points,
  rotateDeg = -90,
}: {
  cx: number;
  cy: number;
  outerR: number;
  innerR: number;
  points: number;
  rotateDeg?: number;
}) => {
  const total = points * 2;
  const rotate = (rotateDeg * Math.PI) / 180;
  const items: string[] = [];
  for (let i = 0; i < total; i += 1) {
    const r = i % 2 === 0 ? outerR : innerR;
    const angle = rotate + (i * Math.PI) / points;
    const x = cx + Math.cos(angle) * r;
    const y = cy + Math.sin(angle) * r;
    items.push(`${x.toFixed(2)},${y.toFixed(2)}`);
  }
  return items.join(" ");
};

export const buildArcPath = ({
  cx,
  cy,
  r,
  startDeg,
  endDeg,
}: {
  cx: number;
  cy: number;
  r: number;
  startDeg: number;
  endDeg: number;
}) => {
  const start = ((startDeg - 90) * Math.PI) / 180;
  const end = ((endDeg - 90) * Math.PI) / 180;
  const x1 = cx + r * Math.cos(start);
  const y1 = cy + r * Math.sin(start);
  const x2 = cx + r * Math.cos(end);
  const y2 = cy + r * Math.sin(end);
  const largeArc = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
  const sweep = endDeg > startDeg ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r.toFixed(2)} ${r.toFixed(2)} 0 ${largeArc} ${sweep} ${x2.toFixed(2)} ${y2.toFixed(2)}`;
};

export const buildEllipseArcPath = ({
  cx,
  cy,
  rx,
  ry,
  startDeg,
  endDeg,
}: {
  cx: number;
  cy: number;
  rx: number;
  ry: number;
  startDeg: number;
  endDeg: number;
}) => {
  const start = ((startDeg - 90) * Math.PI) / 180;
  const end = ((endDeg - 90) * Math.PI) / 180;
  const x1 = cx + rx * Math.cos(start);
  const y1 = cy + ry * Math.sin(start);
  const x2 = cx + rx * Math.cos(end);
  const y2 = cy + ry * Math.sin(end);
  const largeArc = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
  const sweep = endDeg > startDeg ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${rx.toFixed(2)} ${ry.toFixed(2)} 0 ${largeArc} ${sweep} ${x2.toFixed(2)} ${y2.toFixed(2)}`;
};
