export type MediaMode = "txt2img" | "img2img";

export interface MediaPromptPreset {
  id: string;
  name: string;
  prompt: string;
  negativePrompt: string;
  createdAt: string;
}

export interface StatusUpdatePayload {
  statusText: string;
  wordCount: number;
  charCount: number;
  progress: number;
  isIndeterminate: boolean;
}

export interface MultimediaStudioProps {
  API_BASE: string;
  onStatusUpdate?: (status: StatusUpdatePayload) => void;
  collapsed?: boolean;
  maxTokens?: number;
  vllmUrl?: string;
  model?: string;
  reasoningDepth?: string;
  temperature?: number;
  topP?: number;
  comfyuiUrl?: string;
  mediaPath?: string;
}

export interface MediaGenerateResult {
  success: boolean;
  mode: MediaMode;
  media_type: "image";
  prompt: string;
  negative_prompt: string;
  ratio: string;
  width: number;
  height: number;
  prompt_id: string;
  preview_url: string;
  download_url: string;
  file_size?: number;
  saved_output_path: string;
  filename: string;
  created_at: string;
  comfyui_image: {
    filename: string;
    subfolder: string;
    type: string;
  };
}

export interface MediaLibraryItem {
  filename: string;
  preview_url: string;
  download_url: string;
  created_at: string;
  file_size?: number;
  mode: MediaMode;
  prompt: string;
  negative_prompt: string;
  ratio: string;
  width: number;
  height: number;
  saved_output_path: string;
}

export interface MediaPreviewItem {
  filename: string;
  preview_url: string;
  download_url: string;
  created_at: string;
  file_size?: number;
  mode: MediaMode;
  prompt: string;
  negative_prompt: string;
  ratio: string;
  width: number;
  height: number;
  saved_output_path: string;
  prompt_id?: string;
  comfyui_image?: {
    filename: string;
    subfolder: string;
    type: string;
  };
}

export interface RatioOption {
  value: string;
  label: string;
  width: number;
  height: number;
}

export const RATIO_OPTIONS: RatioOption[] = [
  { value: "16:9", label: "16:9 宽屏", width: 1344, height: 768 },
  { value: "9:16", label: "9:16 竖屏", width: 768, height: 1344 },
  { value: "4:3", label: "4:3 标准", width: 1152, height: 864 },
  { value: "1:1", label: "1:1 方形", width: 1024, height: 1024 },
];

export const DEFAULT_RATIO_OPTION = RATIO_OPTIONS[0];
