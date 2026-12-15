"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import StampPreview from "./StampPreview";
import StampStudioPage from "./StampStudioPage";
import {
  buildStampTitle,
  LazyStampLibraryPreview,
  migrateLibraryItem,
  STAMP_LIBRARY_STATE_NAMESPACE,
  STAMP_LIBRARY_STORAGE_KEY,
  type PendingLibraryApply,
  type StampLibraryItem,
} from "./stampTypes";
import { exportSvgElementAsPng, type StampStatusUpdate } from "./stampExport";

export interface StampStudioProps {
  onStatusUpdate?: StampStatusUpdate;
  collapsed?: boolean;
}

/** 印章生成模块容器：印章库（共享）+ 圆形 / 椭圆 / 方形三个独立分页（常驻挂载，切换不丢状态） */
export default function StampStudio(props: StampStudioProps) {
  const { onStatusUpdate, collapsed = false } = props;
  const [activeTab, setActiveTab] = useState<"circle" | "rect" | "oval" | "legal">("circle");
  const [pendingApply, setPendingApply] = useState<PendingLibraryApply | null>(null);
  const [stampLibrary, setStampLibrary] = useState<StampLibraryItem[]>([]);
  const [zoomedLibraryItem, setZoomedLibraryItem] = useState<StampLibraryItem | null>(null);
  const hasLoadedLibraryRef = useRef(false);
  const isLoadingLibraryRef = useRef(false);
  const pendingLibrarySaveRef = useRef<StampLibraryItem[] | null>(null);
  const librarySaveTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  useEffect(() => {
    const loadStampLibrary = async () => {
      isLoadingLibraryRef.current = true;
      try {
        const savedState = await window.electronAPI?.loadAppState(STAMP_LIBRARY_STATE_NAMESPACE);
        const diskLibrary = Array.isArray(savedState?.stampLibrary) ? (savedState.stampLibrary as StampLibraryItem[]) : null;
        if (diskLibrary) {
          const migrated = diskLibrary.map(migrateLibraryItem);
          setStampLibrary(migrated);
          window.localStorage.setItem(STAMP_LIBRARY_STORAGE_KEY, JSON.stringify(migrated));
          return;
        }

        const raw = window.localStorage.getItem(STAMP_LIBRARY_STORAGE_KEY);
        if (!raw) {
          setStampLibrary([]);
          return;
        }

        const parsed = JSON.parse(raw) as StampLibraryItem[];
        if (Array.isArray(parsed)) {
          setStampLibrary(parsed.map(migrateLibraryItem));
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

  const handleSaveToLibrary = useCallback((item: StampLibraryItem) => {
    setStampLibrary((prev) => [item, ...prev].slice(0, 48));
    onStatusUpdate?.({
      statusText: "已保存到印章库",
      wordCount: 0,
      charCount: 0,
      progress: 100,
      isIndeterminate: false,
    });
  }, [onStatusUpdate]);

  /** 从印章库载入：路由到形状对应的分页并切过去 */
  const handleApplyLibraryItem = useCallback((item: StampLibraryItem) => {
    const targetShape: "circle" | "oval" | "rect" | "legal" =
      item.spec.shape === "circle" ? "circle" : item.spec.shape === "oval" ? "oval" : item.spec.shape === "legal" ? "legal" : "rect";
    setActiveTab(targetShape);
    setPendingApply({ item, targetShape, nonce: Date.now() });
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
    await exportSvgElementAsPng(source, buildStampTitle(item.spec), 1024, onStatusUpdate, "正在导出库中印章 PNG…");
  }, [onStatusUpdate]);

  const tabItems: Array<{ id: "circle" | "oval" | "rect" | "legal"; label: string }> = [
    { id: "circle", label: "圆形印章" },
    { id: "oval", label: "椭圆印章" },
    { id: "rect", label: "方形印章" },
    { id: "legal", label: "法人章" },
  ];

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
                        onClick={() => handleApplyLibraryItem(item)}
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
                      onApply={() => handleApplyLibraryItem(item)}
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

      <div className="flex flex-1 h-full flex-col overflow-hidden">
        <div className="flex shrink-0 items-center gap-1 border-b border-[color:var(--border)] bg-[color:var(--panel-bg)] px-3 py-2">
          {tabItems.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`px-4 py-1.5 rounded-lg text-xs transition ${
                activeTab === tab.id
                  ? "border border-[color:var(--accent)] [background-color:var(--accent-soft)] text-[color:var(--text)] font-medium"
                  : "border border-transparent text-[color:var(--text-muted)] hover:text-[color:var(--text)]"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className={`flex flex-1 overflow-hidden ${activeTab === "circle" ? "" : "hidden"}`}>
          <StampStudioPage
            shape="circle"
            collapsed={collapsed}
            onStatusUpdate={onStatusUpdate}
            pendingApply={pendingApply}
            onSaveToLibrary={handleSaveToLibrary}
          />
        </div>
        <div className={`flex flex-1 overflow-hidden ${activeTab === "oval" ? "" : "hidden"}`}>
          <StampStudioPage
            shape="oval"
            collapsed={collapsed}
            onStatusUpdate={onStatusUpdate}
            pendingApply={pendingApply}
            onSaveToLibrary={handleSaveToLibrary}
          />
        </div>
        <div className={`flex flex-1 overflow-hidden ${activeTab === "rect" ? "" : "hidden"}`}>
          <StampStudioPage
            shape="rect"
            collapsed={collapsed}
            onStatusUpdate={onStatusUpdate}
            pendingApply={pendingApply}
            onSaveToLibrary={handleSaveToLibrary}
          />
        </div>
        <div className={`flex flex-1 overflow-hidden ${activeTab === "legal" ? "" : "hidden"}`}>
          <StampStudioPage
            shape="legal"
            collapsed={collapsed}
            onStatusUpdate={onStatusUpdate}
            pendingApply={pendingApply}
            onSaveToLibrary={handleSaveToLibrary}
          />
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
              customStrokes={zoomedLibraryItem.customStrokes}
              className="max-w-[88vw] max-h-[88vh] drop-shadow-[0_20px_50px_rgba(0,0,0,0.28)]"
            />
          )}
        </div>
      ) : null}
    </div>
  );
}