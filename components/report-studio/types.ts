export interface ReportStudioProps {
  API_BASE: string;
  onStatusUpdate?: (status: {
    statusText: string;
    wordCount: number;
    charCount: number;
    progress: number;
    isIndeterminate: boolean;
  }) => void;
  collapsed?: boolean;
  maxTokens?: number;
  searchEngine?: string;
  reportPath?: string;
  vllmUrl?: string;
  model?: string;
  reasoningDepth?: string;
  temperature?: number;
  topP?: number;
}

export interface ReportAsset {
  original_name: string;
  stored_name: string;
  path: string;
  source?: string | null;
  preview_url?: string;
}

export interface GalleryAssetItem {
  stored_name: string;
  original_name: string;
  path: string;
  modified_at?: string;
  preview_url?: string;
}

export interface ReportSectionTemplate {
  id: string;
  title: string;
  description: string;
  enabled: boolean;
  prompt_template: string;
  word_count_range?: [number, number | null];
  [key: string]: any;
}

export interface WorkspaceSummary {
  id: string;
  workspace_id?: string;
  report_title: string;
  output_dir: string;
  created_at?: string;
  updated_at?: string;
  has_data_file?: boolean;
  section_count?: number;
  question_count?: number;
  charts_count?: number;
  data_file?: {
    original_name: string;
    stored_name: string;
    path?: string;
    text_length: number;
    question_count: number;
    preview_text: string;
  } | null;
  questionnaire_files?: Array<{
    original_name: string;
    stored_name: string;
    path: string;
    text_preview?: string;
  }>;
  cover_image?: ReportAsset | null;
  background_image?: ReportAsset | null;
  question_list?: string[];
  charts?: Array<{
    title: string;
    filename: string;
    filepath: string;
    page_num?: number | null;
  }>;
  sections?: Record<string, { id: string; title: string; content: string; updated_at: string }>;
}
