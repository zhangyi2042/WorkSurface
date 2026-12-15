"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, DragEvent, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { FolderOpen, ImagePlus, Loader2, MapPin, Pencil, Trash2, Upload, Wand2, X } from "lucide-react";

import MediaLibraryPanel from "./MediaLibraryPanel";
import ResultPreview from "./ResultPreview";
import {
  addCustomWatermarkBatch,
  deleteMediaLibraryItem,
  exportPhotoRoster,
  fetchBatchWatermarkSamples,
  fetchMediaLibrary,
  fetchWatermarkFonts,
  recognizePhotoRoster,
  removeWatermarkBatch,
  renderBatchWatermarkPreview,
  resolveMediaUrl,
  storeRenderedCheckinWatermarkBatch,
} from "./mediaApi";
import {
  CHECKIN_WATERMARK_TEMPLATE_OPTIONS,
  type BatchWatermarkAddressLayout,
  type BatchWatermarkLayout,
  type BatchWatermarkMaterialSlot,
  type BatchWatermarkTimeLayout,
  type BatchWatermarkRenderedPreview,
  type BatchWatermarkSamples,
  type BatchWatermarkTimeSlot,
  type CheckinTemplatePosition,
  type MediaGenerateResult,
  type MediaLibraryItem,
  type MediaPreviewItem,
  type PhotoRosterRow,
  type StatusUpdatePayload,
  type WatermarkFontOption,
  type WatermarkToolMode,
} from "./types";

interface WatermarkStudioProps {
  API_BASE: string;
  collapsed?: boolean;
  comfyuiUrl?: string;
  onStatusUpdate?: (status: StatusUpdatePayload) => void;
  headerControls?: ReactNode;
}

interface CheckinSourceItem {
  id: string;
  file: File;
  origin: "upload" | "library";
  libraryFilename?: string;
}

interface LibraryDragPayload {
  filename: string;
  url: string;
  saved_output_path?: string;
  mode?: string;
}

type CheckinElementKind = "text" | "rect" | "check" | "pin";

interface CheckinElementOverride {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  fontSize?: number;
  xDesign?: number;
  yDesign?: number;
  widthDesign?: number;
  heightDesign?: number;
  fontSizeDesign?: number;
  text?: string;
  hidden?: boolean;
}

interface CheckinTemplateEditorState {
  position?: CheckinTemplatePosition;
  groupScale?: number;
  styleLocked?: boolean;
  elementOverrides?: Record<string, CheckinElementOverride>;
}

interface BatchWatermarkMaterialItem {
  id: string;
  file: File;
  previewUrl: string;
  naturalWidth: number;
  naturalHeight: number;
  opacity: number;
  lockAspect: boolean;
  landscape: BatchWatermarkMaterialSlot;
  portrait: BatchWatermarkMaterialSlot;
}

/** 水印模板中内嵌保存的素材（图片以 base64 存在用户配置文件里） */
interface BatchWatermarkTemplateMaterial {
  name: string;
  type: string;
  dataUrl: string;
  naturalWidth: number;
  naturalHeight: number;
  opacity: number;
  lockAspect: boolean;
  landscape: BatchWatermarkMaterialSlot;
  portrait: BatchWatermarkMaterialSlot;
}

interface BatchWatermarkTemplate {
  id: string;
  name: string;
  savedAt: string;
  materials: BatchWatermarkTemplateMaterial[];
  time: BatchWatermarkTimeLayout;
  address: BatchWatermarkAddressLayout;
}

interface BatchWatermarkDragState {
  kind: "material" | "time" | "address";
  id?: string;
  offsetX: number;
  offsetY: number;
  containerLeft: number;
  containerTop: number;
  containerWidth: number;
  containerHeight: number;
}

interface CheckinTemplateElement {
  id: string;
  label: string;
  kind: CheckinElementKind;
  x: number;
  y: number;
  width: number;
  height: number;
  fill?: string;
  radius?: number;
  text?: string;
  fontSize?: number;
  fontWeight?: number;
  color?: string;
  shadowColor?: string;
  shadowWidth?: number;
  lineHeight?: number;
  strokeColor?: string;
  strokeWidth?: number;
  hidden?: boolean;
}

interface CheckinTemplatePreviewElement extends CheckinTemplateElement {
  displayX: number;
  displayY: number;
  displayWidth: number;
  displayHeight: number;
}

interface WatermarkBounds {
  layoutWidth: number;
  layoutHeight: number;
  naturalX: number;
  naturalY: number;
  naturalWidth: number;
  naturalHeight: number;
  displayX: number;
  displayY: number;
  displayWidth: number;
  displayHeight: number;
  defaultPosition: CheckinTemplatePosition;
  elements: CheckinTemplatePreviewElement[];
  visibleElements: CheckinTemplatePreviewElement[];
}

const IMAGE_SUFFIXES = new Set([".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"]);
const CHECKIN_PREVIEW_FONT_FAMILY = '"Microsoft YaHei", "PingFang SC", Arial, sans-serif';
const MEDIA_LIBRARY_DRAG_TYPE = "application/x-worksurface-media-library-item";
const WATERMARK_TEMPLATE_EDITOR_STATE_NAMESPACE = "watermarkTemplateEditorState";
const WATERMARK_BATCH_TEMPLATE_NAMESPACE = "watermarkBatchTemplates";
const WATERMARK_BATCH_TEMPLATE_STORAGE_KEY = "worksurface.watermark_batch_templates.v1";
const WATERMARK_BATCH_TEMPLATE_LIMIT = 40;
const TEMPLATE_POSITION_STORAGE_KEY = "worksurface.checkin_template_positions.v1";
const CHECKIN_TEMPLATE_DESIGN_WIDTH = 1080;
const CHECKIN_TEMPLATE_DESIGN_HEIGHT = 1440;
const CHECKIN_TEMPLATE_LAYOUTS = {
  template_a: {
    defaultX: 46,
    defaultY: 58,
    topFont: 66,
    timeFont: 122,
    bodyFont: 56,
    dateFont: 36,
    topPadX: 24,
    topPadY: 12,
    innerGap: 20,
    badgeInset: 7,
    badgePadX: 24,
    timeRightPad: 28,
    topRadius: 24,
    badgeRadius: 16,
    infoGapY: 30,
    lineWidth: 12,
    lineRadius: 6,
    infoOffsetX: 26,
    textGap: 18,
    badgeTextOffsetY: -1,
    timeTextOffsetY: -5,
    locationOffsetY: -1,
    dateOffsetY: -5,
  },
  template_b: {
    defaultX: 50,
    defaultY: 52,
    topFont: 64,
    timeFont: 118,
    dateFont: 82,
    bodyFont: 86,
    topPadX: 28,
    topPadY: 16,
    topRadius: 24,
    chipInset: 6,
    chipRadius: 16,
    chipPadLeft: 26,
    chipPadRight: 30,
    checkSize: 58,
    checkStroke: 10,
    checkGap: 18,
    timeRightPad: 36,
    lineGap: 30,
    dateGap: 20,
    locationLineGap: 8,
    wrapWidth: 980,
  },
  template_c: {
    defaultX: 48,
    defaultY: 62,
    timeFont: 234,
    dateFont: 46,
    locationFont: 62,
    lineWidth: 14,
    lineRadius: 5,
    lineGap: 26,
    dateGap: 12,
    locationLineGap: 10,
    wrapWidth: 920,
    timeOffsetY: -1,
    lineOffsetX: 4,
    lineOffsetY: 6,
  },
  template_d: {
    defaultX: 48,
    defaultY: 58,
    timeFont: 224,
    dateFont: 54,
    locationFont: 74,
    badgeFont: 56,
    badgeSide: 112,
    badgeRadius: 10,
    infoGapY: 22,
    infoGapX: 26,
    lineGap: 10,
    locationLineGap: 10,
    wrapWidth: 900,
    timeOffsetY: -1,
  },
  template_e: {
    defaultY: 128,
    timeFont: 192,
    infoFont: 52,
    infoGapY: 44,
    pinRadius: 16,
    pinStemHeight: 28,
    pinStemWidth: 6,
    pinGapLeft: 26,
    pinGapRight: 36,
    pinOffsetY: 2,
  },
  template_f: {
    defaultX: 44,
    defaultY: 40,
    titleFont: 64,
    timeFont: 136,
    bodyFont: 72,
    titlePaddingX: 30,
    titlePaddingY: 18,
    timePaddingX: 30,
    timePaddingY: 18,
    titleRadius: 14,
    timeRadius: 14,
    blockGapY: 0,
    infoGapY: 34,
    locationGapY: 22,
    titleOffsetY: -1,
    timeOffsetY: -5,
  },
} as const;

function buildNowValues() {
  const now = new Date();
  const dateText = `${now.getFullYear()}-${`${now.getMonth() + 1}`.padStart(2, "0")}-${`${now.getDate()}`.padStart(2, "0")}`;
  const timeText = `${`${now.getHours()}`.padStart(2, "0")}:${`${now.getMinutes()}`.padStart(2, "0")}`;
  return { dateText, timeText };
}

function getCheckinTemplateUnit(layoutWidth: number, layoutHeight: number) {
  return Math.min(layoutWidth / CHECKIN_TEMPLATE_DESIGN_WIDTH, layoutHeight / CHECKIN_TEMPLATE_DESIGN_HEIGHT);
}

function scaleDesignValue(value: number, unit: number, minimum = 1) {
  return Math.max(minimum, Math.round(value * unit));
}

function isImageFile(file: File) {
  return file.type.startsWith("image/") || Array.from(IMAGE_SUFFIXES).some((suffix) => file.name.toLowerCase().endsWith(suffix));
}

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), max);
}

const BATCH_NAME_LIST_SUFFIXES = [".txt", ".csv", ".xlsx", ".xlsm"];

const PHOTO_ROSTER_ENGINE_LABELS: Record<string, string> = {
  amap: "高德",
  baidu_map: "百度地图",
  baidu: "百度",
  "360": "360",
  sogou: "搜狗",
  shenma: "神马",
  bing: "必应",
  locality: "名称兜底",
};
const BATCH_TIME_TOKEN_TEMPLATE = "YYYY年MM月DD日 HH:mm";

function formatBatchTimeText(value: Date, pattern: string) {
  const template = (pattern || "").trim() || BATCH_TIME_TOKEN_TEMPLATE;
  const replacements: Array<[string, string]> = [
    ["YYYY", String(value.getFullYear())],
    ["YY", `${value.getFullYear()}`.slice(-2)],
    ["MM", `${value.getMonth() + 1}`.padStart(2, "0")],
    ["DD", `${value.getDate()}`.padStart(2, "0")],
    ["HH", `${value.getHours()}`.padStart(2, "0")],
    ["mm", `${value.getMinutes()}`.padStart(2, "0")],
    ["ss", `${value.getSeconds()}`.padStart(2, "0")],
    ["M", String(value.getMonth() + 1)],
    ["D", String(value.getDate())],
    ["H", String(value.getHours())],
  ];
  return replacements.reduce((result, [token, replacement]) => result.split(token).join(replacement), template);
}

function stripBatchClockTokens(pattern: string) {
  const stripped = (pattern || "")
    .replace(/\s*H{1,2}[:：]m{1,2}(?:[:：]s{1,2})?/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return stripped || "YYYY年MM月DD日";
}

function buildBatchTimeSampleText(startDate: string, pattern: string, showClock: boolean) {
  const parsed = new Date(`${startDate || ""}T10:30:00`);
  const sample = Number.isNaN(parsed.getTime()) ? new Date() : parsed;
  return formatBatchTimeText(sample, showClock ? pattern : stripBatchClockTokens(pattern));
}

function getBatchMaterialScaleFactor(slot: BatchWatermarkMaterialSlot) {
  return clamp(1 + (slot.scale || 0) / 100, 0, 3);
}

function computeBatchMaterialHeight(
  widthRatio: number,
  _orientation: "landscape" | "portrait",
  naturalWidth: number,
  naturalHeight: number
) {
  const aspect = naturalHeight / Math.max(1, naturalWidth);
  // 水印尺寸统一以照片短边为基准，宽高比按素材原始比例换算
  return clamp(widthRatio * aspect, 0.01, 2);
}

function formatWatermarkFontLabel(font: WatermarkFontOption) {
  const style = font.style.trim();
  if (!style || /^(regular|normal|book)$/i.test(style)) return font.name;
  return `${font.name} ${style}`;
}

function buildDefaultBatchMaterialSlot(
  index: number,
  orientation: "landscape" | "portrait",
  naturalWidth: number,
  naturalHeight: number
): BatchWatermarkMaterialSlot {
  const width = orientation === "portrait" ? 0.3 : 0.2;
  const height = computeBatchMaterialHeight(width, orientation, naturalWidth, naturalHeight);
  if (orientation === "portrait") {
    return { x: 0.5 - width / 2, y: clamp(0.05 + index * 0.09, 0, 0.8), width, height, scale: 0 };
  }
  return { x: clamp(0.76 - index * 0.04, 0.02, 0.75), y: clamp(0.06 + index * 0.1, 0, 0.8), width, height, scale: 0 };
}

function buildDefaultBatchDateRange() {
  const now = new Date();
  const firstDay = new Date(now.getFullYear(), now.getMonth(), 1);
  const toInputValue = (value: Date) =>
    `${value.getFullYear()}-${`${value.getMonth() + 1}`.padStart(2, "0")}-${`${value.getDate()}`.padStart(2, "0")}`;
  return { start: toInputValue(firstDay), end: toInputValue(now) };
}

function getDefaultBatchTimeSlots() {
  return {
    landscape: { x: 0.04, y: 0.86, fontSize: 0.035 },
    portrait: { x: 0.05, y: 0.9, fontSize: 0.055 },
  };
}

const IMAGE_MIME_BY_SUFFIX: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".gif": "image/gif",
  ".bmp": "image/bmp",
};

function guessImageMime(fileName: string) {
  const dotIndex = (fileName || "").lastIndexOf(".");
  if (dotIndex < 0) return "image/png";
  return IMAGE_MIME_BY_SUFFIX[fileName.slice(dotIndex).toLowerCase()] || "image/png";
}

function readFileAsDataUrl(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(reader.error || new Error(`读取素材失败：${file.name}`));
    reader.readAsDataURL(file);
  });
}

async function dataUrlToFile(dataUrl: string, fileName: string, mime: string) {
  const response = await fetch(dataUrl);
  const blob = await response.blob();
  return new File([blob], fileName, { type: mime || blob.type || "image/png" });
}

function isBatchWatermarkTemplate(value: unknown): value is BatchWatermarkTemplate {
  if (!value || typeof value !== "object") return false;
  const template = value as BatchWatermarkTemplate;
  return (
    typeof template.id === "string" &&
    typeof template.name === "string" &&
    Array.isArray(template.materials)
  );
}

function normalizeBatchMaterialSlot(
  slot: BatchWatermarkMaterialSlot | undefined,
  fallback: BatchWatermarkMaterialSlot
): BatchWatermarkMaterialSlot {
  if (!slot || typeof slot !== "object") return { ...fallback };
  return {
    x: Number.isFinite(slot.x) ? slot.x : fallback.x,
    y: Number.isFinite(slot.y) ? slot.y : fallback.y,
    width: Number.isFinite(slot.width) ? slot.width : fallback.width,
    height: Number.isFinite(slot.height) ? slot.height : fallback.height,
    scale: Number.isFinite(slot.scale) ? slot.scale : fallback.scale,
  };
}

function getWeekdayLabel(dateText: string) {
  const normalized = (dateText || "").trim();
  if (!normalized) return "";
  const weekdayNames = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
  const candidate = normalized.replace(/\./g, "-").replace(/\//g, "-");
  const parsed = new Date(candidate);
  if (Number.isNaN(parsed.getTime())) {
    return "";
  }
  return weekdayNames[parsed.getDay()] || "";
}

function drawRoundedRect(ctx: CanvasRenderingContext2D, x: number, y: number, width: number, height: number, radius: number) {
  const r = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + width, y, x + width, y + height, r);
  ctx.arcTo(x + width, y + height, x, y + height, r);
  ctx.arcTo(x, y + height, x, y, r);
  ctx.arcTo(x, y, x + width, y, r);
  ctx.closePath();
}

function drawCheckMark(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  size: number,
  color: string,
  strokeWidth: number
) {
  ctx.beginPath();
  ctx.moveTo(x, y + size * 0.55);
  ctx.lineTo(x + size * 0.28, y + size * 0.82);
  ctx.lineTo(x + size, y);
  ctx.strokeStyle = color;
  ctx.lineWidth = strokeWidth;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.stroke();
}

function drawPinIcon(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  radius: number,
  stemHeight: number,
  stemWidth: number
) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(255,0,20,1)";
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(x, y + radius - 2);
  ctx.lineTo(x, y + radius + stemHeight);
  ctx.strokeStyle = "rgba(245,245,245,0.98)";
  ctx.lineWidth = stemWidth;
  ctx.lineCap = "round";
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(x - radius * 0.28, y - radius * 0.32, Math.max(2, radius * 0.18), 0, Math.PI * 2);
  ctx.fillStyle = "rgba(255,255,255,0.95)";
  ctx.fill();
}

function setCanvasFont(ctx: CanvasRenderingContext2D, fontSize: number, fontWeight: number) {
  ctx.font = `${fontWeight} ${fontSize}px ${CHECKIN_PREVIEW_FONT_FAMILY}`;
  ctx.textBaseline = "top";
}

function measureCanvasText(ctx: CanvasRenderingContext2D, text: string, fontSize: number, fontWeight: number) {
  setCanvasFont(ctx, fontSize, fontWeight);
  return ctx.measureText(text).width;
}

function measureCanvasTextMetrics(ctx: CanvasRenderingContext2D, text: string, fontSize: number, fontWeight: number) {
  setCanvasFont(ctx, fontSize, fontWeight);
  const metrics = ctx.measureText(text);
  const height =
    metrics.actualBoundingBoxAscent && metrics.actualBoundingBoxDescent
      ? metrics.actualBoundingBoxAscent + metrics.actualBoundingBoxDescent
      : fontSize;
  return {
    width: metrics.width,
    height,
  };
}

function measureMultilineText(
  ctx: CanvasRenderingContext2D,
  text: string,
  fontSize: number,
  fontWeight: number,
  lineHeight = fontSize
) {
  const lines = String(text ?? "").split("\n");
  const normalizedLines = lines.length > 0 ? lines : [""];
  const widths = normalizedLines.map((line) => measureCanvasText(ctx, line, fontSize, fontWeight));
  const firstLineMetrics = measureCanvasTextMetrics(ctx, normalizedLines[0] || "", fontSize, fontWeight);
  const height = normalizedLines.length <= 1 ? firstLineMetrics.height : firstLineMetrics.height + (normalizedLines.length - 1) * lineHeight;
  return {
    width: Math.max(...widths, 0),
    height,
    lineCount: normalizedLines.length,
  };
}

function wrapCanvasText(ctx: CanvasRenderingContext2D, text: string, fontSize: number, fontWeight: number, maxWidth: number) {
  const normalized = (text || "").trim();
  if (!normalized || maxWidth <= 0) return [normalized || ""];
  const lines: string[] = [];
  let current = "";
  for (const char of normalized) {
    const candidate = `${current}${char}`;
    const width = measureCanvasText(ctx, candidate, fontSize, fontWeight);
    if (current && width > maxWidth) {
      lines.push(current);
      current = char;
    } else {
      current = candidate;
    }
  }
  if (current) lines.push(current);
  return lines.length > 0 ? lines : [normalized];
}

function drawText(
  ctx: CanvasRenderingContext2D,
  text: string,
  x: number,
  y: number,
  options: {
    fontSize: number;
    fontWeight: number;
    color: string;
    shadowColor?: string;
    shadowWidth?: number;
    align?: CanvasTextAlign;
    lineHeight?: number;
  }
) {
  setCanvasFont(ctx, options.fontSize, options.fontWeight);
  ctx.textAlign = options.align || "left";
  const lines = String(text ?? "").split("\n");
  const lineHeight = options.lineHeight || options.fontSize;
  lines.forEach((line, index) => {
    const lineY = y + index * lineHeight;
    if (options.shadowColor && (options.shadowWidth || 0) > 0) {
      ctx.lineWidth = options.shadowWidth || 1;
      ctx.strokeStyle = options.shadowColor;
      ctx.strokeText(line, x, lineY);
    }
    ctx.fillStyle = options.color;
    ctx.fillText(line, x, lineY);
  });
}

function scaleTemplateElement(element: CheckinTemplateElement, scale: number, originX: number, originY: number): CheckinTemplateElement {
  if (!Number.isFinite(scale) || scale === 1) return element;
  const next = {
    ...element,
    x: originX + (element.x - originX) * scale,
    y: originY + (element.y - originY) * scale,
    width: element.width * scale,
    height: element.height * scale,
  };

  if (typeof element.fontSize === "number") {
    next.fontSize = Math.max(10, Math.round(element.fontSize * scale));
  }
  if (typeof element.lineHeight === "number") {
    next.lineHeight = Math.max(1, Math.round(element.lineHeight * scale));
  }
  if (typeof element.strokeWidth === "number") {
    next.strokeWidth = Math.max(1, Math.round(element.strokeWidth * scale));
  }
  if (typeof element.radius === "number") {
    next.radius = Math.max(0, Math.round(element.radius * scale));
  }
  if (next.kind === "check") {
    const side = Math.max(8, Math.min(next.width, next.height));
    next.width = side;
    next.height = side;
  }
  return next;
}

function getElementOverride(editorState: CheckinTemplateEditorState | undefined, elementId: string): CheckinElementOverride | undefined {
  return editorState?.elementOverrides?.[elementId];
}

function resolveOverrideText(editorState: CheckinTemplateEditorState | undefined, elementId: string, fallback: string) {
  const override = getElementOverride(editorState, elementId);
  return typeof override?.text === "string" ? override.text : fallback;
}

function isElementHidden(editorState: CheckinTemplateEditorState | undefined, elementId: string) {
  return editorState?.elementOverrides?.[elementId]?.hidden === true;
}

function resolveDesignOverrideValue(
  override: CheckinElementOverride | undefined,
  unit: number,
  designValue: number | undefined,
  absoluteValue: number | undefined
) {
  if (typeof designValue === "number" && Number.isFinite(designValue)) {
    return Math.max(1, Math.round(designValue * unit));
  }
  if (typeof absoluteValue === "number" && Number.isFinite(absoluteValue)) {
    return absoluteValue;
  }
  return undefined;
}

function resolveOverrideFontSize(editorState: CheckinTemplateEditorState | undefined, elementId: string, fallback: number, unit: number) {
  const override = getElementOverride(editorState, elementId);
  const resolved = resolveDesignOverrideValue(override, unit, override?.fontSizeDesign, override?.fontSize);
  return typeof resolved === "number" && Number.isFinite(resolved) && resolved > 1 ? resolved : fallback;
}

function applyElementOverride(
  ctx: CanvasRenderingContext2D,
  element: CheckinTemplateElement,
  editorState: CheckinTemplateEditorState | undefined,
  unit: number
): CheckinTemplateElement {
  const override = getElementOverride(editorState, element.id);
  if (!override) return element;
  const next = { ...element };
  const resolvedX = resolveDesignOverrideValue(override, unit, override.xDesign, override.x);
  const resolvedY = resolveDesignOverrideValue(override, unit, override.yDesign, override.y);
  if (typeof resolvedX === "number" && Number.isFinite(resolvedX)) next.x = resolvedX;
  if (typeof resolvedY === "number" && Number.isFinite(resolvedY)) next.y = resolvedY;
  if (element.kind !== "text") {
    const resolvedWidth = resolveDesignOverrideValue(override, unit, override.widthDesign, override.width);
    const resolvedHeight = resolveDesignOverrideValue(override, unit, override.heightDesign, override.height);
    if (typeof resolvedWidth === "number" && Number.isFinite(resolvedWidth) && resolvedWidth > 1) next.width = resolvedWidth;
    if (typeof resolvedHeight === "number" && Number.isFinite(resolvedHeight) && resolvedHeight > 1) next.height = resolvedHeight;
  }
  if (element.kind === "text") {
    const resolvedFontSize = resolveDesignOverrideValue(override, unit, override.fontSizeDesign, override.fontSize);
    if (typeof resolvedFontSize === "number" && Number.isFinite(resolvedFontSize) && resolvedFontSize > 1) {
      const ratio = next.fontSize ? resolvedFontSize / next.fontSize : 1;
      next.fontSize = resolvedFontSize;
      if (typeof next.lineHeight === "number" && Number.isFinite(next.lineHeight)) {
        next.lineHeight = Math.max(1, Math.round(next.lineHeight * ratio));
      }
    }
    if (typeof override.text === "string") next.text = override.text;
    if (typeof next.fontSize === "number" && Number.isFinite(next.fontSize)) {
      const metrics = measureMultilineText(
        ctx,
        next.text || "",
        next.fontSize,
        next.fontWeight || 400,
        next.lineHeight || next.fontSize
      );
      next.width = metrics.width;
      next.height = metrics.height;
    }
  }
  next.hidden = override.hidden === true;
  return next;
}

function buildPreviewItem({
  templateId,
  templateLabel,
  dateText,
  timeText,
  locationText,
  position,
}: {
  templateId: string;
  templateLabel: string;
  dateText: string;
  timeText: string;
  locationText: string;
  position?: CheckinTemplatePosition;
}): MediaPreviewItem {
  return {
    filename: "checkin-template-preview",
    preview_url: "",
    download_url: "",
    created_at: "",
    mode: "checkin_watermark",
    prompt: "",
    negative_prompt: "",
    ratio: "自由比例",
    width: 1080,
    height: 1440,
    saved_output_path: "",
    template_id: templateId,
    template_label: templateLabel,
    date_text: dateText,
    time_text: timeText,
    location_text: locationText,
    position_x: position?.x,
    position_y: position?.y,
  };
}

function sanitizeCheckinExportName(filename: string) {
  const stem = filename.replace(/\.[^.]+$/, "").trim() || "image";
  const sanitizedStem = stem.replace(/[<>:"/\\|?*\u0000-\u001F]/g, "_");
  return `${sanitizedStem}_checkin.png`;
}

function canvasToBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) {
        resolve(blob);
        return;
      }
      reject(new Error("导出水印图片失败"));
    }, "image/png");
  });
}

function loadImageFromFile(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const image = new Image();
    image.onload = () => {
      URL.revokeObjectURL(objectUrl);
      resolve(image);
    };
    image.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error(`读取图片失败：${file.name}`));
    };
    image.src = objectUrl;
  });
}

async function renderCheckinWatermarkFile({
  file,
  templateId,
  dateText,
  timeText,
  locationText,
  editorState,
}: {
  file: File;
  templateId: string;
  dateText: string;
  timeText: string;
  locationText: string;
  editorState?: CheckinTemplateEditorState;
}) {
  const image = await loadImageFromFile(file);
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, image.naturalWidth || image.width || 1);
  canvas.height = Math.max(1, image.naturalHeight || image.height || 1);

  const ctx = canvas.getContext("2d");
  if (!ctx) {
    throw new Error("初始化导出画布失败");
  }

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  renderCheckinTemplate(ctx, {
    templateId,
    dateText,
    timeText,
    locationText,
    layoutWidth: canvas.width,
    layoutHeight: canvas.height,
    displayOffsetX: 0,
    displayOffsetY: 0,
    scale: 1,
    editorState,
  });

  const blob = await canvasToBlob(canvas);
  return new File([blob], sanitizeCheckinExportName(file.name), {
    type: "image/png",
    lastModified: Date.now(),
  });
}

function renderTemplateElement(ctx: CanvasRenderingContext2D, element: CheckinTemplateElement) {
  if (element.kind === "rect") {
    drawRoundedRect(ctx, element.x, element.y, element.width, element.height, element.radius || 0);
    ctx.fillStyle = element.fill || "rgba(255,255,255,1)";
    ctx.fill();
    return;
  }

  if (element.kind === "check") {
    drawCheckMark(ctx, element.x, element.y, Math.min(element.width, element.height), element.strokeColor || "rgba(255,255,255,1)", element.strokeWidth || 2);
    return;
  }

  if (element.kind === "pin") {
    const radius = Math.max(2, Math.round(element.width / 2));
    const stemHeight = Math.max(2, Math.round(element.height - element.width));
    const stemWidth = Math.max(1, element.strokeWidth || Math.round(element.width * 0.18));
    drawPinIcon(ctx, element.x + element.width / 2, element.y + radius, radius, stemHeight, stemWidth);
    return;
  }

  drawText(ctx, element.text || "", element.x, element.y, {
    fontSize: element.fontSize || 16,
    fontWeight: element.fontWeight || 400,
    color: element.color || "rgba(255,255,255,1)",
    shadowColor: element.shadowColor,
    shadowWidth: element.shadowWidth,
    lineHeight: element.lineHeight,
  });
}

function buildPreviewElements(elements: CheckinTemplateElement[], displayOffsetX: number, displayOffsetY: number, scale: number): CheckinTemplatePreviewElement[] {
  return elements.map((element) => ({
    ...element,
    displayX: displayOffsetX + element.x * scale,
    displayY: displayOffsetY + element.y * scale,
    displayWidth: element.width * scale,
    displayHeight: element.height * scale,
  }));
}

function getElementsBounds(elements: CheckinTemplateElement[]) {
  if (elements.length === 0) {
    return { x: 0, y: 0, width: 0, height: 0 };
  }
  const minX = Math.min(...elements.map((element) => element.x));
  const minY = Math.min(...elements.map((element) => element.y));
  const maxX = Math.max(...elements.map((element) => element.x + element.width));
  const maxY = Math.max(...elements.map((element) => element.y + element.height));
  return {
    x: minX,
    y: minY,
    width: maxX - minX,
    height: maxY - minY,
  };
}

function translateTemplateElements(elements: CheckinTemplateElement[], dx: number, dy: number): CheckinTemplateElement[] {
  if ((!dx && !dy) || elements.length === 0) return elements;
  return elements.map((element) => ({
    ...element,
    x: element.x + dx,
    y: element.y + dy,
  }));
}

function renderCheckinTemplate(
  ctx: CanvasRenderingContext2D,
  {
    templateId,
    dateText,
    timeText,
    locationText,
    layoutWidth,
    layoutHeight,
    displayOffsetX,
    displayOffsetY,
    scale,
    editorState,
  }: {
    templateId: string;
    dateText: string;
    timeText: string;
    locationText: string;
    layoutWidth: number;
    layoutHeight: number;
    displayOffsetX: number;
    displayOffsetY: number;
    scale: number;
    editorState?: CheckinTemplateEditorState;
  }
): WatermarkBounds {
  const unit = getCheckinTemplateUnit(layoutWidth, layoutHeight);
  const locationValue = (locationText || "").trim() || "定位地点未填写";
  const dateValue = (dateText || "").trim() || "2026-08-03";
  const timeValue = (timeText || "").trim() || "09:00";
  const weekdayValue = getWeekdayLabel(dateValue);
  const dateDisplayDot = dateValue.replace(/[-/]/g, ".");
  const position = editorState?.position;
  const shouldLockAsGroup = Boolean(editorState?.styleLocked);

  const createTextElement = ({
    id,
    label,
    defaultText,
    x,
    y,
    fontSize,
    fontWeight,
    color,
    shadowColor,
    shadowWidth,
    lineHeight,
  }: {
    id: string;
    label: string;
    defaultText: string;
    x: number;
    y: number;
    fontSize: number;
    fontWeight: number;
    color: string;
    shadowColor?: string;
    shadowWidth?: number;
    lineHeight?: number;
  }) => {
    const resolvedText = resolveOverrideText(editorState, id, defaultText);
    const resolvedFontSize = resolveOverrideFontSize(editorState, id, fontSize, unit);
    const resolvedLineHeight = typeof lineHeight === "number" ? Math.max(1, Math.round(resolvedFontSize + (lineHeight - fontSize))) : resolvedFontSize;
    const metrics = measureMultilineText(ctx, resolvedText, resolvedFontSize, fontWeight, resolvedLineHeight);
    return applyElementOverride(
      ctx,
      {
        id,
        label,
        kind: "text",
        x,
        y,
        width: metrics.width,
        height: metrics.height,
        text: resolvedText,
        fontSize: resolvedFontSize,
        fontWeight,
        color,
        shadowColor,
        shadowWidth,
        lineHeight: resolvedLineHeight,
      },
      editorState,
      unit
    );
  };

  const createRectElement = (id: string, label: string, x: number, y: number, width: number, height: number, fill: string, radius = 0) =>
    applyElementOverride(ctx, { id, label, kind: "rect", x, y, width, height, fill, radius }, editorState, unit);

  const createCheckElement = (id: string, label: string, x: number, y: number, size: number, strokeColor: string, strokeWidth: number) =>
    applyElementOverride(ctx, { id, label, kind: "check", x, y, width: size, height: size, strokeColor, strokeWidth }, editorState, unit);

  const createPinElement = (id: string, label: string, x: number, y: number, width: number, height: number, strokeWidth: number) =>
    applyElementOverride(ctx, { id, label, kind: "pin", x, y, width, height, strokeWidth }, editorState, unit);

  const getOrigin = (defaultX: number, defaultY: number, groupWidth: number, groupHeight: number) => ({
    x:
      !shouldLockAsGroup && typeof position?.x === "number" && Number.isFinite(position.x)
        ? clamp(position.x * layoutWidth, 0, Math.max(0, layoutWidth - groupWidth))
        : defaultX,
    y:
      !shouldLockAsGroup && typeof position?.y === "number" && Number.isFinite(position.y)
        ? clamp(position.y * layoutHeight, 0, Math.max(0, layoutHeight - groupHeight))
        : defaultY,
  });

  let elements: CheckinTemplateElement[] = [];
  let defaultPosition: CheckinTemplatePosition = { x: 0, y: 0 };

  if (templateId === "template_a") {
    const spec = CHECKIN_TEMPLATE_LAYOUTS.template_a;
    const badgeText = resolveOverrideText(editorState, "badge_text", "打卡");
    const badgeFont = resolveOverrideFontSize(editorState, "badge_text", scaleDesignValue(spec.topFont, unit, 18), unit);
    const timeFont = resolveOverrideFontSize(editorState, "time_text", scaleDesignValue(spec.timeFont, unit, 32), unit);
    const bodyFont = resolveOverrideFontSize(editorState, "location_text", scaleDesignValue(spec.bodyFont, unit, 15), unit);
    const dateFont = resolveOverrideFontSize(editorState, "date_text", scaleDesignValue(spec.dateFont, unit, 13), unit);
    const topPadY = scaleDesignValue(spec.topPadY, unit, 4);
    const innerGap = scaleDesignValue(spec.innerGap, unit, 6);
    const badgeInset = scaleDesignValue(spec.badgeInset, unit, 2);
    const badgePadX = scaleDesignValue(spec.badgePadX, unit, 6);
    const timeRightPad = scaleDesignValue(spec.timeRightPad, unit, 8);
    const badgeMetrics = measureMultilineText(ctx, badgeText, badgeFont, 700, badgeFont);
    const timeMetrics = measureMultilineText(ctx, resolveOverrideText(editorState, "time_text", timeValue), timeFont, 700, timeFont);
    const locationMetrics = measureMultilineText(ctx, resolveOverrideText(editorState, "location_text", locationValue), bodyFont, 400, bodyFont);
    const dateMetrics = measureMultilineText(ctx, resolveOverrideText(editorState, "date_text", `${dateDisplayDot} ${weekdayValue}`.trim()), dateFont, 400, dateFont);
    const topHeight = Math.max(badgeMetrics.height, timeMetrics.height) + topPadY * 2;
    const badgeWidth = badgeMetrics.width + badgePadX * 2 + badgeInset * 2;
    const topWidth = badgeWidth + innerGap + timeMetrics.width + timeRightPad;
    const lineWidth = scaleDesignValue(spec.lineWidth, unit, 3);
    const textGap = scaleDesignValue(spec.textGap, unit, 4);
    const lineHeight = locationMetrics.height + dateMetrics.height + textGap + 2;
    const infoOffsetX = scaleDesignValue(spec.infoOffsetX, unit, 8);
    const infoWidth = lineWidth + infoOffsetX + Math.max(locationMetrics.width, dateMetrics.width);
    const groupWidth = Math.max(topWidth, infoWidth);
    const infoGapY = scaleDesignValue(spec.infoGapY, unit, 6);
    const groupHeight = topHeight + infoGapY + lineHeight;
    const origin = getOrigin(scaleDesignValue(spec.defaultX, unit, 18), scaleDesignValue(spec.defaultY, unit, 18), groupWidth, groupHeight);
    defaultPosition = { x: origin.x / layoutWidth, y: origin.y / layoutHeight };

    elements = [
      createRectElement("top_card", "顶层白卡", origin.x, origin.y, topWidth, topHeight, "rgba(255,255,255,0.96)", scaleDesignValue(spec.topRadius, unit, 4)),
      createRectElement("badge_card", "打卡黄块", origin.x + badgeInset, origin.y + badgeInset, badgeWidth - badgeInset * 2, topHeight - badgeInset * 2, "rgba(247,182,18,1)", scaleDesignValue(spec.badgeRadius, unit, 4)),
      createTextElement({
        id: "badge_text",
        label: "打卡文字",
        defaultText: "打卡",
        x: origin.x + badgeInset + badgePadX,
        y: origin.y + (topHeight - badgeMetrics.height) / 2 + scaleDesignValue(spec.badgeTextOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.topFont, unit, 18),
        fontWeight: 700,
        color: "rgba(18,12,0,1)",
      }),
      createTextElement({
        id: "time_text",
        label: "时间文字",
        defaultText: timeValue,
        x: origin.x + badgeWidth + innerGap,
        y: origin.y + (topHeight - timeMetrics.height) / 2 + scaleDesignValue(spec.timeTextOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.timeFont, unit, 32),
        fontWeight: 700,
        color: "rgba(28,28,28,1)",
      }),
      createRectElement("info_line", "竖线", origin.x + 2, origin.y + topHeight + infoGapY + 2, lineWidth, lineHeight, "rgba(255,187,17,1)", scaleDesignValue(spec.lineRadius, unit, 2)),
      createTextElement({
        id: "location_text",
        label: "地点文字",
        defaultText: locationValue,
        x: origin.x + lineWidth + infoOffsetX,
        y: origin.y + topHeight + infoGapY + scaleDesignValue(spec.locationOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.bodyFont, unit, 15),
        fontWeight: 400,
        color: "rgba(255,255,255,0.98)",
      }),
      createTextElement({
        id: "date_text",
        label: "日期文字",
        defaultText: `${dateDisplayDot} ${weekdayValue}`.trim(),
        x: origin.x + lineWidth + infoOffsetX,
        y: origin.y + topHeight + infoGapY + locationMetrics.height + textGap + scaleDesignValue(spec.dateOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.dateFont, unit, 13),
        fontWeight: 400,
        color: "rgba(236,236,236,0.92)",
      }),
    ];
  } else if (templateId === "template_b") {
    const spec = CHECKIN_TEMPLATE_LAYOUTS.template_b;
    const labelText = resolveOverrideText(editorState, "label_text", "打卡");
    const topFont = resolveOverrideFontSize(editorState, "label_text", scaleDesignValue(spec.topFont, unit, 16), unit);
    const timeFont = resolveOverrideFontSize(editorState, "time_text", scaleDesignValue(spec.timeFont, unit, 24), unit);
    const dateFont = resolveOverrideFontSize(editorState, "date_text", scaleDesignValue(spec.dateFont, unit, 16), unit);
    const bodyFont = resolveOverrideFontSize(editorState, "location_text", scaleDesignValue(spec.bodyFont, unit, 16), unit);
    const topPadY = scaleDesignValue(spec.topPadY, unit, 4);
    const checkSize = scaleDesignValue(spec.checkSize, unit, 14);
    const checkStroke = scaleDesignValue(spec.checkStroke, unit, 3);
    const checkGap = scaleDesignValue(spec.checkGap, unit, 6);
    const chipPadLeft = scaleDesignValue(spec.chipPadLeft, unit, 10);
    const chipPadRight = scaleDesignValue(spec.chipPadRight, unit, 10);
    const timeRightPad = scaleDesignValue(spec.timeRightPad, unit, 10);
    const topHeight = Math.max(topFont, timeFont) + topPadY * 2;
    const labelWidth = measureCanvasText(ctx, labelText, topFont, 700);
    const timeWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "time_text", timeValue), timeFont, 400);
    const chipWidth = chipPadLeft + checkSize + checkGap + labelWidth + chipPadRight;
    const topWidth = chipWidth + timeWidth + timeRightPad * 2;
    const locationLines = wrapCanvasText(ctx, resolveOverrideText(editorState, "location_text", locationValue), bodyFont, 400, scaleDesignValue(spec.wrapWidth, unit, 160));
    const locationTextBlock = locationLines.join("\n");
    const locationLineHeight = bodyFont + scaleDesignValue(spec.locationLineGap, unit, 1);
    const locationMetrics = measureMultilineText(ctx, locationTextBlock, bodyFont, 400, locationLineHeight);
    const dateText = resolveOverrideText(editorState, "date_text", `${dateDisplayDot} ${weekdayValue}`.trim());
    const groupWidth = Math.max(topWidth, measureCanvasText(ctx, dateText, dateFont, 400), locationMetrics.width);
    const lineGap = scaleDesignValue(spec.lineGap, unit, 6);
    const dateGap = scaleDesignValue(spec.dateGap, unit, 2);
    const groupHeight = topHeight + lineGap + dateFont + dateGap + locationMetrics.height;
    const origin = getOrigin(scaleDesignValue(spec.defaultX, unit, 18), scaleDesignValue(spec.defaultY, unit, 18), groupWidth, groupHeight);
    defaultPosition = { x: origin.x / layoutWidth, y: origin.y / layoutHeight };

    elements = [
      createRectElement("top_card", "顶层白卡", origin.x, origin.y, topWidth, topHeight, "rgba(255,255,255,0.96)", scaleDesignValue(spec.topRadius, unit, 4)),
      createRectElement("chip_card", "绿色标签", origin.x + scaleDesignValue(spec.chipInset, unit, 2), origin.y + scaleDesignValue(spec.chipInset, unit, 2), chipWidth - scaleDesignValue(spec.chipInset, unit, 2) * 2, topHeight - scaleDesignValue(spec.chipInset, unit, 2) * 2, "rgba(25,193,171,1)", scaleDesignValue(spec.chipRadius, unit, 4)),
      createCheckElement("check_mark", "勾选图标", origin.x + chipPadLeft, origin.y + (topHeight - checkSize) / 2 + scaleDesignValue(2, unit, 1), checkSize, "rgba(255,255,255,1)", checkStroke),
      createTextElement({
        id: "label_text",
        label: "标签文字",
        defaultText: "打卡",
        x: origin.x + chipPadLeft + checkSize + checkGap,
        y: origin.y + (topHeight - topFont) / 2 - 4,
        fontSize: scaleDesignValue(spec.topFont, unit, 16),
        fontWeight: 700,
        color: "rgba(255,255,255,1)",
      }),
      createTextElement({
        id: "time_text",
        label: "时间文字",
        defaultText: timeValue,
        x: origin.x + topWidth - timeRightPad - timeWidth,
        y: origin.y + (topHeight - timeFont) / 2 - 6,
        fontSize: scaleDesignValue(spec.timeFont, unit, 24),
        fontWeight: 400,
        color: "rgba(19,194,173,1)",
      }),
      createTextElement({
        id: "date_text",
        label: "日期文字",
        defaultText: `${dateDisplayDot} ${weekdayValue}`.trim(),
        x: origin.x,
        y: origin.y + topHeight + lineGap,
        fontSize: scaleDesignValue(spec.dateFont, unit, 16),
        fontWeight: 400,
        color: "rgba(248,248,248,0.98)",
      }),
      createTextElement({
        id: "location_text",
        label: "地点文字",
        defaultText: locationTextBlock,
        x: origin.x,
        y: origin.y + topHeight + lineGap + dateFont + dateGap,
        fontSize: scaleDesignValue(spec.bodyFont, unit, 16),
        fontWeight: 400,
        color: "rgba(248,248,248,0.98)",
        lineHeight: locationLineHeight,
      }),
    ];
  } else if (templateId === "template_c") {
    const spec = CHECKIN_TEMPLATE_LAYOUTS.template_c;
    const timeFont = resolveOverrideFontSize(editorState, "time_text", scaleDesignValue(spec.timeFont, unit, 36), unit);
    const dateFont = resolveOverrideFontSize(editorState, "date_text", scaleDesignValue(spec.dateFont, unit, 18), unit);
    const locationFont = resolveOverrideFontSize(editorState, "location_text", scaleDesignValue(spec.locationFont, unit, 18), unit);
    const locationLines = wrapCanvasText(ctx, resolveOverrideText(editorState, "location_text", locationValue), locationFont, 400, scaleDesignValue(spec.wrapWidth, unit, 180));
    const locationLineHeight = locationFont + scaleDesignValue(spec.locationLineGap, unit, 2);
    const locationMetrics = measureMultilineText(ctx, locationLines.join("\n"), locationFont, 400, locationLineHeight);
    const timeWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "time_text", timeValue), timeFont, 700);
    const dateWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "date_text", `${dateDisplayDot} ${weekdayValue}`.trim()), dateFont, 400);
    const lineWidth = scaleDesignValue(spec.lineWidth, unit, 3);
    const lineGap = scaleDesignValue(spec.lineGap, unit, 6);
    const dateGap = scaleDesignValue(spec.dateGap, unit, 2);
    const groupWidth = Math.max(timeWidth, dateWidth + lineWidth + lineGap, locationMetrics.width + lineWidth + lineGap);
    const groupHeight = timeFont + lineGap + dateFont + dateGap + locationMetrics.height;
    const origin = getOrigin(scaleDesignValue(spec.defaultX, unit, 18), scaleDesignValue(spec.defaultY, unit, 60), groupWidth, groupHeight);
    defaultPosition = { x: origin.x / layoutWidth, y: origin.y / layoutHeight };

    elements = [
      createTextElement({
        id: "time_text",
        label: "时间文字",
        defaultText: timeValue,
        x: origin.x,
        y: origin.y + scaleDesignValue(spec.timeOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.timeFont, unit, 36),
        fontWeight: 700,
        color: "rgba(255,255,255,0.99)",
        shadowColor: "rgba(0,0,0,0.24)",
        shadowWidth: 1,
      }),
      createRectElement("accent_line", "蓝色竖线", origin.x + scaleDesignValue(spec.lineOffsetX, unit, 1), origin.y + timeFont + lineGap + scaleDesignValue(spec.lineOffsetY, unit, 2), lineWidth, dateFont + dateGap + locationMetrics.height, "rgba(0,170,255,1)", scaleDesignValue(spec.lineRadius, unit, 2)),
      createTextElement({
        id: "date_text",
        label: "日期文字",
        defaultText: `${dateDisplayDot} ${weekdayValue}`.trim(),
        x: origin.x + lineWidth + lineGap,
        y: origin.y + timeFont + lineGap,
        fontSize: scaleDesignValue(spec.dateFont, unit, 18),
        fontWeight: 400,
        color: "rgba(245,245,245,0.98)",
        shadowColor: "rgba(0,0,0,0.28)",
        shadowWidth: 1,
      }),
      createTextElement({
        id: "location_text",
        label: "地点文字",
        defaultText: locationLines.join("\n"),
        x: origin.x + lineWidth + lineGap,
        y: origin.y + timeFont + lineGap + dateFont + dateGap,
        fontSize: scaleDesignValue(spec.locationFont, unit, 18),
        fontWeight: 400,
        color: "rgba(245,245,245,0.98)",
        shadowColor: "rgba(0,0,0,0.24)",
        shadowWidth: 1,
        lineHeight: locationLineHeight,
      }),
    ];
  } else if (templateId === "template_d") {
    const spec = CHECKIN_TEMPLATE_LAYOUTS.template_d;
    const timeFont = resolveOverrideFontSize(editorState, "time_text", scaleDesignValue(spec.timeFont, unit, 32), unit);
    const dateFont = resolveOverrideFontSize(editorState, "date_text", scaleDesignValue(spec.dateFont, unit, 16), unit);
    const locationFont = resolveOverrideFontSize(editorState, "location_text", scaleDesignValue(spec.locationFont, unit, 16), unit);
    const badgeFont = resolveOverrideFontSize(editorState, "badge_top_text", scaleDesignValue(spec.badgeFont, unit, 16), unit);
    const locationLines = wrapCanvasText(ctx, resolveOverrideText(editorState, "location_text", locationValue), locationFont, 400, scaleDesignValue(spec.wrapWidth, unit, 180));
    const locationLineHeight = locationFont + scaleDesignValue(spec.locationLineGap, unit, 1);
    const locationMetrics = measureMultilineText(ctx, locationLines.join("\n"), locationFont, 400, locationLineHeight);
    const timeWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "time_text", timeValue), timeFont, 700);
    const dateWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "date_text", `${dateDisplayDot} ${weekdayValue}`.trim()), dateFont, 400);
    const badgeSide = scaleDesignValue(spec.badgeSide, unit, 20);
    const infoGapX = scaleDesignValue(spec.infoGapX, unit, 6);
    const infoGapY = scaleDesignValue(spec.infoGapY, unit, 4);
    const lineGap = scaleDesignValue(spec.lineGap, unit, 2);
    const groupWidth = Math.max(timeWidth, badgeSide + infoGapX + Math.max(dateWidth, locationMetrics.width));
    const groupHeight = timeFont + infoGapY + Math.max(badgeSide, dateFont + lineGap + locationMetrics.height);
    const origin = getOrigin(scaleDesignValue(spec.defaultX, unit, 18), scaleDesignValue(spec.defaultY, unit, 18), groupWidth, groupHeight);
    defaultPosition = { x: origin.x / layoutWidth, y: origin.y / layoutHeight };
    const infoY = origin.y + timeFont + infoGapY;
    const infoX = origin.x + badgeSide + infoGapX;

    elements = [
      createTextElement({
        id: "time_text",
        label: "时间文字",
        defaultText: timeValue,
        x: origin.x,
        y: origin.y + scaleDesignValue(spec.timeOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.timeFont, unit, 32),
        fontWeight: 700,
        color: "rgba(255,255,255,0.99)",
        shadowColor: "rgba(0,0,0,0.3)",
        shadowWidth: 1,
      }),
      createRectElement("badge_card", "红色卡片", origin.x, infoY, badgeSide, badgeSide, "rgba(255,36,36,1)", scaleDesignValue(spec.badgeRadius, unit, 4)),
      createTextElement({
        id: "badge_top_text",
        label: "上行标签",
        defaultText: "打",
        x: origin.x + badgeSide * 0.2,
        y: infoY + badgeSide * 0.08,
        fontSize: scaleDesignValue(spec.badgeFont, unit, 16),
        fontWeight: 700,
        color: "rgba(255,255,255,1)",
      }),
      createTextElement({
        id: "badge_bottom_text",
        label: "下行标签",
        defaultText: "卡",
        x: origin.x + badgeSide * 0.2,
        y: infoY + badgeSide * 0.48,
        fontSize: scaleDesignValue(spec.badgeFont, unit, 16),
        fontWeight: 700,
        color: "rgba(255,255,255,1)",
      }),
      createTextElement({
        id: "date_text",
        label: "日期文字",
        defaultText: `${dateDisplayDot} ${weekdayValue}`.trim(),
        x: infoX,
        y: infoY,
        fontSize: scaleDesignValue(spec.dateFont, unit, 16),
        fontWeight: 400,
        color: "rgba(245,245,245,0.98)",
        shadowColor: "rgba(0,0,0,0.28)",
        shadowWidth: 1,
      }),
      createTextElement({
        id: "location_text",
        label: "地点文字",
        defaultText: locationLines.join("\n"),
        x: infoX,
        y: infoY + dateFont + lineGap,
        fontSize: scaleDesignValue(spec.locationFont, unit, 16),
        fontWeight: 400,
        color: "rgba(245,245,245,0.98)",
        shadowColor: "rgba(0,0,0,0.28)",
        shadowWidth: 1,
        lineHeight: locationLineHeight,
      }),
    ];
  } else if (templateId === "template_e") {
    const spec = CHECKIN_TEMPLATE_LAYOUTS.template_e;
    const timeFont = resolveOverrideFontSize(editorState, "time_text", scaleDesignValue(spec.timeFont, unit, 32), unit);
    const infoFont = resolveOverrideFontSize(editorState, "date_text", scaleDesignValue(spec.infoFont, unit, 16), unit);
    const dateLineText = resolveOverrideText(editorState, "date_text", `${dateDisplayDot} ${weekdayValue}`.trim());
    const locationLineText = resolveOverrideText(editorState, "location_text", locationValue);
    const timeWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "time_text", timeValue), timeFont, 700);
    const dateWidth = measureCanvasText(ctx, dateLineText, infoFont, 400);
    const locationWidth = measureCanvasText(ctx, locationLineText, infoFont, 400);
    const pinRadius = scaleDesignValue(spec.pinRadius, unit, 5);
    const pinStemHeight = scaleDesignValue(spec.pinStemHeight, unit, 8);
    const pinGapLeft = scaleDesignValue(spec.pinGapLeft, unit, 8);
    const pinGapRight = scaleDesignValue(spec.pinGapRight, unit, 12);
    const infoWidth = dateWidth + pinGapLeft + pinRadius * 2 + pinGapRight + locationWidth;
    const groupWidth = Math.max(timeWidth, infoWidth);
    const groupHeight = timeFont + infoFont + pinStemHeight + scaleDesignValue(spec.infoGapY, unit, 6);
    const origin = getOrigin(Math.max(scaleDesignValue(24, unit, 12), (layoutWidth - groupWidth) / 2), scaleDesignValue(spec.defaultY, unit, 40), groupWidth, groupHeight);
    defaultPosition = { x: origin.x / layoutWidth, y: origin.y / layoutHeight };
    const lineX = origin.x + (groupWidth - infoWidth) / 2;
    const lineY = origin.y + timeFont + scaleDesignValue(spec.infoGapY, unit, 4);

    elements = [
      createTextElement({
        id: "time_text",
        label: "时间文字",
        defaultText: timeValue,
        x: origin.x + (groupWidth - timeWidth) / 2,
        y: origin.y,
        fontSize: scaleDesignValue(spec.timeFont, unit, 32),
        fontWeight: 700,
        color: "rgba(255,255,255,0.98)",
        shadowColor: "rgba(0,0,0,0.28)",
        shadowWidth: 1,
      }),
      createTextElement({
        id: "date_text",
        label: "日期文字",
        defaultText: `${dateDisplayDot} ${weekdayValue}`.trim(),
        x: lineX,
        y: lineY,
        fontSize: scaleDesignValue(spec.infoFont, unit, 16),
        fontWeight: 400,
        color: "rgba(245,245,245,0.96)",
        shadowColor: "rgba(0,0,0,0.28)",
        shadowWidth: 1,
      }),
      createPinElement("pin_icon", "定位图标", lineX + dateWidth + pinGapLeft, lineY, pinRadius * 2, pinRadius * 2 + pinStemHeight, scaleDesignValue(spec.pinStemWidth, unit, 2)),
      createTextElement({
        id: "location_text",
        label: "地点文字",
        defaultText: locationValue,
        x: lineX + dateWidth + pinGapLeft + pinRadius * 2 + pinGapRight,
        y: lineY,
        fontSize: scaleDesignValue(spec.infoFont, unit, 16),
        fontWeight: 400,
        color: "rgba(245,245,245,0.96)",
        shadowColor: "rgba(0,0,0,0.28)",
        shadowWidth: 1,
      }),
    ];
  } else {
    const spec = CHECKIN_TEMPLATE_LAYOUTS.template_f;
    const titleFont = resolveOverrideFontSize(editorState, "title_text", scaleDesignValue(spec.titleFont, unit, 16), unit);
    const timeFont = resolveOverrideFontSize(editorState, "time_text", scaleDesignValue(spec.timeFont, unit, 24), unit);
    const bodyFont = resolveOverrideFontSize(editorState, "date_text", scaleDesignValue(spec.bodyFont, unit, 16), unit);
    const titlePaddingX = scaleDesignValue(spec.titlePaddingX, unit, 6);
    const titlePaddingY = scaleDesignValue(spec.titlePaddingY, unit, 4);
    const timePaddingX = scaleDesignValue(spec.timePaddingX, unit, 8);
    const timePaddingY = scaleDesignValue(spec.timePaddingY, unit, 4);
    const titleWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "title_text", "打卡记录"), titleFont, 700);
    const timeWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "time_text", timeValue), timeFont, 700);
    const dateWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "date_text", `${dateDisplayDot} ${weekdayValue}`.trim()), bodyFont, 400);
    const locationWidth = measureCanvasText(ctx, resolveOverrideText(editorState, "location_text", locationValue), bodyFont, 400);
    const titleBoxWidth = titleWidth + titlePaddingX * 2;
    const titleBoxHeight = titleFont + titlePaddingY * 2;
    const timeBoxWidth = timeWidth + timePaddingX * 2;
    const timeBoxHeight = timeFont + timePaddingY * 2;
    const blockWidth = Math.max(titleBoxWidth, timeBoxWidth);
    const infoGapY = scaleDesignValue(spec.infoGapY, unit, 4);
    const locationGapY = scaleDesignValue(spec.locationGapY, unit, 4);
    const groupWidth = Math.max(blockWidth, dateWidth, locationWidth);
    const groupHeight = titleBoxHeight + scaleDesignValue(spec.blockGapY, unit, 3) + timeBoxHeight + infoGapY + bodyFont + locationGapY + bodyFont;
    const origin = getOrigin(scaleDesignValue(spec.defaultX, unit, 18), scaleDesignValue(spec.defaultY, unit, 18), groupWidth, groupHeight);
    defaultPosition = { x: origin.x / layoutWidth, y: origin.y / layoutHeight };

    elements = [
      createRectElement("title_card", "蓝色标题块", origin.x, origin.y, blockWidth, titleBoxHeight, "rgba(44,172,255,0.94)", scaleDesignValue(spec.titleRadius, unit, 4)),
      createTextElement({
        id: "title_text",
        label: "标题文字",
        defaultText: "打卡记录",
        x: origin.x + titlePaddingX,
        y: origin.y + titlePaddingY + scaleDesignValue(spec.titleOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.titleFont, unit, 16),
        fontWeight: 700,
        color: "rgba(255,255,255,1)",
      }),
      createRectElement("time_card", "时间白卡", origin.x, origin.y + titleBoxHeight + scaleDesignValue(spec.blockGapY, unit, 3), blockWidth, timeBoxHeight, "rgba(255,255,255,0.96)", scaleDesignValue(spec.timeRadius, unit, 4)),
      createTextElement({
        id: "time_text",
        label: "时间文字",
        defaultText: timeValue,
        x: origin.x + timePaddingX,
        y: origin.y + titleBoxHeight + scaleDesignValue(spec.blockGapY, unit, 3) + timePaddingY + scaleDesignValue(spec.timeOffsetY, unit, -8),
        fontSize: scaleDesignValue(spec.timeFont, unit, 24),
        fontWeight: 700,
        color: "rgba(34,34,34,1)",
      }),
      createTextElement({
        id: "date_text",
        label: "日期文字",
        defaultText: `${dateDisplayDot} ${weekdayValue}`.trim(),
        x: origin.x,
        y: origin.y + titleBoxHeight + scaleDesignValue(spec.blockGapY, unit, 3) + timeBoxHeight + infoGapY,
        fontSize: scaleDesignValue(spec.bodyFont, unit, 16),
        fontWeight: 400,
        color: "rgba(245,245,245,0.98)",
      }),
      createTextElement({
        id: "location_text",
        label: "地点文字",
        defaultText: locationValue,
        x: origin.x,
        y: origin.y + titleBoxHeight + scaleDesignValue(spec.blockGapY, unit, 3) + timeBoxHeight + infoGapY + bodyFont + locationGapY,
        fontSize: scaleDesignValue(spec.bodyFont, unit, 16),
        fontWeight: 400,
        color: "rgba(245,245,245,0.98)",
      }),
    ];
  }

  const groupScale = typeof editorState?.groupScale === "number" && Number.isFinite(editorState.groupScale) ? clamp(editorState.groupScale, 0.2, 3) : 1;
  const scaledElements =
    groupScale === 1
      ? elements
      : (() => {
          const sourceBounds = getElementsBounds(elements);
          return elements.map((element) => scaleTemplateElement(element, groupScale, sourceBounds.x, sourceBounds.y));
        })();
  const fittedElements = (() => {
    if (scaledElements.length === 0) return scaledElements;
    const scaledBounds = getElementsBounds(scaledElements);
    if (scaledBounds.width <= layoutWidth && scaledBounds.height <= layoutHeight) {
      return scaledElements;
    }
    const fitScale = Math.min(layoutWidth / Math.max(1, scaledBounds.width), layoutHeight / Math.max(1, scaledBounds.height), 1);
    if (fitScale >= 1) {
      return scaledElements;
    }
    return scaledElements.map((element) => scaleTemplateElement(element, fitScale, scaledBounds.x, scaledBounds.y));
  })();
  const translatedElements = (() => {
    if (fittedElements.length === 0) return fittedElements;
    const bounds = getElementsBounds(fittedElements);
    const targetX =
      shouldLockAsGroup && typeof position?.x === "number" && Number.isFinite(position.x)
        ? clamp(position.x * layoutWidth, 0, Math.max(0, layoutWidth - bounds.width))
        : clamp(bounds.x, 0, Math.max(0, layoutWidth - bounds.width));
    const targetY =
      shouldLockAsGroup && typeof position?.y === "number" && Number.isFinite(position.y)
        ? clamp(position.y * layoutHeight, 0, Math.max(0, layoutHeight - bounds.height))
        : clamp(bounds.y, 0, Math.max(0, layoutHeight - bounds.height));
    return translateTemplateElements(fittedElements, targetX - bounds.x, targetY - bounds.y);
  })();
  const constrainedElements = shouldLockAsGroup
    ? translatedElements
    : translatedElements.map((element) => {
    const next = { ...element };

    if (next.kind === "text" && typeof next.fontSize === "number" && (next.width > layoutWidth || next.height > layoutHeight)) {
      const ratio = Math.min(layoutWidth / Math.max(1, next.width), layoutHeight / Math.max(1, next.height), 1);
      if (ratio < 1) {
        next.fontSize = Math.max(10, Math.floor(next.fontSize * ratio));
        if (typeof next.lineHeight === "number") {
          next.lineHeight = Math.max(1, Math.floor(next.lineHeight * ratio));
        }
        const metrics = measureMultilineText(ctx, next.text || "", next.fontSize, next.fontWeight || 400, next.lineHeight || next.fontSize);
        next.width = metrics.width;
        next.height = metrics.height;
      }
    } else if (next.kind !== "text") {
      next.width = Math.min(next.width, layoutWidth);
      next.height = Math.min(next.height, layoutHeight);
      if (next.kind === "check") {
        const side = Math.min(next.width, next.height);
        next.width = side;
        next.height = side;
      }
    }

    next.x = clamp(next.x, 0, Math.max(0, layoutWidth - next.width));
    next.y = clamp(next.y, 0, Math.max(0, layoutHeight - next.height));
    return next;
  });
  const visibleElements = constrainedElements.filter((element) => !element.hidden);
  visibleElements.forEach((element) => renderTemplateElement(ctx, element));
  const naturalBounds = getElementsBounds(visibleElements);
  const previewElements = buildPreviewElements(constrainedElements, displayOffsetX, displayOffsetY, scale);
  const visiblePreviewElements = previewElements.filter((element) => !element.hidden);

  return {
    layoutWidth,
    layoutHeight,
    naturalX: naturalBounds.x,
    naturalY: naturalBounds.y,
    naturalWidth: naturalBounds.width,
    naturalHeight: naturalBounds.height,
    displayX: displayOffsetX + naturalBounds.x * scale,
    displayY: displayOffsetY + naturalBounds.y * scale,
    displayWidth: naturalBounds.width * scale,
    displayHeight: naturalBounds.height * scale,
    defaultPosition,
    elements: previewElements,
    visibleElements: visiblePreviewElements,
  };
}

function CheckinTemplateCanvas({
  imageUrl,
  templateId,
  dateText,
  timeText,
  locationText,
  editorState,
  styleLocked,
  selectedElementId,
  onTemplatePositionChange,
  onTemplateScaleChange,
  onElementOverrideChange,
  onRenderedElementsChange,
  onLayoutSizeChange,
  onSelectedElementChange,
}: {
  imageUrl: string;
  templateId: string;
  dateText: string;
  timeText: string;
  locationText: string;
  editorState?: CheckinTemplateEditorState;
  styleLocked: boolean;
  selectedElementId?: string;
  onTemplatePositionChange: (position: CheckinTemplatePosition) => void;
  onTemplateScaleChange: (scale: number) => void;
  onElementOverrideChange: (elementId: string, patch: CheckinElementOverride) => void;
  onRenderedElementsChange: (elements: CheckinTemplatePreviewElement[]) => void;
  onLayoutSizeChange: (size: { width: number; height: number }) => void;
  onSelectedElementChange: (elementId?: string) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const imageRef = useRef<HTMLImageElement | null>(null);
  const boundsRef = useRef<WatermarkBounds | null>(null);
  const dragStateRef = useRef<
    | {
        mode: "move_element" | "resize_element" | "move_group" | "resize_group";
        pointerId: number;
        elementId?: string;
        elementKind?: CheckinElementKind;
        startX: number;
        startY: number;
        originX: number;
        originY: number;
        originWidth: number;
        originHeight: number;
        originFontSize?: number;
        originGroupScale?: number;
        scale: number;
      }
    | null
  >(null);
  const [frameSize, setFrameSize] = useState({ width: 0, height: 0 });
  const [imageVersion, setImageVersion] = useState(0);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const updateSize = () => {
      const rect = element.getBoundingClientRect();
      setFrameSize({ width: Math.max(0, rect.width), height: Math.max(0, rect.height) });
    };
    updateSize();
    const observer = new ResizeObserver(() => updateSize());
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!imageUrl) {
      imageRef.current = null;
      setImageVersion((current) => current + 1);
      return;
    }
    const img = new Image();
    img.onload = () => {
      imageRef.current = img;
      setImageVersion((current) => current + 1);
    };
    img.src = imageUrl;
    return () => {
      imageRef.current = null;
    };
  }, [imageUrl]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || frameSize.width <= 0 || frameSize.height <= 0) return;

    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(frameSize.width * dpr));
    canvas.height = Math.max(1, Math.floor(frameSize.height * dpr));
    canvas.style.width = `${frameSize.width}px`;
    canvas.style.height = `${frameSize.height}px`;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, frameSize.width, frameSize.height);

    const placeholderWidth = 1080;
    const placeholderHeight = 1440;
    const layoutWidth = imageRef.current?.naturalWidth || placeholderWidth;
    const layoutHeight = imageRef.current?.naturalHeight || placeholderHeight;
    const usableWidth = Math.max(1, frameSize.width - 24);
    const usableHeight = Math.max(1, frameSize.height - 24);
    const scale = Math.min(usableWidth / layoutWidth, usableHeight / layoutHeight);
    const drawWidth = layoutWidth * scale;
    const drawHeight = layoutHeight * scale;
    const offsetX = (frameSize.width - drawWidth) / 2;
    const offsetY = (frameSize.height - drawHeight) / 2;

    if (imageRef.current) {
      ctx.drawImage(imageRef.current, offsetX, offsetY, drawWidth, drawHeight);
    } else {
      const gradient = ctx.createLinearGradient(offsetX, offsetY, offsetX + drawWidth, offsetY + drawHeight);
      gradient.addColorStop(0, "rgba(35,39,52,1)");
      gradient.addColorStop(1, "rgba(60,67,91,1)");
      ctx.fillStyle = gradient;
      drawRoundedRect(ctx, offsetX, offsetY, drawWidth, drawHeight, 18);
      ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,0.04)";
      ctx.fillRect(offsetX, offsetY, drawWidth, drawHeight);
    }

    ctx.save();
    ctx.translate(offsetX, offsetY);
    ctx.scale(scale, scale);
    const bounds = renderCheckinTemplate(ctx, {
      templateId,
      dateText,
      timeText,
      locationText,
      layoutWidth,
      layoutHeight,
      displayOffsetX: offsetX,
      displayOffsetY: offsetY,
      scale,
      editorState,
    });
    ctx.restore();

    const selectionBounds = styleLocked
      ? {
          displayX: bounds.displayX,
          displayY: bounds.displayY,
          displayWidth: bounds.displayWidth,
          displayHeight: bounds.displayHeight,
        }
      : bounds.visibleElements.find((element) => element.id === selectedElementId);
    if (selectionBounds) {
      ctx.save();
      ctx.strokeStyle = "rgba(168,85,247,0.95)";
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(selectionBounds.displayX, selectionBounds.displayY, selectionBounds.displayWidth, selectionBounds.displayHeight);
      ctx.setLineDash([]);
      const handleSize = 10;
      ctx.fillStyle = "rgba(168,85,247,1)";
      ctx.fillRect(
        selectionBounds.displayX + selectionBounds.displayWidth - handleSize / 2,
        selectionBounds.displayY + selectionBounds.displayHeight - handleSize / 2,
        handleSize,
        handleSize
      );
      ctx.restore();
    }

    boundsRef.current = bounds;
    onRenderedElementsChange(bounds.elements);
    onLayoutSizeChange({ width: layoutWidth, height: layoutHeight });
  }, [frameSize.width, frameSize.height, imageUrl, imageVersion, templateId, dateText, timeText, locationText, editorState, styleLocked, selectedElementId, onRenderedElementsChange, onLayoutSizeChange]);

  const findElementAtPoint = (x: number, y: number) => {
    const bounds = boundsRef.current;
    if (!bounds) return null;
    for (let index = bounds.visibleElements.length - 1; index >= 0; index -= 1) {
      const element = bounds.visibleElements[index];
      if (
        x >= element.displayX &&
        x <= element.displayX + element.displayWidth &&
        y >= element.displayY &&
        y <= element.displayY + element.displayHeight
      ) {
        return element;
      }
    }
    return null;
  };

  const handlePointerDown = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const bounds = boundsRef.current;
    if (!canvas || !bounds) return;
    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const activeBounds = styleLocked
      ? {
          id: "__group__",
          displayX: bounds.displayX,
          displayY: bounds.displayY,
          displayWidth: bounds.displayWidth,
          displayHeight: bounds.displayHeight,
          x: bounds.naturalX,
          y: bounds.naturalY,
          width: bounds.naturalWidth,
          height: bounds.naturalHeight,
          kind: undefined,
          fontSize: undefined,
        }
      : bounds.visibleElements.find((element) => element.id === selectedElementId);
    if (activeBounds) {
      const handleSize = 14;
      const handleLeft = activeBounds.displayX + activeBounds.displayWidth - handleSize;
      const handleTop = activeBounds.displayY + activeBounds.displayHeight - handleSize;
      if (x >= handleLeft && x <= handleLeft + handleSize && y >= handleTop && y <= handleTop + handleSize) {
        const activeScale = activeBounds.displayWidth / Math.max(1, activeBounds.width);
        dragStateRef.current = styleLocked
          ? {
              mode: "resize_group",
              pointerId: event.pointerId,
              startX: x,
              startY: y,
              originX: bounds.naturalX,
              originY: bounds.naturalY,
              originWidth: bounds.naturalWidth,
              originHeight: bounds.naturalHeight,
              originGroupScale:
                typeof editorState?.groupScale === "number" && Number.isFinite(editorState.groupScale) ? clamp(editorState.groupScale, 0.2, 3) : 1,
              scale: Number.isFinite(activeScale) && activeScale > 0 ? activeScale : 1,
            }
          : {
              mode: "resize_element",
              pointerId: event.pointerId,
              elementId: selectedElementId,
              elementKind: activeBounds.kind,
              startX: x,
              startY: y,
              originX: activeBounds.x,
              originY: activeBounds.y,
              originWidth: activeBounds.width,
              originHeight: activeBounds.height,
              originFontSize: activeBounds.fontSize,
              scale: Number.isFinite(activeScale) && activeScale > 0 ? activeScale : 1,
            };
        canvas.setPointerCapture(event.pointerId);
        return;
      }
    }

    if (styleLocked) {
      if (
        x >= bounds.displayX &&
        x <= bounds.displayX + bounds.displayWidth &&
        y >= bounds.displayY &&
        y <= bounds.displayY + bounds.displayHeight
      ) {
        const groupScale = bounds.displayWidth / Math.max(1, bounds.naturalWidth);
        dragStateRef.current = {
          mode: "move_group",
          pointerId: event.pointerId,
          startX: x,
          startY: y,
          originX: bounds.naturalX,
          originY: bounds.naturalY,
          originWidth: bounds.naturalWidth,
          originHeight: bounds.naturalHeight,
          originGroupScale:
            typeof editorState?.groupScale === "number" && Number.isFinite(editorState.groupScale) ? clamp(editorState.groupScale, 0.2, 3) : 1,
          scale: Number.isFinite(groupScale) && groupScale > 0 ? groupScale : 1,
        };
        onSelectedElementChange(undefined);
        canvas.setPointerCapture(event.pointerId);
      } else {
        onSelectedElementChange(undefined);
      }
      return;
    }

    const selected = bounds.visibleElements.find((element) => element.id === selectedElementId);
    if (selected) {
      const handleSize = 14;
      const handleLeft = selected.displayX + selected.displayWidth - handleSize;
      const handleTop = selected.displayY + selected.displayHeight - handleSize;
      if (x >= handleLeft && x <= handleLeft + handleSize && y >= handleTop && y <= handleTop + handleSize) {
        const selectedScale = selected.displayWidth / Math.max(1, selected.width);
        dragStateRef.current = {
          mode: "resize_element",
          pointerId: event.pointerId,
          elementId: selected.id,
          elementKind: selected.kind,
          startX: x,
          startY: y,
          originX: selected.x,
          originY: selected.y,
          originWidth: selected.width,
          originHeight: selected.height,
          originFontSize: selected.fontSize,
          scale: Number.isFinite(selectedScale) && selectedScale > 0 ? selectedScale : 1,
        };
        canvas.setPointerCapture(event.pointerId);
        return;
      }
    }

    const targetElement = findElementAtPoint(x, y);
    if (!targetElement) {
      onSelectedElementChange(undefined);
      return;
    }
    const targetScale = targetElement.displayWidth / Math.max(1, targetElement.width);
    onSelectedElementChange(targetElement.id);
    dragStateRef.current = {
      mode: "move_element",
      pointerId: event.pointerId,
      elementId: targetElement.id,
      elementKind: targetElement.kind,
      startX: x,
      startY: y,
      originX: targetElement.x,
      originY: targetElement.y,
      originWidth: targetElement.width,
      originHeight: targetElement.height,
      originFontSize: targetElement.fontSize,
      scale: Number.isFinite(targetScale) && targetScale > 0 ? targetScale : 1,
    };
    canvas.setPointerCapture(event.pointerId);
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const dragState = dragStateRef.current;
    if (!dragState) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const dx = (x - dragState.startX) / dragState.scale;
    const dy = (y - dragState.startY) / dragState.scale;
    const layoutWidth = boundsRef.current?.layoutWidth || 1080;
    const layoutHeight = boundsRef.current?.layoutHeight || 1440;
    if (dragState.mode === "move_group") {
      const nextX = clamp(dragState.originX + dx, 0, Math.max(0, layoutWidth - dragState.originWidth));
      const nextY = clamp(dragState.originY + dy, 0, Math.max(0, layoutHeight - dragState.originHeight));
      onTemplatePositionChange({
        x: nextX / layoutWidth,
        y: nextY / layoutHeight,
      });
      return;
    }

    if (dragState.mode === "resize_group") {
      const originScale = dragState.originGroupScale || 1;
      const baseWidth = dragState.originWidth / Math.max(0.01, originScale);
      const baseHeight = dragState.originHeight / Math.max(0.01, originScale);
      const widthRatio = (dragState.originWidth + dx) / Math.max(1, dragState.originWidth);
      const heightRatio = (dragState.originHeight + dy) / Math.max(1, dragState.originHeight);
      const targetRatio = Math.max(0.2, Math.max(widthRatio, heightRatio));
      const maxScale = clamp(Math.min(layoutWidth / Math.max(1, baseWidth), layoutHeight / Math.max(1, baseHeight), 3), 0.2, 3);
      onTemplateScaleChange(clamp(originScale * targetRatio, 0.2, maxScale));
      return;
    }

    if (dragState.mode === "move_element") {
      const nextX = clamp(dragState.originX + dx, 0, Math.max(0, layoutWidth - dragState.originWidth));
      const nextY = clamp(dragState.originY + dy, 0, Math.max(0, layoutHeight - dragState.originHeight));
      onElementOverrideChange(dragState.elementId || "", {
        x: nextX,
        y: nextY,
      });
      return;
    }

    if (dragState.elementKind === "text") {
      const delta = Math.max(dx, dy);
      const nextFontSize = Math.max(10, Math.round((dragState.originFontSize || 16) + delta));
      onElementOverrideChange(dragState.elementId || "", { fontSize: nextFontSize });
      return;
    }

    const nextWidth = clamp(Math.round(dragState.originWidth + dx), 8, Math.max(8, layoutWidth - dragState.originX));
    const nextHeight = clamp(Math.round(dragState.originHeight + dy), 8, Math.max(8, layoutHeight - dragState.originY));
    if (dragState.elementKind === "check") {
      const side = Math.max(nextWidth, nextHeight);
      onElementOverrideChange(dragState.elementId || "", { width: side, height: side });
      return;
    }
    onElementOverrideChange(dragState.elementId || "", { width: nextWidth, height: nextHeight });
  };

  const handlePointerUp = (event: ReactPointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const dragState = dragStateRef.current;
    if (canvas && dragState && canvas.hasPointerCapture(event.pointerId)) {
      canvas.releasePointerCapture(event.pointerId);
    }
    dragStateRef.current = null;
  };

  return (
    <div ref={containerRef} className="w-full h-full flex items-center justify-center p-3">
      <canvas
        ref={canvasRef}
        className="block w-full h-full cursor-crosshair"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
      />
    </div>
  );
}

export default function WatermarkStudio({
  API_BASE,
  collapsed = false,
  comfyuiUrl,
  onStatusUpdate,
  headerControls,
}: WatermarkStudioProps) {
  const nowDefaults = useMemo(buildNowValues, []);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const removeFileInputRef = useRef<HTMLInputElement | null>(null);
  const batchNameListInputRef = useRef<HTMLInputElement | null>(null);
  const batchMaterialInputRef = useRef<HTMLInputElement | null>(null);
  const batchPreviewRef = useRef<HTMLDivElement | null>(null);
  const batchDragRef = useRef<BatchWatermarkDragState | null>(null);
  const batchMaterialsRef = useRef<BatchWatermarkMaterialItem[]>([]);
  const hasLoadedEditorStateRef = useRef(false);
  const isLoadingEditorStateRef = useRef(false);
  const pendingEditorStateRef = useRef<Record<string, CheckinTemplateEditorState> | null>(null);
  const editorStateSaveTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const hasLoadedBatchTemplatesRef = useRef(false);
  const pendingBatchTemplatesRef = useRef<BatchWatermarkTemplate[] | null>(null);
  const batchTemplateSaveTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const [toolMode, setToolMode] = useState<WatermarkToolMode>("remove");
  const [sourceDir, setSourceDir] = useState("");
  const [sourceImageCount, setSourceImageCount] = useState(0);
  const [removeOutputDir, setRemoveOutputDir] = useState("");
  const [checkinOutputDir, setCheckinOutputDir] = useState("");
  const [checkinSources, setCheckinSources] = useState<CheckinSourceItem[]>([]);
  const [removeSourceFiles, setRemoveSourceFiles] = useState<File[]>([]);
  const [isRemoveDragOver, setIsRemoveDragOver] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  const [isImportingLibrary, setIsImportingLibrary] = useState(false);
  const [templateId, setTemplateId] = useState("template_a");
  const [templateEditorStates, setTemplateEditorStates] = useState<Record<string, CheckinTemplateEditorState>>({});
  const [selectedElementId, setSelectedElementId] = useState<string>();
  const [renderedTemplateElements, setRenderedTemplateElements] = useState<CheckinTemplatePreviewElement[]>([]);
  const [dateText, setDateText] = useState(nowDefaults.dateText);
  const [timeText, setTimeText] = useState(nowDefaults.timeText);
  const [locationText, setLocationText] = useState("成都市·天府软件园E区");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [batchMessage, setBatchMessage] = useState("");
  const [libraryItems, setLibraryItems] = useState<MediaLibraryItem[]>([]);
  const [selectedFilename, setSelectedFilename] = useState("");
  const [latestResult, setLatestResult] = useState<MediaGenerateResult | null>(null);
  const [previewImage, setPreviewImage] = useState<{ url: string; name: string } | null>(null);
  const [checkinPreviewUrl, setCheckinPreviewUrl] = useState("");
  const [checkinLayoutSize, setCheckinLayoutSize] = useState({ width: 1080, height: 1440 });
  const [batchSourceDir, setBatchSourceDir] = useState("");
  const [batchSourceCount, setBatchSourceCount] = useState(0);
  const [batchSamples, setBatchSamples] = useState<BatchWatermarkSamples>({ landscape: null, portrait: null });
  const [batchServerPreview, setBatchServerPreview] = useState<BatchWatermarkRenderedPreview | null>(null);
  const [batchServerPreviewLoading, setBatchServerPreviewLoading] = useState(false);
  const [batchOutputDir, setBatchOutputDir] = useState("");
  const [batchNameListFile, setBatchNameListFile] = useState<File | null>(null);
  const [batchRosterRows, setBatchRosterRows] = useState<PhotoRosterRow[]>([]);
  const [batchRosterCity, setBatchRosterCity] = useState("");
  const [batchRosterLoading, setBatchRosterLoading] = useState(false);
  const [batchRosterExporting, setBatchRosterExporting] = useState(false);
  const [batchRosterForceRefresh, setBatchRosterForceRefresh] = useState(false);
  const [batchRosterUseAi, setBatchRosterUseAi] = useState(true);
  const [batchExecutorCount, setBatchExecutorCount] = useState(1);
  const [batchSkipWorkdays, setBatchSkipWorkdays] = useState(false);
  const [batchRosterSettings, setBatchRosterSettings] = useState<{
    executorCount: number;
    skipWorkdays: boolean;
  } | null>(null);
  const [batchRosterMessage, setBatchRosterMessage] = useState("");
  const [batchRosterError, setBatchRosterError] = useState("");
  const [batchMaterials, setBatchMaterials] = useState<BatchWatermarkMaterialItem[]>([]);
  const [batchSelectedMaterialId, setBatchSelectedMaterialId] = useState<string>();
  const [batchPreviewOrientation, setBatchPreviewOrientation] = useState<"landscape" | "portrait">("landscape");
  const [batchPreviewWidth, setBatchPreviewWidth] = useState(320);
  const [batchTimeEnabled, setBatchTimeEnabled] = useState(true);
  const [batchShowClock, setBatchShowClock] = useState(true);
  const [batchAddressEnabled, setBatchAddressEnabled] = useState(true);
  const [batchAddressText, setBatchAddressText] = useState("成都市·天府软件园E区");
  const [batchAddressColor, setBatchAddressColor] = useState("#FFFFFF");
  const [batchAddressSlots, setBatchAddressSlots] = useState(() => ({
    landscape: { x: 0.04, y: 0.78, fontSize: 0.032 },
    portrait: { x: 0.05, y: 0.82, fontSize: 0.05 },
  }));
  const [batchTimeFormat, setBatchTimeFormat] = useState(BATCH_TIME_TOKEN_TEMPLATE);
  const [batchTimeColor, setBatchTimeColor] = useState("#FFFFFF");
  const [batchDateRange, setBatchDateRange] = useState(buildDefaultBatchDateRange);
  const [batchDailyStart, setBatchDailyStart] = useState("09:00");
  const [batchDailyEnd, setBatchDailyEnd] = useState("18:00");
  const [batchTimeSlots, setBatchTimeSlots] = useState(getDefaultBatchTimeSlots);
  const [batchFonts, setBatchFonts] = useState<WatermarkFontOption[]>([]);
  const [batchAddressFontPath, setBatchAddressFontPath] = useState("");
  const [batchAddressStrokeEnabled, setBatchAddressStrokeEnabled] = useState(true);
  const [batchAddressStrokeColor, setBatchAddressStrokeColor] = useState("#000000");
  const [batchTimeFontPath, setBatchTimeFontPath] = useState("");
  const [batchTimeStrokeEnabled, setBatchTimeStrokeEnabled] = useState(true);
  const [batchTimeStrokeColor, setBatchTimeStrokeColor] = useState("#000000");
  const [batchTemplates, setBatchTemplates] = useState<BatchWatermarkTemplate[]>([]);
  const [batchTemplateName, setBatchTemplateName] = useState("");
  const [batchTemplateBusy, setBatchTemplateBusy] = useState(false);
  const [batchTemplateMessage, setBatchTemplateMessage] = useState("");
  const [batchTemplateError, setBatchTemplateError] = useState("");
  const [batchTemplateRenamingId, setBatchTemplateRenamingId] = useState("");
  const [batchTemplateRenameText, setBatchTemplateRenameText] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchWatermarkFonts(API_BASE)
      .then((fonts) => {
        if (!cancelled) setBatchFonts(fonts);
      })
      .catch(() => {
        if (!cancelled) setBatchFonts([]);
      });
    return () => {
      cancelled = true;
    };
  }, [API_BASE]);

  const filteredLibraryItems = useMemo(
    () =>
      libraryItems.filter(
        (item) => item.mode === "watermark_remove" || item.mode === "checkin_watermark" || item.mode === "batch_watermark"
      ),
    [libraryItems]
  );

  const selectedLibraryItem =
    filteredLibraryItems.find((item) => item.filename === selectedFilename) || filteredLibraryItems[0] || null;

  const currentTemplateEditorState = templateEditorStates[templateId] || {};
  const currentTemplatePosition = currentTemplateEditorState.position;
  const currentTemplateStyleLocked = Boolean(currentTemplateEditorState.styleLocked);
  const currentTemplateGroupScale =
    typeof currentTemplateEditorState.groupScale === "number" && Number.isFinite(currentTemplateEditorState.groupScale)
      ? clamp(currentTemplateEditorState.groupScale, 0.2, 3)
      : 1;
  const selectedTemplateElement = renderedTemplateElements.find((element) => element.id === selectedElementId);
  const visibleRenderedTemplateElements = renderedTemplateElements.filter((element) => !element.hidden);
  const renderedTemplateBounds = getElementsBounds(visibleRenderedTemplateElements);
  const currentTemplate = CHECKIN_WATERMARK_TEMPLATE_OPTIONS.find((option) => option.id === templateId);

  const checkinPreviewItem = useMemo(
    () =>
      buildPreviewItem({
        templateId,
        templateLabel: currentTemplate?.label || "模板预览",
        dateText,
        timeText,
        locationText,
        position: currentTemplatePosition,
      }),
    [templateId, currentTemplate?.label, dateText, timeText, locationText, currentTemplatePosition]
  );

  const batchTimeSampleText = useMemo(
    () => buildBatchTimeSampleText(batchDateRange.start, batchTimeFormat, batchShowClock),
    [batchDateRange.start, batchTimeFormat, batchShowClock]
  );
  const selectedBatchMaterial = batchMaterials.find((item) => item.id === batchSelectedMaterialId);
  const batchActiveSlot = selectedBatchMaterial?.[batchPreviewOrientation];
  const batchTimeSlot = batchTimeSlots[batchPreviewOrientation];
  const batchAddressSlot = batchAddressSlots[batchPreviewOrientation];
  const batchActiveSample = batchSamples[batchPreviewOrientation];
  const batchPreviewAspect = batchActiveSample
    ? `${batchActiveSample.width} / ${batchActiveSample.height}`
    : batchPreviewOrientation === "landscape"
      ? "4 / 3"
      : "3 / 4";
  const batchPreviewHeight = Math.max(
    1,
    batchActiveSample
      ? Math.round((batchPreviewWidth * batchActiveSample.height) / Math.max(1, batchActiveSample.width))
      : Math.round(batchPreviewWidth * (batchPreviewOrientation === "landscape" ? 3 / 4 : 4 / 3))
  );
  // 与后端一致：字号、素材尺寸统一按预览短边换算，保证不同分辨率照片比例一致
  const batchPreviewShortSide = Math.min(batchPreviewWidth, batchPreviewHeight);
  const batchTimePreviewFontSize = Math.max(8, Math.round(batchTimeSlot.fontSize * batchPreviewShortSide));
  const batchAddressPreviewFontSize = Math.max(8, Math.round(batchAddressSlot.fontSize * batchPreviewShortSide));
  const batchTimeFontFamily =
    batchFonts.find((font) => font.path === batchTimeFontPath)?.name || "";
  const batchAddressFontFamily =
    batchFonts.find((font) => font.path === batchAddressFontPath)?.name || "";

  const previewItem: MediaPreviewItem | null =
    toolMode === "checkin"
      ? checkinPreviewItem
      : latestResult
        ? latestResult
        : selectedLibraryItem
          ? { ...selectedLibraryItem }
          : null;

  const updateStatus = (statusText: string, progress: number, isIndeterminate: boolean) => {
    onStatusUpdate?.({
      statusText,
      wordCount: 0,
      charCount: 0,
      progress,
      isIndeterminate,
    });
  };

  const reloadLibrary = async (preferredFilename?: string) => {
    const items = await fetchMediaLibrary(API_BASE);
    setLibraryItems(items);
    const watermarkItems = items.filter(
      (item) => item.mode === "watermark_remove" || item.mode === "checkin_watermark" || item.mode === "batch_watermark"
    );
    const nextSelected =
      (preferredFilename && watermarkItems.find((item) => item.filename === preferredFilename)?.filename) ||
      watermarkItems[0]?.filename ||
      "";
    setSelectedFilename(nextSelected);
  };

  useEffect(() => {
    void reloadLibrary();
  }, [API_BASE]);

  useEffect(() => {
    const loadEditorState = async () => {
      isLoadingEditorStateRef.current = true;
      try {
        const savedState = await window.electronAPI?.loadAppState(WATERMARK_TEMPLATE_EDITOR_STATE_NAMESPACE);
        const diskState =
          savedState && typeof savedState === "object" && savedState.templateEditorStates && typeof savedState.templateEditorStates === "object"
            ? (savedState.templateEditorStates as Record<string, CheckinTemplateEditorState>)
            : null;
        if (diskState) {
          setTemplateEditorStates(diskState);
          return;
        }

        const raw = window.localStorage.getItem(TEMPLATE_POSITION_STORAGE_KEY);
        if (!raw) {
          setTemplateEditorStates({});
          return;
        }
        const parsed = JSON.parse(raw) as Record<string, CheckinTemplatePosition>;
        if (parsed && typeof parsed === "object") {
          const migratedState = Object.entries(parsed).reduce<Record<string, CheckinTemplateEditorState>>((acc, [key, value]) => {
            acc[key] = { position: value };
            return acc;
          }, {});
          setTemplateEditorStates(migratedState);
        }
      } catch {
        setTemplateEditorStates({});
      } finally {
        hasLoadedEditorStateRef.current = true;
        isLoadingEditorStateRef.current = false;
      }
    };

    void loadEditorState();

    return () => {
      if (editorStateSaveTimeoutRef.current) {
        clearTimeout(editorStateSaveTimeoutRef.current);
        editorStateSaveTimeoutRef.current = null;
      }
      if (pendingEditorStateRef.current) {
        void window.electronAPI?.saveAppState(WATERMARK_TEMPLATE_EDITOR_STATE_NAMESPACE, {
          templateEditorStates: pendingEditorStateRef.current,
        });
      }
    };
  }, []);

  useEffect(() => {
    if (!hasLoadedEditorStateRef.current || isLoadingEditorStateRef.current) return;

    pendingEditorStateRef.current = templateEditorStates;
    try {
      const legacyPositions = Object.entries(templateEditorStates).reduce<Record<string, CheckinTemplatePosition>>((acc, [key, value]) => {
        if (value.position) acc[key] = value.position;
        return acc;
      }, {});
      window.localStorage.setItem(TEMPLATE_POSITION_STORAGE_KEY, JSON.stringify(legacyPositions));
    } catch {
      // noop
    }
    if (editorStateSaveTimeoutRef.current) {
      clearTimeout(editorStateSaveTimeoutRef.current);
    }
    editorStateSaveTimeoutRef.current = setTimeout(() => {
      const latestState = pendingEditorStateRef.current;
      if (!latestState) return;
      void window.electronAPI?.saveAppState(WATERMARK_TEMPLATE_EDITOR_STATE_NAMESPACE, {
        templateEditorStates: latestState,
      });
      pendingEditorStateRef.current = null;
      editorStateSaveTimeoutRef.current = null;
    }, 300);
  }, [templateEditorStates]);

  useEffect(() => {
    const loadBatchTemplates = async () => {
      try {
        const savedState = await window.electronAPI?.loadAppState(WATERMARK_BATCH_TEMPLATE_NAMESPACE);
        const diskTemplates = Array.isArray(savedState?.templates)
          ? (savedState.templates as unknown[]).filter(isBatchWatermarkTemplate)
          : null;
        if (diskTemplates) {
          setBatchTemplates(diskTemplates);
          return;
        }

        const raw = window.localStorage.getItem(WATERMARK_BATCH_TEMPLATE_STORAGE_KEY);
        if (!raw) {
          setBatchTemplates([]);
          return;
        }
        const parsed = JSON.parse(raw) as unknown;
        setBatchTemplates(Array.isArray(parsed) ? parsed.filter(isBatchWatermarkTemplate) : []);
      } catch {
        setBatchTemplates([]);
      } finally {
        hasLoadedBatchTemplatesRef.current = true;
      }
    };

    void loadBatchTemplates();

    return () => {
      if (batchTemplateSaveTimeoutRef.current) {
        clearTimeout(batchTemplateSaveTimeoutRef.current);
        batchTemplateSaveTimeoutRef.current = null;
      }
      if (pendingBatchTemplatesRef.current) {
        void window.electronAPI?.saveAppState(WATERMARK_BATCH_TEMPLATE_NAMESPACE, {
          templates: pendingBatchTemplatesRef.current,
        });
        pendingBatchTemplatesRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (!hasLoadedBatchTemplatesRef.current) return;

    pendingBatchTemplatesRef.current = batchTemplates;
    try {
      window.localStorage.setItem(WATERMARK_BATCH_TEMPLATE_STORAGE_KEY, JSON.stringify(batchTemplates));
    } catch {
      // 素材内嵌后体积较大时可能超出 localStorage 配额，用户配置文件仍会保存
    }

    if (batchTemplateSaveTimeoutRef.current) {
      clearTimeout(batchTemplateSaveTimeoutRef.current);
    }
    batchTemplateSaveTimeoutRef.current = setTimeout(() => {
      const latestTemplates = pendingBatchTemplatesRef.current;
      if (!latestTemplates) return;
      void window.electronAPI?.saveAppState(WATERMARK_BATCH_TEMPLATE_NAMESPACE, {
        templates: latestTemplates,
      });
      pendingBatchTemplatesRef.current = null;
      batchTemplateSaveTimeoutRef.current = null;
    }, 300);
  }, [batchTemplates]);

  useEffect(() => {
    if (!selectedElementId) return;
    if (!renderedTemplateElements.some((element) => element.id === selectedElementId)) {
      setSelectedElementId(undefined);
    }
  }, [renderedTemplateElements, selectedElementId]);

  useEffect(() => {
    if (currentTemplateStyleLocked && selectedElementId) {
      setSelectedElementId(undefined);
    }
  }, [currentTemplateStyleLocked, selectedElementId]);

  useEffect(() => {
    const unit = getCheckinTemplateUnit(Math.max(1, checkinLayoutSize.width), Math.max(1, checkinLayoutSize.height));
    if (toolMode !== "checkin" || unit <= 0) return;

    setTemplateEditorStates((current) => {
      const currentTemplateState = current[templateId];
      const currentOverrides = currentTemplateState?.elementOverrides;
      if (!currentOverrides) return current;

      let hasMigration = false;
      const nextOverrides = Object.entries(currentOverrides).reduce<Record<string, CheckinElementOverride>>((acc, [elementId, override]) => {
        const nextOverride = { ...override };

        if (typeof override.x === "number" && typeof override.xDesign !== "number") {
          nextOverride.xDesign = override.x / unit;
          nextOverride.x = undefined;
          hasMigration = true;
        }
        if (typeof override.y === "number" && typeof override.yDesign !== "number") {
          nextOverride.yDesign = override.y / unit;
          nextOverride.y = undefined;
          hasMigration = true;
        }
        if (typeof override.width === "number" && typeof override.widthDesign !== "number") {
          nextOverride.widthDesign = override.width / unit;
          nextOverride.width = undefined;
          hasMigration = true;
        }
        if (typeof override.height === "number" && typeof override.heightDesign !== "number") {
          nextOverride.heightDesign = override.height / unit;
          nextOverride.height = undefined;
          hasMigration = true;
        }
        if (typeof override.fontSize === "number" && typeof override.fontSizeDesign !== "number") {
          nextOverride.fontSizeDesign = override.fontSize / unit;
          nextOverride.fontSize = undefined;
          hasMigration = true;
        }

        acc[elementId] = nextOverride;
        return acc;
      }, {});

      if (!hasMigration) return current;

      return {
        ...current,
        [templateId]: {
          ...currentTemplateState,
          elementOverrides: nextOverrides,
        },
      };
    });
  }, [toolMode, templateId, checkinLayoutSize.width, checkinLayoutSize.height]);

  useEffect(() => {
    if (checkinSources.length === 0) {
      setCheckinPreviewUrl("");
      return;
    }
    const objectUrl = URL.createObjectURL(checkinSources[0].file);
    setCheckinPreviewUrl(objectUrl);
    return () => {
      URL.revokeObjectURL(objectUrl);
    };
  }, [checkinSources]);

  const appendCheckinFiles = (incomingFiles: File[], origin: CheckinSourceItem["origin"] = "upload", libraryFilename?: string) => {
    const validFiles = incomingFiles.filter(isImageFile);
    if (validFiles.length === 0) return;
    setCheckinSources((current) => {
      const next = [...current];
      validFiles.forEach((file) => {
        const exists = next.some(
          (item) => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified
        );
        if (!exists) {
          next.push({
            id: `${file.name}-${file.size}-${file.lastModified}-${origin}`,
            file,
            origin,
            libraryFilename,
          });
        }
      });
      return next;
    });
    setError("");
  };

  const appendLibraryDragItem = async (payload: LibraryDragPayload) => {
    if (!payload?.url) return;
    if (payload.mode === "checkin_watermark" || payload.mode === "batch_watermark") {
      setError("已添加过水印的图片不能再次作为原图导入，请使用原始图片或去水印结果图");
      return;
    }
    setIsImportingLibrary(true);
    try {
      const response = await fetch(payload.url);
      if (!response.ok) {
        throw new Error("读取图库图片失败");
      }
      const blob = await response.blob();
      const filename = payload.filename || `library_${Date.now()}.png`;
      const file = new File([blob], filename, { type: blob.type || "image/png", lastModified: Date.now() });
      appendCheckinFiles([file], "library", payload.filename);
      setBatchMessage(`已从图库导入：${filename}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsImportingLibrary(false);
    }
  };

  const openOriginalPreview = (item?: MediaPreviewItem | MediaLibraryItem | null) => {
    const target = item || previewItem;
    if (!target || !(target.download_url || target.preview_url)) return;
    setSelectedFilename(target.filename);
    setPreviewImage({
      url: resolveMediaUrl(API_BASE, target.download_url || target.preview_url),
      name: target.filename,
    });
  };

  const removeCheckinFile = (targetIndex: number) => {
    setCheckinSources((current) => current.filter((_, index) => index !== targetIndex));
  };

  const clearCheckinFiles = () => {
    setCheckinSources([]);
  };

  const getElectronFilePath = (file: File) => {
    const fileWithPath = file as File & { path?: string };
    return typeof fileWithPath.path === "string" ? fileWithPath.path.trim() : "";
  };

  const syncRemoveFilesToSourceDir = (incomingFiles: File[]) => {
    const validFiles = incomingFiles.filter(isImageFile);
    if (validFiles.length === 0) {
      setError("请拖入或选择图片文件");
      return;
    }

    const parentDirs = Array.from(
      new Set(
        validFiles
          .map((file) => getElectronFilePath(file))
          .filter(Boolean)
          .map((filePath) => filePath.replace(/[\\/][^\\/]+$/, ""))
      )
    );

    if (parentDirs.length !== 1) {
      setError("批量去水印拖拽导入时，请一次拖入同一文件夹下的图片");
      return;
    }

    setRemoveSourceFiles(validFiles);
    setSourceDir(parentDirs[0]);
    setSourceImageCount(validFiles.length);
    setError("");
    setBatchMessage(`已导入 ${validFiles.length} 张待去水印图片`);
  };

  const handleRemoveFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    syncRemoveFilesToSourceDir(Array.from(event.target.files || []));
    event.target.value = "";
  };

  const handleRemoveDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!isSubmitting) {
      setIsRemoveDragOver(true);
    }
  };

  const handleRemoveDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsRemoveDragOver(false);
  };

  const handleRemoveDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsRemoveDragOver(false);
    if (isSubmitting) return;
    syncRemoveFilesToSourceDir(Array.from(event.dataTransfer.files || []));
  };

  const updateCurrentTemplateState = (patch: Partial<CheckinTemplateEditorState>) => {
    setTemplateEditorStates((current) => ({
      ...current,
      [templateId]: {
        ...(current[templateId] || {}),
        ...patch,
      },
    }));
  };

  const toggleCurrentTemplateStyleLock = () => {
    const nextLocked = !currentTemplateStyleLocked;
    setSelectedElementId(undefined);

    if (renderedTemplateElements.length === 0) {
      updateCurrentTemplateState({ styleLocked: nextLocked });
      return;
    }

    const unit = getCheckinTemplateUnit(Math.max(1, checkinLayoutSize.width), Math.max(1, checkinLayoutSize.height));
    setTemplateEditorStates((current) => {
      const currentTemplateState = current[templateId] || {};
      const currentOverrides = currentTemplateState.elementOverrides || {};
      const nextOverrides = renderedTemplateElements.reduce<Record<string, CheckinElementOverride>>((acc, element) => {
        const previousOverride = currentOverrides[element.id] || {};
        const nextOverride: CheckinElementOverride = {
          ...previousOverride,
          xDesign: element.x / unit,
          yDesign: element.y / unit,
          x: undefined,
          y: undefined,
        };

        if (element.kind === "text") {
          nextOverride.width = undefined;
          nextOverride.height = undefined;
          nextOverride.widthDesign = undefined;
          nextOverride.heightDesign = undefined;
          if (typeof element.fontSize === "number" && Number.isFinite(element.fontSize)) {
            nextOverride.fontSizeDesign = element.fontSize / unit;
            nextOverride.fontSize = undefined;
          }
        } else {
          nextOverride.widthDesign = element.width / unit;
          nextOverride.heightDesign = element.height / unit;
          nextOverride.width = undefined;
          nextOverride.height = undefined;
        }

        acc[element.id] = nextOverride;
        return acc;
      }, {});

      return {
        ...current,
        [templateId]: {
          ...currentTemplateState,
          styleLocked: nextLocked,
          position: undefined,
          groupScale: 1,
          elementOverrides: nextOverrides,
        },
      };
    });
  };

  const updateCurrentTemplatePositionAbsolute = (nextX: number, nextY: number) => {
    const layoutWidth = Math.max(1, checkinLayoutSize.width);
    const layoutHeight = Math.max(1, checkinLayoutSize.height);
    const clampedX = clamp(nextX, 0, Math.max(0, layoutWidth - renderedTemplateBounds.width));
    const clampedY = clamp(nextY, 0, Math.max(0, layoutHeight - renderedTemplateBounds.height));
    updateCurrentTemplateState({
      position: {
        x: clampedX / layoutWidth,
        y: clampedY / layoutHeight,
      },
    });
  };

  const updateCurrentTemplateGroupScale = (nextScale: number) => {
    const layoutWidth = Math.max(1, checkinLayoutSize.width);
    const layoutHeight = Math.max(1, checkinLayoutSize.height);
    const normalizedCurrentScale = Math.max(0.2, currentTemplateGroupScale);
    const baseWidth = renderedTemplateBounds.width > 0 ? renderedTemplateBounds.width / normalizedCurrentScale : layoutWidth;
    const baseHeight = renderedTemplateBounds.height > 0 ? renderedTemplateBounds.height / normalizedCurrentScale : layoutHeight;
    const maxScale = clamp(Math.min(layoutWidth / Math.max(1, baseWidth), layoutHeight / Math.max(1, baseHeight), 3), 0.2, 3);
    const sanitizedScale = clamp(nextScale, 0.2, maxScale);
    const scaledWidth = baseWidth * sanitizedScale;
    const scaledHeight = baseHeight * sanitizedScale;
    const clampedX = clamp(renderedTemplateBounds.x, 0, Math.max(0, layoutWidth - scaledWidth));
    const clampedY = clamp(renderedTemplateBounds.y, 0, Math.max(0, layoutHeight - scaledHeight));
    updateCurrentTemplateState({
      groupScale: sanitizedScale,
      position: {
        x: clampedX / layoutWidth,
        y: clampedY / layoutHeight,
      },
    });
  };

  const updateElementOverride = (elementId: string, patch: CheckinElementOverride) => {
    const currentElement = renderedTemplateElements.find((element) => element.id === elementId);
    const layoutWidth = Math.max(1, checkinLayoutSize.width);
    const layoutHeight = Math.max(1, checkinLayoutSize.height);
    const unit = getCheckinTemplateUnit(layoutWidth, layoutHeight);
    const sanitizedPatch = { ...patch };

    if (currentElement) {
      if (typeof sanitizedPatch.fontSize === "number" && currentElement.kind === "text" && typeof currentElement.fontSize === "number") {
        const ratio = sanitizedPatch.fontSize / Math.max(1, currentElement.fontSize);
        const projectedWidth = currentElement.width * ratio;
        const projectedHeight = currentElement.height * ratio;
        if (projectedWidth > layoutWidth || projectedHeight > layoutHeight) {
          const limitRatio = Math.min(layoutWidth / Math.max(1, projectedWidth), layoutHeight / Math.max(1, projectedHeight), 1);
          sanitizedPatch.fontSize = Math.max(10, Math.floor(sanitizedPatch.fontSize * limitRatio));
        }
      }

      const nextWidth =
        typeof sanitizedPatch.width === "number"
          ? Math.max(8, Math.min(sanitizedPatch.width, layoutWidth))
          : currentElement.width;
      const nextHeight =
        typeof sanitizedPatch.height === "number"
          ? Math.max(8, Math.min(sanitizedPatch.height, layoutHeight))
          : currentElement.height;

      if (typeof sanitizedPatch.width === "number") {
        sanitizedPatch.width = nextWidth;
      }
      if (typeof sanitizedPatch.height === "number") {
        sanitizedPatch.height = nextHeight;
      }

      if (currentElement.kind === "check" && (typeof sanitizedPatch.width === "number" || typeof sanitizedPatch.height === "number")) {
        const side = Math.max(sanitizedPatch.width ?? nextWidth, sanitizedPatch.height ?? nextHeight);
        sanitizedPatch.width = side;
        sanitizedPatch.height = side;
      }

      const effectiveWidth = typeof sanitizedPatch.width === "number" ? sanitizedPatch.width : nextWidth;
      const effectiveHeight = typeof sanitizedPatch.height === "number" ? sanitizedPatch.height : nextHeight;

      if (typeof sanitizedPatch.x === "number") {
        sanitizedPatch.x = clamp(sanitizedPatch.x, 0, Math.max(0, layoutWidth - effectiveWidth));
      }
      if (typeof sanitizedPatch.y === "number") {
        sanitizedPatch.y = clamp(sanitizedPatch.y, 0, Math.max(0, layoutHeight - effectiveHeight));
      }
    }

    if (typeof sanitizedPatch.x === "number") {
      sanitizedPatch.xDesign = sanitizedPatch.x / unit;
      sanitizedPatch.x = undefined;
    }
    if (typeof sanitizedPatch.y === "number") {
      sanitizedPatch.yDesign = sanitizedPatch.y / unit;
      sanitizedPatch.y = undefined;
    }
    if (typeof sanitizedPatch.width === "number") {
      sanitizedPatch.widthDesign = sanitizedPatch.width / unit;
      sanitizedPatch.width = undefined;
    }
    if (typeof sanitizedPatch.height === "number") {
      sanitizedPatch.heightDesign = sanitizedPatch.height / unit;
      sanitizedPatch.height = undefined;
    }
    if (typeof sanitizedPatch.fontSize === "number") {
      sanitizedPatch.fontSizeDesign = sanitizedPatch.fontSize / unit;
      sanitizedPatch.fontSize = undefined;
    }

    setTemplateEditorStates((current) => {
      const currentTemplateState = current[templateId] || {};
      const currentOverrides = currentTemplateState.elementOverrides || {};
      return {
        ...current,
        [templateId]: {
          ...currentTemplateState,
          elementOverrides: {
            ...currentOverrides,
            [elementId]: {
              ...(currentOverrides[elementId] || {}),
              ...sanitizedPatch,
            },
          },
        },
      };
    });
  };

  const toggleElementHidden = (elementId: string, nextHidden?: boolean) => {
    const hidden = typeof nextHidden === "boolean" ? nextHidden : !isElementHidden(currentTemplateEditorState, elementId);
    updateElementOverride(elementId, { hidden });
  };

  const resetSelectedElement = () => {
    if (!selectedElementId) return;
    setTemplateEditorStates((current) => {
      const currentTemplateState = current[templateId];
      if (!currentTemplateState?.elementOverrides?.[selectedElementId]) return current;
      const nextOverrides = { ...(currentTemplateState.elementOverrides || {}) };
      delete nextOverrides[selectedElementId];
      return {
        ...current,
        [templateId]: {
          ...currentTemplateState,
          elementOverrides: nextOverrides,
        },
      };
    });
  };

  const resetCurrentTemplateEdits = () => {
    setTemplateEditorStates((current) => {
      const next = { ...current };
      delete next[templateId];
      return next;
    });
    setSelectedElementId(undefined);
  };

  const pickFolder = async (setter: (value: string) => void, afterSelect?: (value: string) => Promise<void>) => {
    const folder = await window.electronAPI?.selectFolder("media");
    if (!folder) return;
    setter(folder);
    if (afterSelect) {
      await afterSelect(folder);
    }
  };

  const refreshDirImageCount = async (dirPath: string, setter: (value: number) => void) => {
    try {
      const entries = (await window.electronAPI?.readDirectory(dirPath, { includeDetails: false })) || [];
      const count = entries.filter((item) => {
        if (item.isDirectory) return false;
        const lowerName = (item.name || "").toLowerCase();
        return Array.from(IMAGE_SUFFIXES).some((suffix) => lowerName.endsWith(suffix));
      }).length;
      setter(count);
    } catch {
      setter(0);
    }
  };

  const refreshSourceDirStats = (dirPath: string) => refreshDirImageCount(dirPath, setSourceImageCount);

  const refreshBatchSourceStats = async (dirPath: string) => {
    setBatchSamples({ landscape: null, portrait: null });
    setBatchServerPreview(null);
    setBatchRosterRows([]);
    setBatchRosterSettings(null);
    setBatchRosterMessage("");
    setBatchRosterError("");
    await refreshDirImageCount(dirPath, setBatchSourceCount);
    try {
      const samples = await fetchBatchWatermarkSamples(API_BASE, dirPath);
      setBatchSamples(samples);
    } catch {
      setBatchSamples({ landscape: null, portrait: null });
    }
  };

  useEffect(() => {
    batchMaterialsRef.current = batchMaterials;
  }, [batchMaterials]);

  useEffect(
    () => () => {
      batchMaterialsRef.current.forEach((item) => URL.revokeObjectURL(item.previewUrl));
    },
    []
  );

  useEffect(() => {
    if (toolMode !== "batch") return;
    const node = batchPreviewRef.current;
    if (!node) return;
    const updateWidth = () => setBatchPreviewWidth(node.clientWidth || 320);
    updateWidth();
    const observer = new ResizeObserver(updateWidth);
    observer.observe(node);
    return () => observer.disconnect();
  }, [toolMode, batchPreviewOrientation]);

  const appendBatchMaterials = async (incomingFiles: File[]) => {
    const validFiles = incomingFiles.filter(isImageFile);
    if (validFiles.length === 0) {
      setError("请上传图片格式的水印素材");
      return;
    }
    const descriptors = await Promise.all(
      validFiles.map(async (file) => {
        let naturalWidth = 1;
        let naturalHeight = 1;
        try {
          const image = await loadImageFromFile(file);
          naturalWidth = Math.max(1, image.naturalWidth || image.width || 1);
          naturalHeight = Math.max(1, image.naturalHeight || image.height || 1);
        } catch {
          // 尺寸读取失败时按 1:1 处理
        }
        return { file, naturalWidth, naturalHeight };
      })
    );
    setBatchMaterials((current) => {
      const next = [...current];
      descriptors.forEach(({ file, naturalWidth, naturalHeight }) => {
        const exists = next.some(
          (item) => item.file.name === file.name && item.file.size === file.size && item.file.lastModified === file.lastModified
        );
        if (exists) return;
        const index = next.length;
        next.push({
          id: `${file.name}-${file.size}-${file.lastModified}`,
          file,
          previewUrl: URL.createObjectURL(file),
          naturalWidth,
          naturalHeight,
          opacity: 1,
          lockAspect: true,
          landscape: buildDefaultBatchMaterialSlot(index, "landscape", naturalWidth, naturalHeight),
          portrait: buildDefaultBatchMaterialSlot(index, "portrait", naturalWidth, naturalHeight),
        });
      });
      return next;
    });
    setError("");
  };

  const handleBatchMaterialChange = (event: ChangeEvent<HTMLInputElement>) => {
    void appendBatchMaterials(Array.from(event.target.files || []));
    event.target.value = "";
  };

  const removeBatchMaterial = (id: string) => {
    setBatchMaterials((current) => {
      const target = current.find((item) => item.id === id);
      if (target) {
        URL.revokeObjectURL(target.previewUrl);
      }
      return current.filter((item) => item.id !== id);
    });
    setBatchSelectedMaterialId((current) => (current === id ? undefined : current));
  };

  const resetBatchTemplateFeedback = () => {
    setBatchTemplateMessage("");
    setBatchTemplateError("");
  };

  /** 把当前素材（图片内嵌为 base64）与水印参数保存为新模板 */
  const handleSaveBatchTemplate = async () => {
    if (batchTemplateBusy) return;
    if (batchMaterials.length === 0 && !batchTimeEnabled && !batchAddressEnabled) {
      setBatchTemplateError("请先上传水印素材或开启时间/地址水印，再保存模板");
      return;
    }
    setBatchTemplateBusy(true);
    resetBatchTemplateFeedback();
    try {
      const materials: BatchWatermarkTemplateMaterial[] = await Promise.all(
        batchMaterials.map(async (item) => ({
          name: item.file.name,
          type: item.file.type || guessImageMime(item.file.name),
          dataUrl: await readFileAsDataUrl(item.file),
          naturalWidth: item.naturalWidth,
          naturalHeight: item.naturalHeight,
          opacity: item.opacity,
          lockAspect: item.lockAspect,
          landscape: { ...item.landscape },
          portrait: { ...item.portrait },
        }))
      );
      const layout = buildBatchWatermarkLayout();
      const name = batchTemplateName.trim() || `水印模板 ${batchTemplates.length + 1}`;
      const template: BatchWatermarkTemplate = {
        id: `watermark-template-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        name,
        savedAt: new Date().toISOString(),
        materials,
        time: layout.time,
        address: layout.address,
      };
      setBatchTemplates((current) => [template, ...current].slice(0, WATERMARK_BATCH_TEMPLATE_LIMIT));
      setBatchTemplateName("");
      setBatchTemplateMessage(`已保存模板「${name}」`);
    } catch (err) {
      setBatchTemplateError(err instanceof Error ? err.message : String(err));
    } finally {
      setBatchTemplateBusy(false);
    }
  };

  /** 套用模板：还原素材图片与全部水印参数 */
  const handleApplyBatchTemplate = async (template: BatchWatermarkTemplate) => {
    if (batchTemplateBusy) return;
    setBatchTemplateBusy(true);
    resetBatchTemplateFeedback();
    try {
      const materialItems: BatchWatermarkMaterialItem[] = [];
      for (let index = 0; index < template.materials.length; index += 1) {
        const material = template.materials[index];
        const fileName = material.name || `水印素材${index + 1}.png`;
        const file = await dataUrlToFile(material.dataUrl, fileName, material.type || guessImageMime(fileName));
        const naturalWidth = Math.max(1, Number(material.naturalWidth) || 1);
        const naturalHeight = Math.max(1, Number(material.naturalHeight) || 1);
        materialItems.push({
          id: `${template.id}-${index}-${fileName}`,
          file,
          previewUrl: URL.createObjectURL(file),
          naturalWidth,
          naturalHeight,
          opacity: typeof material.opacity === "number" ? clamp(material.opacity, 0.05, 1) : 1,
          lockAspect: material.lockAspect !== false,
          landscape: normalizeBatchMaterialSlot(
            material.landscape,
            buildDefaultBatchMaterialSlot(index, "landscape", naturalWidth, naturalHeight)
          ),
          portrait: normalizeBatchMaterialSlot(
            material.portrait,
            buildDefaultBatchMaterialSlot(index, "portrait", naturalWidth, naturalHeight)
          ),
        });
      }
      setBatchMaterials((current) => {
        current.forEach((item) => URL.revokeObjectURL(item.previewUrl));
        return materialItems;
      });
      setBatchSelectedMaterialId(materialItems[0]?.id);

      const time = template.time;
      if (time && typeof time === "object") {
        setBatchTimeEnabled(Boolean(time.enabled));
        setBatchShowClock(time.showClock !== false);
        setBatchTimeFormat(
          typeof time.format === "string" && time.format.trim() ? time.format : BATCH_TIME_TOKEN_TEMPLATE
        );
        setBatchTimeColor(typeof time.color === "string" && time.color.trim() ? time.color : "#FFFFFF");
        setBatchTimeFontPath(typeof time.fontPath === "string" ? time.fontPath : "");
        setBatchTimeStrokeEnabled(time.strokeEnabled !== false);
        setBatchTimeStrokeColor(
          typeof time.strokeColor === "string" && time.strokeColor.trim() ? time.strokeColor : "#000000"
        );
        if (time.landscape && time.portrait) {
          setBatchTimeSlots({ landscape: { ...time.landscape }, portrait: { ...time.portrait } });
        }
      }

      const address = template.address;
      if (address && typeof address === "object") {
        setBatchAddressEnabled(Boolean(address.enabled));
        setBatchAddressText(typeof address.text === "string" ? address.text : "");
        setBatchAddressColor(
          typeof address.color === "string" && address.color.trim() ? address.color : "#FFFFFF"
        );
        setBatchAddressFontPath(typeof address.fontPath === "string" ? address.fontPath : "");
        setBatchAddressStrokeEnabled(address.strokeEnabled !== false);
        setBatchAddressStrokeColor(
          typeof address.strokeColor === "string" && address.strokeColor.trim()
            ? address.strokeColor
            : "#000000"
        );
        if (address.landscape && address.portrait) {
          // 模板可能保存过左右不一致的旧坐标，套用后统一与时间的左边界对齐
          const landscapeX =
            time && typeof time.landscape?.x === "number" ? time.landscape.x : address.landscape.x;
          const portraitX =
            time && typeof time.portrait?.x === "number" ? time.portrait.x : address.portrait.x;
          setBatchAddressSlots({
            landscape: { ...address.landscape, x: landscapeX },
            portrait: { ...address.portrait, x: portraitX },
          });
        }
      }
      setBatchTemplateMessage(`已套用模板「${template.name}」`);
    } catch (err) {
      setBatchTemplateError(err instanceof Error ? err.message : String(err));
    } finally {
      setBatchTemplateBusy(false);
    }
  };

  const startBatchTemplateRename = (template: BatchWatermarkTemplate) => {
    resetBatchTemplateFeedback();
    setBatchTemplateRenamingId(template.id);
    setBatchTemplateRenameText(template.name);
  };

  const cancelBatchTemplateRename = () => {
    setBatchTemplateRenamingId("");
    setBatchTemplateRenameText("");
  };

  const commitBatchTemplateRename = () => {
    if (!batchTemplateRenamingId) return;
    const name = batchTemplateRenameText.trim();
    if (!name) {
      setBatchTemplateError("模板名称不能为空");
      return;
    }
    setBatchTemplates((current) =>
      current.map((template) => (template.id === batchTemplateRenamingId ? { ...template, name } : template))
    );
    setBatchTemplateRenamingId("");
    setBatchTemplateRenameText("");
    setBatchTemplateMessage(`已重命名为「${name}」`);
  };

  const deleteBatchTemplate = (id: string) => {
    const target = batchTemplates.find((template) => template.id === id);
    setBatchTemplates((current) => current.filter((template) => template.id !== id));
    if (batchTemplateRenamingId === id) {
      setBatchTemplateRenamingId("");
      setBatchTemplateRenameText("");
    }
    setBatchTemplateError("");
    setBatchTemplateMessage(target ? `已删除模板「${target.name}」` : "");
  };

  const handleBatchNameListChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] || null;
    event.target.value = "";
    if (!file) return;
    const lowerName = file.name.toLowerCase();
    if (!BATCH_NAME_LIST_SUFFIXES.some((suffix) => lowerName.endsWith(suffix))) {
      setError("照片名单仅支持 txt、csv、xlsx 格式");
      return;
    }
    setBatchNameListFile(file);
    setError("");
  };

  const handleRecognizeBatchRoster = async () => {
    if (batchRosterLoading) return;
    if (!batchSourceDir.trim()) {
      setError("请先选择原始照片存放位置");
      return;
    }
    if (!batchDateRange.start || !batchDateRange.end) {
      setError("请先设置时间水印的开始日期和结束日期");
      return;
    }
    setError("");
    setBatchRosterError("");
    setBatchRosterMessage("");
    setBatchRosterLoading(true);
    updateStatus("正在识别照片并检索真实地址...", 15, true);
    try {
      const data = await recognizePhotoRoster({
        API_BASE,
        sourceDir: batchSourceDir.trim(),
        city: batchRosterCity,
        dateStart: batchDateRange.start,
        dateEnd: batchDateRange.end,
        dailyStart: batchDailyStart,
        dailyEnd: batchDailyEnd,
        forceRefresh: batchRosterForceRefresh,
        useAi: batchRosterUseAi,
        executorCount: batchExecutorCount,
        skipWorkdays: batchSkipWorkdays,
      });
      setBatchRosterRows(data.rows);
      if (data.executor_count === undefined || data.skip_workdays === undefined) {
        // 后端不会热更新，旧进程不会返回执行人/工作日设置，直接拦住避免导出错误名单
        setBatchRosterRows([]);
        setBatchRosterSettings(null);
        throw new Error("后端仍在运行旧版本（未返回执行人与工作日设置），请重启应用后重新识别");
      }
      if (data.executor_count !== batchExecutorCount || data.skip_workdays !== batchSkipWorkdays) {
        setBatchRosterRows([]);
        setBatchRosterSettings(null);
        throw new Error("后端未按当前设置生成名单，请重启应用后重新识别");
      }
      setBatchRosterSettings({
        executorCount: batchExecutorCount,
        skipWorkdays: batchSkipWorkdays,
      });
      const unresolvedHint = data.unresolved_count
        ? `，${data.unresolved_count} 家门店地址待核实（可在表格中手动补充）`
        : "";
      const engineSummary = Object.entries(data.engine_counts || {})
        .map(([key, count]) => `${PHOTO_ROSTER_ENGINE_LABELS[key] || key} ${count} 张`)
        .join("、");
      const cityHint = data.inferred_city
        ? `；未填城市，已按照片目录推断为${data.inferred_city}`
        : data.inferred_province
          ? `；未填城市，已按照片目录推断为${data.inferred_province}（省级范围检索）`
          : data.scope === "province"
            ? `；按省级范围检索（${data.province || data.region || ""}）`
            : "";
      const foreignHint = data.removed_foreign
        ? `；剔除外地地址 ${data.removed_foreign} 条`
        : "";
      const aiHint =
        batchRosterUseAi && !data.ai_used_count && data.unresolved_count
          ? "；AI 未返回可抽取内容，请确认模型服务可用"
          : "";
      const quotaHint = data.amap_quota_exhausted
        ? "；高德今日配额已用完，缺失门店已回退到网页搜索"
        : "";
      const holidayHint = batchSkipWorkdays
        ? data.holiday_source === "ai"
          ? `；已按 AI 核实的节假日跳过${
              data.holiday_dates?.length ? `（范围内 ${data.holiday_dates.length} 天）` : "（范围内无节假日）"
            }`
          : data.holiday_source === "weekend_only"
            ? "；AI 未取到节假日数据，本次仅跳过周末"
            : ""
        : "";
      setBatchRosterMessage(
        `已识别 ${data.photo_count} 张照片、${data.store_count} 家门店${unresolvedHint}${
          engineSummary ? `；来源：${engineSummary}` : ""
        }${data.ai_used_count ? `；AI 辅助 ${data.ai_used_count} 张` : ""}${
          data.ai_suggested_count ? `；AI 建议 ${data.ai_suggested_count} 张待确认` : ""
        }${cityHint}${foreignHint}${aiHint}${quotaHint}${
          data.amap_calls ? `；本次高德调用 ${data.amap_calls} 次` : ""
        }${data.baidu_calls ? `；百度调用 ${data.baidu_calls} 次` : ""}${
          data.baidu_disabled ? "；百度地图服务不可用，已跳过" : ""
        }${holidayHint}`
      );
      updateStatus("照片名单识别完成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      updateStatus("照片名单识别失败", 0, false);
    } finally {
      setBatchRosterLoading(false);
    }
  };

  const handleApplyBatchRoster = () => {
    if (batchRosterRows.length === 0) {
      setError("请先识别照片名单");
      return;
    }
    const escapeCell = (value: string) => `"${(value || "").replace(/"/g, '""')}"`;
    const lines = ["文件名称,名称,地址,时间"];
    batchRosterRows.forEach((row) => {
      lines.push(
        [row.file_name, row.name, row.address, row.time].map((cell) => escapeCell(String(cell || ""))).join(",")
      );
    });
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "");
    const file = new File([`\ufeff${lines.join("\r\n")}`], `照片名单_${stamp}.csv`, {
      type: "text/csv;charset=utf-8",
    });
    setBatchNameListFile(file);
    setBatchAddressEnabled(true);
    const storeCount = new Set(batchRosterRows.map((row) => row.name)).size;
    setBatchRosterMessage(`已应用为水印名单：${batchRosterRows.length} 张照片、${storeCount} 家门店`);
  };

  const handleExportBatchRoster = async () => {
    if (batchRosterRows.length === 0) {
      setError("请先识别照片名单");
      return;
    }
    if (!batchRosterSettings) {
      setError("当前结果缺少执行人或工作日设置，请重启应用后重新识别照片名单");
      return;
    }
    if (
      batchRosterSettings.executorCount !== batchExecutorCount ||
      batchRosterSettings.skipWorkdays !== batchSkipWorkdays
    ) {
      setError("执行人数或“跳过周末与法定节假日”已修改，请重新识别照片名单后再导出");
      return;
    }
    if (!batchSourceDir.trim()) {
      setError("请先选择原始照片存放位置");
      return;
    }
    setError("");
    setBatchRosterError("");
    setBatchRosterMessage("正在导出名单...");
    setBatchRosterExporting(true);
    try {
      const dir = batchSourceDir.trim().replace(/[\\/]+$/, "");
      const result = await exportPhotoRoster({
        API_BASE,
        rows: batchRosterRows,
        outputPath: `${dir}\\照片名单.xlsx`,
      });
      setBatchRosterMessage(
        `已导出 ${result.count} 条记录：${result.output_path}${result.note ? `（${result.note}）` : ""}`
      );
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setBatchRosterMessage("");
      setBatchRosterError(`导出失败：${message}`);
      setError(message);
    } finally {
      setBatchRosterExporting(false);
    }
  };

  const updateBatchMaterialSlot = (
    id: string,
    orientation: "landscape" | "portrait",
    patch: Partial<BatchWatermarkMaterialSlot>
  ) => {
    setBatchMaterials((current) =>
      current.map((item) => (item.id === id ? { ...item, [orientation]: { ...item[orientation], ...patch } } : item))
    );
  };

  const updateBatchMaterialWidth = (id: string, orientation: "landscape" | "portrait", widthPercent: number) => {
    setBatchMaterials((current) =>
      current.map((item) => {
        if (item.id !== id) return item;
        const width = clamp(widthPercent / 100, 0.01, 2);
        const patch: Partial<BatchWatermarkMaterialSlot> = { width };
        if (item.lockAspect) {
          patch.height = computeBatchMaterialHeight(width, orientation, item.naturalWidth, item.naturalHeight);
        }
        return { ...item, [orientation]: { ...item[orientation], ...patch } };
      })
    );
  };

  const toggleBatchMaterialLockAspect = (id: string) => {
    setBatchMaterials((current) =>
      current.map((item) => {
        if (item.id !== id) return item;
        const lockAspect = !item.lockAspect;
        if (!lockAspect) {
          return { ...item, lockAspect };
        }
        return {
          ...item,
          lockAspect,
          landscape: {
            ...item.landscape,
            height: computeBatchMaterialHeight(item.landscape.width, "landscape", item.naturalWidth, item.naturalHeight),
          },
          portrait: {
            ...item.portrait,
            height: computeBatchMaterialHeight(item.portrait.width, "portrait", item.naturalWidth, item.naturalHeight),
          },
        };
      })
    );
  };

  const startBatchDrag = (
    event: ReactPointerEvent<HTMLDivElement>,
    kind: "material" | "time" | "address",
    id?: string
  ) => {
    const container = batchPreviewRef.current;
    if (!container) return;
    event.preventDefault();
    event.stopPropagation();
    const containerRect = container.getBoundingClientRect();
    const targetRect = event.currentTarget.getBoundingClientRect();
    batchDragRef.current = {
      kind,
      id,
      offsetX: event.clientX - targetRect.left,
      offsetY: event.clientY - targetRect.top,
      containerLeft: containerRect.left,
      containerTop: containerRect.top,
      containerWidth: containerRect.width,
      containerHeight: containerRect.height,
    };
    try {
      container.setPointerCapture(event.pointerId);
    } catch {
      // ignore pointer capture failures
    }
    if (kind === "material" && id) {
      setBatchSelectedMaterialId(id);
    }
  };

  const handleBatchPreviewPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = batchDragRef.current;
    if (!drag || drag.containerWidth <= 0 || drag.containerHeight <= 0) return;
    const nextX = (event.clientX - drag.containerLeft - drag.offsetX) / drag.containerWidth;
    const nextY = (event.clientY - drag.containerTop - drag.offsetY) / drag.containerHeight;

    if (drag.kind === "time") {
      // 时间与地址共用同一左边界，横向拖动时一起移动，避免成片里出现左右错位
      setBatchTimeSlots((current) => ({
        ...current,
        [batchPreviewOrientation]: {
          ...current[batchPreviewOrientation],
          x: clamp(nextX, 0, 0.98),
          y: clamp(nextY, 0, 0.98),
        },
      }));
      setBatchAddressSlots((current) => ({
        ...current,
        [batchPreviewOrientation]: {
          ...current[batchPreviewOrientation],
          x: clamp(nextX, 0, 0.98),
        },
      }));
      return;
    }

    if (drag.kind === "address") {
      setBatchAddressSlots((current) => ({
        ...current,
        [batchPreviewOrientation]: {
          ...current[batchPreviewOrientation],
          x: clamp(nextX, 0, 0.98),
          y: clamp(nextY, 0, 0.98),
        },
      }));
      setBatchTimeSlots((current) => ({
        ...current,
        [batchPreviewOrientation]: {
          ...current[batchPreviewOrientation],
          x: clamp(nextX, 0, 0.98),
        },
      }));
      return;
    }

    if (!drag.id) return;
    setBatchMaterials((current) =>
      current.map((item) => {
        if (item.id !== drag.id) return item;
        const slot = item[batchPreviewOrientation];
        const effectiveWidth = clamp(slot.width * getBatchMaterialScaleFactor(slot), 0, 1);
        return {
          ...item,
          [batchPreviewOrientation]: {
            ...slot,
            x: clamp(nextX, 0, Math.max(0, 1 - effectiveWidth)),
            y: clamp(nextY, 0, 0.98),
          },
        };
      })
    );
  };

  const endBatchDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!batchDragRef.current) return;
    batchDragRef.current = null;
    try {
      batchPreviewRef.current?.releasePointerCapture(event.pointerId);
    } catch {
      // ignore pointer release failures
    }
  };

  const buildBatchWatermarkLayout = (): BatchWatermarkLayout => ({
    materials: batchMaterials.map((item) => ({
      opacity: item.opacity,
      lockAspect: item.lockAspect,
      landscape: item.landscape,
      portrait: item.portrait,
    })),
    time: {
      enabled: batchTimeEnabled,
      showClock: batchShowClock,
      format: batchTimeFormat,
      color: batchTimeColor,
      fontPath: batchTimeFontPath,
      strokeEnabled: batchTimeStrokeEnabled,
      strokeColor: batchTimeStrokeColor,
      landscape: batchTimeSlots.landscape,
      portrait: batchTimeSlots.portrait,
    },
    address: {
      enabled: batchAddressEnabled,
      text: batchAddressText,
      color: batchAddressColor,
      fontPath: batchAddressFontPath,
      strokeEnabled: batchAddressStrokeEnabled,
      strokeColor: batchAddressStrokeColor,
      // 地址强制与时间共用左边界，避免历史模板/旧参数造成左右错位
      landscape: { ...batchAddressSlots.landscape, x: batchTimeSlots.landscape.x },
      portrait: { ...batchAddressSlots.portrait, x: batchTimeSlots.portrait.x },
    },
    range: {
      start: batchDateRange.start,
      end: batchDateRange.end,
      dailyStart: batchDailyStart,
      dailyEnd: batchDailyEnd,
    },
  });

  const handleRenderBatchPreview = async () => {
    if (batchServerPreviewLoading) return;
    if (!batchSourceDir.trim()) {
      setError("请先选择原始照片存放位置");
      return;
    }
    setError("");
    setBatchServerPreviewLoading(true);
    try {
      const preview = await renderBatchWatermarkPreview({
        API_BASE,
        sourceDir: batchSourceDir.trim(),
        orientation: batchPreviewOrientation,
        materials: batchMaterials.map((item) => item.file),
        layout: buildBatchWatermarkLayout(),
        nameList: batchNameListFile,
      });
      setBatchServerPreview(preview);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBatchServerPreviewLoading(false);
    }
  };

  const handleAddBatchWatermark = async () => {
    if (isSubmitting) return;
    if (!batchSourceDir.trim()) {
      setError("请先选择原始照片存放位置");
      return;
    }
    if (batchMaterials.length === 0 && !batchTimeEnabled && !batchAddressEnabled) {
      setError("请至少上传一个水印素材，或开启时间/地址水印");
      return;
    }
    if (batchTimeEnabled && (!batchDateRange.start || !batchDateRange.end)) {
      setError("请设置时间水印的开始日期和结束日期");
      return;
    }

    const layout = buildBatchWatermarkLayout();

    setError("");
    setBatchMessage("");
    setLatestResult(null);
    setIsSubmitting(true);
    updateStatus("正在批量添加水印...", 20, true);

    try {
      const data = await addCustomWatermarkBatch({
        API_BASE,
        sourceDir: batchSourceDir.trim(),
        outputDir: batchOutputDir.trim(),
        nameList: batchNameListFile,
        materials: batchMaterials.map((item) => item.file),
        layout,
      });
      const unmatchedHint = data.unmatched_count
        ? `；名单中有 ${data.unmatched_count} 个文件名未在目录中找到${data.unmatched?.length ? `（如 ${data.unmatched.slice(0, 3).join("、")}）` : ""}`
        : "";
      setBatchMessage(
        `已为 ${data.count} 张照片添加水印（横版 ${data.landscape_count || 0} 张、竖版 ${data.portrait_count || 0} 张），输出目录：${data.output_dir}${unmatchedHint}`
      );
      const firstItem = data.items[0] || null;
      setLatestResult(firstItem);
      await reloadLibrary(firstItem?.filename);
      updateStatus("批量添加水印完成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      updateStatus("批量添加水印失败", 0, false);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRemoveWatermark = async () => {
    if (!sourceDir.trim() || isSubmitting) {
      setError("请先选择原始图片路径");
      return;
    }
    setError("");
    setBatchMessage("");
    setLatestResult(null);
    setIsSubmitting(true);
    updateStatus("批量去水印处理中...", 10, true);

    try {
      const data = await removeWatermarkBatch({
        API_BASE,
        sourceDir: sourceDir.trim(),
        outputDir: removeOutputDir.trim(),
        comfyuiUrl,
      });
      setBatchMessage(`已处理 ${data.count} 张图片，输出目录：${data.output_dir}`);
      const firstItem = data.items[0] || null;
      setLatestResult(firstItem);
      await reloadLibrary(firstItem?.filename);
      updateStatus("批量去水印完成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      updateStatus("批量去水印失败", 0, false);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleCheckinFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    appendCheckinFiles(Array.from(event.target.files || []));
    event.target.value = "";
  };

  const handleCheckinDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!isSubmitting) {
      setIsDragOver(true);
    }
  };

  const handleCheckinDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragOver(false);
  };

  const handleCheckinDrop = async (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragOver(false);
    if (isSubmitting) return;

    const libraryRaw = event.dataTransfer.getData(MEDIA_LIBRARY_DRAG_TYPE);
    if (libraryRaw) {
      try {
        const payload = JSON.parse(libraryRaw) as LibraryDragPayload;
        await appendLibraryDragItem(payload);
        return;
      } catch {
        setError("解析图库拖拽图片失败");
        return;
      }
    }

    appendCheckinFiles(Array.from(event.dataTransfer.files || []));
  };

  const handleAddCheckinWatermark = async () => {
    if (checkinSources.length === 0 || isSubmitting) {
      setError("请先添加需要处理的图片");
      return;
    }
    setError("");
    setBatchMessage("");
    setLatestResult(null);
    setIsSubmitting(true);
    updateStatus("批量添加打卡水印中...", 10, true);

    try {
      const renderedFiles: File[] = [];
      const sourceFilenames: string[] = [];

      for (let index = 0; index < checkinSources.length; index += 1) {
        const item = checkinSources[index];
        updateStatus(`正在渲染打卡水印 ${index + 1}/${checkinSources.length}...`, 10 + Math.round(((index + 1) / checkinSources.length) * 55), false);
        const renderedFile = await renderCheckinWatermarkFile({
          file: item.file,
          templateId,
          dateText,
          timeText,
          locationText,
          editorState: currentTemplateEditorState,
        });
        renderedFiles.push(renderedFile);
        sourceFilenames.push(item.file.name);
      }

      updateStatus("正在保存打卡水印导出结果...", 75, true);
      const data = await storeRenderedCheckinWatermarkBatch({
        API_BASE,
        files: renderedFiles,
        templateId,
        dateText,
        timeText,
        locationText,
        sourceFilenames,
        positionX: currentTemplatePosition?.x,
        positionY: currentTemplatePosition?.y,
        outputDir: checkinOutputDir.trim(),
      });
      setBatchMessage(`已导出 ${data.count} 张图片，输出目录：${data.output_dir}`);
      const firstItem = data.items[0] || null;
      setLatestResult(firstItem);
      await reloadLibrary(firstItem?.filename);
      updateStatus("批量添加打卡水印完成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      updateStatus("批量添加打卡水印失败", 0, false);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeleteLibraryItem = async (item: MediaLibraryItem) => {
    try {
      setError("");
      await deleteMediaLibraryItem(API_BASE, item.filename);
      setLatestResult((current) => (current?.filename === item.filename ? null : current));
      if (previewImage?.name === item.filename) {
        setPreviewImage(null);
      }
      await reloadLibrary(selectedFilename === item.filename ? undefined : selectedFilename);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
    }
  };

  return (
    <>
      <div className="media-studio-root w-full h-full flex gap-4 p-4 overflow-hidden">
        <MediaLibraryPanel
          API_BASE={API_BASE}
          collapsed={collapsed}
          items={filteredLibraryItems}
          selectedFilename={selectedFilename}
          headerControls={headerControls}
          onSelect={(item) => {
            setSelectedFilename(item.filename);
            setLatestResult(null);
            setError("");
          }}
          onOpenOriginal={(item) => openOriginalPreview(item)}
          onDelete={handleDeleteLibraryItem}
        />

        <div className="media-studio-panel w-[460px] max-w-[42%] min-w-[390px] flex flex-col gap-4 bg-white/5 backdrop-blur-md p-5 rounded-xl border border-white/10 h-full shadow-xl overflow-auto">
          <div className="flex items-center justify-between gap-3">
            <div>
              <h2 className="font-semibold ui-text">水印处理</h2>
              <p className="text-xs ui-text-dim mt-1">支持批量去水印、打卡模板导出和名单驱动批量添加水印</p>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <button
              type="button"
              onClick={() => {
                setToolMode("remove");
                setError("");
              }}
              className={`py-2.5 px-2 rounded-lg border transition ${
                toolMode === "remove"
                  ? "ui-badge-accent text-white border"
                  : "border border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)]"
              }`}
            >
              批量去水印
            </button>
            <button
              type="button"
              onClick={() => {
                setToolMode("checkin");
                setError("");
              }}
              className={`py-2.5 px-2 rounded-lg border transition ${
                toolMode === "checkin"
                  ? "ui-badge-accent text-white border"
                  : "border border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)]"
              }`}
            >
              打卡水印
            </button>
            <button
              type="button"
              onClick={() => {
                setToolMode("batch");
                setError("");
              }}
              className={`py-2.5 px-2 rounded-lg border transition ${
                toolMode === "batch"
                  ? "ui-badge-accent text-white border"
                  : "border border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)]"
              }`}
            >
              批量加水印
            </button>
          </div>

          {toolMode === "remove" ? (
            <>
              <div className="rounded-xl border border-white/10 bg-black/20 p-4 space-y-3">
                <div>
                  <div className="flex items-center justify-between gap-3 mb-2">
                    <div className="text-sm font-medium ui-text-muted">待处理图片</div>
                    {removeSourceFiles.length > 0 ? <div className="text-xs ui-text-dim">已选 {removeSourceFiles.length} 张</div> : null}
                  </div>
                  <input ref={removeFileInputRef} type="file" accept="image/*" multiple className="hidden" onChange={handleRemoveFileChange} />
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => removeFileInputRef.current?.click()}
                    onDragOver={handleRemoveDragOver}
                    onDragLeave={handleRemoveDragLeave}
                    onDrop={handleRemoveDrop}
                    className={`w-full rounded-xl border border-dashed transition p-4 text-left ${
                      isRemoveDragOver ? "border-purple-400/60 bg-purple-500/10" : "border-white/15 bg-black/20 hover:bg-black/25"
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <div className="w-11 h-11 rounded-lg bg-[color:var(--panel-hover)] flex items-center justify-center ui-accent-text">
                        {isRemoveDragOver ? <Upload size={18} /> : <ImagePlus size={18} />}
                      </div>
                      <div>
                        <div className="text-sm ui-text">
                          {isRemoveDragOver ? "松开鼠标即可导入" : removeSourceFiles.length > 0 ? `已导入 ${removeSourceFiles.length} 张图片` : "点击或拖拽多张图片到这里"}
                        </div>
                        <div className="text-xs ui-text-dim mt-1">支持本地多选与批量拖拽，会自动识别这些图片所在的原始文件夹</div>
                      </div>
                    </div>
                  </div>
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">原始图片路径</div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={sourceDir}
                      readOnly
                      placeholder="请选择需要批量去水印的图片文件夹"
                      className="ui-input flex-1 px-3 py-2.5 rounded-lg"
                    />
                    <button
                      type="button"
                      onClick={() => void pickFolder(setSourceDir, refreshSourceDirStats)}
                      className="px-4 py-2.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                    >
                      选择
                    </button>
                  </div>
                  <div className="text-xs ui-text-dim mt-2">检测到可处理图片：{sourceImageCount} 张</div>
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">输出路径</div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={removeOutputDir}
                      readOnly
                      placeholder="可选，不选则默认输出到原目录下“去水印结果”"
                      className="ui-input flex-1 px-3 py-2.5 rounded-lg"
                    />
                    <button
                      type="button"
                      onClick={() => void pickFolder(setRemoveOutputDir)}
                      className="px-4 py-2.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                    >
                      选择
                    </button>
                  </div>
                </div>

                <div className="text-xs leading-6 ui-text-dim">
                  将通过 ComfyUI 图生图工作流逐张去除水印，并尽量保持人物、背景、构图和颜色不变。
                </div>
              </div>

              <button
                type="button"
                onClick={() => void handleRemoveWatermark()}
                disabled={isSubmitting || !sourceDir.trim()}
                className="ui-btn-primary media-studio-primary-btn py-3 px-6 rounded-lg font-medium flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isSubmitting ? <Loader2 size={18} className="animate-spin" /> : <Wand2 size={18} />}
                {isSubmitting ? "处理中..." : "开始批量去水印"}
              </button>
            </>
          ) : toolMode === "checkin" ? (
            <>
              <div className="media-studio-surface rounded-xl border p-4 space-y-4">
                <div className="media-studio-surface-subtle rounded-xl border border-dashed p-4">
                  <div className="flex items-center justify-between gap-3 mb-2">
                    <div className="text-sm font-medium ui-text-muted">待处理图片</div>
                    {checkinSources.length > 0 ? (
                      <button type="button" onClick={clearCheckinFiles} className="text-xs ui-text-dim hover:text-[color:var(--text)] transition">
                        清空
                      </button>
                    ) : null}
                  </div>
                  <input ref={fileInputRef} type="file" accept="image/*" multiple className="hidden" onChange={handleCheckinFileChange} />
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => fileInputRef.current?.click()}
                    onDragOver={handleCheckinDragOver}
                    onDragLeave={handleCheckinDragLeave}
                    onDrop={(event) => void handleCheckinDrop(event)}
                    className={`w-full rounded-xl border border-dashed transition p-4 text-left ${isDragOver ? "media-studio-dropzone--active" : "media-studio-dropzone"}`}
                  >
                    <div className="flex items-center gap-3">
                      <div className="w-11 h-11 rounded-lg bg-[color:var(--panel-hover)] flex items-center justify-center ui-accent-text">
                        {isDragOver ? <Upload size={18} /> : <ImagePlus size={18} />}
                      </div>
                      <div>
                        <div className="text-sm ui-text">
                          {isImportingLibrary
                            ? "正在导入图库图片..."
                            : checkinSources.length > 0
                              ? `已添加 ${checkinSources.length} 张图片`
                              : isDragOver
                                ? "松开鼠标即可导入"
                                : "点击、拖拽文件，或从左侧图库拖入图片"}
                        </div>
                        <div className="text-xs ui-text-dim mt-1">支持本地多选、批量拖拽，以及左侧图库内图片直接拖入</div>
                      </div>
                    </div>
                  </div>
                  {checkinSources.length > 0 ? (
                    <div className="media-studio-surface-subtle mt-3 max-h-40 overflow-auto rounded-lg border p-2 text-xs ui-text-dim space-y-1">
                      {checkinSources.map((item, index) => (
                        <div key={item.id} className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-[color:var(--panel-hover)]">
                          <div className="truncate flex-1">
                            {item.file.name}
                            <span className="ml-2 text-[11px] opacity-70">{item.origin === "library" ? "图库" : "本地"}</span>
                          </div>
                          <button
                            type="button"
                            onClick={() => removeCheckinFile(index)}
                            className="shrink-0 rounded-md p-1 hover:bg-[color:var(--panel-hover)] transition"
                            aria-label={`移除 ${item.file.name}`}
                          >
                            <X size={12} />
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">水印模板</div>
                  <div className="grid grid-cols-2 gap-2">
                    {CHECKIN_WATERMARK_TEMPLATE_OPTIONS.map((option) => (
                      <button
                        key={option.id}
                        type="button"
                        onClick={() => setTemplateId(option.id)}
                        className={`rounded-xl border p-3 text-left transition ${
                          templateId === option.id ? "media-studio-item-card media-studio-item-card--active" : "media-studio-item-card hover:bg-[color:var(--panel-hover)]"
                        }`}
                      >
                        <div className="text-sm font-medium ui-text">{option.label}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <div className="text-sm font-medium ui-text-muted mb-2">日期</div>
                    <input
                      type="text"
                      value={dateText}
                      onChange={(event) => setDateText(event.target.value)}
                      className="ui-input w-full px-3 py-2.5 rounded-lg border border-[color:var(--border)]"
                    />
                  </div>
                  <div>
                    <div className="text-sm font-medium ui-text-muted mb-2">时间</div>
                    <input
                      type="text"
                      value={timeText}
                      onChange={(event) => setTimeText(event.target.value)}
                      className="ui-input w-full px-3 py-2.5 rounded-lg border border-[color:var(--border)]"
                    />
                  </div>
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">地点</div>
                  <div className="relative">
                    <MapPin size={16} className="absolute left-3 top-1/2 -translate-y-1/2 ui-text-dim" />
                    <input type="text" value={locationText} onChange={(event) => setLocationText(event.target.value)} className="ui-input w-full pl-10 pr-3 py-2.5 rounded-lg" />
                  </div>
                </div>

                <div className="media-studio-surface-subtle rounded-xl border p-3 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-sm font-medium ui-text-muted">模板元素编辑</div>
                      <div className="text-[11px] ui-text-dim mt-1">
                        {currentTemplateStyleLocked ? "已锁定当前样式，可整体拖动位置并统一缩放" : "右侧点击元素可选中并拖动位置，拖右下角小方块可改大小"}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={toggleCurrentTemplateStyleLock}
                        className={`text-xs rounded-lg px-3 py-1.5 border bg-[color:var(--panel-bg)] transition ${
                          currentTemplateStyleLocked
                            ? "ui-badge-accent"
                            : "border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)]"
                        }`}
                      >
                        {currentTemplateStyleLocked ? "已锁定样式" : "锁定样式"}
                      </button>
                      <button
                        type="button"
                        onClick={resetCurrentTemplateEdits}
                        className="text-xs rounded-lg px-3 py-1.5 border border-[color:var(--border)] bg-[color:var(--panel-bg)] ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)] transition"
                      >
                        重置当前模板
                      </button>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    {renderedTemplateElements.map((element) => (
                      <div
                        key={element.id}
                        className={`rounded-lg border px-2 py-2 transition ${selectedElementId === element.id ? "media-studio-item-card media-studio-item-card--active" : "media-studio-item-card"}`}
                      >
                        <button
                          type="button"
                          disabled={currentTemplateStyleLocked}
                          onClick={() => setSelectedElementId(element.id)}
                          className={`w-full rounded-md px-1 py-1 text-left text-xs transition ${
                            currentTemplateStyleLocked
                              ? "ui-text-dim opacity-60 cursor-not-allowed"
                              : selectedElementId === element.id
                                ? "ui-text"
                                : "ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)]"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate">{element.label}</span>
                            <span className={`shrink-0 text-[10px] ${element.hidden ? "text-[color:var(--status-warning)]" : "ui-text-dim"}`}>
                              {element.hidden ? "已隐藏" : "显示中"}
                            </span>
                          </div>
                        </button>
                      </div>
                    ))}
                  </div>

                  {currentTemplateStyleLocked ? (
                    <div className="media-studio-accent-surface space-y-3 rounded-lg border p-3">
                      <div className="text-sm ui-text">整体水印</div>
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <div className="text-[11px] ui-text-dim mb-1">整体 X</div>
                          <input
                            type="number"
                            value={Math.round(renderedTemplateBounds.x)}
                            onChange={(event) => updateCurrentTemplatePositionAbsolute(Number(event.target.value) || 0, renderedTemplateBounds.y)}
                            className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="text-[11px] ui-text-dim mb-1">整体 Y</div>
                          <input
                            type="number"
                            value={Math.round(renderedTemplateBounds.y)}
                            onChange={(event) => updateCurrentTemplatePositionAbsolute(renderedTemplateBounds.x, Number(event.target.value) || 0)}
                            className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                      </div>
                      <div>
                        <div className="text-[11px] ui-text-dim mb-1">整体缩放</div>
                        <input
                          type="number"
                          min={20}
                          max={300}
                          value={Math.round(currentTemplateGroupScale * 100)}
                          onChange={(event) => updateCurrentTemplateGroupScale(Math.max(20, Number(event.target.value) || 100) / 100)}
                          className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                        />
                        <div className="text-[11px] ui-text-dim mt-1">锁定后会保持已编辑好的元素关系，只调整整组位置和大小。</div>
                      </div>
                    </div>
                  ) : selectedTemplateElement ? (
                    <div className="media-studio-surface-subtle space-y-3 rounded-lg border p-3">
                      <div className="flex items-center justify-between gap-3">
                        <div className="text-sm ui-text">{selectedTemplateElement.label}</div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => toggleElementHidden(selectedTemplateElement.id)}
                            className={`text-xs rounded-lg px-2.5 py-1 border transition ${
                              selectedTemplateElement.hidden
                                ? "media-studio-warning-btn"
                                : "border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)]"
                            }`}
                          >
                            {selectedTemplateElement.hidden ? "显示元素" : "隐藏元素"}
                          </button>
                          <button type="button" onClick={resetSelectedElement} className="text-xs ui-text-dim hover:text-[color:var(--text)] transition">
                            重置元素
                          </button>
                        </div>
                      </div>

                      {selectedTemplateElement.hidden ? (
                        <div className="media-studio-warning-note rounded-lg border px-3 py-2 text-xs">
                          当前元素已隐藏，不会出现在预览和导出结果里。
                        </div>
                      ) : null}

                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <div className="text-[11px] ui-text-dim mb-1">X</div>
                          <input
                            type="number"
                            value={Math.round(selectedTemplateElement.x)}
                            onChange={(event) => updateElementOverride(selectedTemplateElement.id, { x: Number(event.target.value) || 0 })}
                            className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="text-[11px] ui-text-dim mb-1">Y</div>
                          <input
                            type="number"
                            value={Math.round(selectedTemplateElement.y)}
                            onChange={(event) => updateElementOverride(selectedTemplateElement.id, { y: Number(event.target.value) || 0 })}
                            className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                      </div>

                      {selectedTemplateElement.kind === "text" ? (
                        <>
                          <div>
                            <div className="text-[11px] ui-text-dim mb-1">文字内容</div>
                            <textarea
                              value={selectedTemplateElement.text || ""}
                              onChange={(event) => updateElementOverride(selectedTemplateElement.id, { text: event.target.value })}
                              rows={selectedTemplateElement.text?.includes("\n") ? 3 : 2}
                              className="ui-input w-full px-3 py-2 rounded-lg resize-y"
                            />
                          </div>
                          <div>
                            <div className="text-[11px] ui-text-dim mb-1">字号</div>
                            <input
                              type="number"
                              value={Math.round(selectedTemplateElement.fontSize || 16)}
                              onChange={(event) => updateElementOverride(selectedTemplateElement.id, { fontSize: Math.max(10, Number(event.target.value) || 16) })}
                              className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                            />
                          </div>
                        </>
                      ) : (
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <div className="text-[11px] ui-text-dim mb-1">宽度</div>
                            <input
                              type="number"
                              value={Math.round(selectedTemplateElement.width)}
                              onChange={(event) => updateElementOverride(selectedTemplateElement.id, { width: Math.max(8, Number(event.target.value) || 8) })}
                              className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                            />
                          </div>
                          <div>
                            <div className="text-[11px] ui-text-dim mb-1">高度</div>
                            <input
                              type="number"
                              value={Math.round(selectedTemplateElement.height)}
                              onChange={(event) => updateElementOverride(selectedTemplateElement.id, { height: Math.max(8, Number(event.target.value) || 8) })}
                              className="ui-input media-studio-number-input w-full px-3 py-2 rounded-lg"
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="text-xs ui-text-dim">先在右侧预览里点击一个元素，或从上面列表选中要编辑的项。</div>
                  )}
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">导出路径</div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={checkinOutputDir}
                      readOnly
                      placeholder="可选，不选则导出到程序默认缓存目录"
                      className="ui-input flex-1 px-3 py-2.5 rounded-lg"
                    />
                    <button
                      type="button"
                      onClick={() => void pickFolder(setCheckinOutputDir)}
                      className="px-4 py-2.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                    >
                      选择
                    </button>
                  </div>
                </div>
              </div>

              <button
                type="button"
                onClick={() => void handleAddCheckinWatermark()}
                disabled={isSubmitting || checkinSources.length === 0}
                className="ui-btn-primary media-studio-primary-btn py-3 px-6 rounded-lg font-medium flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isSubmitting ? <Loader2 size={18} className="animate-spin" /> : <FolderOpen size={18} />}
                {isSubmitting ? "处理中..." : "生成并导出图片"}
              </button>
            </>
          ) : (
            <>
              <div className="media-studio-surface rounded-xl border p-4 space-y-4">
                <div className="rounded-xl border border-white/10 bg-black/15 p-3 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-sm font-medium ui-text-muted">水印模板</div>
                      <div className="text-[11px] ui-text-dim mt-1">保存当前素材与参数到本机用户配置，下次一键套用</div>
                    </div>
                    <span className="shrink-0 text-[11px] ui-text-dim">{batchTemplates.length} 个模板</span>
                  </div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={batchTemplateName}
                      onChange={(event) => setBatchTemplateName(event.target.value)}
                      placeholder="新模板名称（可留空自动命名）"
                      className="ui-input flex-1 px-3 py-2 rounded-lg text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => void handleSaveBatchTemplate()}
                      disabled={
                        batchTemplateBusy ||
                        (batchMaterials.length === 0 && !batchTimeEnabled && !batchAddressEnabled)
                      }
                      className="shrink-0 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-3 py-2 text-xs hover:bg-[color:var(--panel-hover)] transition disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {batchTemplateBusy ? "处理中..." : "保存为模板"}
                    </button>
                  </div>
                  {batchTemplates.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-white/15 bg-black/20 px-3 py-3 text-[11px] ui-text-dim">
                      还没有保存的模板。调整好素材位置、透明度与时间/地址水印后，点击“保存为模板”即可复用。
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {batchTemplates.map((template) => (
                        <div
                          key={template.id}
                          className="flex items-center gap-2 rounded-lg border border-[color:var(--border)] px-2 py-2"
                        >
                          {batchTemplateRenamingId === template.id ? (
                            <input
                              autoFocus
                              type="text"
                              value={batchTemplateRenameText}
                              onChange={(event) => setBatchTemplateRenameText(event.target.value)}
                              onBlur={commitBatchTemplateRename}
                              onKeyDown={(event) => {
                                if (event.key === "Enter") {
                                  event.preventDefault();
                                  commitBatchTemplateRename();
                                } else if (event.key === "Escape") {
                                  event.preventDefault();
                                  cancelBatchTemplateRename();
                                }
                              }}
                              className="ui-input flex-1 px-2 py-1 rounded-md text-xs"
                            />
                          ) : (
                            <button
                              type="button"
                              onClick={() => void handleApplyBatchTemplate(template)}
                              disabled={batchTemplateBusy}
                              className="min-w-0 flex-1 text-left disabled:cursor-not-allowed disabled:opacity-60"
                            >
                              <div className="truncate text-xs ui-text">{template.name}</div>
                              <div className="mt-0.5 truncate text-[10px] ui-text-dim">
                                {template.materials.length} 个素材
                                {template.time?.enabled ? " · 时间" : ""}
                                {template.address?.enabled ? " · 地址" : ""} ·{" "}
                                {new Date(template.savedAt).toLocaleString()}
                              </div>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => startBatchTemplateRename(template)}
                            className="shrink-0 rounded-md p-1.5 hover:bg-[color:var(--panel-hover)] ui-text-dim hover:text-[color:var(--text)] transition"
                            aria-label={`重命名 ${template.name}`}
                          >
                            <Pencil size={12} />
                          </button>
                          <button
                            type="button"
                            onClick={() => deleteBatchTemplate(template.id)}
                            className="shrink-0 rounded-md p-1.5 hover:bg-[color:var(--panel-hover)] ui-text-dim hover:text-[color:var(--danger)] transition"
                            aria-label={`删除 ${template.name}`}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                  {batchTemplateMessage ? (
                    <div className="break-all text-[11px] text-emerald-300">{batchTemplateMessage}</div>
                  ) : null}
                  {batchTemplateError ? (
                    <div className="break-all text-[11px] text-red-300">{batchTemplateError}</div>
                  ) : null}
                  <div className="text-[10px] ui-text-dim">
                    模板包含素材图片、素材位置/透明度以及时间、地址水印参数；照片名单与拍摄日期范围不随模板保存。
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between gap-3 mb-2">
                    <div className="text-sm font-medium ui-text-muted">照片名单</div>
                    {batchNameListFile ? (
                      <button
                        type="button"
                        onClick={() => setBatchNameListFile(null)}
                        className="text-xs ui-text-dim hover:text-[color:var(--text)] transition"
                      >
                        移除
                      </button>
                    ) : null}
                  </div>
                  <input
                    ref={batchNameListInputRef}
                    type="file"
                    accept=".txt,.csv,.xlsx,.xlsm"
                    className="hidden"
                    onChange={handleBatchNameListChange}
                  />
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => batchNameListInputRef.current?.click()}
                    className="w-full rounded-xl border border-dashed border-white/15 bg-black/20 p-4 text-left transition hover:bg-black/25"
                  >
                    <div className="flex items-center gap-3">
                      <div className="w-11 h-11 rounded-lg bg-[color:var(--panel-hover)] flex items-center justify-center ui-accent-text">
                        <Upload size={18} />
                      </div>
                      <div>
                        <div className="text-sm ui-text">
                          {batchNameListFile ? batchNameListFile.name : "点击上传照片名单"}
                        </div>
                        <div className="text-xs ui-text-dim mt-1">支持 txt / csv / xlsx，每个文件名一行，第二列可选时间</div>
                      </div>
                    </div>
                  </div>
                  <div className="text-[11px] ui-text-dim mt-2">不上传名单时，将处理原始照片目录下的全部照片。</div>
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">原始照片存放位置</div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={batchSourceDir}
                      readOnly
                      placeholder="请选择原始照片所在文件夹"
                      className="ui-input flex-1 px-3 py-2.5 rounded-lg"
                    />
                    <button
                      type="button"
                      onClick={() => void pickFolder(setBatchSourceDir, refreshBatchSourceStats)}
                      className="px-4 py-2.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                    >
                      选择
                    </button>
                  </div>
                  <div className="text-xs ui-text-dim mt-2">
                    当前目录检测到照片：{batchSourceCount} 张，子目录中的照片也会一并处理
                  </div>
                </div>

                <div className="rounded-xl border border-white/10 bg-black/15 p-3 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="text-sm font-medium ui-text-muted">按文件名或文件夹名识别照片名单</div>
                    <span className="text-[11px] ui-text-dim">识别真实地址 · 按日期规则生成时间</span>
                  </div>
                  <div className="flex flex-col gap-2 sm:flex-row">
                    <input
                      type="text"
                      value={batchRosterCity}
                      onChange={(event) => setBatchRosterCity(event.target.value)}
                      placeholder="城市或省份，如：曲靖 / 云南（可留空自动识别）"
                      className="ui-input flex-1 px-3 py-2 rounded-lg text-xs"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <div>
                      <div className="mb-1 text-[11px] ui-text-dim">开始日期</div>
                      <input
                        type="date"
                        value={batchDateRange.start}
                        onChange={(event) => setBatchDateRange((current) => ({ ...current, start: event.target.value }))}
                        className="ui-input w-full px-2 py-1.5 rounded-lg text-xs"
                      />
                    </div>
                    <div>
                      <div className="mb-1 text-[11px] ui-text-dim">结束日期</div>
                      <input
                        type="date"
                        value={batchDateRange.end}
                        onChange={(event) => setBatchDateRange((current) => ({ ...current, end: event.target.value }))}
                        className="ui-input w-full px-2 py-1.5 rounded-lg text-xs"
                      />
                    </div>
                    <div>
                      <div className="mb-1 text-[11px] ui-text-dim">每天开始</div>
                      <input
                        type="time"
                        value={batchDailyStart}
                        onChange={(event) => setBatchDailyStart(event.target.value)}
                        className="ui-input w-full px-2 py-1.5 rounded-lg text-xs"
                      />
                    </div>
                    <div>
                      <div className="mb-1 text-[11px] ui-text-dim">每天结束</div>
                      <input
                        type="time"
                        value={batchDailyEnd}
                        onChange={(event) => setBatchDailyEnd(event.target.value)}
                        className="ui-input w-full px-2 py-1.5 rounded-lg text-xs"
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <div className="mb-1 text-[11px] ui-text-dim">执行人数</div>
                      <input
                        type="number"
                        min={1}
                        max={26}
                        value={batchExecutorCount}
                        onChange={(event) =>
                          setBatchExecutorCount(clamp(Math.round(Number(event.target.value) || 1), 1, 26))
                        }
                        className="ui-input w-full px-2 py-1.5 rounded-lg text-xs"
                      />
                    </div>
                    <label className="flex items-center gap-2 self-end pb-2 text-[11px] ui-text-dim">
                      <input
                        type="checkbox"
                        checked={batchSkipWorkdays}
                        onChange={(event) => setBatchSkipWorkdays(event.target.checked)}
                      />
                      跳过周末与法定节假日
                    </label>
                  </div>
                  <div className="text-[10px] ui-text-dim">这两项修改后需重新点击识别照片名单才会生效</div>
                  <button
                    type="button"
                    onClick={() => void handleRecognizeBatchRoster()}
                    disabled={batchRosterLoading || !batchSourceDir.trim()}
                    className="w-full inline-flex items-center justify-center gap-2 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-3 py-2 text-sm hover:bg-[color:var(--panel-hover)] transition disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {batchRosterLoading ? <Loader2 size={15} className="animate-spin" /> : <MapPin size={15} />}
                    {batchRosterLoading ? "识别并检索中..." : "识别照片名单"}
                  </button>
                  <div className="text-[11px] ui-text-dim">
                    先按照片文件名识别门店；照片名是哈希、截图或相机默认名时，改用所在文件夹名（如按公司/药店命名的目录）。联网核实真实地址，搜不到的门店标记为“待核实”，不会编造地址。时间按上方日期范围与每日时段随机生成。
                  </div>
                  <label className="flex items-center gap-2 text-[11px] ui-text-dim">
                    <input
                      type="checkbox"
                      checked={batchRosterForceRefresh}
                      onChange={(event) => setBatchRosterForceRefresh(event.target.checked)}
                    />
                    忽略本地缓存，重新联网检索
                  </label>
                  <label className="flex items-center gap-2 text-[11px] ui-text-dim">
                    <input
                      type="checkbox"
                      checked={batchRosterUseAi}
                      onChange={(event) => setBatchRosterUseAi(event.target.checked)}
                    />
                    AI 辅助抽取（仅从检索原文提取，不编造地址）
                  </label>
                  {batchRosterRows.length > 0 ? (
                    <>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-white/10 bg-black/10 px-3 py-2 text-[11px] ui-text-dim">
                        <span>
                          已识别 {batchRosterRows.length} 张照片 ·{" "}
                          {new Set(batchRosterRows.map((row) => row.name)).size} 家门店
                        </span>
                        <span>有地址 {batchRosterRows.filter((row) => row.address).length} 张</span>
                        {batchRosterRows.some((row) => !row.address) ? (
                          <span className="text-amber-300">
                            待核实 {batchRosterRows.filter((row) => !row.address).length} 张
                          </span>
                        ) : null}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={handleApplyBatchRoster}
                          className="rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-3 py-1.5 text-xs hover:bg-[color:var(--panel-hover)] transition"
                        >
                          应用为水印名单
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleExportBatchRoster()}
                          disabled={batchRosterExporting}
                          className="rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-3 py-1.5 text-xs hover:bg-[color:var(--panel-hover)] transition disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {batchRosterExporting ? "导出中..." : "导出 XLSX"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setBatchRosterRows([]);
                            setBatchRosterSettings(null);
                          }}
                          className="rounded-lg px-3 py-1.5 text-xs ui-text-dim hover:text-[color:var(--text)] transition"
                        >
                          清除识别结果
                        </button>
                      </div>
                      {batchRosterMessage ? (
                        <div className="break-all text-[11px] text-emerald-300">{batchRosterMessage}</div>
                      ) : null}
                      {batchRosterError ? (
                        <div className="break-all text-[11px] text-red-300">{batchRosterError}</div>
                      ) : null}
                    </>
                  ) : null}
                </div>

                <div>
                  <div className="text-sm font-medium ui-text-muted mb-2">输出路径</div>
                  <div className="flex gap-2">
                    <input
                      type="text"
                      value={batchOutputDir}
                      readOnly
                      placeholder="可选，不选则输出到原目录下“批量加水印结果”"
                      className="ui-input flex-1 px-3 py-2.5 rounded-lg"
                    />
                    <button
                      type="button"
                      onClick={() => void pickFolder(setBatchOutputDir)}
                      className="px-4 py-2.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                    >
                      选择
                    </button>
                  </div>
                </div>

                <div className="media-studio-surface-subtle rounded-xl border p-3 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-sm font-medium ui-text-muted">地址水印</div>
                      <div className="text-[11px] ui-text-dim mt-1">
                        此处地址仅用于预览定位，实际生成时按名单中每张照片的地址替换
                      </div>
                    </div>
                    <label className="flex items-center gap-2 text-xs ui-text-dim">
                      <input
                        type="checkbox"
                        checked={batchAddressEnabled}
                        onChange={(event) => setBatchAddressEnabled(event.target.checked)}
                      />
                      添加地址
                    </label>
                  </div>

                  {batchAddressEnabled ? (
                    <>
                      <div>
                        <div className="mb-1 text-[11px] ui-text-dim">地址预览占位</div>
                        <input
                          type="text"
                          value={batchAddressText}
                          onChange={(event) => setBatchAddressText(event.target.value)}
                          placeholder="例如：成都市·天府软件园E区"
                          className="ui-input w-full px-3 py-2 rounded-lg"
                        />
                        <div className="mt-1 text-[10px] ui-text-dim">
                          名单包含地址列时逐张使用名单地址；没有地址列时使用此占位文字
                        </div>
                      </div>
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">字体</div>
                          <select
                            value={batchAddressFontPath}
                            onChange={(event) => setBatchAddressFontPath(event.target.value)}
                            className="ui-input w-full px-2 py-2 rounded-lg text-xs"
                          >
                            <option value="">默认字体</option>
                            {batchFonts.map((font) => (
                              <option key={`${font.path}-${font.style}`} value={font.path}>
                                {formatWatermarkFontLabel(font)}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <div className="mb-1 flex items-center justify-between text-[11px] ui-text-dim">
                            <span>文字外框</span>
                            <label className="flex items-center gap-1">
                              <input
                                type="checkbox"
                                checked={batchAddressStrokeEnabled}
                                onChange={(event) => setBatchAddressStrokeEnabled(event.target.checked)}
                              />
                              显示
                            </label>
                          </div>
                          <input
                            type="color"
                            value={batchAddressStrokeColor}
                            disabled={!batchAddressStrokeEnabled}
                            onChange={(event) => setBatchAddressStrokeColor(event.target.value)}
                            className="ui-input h-[38px] w-full px-2 py-1 rounded-lg disabled:opacity-50"
                          />
                        </div>
                      </div>
                      <div className="grid grid-cols-3 gap-3">
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">文字颜色</div>
                          <input
                            type="color"
                            value={batchAddressColor}
                            onChange={(event) => setBatchAddressColor(event.target.value)}
                            className="ui-input h-[42px] w-full px-2 py-1 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">X（%）</div>
                          <input
                            type="number"
                            min={0}
                            max={100}
                            value={Math.round(batchAddressSlot.x * 100)}
                            onChange={(event) =>
                              setBatchAddressSlots((current) => ({
                                ...current,
                                [batchPreviewOrientation]: {
                                  ...current[batchPreviewOrientation],
                                  x: clamp(Number(event.target.value) / 100, 0, 1),
                                },
                              }))
                            }
                            className="ui-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">Y（%）</div>
                          <input
                            type="number"
                            min={0}
                            max={100}
                            value={Math.round(batchAddressSlot.y * 100)}
                            onChange={(event) =>
                              setBatchAddressSlots((current) => ({
                                ...current,
                                [batchPreviewOrientation]: {
                                  ...current[batchPreviewOrientation],
                                  y: clamp(Number(event.target.value) / 100, 0, 1),
                                },
                              }))
                            }
                            className="ui-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                      </div>
                      <div>
                        <div className="mb-1 flex items-center justify-between text-[11px] ui-text-dim">
                          <span>当前方向字号</span>
                          <span>{Math.round(batchAddressSlot.fontSize * 1000) / 10}% 短边</span>
                        </div>
                        <input
                          type="range"
                          min={10}
                          max={120}
                          value={Math.round(batchAddressSlot.fontSize * 1000)}
                          onChange={(event) =>
                            setBatchAddressSlots((current) => ({
                              ...current,
                              [batchPreviewOrientation]: {
                                ...current[batchPreviewOrientation],
                                fontSize: clamp(Number(event.target.value) / 1000, 0.01, 0.12),
                              },
                            }))
                          }
                          className="w-full"
                        />
                      </div>
                    </>
                  ) : null}
                </div>

                <div className="media-studio-surface-subtle rounded-xl border p-3 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-sm font-medium ui-text-muted">时间水印</div>
                      <div className="text-[11px] ui-text-dim mt-1">名单中带时间则严格按名单时间，否则在下方范围内随机</div>
                    </div>
                    <div className="flex items-center gap-3 text-xs ui-text-dim">
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={batchTimeEnabled}
                          onChange={(event) => setBatchTimeEnabled(event.target.checked)}
                        />
                        添加时间
                      </label>
                      <label className={`flex items-center gap-2 ${batchTimeEnabled ? "" : "opacity-50"}`}>
                        <input
                          type="checkbox"
                          checked={batchShowClock}
                          disabled={!batchTimeEnabled}
                          onChange={(event) => setBatchShowClock(event.target.checked)}
                        />
                        显示时分
                      </label>
                    </div>
                  </div>

                  {batchTimeEnabled ? (
                    <>
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">时间格式</div>
                          <input
                            type="text"
                            value={batchTimeFormat}
                            onChange={(event) => setBatchTimeFormat(event.target.value)}
                            className="ui-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">文字颜色</div>
                          <input
                            type="color"
                            value={batchTimeColor}
                            onChange={(event) => setBatchTimeColor(event.target.value)}
                            className="ui-input h-[42px] w-full px-2 py-1 rounded-lg"
                          />
                        </div>
                      </div>
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">字体</div>
                          <select
                            value={batchTimeFontPath}
                            onChange={(event) => setBatchTimeFontPath(event.target.value)}
                            className="ui-input w-full px-2 py-2 rounded-lg text-xs"
                          >
                            <option value="">默认字体</option>
                            {batchFonts.map((font) => (
                              <option key={`${font.path}-${font.style}`} value={font.path}>
                                {formatWatermarkFontLabel(font)}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <div className="mb-1 flex items-center justify-between text-[11px] ui-text-dim">
                            <span>文字外框</span>
                            <label className="flex items-center gap-1">
                              <input
                                type="checkbox"
                                checked={batchTimeStrokeEnabled}
                                onChange={(event) => setBatchTimeStrokeEnabled(event.target.checked)}
                              />
                              显示
                            </label>
                          </div>
                          <input
                            type="color"
                            value={batchTimeStrokeColor}
                            disabled={!batchTimeStrokeEnabled}
                            onChange={(event) => setBatchTimeStrokeColor(event.target.value)}
                            className="ui-input h-[38px] w-full px-2 py-1 rounded-lg disabled:opacity-50"
                          />
                        </div>
                      </div>
                      {!batchShowClock ? (
                        <div className="media-studio-warning-note rounded-lg border px-3 py-2 text-xs">
                          已关闭具体时分，只显示日期（格式中的 HH:mm 等时间部分会自动隐藏）。
                        </div>
                      ) : null}
                      <div>
                        <div className="mb-1 flex items-center justify-between text-[11px] ui-text-dim">
                          <span>当前方向字号</span>
                          <span>{Math.round(batchTimeSlot.fontSize * 1000) / 10}% 短边</span>
                        </div>
                        <input
                          type="range"
                          min={10}
                          max={120}
                          value={Math.round(batchTimeSlot.fontSize * 1000)}
                          onChange={(event) =>
                            setBatchTimeSlots((current) => ({
                              ...current,
                              [batchPreviewOrientation]: {
                                ...current[batchPreviewOrientation],
                                fontSize: clamp(Number(event.target.value) / 1000, 0.01, 0.12),
                              },
                            }))
                          }
                          className="w-full"
                        />
                      </div>
                    </>
                  ) : null}
                </div>
              </div>

              <button
                type="button"
                onClick={() => void handleAddBatchWatermark()}
                disabled={isSubmitting || !batchSourceDir.trim()}
                className="ui-btn-primary media-studio-primary-btn py-3 px-6 rounded-lg font-medium flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isSubmitting ? <Loader2 size={18} className="animate-spin" /> : <Wand2 size={18} />}
                {isSubmitting ? "处理中..." : "开始批量加水印"}
              </button>
            </>
          )}

          {batchMessage ? (
            <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">{batchMessage}</div>
          ) : null}

          {error ? (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">{error}</div>
          ) : null}
        </div>

        {toolMode === "batch" ? (
          <div className="media-studio-panel flex-1 flex flex-col gap-4 bg-white/5 backdrop-blur-md p-5 rounded-xl border border-white/10 h-full shadow-xl min-w-0">
            <div className="media-result-header flex items-start justify-between gap-4">
              <div className="media-result-header-copy">
                <h2 className="media-result-title font-semibold text-gray-200">水印素材与位置</h2>
                <p className="media-result-help text-sm text-gray-500 mt-1">
                  上传素材并在左侧照片上拖动调整；横版与竖版分别配置，批量处理不展示单张结果
                </p>
              </div>
            </div>
            <div className="flex-1 min-h-0 overflow-y-auto space-y-4 pr-1">
                <div>
                  <div className="flex items-center justify-between gap-3 mb-2">
                    <div className="text-sm font-medium ui-text-muted">水印素材</div>
                    <button
                      type="button"
                      onClick={() => batchMaterialInputRef.current?.click()}
                      className="text-xs rounded-lg px-3 py-1.5 border border-[color:var(--border)] bg-[color:var(--panel-bg)] ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)] transition"
                    >
                      上传素材
                    </button>
                  </div>
                  <input
                    ref={batchMaterialInputRef}
                    type="file"
                    accept="image/*"
                    multiple
                    className="hidden"
                    onChange={handleBatchMaterialChange}
                  />
                  {batchMaterials.length === 0 ? (
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() => batchMaterialInputRef.current?.click()}
                      className="w-full rounded-xl border border-dashed border-white/15 bg-black/20 p-4 text-left transition hover:bg-black/25"
                    >
                      <div className="flex items-center gap-3">
                        <div className="w-11 h-11 rounded-lg bg-[color:var(--panel-hover)] flex items-center justify-center ui-accent-text">
                          <ImagePlus size={18} />
                        </div>
                        <div>
                          <div className="text-sm ui-text">点击上传水印素材图片</div>
                          <div className="text-xs ui-text-dim mt-1">支持多张素材，例如状态栏、Logo、时间条等</div>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {batchMaterials.map((item) => (
                        <div
                          key={item.id}
                          className={`flex items-center gap-3 rounded-lg border px-2 py-2 transition ${
                            batchSelectedMaterialId === item.id
                              ? "media-studio-item-card media-studio-item-card--active"
                              : "media-studio-item-card"
                          }`}
                        >
                          <img src={item.previewUrl} alt={item.file.name} className="h-10 w-10 rounded-md object-contain bg-black/30" />
                          <button
                            type="button"
                            onClick={() => setBatchSelectedMaterialId(item.id)}
                            className="flex-1 truncate text-left text-xs ui-text-dim hover:text-[color:var(--text)] transition"
                          >
                            {item.file.name}
                          </button>
                          <button
                            type="button"
                            onClick={() => removeBatchMaterial(item.id)}
                            className="shrink-0 rounded-md p-1 hover:bg-[color:var(--panel-hover)] transition"
                            aria-label={`移除 ${item.file.name}`}
                          >
                            <X size={12} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="media-studio-surface-subtle rounded-xl border p-3 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-sm font-medium ui-text-muted">素材位置</div>
                      <div className="text-[11px] ui-text-dim mt-1">拖动预览中的素材或时间可调整位置，横版和竖版分别配置</div>
                    </div>
                    <div className="flex items-center gap-2">
                      {(["landscape", "portrait"] as const).map((orientation) => (
                        <button
                          key={orientation}
                          type="button"
                          onClick={() => setBatchPreviewOrientation(orientation)}
                          className={`text-xs rounded-lg px-3 py-1.5 border transition ${
                            batchPreviewOrientation === orientation
                              ? "ui-badge-accent"
                              : "border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)]"
                          }`}
                        >
                          {orientation === "landscape" ? "横版" : "竖版"}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="w-full flex justify-center">
                    <div
                      ref={batchPreviewRef}
                      onPointerMove={handleBatchPreviewPointerMove}
                      onPointerUp={endBatchDrag}
                      onPointerCancel={endBatchDrag}
                      className="relative overflow-hidden rounded-lg border border-white/15 select-none"
                      style={{
                        width: batchPreviewOrientation === "landscape" ? "100%" : "62%",
                        aspectRatio: batchPreviewAspect,
                        touchAction: "none",
                        background:
                          "radial-gradient(circle at 30% 25%, rgba(94,124,168,0.55), transparent 55%), linear-gradient(135deg, #2c3442 0%, #475569 55%, #1f2937 100%)",
                      }}
                    >
                      {batchActiveSample ? (
                        <img
                          src={batchActiveSample.data_url}
                          alt={batchActiveSample.filename}
                          draggable={false}
                          className="absolute inset-0 h-full w-full object-fill"
                        />
                      ) : null}
                      <div className="absolute inset-x-0 bottom-1 text-center text-[10px] text-white/55">
                        {batchActiveSample
                          ? `真实照片预览 · ${batchActiveSample.filename}`
                          : batchPreviewOrientation === "landscape"
                            ? "横版照片预览"
                            : "竖版照片预览"}
                      </div>
                      {batchMaterials.map((item) => {
                        const slot = item[batchPreviewOrientation];
                        const scaleFactor = getBatchMaterialScaleFactor(slot);
                        return (
                          <img
                            key={item.id}
                            src={item.previewUrl}
                            alt={item.file.name}
                            draggable={false}
                            onPointerDown={(event) => startBatchDrag(event, "material", item.id)}
                            className="absolute cursor-move"
                            style={{
                              left: `${slot.x * 100}%`,
                              top: `${slot.y * 100}%`,
                              width: `${Math.max(1, slot.width * scaleFactor * batchPreviewShortSide)}px`,
                              height: `${Math.max(1, slot.height * scaleFactor * batchPreviewShortSide)}px`,
                              objectFit: "fill",
                              opacity: item.opacity,
                              visibility: scaleFactor <= 0 ? "hidden" : "visible",
                              outline:
                                batchSelectedMaterialId === item.id
                                  ? "1px dashed rgba(96, 165, 250, 0.95)"
                                  : "1px dashed rgba(255, 255, 255, 0.28)",
                              outlineOffset: 2,
                            }}
                          />
                        );
                      })}
                      {batchAddressEnabled && batchAddressText.trim() ? (
                        <div
                          onPointerDown={(event) => startBatchDrag(event, "address")}
                          className="absolute cursor-move break-all font-bold"
                          style={{
                            left: `${batchAddressSlot.x * 100}%`,
                            top: `${batchAddressSlot.y * 100}%`,
                            width: `${Math.max(
                              1,
                              batchPreviewWidth -
                                batchAddressSlot.x * batchPreviewWidth -
                                Math.max(12, batchPreviewWidth * 0.03)
                            )}px`,
                            fontSize: `${batchAddressPreviewFontSize}px`,
                            lineHeight: 1.2,
                            fontFamily: batchAddressFontFamily || undefined,
                            color: batchAddressColor,
                            WebkitTextStroke: batchAddressStrokeEnabled
                              ? `1px ${batchAddressStrokeColor}`
                              : undefined,
                            textShadow: "0 1px 3px rgba(0,0,0,0.85)",
                          }}
                        >
                          {batchAddressText}
                        </div>
                      ) : null}
                      {batchTimeEnabled ? (
                        <div
                          onPointerDown={(event) => startBatchDrag(event, "time")}
                          className="absolute cursor-move break-all font-bold"
                          style={{
                            left: `${batchTimeSlot.x * 100}%`,
                            top: `${batchTimeSlot.y * 100}%`,
                            width: `${Math.max(
                              1,
                              batchPreviewWidth -
                                batchTimeSlot.x * batchPreviewWidth -
                                Math.max(12, batchPreviewWidth * 0.03)
                            )}px`,
                            fontSize: `${batchTimePreviewFontSize}px`,
                            lineHeight: 1.2,
                            fontFamily: batchTimeFontFamily || undefined,
                            color: batchTimeColor,
                            WebkitTextStroke: batchTimeStrokeEnabled
                              ? `1px ${batchTimeStrokeColor}`
                              : undefined,
                            textShadow: "0 1px 3px rgba(0,0,0,0.85)",
                          }}
                        >
                          {batchTimeSampleText}
                        </div>
                      ) : null}
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => void handleRenderBatchPreview()}
                      disabled={batchServerPreviewLoading || !batchSourceDir.trim()}
                      className="text-xs rounded-lg px-3 py-1.5 border border-[color:var(--border)] bg-[color:var(--panel-bg)] ui-text-dim hover:bg-[color:var(--panel-hover)] hover:text-[color:var(--text)] transition disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {batchServerPreviewLoading ? "渲染中..." : "按当前设置渲染真实照片"}
                    </button>
                    {batchServerPreview ? (
                      <span className="truncate text-[10px] ui-text-dim">
                        服务端实际效果 · {batchServerPreview.filename}
                      </span>
                    ) : null}
                  </div>
                  {batchServerPreview ? (
                    <img
                      src={batchServerPreview.data_url}
                      alt="服务端渲染效果"
                      className="max-h-[240px] w-full rounded-lg border border-white/15 object-contain bg-black/30"
                    />
                  ) : null}

                  {selectedBatchMaterial && batchActiveSlot ? (
                    <div className="space-y-2 rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] p-3">
                      <div className="truncate text-xs ui-text">{selectedBatchMaterial.file.name}</div>
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-[11px] ui-text-dim">等比例大小</span>
                        <label className="flex items-center gap-2 text-[11px] ui-text-dim">
                          <input
                            type="checkbox"
                            checked={selectedBatchMaterial.lockAspect}
                            onChange={() => toggleBatchMaterialLockAspect(selectedBatchMaterial.id)}
                          />
                          锁定宽高比
                        </label>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">宽度（%短边）</div>
                          <input
                            type="number"
                            min={1}
                            max={200}
                            value={Math.round(batchActiveSlot.width * 100)}
                            onChange={(event) =>
                              updateBatchMaterialWidth(
                                selectedBatchMaterial.id,
                                batchPreviewOrientation,
                                Number(event.target.value) || 1
                              )
                            }
                            className="ui-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">高度（%短边）</div>
                          <input
                            type="number"
                            min={1}
                            max={200}
                            disabled={selectedBatchMaterial.lockAspect}
                            value={Math.round(batchActiveSlot.height * 100)}
                            onChange={(event) =>
                              updateBatchMaterialSlot(selectedBatchMaterial.id, batchPreviewOrientation, {
                                height: clamp((Number(event.target.value) || 1) / 100, 0.01, 2),
                              })
                            }
                            className="ui-input w-full px-3 py-2 rounded-lg disabled:opacity-50"
                          />
                        </div>
                      </div>
                      <div>
                        <div className="mb-1 flex items-center justify-between text-[11px] ui-text-dim">
                          <span>大小调节</span>
                          <span>
                            {batchActiveSlot.scale > 0 ? "+" : ""}
                            {Math.round(batchActiveSlot.scale)}%
                          </span>
                        </div>
                        <input
                          type="range"
                          min={-100}
                          max={200}
                          step={1}
                          value={Math.round(batchActiveSlot.scale)}
                          onChange={(event) =>
                            updateBatchMaterialSlot(selectedBatchMaterial.id, batchPreviewOrientation, {
                              scale: clamp(Number(event.target.value), -100, 200),
                            })
                          }
                          className="w-full"
                        />
                        <div className="text-[10px] ui-text-dim">-100% 隐藏素材，0% 为当前设置尺寸，200% 放大至 3 倍</div>
                      </div>
                      <div>
                        <div className="mb-1 flex items-center justify-between text-[11px] ui-text-dim">
                          <span>透明度</span>
                          <span>{Math.round(selectedBatchMaterial.opacity * 100)}%</span>
                        </div>
                        <input
                          type="range"
                          min={5}
                          max={100}
                          value={Math.round(selectedBatchMaterial.opacity * 100)}
                          onChange={(event) =>
                            setBatchMaterials((current) =>
                              current.map((item) =>
                                item.id === selectedBatchMaterial.id
                                  ? { ...item, opacity: clamp(Number(event.target.value) / 100, 0.05, 1) }
                                  : item
                              )
                            )
                          }
                          className="w-full"
                        />
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">X（%）</div>
                          <input
                            type="number"
                            min={0}
                            max={100}
                            value={Math.round(batchActiveSlot.x * 100)}
                            onChange={(event) =>
                              updateBatchMaterialSlot(selectedBatchMaterial.id, batchPreviewOrientation, {
                                x: clamp(Number(event.target.value) / 100, 0, 1),
                              })
                            }
                            className="ui-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                        <div>
                          <div className="mb-1 text-[11px] ui-text-dim">Y（%）</div>
                          <input
                            type="number"
                            min={0}
                            max={100}
                            value={Math.round(batchActiveSlot.y * 100)}
                            onChange={(event) =>
                              updateBatchMaterialSlot(selectedBatchMaterial.id, batchPreviewOrientation, {
                                y: clamp(Number(event.target.value) / 100, 0, 1),
                              })
                            }
                            className="ui-input w-full px-3 py-2 rounded-lg"
                          />
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div
                      className={
                        batchMaterials.length > 0
                          ? "text-xs ui-text-dim"
                          : "rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] p-3 text-xs ui-text-dim"
                      }
                    >
                      {batchMaterials.length > 0
                        ? "在预览中点击素材可选中，然后调整宽度、高度、大小和透明度。"
                        : "尚未上传素材，可直接拖动预览中的时间文字调整位置。"}
                    </div>
                  )}
                </div>
            </div>
          </div>
        ) : (
        <ResultPreview
          API_BASE={API_BASE}
          result={previewItem}
          isGenerating={isSubmitting}
          error={error}
          onOpenOriginal={() => openOriginalPreview()}
          title={toolMode === "checkin" ? "模板预览" : "处理结果"}
          helpText={
            toolMode === "checkin"
              ? currentTemplateStyleLocked
                ? "已锁定样式，可直接拖动整组位置并通过右下角控制整体缩放"
                : "右侧点击元素即可单独编辑；锁定样式后可整体调整位置和大小"
              : "双击图片打开原图，处理结果会先缓存到左侧图库，按需自定义保存位置"
          }
          customCanvas={
            toolMode === "checkin" ? (
              <CheckinTemplateCanvas
                imageUrl={checkinPreviewUrl}
                templateId={templateId}
                dateText={dateText}
                timeText={timeText}
                locationText={locationText}
                editorState={currentTemplateEditorState}
                styleLocked={currentTemplateStyleLocked}
                selectedElementId={selectedElementId}
                onSelectedElementChange={setSelectedElementId}
                onRenderedElementsChange={setRenderedTemplateElements}
                onLayoutSizeChange={setCheckinLayoutSize}
                onTemplatePositionChange={(nextPosition) => updateCurrentTemplateState({ position: nextPosition })}
                onTemplateScaleChange={updateCurrentTemplateGroupScale}
                onElementOverrideChange={updateElementOverride}
              />
            ) : undefined
          }
        />
        )}
      </div>

      {previewImage?.url ? (
        <div className="media-preview-overlay fixed inset-0 z-[70] bg-black/92 flex items-center justify-center p-6" onClick={() => setPreviewImage(null)}>
          <div className="media-preview-shell w-full h-full flex items-center justify-center overflow-auto">
            <img src={previewImage.url} alt={previewImage.name} className="media-preview-image block w-auto h-auto max-w-full max-h-full object-contain select-none" />
          </div>
        </div>
      ) : null}
    </>
  );
}
