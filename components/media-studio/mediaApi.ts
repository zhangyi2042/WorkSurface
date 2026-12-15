import type {
  BatchWatermarkLayout,
  BatchWatermarkRenderedPreview,
  BatchWatermarkSamples,
  MediaBatchResult,
  MediaGenerateResult,
  MediaLibraryItem,
  MediaMode,
  PhotoRosterResult,
  PhotoRosterRow,
  WatermarkFontOption,
} from "./types";

interface ExpandPromptParams {
  API_BASE: string;
  prompt: string;
  vllmUrl?: string;
  model?: string;
  reasoningDepth?: string;
  temperature?: number;
  topP?: number;
  maxTokens?: number;
}

interface GenerateImageParams {
  API_BASE: string;
  prompt: string;
  negativePrompt: string;
  mode: MediaMode;
  ratio: string;
  width: number;
  height: number;
  comfyuiUrl?: string;
  mediaPath?: string;
  sourceImages?: File[];
}

interface RemoveWatermarkBatchParams {
  API_BASE: string;
  sourceDir: string;
  outputDir?: string;
  comfyuiUrl?: string;
}

interface AddCheckinWatermarkBatchParams {
  API_BASE: string;
  files: File[];
  templateId: string;
  dateText: string;
  timeText: string;
  locationText: string;
  positionX?: number;
  positionY?: number;
  outputDir?: string;
}

interface StoreRenderedCheckinWatermarkBatchParams extends AddCheckinWatermarkBatchParams {
  sourceFilenames?: string[];
}

interface AddCustomWatermarkBatchParams {
  API_BASE: string;
  sourceDir: string;
  outputDir?: string;
  nameList?: File | null;
  materials: File[];
  layout: BatchWatermarkLayout;
}

export async function expandPrompt({
  API_BASE,
  prompt,
  vllmUrl,
  model,
  reasoningDepth,
  temperature,
  topP,
  maxTokens,
}: ExpandPromptParams): Promise<string> {
  const response = await fetch(`${API_BASE}/media/expand-prompt`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      prompt,
      vllm_url: vllmUrl || undefined,
      model: model || undefined,
      reasoning_depth: reasoningDepth,
      temperature,
      top_p: topP,
      max_tokens: maxTokens,
    }),
  });

  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "提示词扩写失败");
  }

  const data = (await response.json()) as { prompt?: string };
  const expanded = data.prompt?.trim();
  if (!expanded) {
    throw new Error("提示词扩写结果为空");
  }
  return expanded;
}

export async function generateImage({
  API_BASE,
  prompt,
  negativePrompt,
  mode,
  ratio,
  width,
  height,
  comfyuiUrl,
  mediaPath,
  sourceImages,
}: GenerateImageParams): Promise<MediaGenerateResult> {
  const formData = new FormData();
  formData.append("prompt", prompt);
  formData.append("negative_prompt", negativePrompt);
  formData.append("media_type", "image");
  formData.append("mode", mode);
  formData.append("ratio", ratio);
  formData.append("width", String(width));
  formData.append("height", String(height));

  if (comfyuiUrl?.trim()) {
    formData.append("comfyui_url", comfyuiUrl.trim());
  }
  if (mediaPath?.trim()) {
    formData.append("output_dir", mediaPath.trim());
  }
  if (mode === "img2img" && sourceImages && sourceImages.length > 0) {
    if (sourceImages.length === 1) {
      formData.append("source_image", sourceImages[0]);
    } else {
      sourceImages.slice(0, 3).forEach((file) => {
        formData.append("source_images", file);
      });
    }
  }

  const response = await fetch(`${API_BASE}/media/generate`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "图片生成失败");
  }

  return (await response.json()) as MediaGenerateResult;
}

export async function fetchMediaLibrary(API_BASE: string): Promise<MediaLibraryItem[]> {
  const response = await fetch(`${API_BASE}/media/library`);
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "读取图库失败");
  }

  const data = (await response.json()) as { items?: MediaLibraryItem[] };
  return Array.isArray(data.items) ? data.items : [];
}

export async function fetchWatermarkFonts(API_BASE: string): Promise<WatermarkFontOption[]> {
  const response = await fetch(`${API_BASE}/media/watermark/fonts`);
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "读取系统字体失败");
  }

  const data = (await response.json()) as { fonts?: WatermarkFontOption[] };
  return Array.isArray(data.fonts) ? data.fonts : [];
}

export async function removeWatermarkBatch({
  API_BASE,
  sourceDir,
  outputDir,
  comfyuiUrl,
}: RemoveWatermarkBatchParams): Promise<MediaBatchResult> {
  const response = await fetch(`${API_BASE}/media/watermark/remove-batch`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      source_dir: sourceDir,
      output_dir: outputDir || "",
      comfyui_url: comfyuiUrl || undefined,
    }),
  });
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "批量去水印失败");
  }
  return (await response.json()) as MediaBatchResult;
}

export async function addCheckinWatermarkBatch({
  API_BASE,
  files,
  templateId,
  dateText,
  timeText,
  locationText,
  positionX,
  positionY,
  outputDir,
}: AddCheckinWatermarkBatchParams): Promise<MediaBatchResult> {
  const formData = new FormData();
  formData.append("template_id", templateId);
  formData.append("date_text", dateText);
  formData.append("time_text", timeText);
  formData.append("location_text", locationText);
  if (typeof positionX === "number" && Number.isFinite(positionX)) {
    formData.append("position_x", String(positionX));
  }
  if (typeof positionY === "number" && Number.isFinite(positionY)) {
    formData.append("position_y", String(positionY));
  }
  if (outputDir?.trim()) {
    formData.append("output_dir", outputDir.trim());
  }
  files.forEach((file) => {
    formData.append("files", file);
  });

  const response = await fetch(`${API_BASE}/media/watermark/checkin-batch`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "批量添加打卡水印失败");
  }
  return (await response.json()) as MediaBatchResult;
}

export async function storeRenderedCheckinWatermarkBatch({
  API_BASE,
  files,
  templateId,
  dateText,
  timeText,
  locationText,
  sourceFilenames,
  positionX,
  positionY,
  outputDir,
}: StoreRenderedCheckinWatermarkBatchParams): Promise<MediaBatchResult> {
  const formData = new FormData();
  formData.append("template_id", templateId);
  formData.append("date_text", dateText);
  formData.append("time_text", timeText);
  formData.append("location_text", locationText);
  if (typeof positionX === "number" && Number.isFinite(positionX)) {
    formData.append("position_x", String(positionX));
  }
  if (typeof positionY === "number" && Number.isFinite(positionY)) {
    formData.append("position_y", String(positionY));
  }
  if (outputDir?.trim()) {
    formData.append("output_dir", outputDir.trim());
  }
  (sourceFilenames || []).forEach((sourceFilename) => {
    formData.append("source_filenames", sourceFilename);
  });
  files.forEach((file) => {
    formData.append("files", file);
  });

  const response = await fetch(`${API_BASE}/media/watermark/checkin-store-batch`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "保存打卡水印导出结果失败");
  }
  return (await response.json()) as MediaBatchResult;
}

export async function fetchBatchWatermarkSamples(
  API_BASE: string,
  sourceDir: string
): Promise<BatchWatermarkSamples> {
  const formData = new FormData();
  formData.append("source_dir", sourceDir);
  const response = await fetch(`${API_BASE}/media/watermark/samples`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    throw new Error((await safeReadError(response)) || "读取预览照片失败");
  }
  return (await response.json()) as BatchWatermarkSamples;
}

interface RenderBatchWatermarkPreviewParams {
  API_BASE: string;
  sourceDir: string;
  orientation: "landscape" | "portrait";
  materials: File[];
  layout: BatchWatermarkLayout;
  nameList?: File | null;
}

interface RecognizePhotoRosterParams {
  API_BASE: string;
  sourceDir: string;
  city: string;
  dateStart: string;
  dateEnd: string;
  dailyStart: string;
  dailyEnd: string;
  amapKey?: string;
  forceRefresh?: boolean;
  useAi?: boolean;
  executorCount?: number;
  skipWorkdays?: boolean;
}

interface ExportPhotoRosterParams {
  API_BASE: string;
  rows: PhotoRosterRow[];
  outputPath: string;
}

export async function recognizePhotoRoster({
  API_BASE,
  sourceDir,
  city,
  dateStart,
  dateEnd,
  dailyStart,
  dailyEnd,
  amapKey,
  forceRefresh,
  useAi = true,
  executorCount = 1,
  skipWorkdays = false,
}: RecognizePhotoRosterParams): Promise<PhotoRosterResult> {
  const response = await fetch(`${API_BASE}/media/watermark/roster/recognize`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      source_dir: sourceDir,
      city: city.trim(),
      date_start: dateStart,
      date_end: dateEnd,
      daily_start: dailyStart,
      daily_end: dailyEnd,
      amap_key: amapKey?.trim() || "",
      force_refresh: Boolean(forceRefresh),
      use_ai: useAi,
      executor_count: Math.max(1, Math.round(executorCount)),
      skip_workdays: Boolean(skipWorkdays),
    }),
  });
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "识别照片名单失败");
  }
  return (await response.json()) as PhotoRosterResult;
}

export async function exportPhotoRoster({
  API_BASE,
  rows,
  outputPath,
}: ExportPhotoRosterParams): Promise<{
  success: boolean;
  output_path: string;
  count: number;
  note?: string;
}> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 20000);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/media/watermark/roster/export`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        rows,
        output_path: outputPath,
      }),
      signal: controller.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error("导出超时，请确认后端服务已启动并已加载最新接口");
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
  if (!response.ok) {
    const error = await safeReadError(response);
    if (response.status === 404) {
      throw new Error("后端未加载照片名单导出接口，请重启应用后再试");
    }
    throw new Error(error || "导出照片名单失败");
  }
  return (await response.json()) as {
    success: boolean;
    output_path: string;
    count: number;
    note?: string;
  };
}

export async function renderBatchWatermarkPreview({
  API_BASE,
  sourceDir,
  orientation,
  materials,
  layout,
  nameList,
}: RenderBatchWatermarkPreviewParams): Promise<BatchWatermarkRenderedPreview> {
  const formData = new FormData();
  formData.append("source_dir", sourceDir);
  formData.append("orientation", orientation);
  formData.append("layout", JSON.stringify(layout));
  if (nameList) {
    formData.append("name_list", nameList);
  }
  materials.forEach((file) => formData.append("materials", file));

  const response = await fetch(`${API_BASE}/media/watermark/preview`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    throw new Error((await safeReadError(response)) || "生成预览失败");
  }
  return (await response.json()) as BatchWatermarkRenderedPreview;
}

export async function addCustomWatermarkBatch({
  API_BASE,
  sourceDir,
  outputDir,
  nameList,
  materials,
  layout,
}: AddCustomWatermarkBatchParams): Promise<MediaBatchResult> {
  const formData = new FormData();
  formData.append("source_dir", sourceDir);
  if (outputDir?.trim()) {
    formData.append("output_dir", outputDir.trim());
  }
  formData.append("layout", JSON.stringify(layout));
  if (nameList) {
    formData.append("name_list", nameList);
  }
  materials.forEach((file) => {
    formData.append("materials", file);
  });

  const response = await fetch(`${API_BASE}/media/watermark/batch-add`, {
    method: "POST",
    body: formData,
  });
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "批量添加水印失败");
  }
  return (await response.json()) as MediaBatchResult;
}

export async function deleteMediaLibraryItem(API_BASE: string, filename: string): Promise<void> {
  const response = await fetch(`${API_BASE}/media/library/${encodeURIComponent(filename)}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    const error = await safeReadError(response);
    throw new Error(error || "删除图片失败");
  }
}

export function resolveMediaUrl(API_BASE: string, url: string): string {
  if (!url) return "";
  if (/^https?:\/\//i.test(url)) {
    return url;
  }
  return `${API_BASE}${url.startsWith("/") ? url : `/${url}`}`;
}

async function safeReadError(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === "string") {
      return data.detail;
    }
    if (typeof data?.message === "string") {
      return data.message;
    }
  } catch {
    // noop
  }

  try {
    return await response.text();
  } catch {
    return "";
  }
}
