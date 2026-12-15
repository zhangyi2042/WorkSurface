"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent as ReactMouseEvent, ReactNode } from "react";
import { BookmarkPlus, Image as ImageIcon, Stamp as StampIcon } from "lucide-react";
import StampPreview from "./StampPreview";
import {
  clamp,
  normalizeBottomTexts,
  normalizeRectLines,
  OVAL_CENTER_DEFAULT_Y,
  OVAL_FOOTER_DEFAULT_TEXT,
  OVAL_FOOTER_DEFAULT_Y,
  RECT_DIGITS_DEFAULT_Y,
  RECT_LINE_DEFAULT_Y,
  RECT_LINE_LABEL,
  type RectLineItem,
  type StampBottomTextItem,
  type StampCustomStroke,
  type StampSpec,
} from "./stampSvg";
import {
  BOTTOM_TEXT_SLOT_LABEL,
  buildLibraryItemName,
  buildStampTitle,
  createLibraryItemId,
  type PendingLibraryApply,
  type StampLibraryItem,
} from "./stampTypes";
import { STAMP_FONT_OPTIONS } from "./stampSvg";
import {
  exportSvgElementAsPng,
  renderPngThumbnail,
  type StampStatusUpdate,
} from "./stampExport";

/** 印章生成单页（圆形 / 椭圆 / 方形各一个实例，状态互不影响） */
export interface StampStudioPageProps {
  /** 本页印章形状 */
  shape: "circle" | "oval" | "rect" | "legal";
  collapsed?: boolean;
  onStatusUpdate?: StampStatusUpdate;
  /** 容器下发的「从印章库载入」请求（nonce 驱动，仅匹配本页形状时生效） */
  pendingApply: PendingLibraryApply | null;
  onSaveToLibrary: (item: StampLibraryItem) => void;
}

const DEFAULT_SPEC: StampSpec = {
  shape: "circle",
  kind: "official",
  companyName: "北京某某科技应用有限公司",
  taxNumber: "9111010810285325",
  stampNumber: "1108102853251",
  centerMark: "star",
  distressed: false,
  bottomTexts: [
    { enabled: false, text: "娱乐专用章" },
    { enabled: false, text: "" },
    { enabled: false, text: "" },
  ],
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

/** 滑块行（标签 + range + 值展示）：方形页三行参数与圆形页公司名参数共用 */
const SliderRow = ({
  label,
  min,
  max,
  value,
  display,
  step = 1,
  onChange,
}: {
  label: string;
  min: number;
  max: number;
  value: number;
  display: string;
  step?: number;
  onChange: (value: number) => void;
}) => (
  <div className="flex items-center gap-3">
    <span className="text-[10px] ui-text-muted w-8 text-right">{label}</span>
    <input
      type="range"
      min={min}
      max={max}
      step={step}
      value={value}
      onChange={(e) => onChange(Number(e.target.value))}
      className="flex-1 h-1 accent-[color:var(--accent)]"
    />
    <span className="text-[10px] ui-text-dim w-10 text-right">{display}</span>
  </div>
);

/** 椭圆印章内容模块容器：编号徽标 + 标题 + 说明 + 内容区（控制印章内某一类内容） */
const OvalContentModule = ({
  index,
  title,
  hint,
  children,
}: {
  index: string;
  title: string;
  hint?: string;
  children: ReactNode;
}) => (
  <div className="rounded-lg border border-[color:var(--border)] p-3 space-y-2">
    <div className="flex items-center gap-2">
      <span className="shrink-0 w-4 h-4 rounded-full bg-[color:var(--accent-soft)] text-[color:var(--accent)] text-[10px] font-semibold flex items-center justify-center">
        {index}
      </span>
      <div className="min-w-0">
        <div className="text-xs ui-text font-medium">{title}</div>
        {hint ? <div className="text-[10px] ui-text-muted mt-0.5">{hint}</div> : null}
      </div>
    </div>
    {children}
  </div>
);

export default function StampStudioPage(props: StampStudioPageProps) {
  const { shape, onStatusUpdate, pendingApply, onSaveToLibrary } = props;
  const [spec, setSpec] = useState<StampSpec>(() => {
    if (shape === "oval") {
      // 椭圆章（发票专用章）默认值：对齐参考图，中心标记默认无（中部留给税号/发票专用章文字）
      return {
        ...DEFAULT_SPEC,
        shape: "oval",
        companyName: "四川起阳供应链管理有限公司",
        taxNumber: "91510100MAEH24FPX7",
        stampNumber: "5101097013713",
        centerMark: "none",
        ovalFooter: { text: OVAL_FOOTER_DEFAULT_TEXT },
      };
    }
    if (shape === "legal") {
      // 法人章默认值：正方形，三行文字，中心标记默认无
      return {
        ...DEFAULT_SPEC,
        shape: "legal",
        centerMark: "none",
        rectLines: [
          { enabled: true, text: "张三" },
          { enabled: false, text: "" },
          { enabled: false, text: "" },
        ],
      };
    }
    return { ...DEFAULT_SPEC, shape };
  });
  const [scratchSeed, setScratchSeed] = useState<number | null>(() => Math.floor(Math.random() * 1_000_000_000));
  const [distressSeed, setDistressSeed] = useState(() => Math.floor(Math.random() * 1_000_000_000));
  const [distressIntensity, setDistressIntensity] = useState(75);
  const [wipeSpan, setWipeSpan] = useState(30);
  const [wipeAngle, setWipeAngle] = useState(180);
  const [wipeSeverity, setWipeSeverity] = useState(50);
  const [wipeArcWidth, setWipeArcWidth] = useState(60);
  const [drawMode, setDrawMode] = useState(false);
  const [brushWidth, setBrushWidth] = useState(1.2);
  const [customStrokes, setCustomStrokes] = useState<StampCustomStroke[]>([]);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const draftingStrokeRef = useRef(false);
  const appliedNonceRef = useRef<number | null>(null);

  const stampTitle = useMemo(() => buildStampTitle(spec), [spec]);

  // 容器下发「从印章库载入」：形状匹配且 nonce 未应用时全量同步本页状态
  useEffect(() => {
    if (!pendingApply || pendingApply.targetShape !== shape) return;
    if (appliedNonceRef.current === pendingApply.nonce) return;
    appliedNonceRef.current = pendingApply.nonce;
    const item = pendingApply.item;
    setSpec({ ...item.spec, shape });
    setScratchSeed(item.scratchSeed);
    setDistressSeed(item.distressSeed);
    if (item.distressIntensity != null) setDistressIntensity(item.distressIntensity);
    if (item.wipeSpan != null) setWipeSpan(item.wipeSpan);
    if (item.wipeAngle != null) setWipeAngle(item.wipeAngle);
    if (item.wipeSeverity != null) setWipeSeverity(item.wipeSeverity);
    if (item.wipeArcWidth != null) setWipeArcWidth(item.wipeArcWidth);
    setCustomStrokes(item.customStrokes ?? []);
  }, [pendingApply, shape]);

  const updateSpec = useCallback((patch: Partial<StampSpec>) => {
    setSpec((prev) => ({ ...prev, ...patch }));
  }, []);

  // 方形/椭圆/法人章页底部只保留数字：强制禁用 A/B/C（兼容从库载入的旧条目，避免控制可见但印章上不渲染）
  const rawBottomTexts = normalizeBottomTexts(spec.bottomTexts);
  const bottomTextItems = shape === "rect" || shape === "oval" || shape === "legal" ? rawBottomTexts.map((item) => ({ ...item, enabled: false })) : rawBottomTexts;
  const enabledBottomTextCount = bottomTextItems.reduce((count, item) => (item.enabled ? count + 1 : count), 0);

  // 方形页 / 法人章页三行独立文字：未设置过 rectLines 时按公司名拆行派生（兼容旧存档）
  const rectLineItems = shape === "rect" || shape === "legal" ? normalizeRectLines(spec.rectLines, spec.companyName) : [];

  /** 按顺序拼接各启用行文字：行变更时回填 companyName，供导出文件名/库条目命名使用 */
  const rectEffectiveCompany = (items: RectLineItem[]) =>
    items
      .map((item) => (item.enabled ? (item.text ?? "").replace(/\s+/g, "") : ""))
      .join("");

  const toggleRectLine = (index: number) => {
    const items = rectLineItems.map((item) => ({ ...item }));
    const target = items[index];
    target.enabled = !target.enabled;
    const nextCompany = rectEffectiveCompany(items);
    updateSpec({ rectLines: items, ...(nextCompany ? { companyName: nextCompany } : {}) });
  };

  const updateRectLine = (index: number, patch: Partial<RectLineItem>) => {
    const items = rectLineItems.map((item) => ({ ...item }));
    items[index] = { ...items[index], ...patch };
    const nextCompany = rectEffectiveCompany(items);
    updateSpec({ rectLines: items, ...(nextCompany ? { companyName: nextCompany } : {}) });
  };

  const toggleBottomText = (index: number) => {
    const items = bottomTextItems.map((item) => ({ ...item }));
    const target = items[index];
    target.enabled = !target.enabled;
    // 启用时若未设置过位置，按启用文字的启用序号均布，避免重叠
    if (target.enabled && target.y == null) {
      const enabled = items.map((item, i) => ({ item, i })).filter(({ item }) => item.enabled);
      const position = enabled.findIndex(({ i }) => i === index);
      const count = enabled.length;
      target.y = Math.round(clamp(156 + (position - (count - 1) / 2) * 16, 128, 182) * 10) / 10;
    }
    updateSpec({ bottomTexts: items });
  };

  const updateBottomText = (index: number, patch: Partial<StampBottomTextItem>) => {
    const items = bottomTextItems.map((item) => ({ ...item }));
    Object.assign(items[index], patch);
    updateSpec({ bottomTexts: items });
  };

  const regenerateStampNumber = useCallback(() => {
    setSpec((prev) => ({
      ...prev,
      stampNumber: `${buildStampPrefix(prev.taxNumber)}${randomDigits(9)}`,
    }));
  }, []);

  // 手画防伪线：把鼠标位置换算到 SVG viewBox 坐标系
  const getSvgPoint = useCallback((clientX: number, clientY: number) => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return null;
    const vb = svg.viewBox.baseVal;
    return {
      x: ((clientX - rect.left) / rect.width) * vb.width + vb.x,
      y: ((clientY - rect.top) / rect.height) * vb.height + vb.y,
    };
  }, []);

  // 各形状均可手画（预览在圆形/椭圆/方形分支渲染手画线）
  const canDrawStrokes = drawMode;

  const handleDrawStart = useCallback((e: ReactMouseEvent<HTMLDivElement>) => {
    if (!canDrawStrokes) return;
    const pt = getSvgPoint(e.clientX, e.clientY);
    if (!pt) return;
    e.preventDefault();
    draftingStrokeRef.current = true;
    setCustomStrokes((prev) => [...prev, { d: `M ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}`, width: brushWidth }]);
  }, [canDrawStrokes, brushWidth, getSvgPoint]);

  const handleDrawMove = useCallback((e: ReactMouseEvent<HTMLDivElement>) => {
    if (!draftingStrokeRef.current) return;
    const pt = getSvgPoint(e.clientX, e.clientY);
    if (!pt) return;
    setCustomStrokes((prev) => {
      if (prev.length === 0) return prev;
      const last = prev[prev.length - 1];
      return [...prev.slice(0, -1), { ...last, d: `${last.d} L ${pt.x.toFixed(1)} ${pt.y.toFixed(1)}` }];
    });
  }, [getSvgPoint]);

  const handleDrawEnd = useCallback(() => {
    if (!draftingStrokeRef.current) return;
    draftingStrokeRef.current = false;
    // 单击未拖动产生的笔迹（没有线段）直接丢弃
    setCustomStrokes((prev) => {
      if (prev.length === 0) return prev;
      const last = prev[prev.length - 1];
      return last.d.includes("L") ? prev : prev.slice(0, -1);
    });
  }, []);

  const saveToLibrary = useCallback(async () => {
    const item: StampLibraryItem = {
      id: createLibraryItemId(),
      name: buildLibraryItemName(spec),
      savedAt: Date.now(),
      // 当前分页的形状是唯一基准，避免旧 spec 或异步状态把椭圆章保存成其他形状
      spec: { ...spec, shape },
      scratchSeed,
      distressSeed,
      distressIntensity,
      wipeSpan,
      wipeAngle,
      wipeSeverity,
      wipeArcWidth,
      customStrokes,
    };

    // Render PNG thumbnail
    if (svgRef.current) {
      try {
        item.thumbnailPng = (await renderPngThumbnail(svgRef.current)) ?? undefined;
      } catch { /* ignore render errors */ }
    }

    onSaveToLibrary(item);
  }, [customStrokes, distressIntensity, distressSeed, onSaveToLibrary, scratchSeed, shape, spec, wipeAngle, wipeArcWidth, wipeSeverity, wipeSpan]);

  const exportPng = useCallback(async () => {
    if (!svgRef.current) return;
    await exportSvgElementAsPng(svgRef.current, stampTitle, 1024, onStatusUpdate);
  }, [onStatusUpdate, stampTitle]);

  const activeBtnClass = "border border-[color:var(--accent)] [background-color:var(--accent-soft)] text-[color:var(--text)]";
  const idleBtnClass = "border border-[color:var(--border)] [background-color:var(--panel-bg)] text-[color:var(--text-muted)] hover:[background-color:var(--panel-hover)] hover:text-[color:var(--text)]";

  return (
    <div className="flex h-full w-full overflow-hidden">
      <div className="w-[340px] shrink-0 ui-panel border-r border-[color:var(--border)] h-full overflow-y-auto">
        <div className="p-4 space-y-4">
          <div className="flex items-center gap-2">
            <StampIcon size={16} className="text-[color:var(--text-dim)]" />
            <div className="text-sm font-semibold ui-text">印章生成</div>
            <div className={`ml-auto rounded-md px-2 py-0.5 text-[10px] ${activeBtnClass}`}>
              {shape === "circle" ? "圆形" : shape === "oval" ? "椭圆" : shape === "legal" ? "法人章" : "方形"}
            </div>
          </div>

          {shape === "rect" ? (
            <div className="space-y-2">
              <div className="text-xs ui-text-muted">整体形状（宽度不变，调整高矮比例）</div>
              <div className="flex items-center gap-3">
                <span className="text-[10px] ui-text-muted w-8 text-right">矮</span>
                <input
                  type="range"
                  min={50}
                  max={130}
                  value={spec.overallHeight ?? 100}
                  onChange={(e) => updateSpec({ overallHeight: Number(e.target.value) })}
                  className="flex-1 h-1 accent-[color:var(--accent)]"
                />
                <span className="text-[10px] ui-text-muted w-8">高</span>
                <span className="text-[10px] ui-text-dim w-10 text-right">{spec.overallHeight ?? 100}%</span>
              </div>
            </div>
          ) : null}

          {shape === "oval" ? (
            <div className="space-y-3">
              {/* ① 环形文字 · 公司名称 */}
              <OvalContentModule index="①" title="环形文字 · 公司名称" hint="沿椭圆顶部弧形排列">
                <input
                  value={spec.companyName}
                  onChange={(e) => updateSpec({ companyName: e.target.value })}
                  className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
                  placeholder="例如：四川起阳供应链管理有限公司"
                />
                <SliderRow label="大小" min={30} max={130} value={spec.topTextSize ?? 100} display={`${spec.topTextSize ?? 100}%`} onChange={(v) => updateSpec({ topTextSize: v })} />
                <SliderRow label="字距" min={20} max={300} value={spec.topTextSpacing ?? 100} display={`${spec.topTextSpacing ?? 100}%`} onChange={(v) => updateSpec({ topTextSpacing: v })} />
                <SliderRow label="宽窄" min={50} max={160} value={spec.topTextWidth ?? 100} display={`${spec.topTextWidth ?? 100}%`} onChange={(v) => updateSpec({ topTextWidth: v })} />
                <SliderRow label="高矮" min={80} max={160} value={spec.topTextStretch ?? 100} display={`${spec.topTextStretch ?? 100}%`} onChange={(v) => updateSpec({ topTextStretch: v })} />
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">字体</span>
                  <select
                    value={spec.textFont ?? "default"}
                    onChange={(e) => updateSpec({ textFont: e.target.value })}
                    className="flex-1 px-2 py-1 ui-input border rounded-lg text-xs"
                  >
                    {STAMP_FONT_OPTIONS.map((font) => (
                      <option key={font.key} value={font.key}>{font.label}</option>
                    ))}
                  </select>
                </div>
              </OvalContentModule>

              {/* ② 中部横排 · 公司税号 */}
              <OvalContentModule index="②" title="中部横排 · 公司税号" hint="统一社会信用代码（可含字母）">
                <input
                  value={spec.taxNumber}
                  onChange={(e) => {
                    const value = (e.target.value || "").replace(/\s+/g, "").toUpperCase();
                    const newPrefix = buildStampPrefix(value);
                    updateSpec({
                      taxNumber: value,
                      // 税号变更时同步编号前4位（地区码），保留原后缀
                      stampNumber: `${newPrefix}${spec.stampNumber.length > 4 ? spec.stampNumber.slice(4) : randomDigits(9)}`,
                    });
                  }}
                  className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
                  placeholder="例如：91510100MAEH24FPX7"
                />
                <SliderRow label="大小" min={30} max={130} value={spec.ovalCenter?.size ?? 100} display={`${spec.ovalCenter?.size ?? 100}%`} onChange={(v) => updateSpec({ ovalCenter: { ...spec.ovalCenter, size: v } })} />
                <SliderRow label="字距" min={-10} max={10} step={0.5} value={spec.ovalCenter?.spacing ?? 0} display={`${spec.ovalCenter?.spacing ?? 0}`} onChange={(v) => updateSpec({ ovalCenter: { ...spec.ovalCenter, spacing: v } })} />
                <SliderRow label="宽窄" min={50} max={160} value={spec.ovalCenter?.width ?? 100} display={`${spec.ovalCenter?.width ?? 100}%`} onChange={(v) => updateSpec({ ovalCenter: { ...spec.ovalCenter, width: v } })} />
                <SliderRow label="高矮" min={80} max={160} value={spec.ovalCenter?.stretch ?? 100} display={`${spec.ovalCenter?.stretch ?? 100}%`} onChange={(v) => updateSpec({ ovalCenter: { ...spec.ovalCenter, stretch: v } })} />
                <SliderRow label="位置" min={80} max={124} value={spec.ovalCenter?.y ?? OVAL_CENTER_DEFAULT_Y} display={`${Math.round(spec.ovalCenter?.y ?? OVAL_CENTER_DEFAULT_Y)}`} onChange={(v) => updateSpec({ ovalCenter: { ...spec.ovalCenter, y: v } })} />
              </OvalContentModule>

              {/* ③ 下部横排 · 发票专用章 */}
              <OvalContentModule index="③" title="下部横排 · 发票专用章" hint="章种名称">
                <input
                  value={spec.ovalFooter?.text ?? OVAL_FOOTER_DEFAULT_TEXT}
                  onChange={(e) => updateSpec({ ovalFooter: { ...spec.ovalFooter, text: e.target.value } })}
                  className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
                  placeholder="例如：发票专用章"
                />
                <SliderRow label="大小" min={30} max={130} value={spec.ovalFooter?.size ?? 100} display={`${spec.ovalFooter?.size ?? 100}%`} onChange={(v) => updateSpec({ ovalFooter: { ...spec.ovalFooter, size: v } })} />
                <SliderRow label="字距" min={-10} max={10} step={0.5} value={spec.ovalFooter?.spacing ?? 0} display={`${spec.ovalFooter?.spacing ?? 0}`} onChange={(v) => updateSpec({ ovalFooter: { ...spec.ovalFooter, spacing: v } })} />
                <SliderRow label="宽窄" min={50} max={160} value={spec.ovalFooter?.width ?? 100} display={`${spec.ovalFooter?.width ?? 100}%`} onChange={(v) => updateSpec({ ovalFooter: { ...spec.ovalFooter, width: v } })} />
                <SliderRow label="高矮" min={80} max={160} value={spec.ovalFooter?.stretch ?? 100} display={`${spec.ovalFooter?.stretch ?? 100}%`} onChange={(v) => updateSpec({ ovalFooter: { ...spec.ovalFooter, stretch: v } })} />
                <SliderRow label="位置" min={112} max={158} value={spec.ovalFooter?.y ?? OVAL_FOOTER_DEFAULT_Y} display={`${Math.round(spec.ovalFooter?.y ?? OVAL_FOOTER_DEFAULT_Y)}`} onChange={(v) => updateSpec({ ovalFooter: { ...spec.ovalFooter, y: v } })} />
              </OvalContentModule>

              {/* ④ 环形数字 · 印章编号 */}
              <OvalContentModule index="④" title="环形数字 · 印章编号" hint="沿椭圆底部弧形排列">
                <div className="flex items-center gap-2">
                  <input
                    value={spec.stampNumber}
                    onChange={(e) => updateSpec({ stampNumber: normalizeDigits(e.target.value) })}
                    className="flex-1 px-3 py-2 ui-input border rounded-lg text-sm"
                    placeholder="可自由输入编号数字"
                  />
                  <button type="button" onClick={regenerateStampNumber} className="shrink-0 text-[10px] ui-text-dim hover:ui-text whitespace-nowrap">随机后9位</button>
                </div>
                <SliderRow label="大小" min={30} max={130} value={spec.bottomDigitsSize ?? 100} display={`${spec.bottomDigitsSize ?? 100}%`} onChange={(v) => updateSpec({ bottomDigitsSize: v })} />
                <SliderRow label="字距" min={-9} max={30} step={0.5} value={spec.bottomDigitsSpacing ?? 0} display={`${Math.round((1 + (spec.bottomDigitsSpacing ?? 0) / 10) * 100)}%`} onChange={(v) => updateSpec({ bottomDigitsSpacing: v })} />
                <SliderRow label="宽窄" min={50} max={160} value={spec.bottomDigitsWidth ?? 100} display={`${spec.bottomDigitsWidth ?? 100}%`} onChange={(v) => updateSpec({ bottomDigitsWidth: v })} />
                <SliderRow label="高矮" min={80} max={160} value={spec.bottomDigitsStretch ?? 100} display={`${spec.bottomDigitsStretch ?? 100}%`} onChange={(v) => updateSpec({ bottomDigitsStretch: v })} />
                <SliderRow label="位置" min={-16} max={16} value={spec.bottomDigitsY ?? 0} display={`${spec.bottomDigitsY ?? 0}`} onChange={(v) => updateSpec({ bottomDigitsY: v })} />
              </OvalContentModule>
            </div>
          ) : null}

          {shape !== "oval" ? (
          <>
          <div className="space-y-2">
            {shape === "circle" ? (
              <>
                <div className="text-xs ui-text-muted">公司名称</div>
                <input
                  value={spec.companyName}
                  onChange={(e) => updateSpec({ companyName: e.target.value })}
                  className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
                  placeholder="例如：上海某某科技有限公司"
                />
              </>
            ) : null}
            {shape === "rect" || shape === "legal" ? (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[10px] ui-text-muted w-8 text-right">文字行</span>
                  {rectLineItems.map((item, index) => (
                    <button
                      key={index}
                      type="button"
                      onClick={() => toggleRectLine(index)}
                      className={`px-3 py-2 rounded-lg text-xs transition ${item.enabled ? activeBtnClass : idleBtnClass}`}
                    >
                      {RECT_LINE_LABEL[index]}
                    </button>
                  ))}
                </div>
                {rectLineItems.map((item, index) =>
                  item.enabled ? (
                    <div key={index} className="space-y-2 rounded-lg border border-[color:var(--border)] p-3">
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] ui-text-dim shrink-0">{RECT_LINE_LABEL[index]}</span>
                        <input
                          value={item.text ?? ""}
                          onChange={(e) => updateRectLine(index, { text: e.target.value })}
                          className="flex-1 px-3 py-2 ui-input border rounded-lg text-xs"
                          placeholder={`第 ${index + 1} 行文字（例如：财务专用章）`}
                        />
                      </div>
                      <SliderRow
                        label="大小"
                        min={30}
                        max={500}
                        value={item.size ?? 100}
                        display={`${item.size ?? 100}%`}
                        onChange={(v) => updateRectLine(index, { size: v })}
                      />
                      <SliderRow
                        label="字距"
                        min={60}
                        max={160}
                        value={item.spacing ?? 100}
                        display={`${item.spacing ?? 100}%`}
                        onChange={(v) => updateRectLine(index, { spacing: v })}
                      />
                      <SliderRow
                        label="宽窄"
                        min={50}
                        max={160}
                        value={item.width ?? 100}
                        display={`${item.width ?? 100}%`}
                        onChange={(v) => updateRectLine(index, { width: v })}
                      />
                      <SliderRow
                        label="高矮"
                        min={80}
                        max={250}
                        value={item.stretch ?? 100}
                        display={`${item.stretch ?? 100}%`}
                        onChange={(v) => updateRectLine(index, { stretch: v })}
                      />
                      <div className="flex items-center gap-3">
                        <span className="text-[10px] ui-text-muted w-8 text-right">左右</span>
                        <span className="text-[10px] ui-text-dim">左</span>
                        <input
                          type="range"
                          min={-50}
                          max={50}
                          step={1}
                          value={item.xOffset ?? 0}
                          onChange={(e) => updateRectLine(index, { xOffset: Number(e.target.value) })}
                          className="flex-1 h-1 accent-[color:var(--accent)]"
                        />
                        <span className="text-[10px] ui-text-dim">右</span>
                        <span className="text-[10px] ui-text-dim w-10 text-right">{item.xOffset ?? 0}</span>
                      </div>
                      <SliderRow
                        label="高度"
                        min={30}
                        max={150}
                        value={item.y ?? RECT_LINE_DEFAULT_Y[index]}
                        display={`${item.y ?? RECT_LINE_DEFAULT_Y[index]}`}
                        onChange={(v) => updateRectLine(index, { y: v })}
                      />
                      <div className="flex items-center gap-3">
                        <span className="text-[10px] ui-text-muted w-8 text-right">字体</span>
                        <select
                          value={item.font ?? "default"}
                          onChange={(e) => updateRectLine(index, { font: e.target.value })}
                          className="flex-1 px-2 py-1 ui-input border rounded-lg text-xs"
                        >
                          {STAMP_FONT_OPTIONS.map((font) => (
                            <option key={font.key} value={font.key}>
                              {font.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  ) : null
                )}
              </div>
            ) : null}
            {shape === "circle" ? (
              <>
            <div className="flex items-center gap-3">
              <span className="text-[10px] ui-text-muted w-8 text-right">大小</span>
              <input
                type="range"
                min={30}
                max={130}
                value={spec.topTextSize ?? 100}
                onChange={(e) => updateSpec({ topTextSize: Number(e.target.value) })}
                className="flex-1 h-1 accent-[color:var(--accent)]"
              />
              <span className="text-[10px] ui-text-dim w-10 text-right">{spec.topTextSize ?? 100}%</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-[10px] ui-text-muted w-8 text-right">字距</span>
              <input
                type="range"
                min={60}
                max={160}
                value={spec.topTextSpacing ?? 100}
                onChange={(e) => updateSpec({ topTextSpacing: Number(e.target.value) })}
                className="flex-1 h-1 accent-[color:var(--accent)]"
              />
              <span className="text-[10px] ui-text-dim w-10 text-right">{spec.topTextSpacing ?? 100}%</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-[10px] ui-text-muted w-8 text-right">宽窄</span>
              <input
                type="range"
                min={50}
                max={160}
                value={spec.topTextWidth ?? 100}
                onChange={(e) => updateSpec({ topTextWidth: Number(e.target.value) })}
                className="flex-1 h-1 accent-[color:var(--accent)]"
              />
              <span className="text-[10px] ui-text-dim w-10 text-right">{spec.topTextWidth ?? 100}%</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-[10px] ui-text-muted w-8 text-right">高矮</span>
              <input
                type="range"
                min={80}
                max={160}
                value={spec.topTextStretch ?? 100}
                onChange={(e) => updateSpec({ topTextStretch: Number(e.target.value) })}
                className="flex-1 h-1 accent-[color:var(--accent)]"
              />
              <span className="text-[10px] ui-text-dim w-10 text-right">{spec.topTextStretch ?? 100}%</span>
            </div>
              </>
            ) : null}
            {shape === "circle" ? (
              <div className="flex items-center gap-3">
                <span className="text-[10px] ui-text-muted w-8 text-right">字体</span>
                <select
                  value={spec.textFont ?? "default"}
                  onChange={(e) => updateSpec({ textFont: e.target.value })}
                  className="flex-1 px-2 py-1 ui-input border rounded-lg text-xs"
                >
                  {STAMP_FONT_OPTIONS.map((font) => (
                    <option key={font.key} value={font.key}>
                      {font.label}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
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
            <div className="text-xs ui-text-muted">底部样式</div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => updateSpec({ bottomTexts: bottomTextItems.map((item) => ({ ...item, enabled: false })) })}
                className={`px-3 py-2 rounded-lg text-xs transition ${shape === "rect" || shape === "legal" || enabledBottomTextCount === 0 ? activeBtnClass : idleBtnClass}`}
              >
                编号
              </button>
              {shape === "circle" ? bottomTextItems.map((item, index) => (
                <button
                  key={index}
                  type="button"
                  onClick={() => toggleBottomText(index)}
                  className={`px-3 py-2 rounded-lg text-xs transition ${item.enabled ? activeBtnClass : idleBtnClass}`}
                >
                  {BOTTOM_TEXT_SLOT_LABEL[index]}
                </button>
              )) : null}
            </div>
          </div>

          {enabledBottomTextCount === 0 ? (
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
              {shape === "rect" || shape === "legal" ? (
                <>
                  <div className="flex items-center gap-3">
                    <span className="text-[10px] ui-text-muted w-8 text-right">大小</span>
                    <input
                      type="range"
                      min={30}
                      max={130}
                      value={spec.bottomDigitsSize ?? 100}
                      onChange={(e) => updateSpec({ bottomDigitsSize: Number(e.target.value) })}
                      className="flex-1 h-1 accent-[color:var(--accent)]"
                    />
                    <span className="text-[10px] ui-text-dim w-10 text-right">{spec.bottomDigitsSize ?? 100}%</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-[10px] ui-text-muted w-8 text-right">字距</span>
                    <input
                      type="range"
                      min={-10}
                      max={10}
                      step={0.5}
                      value={spec.bottomDigitsSpacing ?? 0}
                      onChange={(e) => updateSpec({ bottomDigitsSpacing: Number(e.target.value) })}
                      className="flex-1 h-1 accent-[color:var(--accent)]"
                    />
                    <span className="text-[10px] ui-text-dim w-10 text-right">{spec.bottomDigitsSpacing ?? 0}</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-[10px] ui-text-muted w-8 text-right">宽窄</span>
                    <input
                      type="range"
                      min={50}
                      max={160}
                      value={spec.bottomDigitsWidth ?? 100}
                      onChange={(e) => updateSpec({ bottomDigitsWidth: Number(e.target.value) })}
                      className="flex-1 h-1 accent-[color:var(--accent)]"
                    />
                    <span className="text-[10px] ui-text-dim w-10 text-right">{spec.bottomDigitsWidth ?? 100}%</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-[10px] ui-text-muted w-8 text-right">高矮</span>
                    <input
                      type="range"
                      min={80}
                      max={160}
                      value={spec.bottomDigitsStretch ?? 100}
                      onChange={(e) => updateSpec({ bottomDigitsStretch: Number(e.target.value) })}
                      className="flex-1 h-1 accent-[color:var(--accent)]"
                    />
                    <span className="text-[10px] ui-text-dim w-10 text-right">{spec.bottomDigitsStretch ?? 100}%</span>
                  </div>
                  <SliderRow
                    label="高度"
                    min={80}
                    max={200}
                    value={spec.bottomDigitsY ?? RECT_DIGITS_DEFAULT_Y}
                    display={`${spec.bottomDigitsY ?? RECT_DIGITS_DEFAULT_Y}`}
                    onChange={(v) => updateSpec({ bottomDigitsY: v })}
                  />
                  <div className="flex items-center gap-3">
                    <span className="text-[10px] ui-text-muted w-8 text-right">字体</span>
                    <select
                      value={spec.bottomDigitsFont ?? "default"}
                      onChange={(e) => updateSpec({ bottomDigitsFont: e.target.value })}
                      className="flex-1 px-2 py-1 ui-input border rounded-lg text-xs"
                    >
                      {STAMP_FONT_OPTIONS.map((font) => (
                        <option key={font.key} value={font.key}>
                          {font.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </>
              ) : null}
            </div>
          ) : null}
          </>
          ) : null}

          {bottomTextItems.map((item, index) =>
            item.enabled ? (
              <div key={index} className="space-y-2 rounded-lg border p-2">
                <div className="text-xs ui-text-muted">{BOTTOM_TEXT_SLOT_LABEL[index]}</div>
                <input
                  value={item.text ?? ""}
                  onChange={(e) => updateBottomText(index, { text: e.target.value })}
                  className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
                  placeholder="例如：娱乐专用章"
                  maxLength={12}
                />
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">大小</span>
                  <input
                    type="range"
                    min={30}
                    max={130}
                    value={item.size ?? 100}
                    onChange={(e) => updateBottomText(index, { size: Number(e.target.value) })}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-dim w-10 text-right">{item.size ?? 100}%</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">位置</span>
                  <input
                    type="range"
                    min={128}
                    max={182}
                    value={Math.round(item.y ?? 156)}
                    onChange={(e) => updateBottomText(index, { y: Number(e.target.value) })}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-dim w-10 text-right">
                    {Math.round(item.y ?? 156) < 156 ? `上移${156 - Math.round(item.y ?? 156)}` : Math.round(item.y ?? 156) > 156 ? `下移${Math.round(item.y ?? 156) - 156}` : "居中"}
                  </span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">字距</span>
                  <input
                    type="range"
                    min={-10}
                    max={10}
                    step={0.5}
                    value={item.spacing ?? 4}
                    onChange={(e) => updateBottomText(index, { spacing: Number(e.target.value) })}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-dim w-10 text-right">{item.spacing ?? 4}</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">宽度</span>
                  <input
                    type="range"
                    min={50}
                    max={160}
                    value={item.width ?? 100}
                    onChange={(e) => updateBottomText(index, { width: Number(e.target.value) })}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-dim w-10 text-right">{item.width ?? 100}%</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">高度</span>
                  <input
                    type="range"
                    min={80}
                    max={160}
                    value={item.stretch ?? 110}
                    onChange={(e) => updateBottomText(index, { stretch: Number(e.target.value) })}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-dim w-10 text-right">{item.stretch ?? 110}%</span>
                </div>
              </div>
            ) : null,
          )}

          {shape === "circle" || shape === "oval" ? (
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
          ) : null}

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
                {/* 环带擦除仅圆形支持（椭圆/方形页隐藏这组滑块） */}
                {shape === "circle" ? (
                  <>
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
                  </>
                ) : null}
              </div>
            ) : null}
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted">防伪印</div>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setDrawMode((v) => !v)}
                className={`px-3 py-2 rounded-lg text-xs transition ${drawMode ? activeBtnClass : idleBtnClass}`}
              >
                {drawMode ? "手画防伪线：已开启" : "手画防伪线"}
              </button>
              <button
                type="button"
                disabled={scratchSeed === null && customStrokes.length === 0}
                onClick={() => {
                  // 旧库条目可能带随机防伪印 seed，清除时一并清掉
                  setScratchSeed(null);
                  setCustomStrokes([]);
                }}
                className={`px-3 py-2 rounded-lg text-xs transition ${scratchSeed !== null || customStrokes.length > 0 ? idleBtnClass : "opacity-50 cursor-not-allowed"}`}
              >
                清除防伪印
              </button>
            </div>
            {drawMode ? (
              <div className="space-y-2">
                <div className="flex items-center gap-3">
                  <span className="text-[10px] ui-text-muted w-8 text-right">粗细</span>
                  <input
                    type="range"
                    min={0.5}
                    max={4}
                    step={0.1}
                    value={brushWidth}
                    onChange={(e) => setBrushWidth(Number(e.target.value))}
                    className="flex-1 h-1 accent-[color:var(--accent)]"
                  />
                  <span className="text-[10px] ui-text-dim w-8 text-right">{brushWidth.toFixed(1)}</span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={customStrokes.length === 0}
                    onClick={() => setCustomStrokes((prev) => prev.slice(0, -1))}
                    className={`flex-1 px-3 py-1.5 rounded-lg text-[11px] transition ${idleBtnClass} ${customStrokes.length === 0 ? "opacity-50 cursor-not-allowed" : ""}`}
                  >
                    撤销一笔
                  </button>
                  <button
                    type="button"
                    disabled={customStrokes.length === 0}
                    onClick={() => setCustomStrokes([])}
                    className={`flex-1 px-3 py-1.5 rounded-lg text-[11px] transition ${idleBtnClass} ${customStrokes.length === 0 ? "opacity-50 cursor-not-allowed" : ""}`}
                  >
                    清空({customStrokes.length})
                  </button>
                </div>
                <div className="text-[10px] ui-text-dim leading-relaxed">开启后在右侧预览区按住鼠标拖动，即可在印章上画出划痕</div>
              </div>
            ) : null}
          </div>

          <div className="space-y-2">
            <div className="text-xs ui-text-muted leading-relaxed">
              {spec.shape === "rect"
                ? "导出插入到文档内后，图片尺寸大小设置为3.5厘米X3.5厘米，打印出来就是真实印章大小。"
                : spec.shape === "legal"
                  ? "导出插入到文档内后，图片尺寸大小设置为4.0厘米X4.0厘米，打印出来就是真实印章大小。"
                  : spec.shape === "oval"
                    ? "导出插入到文档内后，图片尺寸大小设置为4.75厘米X3.65厘米，打印出来就是真实印章大小。"
                    : "导出插入到文档内后，图片尺寸大小设置为4.75厘米X4.75厘米，打印出来就是真实印章大小。"}
            </div>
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
        <div
          className="h-full w-full flex items-center justify-center p-6"
          onMouseDown={handleDrawStart}
          onMouseMove={handleDrawMove}
          onMouseUp={handleDrawEnd}
          onMouseLeave={handleDrawEnd}
          style={{ cursor: canDrawStrokes ? "crosshair" : undefined, userSelect: canDrawStrokes ? "none" : undefined }}
        >
          <StampPreview ref={svgRef} spec={spec} size={420} scratchSeed={scratchSeed} distressSeed={distressSeed} distressIntensity={distressIntensity} wipeSpan={wipeSpan} wipeAngle={wipeAngle} wipeSeverity={wipeSeverity} wipeArcWidth={wipeArcWidth} customStrokes={customStrokes} />
        </div>
      </div>
    </div>
  );
}