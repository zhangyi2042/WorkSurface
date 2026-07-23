import type { MediaGenerateResult, MediaLibraryItem, MediaMode } from "./types";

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
