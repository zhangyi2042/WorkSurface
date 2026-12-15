"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import MediaLibraryPanel from "./MediaLibraryPanel";
import PromptPanel from "./PromptPanel";
import ResultPreview from "./ResultPreview";
import WatermarkStudio from "./WatermarkStudio";
import { deleteMediaLibraryItem, expandPrompt, fetchMediaLibrary, generateImage, resolveMediaUrl } from "./mediaApi";
import { DEFAULT_RATIO_OPTION, RATIO_OPTIONS } from "./types";
import { RELEASE_RUNTIME } from "../../lib/releaseManifest";
import type {
  MediaGenerateResult,
  MediaLibraryItem,
  MediaMode,
  MediaPromptPreset,
  MediaPreviewItem,
  MultimediaStudioProps,
} from "./types";

const PROMPT_PRESETS_STORAGE_KEY = "worksurface-media-prompt-presets";
const MEDIA_PROMPT_STATE_NAMESPACE = "mediaPromptPresets";

const isMediaPromptPreset = (item: unknown): item is MediaPromptPreset => {
  if (!item || typeof item !== "object") {
    return false;
  }
  const preset = item as Record<string, unknown>;
  return (
    typeof preset.id === "string" &&
    typeof preset.name === "string" &&
    typeof preset.prompt === "string" &&
    typeof preset.negativePrompt === "string" &&
    typeof preset.createdAt === "string"
  );
};

const parsePromptPresetCache = (raw: string | null): MediaPromptPreset[] | null => {
  if (!raw) {
    return null;
  }
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return null;
    }
    return parsed.filter(isMediaPromptPreset);
  } catch {
    return null;
  }
};

export default function MultimediaStudio({
  API_BASE,
  onStatusUpdate,
  collapsed = false,
  comfyuiUrl = RELEASE_RUNTIME.comfyuiUrl,
  mediaPath = "",
  vllmUrl,
  model = "",
  reasoningDepth = "medium",
  temperature = 0.7,
  topP = 0.95,
  maxTokens = 4096,
}: MultimediaStudioProps) {
  const [studioKind, setStudioKind] = useState<"ai" | "watermark">("ai");
  const [mode, setMode] = useState<MediaMode>("txt2img");
  const [prompt, setPrompt] = useState("");
  const [negativePrompt, setNegativePrompt] = useState("");
  const [ratio, setRatio] = useState(DEFAULT_RATIO_OPTION.value);
  const [width, setWidth] = useState(DEFAULT_RATIO_OPTION.width);
  const [height, setHeight] = useState(DEFAULT_RATIO_OPTION.height);
  const [comfyuiBaseUrl, setComfyuiBaseUrl] = useState(comfyuiUrl);
  const [sourceImages, setSourceImages] = useState<File[]>([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isExpanding, setIsExpanding] = useState(false);
  const [result, setResult] = useState<MediaGenerateResult | null>(null);
  const [libraryItems, setLibraryItems] = useState<MediaLibraryItem[]>([]);
  const [selectedFilename, setSelectedFilename] = useState("");
  const [error, setError] = useState("");
  const [previewImage, setPreviewImage] = useState<{ url: string; name: string } | null>(null);
  const [promptPresets, setPromptPresets] = useState<MediaPromptPreset[]>([]);
  const [selectedPresetId, setSelectedPresetId] = useState("");
  const saveTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingPresetStateRef = useRef<{ promptPresets: MediaPromptPreset[]; selectedPresetId: string } | null>(null);
  const isLoadingPromptStateRef = useRef(false);
  const [isPromptStateReady, setIsPromptStateReady] = useState(false);

  const persistPromptState = useCallback(
    async (stateToSave: { promptPresets: MediaPromptPreset[]; selectedPresetId: string }) => {
      try {
        await window.electronAPI?.saveAppState(MEDIA_PROMPT_STATE_NAMESPACE, stateToSave);
      } catch {
        // Ignore disk write failures and keep runtime editable.
      }
    },
    []
  );

  useEffect(() => {
    setComfyuiBaseUrl(comfyuiUrl || RELEASE_RUNTIME.comfyuiUrl);
  }, [comfyuiUrl]);

  useEffect(() => {
    const restorePromptState = async () => {
      if (typeof window === "undefined") {
        setIsPromptStateReady(true);
        return;
      }

      isLoadingPromptStateRef.current = true;
      try {
        const savedState = await window.electronAPI?.loadAppState(MEDIA_PROMPT_STATE_NAMESPACE);
        const diskPresets = Array.isArray(savedState?.promptPresets)
          ? savedState.promptPresets.filter(isMediaPromptPreset)
          : null;
        const diskSelectedPresetId =
          typeof savedState?.selectedPresetId === "string" ? savedState.selectedPresetId : "";

        if (diskPresets && diskPresets.length > 0) {
          setPromptPresets(diskPresets);
          setSelectedPresetId(
            diskPresets.some((item: MediaPromptPreset) => item.id === diskSelectedPresetId) ? diskSelectedPresetId : diskPresets[0].id
          );
          window.localStorage.setItem(PROMPT_PRESETS_STORAGE_KEY, JSON.stringify(diskPresets));
          return;
        }

        const cachedPresets = parsePromptPresetCache(window.localStorage.getItem(PROMPT_PRESETS_STORAGE_KEY));
        if (cachedPresets && cachedPresets.length > 0) {
          setPromptPresets(cachedPresets);
          setSelectedPresetId(cachedPresets[0].id);
        }
      } catch {
        const cachedPresets = parsePromptPresetCache(window.localStorage.getItem(PROMPT_PRESETS_STORAGE_KEY));
        if (cachedPresets && cachedPresets.length > 0) {
          setPromptPresets(cachedPresets);
          setSelectedPresetId(cachedPresets[0].id);
        }
      } finally {
        window.setTimeout(() => {
          isLoadingPromptStateRef.current = false;
          setIsPromptStateReady(true);
        }, 0);
      }
    };

    restorePromptState();
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }

    try {
      window.localStorage.setItem(PROMPT_PRESETS_STORAGE_KEY, JSON.stringify(promptPresets));
    } catch {
      // Ignore write failures to avoid blocking image generation.
    }
  }, [promptPresets]);

  useEffect(() => {
    if (!isPromptStateReady || isLoadingPromptStateRef.current || typeof window === "undefined") {
      return;
    }

    pendingPresetStateRef.current = {
      promptPresets,
      selectedPresetId,
    };

    if (saveTimeoutRef.current) {
      clearTimeout(saveTimeoutRef.current);
    }

    saveTimeoutRef.current = setTimeout(async () => {
      const stateToSave = pendingPresetStateRef.current;
      if (!stateToSave) {
        return;
      }

      await persistPromptState(stateToSave);
      pendingPresetStateRef.current = null;
    }, 400);

    return () => {
      if (saveTimeoutRef.current) {
        clearTimeout(saveTimeoutRef.current);
        saveTimeoutRef.current = null;
      }
    };
  }, [isPromptStateReady, persistPromptState, promptPresets, selectedPresetId]);

  useEffect(() => {
    return () => {
      if (saveTimeoutRef.current) {
        clearTimeout(saveTimeoutRef.current);
        saveTimeoutRef.current = null;
      }

      if (typeof window === "undefined") {
        return;
      }

      const stateToSave = pendingPresetStateRef.current;
      if (!stateToSave) {
        return;
      }

      persistPromptState(stateToSave);
      pendingPresetStateRef.current = null;
    };
  }, [persistPromptState]);

  useEffect(() => {
    const loadLibrary = async () => {
      try {
        const items = await fetchMediaLibrary(API_BASE);
        setLibraryItems(items);
        setSelectedFilename((current) => current || items[0]?.filename || "");
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        setError(message);
      }
    };

    loadLibrary();
  }, [API_BASE]);

  const updateStatus = (statusText: string, progress: number, isIndeterminate: boolean) => {
    onStatusUpdate?.({
      statusText,
      wordCount: 0,
      charCount: prompt.length,
      progress,
      isIndeterminate,
    });
  };

  const handleRatioChange = (nextRatio: string) => {
    setRatio(nextRatio);
    const option = RATIO_OPTIONS.find((item) => item.value === nextRatio) || DEFAULT_RATIO_OPTION;
    setWidth(option.width);
    setHeight(option.height);
  };


  const reloadLibrary = async (preferredFilename?: string) => {
    const items = await fetchMediaLibrary(API_BASE);
    setLibraryItems(items);
    const nextSelected =
      (preferredFilename && items.find((item) => item.filename === preferredFilename)?.filename) ||
      items[0]?.filename ||
      "";
    setSelectedFilename(nextSelected);
  };
  const handleExpandPrompt = async () => {
    if (!prompt.trim() || isExpanding) return;


    setError("");
    setIsExpanding(true);
    updateStatus("提示词扩写中...", 0, true);

    try {
      const expanded = await expandPrompt({
        API_BASE,
        prompt,
        vllmUrl,
        model,
        reasoningDepth,
        temperature,
        topP,
        maxTokens,
      });
      setPrompt(expanded);
      updateStatus("提示词扩写完成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      updateStatus("提示词扩写失败", 0, false);
    } finally {
      setIsExpanding(false);
    }
  };

  const handleGenerate = async () => {
    if (!prompt.trim() || isGenerating) return;
    if (mode === "img2img" && sourceImages.length === 0) {
      setError("图生图模式需要先上传至少一张参考图片");
      return;
    }

    setError("");
    setResult(null);
    setIsGenerating(true);
    updateStatus(mode === "img2img" ? "图生图生成中..." : "文生图生成中...", 0, true);

    try {
      const data = await generateImage({
        API_BASE,
        prompt,
        negativePrompt,
        mode,
        ratio,
        width,
        height,
        comfyuiUrl: comfyuiBaseUrl,
        mediaPath,
        sourceImages,
      });
      setResult(data);
      await reloadLibrary(data.filename);
      setSelectedFilename(data.filename);
      updateStatus("图片生成完成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      updateStatus("图片生成失败", 0, false);
    } finally {
      setIsGenerating(false);
    }
  };

  const selectedLibraryItem =
    libraryItems.find((item) => item.filename === selectedFilename) || libraryItems[0] || null;

  const previewItem: MediaPreviewItem | null = result
    ? result
    : selectedLibraryItem
      ? {
          ...selectedLibraryItem,
        }
      : null;

  const openOriginalPreview = (item?: MediaPreviewItem | MediaLibraryItem | null) => {
    const targetItem = item || previewItem;
    if (!targetItem) return;
    setSelectedFilename(targetItem.filename);
    setPreviewImage({
      url: resolveMediaUrl(API_BASE, targetItem.download_url || targetItem.preview_url),
      name: targetItem.filename,
    });
  };

  const handleDeleteLibraryItem = async (item: MediaLibraryItem) => {
    try {
      setError("");
      await deleteMediaLibraryItem(API_BASE, item.filename);
      setResult((current) => (current?.filename === item.filename ? null : current));
      if (previewImage?.name === item.filename) {
        setPreviewImage(null);
      }
      await reloadLibrary(selectedFilename === item.filename ? undefined : selectedFilename);
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
    }
  };

  const handleCreatePromptPreset = (preset: { name: string; prompt: string; negativePrompt: string }) => {
    const trimmedName = preset.name.trim();
    const trimmedPrompt = preset.prompt.trim();
    const trimmedNegativePrompt = preset.negativePrompt.trim();

    if (!trimmedName) {
      setError("请先填写提示词名称");
      return;
    }
    if (!trimmedPrompt) {
      setError("请先输入主提示词后再保存");
      return;
    }

    setError("");
    const presetId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const nextPreset: MediaPromptPreset = {
      id: presetId,
      name: trimmedName,
      prompt: trimmedPrompt,
      negativePrompt: trimmedNegativePrompt,
      createdAt: new Date().toISOString(),
    };

    setPromptPresets((current) => [nextPreset, ...current]);
    setSelectedPresetId(presetId);
    updateStatus("提示词已保存", 100, false);
  };

  const handleUpdatePromptPreset = (presetId: string, preset: { name: string; prompt: string; negativePrompt: string }) => {
    const trimmedName = preset.name.trim();
    const trimmedPrompt = preset.prompt.trim();
    const trimmedNegativePrompt = preset.negativePrompt.trim();

    if (!presetId) {
      setError("请先选择要更新的提示词");
      return;
    }
    if (!trimmedName) {
      setError("请先填写提示词名称");
      return;
    }
    if (!trimmedPrompt) {
      setError("请先输入主提示词后再保存");
      return;
    }

    setError("");
    setPromptPresets((current) =>
      current.map((item) =>
        item.id === presetId
          ? {
              ...item,
              name: trimmedName,
              prompt: trimmedPrompt,
              negativePrompt: trimmedNegativePrompt,
            }
          : item
      )
    );
    setSelectedPresetId(presetId);
    updateStatus("提示词已更新", 100, false);
  };

  const handleApplyPromptToInputs = (nextPrompt: string, nextNegativePrompt: string) => {
    setError("");
    setPrompt(nextPrompt);
    setNegativePrompt(nextNegativePrompt);
    updateStatus("提示词已填充", 100, false);
  };

  const handleDeletePromptPreset = (presetId: string) => {
    if (!presetId) {
      setError("请先选择要删除的提示词");
      return;
    }
    setError("");
    setPromptPresets((current) => {
      const next = current.filter((item) => item.id !== presetId);
      setSelectedPresetId((selected) => (selected === presetId ? next[0]?.id || "" : selected));
      return next;
    });
    updateStatus("提示词已删除", 100, false);
  };

  const studioKindToggle = (
    <div className="inline-flex rounded-xl border border-white/10 bg-black/20 p-1 gap-1 w-full">
      <button
        type="button"
        onClick={() => setStudioKind("ai")}
        className={`flex-1 px-4 py-2 rounded-lg text-sm transition ${
          studioKind === "ai" ? "ui-badge-accent text-white" : "ui-text-dim hover:bg-white/5"
        }`}
      >
        AI 生成
      </button>
      <button
        type="button"
        onClick={() => setStudioKind("watermark")}
        className={`flex-1 px-4 py-2 rounded-lg text-sm transition ${
          studioKind === "watermark" ? "ui-badge-accent text-white" : "ui-text-dim hover:bg-white/5"
        }`}
      >
        水印处理
      </button>
    </div>
  );

  return (
    <>
      <div className="w-full h-full flex flex-col overflow-hidden">
        {studioKind === "watermark" ? (
          <WatermarkStudio
            API_BASE={API_BASE}
            collapsed={collapsed}
            comfyuiUrl={comfyuiBaseUrl}
            onStatusUpdate={onStatusUpdate}
            headerControls={studioKindToggle}
          />
        ) : (
          <div className="media-studio-root w-full h-full flex gap-4 p-4 overflow-hidden">
            <MediaLibraryPanel
              API_BASE={API_BASE}
              collapsed={collapsed}
              items={libraryItems}
              selectedFilename={selectedFilename}
              headerControls={studioKindToggle}
              onSelect={(item) => {
                setSelectedFilename(item.filename);
                setResult(null);
                setError("");
              }}
              onOpenOriginal={(item) => openOriginalPreview(item)}
              onDelete={handleDeleteLibraryItem}
            />

            <PromptPanel
              mode={mode}
              prompt={prompt}
              negativePrompt={negativePrompt}
              width={width}
              height={height}
              mediaPath={mediaPath}
              sourceImages={sourceImages}
              isGenerating={isGenerating}
              isExpanding={isExpanding}
              onModeChange={(nextMode) => {
                setMode(nextMode);
                setError("");
              }}
              onPromptChange={setPrompt}
              onNegativePromptChange={setNegativePrompt}
              onWidthChange={setWidth}
              onHeightChange={setHeight}
              onSourceImagesChange={(files) => {
                setSourceImages((current) => {
                  const next = [...current];
                  files.forEach((file) => {
                    if (next.length >= 3) {
                      return;
                    }
                    const exists = next.some(
                      (item) =>
                        item.name === file.name &&
                        item.size === file.size &&
                        item.lastModified === file.lastModified
                    );
                    if (!exists) {
                      next.push(file);
                    }
                  });
                  return next;
                });
              }}
              onRemoveSourceImage={(index) => {
                setSourceImages((current) => current.filter((_, currentIndex) => currentIndex !== index));
              }}
              promptPresets={promptPresets}
              selectedPresetId={selectedPresetId}
              onSelectedPresetChange={setSelectedPresetId}
              onCreatePromptPreset={handleCreatePromptPreset}
              onUpdatePromptPreset={handleUpdatePromptPreset}
              onApplyPromptToInputs={handleApplyPromptToInputs}
              onDeletePromptPreset={() => handleDeletePromptPreset(selectedPresetId)}
              onExpandPrompt={handleExpandPrompt}
              onGenerate={handleGenerate}
            />

            <ResultPreview
              API_BASE={API_BASE}
              result={previewItem}
              isGenerating={isGenerating}
              error={error}
              onOpenOriginal={() => openOriginalPreview()}
            />
          </div>
        )}
      </div>
      {previewImage?.url && (
        <div
          className="media-preview-overlay fixed inset-0 z-[70] bg-black/92 flex items-center justify-center p-6"
          onClick={() => setPreviewImage(null)}
        >
          <div className="media-preview-shell w-full h-full flex items-center justify-center overflow-auto">
            <img
              src={previewImage.url}
              alt={previewImage.name}
              className="media-preview-image block w-auto h-auto max-w-full max-h-full object-contain select-none"
            />
          </div>
        </div>
      )}
    </>
  );
}
