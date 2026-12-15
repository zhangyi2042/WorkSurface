"use client";

import { BookText, FileText, ImagePlus, Loader2, Pencil, Plus, Sparkles, Trash2, Wand2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ChangeEvent } from "react";
import { createPortal } from "react-dom";

import type { MediaMode, MediaPromptPreset } from "./types";

const PROMPT_PRESET_DRAFT_STORAGE_KEY = "media-studio-prompt-preset-draft-v1";
const MEDIA_LIBRARY_DRAG_TYPE = "application/x-worksurface-media-library-item";

interface PromptPresetDraft {
  mode: "create" | "edit";
  presetId: string;
  name: string;
  prompt: string;
}

interface PromptPanelProps {
  mode: MediaMode;
  prompt: string;
  negativePrompt: string;
  width: number;
  height: number;
  mediaPath: string;
  sourceImages: File[];
  promptPresets: MediaPromptPreset[];
  selectedPresetId: string;
  isGenerating: boolean;
  isExpanding: boolean;
  onModeChange: (mode: MediaMode) => void;
  onPromptChange: (value: string) => void;
  onNegativePromptChange: (value: string) => void;
  onWidthChange: (value: number) => void;
  onHeightChange: (value: number) => void;
  onSourceImagesChange: (files: File[]) => void;
  onRemoveSourceImage: (index: number) => void;
  onSelectedPresetChange: (id: string) => void;
  onCreatePromptPreset: (preset: { name: string; prompt: string; negativePrompt: string }) => void;
  onUpdatePromptPreset: (id: string, preset: { name: string; prompt: string; negativePrompt: string }) => void;
  onApplyPromptToInputs: (prompt: string, negativePrompt: string) => void;
  onDeletePromptPreset: (id: string) => void;
  onExpandPrompt: () => void;
  onGenerate: () => void;
}

interface ResizeHandleProps {
  ariaLabel: string;
  onMouseDown: (event: React.MouseEvent<HTMLButtonElement>) => void;
}

function ResizeHandle({ ariaLabel, onMouseDown }: ResizeHandleProps) {
  return (
    <button
      type="button"
      onMouseDown={onMouseDown}
      className="media-resize-handle w-5 h-5 flex items-end justify-end cursor-nwse-resize group"
      aria-label={ariaLabel}
    >
      <span className="relative block w-3.5 h-3.5 opacity-65 group-hover:opacity-100 transition">
        <span className="absolute right-0 bottom-0 w-3 h-px bg-white/45 rotate-45 origin-right" />
        <span className="absolute right-0 bottom-1 w-2 h-px bg-white/35 rotate-45 origin-right" />
        <span className="absolute right-0 bottom-2 w-1 h-px bg-white/25 rotate-45 origin-right" />
      </span>
    </button>
  );
}

export default function PromptPanel({
  mode,
  prompt,
  negativePrompt,
  width,
  height,
  mediaPath,
  sourceImages,
  promptPresets,
  selectedPresetId,
  isGenerating,
  isExpanding,
  onModeChange,
  onPromptChange,
  onNegativePromptChange,
  onWidthChange,
  onHeightChange,
  onSourceImagesChange,
  onRemoveSourceImage,
  onSelectedPresetChange,
  onCreatePromptPreset,
  onUpdatePromptPreset,
  onApplyPromptToInputs,
  onDeletePromptPreset,
  onExpandPrompt,
  onGenerate,
}: PromptPanelProps) {
  const [promptHeight, setPromptHeight] = useState(190);
  const [negativePromptHeight, setNegativePromptHeight] = useState(130);
  const [sourcePreviewUrls, setSourcePreviewUrls] = useState<string[]>([]);
  const [isDraggingSource, setIsDraggingSource] = useState(false);
  const widthInputRef = useRef<HTMLInputElement | null>(null);
  const heightInputRef = useRef<HTMLInputElement | null>(null);
  const [widthInput, setWidthInput] = useState(() => String(width));
  const [heightInput, setHeightInput] = useState(() => String(height));
  const [presetName, setPresetName] = useState("");
  const [presetPrompt, setPresetPrompt] = useState("");
  const [presetNegativePrompt, setPresetNegativePrompt] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const [isPromptManagerOpen, setIsPromptManagerOpen] = useState(false);
  const [isPresetEditorOpen, setIsPresetEditorOpen] = useState(false);
  const [editingPresetId, setEditingPresetId] = useState("");
  const [portalTarget, setPortalTarget] = useState<HTMLElement | null>(null);
  const dragCounterRef = useRef(0);

  const readPromptPresetDraft = useCallback((): PromptPresetDraft | null => {
    if (typeof window === "undefined") {
      return null;
    }
    try {
      const raw = window.localStorage.getItem(PROMPT_PRESET_DRAFT_STORAGE_KEY);
      if (!raw) {
        return null;
      }
      const parsed = JSON.parse(raw);
      if (
        !parsed ||
        (parsed.mode !== "create" && parsed.mode !== "edit") ||
        typeof parsed.presetId !== "string" ||
        typeof parsed.name !== "string" ||
        typeof parsed.prompt !== "string"
      ) {
        return null;
      }
      return parsed;
    } catch {
      return null;
    }
  }, []);

  const clearPromptPresetDraft = useCallback(() => {
    if (typeof window === "undefined") {
      return;
    }
    try {
      window.localStorage.removeItem(PROMPT_PRESET_DRAFT_STORAGE_KEY);
    } catch {
      // Ignore storage cleanup failures to keep the editor usable.
    }
  }, []);

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files || []);
    if (files.length > 0) {
      onSourceImagesChange(files);
    }
    event.target.value = "";
  };

  const requiresSource = mode === "img2img";
  const canGenerate = prompt.trim() && (!requiresSource || sourceImages.length > 0) && !isGenerating;

  useEffect(() => {
    if (typeof document === "undefined") {
      return;
    }
    if (document.activeElement !== widthInputRef.current) {
      setWidthInput(String(width));
    }
  }, [width]);

  useEffect(() => {
    if (typeof document === "undefined") {
      return;
    }
    if (document.activeElement !== heightInputRef.current) {
      setHeightInput(String(height));
    }
  }, [height]);

  useEffect(() => {
    const selectedPreset = promptPresets.find((item) => item.id === selectedPresetId);
    if (selectedPreset) {
      setPresetName(selectedPreset.name);
      setPresetPrompt(selectedPreset.prompt);
      setPresetNegativePrompt(selectedPreset.prompt);
      setDeleteConfirm(false);
    } else if (promptPresets.length === 0) {
      setPresetName("");
      setPresetPrompt("");
      setPresetNegativePrompt("");
      setDeleteConfirm(false);
    }
  }, [promptPresets, selectedPresetId]);

  useEffect(() => {
    if (!isPromptManagerOpen) {
      return;
    }
    setDeleteConfirm(false);
  }, [isPromptManagerOpen]);

  useEffect(() => {
    if (!isPromptManagerOpen) {
      return;
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsPromptManagerOpen(false);
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [isPromptManagerOpen]);

  useEffect(() => {
    setDeleteConfirm(false);
  }, [selectedPresetId]);

  useEffect(() => {
    setPortalTarget(document.body);
  }, []);

  useEffect(() => {
    if (!isPresetEditorOpen || typeof window === "undefined") {
      return;
    }

    const trimmedName = presetName.trim();
    const trimmedPrompt = presetPrompt.trim();
    if (!trimmedName && !trimmedPrompt) {
      clearPromptPresetDraft();
      return;
    }

    const timeoutId = window.setTimeout(() => {
      try {
        const draft: PromptPresetDraft = {
          mode: editingPresetId ? "edit" : "create",
          presetId: editingPresetId,
          name: presetName,
          prompt: presetPrompt,
        };
        window.localStorage.setItem(PROMPT_PRESET_DRAFT_STORAGE_KEY, JSON.stringify(draft));
      } catch {
        // Ignore write failures to avoid blocking the editor.
      }
    }, 400);

    return () => window.clearTimeout(timeoutId);
  }, [clearPromptPresetDraft, editingPresetId, isPresetEditorOpen, presetName, presetPrompt]);

  useEffect(() => {
    if (sourceImages.length === 0) {
      setSourcePreviewUrls([]);
      return;
    }

    const urls = sourceImages.map((file) => URL.createObjectURL(file));
    setSourcePreviewUrls(urls);

    return () => {
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [sourceImages]);

  useEffect(() => {
    if (!requiresSource) {
      dragCounterRef.current = 0;
      setIsDraggingSource(false);
    }
  }, [requiresSource]);

  const handleSourceDragEnter = useCallback((event: React.DragEvent<HTMLLabelElement>) => {
    if (!requiresSource) return;
    event.preventDefault();
    dragCounterRef.current += 1;
    setIsDraggingSource(true);
  }, [requiresSource]);

  const handleSourceDragOver = useCallback((event: React.DragEvent<HTMLLabelElement>) => {
    if (!requiresSource) return;
    event.preventDefault();
    setIsDraggingSource(true);
  }, [requiresSource]);

  const handleSourceDragLeave = useCallback((event: React.DragEvent<HTMLLabelElement>) => {
    if (!requiresSource) return;
    event.preventDefault();
    dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
    if (dragCounterRef.current === 0) {
      setIsDraggingSource(false);
    }
  }, [requiresSource]);

  const handleSourceDrop = useCallback((event: React.DragEvent<HTMLLabelElement>) => {
    if (!requiresSource) return;
    event.preventDefault();
    dragCounterRef.current = 0;
    setIsDraggingSource(false);

    const raw = event.dataTransfer.getData(MEDIA_LIBRARY_DRAG_TYPE);
    if (raw) {
      void (async () => {
        try {
          const parsed = JSON.parse(raw) as { filename?: string; url?: string };
          const url = String(parsed?.url || "").trim();
          if (!url) {
            return;
          }
          const response = await fetch(url);
          if (!response.ok) {
            throw new Error(`获取图片失败: ${response.status}`);
          }
          const blob = await response.blob();
          const fileName = String(parsed?.filename || "reference.png").trim() || "reference.png";
          const file = new File([blob], fileName, { type: blob.type || "image/png", lastModified: Date.now() });
          onSourceImagesChange([file]);
        } catch (error) {
          const message = error instanceof Error ? error.message : String(error);
          window.alert(message || "拖拽添加参考图失败");
        }
      })();
      return;
    }

    const files = Array.from(event.dataTransfer.files || []).filter((file) => file.type.startsWith("image/"));
    if (files.length > 0) {
      onSourceImagesChange(files);
    }
  }, [onSourceImagesChange, requiresSource]);

  const beginResize = useCallback((
    event: React.MouseEvent<HTMLButtonElement>,
    currentHeight: number,
    setHeight: (value: number) => void,
    minHeight: number
  ) => {
    event.preventDefault();

    const startY = event.clientY;
    const startHeight = currentHeight;

    const handleMouseMove = (moveEvent: MouseEvent) => {
      const deltaY = moveEvent.clientY - startY;
      setHeight(Math.max(minHeight, startHeight + deltaY));
    };

    const handleMouseUp = () => {
      document.body.style.userSelect = "";
      document.body.style.cursor = "";
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };

    document.body.style.userSelect = "none";
    document.body.style.cursor = "nwse-resize";
    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
  }, []);

  const selectedPreset = promptPresets.find((item) => item.id === selectedPresetId);
  const previewTitle = selectedPreset?.name || "未选择提示词";
  const previewPrompt = selectedPreset?.prompt || "";

  const openCreatePreset = () => {
    const draft = readPromptPresetDraft();
    const shouldRestoreDraft = draft?.mode === "create";
    setEditingPresetId("");
    onSelectedPresetChange("");
    setPresetName(shouldRestoreDraft ? draft.name : "");
    setPresetPrompt(shouldRestoreDraft ? draft.prompt : "");
    setPresetNegativePrompt(shouldRestoreDraft ? draft.prompt : "");
    setDeleteConfirm(false);
    setIsPresetEditorOpen(true);
  };

  const openEditPreset = () => {
    if (!selectedPresetId) return;
    const selectedItem = promptPresets.find((item) => item.id === selectedPresetId);
    const draft = readPromptPresetDraft();
    const shouldRestoreDraft = draft?.mode === "edit" && draft.presetId === selectedPresetId;
    setEditingPresetId(selectedPresetId);
    setPresetName(shouldRestoreDraft ? draft.name : selectedItem?.name || "");
    setPresetPrompt(shouldRestoreDraft ? draft.prompt : selectedItem?.prompt || "");
    setPresetNegativePrompt(shouldRestoreDraft ? draft.prompt : selectedItem?.prompt || "");
    setDeleteConfirm(false);
    setIsPresetEditorOpen(true);
  };

  const handleSavePreset = () => {
    const name = presetName.trim();
    if (!name) return;

    const payload = {
      name,
      prompt: presetPrompt,
      negativePrompt: presetPrompt,
    };
    if (editingPresetId) {
      onUpdatePromptPreset(editingPresetId, payload);
    } else {
      onCreatePromptPreset(payload);
    }

    clearPromptPresetDraft();
    setIsPresetEditorOpen(false);
  };

  const handleApplyPositivePrompt = () => {
    if (!selectedPreset) return;
    onApplyPromptToInputs(selectedPreset.prompt, negativePrompt);
  };

  const handleApplyNegativePrompt = () => {
    if (!selectedPreset) return;
    onApplyPromptToInputs(prompt, selectedPreset.prompt);
  };

  const promptManager = (
    <div
      className="media-prompt-manager-overlay ui-overlay fixed inset-0 z-[80] backdrop-blur-sm flex items-center justify-center p-6"
      onClick={() => setIsPromptManagerOpen(false)}
    >
      <div className="flex items-start justify-center gap-6 w-full" onClick={(event) => event.stopPropagation()}>
        <div className="media-prompt-manager-dialog ui-panel ui-text w-full max-w-[860px] h-[min(78vh,720px)] rounded-2xl shadow-2xl overflow-hidden flex flex-col">
          <div className="media-prompt-manager-header flex items-center justify-between px-5 py-4 border-b border-[color:var(--border)]">
            <div className="flex items-center gap-2 text-base font-semibold">
              <BookText size={18} />
              提示词管理
            </div>
            <button
              type="button"
              onClick={() => setIsPromptManagerOpen(false)}
              className="media-prompt-manager-icon-btn inline-flex items-center justify-center w-9 h-9 rounded-lg border transition"
              aria-label="关闭提示词管理"
            >
              <X size={16} />
            </button>
          </div>

          <div className="p-5 flex flex-col gap-4 flex-1 min-h-0 overflow-hidden">
            <div className="ui-panel-strong rounded-2xl border border-[color:var(--border)] px-5 py-4">
              <div className="text-2xl font-semibold tracking-tight">提示词管理</div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-[320px_1fr] gap-4 flex-1 min-h-0">
              <div className="ui-panel-strong rounded-2xl border border-[color:var(--border)] p-4 flex flex-col min-w-0 min-h-0 overflow-hidden">
                <div className="flex items-center justify-between gap-3 shrink-0">
                  <div className="text-sm font-semibold">已保存的提示词</div>
                  <button
                    type="button"
                    onClick={openCreatePreset}
                    className="inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-sm font-semibold border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                  >
                    <Plus size={14} />
                    新增
                  </button>
                </div>

                <div className="mt-4 flex-1 overflow-auto space-y-2 pr-1">
                  {promptPresets.length === 0 ? (
                    <div className="text-sm ui-text-dim">暂无提示词</div>
                  ) : (
                    promptPresets.map((item) => {
                      const active = item.id === selectedPresetId;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => {
                            onSelectedPresetChange(item.id);
                            setDeleteConfirm(false);
                          }}
                          className={`media-prompt-manager-item w-full text-left rounded-xl px-4 py-3 transition border ${
                            active
                              ? "media-prompt-manager-item--active"
                              : "border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)]"
                          }`}
                        >
                          <div className="text-sm font-semibold truncate">{item.name}</div>
                        </button>
                      );
                    })
                  )}
                </div>

                <div className="mt-4 grid grid-cols-2 gap-3 shrink-0">
                  <button
                    type="button"
                    onClick={openEditPreset}
                    disabled={!selectedPresetId}
                    className="inline-flex w-full items-center justify-center gap-2 px-6 py-3 rounded-full border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    <Pencil size={15} />
                    编辑
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      if (!selectedPresetId) return;
                      if (!deleteConfirm) {
                        setDeleteConfirm(true);
                        return;
                      }
                      onDeletePromptPreset(selectedPresetId);
                      setDeleteConfirm(false);
                    }}
                    disabled={!selectedPresetId}
                    className={`inline-flex w-full items-center justify-center gap-2 px-6 py-3 rounded-full border transition disabled:opacity-45 disabled:cursor-not-allowed ${
                      deleteConfirm
                        ? "border-[color:var(--danger)] text-[color:var(--danger)] bg-[color:var(--panel-bg)]"
                        : "border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)]"
                    }`}
                  >
                    <Trash2 size={15} />
                    {deleteConfirm ? "确认删除" : "删除"}
                  </button>
                </div>
              </div>

              <div className="ui-panel-strong rounded-2xl border border-[color:var(--border)] p-4 flex flex-col min-w-0 min-h-0 overflow-hidden">
                <div className="flex items-center gap-2 text-sm font-semibold shrink-0">
                  <FileText size={16} />
                  内容预览
                </div>

                <div className="mt-4 text-base font-semibold break-words line-clamp-2 shrink-0">{previewTitle}</div>
                <div className="mt-4 flex-1 min-h-0 overflow-auto space-y-4 pr-1">
                  <div>
                    <div className="text-xs font-semibold ui-text-dim mb-2">提示词内容</div>
                    <div className="ui-text-dim text-sm leading-relaxed whitespace-pre-wrap break-words max-w-full">
                      {previewPrompt || "暂无内容"}
                    </div>
                  </div>
                </div>

                <div className="mt-4 flex shrink-0 flex-wrap justify-center gap-2">
                  <button
                    type="button"
                    onClick={handleApplyPositivePrompt}
                    disabled={!selectedPresetId}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    <Wand2 size={16} />
                    应用到正向提示词
                  </button>
                  <button
                    type="button"
                    onClick={handleApplyNegativePrompt}
                    disabled={!selectedPresetId}
                    className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    <Wand2 size={16} />
                    应用到负向提示词
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>

        {isPresetEditorOpen ? (
          <div className="ui-panel ui-text w-full max-w-[520px] max-h-[min(82vh,760px)] rounded-2xl shadow-2xl overflow-hidden border border-[color:var(--border)] flex flex-col">
            <div className="flex items-center justify-between px-5 py-4 border-b border-[color:var(--border)]">
              <div className="text-base font-semibold">编辑提示词</div>
              <button
                type="button"
                onClick={() => setIsPresetEditorOpen(false)}
                className="media-prompt-manager-icon-btn inline-flex items-center justify-center w-9 h-9 rounded-lg border transition"
                aria-label="关闭编辑提示词"
              >
                <X size={16} />
              </button>
            </div>

            <div className="p-5 space-y-4 flex-1 min-h-0 overflow-auto">
              <div>
                <div className="text-sm font-medium mb-2">提示词标题</div>
                <input
                  type="text"
                  value={presetName}
                  onChange={(event) => setPresetName(event.target.value)}
                  className="media-prompt-manager-input w-full rounded-xl border px-4 py-3 text-sm focus:outline-none"
                />
              </div>

              <div>
                <div className="text-sm font-medium mb-2">提示词内容</div>
                <textarea
                  value={presetPrompt}
                  onChange={(event) => setPresetPrompt(event.target.value)}
                  className="media-prompt-manager-textarea w-full rounded-xl border px-4 py-3 text-sm focus:outline-none resize-none h-[360px]"
                />
              </div>

              <div className="flex items-center justify-between gap-3">
                <button
                  type="button"
                  onClick={() => setIsPresetEditorOpen(false)}
                  className="inline-flex items-center justify-center px-6 py-2.5 rounded-full border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={handleSavePreset}
                  className="inline-flex items-center justify-center px-6 py-2.5 rounded-full border border-[color:var(--border)] bg-[color:var(--control-active-bg)] text-[color:var(--control-active-text)] hover:opacity-90 transition"
                >
                  保存
                </button>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );

  return (
    <div className="media-studio-panel w-[420px] max-w-[38%] min-w-[360px] flex flex-col gap-4 bg-white/5 backdrop-blur-md p-5 rounded-xl border border-white/10 h-full shadow-xl overflow-auto">
      <div className="media-panel-section media-panel-section--mode">
        <div className="flex items-center justify-between mb-3">
          <h2 className="media-panel-title font-semibold ui-text">生成模式</h2>
          <button
            type="button"
            onClick={() => setIsPromptManagerOpen(true)}
            className="media-prompt-manager-trigger inline-flex items-center justify-center w-9 h-9 rounded-lg border transition"
            title="提示词管理"
            aria-label="提示词管理"
          >
            <BookText size={16} />
          </button>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            onClick={() => onModeChange("txt2img")}
            className={`media-mode-btn py-2.5 px-4 rounded-lg border transition ${
              mode === "txt2img"
                ? "media-mode-btn--active ui-badge-accent text-white border"
                : "border border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)]"
            }`}
          >
            文生图
          </button>
          <button
            type="button"
            onClick={() => onModeChange("img2img")}
            className={`media-mode-btn py-2.5 px-4 rounded-lg border transition ${
              mode === "img2img"
                ? "media-mode-btn--active ui-badge-accent text-white border"
                : "border border-[color:var(--border)] ui-text-dim hover:bg-[color:var(--panel-hover)]"
            }`}
          >
            图生图
          </button>
        </div>
      </div>

      {isPromptManagerOpen && portalTarget ? createPortal(promptManager, portalTarget) : null}

      <div className="media-panel-section media-panel-section--prompt">
        <div className="flex items-center justify-between mb-2">
          <label className="media-panel-label text-sm font-medium ui-text-muted">主提示词</label>
          <button
            type="button"
            onClick={onExpandPrompt}
            disabled={isExpanding || !prompt.trim()}
            className="media-expand-btn ui-surface-info-soft ui-info-text inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-sm transition disabled:opacity-50 disabled:cursor-not-allowed hover:opacity-90"
          >
            {isExpanding ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
            自动扩写
          </button>
        </div>
        <div className="media-textarea-shell overflow-hidden rounded-lg border border-white/10 bg-white/5 shadow-sm">
          <textarea
            className="media-textarea w-full p-4 bg-transparent border-0 resize-none focus:outline-none ui-text placeholder:text-[color:var(--text-dim)]"
            style={{ height: `${promptHeight}px` }}
            placeholder={mode === "txt2img" ? "描述你想生成的画面内容..." : "描述希望如何改动参考图..."}
            value={prompt}
            onChange={(event) => onPromptChange(event.target.value)}
          />
          <div className="media-textarea-footer h-7 px-3 border-t border-white/10 bg-black/10 flex items-center justify-end">
            <ResizeHandle
              ariaLabel="调整主提示词输入框高度"
              onMouseDown={(event) => beginResize(event, promptHeight, setPromptHeight, 150)}
            />
          </div>
        </div>
      </div>

      <div className="media-panel-section media-panel-section--negative">
        <label className="media-panel-label block text-sm font-medium ui-text-muted mb-2">负向提示词</label>
        <div className="media-textarea-shell overflow-hidden rounded-lg border border-white/10 bg-white/5 shadow-sm">
          <textarea
            className="media-textarea w-full p-4 bg-transparent border-0 resize-none focus:outline-none ui-text placeholder:text-[color:var(--text-dim)]"
            style={{ height: `${negativePromptHeight}px` }}
            placeholder="可选：描述不希望出现的内容、风格或瑕疵..."
            value={negativePrompt}
            onChange={(event) => onNegativePromptChange(event.target.value)}
          />
          <div className="media-textarea-footer h-7 px-3 border-t border-white/10 bg-black/10 flex items-center justify-end">
            <ResizeHandle
              ariaLabel="调整负向提示词输入框高度"
              onMouseDown={(event) => beginResize(event, negativePromptHeight, setNegativePromptHeight, 90)}
            />
          </div>
        </div>
      </div>

      <div className="media-panel-section media-panel-section--dimensions grid grid-cols-2 gap-3">
        <div className="media-dimension-field">
          <label className="media-panel-label block text-sm font-medium ui-text-muted mb-2">宽度</label>
          <input
            type="number"
            min={256}
            step={64}
            ref={widthInputRef}
            value={widthInput}
            onChange={(event) => {
              const raw = event.target.value;
              setWidthInput(raw);
              if (raw === "") {
                return;
              }
              const parsed = Number(raw);
              if (Number.isNaN(parsed)) {
                return;
              }
              onWidthChange(parsed);
            }}
            onBlur={() => {
              const raw = widthInput.trim();
              if (!raw) {
                setWidthInput(String(width));
                return;
              }
              const parsed = Number(raw);
              if (!Number.isFinite(parsed)) {
                setWidthInput(String(width));
                return;
              }
              onWidthChange(parsed);
              setWidthInput(String(parsed));
            }}
            className="media-dimension-input ui-input w-full px-3 py-2.5 rounded-lg border border-[color:var(--border)] [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
          />
        </div>
        <div className="media-dimension-field">
          <label className="media-panel-label block text-sm font-medium ui-text-muted mb-2">高度</label>
          <input
            type="number"
            min={256}
            step={64}
            ref={heightInputRef}
            value={heightInput}
            onChange={(event) => {
              const raw = event.target.value;
              setHeightInput(raw);
              if (raw === "") {
                return;
              }
              const parsed = Number(raw);
              if (Number.isNaN(parsed)) {
                return;
              }
              onHeightChange(parsed);
            }}
            onBlur={() => {
              const raw = heightInput.trim();
              if (!raw) {
                setHeightInput(String(height));
                return;
              }
              const parsed = Number(raw);
              if (!Number.isFinite(parsed)) {
                setHeightInput(String(height));
                return;
              }
              onHeightChange(parsed);
              setHeightInput(String(parsed));
            }}
            className="media-dimension-input ui-input w-full px-3 py-2.5 rounded-lg border border-[color:var(--border)] [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
          />
        </div>
      </div>

      {requiresSource && (
        <div className="media-panel-section media-panel-section--sources">
          <div className="flex items-center justify-between mb-2">
            <label className="media-panel-label text-sm font-medium ui-text-muted">参考图片</label>
          </div>
          <label
            className={`media-source-dropzone block border border-dashed rounded-xl p-4 transition cursor-pointer ${
              isDraggingSource
                ? "media-source-dropzone--dragging border-white/40 bg-white/10"
                : "border-white/15 bg-black/20 hover:bg-black/25"
            }`}
            onDragEnter={handleSourceDragEnter}
            onDragOver={handleSourceDragOver}
            onDragLeave={handleSourceDragLeave}
            onDrop={handleSourceDrop}
          >
            <input type="file" accept="image/*" multiple className="hidden" onChange={handleFileChange} />
            <div className="flex items-center gap-3">
              <div className="media-source-icon w-11 h-11 rounded-lg bg-[color:var(--panel-hover)] flex items-center justify-center ui-accent-text">
                <ImagePlus size={18} className="ui-accent-text" />
              </div>
              <div className="flex-1 min-w-0">
                <div className="text-sm ui-text truncate">
                  {sourceImages.length > 0 ? `已选择 ${sourceImages.length} 张图，图片风格会随参考图改变` : "点击选择一张或多张参考图"}
                </div>
                <div className="text-xs ui-text-dim mt-1">最多支持3张参考图，提示词可提及“参考图1/2/3”</div>
              </div>
            </div>
          </label>
          {sourceImages.length > 0 && (
            <div className="media-source-list mt-3 grid grid-cols-2 gap-3">
              {sourceImages.map((file, index) => (
                <div
                  key={`${file.name}-${file.size}-${file.lastModified}-${index}`}
                  className="media-source-thumb rounded-lg overflow-hidden border border-white/10 bg-black/20"
                >
                  <div className="media-source-thumb-preview relative aspect-[4/3] bg-black/30 flex items-center justify-center p-2">
                    <span className="media-source-badge absolute left-2 top-2 inline-flex items-center rounded-md ui-badge-accent border px-2 py-1 text-[11px] font-medium text-white">
                      参考图{index + 1}
                    </span>
                    <button
                      type="button"
                      onClick={() => onRemoveSourceImage(index)}
                      className="media-source-remove absolute right-2 top-2 inline-flex items-center justify-center w-7 h-7 rounded-md ui-panel-strong ui-text hover:opacity-90 transition"
                      aria-label={`移除参考图${index + 1}`}
                    >
                      <X size={14} />
                    </button>
                    <img
                      src={sourcePreviewUrls[index]}
                      alt={`参考图${index + 1}`}
                      className="max-w-full max-h-full object-contain"
                    />
                  </div>
                  <div className="media-source-filename px-3 py-2 text-xs ui-text-dim truncate">{file.name}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <button
        type="button"
        onClick={onGenerate}
        disabled={!canGenerate}
        className={`media-generate-btn py-3 px-6 rounded-lg font-medium flex items-center justify-center gap-2 transition ${
          canGenerate
            ? "media-generate-btn--enabled ui-btn-primary shadow-lg hover:shadow-xl"
            : "media-generate-btn--disabled ui-btn-muted cursor-not-allowed"
        }`}
      >
        {isGenerating ? <Loader2 className="animate-spin" size={18} /> : <Wand2 size={18} />}
        {isGenerating ? "生成中..." : mode === "txt2img" ? "开始文生图" : "开始图生图"}
      </button>
    </div>
  );
}
