"use client";

import { useEffect, useRef, useState } from "react";
import StampPreview from "./StampPreview";
import {
  STAMP_KIND_LABEL,
  type StampCustomStroke,
  type StampSpec,
} from "./stampSvg";

/** 印章库条目：完整 spec + 做旧/防伪参数 + 缩略图 */
export interface StampLibraryItem {
  id: string;
  name: string;
  savedAt: number;
  spec: StampSpec;
  scratchSeed: number | null;
  distressSeed: number;
  distressIntensity: number;
  wipeSpan: number;
  wipeAngle: number;
  wipeSeverity: number;
  wipeArcWidth: number;
  customStrokes?: StampCustomStroke[];
  thumbnailPng?: string;
}

export const STAMP_LIBRARY_STORAGE_KEY = "stamp-studio-library-v1";
export const STAMP_LIBRARY_STATE_NAMESPACE = "stampStudio";

/** 底部文字 3 槽位的展示命名 */
export const BOTTOM_TEXT_SLOT_LABEL = ["文字A", "文字B", "文字C"];

/** 旧存档只有单条自定义文字（bottomMode/bottomText 等字段），迁移到新 3 槽位结构 */
type LegacyBottomSpec = {
  bottomMode?: "number" | "text";
  bottomText?: string;
  bottomTextSize?: number;
  bottomTextY?: number;
  bottomTextSpacing?: number;
  bottomTextStretch?: number;
};

export const migrateLibraryItem = (item: StampLibraryItem): StampLibraryItem => {
  // 旧圆角版条目（shape "rounded"）已改为直角双框 rect
  const shape = (item.spec.shape as string) === "rounded" ? "rect" : item.spec.shape;
  const baseSpec: StampSpec = { ...item.spec, shape };

  if (Array.isArray(baseSpec.bottomTexts) && baseSpec.bottomTexts.length > 0) {
    return { ...item, spec: baseSpec };
  }
  const legacy = baseSpec as StampSpec & LegacyBottomSpec;
  const isTextMode = legacy.bottomMode === "text";
  const items = [
    {
      enabled: isTextMode,
      text: legacy.bottomText ?? "娱乐专用章",
      size: legacy.bottomTextSize,
      y: legacy.bottomTextY,
      spacing: legacy.bottomTextSpacing,
      stretch: legacy.bottomTextStretch,
    },
    { enabled: false, text: "" },
    { enabled: false, text: "" },
  ];
  return { ...item, spec: { ...baseSpec, bottomTexts: items } };
};

export const createLibraryItemId = () => `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

/** 容器 → 页面的「从印章库载入」请求：按 targetShape 路由到对应分页，nonce 防重复应用 */
export interface PendingLibraryApply {
  item: StampLibraryItem;
  /** 目标页面（圆形页 / 椭圆页 / 方形页 / 法人章页） */
  targetShape: "circle" | "oval" | "rect" | "legal";
  nonce: number;
}

const sanitizeFilename = (value: string) => value.replace(/[\\/:*?"<>|]/g, "").trim();

/** 导出/下载用的文件名：公司-章种-形状 */
export const buildStampTitle = (spec: StampSpec) => {
  const company = sanitizeFilename(spec.companyName || "印章") || "印章";
  const kind = STAMP_KIND_LABEL[spec.kind];
  const shapeLabel =
    spec.shape === "circle"
      ? "圆形"
      : spec.shape === "oval"
        ? "椭圆"
        : spec.shape === "legal"
          ? "法人章"
          : "方形";
  return `${company}-${kind}-${shapeLabel}`;
};

/** 印章库列表项名称：公司 · 章种 */
export const buildLibraryItemName = (spec: StampSpec) => {
  const company = (spec.companyName || "未命名印章").trim();
  return `${company} · ${STAMP_KIND_LABEL[spec.kind]}`;
};

interface LazyStampLibraryPreviewProps {
  item: StampLibraryItem;
  eager?: boolean;
  onApply: () => void;
  onZoom: () => void;
  onExport: (source: SVGSVGElement | string | null) => void;
}

/** 印章库条目预览：滚入可视区才渲染 SVG（旧数据可能带 thumbnailPng 直接显示图片） */
export function LazyStampLibraryPreview({
  item,
  eager = false,
  onApply,
  onZoom,
  onExport,
}: LazyStampLibraryPreviewProps) {
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const [shouldRenderPreview, setShouldRenderPreview] = useState(eager);

  useEffect(() => {
    if (eager || shouldRenderPreview) return;

    const node = buttonRef.current;
    if (!node || typeof IntersectionObserver === "undefined") {
      setShouldRenderPreview(true);
      return;
    }

    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        setShouldRenderPreview(true);
        observer.disconnect();
      }
    }, {
      rootMargin: "240px 0px",
    });

    observer.observe(node);
    return () => observer.disconnect();
  }, [eager, shouldRenderPreview]);

  return (
    <button
      ref={buttonRef}
      type="button"
      onClick={onApply}
      onDoubleClick={onZoom}
      onContextMenu={(e) => {
        e.preventDefault();
        const svg = buttonRef.current?.querySelector("svg") ?? null;
        onExport(item.thumbnailPng ? item.thumbnailPng : svg);
      }}
      className="mt-3 w-full rounded-lg border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:[background-color:var(--panel-hover)] transition flex items-center justify-center p-2 min-h-[132px]"
      title="左键载入预览，双击放大，右键导出 PNG"
    >
      {shouldRenderPreview ? (
        item.thumbnailPng ? (
          <img
            src={item.thumbnailPng}
            alt={item.name}
            className="max-w-full max-h-[160px] object-contain"
            draggable={false}
          />
        ) : (
          <StampPreview
            spec={item.spec}
            size={180}
            scratchSeed={item.scratchSeed}
            distressSeed={item.distressSeed}
            distressIntensity={item.distressIntensity ?? 75}
            wipeSpan={item.wipeSpan ?? 30}
            wipeAngle={item.wipeAngle ?? 180}
            wipeSeverity={item.wipeSeverity ?? 50}
            wipeArcWidth={item.wipeArcWidth ?? 60}
            customStrokes={item.customStrokes}
            renderQuality="thumbnail"
          />
        )
      ) : (
        <div className="flex h-full w-full items-center justify-center rounded-lg border border-dashed border-[color:var(--border)] text-[11px] ui-text-muted">
          预览按可视区域加载
        </div>
      )}
    </button>
  );
}