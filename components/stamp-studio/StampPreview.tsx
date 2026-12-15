"use client";

import { forwardRef, memo, useId, useMemo } from "react";
import type { ForwardedRef } from "react";
import {
  buildEllipseArcPath,
  getStampFontFamily,
  normalizeRectLines,
  OVAL_CENTER_DEFAULT_STRETCH,
  OVAL_CENTER_DEFAULT_Y,
  OVAL_FOOTER_DEFAULT_STRETCH,
  OVAL_FOOTER_DEFAULT_TEXT,
  OVAL_FOOTER_DEFAULT_Y,
  RECT_DIGITS_DEFAULT_Y,
  RECT_LINE_DEFAULT_Y,
  starPolygonPoints,
  type OvalTextItem,
  type StampCustomStroke,
  type StampSpec,
} from "./stampSvg";

export interface StampPreviewProps {
  spec: StampSpec;
  size?: number;
  className?: string;
  scratchSeed?: number | null;
  distressSeed?: number;
  distressIntensity?: number;
  wipeSpan?: number;
  wipeAngle?: number;
  wipeSeverity?: number;
  wipeArcWidth?: number;
  /** 手画防伪线（仅圆形章生效，与随机防伪印共用刮痕遮罩） */
  customStrokes?: StampCustomStroke[];
  renderQuality?: "full" | "thumbnail";
}

const pointOnCircle = (cx: number, cy: number, r: number, deg: number) => {
  const rad = (deg * Math.PI) / 180;
  return {
    x: cx + Math.cos(rad) * r,
    y: cy + Math.sin(rad) * r,
  };
};

const buildCircleArcPath = ({
  cx,
  cy,
  r,
  startDeg,
  endDeg,
  largeArc,
  sweep,
}: {
  cx: number;
  cy: number;
  r: number;
  startDeg: number;
  endDeg: number;
  largeArc: 0 | 1;
  sweep: 0 | 1;
}) => {
  const start = pointOnCircle(cx, cy, r, startDeg);
  const end = pointOnCircle(cx, cy, r, endDeg);
  return `M ${start.x.toFixed(2)} ${start.y.toFixed(2)} A ${r.toFixed(2)} ${r.toFixed(2)} 0 ${largeArc} ${sweep} ${end.x.toFixed(2)} ${end.y.toFixed(2)}`;
};

const buildDoubleCubicPath = ({
  start,
  control1,
  control2,
  mid,
  control3,
  control4,
  end,
}: {
  start: { x: number; y: number };
  control1: { x: number; y: number };
  control2: { x: number; y: number };
  mid: { x: number; y: number };
  control3: { x: number; y: number };
  control4: { x: number; y: number };
  end: { x: number; y: number };
}) => {
  return [
    `M ${start.x.toFixed(2)} ${start.y.toFixed(2)}`,
    `C ${control1.x.toFixed(2)} ${control1.y.toFixed(2)}`,
    `${control2.x.toFixed(2)} ${control2.y.toFixed(2)}`,
    `${mid.x.toFixed(2)} ${mid.y.toFixed(2)}`,
    `C ${control3.x.toFixed(2)} ${control3.y.toFixed(2)}`,
    `${control4.x.toFixed(2)} ${control4.y.toFixed(2)}`,
    `${end.x.toFixed(2)} ${end.y.toFixed(2)}`,
  ].join(" ");
};

const normalizeDeg = (deg: number) => ((deg % 360) + 360) % 360;

const hashString = (input: string) => {
  let h = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
};

const mulberry32 = (seed: number) => {
  return () => {
    let t = (seed += 0x6d2b79f5);
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

const buildAngleSeries = ({
  startDeg,
  endDeg,
  count,
  direction,
}: {
  startDeg: number;
  endDeg: number;
  count: number;
  direction: "ccw" | "cw";
}) => {
  if (count <= 0) return [];
  if (count === 1) return [normalizeDeg(startDeg)];

  const start = normalizeDeg(startDeg);
  const end = normalizeDeg(endDeg);
  const deltaCcw = ((end - start + 360) % 360) || 360;
  const delta = direction === "ccw" ? deltaCcw : -((start - end + 360) % 360 || 360);
  const step = delta / (count - 1);

  const angles: number[] = [];
  for (let i = 0; i < count; i += 1) {
    angles.push(normalizeDeg(start + step * i));
  }
  return angles;
};

const getArcSpanDeg = (startDeg: number, endDeg: number, direction: "ccw" | "cw") => {
  const start = normalizeDeg(startDeg);
  const end = normalizeDeg(endDeg);
  const deltaCcw = ((end - start + 360) % 360) || 360;
  if (direction === "ccw") return deltaCcw;
  return ((start - end + 360) % 360) || 360;
};

/**
 * 椭圆弧上均分布局文字（按弧长均分而非参数角均分，贴合真实印章观感）。
 * rot = 让字符“顶部”沿椭圆法线方向的旋转角（默认朝外 = 顶部弧；inward = true 时朝内 = 底部弧）。
 * spacingScale: 字距缩放，以弧中心向两侧收缩/拉伸（1 = 均匀分布）。
 * tiltFactor: 倾斜衰减系数，让两侧字符比几何切线更直立，贴合实体印章观感。
 * tiltMode: "normal" 按椭圆法线；"center" 按“相对弧中心的角度 × tiltFactor”，
 *           倾斜量天然随弧排跨度（字数、字距）增减，外侧字符不会出现过陡的法线角。
 * maxTiltDeg: 仅 center 模式，逐字封顶的最大倾斜角（实体印章两端字符不会无限侧倒）。
 */
const placeEllipseArcChars = ({
  cx,
  cy,
  rx,
  ry,
  startDeg,
  endDeg,
  direction,
  count,
  inward = false,
  spacingScale = 1,
  tiltFactor = 1,
  tiltMode = "normal",
  tiltCenterDeg,
  maxTiltDeg,
}: {
  cx: number;
  cy: number;
  rx: number;
  ry: number;
  startDeg: number;
  endDeg: number;
  direction: "ccw" | "cw";
  count: number;
  inward?: boolean;
  spacingScale?: number;
  tiltFactor?: number;
  tiltMode?: "normal" | "center";
  tiltCenterDeg?: number;
  maxTiltDeg?: number;
}) => {
  const positions: Array<{ x: number; y: number; rot: number }> = [];
  if (count <= 0) return { positions, total: 0 };
  const deltaDeg = direction === "ccw"
    ? ((endDeg - startDeg + 360) % 360) || 360
    : -(((startDeg - endDeg + 360) % 360) || 360);
  const samples = 256;
  const startRad = (startDeg * Math.PI) / 180;
  const stepRad = (deltaDeg * Math.PI) / 180;
  const xs: number[] = [];
  const ys: number[] = [];
  const lens: number[] = [0];
  for (let i = 0; i <= samples; i += 1) {
    const t = startRad + (stepRad * i) / samples;
    const x = cx + rx * Math.cos(t);
    const y = cy + ry * Math.sin(t);
    xs.push(x);
    ys.push(y);
    if (i > 0) {
      lens.push(lens[i - 1] + Math.hypot(x - xs[i - 1], y - ys[i - 1]));
    }
  }
  const total = lens[samples];
  if (total <= 0) return { positions, total: 0 };
  const sign = inward ? -1 : 1;
  for (let idx = 0; idx < count; idx += 1) {
    const baseFrac = count === 1 ? 0.5 : idx / (count - 1);
    const frac = clamp((baseFrac - 0.5) * spacingScale + 0.5, 0, 1);
    const target = total * frac;
    let hi = 0;
    while (hi < samples && lens[hi] < target) hi += 1;
    const i0 = Math.max(0, hi - 1);
    const segLen = lens[hi] - lens[i0];
    const f = segLen > 0 ? (target - lens[i0]) / segLen : 0;
    const x = xs[i0] + (xs[hi] - xs[i0]) * f;
    const y = ys[i0] + (ys[hi] - ys[i0]) * f;
    const t = startRad + (stepRad * (i0 + f)) / samples;
    const paramDeg = (t * 180) / Math.PI;
    let rot: number;
    if (tiltMode === "center" && tiltCenterDeg != null) {
      // 按相对弧中心的角度成比例倾斜（近放射状），两端逐字封顶，避免最外侧字过度侧倒
      const offset = ((paramDeg - tiltCenterDeg + 540) % 360) - 180;
      rot = offset * tiltFactor;
      if (maxTiltDeg != null) rot = clamp(rot, -maxTiltDeg, maxTiltDeg);
    } else {
      rot = ((Math.atan2(sign * rx * Math.cos(t), -sign * ry * Math.sin(t)) * 180) / Math.PI) * tiltFactor;
    }
    positions.push({ x, y, rot });
  }
  return { positions, total };
};

/**
 * 根据内容长度计算椭圆弧排的角跨度：
 * - baseStepDeg × (字符数 - 1) 是 100% 字距下的基准跨度，内容越短跨度越小、两侧倾斜越轻；
 * - spacingScale 只扩展跨度，不改变字号；跨度到达 maxSpanDeg 后为止，避免绕到章体下半部分。
 */
const computeOvalArcSpan = ({
  count,
  baseStepDeg,
  maxSpanDeg,
  spacingScale,
  fontStepDeg,
}: {
  count: number;
  baseStepDeg: number;
  maxSpanDeg: number;
  spacingScale: number;
  /** 字号计算用的基准单字角度：与排布跨度解耦，跨度变大时字号不被撑大 */
  fontStepDeg?: number;
}) => {
  const baseSpanDeg = Math.max(0, count - 1) * baseStepDeg;
  const fontBaseSpanDeg = Math.max(0, count - 1) * (fontStepDeg ?? baseStepDeg);
  return {
    fontSpanDeg: Math.min(maxSpanDeg, fontBaseSpanDeg),
    spanDeg: Math.min(maxSpanDeg, baseSpanDeg * spacingScale),
  };
};

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

const fitTextToWidth = ({
  text,
  baseFontSize,
  minFontSize,
  maxWidth,
  letterSpacing = 0,
  charWidthRatio = 1,
}: {
  text: string;
  baseFontSize: number;
  minFontSize: number;
  maxWidth: number;
  letterSpacing?: number;
  /** 单字符平均字宽占字号比例：中文约 1，数字/大写字母约 0.58-0.62 */
  charWidthRatio?: number;
}) => {
  const count = Array.from(text).length;
  if (count <= 0) return baseFontSize;
  const estimatedWidth = count * baseFontSize * charWidthRatio + Math.max(0, count - 1) * letterSpacing;
  const scale = estimatedWidth > maxWidth ? maxWidth / estimatedWidth : 1;
  return clamp(baseFontSize * scale, minFontSize, baseFontSize);
};

/** 椭圆章中部/下部横排文字：水平居中，字号按可用宽度自适应，支持大小/宽窄/高矮/字距缩放 */
const renderOvalHLine = ({
  key,
  text,
  cx,
  y,
  fill,
  fontFamily,
  fontWeight,
  baseFontSize,
  minFontSize,
  maxWidth,
  charWidthRatio = 1,
  defaultStretch = 100,
  item,
}: {
  key: string;
  text: string;
  cx: number;
  y: number;
  fill: string;
  fontFamily: string;
  fontWeight: number | string;
  baseFontSize: number;
  minFontSize: number;
  maxWidth: number;
  charWidthRatio?: number;
  /** 高矮滑块 100% 对应的纵向拉伸基线（%），用于匹配参考图的瘦高字形 */
  defaultStretch?: number;
  item: OvalTextItem;
}) => {
  const count = Array.from(text).length;
  if (count === 0) return null;
  const sizeScale = clamp(item.size ?? 100, 30, 130) / 100;
  const widthScale = clamp(item.width ?? 100, 50, 160) / 100;
  const heightScale = (clamp(item.stretch ?? 100, 80, 160) / 100) * (defaultStretch / 100);
  const letterSpacing = clamp(item.spacing ?? 0, -10, 10);
  const fitted = fitTextToWidth({ text, baseFontSize, minFontSize, maxWidth, letterSpacing, charWidthRatio });
  const fontSize = clamp(fitted * sizeScale, minFontSize * 0.5, 72);
  return (
    <text
      key={key}
      x={cx + letterSpacing / 2} /* 补偿 letter-spacing 尾随空格，使可见文字真正居中 */
      y={y}
      fill={fill}
      stroke={fill}
      strokeWidth={0.55}
      paintOrder="stroke"
      fontSize={fontSize}
      fontFamily={fontFamily}
      fontWeight={fontWeight}
      letterSpacing={letterSpacing}
      textAnchor="middle"
      dominantBaseline="middle"
      opacity="0.95"
      transform={`translate(${cx} ${y}) scale(${widthScale.toFixed(3)} ${heightScale.toFixed(3)}) translate(${-cx} ${-y})`}
    >
      {text}
    </text>
  );
};

const CIRCLE_LAYOUT = {
  ringOuterR: 88,
  ringStrokeWidth: 5.5,
  rotateDeg: 0,
  topText: {
    startDeg: 140,
    endDeg: 41,
    direction: "ccw" as const,
    radiusRatio: 0.69,
    fontSizeRatio: 0.5,
    fontWeight: 700 as const,
  },
  bottomDigits: {
    startDeg: 120,
    endDeg: 58,
    direction: "cw" as const,
    radiusRatio: 0.91,
    fontSizeRatio: 0.1,
    fontWeight: 600 as const,
  },
  // 底部自定义横排文字（示意图"娱乐专用章"样式）：星徽下方、圆环内侧横排居中
  bottomText: {
    cy: 155.5,
    baseFontSize: 18,
    minFontSize: 10.5,
    maxWidth: 100,
    letterSpacing: 4,
    fontWeight: 700 as const,
  },
  star: {
    cyOffsetRatio: 0,
    outerRRatio: 0.36,
    innerRRatio: 0.15,
    strokeWidth: 0,
  },
} as const;

const SQUARE_LAYOUT = {
  width: 260,
  height: 200,
  outerFrame: { x: 12, y: 10, width: 236, height: 180, strokeWidth: 6.5 },
  innerFrame: { x: 20, y: 18, width: 220, height: 164, strokeWidth: 1.8 },
  companyLine1Y: 62,
  companyLine2Y: 101,
  companyFontSize: 38,
  companyLetterSpacing: 2.1,
  companyTextWidth: 202,
  subtitleY: 139,
  subtitleFontSize: 35,
  subtitleLetterSpacing: 4.8,
  subtitleTextWidth: 184,
  digitsY: 171,
  digitsInsetX: 36,
  digitsFontSize: 11.5,
} as const;

/** 直角方形章（200×200 视窗）：粗外框 + 细内框双框 + 三行横排文字（公司名拆行 + 底部数字） */
const RECT_LAYOUT = {
  frame: {
    outer: { x: 8, y: 10, width: 184, height: 180, strokeWidth: 6.1 },
    // 内框只存线宽：位置按描边补偿方向在渲染时逐向解算，保证四边间隙相等
    inner: { strokeWidth: 2.2 },
  },
  /** 基准渲染缩放：整体形状滑块（50-130%）的 100% 对应值，给等比放大留足画布余量 */
  baseScale: 0.8,
  /** 内框内可用文字宽度 */
  textMaxWidth: 152,
  digitsBaseFontSize: 16,
} as const;

/** 椭圆章公司名称文字外缘到外框内侧的目标缝隙（viewBox 单位），字号变化时排布半径自适应内缩 */
const OVAL_TOP_TEXT_RING_GAP = 3.2;

/** 椭圆章布局（260×200 viewBox，中心 130,100）：单椭圆环 + 五角星 + 顶部弧排公司名 + 底部弧排编号，参照圆形章观感 */
const OVAL_LAYOUT = {
  ringRx: 112,
  ringRy: 84,
  ringStrokeWidth: 7.4,
  topText: {
    /** 弧排中心角（270° = 椭圆正上方） */
    centerDeg: 270,
    /** 100% 字距下每个字符占用的角度（参考实体印章：13 字公司名约 192° 弧，两端落到八点/四点方向） */
    baseStepDeg: 16,
    /** 字号自适应用的基准单字角度（与排布跨度解耦，避免跨度加大时字被撑大） */
    fontStepDeg: 14.3,
    /** 弧排最大跨度：避免字距过大时绕到章体下半部分 */
    maxSpanDeg: 220,
    direction: "ccw" as const,
    rxRatio: 0.85,
    ryRatio: 0.76,
    fontSizeRatio: 0.42, // 字号上限相对环水平半径 rx 的比例
    fontWeight: 700 as const,
    /** 与圆形章一致：每个字始终沿径向排列（旋转角 = 相对弧心角，顶部指向印章中心外侧） */
    tiltScale: 1,
  },
  bottomDigits: {
    /** 弧排中心角（90° = 椭圆正下方） */
    centerDeg: 90,
    /** 100% 字距下每个数字占用的角度 */
    baseStepDeg: 7,
    maxSpanDeg: 120,
    direction: "cw" as const,
    rxRatio: 0.87,
    ryRatio: 0.775,
    fontSizeRatio: 0.13,
    fontWeight: 600 as const,
    tiltFactor: 0.7,
  },
} as const;

const SQUARE_KIND_SUBTITLE: Record<StampSpec["kind"], string> = {
  official: "公章",
  finance: "财务专用章",
  contract: "合同专用章",
  acceptance: "验收专用章",
};

const splitSquareCompanyName = (value: string) => {
  const normalized = value.trim();
  const corporateSuffixes = [
    "科技有限公司",
    "发展有限公司",
    "实业有限公司",
    "贸易有限公司",
    "电子有限公司",
    "信息有限公司",
    "技术有限公司",
    "管理有限公司",
    "服务有限公司",
    "工程有限公司",
    "咨询有限公司",
    "传媒有限公司",
    "文化有限公司",
    "集团有限公司",
    "有限责任公司",
    "股份有限公司",
    "有限公司",
  ];
  const matchedSuffix = corporateSuffixes.find(
    (suffix) => normalized.endsWith(suffix) && normalized.length > suffix.length,
  );
  if (matchedSuffix) {
    const prefix = normalized.slice(0, normalized.length - matchedSuffix.length);
    const prefixCount = Array.from(prefix).length;
    const suffixCount = Array.from(matchedSuffix).length;
    if (prefixCount >= 3 && prefixCount <= 6 && suffixCount >= 4 && suffixCount <= 6) {
      return [prefix, matchedSuffix];
    }
  }
  const chars = Array.from(normalized);
  if (chars.length <= 1) return [normalized, ""];
  const splitIndex = Math.max(1, Math.floor(chars.length / 2));
  return [chars.slice(0, splitIndex).join(""), chars.slice(splitIndex).join("")];
};

const StampPreview = (props: StampPreviewProps, ref: ForwardedRef<SVGSVGElement>) => {
  const {
    spec,
    size = 320,
    className,
    scratchSeed = 0,
    distressSeed = 0,
    distressIntensity = 75,
    wipeSpan = 120,
    wipeAngle = 180,
    wipeSeverity = 50,
    wipeArcWidth = 60,
    customStrokes,
    renderQuality = "full",
  } = props;
  const uid = useId().replace(/:/g, "_");
  const isThumbnailQuality = renderQuality === "thumbnail";

  const cfg = useMemo(() => {
    if (spec.shape === "square") {
      return {
        viewBox: `0 0 ${SQUARE_LAYOUT.width} ${SQUARE_LAYOUT.height}`,
        width: SQUARE_LAYOUT.width,
        height: SQUARE_LAYOUT.height,
        cx: SQUARE_LAYOUT.width / 2,
        cy: SQUARE_LAYOUT.height / 2,
      };
    }
    if (spec.shape === "oval") {
      return {
        viewBox: "0 0 260 200",
        width: 260,
        height: 200,
        cx: 130,
        cy: 100,
      };
    }
    if (spec.shape === "legal") {
      return {
        viewBox: "0 0 200 200",
        width: 200,
        height: 200,
        cx: 100,
        cy: 100,
      };
    }
    return {
      viewBox: "0 0 200 200",
      width: 200,
      height: 200,
      cx: 100,
      cy: 100,
    };
  }, [spec.shape]);

  const stampInkColor = "var(--stamp-ink)";
  const stampFontFamily = getStampFontFamily(spec.textFont);

  // 公司名称（顶部/环绕文字）自定义缩放：字号、字距、高矮
  const topTextSizeScale = clamp(spec.topTextSize ?? 100, 30, 130) / 100;
  const topTextSpacingScale = clamp(spec.topTextSpacing ?? 100, 60, 160) / 100;
  // 椭圆章弧排字距允许更大范围：跨度由字符数与字距共同决定，不再用固定上限把字符挤在弧端
  const ovalTopSpacingScale = clamp(spec.topTextSpacing ?? 100, 20, 300) / 100;
  const topTextWidthScale = clamp(spec.topTextWidth ?? 100, 50, 160) / 100;
  const topTextHeightScale = clamp(spec.topTextStretch ?? 100, 80, 160) / 100;

  // Outer ring edge wipe: a band segment that extends inward from the outer ring.
  // wipeSpan = inward depth (linear, from outer ring toward center)
  // wipeArcWidth = angular width of the band
  // wipeAngle = center angle position of the band
  const outerRingWipe = useMemo(() => {
    if (spec.shape !== "circle" || !spec.distressed) return null;
    const centerAngle = wipeAngle;
    const arcHalfDeg = wipeArcWidth / 2;
    const startAngle = centerAngle - arcHalfDeg;
    const endAngle = centerAngle + arcHalfDeg;

    const outerR = CIRCLE_LAYOUT.ringOuterR + CIRCLE_LAYOUT.ringStrokeWidth + 2;
    // wipeSpan controls how far inward the wipe extends (linear depth)
    const wipeDepth = clamp(wipeSpan, 0, outerR - 10); // max inward = near center
    const wipeInnerR = outerR - wipeDepth;

    const p1 = pointOnCircle(cfg.cx, cfg.cy, wipeInnerR, startAngle);
    const p2 = pointOnCircle(cfg.cx, cfg.cy, outerR, startAngle);
    const p3 = pointOnCircle(cfg.cx, cfg.cy, outerR, endAngle);
    const p4 = pointOnCircle(cfg.cx, cfg.cy, wipeInnerR, endAngle);

    const largeArc = wipeArcWidth > 180 ? 1 : 0;
    const d = [
      `M ${p1.x.toFixed(2)} ${p1.y.toFixed(2)}`,
      `A ${wipeInnerR.toFixed(2)} ${wipeInnerR.toFixed(2)} 0 ${largeArc} 1 ${p4.x.toFixed(2)} ${p4.y.toFixed(2)}`,
      `L ${p3.x.toFixed(2)} ${p3.y.toFixed(2)}`,
      `A ${outerR.toFixed(2)} ${outerR.toFixed(2)} 0 ${largeArc} 0 ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`,
      "Z",
    ].join(" ");

    // wipeSeverity: 0% = no effect, 100% = completely gone
    const severity = clamp(wipeSeverity, 0, 100) / 100;
    const baseGrayV = Math.round(clamp(distressIntensity, 0, 100) * 2.55);
    const fillV = Math.round(baseGrayV * (1 - severity));
    const fillColor = `rgb(${fillV},${fillV},${fillV})`;

    // Single layer: expanded band + blur
    // Large pad ensures blur doesn't dilute the center (stays dark)
    // while edges get naturally soft transitions
    const softPad = 8;
    const softInnerR = wipeInnerR - softPad;
    const softOuterR = outerR + softPad;
    const sp1 = pointOnCircle(cfg.cx, cfg.cy, softInnerR, startAngle);
    const sp2 = pointOnCircle(cfg.cx, cfg.cy, softOuterR, startAngle);
    const sp3 = pointOnCircle(cfg.cx, cfg.cy, softOuterR, endAngle);
    const sp4 = pointOnCircle(cfg.cx, cfg.cy, softInnerR, endAngle);
    const softD = [
      `M ${sp1.x.toFixed(2)} ${sp1.y.toFixed(2)}`,
      `A ${softInnerR.toFixed(2)} ${softInnerR.toFixed(2)} 0 ${largeArc} 1 ${sp4.x.toFixed(2)} ${sp4.y.toFixed(2)}`,
      `L ${sp3.x.toFixed(2)} ${sp3.y.toFixed(2)}`,
      `A ${softOuterR.toFixed(2)} ${softOuterR.toFixed(2)} 0 ${largeArc} 0 ${sp2.x.toFixed(2)} ${sp2.y.toFixed(2)}`,
      "Z",
    ].join(" ");

    return (
      <>
        <filter id={`stamp_wipe_blur_${uid}`} x="-50%" y="-50%" width="300%" height="300%">
          <feGaussianBlur in="SourceGraphic" stdDeviation={3.5} />
        </filter>
        <path d={softD} fill={fillColor} filter={`url(#stamp_wipe_blur_${uid})`} />
      </>
    );
  }, [cfg.cx, cfg.cy, cfg.width, distressIntensity, wipeSpan, wipeAngle, wipeSeverity, wipeArcWidth, spec.distressed, spec.shape]);

  const distressGray = useMemo(() => {
    const v = Math.round(clamp(distressIntensity, 0, 100) * 2.55);
    const hex = v.toString(16).padStart(2, "0");
    return `#${hex}${hex}${hex}ff`;
  }, [distressIntensity]);

  const topText = useMemo(() => {
    const normalized = spec.companyName.trim();
    if (!normalized) return "北京某某科技应用有限公司";
    return normalized;
  }, [spec.companyName]);

  const topArcPath = useMemo(() => {
    if (spec.shape === "oval") {
      return buildEllipseArcPath({
        cx: cfg.cx,
        cy: cfg.cy,
        rx: 101,
        ry: 73,
        startDeg: 212,
        endDeg: 328,
      });
    }
    return buildCircleArcPath({
      cx: cfg.cx,
      cy: cfg.cy,
      r: 73.5,
      startDeg: 156,
      endDeg: 24,
      largeArc: 1,
      sweep: 1,
    });
  }, [cfg.cx, cfg.cy, spec.shape]);

  const bottomArcPath = useMemo(() => {
    if (spec.shape === "oval") {
      // 底部编号弧带（同时作为手画防伪遮罩里的底部保护区）：跨度跟随编号长度与字距
      const digitCount = (spec.stampNumber || "").replace(/\D+/g, "").length;
      const spacingScale = clamp(1 + (spec.bottomDigitsSpacing ?? 0) / 10, 0.1, 4);
      const { spanDeg } = computeOvalArcSpan({
        count: Math.max(1, digitCount),
        baseStepDeg: OVAL_LAYOUT.bottomDigits.baseStepDeg,
        maxSpanDeg: OVAL_LAYOUT.bottomDigits.maxSpanDeg,
        spacingScale,
      });
      const bandSpan = digitCount > 1 ? spanDeg : 20;
      return buildEllipseArcPath({
        cx: cfg.cx,
        cy: cfg.cy,
        rx: OVAL_LAYOUT.ringRx * OVAL_LAYOUT.bottomDigits.rxRatio,
        ry: OVAL_LAYOUT.ringRy * OVAL_LAYOUT.bottomDigits.ryRatio,
        startDeg: OVAL_LAYOUT.bottomDigits.centerDeg + bandSpan / 2 + 90,
        endDeg: OVAL_LAYOUT.bottomDigits.centerDeg - bandSpan / 2 + 90,
      });
    }
    return buildCircleArcPath({
      cx: cfg.cx,
      cy: cfg.cy,
      r: 67.5,
      startDeg: 132,
      endDeg: 48,
      largeArc: 0,
      sweep: 0,
    });
  }, [cfg.cx, cfg.cy, spec.shape, spec.stampNumber, spec.bottomDigitsSpacing]);

  const shapeOutline = useMemo(() => {
    const stroke = stampInkColor;

    if (spec.shape === "square") {
      return (
        <>
          <rect
            x={SQUARE_LAYOUT.outerFrame.x}
            y={SQUARE_LAYOUT.outerFrame.y}
            width={SQUARE_LAYOUT.outerFrame.width}
            height={SQUARE_LAYOUT.outerFrame.height}
            stroke={stroke}
            strokeWidth={SQUARE_LAYOUT.outerFrame.strokeWidth}
            fill="none"
          />
          <rect
            x={SQUARE_LAYOUT.innerFrame.x}
            y={SQUARE_LAYOUT.innerFrame.y}
            width={SQUARE_LAYOUT.innerFrame.width}
            height={SQUARE_LAYOUT.innerFrame.height}
            stroke={stroke}
            strokeWidth={SQUARE_LAYOUT.innerFrame.strokeWidth}
            fill="none"
            opacity="0.92"
          />
        </>
      );
    }

    if (spec.shape === "oval") {
      return (
        <ellipse
          cx={cfg.cx}
          cy={cfg.cy}
          rx={OVAL_LAYOUT.ringRx}
          ry={OVAL_LAYOUT.ringRy}
          stroke={stroke}
          strokeWidth={OVAL_LAYOUT.ringStrokeWidth}
          fill="none"
        />
      );
    }

    if (spec.shape === "rect") {
      // 高度比例按 Y 向 transform 缩放，描边会被非等比变形：
      // 横线保持原粗细（缩放后最终粗细 = 原值 × sy），竖线预乘 sy 补偿，
      // 使四边最终粗细一致，且随高矮比例等比变化（100% 与原样一致）
      // 方形端帽会向外延伸半个线宽：横/竖线端点回缩，使端帽外缘
      // 恰好落在对方线的外侧面上，任意比例下四边端头对齐
      const sy = RECT_LAYOUT.baseScale * ((spec.overallHeight ?? 100) / 100);
      const { outer, inner } = RECT_LAYOUT.frame;
      const oHalf = outer.strokeWidth / 2;
      const iHalf = inner.strokeWidth / 2;
      const gap = 2; // 两框白色间隙（最终渲染空间，上下/左右一致，任意高矮比例不变）
      const oShrink = oHalf * (1 - sy);
      const iShrink = iHalf * (1 - sy);
      const ox1 = outer.x;
      const ox2 = outer.x + outer.width;
      const oy1 = outer.y;
      const oy2 = outer.y + outer.height;
      // X 向（不随 sy 缩放）：竖线线宽已预乘 sy，偏移 = 线宽×sy + 间隙
      const ix1 = ox1 + oHalf * sy + gap + iHalf * sy;
      const ix2 = ox2 - oHalf * sy - gap - iHalf * sy;
      // Y 向（缩放 sy）：横线保持原线宽，group 空间间隙 = 间隙/sy
      const iy1 = oy1 + oHalf + gap / sy + iHalf;
      const iy2 = oy2 - oHalf - gap / sy - iHalf;
      return (
        <>
          <path
            d={`M ${(ox1 + oShrink).toFixed(2)} ${oy1} H ${(ox2 - oShrink).toFixed(2)} M ${(ox1 + oShrink).toFixed(2)} ${oy2} H ${(ox2 - oShrink).toFixed(2)}`}
            stroke={stroke}
            strokeWidth={outer.strokeWidth}
            strokeLinecap="square"
            fill="none"
          />
          <path
            d={`M ${ox1} ${(oy1 - oShrink).toFixed(2)} V ${(oy2 + oShrink).toFixed(2)} M ${ox2} ${(oy1 - oShrink).toFixed(2)} V ${(oy2 + oShrink).toFixed(2)}`}
            stroke={stroke}
            strokeWidth={(outer.strokeWidth * sy).toFixed(3)}
            strokeLinecap="square"
            fill="none"
          />
          <path
            d={`M ${(ix1 + iShrink).toFixed(2)} ${iy1} H ${(ix2 - iShrink).toFixed(2)} M ${(ix1 + iShrink).toFixed(2)} ${iy2} H ${(ix2 - iShrink).toFixed(2)}`}
            stroke={stroke}
            strokeWidth={inner.strokeWidth}
            strokeLinecap="square"
            fill="none"
            opacity={0.92}
          />
          <path
            d={`M ${ix1} ${(iy1 - iShrink).toFixed(2)} V ${(iy2 + iShrink).toFixed(2)} M ${ix2} ${(iy1 - iShrink).toFixed(2)} V ${(iy2 + iShrink).toFixed(2)}`}
            stroke={stroke}
            strokeWidth={(inner.strokeWidth * sy).toFixed(3)}
            strokeLinecap="square"
            fill="none"
            opacity={0.92}
          />
        </>
      );
    }

    if (spec.shape === "legal") {
      // 法人章：固定正方形（200×200 viewBox），仅外侧粗外框
      const outer = { x: 10, y: 10, size: 180, strokeWidth: 6.1 };
      return (
        <rect
          x={outer.x}
          y={outer.y}
          width={outer.size}
          height={outer.size}
          stroke={stroke}
          strokeWidth={outer.strokeWidth}
          fill="none"
        />
      );
    }

    return (
      <circle
        cx={cfg.cx}
        cy={cfg.cy}
        r={CIRCLE_LAYOUT.ringOuterR}
        stroke={stroke}
        strokeWidth={CIRCLE_LAYOUT.ringStrokeWidth}
        fill="none"
      />
    );
  }, [cfg.cx, cfg.cy, spec.shape, spec.overallHeight, stampInkColor]);

  const centerMark = useMemo(() => {
    if (spec.centerMark === "none" || spec.shape === "square" || spec.shape === "rect" || spec.shape === "legal") return null;
    const stroke = stampInkColor;
    const fill = stampInkColor;
    if (spec.shape === "oval") {
      return (
        <polygon
          points={starPolygonPoints({ cx: cfg.cx, cy: cfg.cy - 2, outerR: 19.5, innerR: 8.1, points: 5 })}
          fill={fill}
          stroke={stroke}
          strokeWidth="0.35"
        />
      );
    }
    const circleStar = CIRCLE_LAYOUT.star;
    return (
      <polygon
        points={starPolygonPoints({
          cx: cfg.cx,
          cy: cfg.cy + CIRCLE_LAYOUT.ringOuterR * circleStar.cyOffsetRatio,
          outerR: CIRCLE_LAYOUT.ringOuterR * circleStar.outerRRatio,
          innerR: CIRCLE_LAYOUT.ringOuterR * circleStar.innerRRatio,
          points: 5,
        })}
        fill={fill}
        stroke={stroke}
        strokeWidth={circleStar.strokeWidth}
      />
    );
  }, [cfg.cx, cfg.cy, spec.centerMark, spec.shape, stampInkColor]);

  // 椭圆章·中部横排文字（公司税号）：水平居中于椭圆中部，内容取 spec.taxNumber
  const ovalCenterText = useMemo(() => {
    if (spec.shape !== "oval") return null;
    const item = spec.ovalCenter ?? {};
    if (item.enabled === false) return null;
    const text = (spec.taxNumber || "").replace(/\s+/g, "");
    if (!text) return null;
    const y = item.y ?? OVAL_CENTER_DEFAULT_Y;
    return renderOvalHLine({
      key: "oval_center",
      text,
      cx: cfg.cx,
      y,
      fill: stampInkColor,
      fontFamily: stampFontFamily,
      fontWeight: 700,
      baseFontSize: 26,
      minFontSize: 7,
      maxWidth: 166,
      charWidthRatio: 0.58,
      defaultStretch: OVAL_CENTER_DEFAULT_STRETCH,
      item,
    });
  }, [cfg.cx, spec.shape, spec.taxNumber, spec.ovalCenter, stampInkColor, stampFontFamily]);

  // 椭圆章·下部横排文字（发票专用章）：水平居中于椭圆下部，内容默认“发票专用章”
  const ovalFooterText = useMemo(() => {
    if (spec.shape !== "oval") return null;
    const item = spec.ovalFooter ?? {};
    if (item.enabled === false) return null;
    const text = (item.text ?? OVAL_FOOTER_DEFAULT_TEXT).replace(/\s+/g, "");
    if (!text) return null;
    const y = item.y ?? OVAL_FOOTER_DEFAULT_Y;
    return renderOvalHLine({
      key: "oval_footer",
      text,
      cx: cfg.cx,
      y,
      fill: stampInkColor,
      fontFamily: stampFontFamily,
      fontWeight: 700,
      baseFontSize: 25,
      minFontSize: 10,
      maxWidth: 170,
      defaultStretch: OVAL_FOOTER_DEFAULT_STRETCH,
      item,
    });
  }, [cfg.cx, spec.shape, spec.ovalFooter, stampInkColor, stampFontFamily]);

  const squareCompanyLines = useMemo(() => {
    if (spec.shape !== "square") return null;
    const [line1, line2] = splitSquareCompanyName(topText);
    return { line1, line2 };
  }, [spec.shape, topText]);

  const squareSubtitle = useMemo(() => {
    if (spec.shape !== "square") return "";
    return SQUARE_KIND_SUBTITLE[spec.kind];
  }, [spec.kind, spec.shape]);

  const squareTextLayout = useMemo(() => {
    if (spec.shape !== "square") return null;
    const maxCompanyWidth = SQUARE_LAYOUT.innerFrame.width - 26;
    const applySize = (value: number) => clamp(value * topTextSizeScale, 8, 72);
    return {
      line1FontSize: applySize(fitTextToWidth({
        text: squareCompanyLines?.line1 || "",
        baseFontSize: SQUARE_LAYOUT.companyFontSize,
        minFontSize: 27,
        maxWidth: maxCompanyWidth,
        letterSpacing: SQUARE_LAYOUT.companyLetterSpacing,
      })),
      line2FontSize: applySize(fitTextToWidth({
        text: squareCompanyLines?.line2 || "",
        baseFontSize: SQUARE_LAYOUT.companyFontSize,
        minFontSize: 27,
        maxWidth: maxCompanyWidth,
        letterSpacing: SQUARE_LAYOUT.companyLetterSpacing,
      })),
      subtitleFontSize: applySize(fitTextToWidth({
        text: squareSubtitle,
        baseFontSize: SQUARE_LAYOUT.subtitleFontSize,
        minFontSize: 28,
        maxWidth: SQUARE_LAYOUT.innerFrame.width - 56,
        letterSpacing: SQUARE_LAYOUT.subtitleLetterSpacing,
      })),
    };
  }, [spec.shape, squareCompanyLines, squareSubtitle, topTextSizeScale]);

  const squareDigits = useMemo(() => {
    if (spec.shape !== "square") return null;
    const digits = Array.from((spec.stampNumber || "").replace(/\D+/g, ""));
    if (digits.length === 0) return null;
    const startX = SQUARE_LAYOUT.digitsInsetX;
    const endX = SQUARE_LAYOUT.width - SQUARE_LAYOUT.digitsInsetX;
    const step = digits.length === 1 ? 0 : (endX - startX) / (digits.length - 1);
    return digits.map((digit, idx) => (
      <text
        key={`square_digit_${idx}`}
        x={startX + step * idx}
        y={SQUARE_LAYOUT.digitsY}
        fill={stampInkColor}
        fontSize={SQUARE_LAYOUT.digitsFontSize}
        fontFamily="var(--stamp-digit-font, var(--stamp-font))"
        fontWeight="600"
        textAnchor="middle"
        dominantBaseline="middle"
      >
        {digit}
      </text>
    ));
  }, [spec.shape, spec.stampNumber, stampInkColor]);

  const topChars = useMemo(() => {
    if (spec.shape === "oval") {
      // 椭圆章：公司名沿顶部椭圆弧按弧长均分（参照圆形逐字符模式）。
      // 字号只跟“基准跨度”有关；排布半径随字号自适应内缩，文字外缘到外框的缝隙恒定；
      // 倾斜角 = 相对弧心角 × 自适应系数（随字数/字距决定跨度，两端不超过 maxEndTiltDeg）。
      const ovalChars = Array.from(topText);
      const ovalCount = ovalChars.length;
      if (ovalCount === 0) return null;
      const ovalLayout = OVAL_LAYOUT.topText;
      const ovalBaseRtx = OVAL_LAYOUT.ringRx * ovalLayout.rxRatio;
      const ovalBaseRty = OVAL_LAYOUT.ringRy * ovalLayout.ryRatio;
      const ovalBaseFontSize = OVAL_LAYOUT.ringRx * ovalLayout.fontSizeRatio;
      const { spanDeg: ovalSpanDeg, fontSpanDeg: ovalFontSpanDeg } = computeOvalArcSpan({
        count: ovalCount,
        baseStepDeg: ovalLayout.baseStepDeg,
        maxSpanDeg: ovalLayout.maxSpanDeg,
        spacingScale: ovalTopSpacingScale,
        fontStepDeg: ovalLayout.fontStepDeg,
      });
      // 字号只跟“基准跨度”有关，字距滑块只改变字符分布，不再把字撑大
      const ovalFontPlacement = ovalCount === 1
        ? { positions: [] as Array<{ x: number; y: number; rot: number }>, total: 0 }
        : placeEllipseArcChars({
            cx: cfg.cx,
            cy: cfg.cy,
            rx: ovalBaseRtx,
            ry: ovalBaseRty,
            startDeg: ovalLayout.centerDeg - ovalFontSpanDeg / 2,
            endDeg: ovalLayout.centerDeg + ovalFontSpanDeg / 2,
            direction: ovalLayout.direction,
            count: ovalCount,
          });
      const ovalFitted = ovalFontPlacement.total > 0 ? ovalFontPlacement.total / (ovalCount * 0.9) : ovalBaseFontSize;
      const ovalFontSize = clamp(
        Math.min(ovalFitted, ovalBaseFontSize) * topTextSizeScale,
        8,
        72,
      );
      // 智能缝隙：按字符“旋转外接圆半径”内缩排布半径，字号/宽窄/高矮/字距/字数怎么调，
      // 文字外缘到椭圆外框内侧都保留固定缝隙，不会贴边或重叠。
      const innerRx = OVAL_LAYOUT.ringRx - OVAL_LAYOUT.ringStrokeWidth / 2;
      const innerRy = OVAL_LAYOUT.ringRy - OVAL_LAYOUT.ringStrokeWidth / 2;
      const minRtx = 40;
      const minRty = 24;
      const charRadiusRatio = Math.hypot(0.92 * topTextWidthScale, 1.18 * topTextHeightScale);
      const maxCharRadius = Math.min(innerRx - OVAL_TOP_TEXT_RING_GAP - minRtx, innerRy - OVAL_TOP_TEXT_RING_GAP - minRty);
      const maxFontByGap = (2 * maxCharRadius) / charRadiusRatio;
      const safeFontSize = Math.min(ovalFontSize, maxFontByGap);
      const charRadius = (safeFontSize * charRadiusRatio) / 2;
      const ovalRtx = Math.max(innerRx - OVAL_TOP_TEXT_RING_GAP - charRadius, minRtx);
      const ovalRty = Math.max(innerRy - OVAL_TOP_TEXT_RING_GAP - charRadius, minRty);
      const ovalPlacement = ovalCount === 1
        ? {
            positions: [{
              x: cfg.cx + ovalRtx * Math.cos((ovalLayout.centerDeg * Math.PI) / 180),
              y: cfg.cy + ovalRty * Math.sin((ovalLayout.centerDeg * Math.PI) / 180),
              rot: 0,
            }],
            total: 0,
          }
        : placeEllipseArcChars({
            cx: cfg.cx,
            cy: cfg.cy,
            rx: ovalRtx,
            ry: ovalRty,
            startDeg: ovalLayout.centerDeg - ovalSpanDeg / 2,
            endDeg: ovalLayout.centerDeg + ovalSpanDeg / 2,
            direction: ovalLayout.direction,
            count: ovalCount,
            tiltFactor: ovalLayout.tiltScale,
            tiltMode: "center",
            tiltCenterDeg: ovalLayout.centerDeg,
          });
      return ovalChars.map((ch, idx) => {
        const p = ovalPlacement.positions[idx];
        if (!p) return null;
        return (
          <text
            key={`oval_top_${idx}_${ch}`}
            x={p.x}
            y={p.y}
            fill={stampInkColor}
            stroke={stampInkColor}
            strokeWidth={0.9}
            paintOrder="stroke"
            fontSize={safeFontSize}
            fontFamily={stampFontFamily}
            fontWeight={ovalLayout.fontWeight}
            textAnchor="middle"
            dominantBaseline="middle"
            transform={`rotate(${p.rot.toFixed(2)} ${p.x.toFixed(2)} ${p.y.toFixed(2)}) translate(${p.x.toFixed(2)}, ${p.y.toFixed(2)}) scale(${(0.92 * topTextWidthScale).toFixed(3)}, ${(1.18 * topTextHeightScale).toFixed(3)}) translate(${-p.x.toFixed(2)}, ${-p.y.toFixed(2)})`}
          >
            {ch}
          </text>
        );
      });
    }
    if (spec.shape !== "circle") return null;
    const chars = Array.from(topText);
    const count = chars.length;
    if (count === 0) return null;

    const layout = CIRCLE_LAYOUT.topText;
    const baseR = CIRCLE_LAYOUT.ringOuterR;
    const r = baseR * layout.radiusRatio;
    const baseFontSize = baseR * layout.fontSizeRatio;
    const spanDeg = getArcSpanDeg(layout.startDeg, layout.endDeg, layout.direction);
    const arcLen = r * ((spanDeg * Math.PI) / 180);
    const fittedFontSize = arcLen / (count * 1.06);
    // 字号：在原有自适应结果上乘用户缩放，保证 100% 时与默认渲染完全一致
    const fontSize = clamp(
      clamp(fittedFontSize, baseFontSize * 0.68, baseFontSize) * topTextSizeScale,
      6,
      72,
    );
    // 字距：围绕圆弧中心角度缩放字符间的角度步长（100% 时等同原先均布）
    const directionSign = layout.direction === "ccw" ? 1 : -1;
    const centerDeg = normalizeDeg(layout.startDeg + (directionSign * spanDeg) / 2);
    const baseStep = count > 1 ? (directionSign * spanDeg) / (count - 1) : 0;
    const step = baseStep * topTextSpacingScale;

    return chars.map((ch, idx) => {
      const ang = normalizeDeg(centerDeg + (idx - (count - 1) / 2) * step);
      const p = pointOnCircle(cfg.cx, cfg.cy, r, ang);
      const rot = ang + 90;
      return (
        <text
          key={`${idx}_${ch}`}
          x={p.x}
          y={p.y}
          fill={stampInkColor}
          fontSize={fontSize}
          fontFamily={stampFontFamily}
          fontWeight={layout.fontWeight}
          textAnchor="middle"
          dominantBaseline="middle"
          transform={`rotate(${rot.toFixed(2)} ${p.x.toFixed(2)} ${p.y.toFixed(2)}) translate(${p.x.toFixed(2)}, ${p.y.toFixed(2)}) scale(${(0.85 * topTextWidthScale).toFixed(3)}, ${(1.18 * topTextHeightScale).toFixed(3)}) translate(${-p.x.toFixed(2)}, ${-p.y.toFixed(2)})`}
        >
          {ch}
        </text>
      );
    });
  }, [cfg.cx, cfg.cy, spec.shape, stampInkColor, stampFontFamily, topText, topTextSizeScale, topTextSpacingScale, ovalTopSpacingScale, topTextWidthScale, topTextHeightScale]);

  // 方形章 / 法人章：公司名横排。超过 8 字时均拆两行（与底部数字合计三行文字），字号按行宽自适应
  const rectCompanyLines = useMemo(() => {
    if (spec.shape !== "rect" && spec.shape !== "legal") return null;
    // 三行独立文字：逐行启用、参数逐行独立（大小/字距/宽窄/高矮/高度位置互不影响）
    const lines = normalizeRectLines(spec.rectLines, spec.companyName);
    // 法人章（正方形）比方形章（长方形）可用宽度略小，这里统一使用方形的 textMaxWidth 逻辑
    const textMaxWidth = spec.shape === "legal" ? 150 : RECT_LAYOUT.textMaxWidth;

    return lines.map((item, idx) => {
      const text = (item.text ?? "").replace(/\s+/g, "");
      if (!item.enabled || !text) return null;
      const count = Array.from(text).length;
      const fittedFontSize = textMaxWidth / (count * 1.04);
      const sizeScale = clamp(item.size ?? 100, 30, 500) / 100;
      const fontSize = clamp(fittedFontSize, 12, 36) * sizeScale;
      const widthScale = (item.width ?? 100) / 100;
      const heightScale = (item.stretch ?? 100) / 100;
      const spacingEm = (item.spacing ?? 100) / 100 - 1;
      const spacingPx = fontSize * spacingEm;
      // 法人章的三行 Y 位置需要重新计算（200×200 视窗）
      const legalLineY = [62, 100, 138];
      const y = item.y ?? (spec.shape === "legal" ? legalLineY[idx] : RECT_LINE_DEFAULT_Y[idx]);
      const xOffset = item.xOffset ?? 0;
      return (
        <text
          key={`rect_line_${idx}`}
          x={cfg.cx + xOffset + spacingPx / 2} // 补偿 letter-spacing 尾随空格 + 用户水平偏移
          y={y}
          fill={stampInkColor}
          fontSize={fontSize}
          fontFamily={getStampFontFamily(item.font)}
          fontWeight="700"
          letterSpacing={spacingPx.toFixed(2)}
          textAnchor="middle"
          dominantBaseline="middle"
          transform={`translate(${cfg.cx + xOffset} ${y}) scale(${widthScale.toFixed(3)} ${heightScale.toFixed(3)}) translate(${-cfg.cx - xOffset} ${-y})`}
        >
          {text}
        </text>
      );
    });
  }, [cfg.cx, spec.shape, spec.rectLines, stampInkColor]);

  const bottomDigits = useMemo(() => {
    if (spec.shape !== "circle" && spec.shape !== "rect" && spec.shape !== "oval" && spec.shape !== "legal") return null;
    const digits = (spec.stampNumber || "").replace(/\D+/g, "");
    const chars = Array.from(digits);
    const count = chars.length;
    if (count === 0) return null;

    if (spec.shape === "oval") {
      // 椭圆章：底部编号沿下椭圆弧按弧长均分（静态布局，参照圆形弧排编号）
      const ovalLayout = OVAL_LAYOUT.bottomDigits;
      const ovalRtx = OVAL_LAYOUT.ringRx * ovalLayout.rxRatio;
      const ovalRty = OVAL_LAYOUT.ringRy * ovalLayout.ryRatio;
      const ovalBaseFontSize = OVAL_LAYOUT.ringRx * ovalLayout.fontSizeRatio;
      const sizeScale = clamp(spec.bottomDigitsSize ?? 100, 30, 130) / 100;
      const widthScale = clamp(spec.bottomDigitsWidth ?? 100, 50, 160) / 100;
      const heightScale = clamp(spec.bottomDigitsStretch ?? 100, 80, 160) / 100;
      const spacingScale = clamp(1 + (spec.bottomDigitsSpacing ?? 0) / 10, 0.1, 4);
      const yOffset = clamp(spec.bottomDigitsY ?? 0, -24, 24);
      const { spanDeg, fontSpanDeg } = computeOvalArcSpan({
        count,
        baseStepDeg: ovalLayout.baseStepDeg,
        maxSpanDeg: ovalLayout.maxSpanDeg,
        spacingScale,
      });
      const ovalPlacement = count === 1
        ? {
            positions: [{
              x: cfg.cx,
              y: cfg.cy + yOffset + ovalRty,
              rot: 0,
            }],
            total: 0,
          }
        : placeEllipseArcChars({
            cx: cfg.cx,
            cy: cfg.cy + yOffset,
            rx: ovalRtx,
            ry: ovalRty,
            startDeg: ovalLayout.centerDeg + spanDeg / 2,
            endDeg: ovalLayout.centerDeg - spanDeg / 2,
            direction: ovalLayout.direction,
            count,
            inward: true,
            tiltFactor: ovalLayout.tiltFactor,
          });
      const ovalFontPlacement = count === 1
        ? ovalPlacement
        : placeEllipseArcChars({
            cx: cfg.cx,
            cy: cfg.cy + yOffset,
            rx: ovalRtx,
            ry: ovalRty,
            startDeg: ovalLayout.centerDeg + fontSpanDeg / 2,
            endDeg: ovalLayout.centerDeg - fontSpanDeg / 2,
            direction: ovalLayout.direction,
            count,
            inward: true,
            tiltFactor: ovalLayout.tiltFactor,
          });
      const ovalFitted = ovalFontPlacement.total > 0 ? ovalFontPlacement.total / (count * 0.66) : ovalBaseFontSize;
      const ovalFontSize = clamp(clamp(ovalFitted, ovalBaseFontSize * 0.72, ovalBaseFontSize) * sizeScale, 4, 40);
      const digitFontFamily = spec.textFont ? stampFontFamily : "var(--stamp-digit-font, var(--stamp-font))";
      return chars.map((ch, idx) => {
        const p = ovalPlacement.positions[idx];
        if (!p) return null;
        return (
          <text
            key={`oval_digit_${idx}`}
            x={p.x}
            y={p.y}
            fill={stampInkColor}
            stroke={stampInkColor}
            strokeWidth={0.5}
            paintOrder="stroke"
            fontSize={ovalFontSize}
            fontFamily={digitFontFamily}
            fontWeight={ovalLayout.fontWeight}
            textAnchor="middle"
            dominantBaseline="middle"
            transform={`rotate(${p.rot.toFixed(2)} ${p.x.toFixed(2)} ${p.y.toFixed(2)}) translate(${p.x.toFixed(2)}, ${p.y.toFixed(2)}) scale(${widthScale.toFixed(3)}, ${heightScale.toFixed(3)}) translate(${-p.x.toFixed(2)}, ${-p.y.toFixed(2)})`}
            opacity="0.92"
          >
            {ch}
          </text>
        );
      });
    }

    if (spec.shape === "rect" || spec.shape === "legal") {
      // 方形章 / 法人章：底部数字横排（支持大小/字距/宽窄/高矮调整）
      const isLegal = spec.shape === "legal";
      const textMaxWidth = isLegal ? 150 : RECT_LAYOUT.textMaxWidth;
      const defaultY = isLegal ? 168 : RECT_DIGITS_DEFAULT_Y;
      const sizeScale = clamp(spec.bottomDigitsSize ?? 100, 30, 130) / 100;
      const fittedFontSize = textMaxWidth / (count * 0.62);
      const fontSize = clamp(fittedFontSize, 7, RECT_LAYOUT.digitsBaseFontSize) * sizeScale;
      const y = spec.bottomDigitsY ?? defaultY;
      const widthScale = (spec.bottomDigitsWidth ?? 100) / 100;
      const heightScale = (spec.bottomDigitsStretch ?? 100) / 100;
      const digitSpacing = spec.bottomDigitsSpacing ?? 0;
      return (
        <text
          x={cfg.cx + digitSpacing / 2} // 同三行文字：补偿尾随字距，保持可见数字居中
          y={y}
          fill={stampInkColor}
          fontSize={fontSize}
          fontFamily={getStampFontFamily(spec.bottomDigitsFont)}
          fontWeight="600"
          letterSpacing={digitSpacing}
          textAnchor="middle"
          dominantBaseline="middle"
          opacity="0.95"
          transform={`translate(${cfg.cx} ${y}) scale(${widthScale.toFixed(3)} ${heightScale.toFixed(3)}) translate(${-cfg.cx} ${-y})`}
        >
          {digits}
        </text>
      );
    }

    const layout = CIRCLE_LAYOUT.bottomDigits;
    const baseR = CIRCLE_LAYOUT.ringOuterR;
    const r = baseR * layout.radiusRatio;
    const baseFontSize = baseR * layout.fontSizeRatio;
    const spanDeg = getArcSpanDeg(layout.startDeg, layout.endDeg, layout.direction);
    const arcLen = r * ((spanDeg * Math.PI) / 180);
    const fittedFontSize = arcLen / (count * 0.72);
    const fontSize = clamp(fittedFontSize, baseFontSize * 0.72, baseFontSize);
    const angles = buildAngleSeries({
      startDeg: layout.startDeg,
      endDeg: layout.endDeg,
      count,
      direction: layout.direction,
    });

    return chars.map((ch, idx) => {
      const ang = angles[idx] ?? normalizeDeg(layout.startDeg);
      const p = pointOnCircle(cfg.cx, cfg.cy, r, ang);
      const rot = ang - 90;
      return (
        <text
          key={`${idx}_${ch}`}
          x={p.x}
          y={p.y}
          fill={stampInkColor}
          fontSize={fontSize}
          fontFamily={spec.textFont ? stampFontFamily : "var(--stamp-digit-font, var(--stamp-font))"}
          fontWeight={layout.fontWeight}
          textAnchor="middle"
          dominantBaseline="middle"
          transform={`rotate(${rot.toFixed(2)} ${p.x.toFixed(2)} ${p.y.toFixed(2)})`}
          opacity="0.92"
        >
          {ch}
        </text>
      );
    });
  }, [cfg.cx, cfg.cy, spec.shape, spec.stampNumber, spec.bottomDigitsSize, spec.bottomDigitsSpacing, spec.bottomDigitsWidth, spec.bottomDigitsStretch, spec.bottomDigitsY, spec.bottomDigitsFont, stampInkColor, stampFontFamily]);

  const bottomCustomTexts = useMemo(() => {
    if (spec.shape !== "circle") return null;
    const items = (spec.bottomTexts || []).filter((item) => item?.enabled && (item.text || "").trim());
    if (items.length === 0) return null;

    const layout = CIRCLE_LAYOUT.bottomText;
    return items.map((item, idx) => {
      const text = (item.text || "").trim();
      const sizeScale = clamp(item.size ?? 100, 30, 130) / 100;
      const cy = clamp(item.y ?? layout.cy, 128, 182);
      const letterSpacing = clamp(item.spacing ?? layout.letterSpacing, -10, 10);
      const widthScale = clamp(item.width ?? 100, 50, 160) / 100;
      const heightScale = clamp(item.stretch ?? 110, 80, 160) / 100;
      const fittedFontSize = fitTextToWidth({
        text,
        baseFontSize: layout.baseFontSize,
        minFontSize: layout.minFontSize,
        maxWidth: layout.maxWidth,
        letterSpacing,
      });
      const fontSize = clamp(fittedFontSize * sizeScale, 4, 26);

      return (
        <text
          key={`bottom_text_${idx}`}
          x={cfg.cx}
          y={cy}
          fill={stampInkColor}
          fontSize={fontSize}
          fontFamily={stampFontFamily}
          fontWeight={layout.fontWeight}
          letterSpacing={letterSpacing}
          textAnchor="middle"
          dominantBaseline="middle"
          transform={`translate(${cfg.cx}, ${cy}) scale(${(0.94 * widthScale).toFixed(3)}, ${heightScale.toFixed(3)}) translate(${-cfg.cx}, ${-cy})`}
        >
          {text}
        </text>
      );
    });
  }, [cfg.cx, spec.shape, spec.bottomTexts, stampInkColor, stampFontFamily]);

  const ringScratches = useMemo(() => {
    if (spec.shape !== "circle" || scratchSeed == null) return null;
    const seed = hashString(`scratch:${scratchSeed}:${spec.shape}`);
    const rand = mulberry32(seed);
    const count = isThumbnailQuality ? 2 : 3;
    const ringR = CIRCLE_LAYOUT.ringOuterR;
    const sectorCenters = [12, 76, 142, 208, 274, 336];
    const minGapDeg = 64;
    const selectedCenters: number[] = [];

    for (const centerDeg of [...sectorCenters].sort(() => rand() - 0.5)) {
      const hasEnoughSpace = selectedCenters.every((selected) => {
        const diff = Math.abs(normalizeDeg(centerDeg) - normalizeDeg(selected));
        const shortest = Math.min(diff, 360 - diff);
        return shortest >= minGapDeg;
      });

      if (hasEnoughSpace) {
        selectedCenters.push(centerDeg);
      }

      if (selectedCenters.length >= count) break;
    }

    return selectedCenters.map((centerDeg, idx) => {
      const entryDeg = centerDeg + (rand() - 0.5) * 22;
      const sweep = (rand() < 0.5 ? -1 : 1) * (70 + rand() * 45);
      const exitDeg = normalizeDeg(entryDeg + sweep);
      const start = pointOnCircle(cfg.cx, cfg.cy, ringR + 18 + rand() * 18, entryDeg);
      const end = pointOnCircle(cfg.cx, cfg.cy, ringR + 16 + rand() * 20, exitDeg);
      const chordDeg = Math.atan2(end.y - start.y, end.x - start.x) * 180 / Math.PI;
      const bowSide = rand() < 0.5 ? 1 : -1;
      const midBase = {
        x: start.x + (end.x - start.x) * (0.46 + (rand() - 0.5) * 0.18),
        y: start.y + (end.y - start.y) * (0.46 + (rand() - 0.5) * 0.18),
      };
      const mid = pointOnCircle(midBase.x, midBase.y, 14 + rand() * 24, chordDeg + bowSide * 90 + (rand() - 0.5) * 22);
      const control1Base = {
        x: start.x + (mid.x - start.x) * (0.28 + rand() * 0.2),
        y: start.y + (mid.y - start.y) * (0.28 + rand() * 0.2),
      };
      const control2Base = {
        x: start.x + (mid.x - start.x) * (0.68 + rand() * 0.16),
        y: start.y + (mid.y - start.y) * (0.68 + rand() * 0.16),
      };
      const control3Base = {
        x: mid.x + (end.x - mid.x) * (0.22 + rand() * 0.18),
        y: mid.y + (end.y - mid.y) * (0.22 + rand() * 0.18),
      };
      const control4Base = {
        x: mid.x + (end.x - mid.x) * (0.62 + rand() * 0.2),
        y: mid.y + (end.y - mid.y) * (0.62 + rand() * 0.2),
      };
      const control1 = pointOnCircle(control1Base.x, control1Base.y, 8 + rand() * 16, chordDeg + bowSide * 90 + (rand() - 0.5) * 34);
      const control2 = pointOnCircle(control2Base.x, control2Base.y, 9 + rand() * 20, chordDeg + bowSide * 90 + (rand() - 0.5) * 44);
      const control3 = pointOnCircle(control3Base.x, control3Base.y, 8 + rand() * 20, chordDeg - bowSide * (56 + rand() * 34));
      const control4 = pointOnCircle(control4Base.x, control4Base.y, 7 + rand() * 18, chordDeg + bowSide * 90 + (rand() - 0.5) * 46);
      const width = 0.5 + rand() * 0.36;

      return (
        <path
          key={`scratch_${idx}`}
          d={buildDoubleCubicPath({ start, control1, control2, mid, control3, control4, end })}
          stroke="black"
          strokeWidth={width}
          strokeLinecap="round"
          fill="none"
          opacity={1}
        />
      );
    });
  }, [cfg.cx, cfg.cy, isThumbnailQuality, scratchSeed, spec.shape]);

  // 手画防伪线：与随机防伪印走同一遮罩（黑色 stroke = 从印章上抠掉）；圆形/方形均生效
  const customStrokePaths = useMemo(() => {
    if (!customStrokes || customStrokes.length === 0) return null;
    return customStrokes.map((stroke, idx) => (
      <path
        key={`custom_stroke_${idx}`}
        d={stroke.d}
        stroke="black"
        strokeWidth={stroke.width}
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />
    ));
  }, [customStrokes]);

  // 遮罩内容画在“引用它的元素”的局部坐标系（套着内容组的 sy/rotate 变换），
  // 而手画线坐标是 viewBox 空间，必须先反变换，否则方形页（scale(1, sy)）的落点会向章心偏移
  const scratchSpaceTransform = useMemo(() => {
    if (spec.shape === "rect") {
      const sy = RECT_LAYOUT.baseScale * ((spec.overallHeight ?? 100) / 100);
      return `translate(${cfg.cx} ${cfg.cy}) scale(1 ${(1 / sy).toFixed(5)}) translate(${-cfg.cx} ${-cfg.cy})`;
    }
    if (spec.shape === "legal") {
      // 法人章固定正方形 sy=1，恒等变换，无需反变换
      return undefined;
    }
    // 圆形页外变换为 rotate（当前 0° = 恒等），保留对称以防将来启用旋转
    const deg = CIRCLE_LAYOUT.rotateDeg;
    if (spec.shape === "circle" && deg !== 0) {
      return `rotate(${(-deg).toFixed(3)} ${cfg.cx} ${cfg.cy})`;
    }
    return undefined;
  }, [cfg.cx, cfg.cy, spec.shape, spec.overallHeight]);

  // Rubber stamps rarely transfer ink as a perfectly solid shape. Keep the
  // wear as SVG geometry so preview and exported SVG/PNG stay identical.
  const distressHoles = useMemo(() => {
    if (!spec.distressed) return null;

    const rand = mulberry32(hashString(`distress:${distressSeed}:${spec.shape}:${cfg.width}x${cfg.height}`));
    const areaScale = (cfg.width * cfg.height) / (200 * 200);
    const density = isThumbnailQuality ? 0.16 : 1;
    const fiberCount = Math.max(160, Math.round(1200 * areaScale * density));
    const dryPatchCount = Math.max(40, Math.round(350 * areaScale * (isThumbnailQuality ? 0.2 : 1)));
    const pinholeCount = Math.max(220, Math.round(1200 * areaScale * density));
    const edgeChipCount = spec.shape === "circle"
      ? Math.max(16, Math.round(62 * (isThumbnailQuality ? 0.35 : 1)))
      : Math.max(12, Math.round(36 * areaScale * (isThumbnailQuality ? 0.4 : 1)));
    const edgeGapCount = spec.shape === "circle"
      ? Math.max(8, Math.round(26 * (isThumbnailQuality ? 0.35 : 1)))
      : Math.max(5, Math.round(15 * areaScale * (isThumbnailQuality ? 0.4 : 1)));
    const ringInkCount = spec.shape === "circle"
      ? Math.max(140, Math.round(920 * (isThumbnailQuality ? 0.18 : 1)))
      : Math.max(70, Math.round(300 * areaScale * (isThumbnailQuality ? 0.25 : 1)));
    const textBandInkCount = spec.shape === "circle"
      ? Math.max(220, Math.round(900 * (isThumbnailQuality ? 0.16 : 1)))
      : Math.max(90, Math.round(365 * areaScale * (isThumbnailQuality ? 0.25 : 1)));
    const holes: JSX.Element[] = [];

    // Subtle paper-fiber scratches make the missing ink look pressed and dry,
    // not like digital salt-and-pepper noise.
    for (let idx = 0; idx < fiberCount; idx += 1) {
      const cx = 5 + rand() * (cfg.width - 10);
      const cy = 5 + rand() * (cfg.height - 10);
      const len = 0.65 + rand() * 4.1;
      const width = 0.14 + rand() * 0.38;
      const rotate = -18 + rand() * 36;
      holes.push(
        <path
          key={`distress_fiber_${idx}`}
          d={`M ${(cx - len / 2).toFixed(2)} ${cy.toFixed(2)} Q ${cx.toFixed(2)} ${(cy + (rand() - 0.5) * 1.4).toFixed(2)} ${(cx + len / 2).toFixed(2)} ${cy.toFixed(2)}`}
          stroke="black"
          strokeWidth={width}
          strokeLinecap="round"
          fill="none"
          opacity={0.16 + rand() * 0.34}
          transform={`rotate(${rotate.toFixed(1)} ${cx.toFixed(2)} ${cy.toFixed(2)})`}
        />,
      );
    }

    // Larger soft gaps imitate areas where the stamp pressure or ink coverage
    // was weak. These are intentionally translucent, so color fades before it
    // fully breaks.
    for (let idx = 0; idx < dryPatchCount; idx += 1) {
      const cx = 6 + rand() * (cfg.width - 12);
      const cy = 6 + rand() * (cfg.height - 12);
      const rx = 0.46 + rand() * 1.85;
      const ry = 0.18 + rand() * 0.74;
      const rotate = -28 + rand() * 56;
      holes.push(
        <ellipse
          key={`distress_dry_${idx}`}
          cx={cx}
          cy={cy}
          rx={rx}
          ry={ry}
          fill="black"
          opacity={0.18 + rand() * 0.34}
          transform={`rotate(${rotate.toFixed(1)} ${cx.toFixed(2)} ${cy.toFixed(2)})`}
        />,
      );
    }

    // A smaller amount of peppering keeps the rough ink surface visible, but
    // avoids becoming the dominant effect.
    for (let idx = 0; idx < pinholeCount; idx += 1) {
      const cx = 4 + rand() * (cfg.width - 8);
      const cy = 4 + rand() * (cfg.height - 8);
      const r = 0.12 + rand() * 0.38;
      holes.push(
        <circle
          key={`distress_pinhole_${idx}`}
          cx={cx}
          cy={cy}
          r={r}
          fill="black"
          opacity={0.22 + rand() * 0.52}
        />,
      );
    }

    // Target the actual circular ink bands too. Purely uniform noise wastes
    // most marks on the white center, so the ring and arced text can still
    // look too clean.
    if (spec.shape === "circle") {
      for (let idx = 0; idx < ringInkCount; idx += 1) {
        const angle = rand() * 360;
        const radius = CIRCLE_LAYOUT.ringOuterR + (rand() - 0.5) * (CIRCLE_LAYOUT.ringStrokeWidth + 2.8);
        const point = pointOnCircle(cfg.cx, cfg.cy, radius, angle);
        const longAxis = rand() < 0.28;
        holes.push(
          <ellipse
            key={`distress_ring_ink_${idx}`}
            cx={point.x}
            cy={point.y}
            rx={longAxis ? 0.42 + rand() * 1.05 : 0.12 + rand() * 0.38}
            ry={longAxis ? 0.1 + rand() * 0.32 : 0.1 + rand() * 0.35}
            fill="black"
            opacity={0.28 + rand() * 0.56}
            transform={`rotate(${(angle + 90 + (rand() - 0.5) * 40).toFixed(1)} ${point.x.toFixed(2)} ${point.y.toFixed(2)})`}
          />,
        );
      }

      for (let idx = 0; idx < textBandInkCount; idx += 1) {
        const topBand = rand() < 0.72;
        const angle = topBand ? 26 + rand() * 128 : 46 + rand() * 90;
        const radius = topBand
          ? CIRCLE_LAYOUT.ringOuterR * CIRCLE_LAYOUT.topText.radiusRatio + (rand() - 0.5) * 28
          : CIRCLE_LAYOUT.ringOuterR * CIRCLE_LAYOUT.bottomDigits.radiusRatio + (rand() - 0.5) * 8;
        const point = pointOnCircle(cfg.cx, cfg.cy, radius, angle);
        holes.push(
          <circle
            key={`distress_text_band_${idx}`}
            cx={point.x}
            cy={point.y}
            r={0.11 + rand() * 0.42}
            fill="black"
            opacity={0.24 + rand() * 0.54}
          />,
        );
      }
    }

    // Edge chips are placed on the actual frame path. The reference's most
    // believable aging comes from broken ink along the circular outline.
    for (let idx = 0; idx < edgeChipCount; idx += 1) {
      let cx = cfg.cx;
      let cy = cfg.cy;
      let rotate = rand() * 180;

      if (spec.shape === "circle") {
        const angle = rand() * 360;
        const point = pointOnCircle(
          cfg.cx,
          cfg.cy,
          CIRCLE_LAYOUT.ringOuterR + (rand() - 0.5) * CIRCLE_LAYOUT.ringStrokeWidth,
          angle,
        );
        cx = point.x;
        cy = point.y;
        rotate = angle + 90 + (rand() - 0.5) * 30;
      } else if (spec.shape === "oval") {
        const angle = rand() * Math.PI * 2;
        cx = cfg.cx + Math.cos(angle) * (OVAL_LAYOUT.ringRx + (rand() - 0.5) * 3.8);
        cy = cfg.cy + Math.sin(angle) * (OVAL_LAYOUT.ringRy + (rand() - 0.5) * 3.8);
        rotate = (angle * 180) / Math.PI + 90 + (rand() - 0.5) * 28;
      } else {
        const side = Math.floor(rand() * 4);
        if (side === 0 || side === 1) {
          cx = SQUARE_LAYOUT.outerFrame.x + rand() * SQUARE_LAYOUT.outerFrame.width;
          cy = side === 0 ? SQUARE_LAYOUT.outerFrame.y : SQUARE_LAYOUT.outerFrame.y + SQUARE_LAYOUT.outerFrame.height;
          rotate = (rand() - 0.5) * 20;
        } else {
          cx = side === 2 ? SQUARE_LAYOUT.outerFrame.x : SQUARE_LAYOUT.outerFrame.x + SQUARE_LAYOUT.outerFrame.width;
          cy = SQUARE_LAYOUT.outerFrame.y + rand() * SQUARE_LAYOUT.outerFrame.height;
          rotate = 90 + (rand() - 0.5) * 20;
        }
      }

      holes.push(
        <ellipse
          key={`distress_edge_${idx}`}
          cx={cx}
          cy={cy}
          rx={0.42 + rand() * 1.45}
          ry={0.14 + rand() * 0.5}
          fill="black"
          opacity={0.28 + rand() * 0.34}
          transform={`rotate(${rotate.toFixed(1)} ${cx.toFixed(2)} ${cy.toFixed(2)})`}
        />,
      );

      if (idx % 3 === 0) {
        holes.push(
          <circle
            key={`distress_edge_fleck_${idx}`}
            cx={cx + (rand() - 0.5) * 2.6}
            cy={cy + (rand() - 0.5) * 2}
            r={0.08 + rand() * 0.22}
            fill="black"
            opacity={0.26 + rand() * 0.34}
          />
        );
      }
    }

    // A few contour gaps make the circular frame feel less mechanically
    // perfect. Build each gap from offset flecks instead of one clean wedge,
    // otherwise the result looks cut rather than worn.
    if (spec.shape === "circle") {
      for (let idx = 0; idx < edgeGapCount; idx += 1) {
        const angle = rand() * 360;
        const tangent = angle + 90;
        const fleckCount = 2 + Math.floor(rand() * 3);

        for (let fleckIdx = 0; fleckIdx < fleckCount; fleckIdx += 1) {
          const tangentOffset = (fleckIdx - (fleckCount - 1) / 2) * (0.75 + rand() * 0.85) + (rand() - 0.5) * 0.75;
          const radialOffset = (rand() - 0.1) * (CIRCLE_LAYOUT.ringStrokeWidth * 0.62);
          const centerBase = pointOnCircle(cfg.cx, cfg.cy, CIRCLE_LAYOUT.ringOuterR + radialOffset, angle);
          const center = pointOnCircle(centerBase.x, centerBase.y, tangentOffset, tangent);
          const rx = 0.34 + rand() * 1.15;
          const ry = 0.12 + rand() * 0.48;

          holes.push(
            <ellipse
              key={`distress_edge_gap_${idx}_${fleckIdx}`}
              cx={center.x}
              cy={center.y}
              rx={rx}
              ry={ry}
              fill="black"
              opacity={0.42 + rand() * 0.42}
              transform={`rotate(${(tangent + (rand() - 0.5) * 86).toFixed(1)} ${center.x.toFixed(2)} ${center.y.toFixed(2)})`}
            />,
          );
        }
      }
    }

    return holes;
  }, [cfg.height, cfg.width, distressSeed, isThumbnailQuality, spec.distressed, spec.shape]);

  return (
    <svg
      ref={ref}
      className={className}
      width={size}
      height={Math.round((size * cfg.height) / cfg.width)}
      viewBox={cfg.viewBox}
      xmlns="http://www.w3.org/2000/svg"
      shapeRendering="geometricPrecision"
    >
      <defs>
        <path id={`stamp_top_arc_${uid}`} d={topArcPath} />
        <path id={`stamp_bottom_arc_${uid}`} d={bottomArcPath} />
        <mask id={`stamp_ring_mask_${uid}`} maskUnits="userSpaceOnUse" x="0" y="0" width={cfg.width} height={cfg.height}>
          <rect x="0" y="0" width={cfg.width} height={cfg.height} fill="black" />
          {spec.shape === "oval" ? (
            <ellipse
              cx={cfg.cx}
              cy={cfg.cy}
              rx={OVAL_LAYOUT.ringRx - OVAL_LAYOUT.ringStrokeWidth * 0.5 - 1.5}
              ry={OVAL_LAYOUT.ringRy - OVAL_LAYOUT.ringStrokeWidth * 0.5 - 1.5}
              fill="white"
            />
          ) : (
            <circle
              cx={cfg.cx}
              cy={cfg.cy}
              r={CIRCLE_LAYOUT.ringOuterR - CIRCLE_LAYOUT.ringStrokeWidth * 0.5 - 1.5}
              fill="white"
            />
          )}
          {spec.shape === "oval" ? (
            <ellipse
              cx={cfg.cx}
              cy={cfg.cy}
              rx={OVAL_LAYOUT.ringRx}
              ry={OVAL_LAYOUT.ringRy}
              stroke="white"
              strokeWidth={OVAL_LAYOUT.ringStrokeWidth + 4}
              fill="none"
            />
          ) : (
            <circle
              cx={cfg.cx}
              cy={cfg.cy}
              r={CIRCLE_LAYOUT.ringOuterR}
              stroke="white"
              strokeWidth={CIRCLE_LAYOUT.ringStrokeWidth + 4}
              fill="none"
            />
          )}
          <path d={bottomArcPath} stroke="black" strokeWidth={18} strokeLinecap="round" fill="none" />
        </mask>
        <mask id={`stamp_scratch_cut_mask_${uid}`} maskUnits="userSpaceOnUse" x="0" y="0" width={cfg.width} height={cfg.height}>
          <rect x="0" y="0" width={cfg.width} height={cfg.height} fill="white" />
          {spec.shape === "circle" || spec.shape === "oval" ? (
            <g mask={`url(#stamp_ring_mask_${uid})`} transform={scratchSpaceTransform}>
              {ringScratches}
              {customStrokePaths}
            </g>
          ) : (
            <g transform={scratchSpaceTransform}>{customStrokePaths}</g>
          )}
        </mask>
        <mask id={`stamp_distress_mask_${uid}`} maskUnits="userSpaceOnUse" x="0" y="0" width={cfg.width} height={cfg.height}>
          {spec.distressed ? (
            <>
              <rect x="0" y="0" width={cfg.width} height={cfg.height} fill={distressGray} />
              {outerRingWipe}
              {distressHoles}
            </>
          ) : (
            <rect x="0" y="0" width={cfg.width} height={cfg.height} fill="white" />
          )}
        </mask>

      </defs>

      <g
        opacity={spec.distressed ? "0.92" : "0.92"}
        transform={
          spec.shape === "circle"
            ? `rotate(${CIRCLE_LAYOUT.rotateDeg} ${cfg.cx} ${cfg.cy})`
            : spec.shape === "rect"
              ? `translate(${cfg.cx} ${cfg.cy}) scale(1 ${(RECT_LAYOUT.baseScale * ((spec.overallHeight ?? 100) / 100)).toFixed(4)}) translate(${-cfg.cx} ${-cfg.cy})`
              : undefined
        }
        mask={spec.distressed ? `url(#stamp_distress_mask_${uid})` : undefined}
      >
        {spec.shape === "circle" || spec.shape === "oval" ? (
          <g mask={`url(#stamp_scratch_cut_mask_${uid})`}>
            {shapeOutline}
            {topChars}
          </g>
        ) : (
          <g mask={`url(#stamp_scratch_cut_mask_${uid})`}>
            {shapeOutline}
            {rectCompanyLines}
          </g>
        )}

        {spec.shape === "circle" || spec.shape === "rect" || spec.shape === "oval" || spec.shape === "legal" ? null : spec.shape === "square" ? (
          <g transform={`translate(${cfg.cx}, 0) scale(${(0.85 * topTextWidthScale).toFixed(3)}, ${(1.18 * topTextHeightScale).toFixed(3)}) translate(${-cfg.cx}, 0)`}>
            <text
              x={cfg.cx}
              y={SQUARE_LAYOUT.companyLine1Y}
              fill={stampInkColor}
              fontSize={squareTextLayout?.line1FontSize ?? SQUARE_LAYOUT.companyFontSize}
              fontFamily="var(--stamp-text-font, var(--stamp-font))"
              letterSpacing={SQUARE_LAYOUT.companyLetterSpacing}
              textLength={SQUARE_LAYOUT.companyTextWidth * topTextSpacingScale}
              lengthAdjust="spacing"
              textAnchor="middle"
              dominantBaseline="middle"
            >
              {squareCompanyLines?.line1}
            </text>
            {squareCompanyLines?.line2 ? (
              <text
                x={cfg.cx}
                y={SQUARE_LAYOUT.companyLine2Y}
                fill={stampInkColor}
                fontSize={squareTextLayout?.line2FontSize ?? SQUARE_LAYOUT.companyFontSize}
                fontFamily="var(--stamp-text-font, var(--stamp-font))"
                letterSpacing={SQUARE_LAYOUT.companyLetterSpacing}
                textLength={SQUARE_LAYOUT.companyTextWidth * topTextSpacingScale}
                lengthAdjust="spacing"
                textAnchor="middle"
                dominantBaseline="middle"
              >
                {squareCompanyLines.line2}
              </text>
            ) : null}
            <text
              x={cfg.cx}
              y={SQUARE_LAYOUT.subtitleY}
              fill={stampInkColor}
              fontSize={squareTextLayout?.subtitleFontSize ?? SQUARE_LAYOUT.subtitleFontSize}
              fontFamily="var(--stamp-text-font, var(--stamp-font))"
              letterSpacing={Array.from(squareSubtitle).length <= 2 ? 2.5 : SQUARE_LAYOUT.subtitleLetterSpacing}
              textLength={SQUARE_LAYOUT.subtitleTextWidth * topTextSpacingScale}
              lengthAdjust="spacing"
              textAnchor="middle"
              dominantBaseline="middle"
            >
              {squareSubtitle}
            </text>
          </g>
        ) : (
          <text
            fill={stampInkColor}
            fontSize={(15 * topTextSizeScale).toFixed(2)}
            fontFamily="var(--stamp-font)"
            fontWeight="700"
            letterSpacing={(1.2 * topTextSpacingScale).toFixed(2)}
            transform={`translate(${cfg.cx} ${cfg.cy}) scale(${topTextWidthScale.toFixed(3)} ${topTextHeightScale.toFixed(3)}) translate(${-cfg.cx} ${-cfg.cy})`}
          >
            <textPath href={`#stamp_top_arc_${uid}`} startOffset="50%" textAnchor="middle">
              {topText}
            </textPath>
          </text>
        )}

        {centerMark}

        {spec.shape === "oval" ? (
          <>
            {ovalCenterText}
            {ovalFooterText}
          </>
        ) : null}

        {spec.shape === "circle" || spec.shape === "rect" || spec.shape === "oval" || spec.shape === "legal" ? (
          bottomCustomTexts ?? bottomDigits
        ) : spec.shape === "square" ? (
          squareDigits
        ) : (
          <text
            fill={stampInkColor}
            fontSize={spec.shape === "oval" ? "9.6" : "8.6"}
            fontFamily="var(--stamp-font)"
            fontWeight="700"
            letterSpacing={spec.shape === "oval" ? "2.2" : "1.6"}
            opacity="0.92"
          >
            <textPath href={`#stamp_bottom_arc_${uid}`} startOffset="50%" textAnchor="middle">
              {spec.stampNumber}
            </textPath>
          </text>
        )}
      </g>

    </svg>
  );
};

const ForwardedStampPreview = forwardRef(StampPreview);

ForwardedStampPreview.displayName = "StampPreview";

export default memo(ForwardedStampPreview);
