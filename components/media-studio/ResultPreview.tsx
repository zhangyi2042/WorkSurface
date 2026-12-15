"use client";

import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { Image as ImageIcon, Info, Sparkles } from "lucide-react";

import { resolveMediaUrl } from "./mediaApi";
import { getMediaModeLabel, type MediaPreviewItem } from "./types";

interface ResultPreviewProps {
  API_BASE: string;
  result: MediaPreviewItem | null;
  isGenerating: boolean;
  error: string;
  onOpenOriginal: () => void;
  customCanvas?: ReactNode;
  title?: string;
  helpText?: string;
}

export default function ResultPreview({
  API_BASE,
  result,
  isGenerating,
  error,
  onOpenOriginal,
  customCanvas,
  title = "生成结果",
  helpText = "双击图片打开原图，生成结果会先缓存到左侧图库，按需自定义保存位置",
}: ResultPreviewProps) {
  const imageUrl = result ? resolveMediaUrl(API_BASE, result.preview_url) : "";
  const [fileSizeBytes, setFileSizeBytes] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;

    const loadFileSize = async () => {
      if (!result) {
        setFileSizeBytes(null);
        return;
      }

      const apiSize = result?.file_size;
      if (typeof apiSize === "number" && Number.isFinite(apiSize) && apiSize >= 0) {
        setFileSizeBytes(apiSize);
        return;
      }

      const filePath = result?.saved_output_path?.trim();
      if (!filePath) {
        setFileSizeBytes(null);
        return;
      }

      const getFileSize = window.electronAPI?.getFileSize;
      if (!getFileSize) {
        setFileSizeBytes(null);
        return;
      }

      try {
        const size = await getFileSize(filePath);
        if (cancelled) return;
        setFileSizeBytes(typeof size === "number" && Number.isFinite(size) ? size : null);
      } catch {
        if (cancelled) return;
        setFileSizeBytes(null);
      }
    };

    loadFileSize();

    return () => {
      cancelled = true;
    };
  }, [result?.filename, result?.file_size, result?.saved_output_path]);

  const formatBytes = (bytes: number) => {
    if (!Number.isFinite(bytes) || bytes < 0) return "-";
    if (bytes < 1024) return `${bytes} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let current = bytes / 1024;
    for (let i = 0; i < units.length; i += 1) {
      if (current < 1024 || i === units.length - 1) {
        const rounded = current >= 10 ? current.toFixed(1) : current.toFixed(2);
        return `${rounded.replace(/\.0+$/, "").replace(/(\.\d*[1-9])0+$/, "$1")} ${units[i]}`;
      }
      current /= 1024;
    }
    return `${bytes} B`;
  };

  return (
    <div className="media-studio-panel flex-1 flex flex-col gap-4 bg-white/5 backdrop-blur-md p-5 rounded-xl border border-white/10 h-full shadow-xl min-w-0">
      <div className="media-result-header flex items-start justify-between gap-4">
        <div className="media-result-header-copy">
          <h2 className="media-result-title font-semibold text-gray-200">{title}</h2>
          <p className="media-result-help text-sm text-gray-500 mt-1">{helpText}</p>
        </div>
      </div>

      <div
        className="media-result-canvas flex-1 min-h-0 rounded-xl border border-white/10 bg-black/20 overflow-hidden flex items-center justify-center"
        onDoubleClick={() => {
          if (result && !customCanvas) {
            onOpenOriginal();
          }
        }}
      >
        {isGenerating ? (
          <div className="media-result-state media-result-state--loading text-gray-400 flex flex-col items-center gap-3">
            <Sparkles className="animate-pulse" size={48} />
            <span>正在处理图片，请稍候...</span>
          </div>
        ) : customCanvas ? (
          customCanvas
        ) : result ? (
          <img src={imageUrl} alt="生成图片" className="w-full h-full object-contain cursor-zoom-in" />
        ) : (
          <div className="media-result-state media-result-state--empty text-gray-500 flex flex-col items-center gap-3 p-6 text-center">
            <ImageIcon size={64} />
            <span>生成的图片会显示在这里</span>
          </div>
        )}
      </div>

      {error && (
        <div className="media-result-error rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
          {error}
        </div>
      )}

      <div className="media-result-meta rounded-lg border border-white/10 bg-black/20 p-4">
        <div className="media-result-meta-title flex items-center gap-2 text-gray-300 mb-3">
          <Info size={16} />
          任务信息
        </div>
        <div className="media-result-meta-body space-y-2 text-sm text-gray-400 break-all">
          <div>模式：{result ? getMediaModeLabel(result.mode) : "-"}</div>
          <div>尺寸：{result ? `${result.width} x ${result.height}` : "-"}</div>
          <div>比例：{result?.ratio || "-"}</div>
          {result?.template_label ? <div>模板：{result.template_label}</div> : null}
          {result?.location_text ? <div>地点：{result.location_text}</div> : null}
          <div>文件大小：{fileSizeBytes == null ? "-" : formatBytes(fileSizeBytes)}</div>
          <div>生成时间：{result?.created_at || "-"}</div>
        </div>
      </div>
    </div>
  );
}
