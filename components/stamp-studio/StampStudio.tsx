"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BookmarkPlus, Image as ImageIcon, Stamp as StampIcon, Trash2 } from "lucide-react";
import StampPreview from "./StampPreview";
import {
  STAMP_KIND_LABEL,
  type StampSpec,
} from "./stampSvg";

export interface StampStudioProps {
  onStatusUpdate?: (status: {
    statusText: string;
    wordCount: number;
    charCount: number;
    progress: number;
    isIndeterminate: boolean;
  }) => void;
  collapsed?: boolean;
}

interface StampLibraryItem {
  id: string;
  name: string;
  savedAt: number;
  spec: StampSpec;
  scratchSeed: number;
  distressSeed: number;
  distressIntensity: number;
  wipeSpan: number;
  wipeAngle: number;
  wipeSeverity: number;
  wipeArcWidth: number;
  thumbnailPng?: string;
}

const STAMP_LIBRARY_STORAGE_KEY = "stamp-studio-library-v1";
const STAMP_LIBRARY_STATE_NAMESPACE = "stampStudio";

const DEFAULT_SPEC: StampSpec = {
  shape: "circle",
  kind: "official",
  companyName: "北京某某科技应用有限公司",
  taxNumber: "9111010810285325",
  stampNumber: "1108102853251",
  centerMark: "star",
  distressed: false,
};

const normalizeDigits = (value: string) => value.replace(/\D+/g, "");

const buildStampPrefix = (taxNumber: string) => {
  const digits = normalizeDigits(taxNumber);
  return digits.slice(2, 6).padEnd(4, "0");
};

const randomDigits = (length: number) => {
  let result = "";
  for (let i = 0; i < length; i += 1) {
    result += Math.floor(Math.random() * 10).toString();
  }
  return result;
};

const buildStampNumber = (taxNumber: string, currentValue?: string) => {
  const prefix = buildStampPrefix(taxNumber);
  const digits = normalizeDigits(currentValue || "");
  const suffixSource = digits.startsWith(prefix) ? digits.slice(prefix.length) : digits;
  const suffix = (suffixSource || randomDigits(9)).slice(0, 9).padEnd(9, randomDigits(9));
  return `${prefix}${suffix}`.slice(0, 13);
};

const createLibraryItemId = () => `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

const sanitizeFilename = (value: string) => value.replace(/[\\/:*?"<>|]/g, "").trim();

const buildStampTitle = (spec: StampSpec) => {
  const company = sanitizeFilename(spec.companyName || "印章") || "印章";
  const kind = STAMP_KIND_LABEL[spec.kind];
  const shapeLabel = spec.shape === "circle" ? "圆形" : spec.shape === "square" ? "方形" : "椭圆";
  return `${company}-${kind}-${shapeLabel}`;
};

const buildLibraryItemName = (spec: StampSpec) => {
  const company = (spec.companyName || "未命名印章").trim();
  return `${company} · ${STAMP_KIND_LABEL[spec.kind]}`;
};

const downloadBlob = (blob: Blob, filename: string) => {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  URL.revokeObjectURL(url);
  document.body.removeChild(a);
};

const serializeSvgForExport = (
  svg: SVGSVGElement,
  options?: {
    transparentBackground?: boolean;
  },
) => {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const computed = getComputedStyle(document.documentElement);
  const ink = computed.getPropertyValue("--stamp-ink").trim();
  const paper = computed.getPropertyValue("--stamp-paper").trim();
  const font = computed.getPropertyValue("--stamp-font").trim();
  const textFont = computed.getPropertyValue("--stamp-text-font").trim();
  const digitFont = computed.getPropertyValue("--stamp-digit-font").trim();

  const existingStyle = clone.getAttribute("style") || "";
  const inlineVars = `--stamp-ink:${ink || "rgb(232 58 58)"};--stamp-paper:${paper || "rgb(247 247 247)"};--stamp-font:${font || "serif"};--stamp-text-font:${textFont || "serif"};--stamp-digit-font:${digitFont || "sans-serif"};`;
  clone.setAttribute("style", `${existingStyle}${existingStyle ? ";" : ""}${inlineVars}`);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");

  if (options?.transparentBackground) {
    const bg = clone.querySelector('[data-stamp-export-bg="true"]');
    bg?.parentNode?.removeChild(bg);
  }

  return new XMLSerializer().serializeToString(clone);
};

interface LazyStampLibraryPreviewProps {
  item: StampLibraryItem;
  eager?: boolean;
  onApply: () => void;
  onZoom: () => void;
  onExport: (source: SVGSVGElement | string | null) => void;
}

function LazyStampLibraryPreview(props: LazyStampLibraryPreviewProps) {
  const { item, eager = false, onApply, onZoom, onExport } = props;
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

export default function StampStudio(props: StampStudioProps) {
  const { onStatusUpdate, collapsed = false } = props;
  const [spec, setSpec] = useState<StampSpec>(DEFAULT_SPEC);
  const [exportSize, setExportSize] = useState(1024);
  const [scratchSeed, setScratchSeed] = useState(() => Math.floor(Math.random() * 1_000_000_000));
  const [distressSeed, setDistressSeed] = useState(() => Math.floor(Math.random() * 1_000_000_000));
  const [distressIntensity, setDistressIntensity] = useState(75);
  const [wipeSpan, setWipeSpan] = useState(30);
  const [wipeAngle, setWipeAngle] = useState(180);
  const [wipeSeverity, setWipeSeverity] = useState(50);
  const [wipeArcWidth, setWipeArcWidth] = useState(60);
  const [stampLibrary, setStampLibrary] = useState<StampLibraryItem[]>([]);
  const [zoomedLibraryItem, setZoomedLibraryItem] = useState<StampLibraryItem | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const hasLoadedLibraryRef = useRef(false);
  const isLoadingLibraryRef = useRef(false);
  const pendingLibrarySaveRef = useRef<StampLibraryItem[] | null>(null);
  const librarySaveTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  const stampTitle = useMemo(() => {
    return buildStampTitle(spec);
  }, [spec.companyName, spec.kind, spec.shape]);

  const updateSpec = useCallback((patch: Partial<StampSpec>) => {
    setSpec((prev) => ({ ...prev, ...patch }));
  }, []);

  useEffect(() => {
    const loadStampLibrary = async () => {
      isLoadingLibraryRef.current = true;
      try {
        const savedState = await window.electronAPI?.loadAppState(STAMP_LIBRARY_STATE_NAMESPACE);
        const diskLibrary = Array.isArray(savedState?.stampLibrary) ? savedState.stampLibrary as StampLibraryItem[] : null;
        if (diskLibrary) {
          setStampLibrary(diskLibrary);
          window.localStorage.setItem(STAMP_LIBRARY_STORAGE_KEY, JSON.stringify(diskLibrary));
          return;
        }

        const raw = window.localStorage.getItem(STAMP_LIBRARY_STORAGE_KEY);
        if (!raw) {
          setStampLibrary([]);
          return;
        }

        const parsed = JSON.parse(raw) as StampLibraryItem[];
        if (Array.isArray(parsed)) {
          setStampLibrary(parsed);
        } else {
          setStampLibrary([]);
        }
      } catch {
        setStampLibrary([]);
      } finally {
        hasLoadedLibraryRef.current = true;
        isLoadingLibraryRef.current = false;
      }
    };

    loadStampLibrary();

    return () => {
      if (librarySaveTimeoutRef.current) {
        clearTimeout(librarySaveTimeoutRef.current);
        librarySaveTimeoutRef.current = null;
      }

      if (pendingLibrarySaveRef.current) {
        const latestLibrary = pendingLibrarySaveRef.current;
        window.localStorage.setItem(STAMP_LIBRARY_STORAGE_KEY, JSON.stringify(latestLibrary));
        void window.electronAPI?.saveAppState(STAMP_LIBRARY_STATE_NAMESPACE, {
          stampLibrary: latestLibrary,
        });
        pendingLibrarySaveRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (!hasLoadedLibraryRef.current || isLoadingLibraryRef.current) return;

    window.localStorage.setItem(STAMP_LIBRARY_STORAGE_KEY, JSON.stringify(stampLibrary));
    pendingLibrarySaveRef.current = stampLibrary;

    if (librarySaveTimeoutRef.current) {
      clearTimeout(librarySaveTimeoutRef.current);
    }

    librarySaveTimeoutRef.current = setTimeout(() => {
      const latestLibrary = pendingLibrarySaveRef.current;
      if (!latestLibrary) return;
      void window.electronAPI?.saveAppState(STAMP_LIBRARY_STATE_NAMESPACE, {
        stampLibrary: latestLibrary,
      });
      pendingLibrarySaveRef.current = null;
      librarySaveTimeoutRef.current = null;
    }, 300);
  }, [stampLibrary]);

  const regenerateStampNumber = useCallback(() => {
    setSpec((prev) => ({
      ...prev,
      stampNumber: `${buildStampPrefix(prev.taxNumber)}${randomDigits(9)}`,
    }));
  }, []);

  const saveToLibrary = useCallback(async () => {
    const item: StampLibraryItem = {
      id: createLibraryItemId(),
      name: buildLibraryItemName(spec),
      savedAt: Date.now(),
      spec: { ...spec },
      scratchSeed,
      distressSeed,
      distressIntensity,
      wipeSpan,
      wipeAngle,
      wipeSeverity,
      wipeArcWidth,
    };

    // Render PNG thumbnail
    if (svgRef.current) {
      try {
        const svgText = serializeSvgForExport(svgRef.current, { transparentBackground: true });
        const svgBlob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
        const svgUrl = URL.createObjectURL(svgBlob);
        const pngDataUrl = await new Promise<string | null>((resolve) => {
          const img = new Image();
          img.onload = () => {
            const canvas = document.createElement("canvas");
            canvas.width = 380;
            canvas.height = 380;
            const ctx = canvas.getContext("2d");
            if (!ctx) { URL.revokeObjectURL(svgUrl); resolve(null); return; }
            ctx.clearRect(0, 0, 380, 380);
            ctx.drawImage(img, 0, 0, 380, 380);
            canvas.toBlob((blob) => {
              URL.revokeObjectURL(svgUrl);
              if (!blob) { resolve(null); return; }
              const reader = new FileReader();
              reader.onload = () => resolve(reader.result as string);
              reader.onerror = () => resolve(null);
              reader.readAsDataURL(blob);
            }, "image/png");
          };
          img.onerror = () => { URL.revokeObjectURL(svgUrl); resolve(null); };
          img.src = svgUrl;
        });
        if (pngDataUrl) item.thumbnailPng = pngDataUrl;
      } catch { /* ignore render errors */ }
    }

    setStampLibrary((prev) => [item, ...prev].slice(0, 48));
    onStatusUpdate?.({
      statusText: "已保存到印章库",
      wordCount: 0,
      charCount: 0,
      progress: 100,
      isIndeterminate: false,
    });
  }, [distressIntensity, distressSeed, onStatusUpdate, scratchSeed, spec]);

  const applyLibraryItem = useCallback((item: StampLibraryItem) => {
    setSpec({ ...item.spec });
    setScratchSeed(item.scratchSeed);
    setDistressSeed(item.distressSeed);
    if (item.distressIntensity != null) setDistressIntensity(item.distressIntensity);
    if (item.wipeSpan != null) setWipeSpan(item.wipeSpan);
    if (item.wipeAngle != null) setWipeAngle(item.wipeAngle);
    if (item.wipeSeverity != null) setWipeSeverity(item.wipeSeverity);
    if (item.wipeArcWidth != null) setWipeArcWidth(item.wipeArcWidth);
    onStatusUpdate?.({
      statusText: "已从印章库载入",
      wordCount: 0,
      charCount: 0,
      progress: 100,
      isIndeterminate: false,
    });
  }, [onStatusUpdate]);

  const deleteLibraryItem = useCallback((id: string) => {
    setStampLibrary((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const exportSvgElementAsPng = useCallback(async (svg: SVGSVGElement, filename: string, pendingText = "正在导出 PNG…") => {
    onStatusUpdate?.({
      statusText: pendingText,
      wordCount: 0,
      charCount: 0,
      progress: 20,
      isIndeterminate: true,
    });

    const svgText = serializeSvgForExport(svg, {
      transparentBackground: true,
    });
    const svgBlob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
    const svgUrl = URL.createObjectURL(svgBlob);

    const img = new Image();
    const result = await new Promise<Blob | null>((resolve) => {
      img.onload = () => {
        const canvas = document.createElement("canvas");
        canvas.width = exportSize;
        canvas.height = exportSize;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          URL.revokeObjectURL(svgUrl);
          resolve(null);
          return;
        }

        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

        canvas.toBlob((blob) => {
          URL.revokeObjectURL(svgUrl);
          resolve(blob);
        }, "image/png");
      };
      img.onerror = () => {
        URL.revokeObjectURL(svgUrl);
        resolve(null);
      };
      img.src = svgUrl;
    });

    if (!result) {
      onStatusUpdate?.({
        statusText: "PNG 导出失败",
        wordCount: 0,
        charCount: 0,
        progress: 100,
        isIndeterminate: false,
      });
      return;
    }

    downloadBlob(result, `${sanitizeFilename(filename) || "印章"}.png`);
    onStatusUpdate?.({
      statusText: "PNG 已导出",
      wordCount: 0,
      charCount: 0,
      progress: 100,
      isIndeterminate: false,
    });
  }, [exportSize, onStatusUpdate]);

  const exportPng = useCallback(async () => {
    if (!svgRef.current) return;
    await exportSvgElementAsPng(svgRef.current, stampTitle);
  }, [exportSvgElementAsPng, stampTitle]);

  const exportLibraryItemPng = useCallback(async (item: StampLibraryItem, source: SVGSVGElement | string | null) => {
    if (!source) return;
    if (typeof source === "string") {
      // PNG data URL — download directly
      const a = document.createElement("a");
      a.href = source;
      a.download = `${buildStampTitle(item.spec)}.png`;
      a.click();
      return;
    }
    await exportSvgElementAsPng(source, buildStampTitle(item.spec), "正在导出库中印章 PNG…");
  }, [exportSvgElementAsPng]);

  const activeBtnClass = "border border-[color:var(--accent)] [background-color:var(--accent-soft)] text-[color:var(--text)]";
  const idleBtnClass = "border border-[color:var(--border)] [background-color:var(--panel-bg)] text-[color:var(--text-muted)] hover:[background-color:var(--panel-hover)] hover:text-[color:var(--text)]";

  return (
    <div className="h-full w-full flex overflow-hidden">
      <div
        className={`shrink-0 overflow-hidden transition-[width,opacity,transform,margin] duration-300 ease-in-out ${
          collapsed ? "w-0 opacity-0 -translate-x-4 mr-0" : "w-[280px] opacity-100 translate-x-0 mr-3"
        }`}
      >
        <div className="h-full ui-panel border rounded-xl overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-[color:var(--border)] flex items-center justify-between">
            <div>
              <div className="text-sm font-semibold ui-text">印章库</div>
              <div className="text-[11px] ui-text-muted mt-0.5">{stampLibrary.length} 个已保存印章</div>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto p-3 space-y-3">
            {stampLibrary.length === 0 ? (
              <div className="h-full min-h-[180px] rounded-xl border border-dashed border-[color:var(--border)] flex items-center justify-center px-4 text-center text-xs ui-text-muted">
                还没有保存的印章
              </div>
            ) : (
              stampLibrary.map((item, index) => (
                <div
                  key={item.id}
                  className="rounded-xl border border-[color:var(--border)] ui-panel-strong overflow-hidden"
                >
                  <div className="p-3">
                    <div className="flex items-start gap-2">
                      <button
                        type="button"
                        onClick={() => applyLibraryItem(item)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="text-sm ui-text font-medium truncate">{item.name}</div>
                        <div className="text-[11px] ui-text-muted mt-1">
                          {new Date(item.savedAt).toLocaleString()}
                        </div>
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteLibraryItem(item.id)}
                        className="shrink-0 p-1.5 rounded-lg hover:[background-color:var(--panel-bg)] ui-text-dim hover:text-[color:var(--danger)] transition"
                        aria-label="删除印章"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>

                    <LazyStampLibraryPreview
                      item={item}
                      eager={index < 4}
                      onApply={() => applyLibraryItem(item)}
                      onZoom={() => setZoomedLibraryItem(item)}
                      onExport={(svg) => {
                        void exportLibraryItemPng(item, svg);
                      }}
                    />
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      <div className="w-[340px] shrink-0 ui-panel border-r border-[color:var(--border)] h-full overflow-y-auto">
        <div className="p-4 space-y-4">
          <div className="flex items-center gap-2">
            <StampIcon size={16} className="text-[color:var(--text-dim)]" />
            <div className="text-sm font-semibold ui-text">印章生成</div>
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted">公司名称</div>
            <input
              value={spec.companyName}
              onChange={(e) => updateSpec({ companyName: e.target.value })}
              className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
              placeholder="例如：上海某某科技有限公司"
            />
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted">税号（前8位即可）</div>
            <input
              value={spec.taxNumber}
              onChange={(e) => {
                const value = normalizeDigits(e.target.value);
                const newPrefix = buildStampPrefix(value);
                updateSpec({
                  taxNumber: value,
                  // 税号变更时更新前缀，保留原后缀；若后缀为空则随机生成
                  stampNumber: `${newPrefix}${spec.stampNumber.length > 4 ? spec.stampNumber.slice(4) : randomDigits(9)}`,
                });
              }}
              className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
              placeholder="例如：9111010810285325"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <div className="text-xs ui-text-muted">印章编号</div>
              <button
                type="button"
                onClick={regenerateStampNumber}
                className="ml-auto text-[10px] ui-text-dim hover:ui-text"
              >
                随机后9位
              </button>
            </div>
            <input
              value={spec.stampNumber}
              onChange={(e) => {
                // 用户手动编辑时，直接使用输入值（只保留数字），不强制锁定前缀和长度
                updateSpec({
                  stampNumber: normalizeDigits(e.target.value),
                });
              }}
              className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
              placeholder="可自由输入编号数字"
            />
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted">中心标记</div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => updateSpec({ centerMark: "star" })}
                className={`px-3 py-2 rounded-lg text-xs transition ${spec.centerMark === "star" ? activeBtnClass : idleBtnClass}`}
              >
                五角星
              </button>
              <button
                type="button"
                onClick={() => updateSpec({ centerMark: "none" })}
                className={`px-3 py-2 rounded-lg text-xs transition ${spec.centerMark === "none" ? activeBtnClass : idleBtnClass}`}
              >
                无
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted">印泥质感</div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => updateSpec({ distressed: !spec.distressed })}
                className={`flex-1 px-3 py-2 rounded-lg text-xs transition ${spec.distressed ? activeBtnClass : idleBtnClass}`}
              >
                {spec.distressed ? "已开启做旧效果" : "开启做旧效果"}
              </button>
              <button
                type="button"
                onClick={() => setDistressSeed(Math.floor(Math.random() * 1_000_000_000))}
                className={`px-3 py-2 rounded-lg text-xs transition ${idleBtnClass}`}
              >
                残缺随机
              </button>
            </div>
            {spec.distressed ? (
              <div className="space-y-2">
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">减淡</span>
                  <input
                    type="range"
                    min={20}
                    max={100}
                    value={distressIntensity}
                    onChange={(e) => setDistressIntensity(Number(e.target.value))}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-muted w-8">加深</span>
                  <span className="text-[10px] ui-text-dim w-6 text-right">{distressIntensity}%</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">深度</span>
                  <input
                    type="range"
                    min={0}
                    max={80}
                    value={wipeSpan}
                    onChange={(e) => setWipeSpan(Number(e.target.value))}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-muted w-8">向内</span>
                  <span className="text-[10px] ui-text-dim w-6 text-right">{wipeSpan}px</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">弧宽</span>
                  <input
                    type="range"
                    min={10}
                    max={180}
                    value={wipeArcWidth}
                    onChange={(e) => setWipeArcWidth(Number(e.target.value))}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-muted w-8">角度</span>
                  <span className="text-[10px] ui-text-dim w-8 text-right">{wipeArcWidth}°</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">位置</span>
                  <input
                    type="range"
                    min={0}
                    max={360}
                    value={wipeAngle}
                    onChange={(e) => setWipeAngle(Number(e.target.value))}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-muted w-8">角度</span>
                  <span className="text-[10px] ui-text-dim w-8 text-right">{wipeAngle}°</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">显示</span>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={wipeSeverity}
                    onChange={(e) => setWipeSeverity(Number(e.target.value))}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-muted w-8">消失</span>
                  <span className="text-[10px] ui-text-dim w-8 text-right">{wipeSeverity}%</span>
                </div>
              </div>
            ) : null}
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted">防伪印</div>
            <button
              type="button"
              disabled={spec.shape !== "circle"}
              onClick={() => setScratchSeed(Math.floor(Math.random() * 1_000_000_000))}
              className={`w-full px-3 py-2 rounded-lg text-xs transition ${spec.shape === "circle" ? idleBtnClass : "opacity-50 cursor-not-allowed"} `}
            >
              随机生成防伪印
            </button>
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted leading-relaxed">导出插入到文档内后，图片尺寸大小设置为4.75厘米X4.75厘米，打印出来就是真实印章大小。</div>
          </div>

          <div className="pt-2 flex items-center gap-2">
            <button
              type="button"
              onClick={saveToLibrary}
              className={`flex-1 rounded-lg px-3 py-2 text-sm flex items-center justify-center gap-2 transition ${idleBtnClass}`}
            >
              <BookmarkPlus size={14} />
              保存到库
            </button>
            <button
              type="button"
              onClick={exportPng}
              className="ui-btn-primary stamp-export-btn-primary flex-1 rounded-lg px-3 py-2 text-sm flex items-center justify-center gap-2"
            >
              <ImageIcon size={14} />
              导出印章
            </button>
          </div>
        </div>
      </div>

      <div className="flex-1 h-full overflow-hidden">
        <div className="h-full w-full flex items-center justify-center p-6">
          <StampPreview ref={svgRef} spec={spec} size={420} scratchSeed={scratchSeed} distressSeed={distressSeed} distressIntensity={distressIntensity} wipeSpan={wipeSpan} wipeAngle={wipeAngle} wipeSeverity={wipeSeverity} wipeArcWidth={wipeArcWidth} />
        </div>
      </div>

      {zoomedLibraryItem ? (
        <div
          className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm flex items-center justify-center p-6"
          onClick={() => setZoomedLibraryItem(null)}
        >
          {zoomedLibraryItem.thumbnailPng ? (
            <img
              src={zoomedLibraryItem.thumbnailPng}
              alt={zoomedLibraryItem.name}
              className="max-w-[88vw] max-h-[88vh] object-contain drop-shadow-[0_20px_50px_rgba(0,0,0,0.28)]"
              draggable={false}
            />
          ) : (
            <StampPreview
              spec={zoomedLibraryItem.spec}
              size={620}
              scratchSeed={zoomedLibraryItem.scratchSeed}
              distressSeed={zoomedLibraryItem.distressSeed}
              distressIntensity={zoomedLibraryItem.distressIntensity ?? 75}
              wipeSpan={zoomedLibraryItem.wipeSpan ?? 30}
              wipeAngle={zoomedLibraryItem.wipeAngle ?? 180}
              wipeSeverity={zoomedLibraryItem.wipeSeverity ?? 50}
              wipeArcWidth={zoomedLibraryItem.wipeArcWidth ?? 60}
              className="max-w-[88vw] max-h-[88vh] drop-shadow-[0_20px_50px_rgba(0,0,0,0.28)]"
            />
          )}
        </div>
      ) : null}
    </div>
  );
}
