export type MediaMode = "txt2img" | "img2img" | "watermark_remove" | "checkin_watermark" | "batch_watermark";

export type WatermarkToolMode = "remove" | "checkin" | "batch";

export interface CheckinWatermarkTemplateOption {
  id: string;
  label: string;
}

export interface CheckinTemplatePosition {
  x: number;
  y: number;
}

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
  template_id?: string;
  template_label?: string;
  source_filename?: string;
  source_path?: string;
  location_text?: string;
  date_text?: string;
  time_text?: string;
  position_x?: number;
  position_y?: number;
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
  template_id?: string;
  template_label?: string;
  source_filename?: string;
  source_path?: string;
  location_text?: string;
  date_text?: string;
  time_text?: string;
  position_x?: number;
  position_y?: number;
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
  template_id?: string;
  template_label?: string;
  source_filename?: string;
  source_path?: string;
  location_text?: string;
  date_text?: string;
  time_text?: string;
  position_x?: number;
  position_y?: number;
}

export interface MediaBatchResult {
  success: boolean;
  items: MediaGenerateResult[];
  count: number;
  output_dir: string;
  source_dir?: string;
  portrait_count?: number;
  landscape_count?: number;
  unmatched?: string[];
  unmatched_count?: number;
}

export interface BatchWatermarkMaterialSlot {
  x: number;
  y: number;
  width: number;
  height: number;
  scale: number;
}

export interface BatchWatermarkMaterialLayout {
  opacity: number;
  lockAspect: boolean;
  landscape: BatchWatermarkMaterialSlot;
  portrait: BatchWatermarkMaterialSlot;
}

export interface BatchWatermarkTimeSlot {
  x: number;
  y: number;
  fontSize: number;
}

export interface BatchWatermarkTimeLayout {
  enabled: boolean;
  showClock: boolean;
  format: string;
  color: string;
  fontPath?: string;
  strokeEnabled?: boolean;
  strokeColor?: string;
  landscape: BatchWatermarkTimeSlot;
  portrait: BatchWatermarkTimeSlot;
}

export interface BatchWatermarkAddressLayout {
  enabled: boolean;
  text: string;
  color: string;
  fontPath?: string;
  strokeEnabled?: boolean;
  strokeColor?: string;
  landscape: BatchWatermarkTimeSlot;
  portrait: BatchWatermarkTimeSlot;
}

export interface WatermarkFontOption {
  name: string;
  style: string;
  path: string;
}

export interface BatchWatermarkSample {
  filename: string;
  width: number;
  height: number;
  data_url: string;
}

export interface BatchWatermarkSamples {
  landscape: BatchWatermarkSample | null;
  portrait: BatchWatermarkSample | null;
}

export interface BatchWatermarkRenderedPreview {
  filename: string;
  width: number;
  height: number;
  orientation: string;
  data_url: string;
}

export interface BatchWatermarkRange {
  start: string;
  end: string;
  dailyStart: string;
  dailyEnd: string;
}

export interface PhotoRosterRow {
  name: string;
  address: string;
  time: string;
  file_name: string;
  executor?: string;
  source?: string;
  source_url?: string;
  confidence?: string;
  engine?: string;
  note?: string;
  ai_used?: boolean;
  suggested_address?: string;
}

export interface PhotoRosterResult {
  success: boolean;
  rows: PhotoRosterRow[];
  photo_count: number;
  store_count: number;
  unresolved: string[];
  unresolved_count: number;
  city: string;
  province?: string;
  region?: string;
  scope?: "city" | "province" | "";
  provider: string;
  engine_counts?: Record<string, number>;
  engines?: string[];
  ai_used_count?: number;
  ai_suggested_count?: number;
  inferred_city?: string;
  inferred_province?: string;
  removed_foreign?: number;
  amap_quota_exhausted?: boolean;
  amap_calls?: number;
  baidu_calls?: number;
  baidu_disabled?: boolean;
  executor_count?: number;
  skip_workdays?: boolean;
  holiday_source?: string;
  holiday_dates?: string[];
  holiday_note?: string;
}

export interface BatchWatermarkLayout {
  materials: BatchWatermarkMaterialLayout[];
  time: BatchWatermarkTimeLayout;
  address: BatchWatermarkAddressLayout;
  range: BatchWatermarkRange;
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

export const CHECKIN_WATERMARK_TEMPLATE_OPTIONS: CheckinWatermarkTemplateOption[] = [
  { id: "template_a", label: "橙标卡片" },
  { id: "template_b", label: "绿标卡片" },
  { id: "template_c", label: "大字时间" },
  { id: "template_d", label: "极简白字" },
  { id: "template_e", label: "定位横条" },
  { id: "template_f", label: "蓝标记录" },
];

export function getMediaModeLabel(mode: MediaMode): string {
  switch (mode) {
    case "img2img":
      return "图生图";
    case "watermark_remove":
      return "去水印";
    case "checkin_watermark":
      return "打卡水印";
    case "batch_watermark":
      return "批量水印";
    case "txt2img":
    default:
      return "文生图";
  }
}
