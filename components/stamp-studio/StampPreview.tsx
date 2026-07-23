"use client";

import { forwardRef, memo, useId, useMemo } from "react";
import type { ForwardedRef } from "react";
import {
  buildEllipseArcPath,
  starPolygonPoints,
  type StampSpec,
} from "./stampSvg";

export interface StampPreviewProps {
  spec: StampSpec;
  size?: number;
  className?: string;
  scratchSeed?: number;
  distressSeed?: number;
  distressIntensity?: number;
  wipeSpan?: number;
  wipeAngle?: number;
  wipeSeverity?: number;
  wipeArcWidth?: number;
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

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

const fitTextToWidth = ({
  text,
  baseFontSize,
  minFontSize,
  maxWidth,
  letterSpacing = 0,
}: {
  text: string;
  baseFontSize: number;
  minFontSize: number;
  maxWidth: number;
  letterSpacing?: number;
}) => {
  const count = Array.from(text).length;
  if (count <= 0) return baseFontSize;
  const estimatedWidth = count * baseFontSize + Math.max(0, count - 1) * letterSpacing;
  const scale = estimatedWidth > maxWidth ? maxWidth / estimatedWidth : 1;
  return clamp(baseFontSize * scale, minFontSize, baseFontSize);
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
    return {
      viewBox: "0 0 200 200",
      width: 200,
      height: 200,
      cx: 100,
      cy: 100,
    };
  }, [spec.shape]);

  const stampInkColor = "var(--stamp-ink)";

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
      return buildEllipseArcPath({
        cx: cfg.cx,
        cy: cfg.cy,
        rx: 84,
        ry: 57,
        startDeg: 60,
        endDeg: 120,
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
  }, [cfg.cx, cfg.cy, spec.shape]);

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
      return <ellipse cx={cfg.cx} cy={cfg.cy} rx="112" ry="84" stroke={stroke} strokeWidth="3.6" fill="none" />;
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
  }, [cfg.cx, cfg.cy, spec.shape, stampInkColor]);

  const centerMark = useMemo(() => {
    if (spec.centerMark === "none" || spec.shape === "square") return null;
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
    return {
      line1FontSize: fitTextToWidth({
        text: squareCompanyLines?.line1 || "",
        baseFontSize: SQUARE_LAYOUT.companyFontSize,
        minFontSize: 27,
        maxWidth: maxCompanyWidth,
        letterSpacing: SQUARE_LAYOUT.companyLetterSpacing,
      }),
      line2FontSize: fitTextToWidth({
        text: squareCompanyLines?.line2 || "",
        baseFontSize: SQUARE_LAYOUT.companyFontSize,
        minFontSize: 27,
        maxWidth: maxCompanyWidth,
        letterSpacing: SQUARE_LAYOUT.companyLetterSpacing,
      }),
      subtitleFontSize: fitTextToWidth({
        text: squareSubtitle,
        baseFontSize: SQUARE_LAYOUT.subtitleFontSize,
        minFontSize: 28,
        maxWidth: SQUARE_LAYOUT.innerFrame.width - 56,
        letterSpacing: SQUARE_LAYOUT.subtitleLetterSpacing,
      }),
    };
  }, [spec.shape, squareCompanyLines, squareSubtitle]);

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
    if (spec.shape !== "circle") return null;
    const chars = Array.from(topText);
    const count = chars.length;
    if (count === 0) return null;

    const layout = CIRCLE_LAYOUT.topText;
    const r = CIRCLE_LAYOUT.ringOuterR * layout.radiusRatio;
    const baseFontSize = CIRCLE_LAYOUT.ringOuterR * layout.fontSizeRatio;
    const spanDeg = getArcSpanDeg(layout.startDeg, layout.endDeg, layout.direction);
    const arcLen = r * ((spanDeg * Math.PI) / 180);
    const fittedFontSize = arcLen / (count * 1.06);
    const fontSize = clamp(fittedFontSize, baseFontSize * 0.68, baseFontSize);
    const angles = buildAngleSeries({
      startDeg: layout.startDeg,
      endDeg: layout.endDeg,
      count,
      direction: layout.direction,
    });

    return chars.map((ch, idx) => {
      const ang = angles[idx] ?? normalizeDeg(layout.startDeg);
      const p = pointOnCircle(cfg.cx, cfg.cy, r, ang);
      const rot = ang + 90;
      return (
        <text
          key={`${idx}_${ch}`}
          x={p.x}
          y={p.y}
          fill={stampInkColor}
          fontSize={fontSize}
          fontFamily="var(--stamp-text-font, var(--stamp-font))"
          fontWeight={layout.fontWeight}
          textAnchor="middle"
          dominantBaseline="middle"
          transform={`rotate(${rot.toFixed(2)} ${p.x.toFixed(2)} ${p.y.toFixed(2)}) translate(${p.x.toFixed(2)}, ${p.y.toFixed(2)}) scale(0.85, 1.18) translate(${-p.x.toFixed(2)}, ${-p.y.toFixed(2)})`}
        >
          {ch}
        </text>
      );
    });
  }, [cfg.cx, cfg.cy, spec.shape, stampInkColor, topText]);

  const bottomDigits = useMemo(() => {
    if (spec.shape !== "circle") return null;
    const digits = (spec.stampNumber || "").replace(/\D+/g, "");
    const chars = Array.from(digits);
    const count = chars.length;
    if (count === 0) return null;

    const layout = CIRCLE_LAYOUT.bottomDigits;
    const r = CIRCLE_LAYOUT.ringOuterR * layout.radiusRatio;
    const baseFontSize = CIRCLE_LAYOUT.ringOuterR * layout.fontSizeRatio;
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
          fontFamily="var(--stamp-digit-font, var(--stamp-font))"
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
  }, [cfg.cx, cfg.cy, spec.shape, spec.stampNumber, stampInkColor]);

  const ringScratches = useMemo(() => {
    if (spec.shape !== "circle") return null;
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
        cx = cfg.cx + Math.cos(angle) * (112 + (rand() - 0.5) * 3.8);
        cy = cfg.cy + Math.sin(angle) * (84 + (rand() - 0.5) * 3.8);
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
          <circle
            cx={cfg.cx}
            cy={cfg.cy}
            r={CIRCLE_LAYOUT.ringOuterR - CIRCLE_LAYOUT.ringStrokeWidth * 0.5 - 1.5}
            fill="white"
          />
          <circle
            cx={cfg.cx}
            cy={cfg.cy}
            r={CIRCLE_LAYOUT.ringOuterR}
            stroke="white"
            strokeWidth={CIRCLE_LAYOUT.ringStrokeWidth + 4}
            fill="none"
          />
          <path d={bottomArcPath} stroke="black" strokeWidth={18} strokeLinecap="round" fill="none" />
        </mask>
        <mask id={`stamp_scratch_cut_mask_${uid}`} maskUnits="userSpaceOnUse" x="0" y="0" width={cfg.width} height={cfg.height}>
          <rect x="0" y="0" width={cfg.width} height={cfg.height} fill="white" />
          <g mask={`url(#stamp_ring_mask_${uid})`}>{ringScratches}</g>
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
        transform={spec.shape === "circle" ? `rotate(${CIRCLE_LAYOUT.rotateDeg} ${cfg.cx} ${cfg.cy})` : undefined}
        mask={spec.distressed ? `url(#stamp_distress_mask_${uid})` : undefined}
      >
        {spec.shape === "circle" ? (
          <g mask={`url(#stamp_scratch_cut_mask_${uid})`}>
            {shapeOutline}
            {topChars}
          </g>
        ) : (
          shapeOutline
        )}

        {spec.shape === "circle" ? null : spec.shape === "square" ? (
          <g transform={`translate(${cfg.cx}, 0) scale(0.85, 1.18) translate(${-cfg.cx}, 0)`}>
            <text
              x={cfg.cx}
              y={SQUARE_LAYOUT.companyLine1Y}
              fill={stampInkColor}
              fontSize={squareTextLayout?.line1FontSize ?? SQUARE_LAYOUT.companyFontSize}
              fontFamily="var(--stamp-text-font, var(--stamp-font))"
              letterSpacing={SQUARE_LAYOUT.companyLetterSpacing}
              textLength={SQUARE_LAYOUT.companyTextWidth}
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
                textLength={SQUARE_LAYOUT.companyTextWidth}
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
              textLength={SQUARE_LAYOUT.subtitleTextWidth}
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
            fontSize={spec.shape === "oval" ? "15" : "13.6"}
            fontFamily="var(--stamp-font)"
            fontWeight="700"
            letterSpacing={spec.shape === "oval" ? "1.2" : "0.2"}
          >
            <textPath href={`#stamp_top_arc_${uid}`} startOffset="50%" textAnchor="middle">
              {topText}
            </textPath>
          </text>
        )}

        {centerMark}

        {spec.shape === "circle" ? (
          bottomDigits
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
