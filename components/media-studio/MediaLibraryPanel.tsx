"use client";

import type { ReactNode } from "react";
import { FolderOpen, Trash2 } from "lucide-react";

import { resolveMediaUrl } from "./mediaApi";
import { getMediaModeLabel, type MediaLibraryItem } from "./types";

const MEDIA_LIBRARY_DRAG_TYPE = "application/x-worksurface-media-library-item";

interface MediaLibraryPanelProps {
  API_BASE: string;
  collapsed: boolean;
  items: MediaLibraryItem[];
  selectedFilename: string;
  headerControls?: ReactNode;
  onSelect: (item: MediaLibraryItem) => void;
  onOpenOriginal: (item: MediaLibraryItem) => void;
  onDelete: (item: MediaLibraryItem) => void;
}

function formatTime(value: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatResolution(width: number, height: number): string {
  if (width > 0 && height > 0) {
    return `${width} x ${height}`;
  }
  return "分辨率未知";
}

export default function MediaLibraryPanel({
  API_BASE,
  collapsed,
  items,
  selectedFilename,
  headerControls,
  onSelect,
  onOpenOriginal,
  onDelete,
}: MediaLibraryPanelProps) {
  const handleSaveImage = async (item: MediaLibraryItem) => {
    const imageUrl = resolveMediaUrl(API_BASE, item.download_url || item.preview_url);
    const result = await window.electronAPI?.saveMediaFromUrl(imageUrl, item.filename, item.saved_output_path);
    if (!result || result.success || result.cancelled) {
      return;
    }
    window.alert(result.error || "保存图片失败");
  };

  return (
    <div
      className={`shrink-0 h-full transition-all duration-300 ease-out overflow-hidden ${
        collapsed ? "w-0 opacity-0 -translate-x-4" : "w-[300px] opacity-100 translate-x-0"
      }`}
    >
      <div className="media-studio-panel w-[300px] h-full bg-white/5 backdrop-blur-md rounded-xl border border-white/10 shadow-xl overflow-hidden flex flex-col">
        <div className="media-library-header px-4 py-3 border-b border-white/10">
          {headerControls ? <div className="mb-3">{headerControls}</div> : null}
          <div className="media-library-title text-sm font-semibold text-gray-200">已生成图库</div>
          <div className="media-library-help text-xs text-gray-500 mt-1">双击图片预览原图，右键点击可设置保存位置</div>
        </div>

        <div className="media-library-list flex-1 min-h-0 overflow-y-auto p-3 space-y-3">
          {items.length > 0 ? (
            items.map((item) => {
              const isActive = item.filename === selectedFilename;
              const imageUrl = resolveMediaUrl(API_BASE, item.download_url || item.preview_url);
              return (
                <div
                  key={item.filename}
                  onClick={() => onSelect(item)}
                  onDoubleClick={() => onOpenOriginal(item)}
                  draggable
                  onDragStart={(event) => {
                    event.dataTransfer.effectAllowed = "copy";
                    event.dataTransfer.setData(
                      MEDIA_LIBRARY_DRAG_TYPE,
                      JSON.stringify({
                        filename: item.filename,
                        url: imageUrl,
                        saved_output_path: item.saved_output_path || "",
                        mode: item.mode,
                      })
                    );
                    event.dataTransfer.setData("text/uri-list", imageUrl);
                    event.dataTransfer.setData("text/plain", imageUrl);
                  }}
                  onContextMenu={async (event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    await handleSaveImage(item);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onSelect(item);
                    }
                  }}
                  role="button"
                  tabIndex={0}
                  className={`media-library-card w-full text-left rounded-xl overflow-hidden border transition ${
                    isActive
                      ? "media-library-card--active border-purple-400/60 bg-purple-500/10"
                      : "border-white/10 bg-black/20 hover:bg-white/5"
                  }`}
                >
                  <div className="media-library-card-preview aspect-[4/3] bg-black/30 flex items-center justify-center p-2">
                    <img
                      src={resolveMediaUrl(API_BASE, item.preview_url)}
                      alt={item.prompt || item.filename}
                      className="max-w-full max-h-full object-contain"
                    />
                  </div>
                  <div className="media-library-card-body p-3">
                    <div className="media-library-card-header flex items-center justify-between gap-2 min-h-[40px]">
                      <div className="media-library-card-title text-sm text-gray-200">
                        {formatResolution(item.width, item.height)}
                      </div>
                      <button
                        type="button"
                        onClick={(event) => {
                          event.preventDefault();
                          event.stopPropagation();
                          onDelete(item);
                        }}
                        className="media-library-delete shrink-0 inline-flex items-center justify-center w-7 h-7 rounded-md border border-white/10 bg-white/5 text-gray-400 hover:text-red-300 hover:border-red-400/40 hover:bg-red-500/10 transition"
                        aria-label={`删除 ${item.filename}`}
                        title="删除图片"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                    <div className="media-library-card-meta mt-2 flex items-center justify-between text-xs text-gray-500">
                      <span>{getMediaModeLabel(item.mode)}</span>
                      <span>{formatTime(item.created_at)}</span>
                    </div>
                  </div>
                </div>
              );
            })
          ) : (
            <div className="media-library-empty h-full flex flex-col items-center justify-center text-center text-gray-500 px-6">
              <FolderOpen size={40} className="media-library-empty-icon mb-3" />
              <div className="text-sm text-gray-300">图库还是空的</div>
              <div className="text-xs mt-1">生成过的图片会自动出现在这里，点击即可回看原图和提示词</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
