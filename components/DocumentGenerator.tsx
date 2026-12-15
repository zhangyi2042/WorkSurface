// components/DocumentGenerator.tsx - 文档生成 UI 组件（完整布局，含折叠控制）
"use client";
import { useState, useRef, useCallback, useEffect, useMemo } from "react";
import type { ReactNode } from "react";
import { FileText, Sparkles, Download, Loader2, Plus, Trash2, Clock, Settings, ChevronDown, ChevronRight, Folder, Upload, X, File as FileIcon, AlertTriangle } from "lucide-react";
import { toPng } from "html-to-image";
import PPTSlidePreview from "./PPTSlidePreview"; // 骞荤伅鐗囬瑙堢粍浠?
import { buildStreamingPreviewContent, stripThinkingTags } from "../utils/aiResponseFilter";
import { estimateStreamingProgress } from "../utils/streamProgress";

interface DocumentGeneratorProps {
  API_BASE: string;
  onStatusUpdate?: (status: {
    statusText: string;
    wordCount: number;
    charCount: number;
    progress: number;
    isIndeterminate: boolean;
  }) => void;
  collapsed?: boolean;
  documentPaths?: Array<{ id: string; path: string; displayName?: string }>; // 支持多个文档路径
  onDocumentPathsChange?: (documentPaths: Array<{ id: string; path: string; displayName?: string }>) => void;
  vllmUrl?: string; // AI 调用地址
  model?: string;
  reasoningDepth?: string;
  temperature?: number;
  topP?: number;
  maxTokens?: number; // AI 最大生成 token 数（全局设置）
  searchEngine?: string;
}

interface DocumentItem {
  id: string;
  title: string;
  type: 'word' | 'ppt' | 'pdf' | 'excel';
  date: string;
  content: string;
  folder?: string; // 用户自定义文件夹
  extension?: string; // 文件扩展名
  isDirectory?: boolean; // 是否是目录
  relativePath?: string; // 相对路径
  sourcePathId?: string; // 来源路径ID
  sourceDisplayName?: string; // 来源显示名称
  sourcePath?: string; // 来源路径
  size?: number; // 文件大小（字节）
  childCount?: number; // 文件夹直属子项数量
  hasDetails?: boolean; // 是否已读取大小/时间等详情
}

interface DocumentTreeNode {
  key: string;
  title: string;
  count: number;
  docs: DocumentItem[];
  children: DocumentTreeNode[];
  folder?: DocumentItem;
}

type SortMode = 'smart' | 'format';
type DocumentPathSetting = { id: string; path: string; displayName?: string };
type UploadedSourceFile = File & { __relativePath?: string };

const DOCUMENT_LIST_STATE_NAMESPACE = 'documentList';
const DOC_LIST_CACHE_KEY = 'doc-list-state';
const PPT_DRAFT_LEGACY_KEY = 'ppt_edited_plan';
const PPT_DRAFT_STORAGE_PREFIX = 'ppt_edited_plan';
const STREAM_STATUS_MARKER = '[[STATUS]]';
const STREAM_PHASE_MARKER = '[[STREAM]]';
const EXCLUDED_UPLOAD_EXTENSIONS = new Set([
  '.mp3', '.wav', '.m4a', '.aac', '.ogg', '.flac',
  '.mp4', '.mov', '.mkv', '.webm', '.avi'
]);
const SUPPORTED_UPLOAD_EXTENSIONS = new Set([
  '.txt', '.md', '.doc', '.docx', '.ppt', '.pptx', '.pdf',
  '.xlsx', '.xls', '.csv', '.json', '.xml', '.html', '.htm',
  '.yaml', '.yml', '.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'
]);

const normalizeRelativePath = (relativePath?: string) => {
  return relativePath ? relativePath.replace(/\\/g, '/') : '';
};

const normalizeSearchText = (value?: string) => {
  return normalizeRelativePath(value || '')
    .toLowerCase()
    .trim();
};

const compactSearchText = (value?: string) => {
  return normalizeSearchText(value).replace(/[\s\-_/\\.()\[\]{}]+/g, '');
};

const splitSearchTokens = (keyword: string) => {
  return keyword
    .split(/[\s,，、;；]+/)
    .map(token => normalizeSearchText(token))
    .filter(Boolean);
};

const fuzzyMatch = (target: string, keyword: string) => {
  if (!target || !keyword) return false;
  let keywordIndex = 0;
  for (let i = 0; i < target.length && keywordIndex < keyword.length; i += 1) {
    if (target[i] === keyword[keywordIndex]) {
      keywordIndex += 1;
    }
  }
  return keywordIndex === keyword.length;
};

const matchesSearchToken = (targets: Array<string | undefined>, token: string) => {
  const normalizedToken = normalizeSearchText(token);
  if (!normalizedToken) return true;

  const compactToken = compactSearchText(normalizedToken);
  const searchableTargets = targets
    .map(target => normalizeSearchText(target))
    .filter(Boolean);

  return searchableTargets.some(target => {
    if (target.includes(normalizedToken)) return true;

    const compactTarget = compactSearchText(target);
    if (compactToken && compactTarget.includes(compactToken)) return true;
    if (compactToken && fuzzyMatch(compactTarget, compactToken)) return true;

    return fuzzyMatch(target.replace(/\s+/g, ''), normalizedToken.replace(/\s+/g, ''));
  });
};

const parseCachedJson = <T,>(value: string | null): T | null => {
  if (!value) return null;
  try {
    return JSON.parse(value) as T;
  } catch {
    return null;
  }
};

const getPptDraftStorageKey = (scopeKey: string) => `${PPT_DRAFT_STORAGE_PREFIX}:${scopeKey}`;

const normalizeSortMode = (value?: string): SortMode => {
  return value === 'format' ? 'format' : 'smart';
};

const getTrailingStreamPrefixLength = (text: string) => {
  const markers = [STREAM_STATUS_MARKER, STREAM_PHASE_MARKER];
  const maxCheckLength = Math.min(text.length, Math.max(...markers.map((marker) => marker.length - 1)));
  for (let length = maxCheckLength; length > 0; length -= 1) {
    const suffix = text.slice(-length);
    if (markers.some((marker) => marker.startsWith(suffix))) {
      return length;
    }
  }
  return 0;
};

const getPathDisplayName = (pathItem?: DocumentPathSetting) => {
  if (!pathItem) return '未知路径';
  return pathItem.displayName || pathItem.path.split(/[\\/]/).pop() || '未知路径';
};

const getFormatGroupMeta = (doc: DocumentItem) => {
  const extension = (doc.extension || '').toLowerCase();
  if (!extension) {
    return { key: 'no-extension', title: '无扩展名文件' };
  }

  return {
    key: extension,
    title: `${extension.toUpperCase()} 文件`
  };
};

const getDocumentType = (extension: string): DocumentItem['type'] => {
  if (extension === '.docx' || extension === '.doc') return 'word';
  if (extension === '.xlsx' || extension === '.xls') return 'excel';
  if (extension === '.pptx' || extension === '.ppt') return 'ppt';
  if (extension === '.pdf') return 'pdf';
  return 'word';
};

const formatFileSize = (size?: number) => {
  if (typeof size !== 'number') return '未读取大小';
  if (size < 1024) return `${size} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = size / 1024;
  let unitIndex = 0;

  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }

  return `${value >= 10 ? value.toFixed(0) : value.toFixed(1)} ${units[unitIndex]}`;
};

const toDocumentItem = (
  file: any,
  source?: { sourcePathId?: string; sourceDisplayName?: string; sourcePath?: string },
  relativePathOverride?: string
): DocumentItem => {
  const sourcePathId = source?.sourcePathId ?? file.sourcePathId;
  const sourceDisplayName = source?.sourceDisplayName ?? file.sourceDisplayName ?? '';
  const sourcePath = source?.sourcePath ?? file.sourcePath;
  const relativePath = normalizeRelativePath(relativePathOverride ?? file.relativePath ?? file.name);
  const extension = file.isDirectory ? '' : (file.name.match(/\.[^.]+$/)?.[0].toLowerCase() ?? '');
  const sourceFolderName = sourceDisplayName || (sourcePath ? sourcePath.split(/[\\/]/).pop() : undefined);

  return {
    id: file.path,
    title: file.isDirectory ? file.name : file.name.replace(/\.[^/.]+$/, ''),
    type: getDocumentType(extension),
    date: file.modifiedTime ? new Date(file.modifiedTime).toLocaleString('zh-CN') : '',
    content: '',
    extension,
    isDirectory: file.isDirectory,
    relativePath,
    folder: sourceFolderName,
    sourcePathId,
    sourceDisplayName,
    sourcePath,
    size: file.size,
    childCount: file.childCount,
    hasDetails: Boolean(file.hasDetails)
  };
};

export default function DocumentGenerator({ 
  API_BASE, 
  onStatusUpdate,
  collapsed = false,
  documentPaths = [],
  onDocumentPathsChange,
  vllmUrl = '',
  model = '',
  reasoningDepth = 'medium',
  temperature = 0.7,
  topP = 0.95,
  maxTokens = 4096,
  searchEngine = 'auto'
}: DocumentGeneratorProps) {
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [thinkingProcess, setThinkingProcess] = useState(""); // 新增：存储AI的思考过程
  const [parsedData, setParsedData] = useState<any>(null);
  const abortControllerRef = useRef<AbortController | null>(null); // 新增：用于取消请求
  const [loading, setLoading] = useState(false);
  const [docType, setDocType] = useState<'word' | 'ppt' | 'pdf' | 'excel'>('word');
  
  // PPT三阶段流程控制
  const [pptStage, setPptStage] = useState<'idle' | 'planning' | 'confirming' | 'generating' | 'completed'>('idle');
  const [pptPlan, setPptPlan] = useState<string>(""); // 存储AI生成的原始计划
  const [editedPlan, setEditedPlan] = useState<string>(""); // 存储用户编辑后的计划
  const [basePptPlanManifest, setBasePptPlanManifest] = useState<any>(null); // AI 初始生成的结构化计划
  const [pptPlanManifest, setPptPlanManifest] = useState<any>(null); // 最小结构化计划结果（total_slides + slides）
  const [generatedSlides, setGeneratedSlides] = useState<any[]>([]); // 存储已生成的幻灯片
  const [expectedSlideCount, setExpectedSlideCount] = useState<number>(0); // PPT 预期页数（来自 Phase 2，用于导出时校验）
  const [pptSlideSnapshotMap, setPptSlideSnapshotMap] = useState<Record<string, string>>({});
  const [pptSlideSnapshotPending, setPptSlideSnapshotPending] = useState<Record<string, boolean>>({});

  // 文件上传相关状态
  const [uploadedFiles, setUploadedFiles] = useState<UploadedSourceFile[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isFileDragging, setIsFileDragging] = useState(false);
  
  // AI提示词输入
  const [prompt, setPrompt] = useState("");

  const getFileExtension = useCallback((fileName: string) => {
    const match = fileName.toLowerCase().match(/\.[^.]+$/);
    return match ? match[0] : '';
  }, []);

  const isExcludedUploadFile = useCallback((file: File) => {
    const extension = getFileExtension(file.name);
    return file.type.startsWith('audio/') || file.type.startsWith('video/') || EXCLUDED_UPLOAD_EXTENSIONS.has(extension);
  }, [getFileExtension]);

  const isSupportedUploadFile = useCallback((file: File) => {
    const extension = getFileExtension(file.name);
    if (isExcludedUploadFile(file)) {
      return false;
    }
    if (file.type.startsWith('image/') || file.type.startsWith('text/')) {
      return true;
    }
    return SUPPORTED_UPLOAD_EXTENSIONS.has(extension);
  }, [getFileExtension, isExcludedUploadFile]);

  const getUploadedFileRelativePath = useCallback((file: UploadedSourceFile) => {
    return normalizeRelativePath(file.__relativePath || file.webkitRelativePath || '');
  }, []);

  const markUploadedFileRelativePath = useCallback((file: File, relativePath?: string) => {
    const nextFile = file as UploadedSourceFile;
    const normalizedPath = normalizeRelativePath(relativePath || file.webkitRelativePath || '');
    if (normalizedPath) {
      try {
        Object.defineProperty(nextFile, '__relativePath', {
          value: normalizedPath,
          configurable: true,
          writable: true,
        });
      } catch {
        nextFile.__relativePath = normalizedPath;
      }
    }
    return nextFile;
  }, []);

  const buildUploadedFileKey = useCallback((file: UploadedSourceFile) => {
    const relativePath = getUploadedFileRelativePath(file) || normalizeRelativePath(file.name);
    return `${relativePath}__${file.size}__${file.lastModified}`;
  }, [getUploadedFileRelativePath]);

  const appendUploadedFilesToFormData = useCallback((formData: FormData) => {
    uploadedFiles.forEach((file) => {
      formData.append('files', file);
    });
  }, [uploadedFiles]);

  const addUploadedFiles = useCallback((incomingFiles: UploadedSourceFile[]) => {
    if (incomingFiles.length === 0) {
      return;
    }

    const rejectedMedia = incomingFiles.filter((file) => isExcludedUploadFile(file));
    const unsupportedFiles = incomingFiles.filter((file) => !isExcludedUploadFile(file) && !isSupportedUploadFile(file));
    const acceptedFiles = incomingFiles.filter((file) => isSupportedUploadFile(file));

    if (rejectedMedia.length > 0) {
      window.alert(`以下音频/视频文件已被忽略：\n${rejectedMedia.map((file) => file.name).join('\n')}`);
    }

    if (unsupportedFiles.length > 0) {
      window.alert(`以下文件格式暂不支持识别：\n${unsupportedFiles.map((file) => file.name).join('\n')}`);
    }

    if (acceptedFiles.length === 0) {
      return;
    }

    setUploadedFiles((prev) => {
      const existingKeys = new Set(prev.map((file) => buildUploadedFileKey(file)));
      const deduped = acceptedFiles.filter((file) => {
        const key = buildUploadedFileKey(file as UploadedSourceFile);
        if (existingKeys.has(key)) {
          return false;
        }
        existingKeys.add(key);
        return true;
      });
      return deduped.length > 0 ? [...prev, ...deduped] : prev;
    });
  }, [buildUploadedFileKey, isExcludedUploadFile, isSupportedUploadFile]);

  const handleSelectedUploads = useCallback((fileList: FileList | File[]) => {
    const normalizedFiles = Array.from(fileList || []).map((file) => markUploadedFileRelativePath(file));
    addUploadedFiles(normalizedFiles);
  }, [addUploadedFiles, markUploadedFileRelativePath]);

  const decodeBase64ToFile = useCallback((payload: {
    name: string;
    relativePath?: string;
    lastModified?: number;
    dataBase64: string;
  }) => {
    const binary = window.atob(payload.dataBase64 || '');
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    const file = new File([bytes], payload.name, {
      lastModified: payload.lastModified || Date.now(),
    });
    return markUploadedFileRelativePath(file, payload.relativePath);
  }, [markUploadedFileRelativePath]);

  const handleUploadClick = useCallback(async () => {
    if (window.electronAPI?.pickUploadSources) {
      try {
        const selectedSources = await window.electronAPI.pickUploadSources();
        if (selectedSources?.length) {
          addUploadedFiles(selectedSources.map((item) => decodeBase64ToFile(item)));
        }
      } catch (error) {
        console.error('选择上传素材失败:', error);
      }
      return;
    }

    fileInputRef.current?.click();
  }, [addUploadedFiles, decodeBase64ToFile]);

  const collectFilesFromEntry = useCallback(async (entry: any, parentPath = ''): Promise<UploadedSourceFile[]> => {
    if (!entry) {
      return [];
    }

    if (entry.isFile) {
      const file = await new Promise<File>((resolve, reject) => {
        entry.file(resolve, reject);
      });
      const relativePath = [parentPath, file.name].filter(Boolean).join('/');
      return [markUploadedFileRelativePath(file, relativePath)];
    }

    if (!entry.isDirectory) {
      return [];
    }

    const reader = entry.createReader();
    const childEntries: any[] = [];

    while (true) {
      const batch = await new Promise<any[]>((resolve, reject) => {
        reader.readEntries(resolve, reject);
      });
      if (!batch.length) {
        break;
      }
      childEntries.push(...batch);
    }

    const currentPath = [parentPath, entry.name].filter(Boolean).join('/');
    const nestedFiles = await Promise.all(
      childEntries.map((childEntry) => collectFilesFromEntry(childEntry, currentPath))
    );
    return nestedFiles.flat();
  }, [markUploadedFileRelativePath]);

  const collectDroppedFiles = useCallback(async (dataTransfer: DataTransfer) => {
    const items = Array.from(dataTransfer.items || []);
    const entryCandidates = items
      .map((item) => (item as any).webkitGetAsEntry?.())
      .filter(Boolean);

    if (entryCandidates.length > 0) {
      const collected = await Promise.all(entryCandidates.map((entry) => collectFilesFromEntry(entry)));
      const flattened = collected.flat();
      if (flattened.length > 0) {
        return flattened;
      }
    }

    return Array.from(dataTransfer.files || []).map((file) => markUploadedFileRelativePath(file));
  }, [collectFilesFromEntry, markUploadedFileRelativePath]);

  const isAbortError = (error: unknown) => {
    return error instanceof Error && error.name === 'AbortError';
  };

  const buildPptPlanManifestFromText = useCallback((planText: string) => {
    const text = planText.trim();
    if (!text) return null;

    const normalizeValue = (value: string) => {
      const normalized = (value || '').trim();
      if (!normalized || normalized === '[无]' || normalized === '无') return '';
      return normalized;
    };

    const extractSingleField = (body: string, label: string) => {
      const pattern = new RegExp(`^\\s*-\\s*\\*\\*${label}\\*\\*[^:：\\n]*[:：]\\s*(.+)$`, 'm');
      const match = body.match(pattern);
      return normalizeValue(match?.[1] || '');
    };

    const extractBullets = (body: string) => {
      const blockMatch = body.match(/^\s*-\s*\*\*要点列表\*\*[^:：\n]*[:：]\s*([\s\S]*?)(?=^\s*-\s*\*\*[^*]+\*\*|\Z)/m);
      const block = blockMatch?.[1] || '';
      const bullets: string[] = [];
      for (const line of block.split('\n')) {
        const itemMatch = line.match(/^\s*(?:\d+[.)]|[-*])\s+(.+?)\s*$/);
        if (!itemMatch) continue;
        const item = normalizeValue(itemMatch[1] || '');
        if (item) bullets.push(item);
      }
      return bullets;
    };

    const slidesByPage = new Map<number, {
      page: number;
      title: string;
      layout_type: string;
      core_info: string;
      title_text: string;
      subtitle_text: string;
      bullets: string[];
      notes: string;
      visual_elements: string;
    }>();
    const sectionPattern = /^\s*###\s*第\s*(\d+)\s*页\s*[:：]\s*(.+?)\s*$([\s\S]*?)(?=^\s*###\s*第\s*\d+\s*页|\Z)/gm;

    for (const match of text.matchAll(sectionPattern)) {
      const page = Number(match[1]);
      const sectionTitle = normalizeValue(match[2] || '');
      const body = match[3] || '';
      if (!Number.isFinite(page)) continue;

      const layoutType = extractSingleField(body, '布局类型');
      const coreInfo = extractSingleField(body, '核心信息');
      const titleText = extractSingleField(body, '标题文字');
      const subtitleText = extractSingleField(body, '副标题/正文');
      const notes = extractSingleField(body, '补充说明');
      const visualElements = extractSingleField(body, '视觉元素');
      const bullets = extractBullets(body);

      slidesByPage.set(page, {
        page,
        title: titleText || sectionTitle,
        layout_type: layoutType,
        core_info: coreInfo,
        title_text: titleText,
        subtitle_text: subtitleText,
        bullets,
        notes,
        visual_elements: visualElements
      });
    }

    for (const rawLine of text.split('\n')) {
      const line = rawLine.trim();
      if (!line.startsWith('|')) continue;
      const columns = line.split('|').slice(1, -1).map(col => col.trim());
      if (columns.length < 4) continue;
      const page = Number(columns[0]);
      const layoutType = normalizeValue(columns[1] || '');
      const title = normalizeValue(columns[2] || '');
      const coreInfo = normalizeValue(columns[3] || '');
      if (!Number.isFinite(page) || layoutType === '类型' || title === '主题') continue;

      const existing = slidesByPage.get(page) || {
        page,
        title: '',
        layout_type: '',
        core_info: '',
        title_text: '',
        subtitle_text: '',
        bullets: [],
        notes: '',
        visual_elements: ''
      };
      if (!existing.layout_type) existing.layout_type = layoutType;
      if (!existing.title) existing.title = title;
      if (!existing.core_info) existing.core_info = coreInfo;
      slidesByPage.set(page, existing);
    }

    const declaredTotalMatch = text.match(/总计\s*[:：]\s*(\d+)\s*页/);
    const declaredTotal = declaredTotalMatch ? Number(declaredTotalMatch[1]) : 0;

    const pageMatches = Array.from(text.matchAll(/第\s*(\d+)\s*页/g));
    const pageNumbers = pageMatches.map(match => Number(match[1])).filter(num => Number.isFinite(num));
    const maxPage = pageNumbers.length > 0 ? Math.max(...pageNumbers) : 0;

    const tablePageNumbers = text
      .split('\n')
      .map(line => line.match(/^\|\s*(\d+)\s*\|/))
      .map(match => match ? Number(match[1]) : NaN)
      .filter(num => Number.isFinite(num));
    const maxTablePage = tablePageNumbers.length > 0 ? Math.max(...tablePageNumbers) : 0;
    const slideTitles = Array.from(text.matchAll(/(?:slide|page)\s*(\d+)/gi));
    const slideTitleNumbers = slideTitles.map(match => Number(match[1])).filter(num => Number.isFinite(num));
    const maxSlideTitleNumber = slideTitleNumbers.length > 0 ? Math.max(...slideTitleNumbers) : 0;

    const inferredTotal = Math.max(
      declaredTotal,
      maxPage,
      maxTablePage,
      maxSlideTitleNumber,
      slidesByPage.size > 0 ? Math.max(...Array.from(slidesByPage.keys())) : 0
    );

    if (inferredTotal <= 0) return null;

    return {
      total_slides: inferredTotal,
      slides: Array.from({ length: inferredTotal }, (_, index) => {
        const page = index + 1;
        const slide = slidesByPage.get(page);
        return {
          page,
          title: slide?.title || '',
          layout_type: slide?.layout_type || '',
          core_info: slide?.core_info || '',
          title_text: slide?.title_text || '',
          subtitle_text: slide?.subtitle_text || '',
          bullets: Array.isArray(slide?.bullets) ? slide.bullets : [],
          notes: slide?.notes || '',
          visual_elements: slide?.visual_elements || ''
        };
      })
    };
  }, []);

  const resolvePptPlanManifest = useCallback((data: any, planText: string) => {
    if (docType !== 'ppt') return undefined;

    const dataManifest = data?.plan_manifest;
    if (dataManifest && typeof dataManifest === 'object') {
      return dataManifest;
    }

    if (pptPlanManifest && typeof pptPlanManifest === 'object') {
      return pptPlanManifest;
    }

    const textManifest = buildPptPlanManifestFromText(planText);
    if (textManifest) {
      return textManifest;
    }

    return undefined;
  }, [buildPptPlanManifestFromText, docType, pptPlanManifest]);

  const currentPptPlanManifest = useMemo(() => {
    if (docType !== 'ppt') return undefined;
    return resolvePptPlanManifest(parsedData, editedPlan || pptPlan || '');
  }, [docType, editedPlan, parsedData, pptPlan, resolvePptPlanManifest]);

  const currentPptTotalSlides = useMemo(() => {
    if (docType !== 'ppt') return 0;
    if (currentPptPlanManifest?.total_slides) return currentPptPlanManifest.total_slides;
    if (typeof parsedData?.total_slides === 'number' && parsedData.total_slides > 0) return parsedData.total_slides;
    if (typeof expectedSlideCount === 'number' && expectedSlideCount > 0) return expectedSlideCount;
    if (Array.isArray(parsedData?.slides) && parsedData.slides.length > 0) return parsedData.slides.length;
    return 0;
  }, [currentPptPlanManifest, docType, expectedSlideCount, parsedData]);

  useEffect(() => {
    if (docType !== 'ppt') return;
    // #region debug-point D:state-commit
    fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"ppt-confirm-preview",runId:"pre-fix",hypothesisId:"D",location:"components/DocumentGenerator.tsx:631",msg:"[DEBUG] ppt render state changed",data:{pptStage,loading,hasParsedData:Boolean(parsedData),parsedKeys:parsedData&&typeof parsedData==="object"?Object.keys(parsedData).slice(0,20):[],slidesIsArray:Array.isArray(parsedData?.slides),slidesLength:Array.isArray(parsedData?.slides)?parsedData.slides.length:null,outputLength:output.length},ts:Date.now()})}).catch(()=>{});
    // #endregion
  }, [docType, loading, output.length, parsedData, pptStage]);

  const applyNormalizedPptResult = useCallback((parsed: any, rawJson: string, planText: string) => {
    const resolvedPlanManifest = resolvePptPlanManifest(parsed, planText);
    const normalizedParsed = {
      ...parsed,
      total_slides:
        (typeof parsed.total_slides === 'number' && parsed.total_slides > 0)
          ? parsed.total_slides
          : (resolvedPlanManifest?.total_slides || (Array.isArray(parsed.slides) ? parsed.slides.length : 0)),
      plan_manifest: resolvedPlanManifest
    };

    // #region debug-point D:apply-normalized
    fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"ppt-confirm-preview",runId:"pre-fix",hypothesisId:"D",location:"components/DocumentGenerator.tsx:643",msg:"[DEBUG] applyNormalizedPptResult committing normalized payload",data:{parsedKeys:Object.keys(parsed||{}).slice(0,20),slidesIsArray:Array.isArray(parsed?.slides),slidesLength:Array.isArray(parsed?.slides)?parsed.slides.length:null,normalizedSlidesIsArray:Array.isArray(normalizedParsed?.slides),normalizedSlidesLength:Array.isArray(normalizedParsed?.slides)?normalizedParsed.slides.length:null,totalSlides:normalizedParsed?.total_slides||null},ts:Date.now()})}).catch(()=>{});
    // #endregion
    setParsedData(normalizedParsed);
    setOutput(rawJson);
    setPptStage('completed');

    onStatusUpdate?.({
      statusText: `PPT结构生成完成，共${normalizedParsed.slides?.length || 0}页`,
      wordCount: 0,
      charCount: rawJson.length,
      progress: 100,
      isIndeterminate: false,
    });

    return normalizedParsed;
  }, [onStatusUpdate, resolvePptPlanManifest]);

  const buildExportRequestPayload = useCallback((data: any) => {
    const hasSlideIR = Array.isArray(data?.slide_ir) && data.slide_ir.length > 0;
    const hasLegacyPpt = Array.isArray(data?.python_code) && data.python_code.length > 0;
    const isPptPayload = docType === 'ppt' || hasSlideIR || hasLegacyPpt;

    const exportPlan = isPptPayload ? (editedPlan || pptPlan || '') : '';
    const exportPlanManifest = resolvePptPlanManifest(data, exportPlan);
    const resolvedPlannedSlides = isPptPayload
      ? (
          currentPptTotalSlides > 0
            ? currentPptTotalSlides
            : (exportPlanManifest?.total_slides || data?.total_slides || data?.slides?.length || undefined)
        )
      : undefined;

    let exportData: any = data;
    let exportMode: 'slide_ir' | 'legacy_ppt' | 'standard' = 'standard';

    if (hasSlideIR) {
      exportMode = 'slide_ir';
      exportData = exportPlanManifest && !data?.plan_manifest
        ? { ...data, plan_manifest: exportPlanManifest }
        : data;
    } else if (hasLegacyPpt) {
      exportMode = 'legacy_ppt';
      exportData = {
        title: data?.title || "PPT 演示文稿",
        python_code: data.python_code,
        plan_manifest: exportPlanManifest,
      };
    }

    return {
      exportData,
      exportPlan,
      exportPlanManifest,
      resolvedPlannedSlides,
      exportMode,
    };
  }, [currentPptTotalSlides, docType, editedPlan, pptPlan, resolvePptPlanManifest]);

  const resolveExportFormat = useCallback((data: any): 'word' | 'ppt' | 'pdf' | 'excel' => {
    if (Array.isArray(data?.slide_ir) && data.slide_ir.length > 0) return 'ppt';
    if (Array.isArray(data?.python_code) && data.python_code.length > 0) return 'ppt';
    if (docType === 'excel' || (Array.isArray(data?.columns) && Array.isArray(data?.rows))) return 'excel';
    if (docType === 'pdf') return 'pdf';
    if (docType === 'ppt') return 'ppt';
    return 'word';
  }, [docType]);

  const handleExportBusinessError = useCallback((result: any) => {
    if (result?.success !== false) return false;

    console.error('❌ 导出失败:', result.error);

    if (docType === 'ppt') {
      if (result.error_type === 'syntax_error') {
        const errorMsg = `PPT导出失败：兼容导出链路中的页面数据存在语法错误\n\n错误详情：${result.error}\n\n建议操作：\n1. 点击“重新生成”按钮\n2. 优先使用当前的结构化 PPT 生成链路\n3. 检查网络是否稳定`;
        alert(errorMsg);
        return true;
      }

      if (result.error_type === 'runtime_error') {
        const errorMsg = `PPT导出失败：兼容导出链路存在运行时错误\n\n错误详情：${result.error}\n\n可能原因：\n1. 当前结果回退到了兼容导出链路\n2. 数据中引用了未定义变量或非法API\n3. 兼容链路的页面逻辑异常\n\n建议操作：\n1. 点击“重新生成”按钮\n2. 优先使用当前的结构化 PPT 生成链路`;
        alert(errorMsg);
        return true;
      }

      if (result.error_type === 'quality_check_failed') {
        const debugDetails = typeof result.debug_details === 'string' && result.debug_details.trim()
          ? `\n\n🔎 命中线索：\n${result.debug_details}`
          : '';
        const errorMsg = `🚫 PPT导出失败：AI生成的内容包含占位符或模板文本

❌ 错误详情：${result.error}
${debugDetails}

💡 可能原因：
1. AI使用了"XXX"、"xxx"、"2024年X月"等占位符
2. AI使用了"汇报人：XXX"、"contact@"等模板文本
3. AI没有生成真实具体内容，而是复制了通用模板
4. 用户输入的需求不够具体，AI无法填充真实内容

✅ 解决方案：
1. 点击“重新生成”按钮
2. 在提示词中明确提供所有需要的具体信息，例如：
   - 联系人姓名、邮箱、电话
   - 具体的日期和时间
   - 公司名称、项目名称
   - 任何需要展示的具体数据
3. 强调要求：“必须使用我提供的真实信息，禁止使用任何占位符"
4. 如果某些信息暂时不确定，可以说明“此字段留空”而不是让AI编造

⚠️ 注意：后端有严格的质量检查，检测到以下任何模式都会拒绝导出：
- XXX、xxx、***、???
- 2024年X月、XXXX年XX月
- 汇报人：XXX、作者：XXX
- contact@、email@、@example.com
- 演示文稿总标题、页面标题
- Lorem ipsum、示例文本`;
        alert(errorMsg);
        return true;
      }

      if (result.error_type === 'plan_alignment_failed') {
        const errorMsg = `📐 PPT导出失败：生成结果与已确认方案不一致

❌ 错误详情：${result.error}

💡 可能原因：
1. AI擅自改写了某一页的标题
2. 某些页码在结构化结果里缺失或错位
3. 生成内容偏离了你确认过的设计方案

✅ 解决方案：
1. 点击“重新生成”按钮
2. 保留当前确认方案，不要再手动改动页码结构
3. 在提示词中强调“必须逐页逐标题严格对应确认方案，不得改写页面标题”`;
        alert(errorMsg);
        return true;
      }
    }

    alert(`导出失败：${result.error}\n\n${result.detail || ''}`);
    return true;
  }, [docType]);

  const buildTextExportPayload = useCallback((rawOutput: string) => {
    const text = rawOutput.trim();
    const lines = text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);

    const normalizeKey = (key: string) => key
      .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
      .replace(/[\s-]+/g, '_')
      .toLowerCase();

    const normalizeSectionItem = (section: any) => {
      if (!section || typeof section !== 'object' || Array.isArray(section)) {
        return section;
      }

      const heading = section.heading || section.title || section.name || section.question || section.question_text || '';
      const explicitContent = (
        section.content ??
        section.summary ??
        section.description ??
        section.analysis ??
        section.recommendations ??
        section.explanation ??
        section.notes
      );

      if (explicitContent !== undefined && explicitContent !== null && explicitContent !== '') {
        return {
          ...section,
          heading,
          content: explicitContent,
        };
      }

      const remaining = Object.fromEntries(
        Object.entries(section).filter(([key, value]) => (
          !['heading', 'title', 'name', 'content', 'summary', 'description', 'analysis', 'recommendations'].includes(key)
          && value !== undefined
          && value !== null
          && value !== ''
        ))
      );

      return {
        ...section,
        heading,
        content: Object.keys(remaining).length > 0 ? remaining : '（空）',
      };
    };

    const normalizeStructuredObject = (value: any): any => {
      if (Array.isArray(value)) {
        return value.map((item) => normalizeStructuredObject(item));
      }

      if (!value || typeof value !== 'object') {
        return value;
      }

      const normalizedEntries = Object.entries(value).map(([rawKey, rawValue]) => {
        const key = normalizeKey(rawKey);
        const mappedKey = (
          key === 'document_title' || key === 'report_title' || key === 'paper_title' ? 'title'
            : key === 'actionitems' ? 'action_items'
            : key === 'nextsteps' ? 'next_steps'
            : key === 'correctanswer' ? 'correct_answer'
            : key
        );
        return [mappedKey, normalizeStructuredObject(rawValue)] as const;
      });

      return Object.fromEntries(normalizedEntries);
    };

    const normalizeStructuredData = (value: any): any => {
      const normalizedValue = normalizeStructuredObject(value);

      if (Array.isArray(normalizedValue)) {
        return normalizedValue.map((item) => {
          if (item && typeof item === 'object' && !Array.isArray(item)) {
            return normalizeSectionItem(item);
          }
          return item;
        });
      }

      if (!normalizedValue || typeof normalizedValue !== 'object') {
        return normalizedValue;
      }

      const normalized = { ...normalizedValue } as Record<string, any>;
      if (Array.isArray(normalized.sections)) {
        normalized.sections = normalized.sections.map((section) => normalizeSectionItem(section));
      }

      if (!normalized.title) {
        normalized.title =
          normalized.document_title ||
          normalized.report_title ||
          normalized.paper_title ||
          normalized.heading ||
          normalized.name ||
          '';
      }

      if (!normalized.sections) {
        const candidateSections = Object.entries(normalized)
          .filter(([key, value]) => (
            !['title', 'summary', 'time', 'attendees', 'decisions', 'action_items', 'metadata', 'notes'].includes(key)
            && Array.isArray(value)
            && value.length > 0
          ))
          .map(([key, value]) => ({
            heading: getFieldLabel(key),
            content: value,
          }));

        if (candidateSections.length > 0 && docType !== 'excel') {
          normalized.sections = candidateSections;
        }
      }

      return normalized;
    };

    const tryParseStructuredOutput = () => {
      const codeBlockMatch = text.match(/```(?:json)?\s*\n?([\s\S]*?)\n?```/);
      const candidates = [
        codeBlockMatch?.[1]?.trim() || '',
        text,
      ].filter(Boolean);

      for (const candidateText of candidates) {
        const candidate = candidateText.trim();
        if (!candidate) continue;

        const tryParse = (value: string) => {
          try {
            return JSON.parse(value);
          } catch {
            // 宽松修复：转义字符串字面量内的原始控制字符 + 去除尾逗号（模型长输出常见）
            let repaired = '';
            let inString = false;
            let escapeNext = false;
            for (let i = 0; i < value.length; i += 1) {
              const ch = value[i];
              if (escapeNext) {
                repaired += ch;
                escapeNext = false;
                continue;
              }
              if (ch === '\\') {
                repaired += ch;
                escapeNext = true;
                continue;
              }
              if (ch === '"') {
                inString = !inString;
                repaired += ch;
                continue;
              }
              if (inString) {
                if (ch === '\n') { repaired += '\\n'; continue; }
                if (ch === '\r') { repaired += '\\r'; continue; }
                if (ch === '\t') { repaired += '\\t'; continue; }
                if (ch < ' ') { repaired += ' '; continue; }
              } else if (ch < ' ' && ch !== '\n' && ch !== '\r' && ch !== '\t') {
                continue;
              } else if (ch === ',') {
                // 尾逗号：下一个非空白字符是 } 或 ] 时丢弃该逗号
                let lookahead = i + 1;
                while (lookahead < value.length && ' \t\r\n'.includes(value[lookahead])) {
                  lookahead += 1;
                }
                if (lookahead < value.length && (value[lookahead] === '}' || value[lookahead] === ']')) {
                  continue;
                }
              }
              repaired += ch;
            }
            try {
              return JSON.parse(repaired);
            } catch {
              // 第三轮修复：补全缺失的闭合括号（嵌套 rows 数组漏 ] 等）
              let text = repaired;
              for (let attempt = 0; attempt < 50; attempt += 1) {
                try {
                  return JSON.parse(text);
                } catch (error) {
                  const match = /position (\d+)/.exec(String((error as Error).message || ''));
                  if (!match) return null;
                  const pos = Number(match[1]);
                  const ch = text[pos];
                  if (ch !== '}' && ch !== ']') return null;
                  // 重建 pos 处的括号栈（字符串感知）
                  const stack: string[] = [];
                  let inStr = false;
                  let esc = false;
                  for (let j = 0; j < pos; j += 1) {
                    const c = text[j];
                    if (esc) { esc = false; continue; }
                    if (c === '\\') { esc = true; continue; }
                    if (c === '"') { inStr = !inStr; continue; }
                    if (inStr) continue;
                    if (c === '{' || c === '[') stack.push(c);
                    else if ((c === '}' || c === ']') && stack.length) stack.pop();
                  }
                  const innermost = stack[stack.length - 1];
                  if (ch === '}' && innermost === '[') {
                    text = text.slice(0, pos) + ']' + text.slice(pos);
                  } else if (ch === ']' && innermost === '{') {
                    text = text.slice(0, pos) + '}' + text.slice(pos);
                  } else {
                    return null;
                  }
                }
              }
              return null;
            }
          }
        };

        const directParsed = tryParse(candidate);
        if (directParsed !== null) {
          return directParsed;
        }

        const firstBrace = candidate.indexOf('{');
        if (firstBrace !== -1) {
          let depth = 0;
          let inString = false;
          let escapeNext = false;
          let closingBrace = -1;

          for (let i = firstBrace; i < candidate.length; i += 1) {
            const ch = candidate[i];

            if (escapeNext) {
              escapeNext = false;
              continue;
            }

            if (ch === '\\') {
              escapeNext = true;
              continue;
            }

            if (ch === '"') {
              inString = !inString;
              continue;
            }

            if (!inString) {
              if (ch === '{') depth += 1;
              if (ch === '}') {
                depth -= 1;
                if (depth === 0) {
                  closingBrace = i;
                  break;
                }
              }
            }
          }

          if (closingBrace > firstBrace) {
            const objectCandidate = candidate.slice(firstBrace, closingBrace + 1);
            const parsedObject = tryParse(objectCandidate);
            if (parsedObject !== null) {
              return parsedObject;
            }
          }
        }
      }

      return null;
    };

    const firstHeading = lines.find((line) => /^#{1,6}\s+/.test(line));
    const titleFromHeading = firstHeading ? firstHeading.replace(/^#{1,6}\s+/, '').trim() : '';
    const fallbackTitle = docType === 'word'
      ? 'Word 文档'
      : docType === 'pdf'
        ? 'PDF 文档'
        : 'Excel 文档';
    const title = titleFromHeading || `${fallbackTitle} - ${new Date().toLocaleDateString()}`;

    const structuredData = tryParseStructuredOutput();
    if (structuredData !== null) {
      const normalizedStructuredData = normalizeStructuredData(structuredData);

      if (Array.isArray(normalizedStructuredData)) {
        if (docType === 'excel') {
          if (normalizedStructuredData.every((item) => item && typeof item === 'object' && !Array.isArray(item))) {
            const columnSet = new Set<string>();
            normalizedStructuredData.forEach((item) => {
              Object.keys(item || {}).forEach((key) => columnSet.add(key));
            });
            return {
              title,
              columns: Array.from(columnSet),
              rows: normalizedStructuredData,
              summary: prompt.trim() || input.trim() || undefined,
            };
          }

          return {
            title,
            rows: normalizedStructuredData.map((item, index) => ({ 序号: index + 1, 内容: typeof item === 'string' ? item : JSON.stringify(item) })),
            columns: ['序号', '内容'],
            summary: prompt.trim() || input.trim() || undefined,
          };
        }

        return {
          title,
          sections: normalizedStructuredData.map((item, index) => ({
            heading: `第 ${index + 1} 项`,
            content: typeof item === 'string' ? item : item,
          })),
          summary: prompt.trim() || undefined,
        };
      }

      if (normalizedStructuredData && typeof normalizedStructuredData === 'object') {
        const structuredTitle = (
          (normalizedStructuredData as any).title ||
          (normalizedStructuredData as any).document_title ||
          (normalizedStructuredData as any).report_title ||
          (normalizedStructuredData as any).paper_title ||
          title
        );
        return {
          title: structuredTitle,
          ...(normalizedStructuredData as Record<string, any>),
        };
      }
    }

    if (docType === 'excel') {
      return {
        title,
        content: text,
        summary: prompt.trim() || input.trim() || undefined,
      };
    }

    const sections = text
      .split(/\n(?=#{1,6}\s+)/)
      .map((block) => block.trim())
      .filter(Boolean)
      .map((block, index) => {
        const blockLines = block.split(/\r?\n/);
        const headingMatch = blockLines[0]?.match(/^#{1,6}\s+(.+)$/);
        if (headingMatch) {
          return {
            heading: headingMatch[1].trim(),
            content: blockLines.slice(1).join('\n').trim() || '（空）',
          };
        }
        return {
          heading: `第 ${index + 1} 部分`,
          content: block,
        };
      });

    return {
      title,
      sections: sections.length > 0 ? sections : [{ heading: '内容', content: text }],
      content: text,
      summary: prompt.trim() || undefined,
    };
  }, [docType, input, prompt]);

  const downloadExportedBlob = useCallback((blob: Blob, title: string, format: string, response: Response) => {
    const contentDisposition = response.headers.get('Content-Disposition');
    let filename = `${title}.${format === 'ppt' ? 'pptx' : format === 'word' ? 'docx' : format === 'excel' ? 'xlsx' : 'pdf'}`;

    if (contentDisposition) {
      const utf8FilenameMatch = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
      if (utf8FilenameMatch?.[1]) {
        try {
          filename = decodeURIComponent(utf8FilenameMatch[1]);
        } catch {
          filename = utf8FilenameMatch[1];
        }
      } else {
        const filenameMatch = contentDisposition.match(/filename=(.+)/);
        if (filenameMatch?.[1]) {
          filename = filenameMatch[1].replace(/['"]/g, '');
        }
      }
    }

    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    window.URL.revokeObjectURL(url);
    document.body.removeChild(a);
  }, []);

  const requestExportFile = useCallback(async ({
    exportData,
    format,
    exportDocType,
    exportPlan,
    exportPlanManifest,
    resolvedPlannedSlides,
    title,
  }: {
    exportData: any;
    format: string;
    exportDocType: string;
    exportPlan?: string;
    exportPlanManifest?: any;
    resolvedPlannedSlides?: number;
    title: string;
  }) => {
    const response = await fetch(`${API_BASE}/export`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        data: exportData,
        format,
        doc_type: exportDocType,
        planned_slides: resolvedPlannedSlides,
        plan: exportPlan || undefined,
        plan_manifest: exportPlanManifest
      })
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: '未知错误' }));
      throw new Error(errorData.detail || `HTTP ${response.status}`);
    }

    const contentType = response.headers.get('Content-Type');
    if (contentType && contentType.includes('application/json')) {
      const result = await response.json();
      if (handleExportBusinessError(result)) {
        return false;
      }
    }

    const blob = await response.blob();
    downloadExportedBlob(blob, title, format, response);
    return true;
  }, [API_BASE, downloadExportedBlob, handleExportBusinessError]);

  const [listWidth, setListWidth] = useState(240);
  const isDragging = useRef(false);
  const [isDraggingUI, setIsDraggingUI] = useState(false); // 用于 UI 显示的拖动状态
  const dragStartX = useRef(0);
  const dragStartWidth = useRef(0);
  const listRef = useRef<HTMLDivElement>(null);
  const listContainerRef = useRef<HTMLDivElement>(null); // 文档列表容器 ref
  
  // 右侧区域宽度控制
  const MIN_EDITOR_PANEL_PERCENT = 30;
  const MAX_PREVIEW_PANEL_PERCENT = 100 - MIN_EDITOR_PANEL_PERCENT;
  const clampRightPanelWidth = useCallback(
    (value: number) => {
      if (!Number.isFinite(value)) {
        return 50;
      }
      return Math.min(Math.max(value, MIN_EDITOR_PANEL_PERCENT), MAX_PREVIEW_PANEL_PERCENT);
    },
    [MAX_PREVIEW_PANEL_PERCENT, MIN_EDITOR_PANEL_PERCENT]
  );
  const [rightPanelWidth, setRightPanelWidth] = useState(50); // 百分比，默认50%
  const isDraggingRight = useRef(false);
  const rightDragStartX = useRef(0);
  const rightDragStartWidth = useRef(0);
  const leftPanelRef = useRef<HTMLDivElement>(null); // 左侧输入区 ref
  const rightPanelRef = useRef<HTMLDivElement>(null); // 右侧预览区 ref
  const previewBodyRef = useRef<HTMLDivElement>(null); // 右侧预览滚动容器 ref

  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  
  // 搜索状态
  const [searchKeyword, setSearchKeyword] = useState('');

  useEffect(() => {
    if (!loading || !output) {
      return;
    }
    const previewBody = previewBodyRef.current;
    if (!previewBody) {
      return;
    }
    const frameId = window.requestAnimationFrame(() => {
      previewBody.scrollTop = previewBody.scrollHeight;
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [loading, output]);
  
  // 排序和分组设置
  const [sortBy, setSortBy] = useState<SortMode>('smart');
  const [showSortSettings, setShowSortSettings] = useState(false);
  const [activePptPreviewSlide, setActivePptPreviewSlide] = useState<any | null>(null);
  const pptSlidePreviewRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const getPptSlidePreviewKey = useCallback((slide: any, idx: number) => (
    String(slide?.slide_number || idx + 1)
  ), []);

  useEffect(() => {
    if (docType !== 'ppt' || !parsedData?.slides || !Array.isArray(parsedData.slides)) {
      setPptSlideSnapshotMap({});
      setPptSlideSnapshotPending({});
      pptSlidePreviewRefs.current = {};
      return;
    }

    const snapshotKeys = parsedData.slides.map((slide: any, idx: number) => getPptSlidePreviewKey(slide, idx));
    setPptSlideSnapshotMap((prev) => {
      const nextEntries = Object.entries(prev).filter(([key]) => snapshotKeys.includes(key));
      return Object.fromEntries(nextEntries);
    });
    setPptSlideSnapshotPending((prev) => {
      const nextEntries = Object.entries(prev).filter(([key]) => snapshotKeys.includes(key));
      return Object.fromEntries(nextEntries);
    });
  }, [docType, getPptSlidePreviewKey, parsedData]);

  useEffect(() => {
    if (docType !== 'ppt' || !parsedData?.slides || !Array.isArray(parsedData.slides) || parsedData.slides.length === 0) {
      return;
    }

    let cancelled = false;

    const generateSnapshots = async () => {
      try {
        if (typeof document !== 'undefined' && 'fonts' in document) {
          await (document as Document & { fonts?: { ready?: Promise<unknown> } }).fonts?.ready;
        }
      } catch {}

      for (let idx = 0; idx < parsedData.slides.length; idx += 1) {
        if (cancelled) return;
        const slide = parsedData.slides[idx];
        const key = getPptSlidePreviewKey(slide, idx);
        if (pptSlideSnapshotMap[key]) continue;
        const targetNode = pptSlidePreviewRefs.current[key];
        if (!targetNode) continue;

        setPptSlideSnapshotPending((prev) => ({ ...prev, [key]: true }));
        try {
          const dataUrl = await toPng(targetNode, {
            cacheBust: true,
            pixelRatio: 2.4,
            backgroundColor: "#ffffff",
          });
          if (!cancelled && dataUrl) {
            setPptSlideSnapshotMap((prev) => ({ ...prev, [key]: dataUrl }));
          }
        } catch (error) {
          console.warn("生成 PPT 页面截图失败:", error);
        } finally {
          if (!cancelled) {
            setPptSlideSnapshotPending((prev) => {
              const next = { ...prev };
              delete next[key];
              return next;
            });
          }
        }
      }
    };

    const timer = window.setTimeout(() => {
      generateSnapshots();
    }, 60);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [docType, getPptSlidePreviewKey, parsedData, pptSlideSnapshotMap]);
  
  // 智能整理状态
  const [isOrganizing, setIsOrganizing] = useState(false);
  const [organizeResult, setOrganizeResult] = useState<{organized: number; total: number; categories: string[]} | null>(null);
  const [reloadTrigger, setReloadTrigger] = useState(0); // 用于触发重新加载文档列表
  const [isRefreshing, setIsRefreshing] = useState(false); // 刷新列表状态
  
  // 折叠状态（用于按类型或文件夹分组时）
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set());
  const [allCollapsed, setAllCollapsed] = useState(false); // 是否全部折叠
  
  // 当前选中的路径 ID（用于下拉菜单筛选）
  const [selectedPathId, setSelectedPathId] = useState<string>('all'); // 'all' 表示显示所有路径
  
  // 下拉菜单显示状态
  const [showPathDropdown, setShowPathDropdown] = useState(false);
  const pathDropdownAnchorRef = useRef<HTMLDivElement>(null);
  const pathDropdownMenuRef = useRef<HTMLDivElement>(null);
  const [pathDropdownPosition, setPathDropdownPosition] = useState<{ top: number; left: number; minWidth: number } | null>(null);
  
  // 拖拽移动文件状态
  const [draggedFile, setDraggedFile] = useState<DocumentItem | null>(null); // 正在拖拽的文件
  const [dragOverFolder, setDragOverFolder] = useState<string | null>(null); // 拖拽悬停的文件夹 ID
  
  // 文件夹展开状态（用于懒加载）
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(new Set()); // 已展开的文件夹路径
  const pptDraftScopeKey = useMemo(() => {
    if (selectedPathId !== 'all') return selectedPathId;
    return documentPaths[0]?.id || 'global';
  }, [documentPaths, selectedPathId]);
  const pptDraftStorageKey = useMemo(
    () => getPptDraftStorageKey(pptDraftScopeKey),
    [pptDraftScopeKey]
  );
  const getSmartRootFolderIds = useCallback((items: DocumentItem[], pathId: string) => {
    const scopedItems = pathId === 'all'
      ? items
      : items.filter(doc => doc.sourcePathId === pathId);

    return scopedItems
      .filter(doc => doc.isDirectory)
      .filter(doc => !normalizeRelativePath(doc.relativePath).includes('/'))
      .map(doc => doc.id);
  }, []);
  const getFilteredDocumentsForState = useCallback((items: DocumentItem[]) => {
    let filteredDocs = items;

    if (selectedPathId !== 'all') {
      filteredDocs = filteredDocs.filter(doc => {
        const selectedPath = documentPaths.find(p => p.id === selectedPathId);
        if (!selectedPath) return false;

        if (doc.sourcePathId) {
          return doc.sourcePathId === selectedPathId;
        }

        const pathBasename = selectedPath.path.split(/[\\/]/).pop() || '';
        return doc.folder === selectedPath.displayName || doc.folder === pathBasename;
      });
    }

    if (searchKeyword.trim()) {
      const searchTokens = splitSearchTokens(searchKeyword);
      filteredDocs = filteredDocs.filter(doc => searchTokens.every(token => matchesSearchToken([
        doc.title,
        doc.relativePath,
        doc.folder,
        doc.extension,
        doc.sourceDisplayName,
        doc.sourcePath
      ], token)));
    }

    return filteredDocs;
  }, [documentPaths, searchKeyword, selectedPathId]);
  const getVisibleSmartGroupKeys = useCallback((items: DocumentItem[]) => {
    const keys = new Set<string>();
    getFilteredDocumentsForState(items).forEach(doc => {
      keys.add(`smart:${doc.sourcePathId || 'unassigned'}`);
    });
    return Array.from(keys);
  }, [getFilteredDocumentsForState]);
  const updateExpandedFolders = useCallback((updater: (prev: Set<string>) => Set<string>) => {
    setExpandedFolders(prev => updater(prev));
  }, []);
  
  useEffect(() => {
    if (selectedPathId !== 'all' && !documentPaths.some(pathItem => pathItem.id === selectedPathId)) {
      setSelectedPathId('all');
    }
  }, [documentPaths, selectedPathId]);

  const updatePathDropdownPosition = useCallback(() => {
    const anchor = pathDropdownAnchorRef.current;
    if (!anchor) return;
    const rect = anchor.getBoundingClientRect();
    const estimatedWidth = Math.max(220, rect.width);
    const centeredLeft = rect.left + rect.width / 2 - estimatedWidth / 2;
    const left = Math.min(Math.max(12, centeredLeft), Math.max(12, window.innerWidth - estimatedWidth - 12));
    const top = rect.bottom + 4;
    setPathDropdownPosition({ top, left, minWidth: Math.ceil(rect.width) });
  }, []);

  useEffect(() => {
    if (!showPathDropdown) return;
    updatePathDropdownPosition();
    window.addEventListener('resize', updatePathDropdownPosition);
    window.addEventListener('scroll', updatePathDropdownPosition, true);
    return () => {
      window.removeEventListener('resize', updatePathDropdownPosition);
      window.removeEventListener('scroll', updatePathDropdownPosition, true);
    };
  }, [showPathDropdown, updatePathDropdownPosition]);

  useEffect(() => {
    if (!showPathDropdown) return;

    const handlePointerDown = (event: PointerEvent) => {
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (pathDropdownMenuRef.current?.contains(target)) return;
      if (pathDropdownAnchorRef.current?.contains(target)) return;
      setShowPathDropdown(false);
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setShowPathDropdown(false);
      }
    };

    document.addEventListener('pointerdown', handlePointerDown, true);
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown, true);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [showPathDropdown]);

  // 用于防抖保存的 ref
  const saveTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const pendingSaveRef = useRef<any>(null); // 待保存的数据
  
  // 标记是否正在恢复状态（避免触发不必要的重置）
  const isRestoringState = useRef(false);

  // PPT计划自动保存：当editedPlan变化时保存到localStorage
  useEffect(() => {
    if (docType === 'ppt' && editedPlan.trim()) {
      // 防抖保存：500ms后保存
      const timeoutId = setTimeout(() => {
        localStorage.removeItem(PPT_DRAFT_LEGACY_KEY);
        localStorage.setItem(pptDraftStorageKey, editedPlan);
      }, 500);
      
      return () => clearTimeout(timeoutId);
    }
  }, [docType, editedPlan, pptDraftStorageKey]);

  // PPT计划自动恢复：组件加载时从localStorage恢复
  useEffect(() => {
    if (docType !== 'ppt' || pptStage !== 'confirming') return;
    if (editedPlan.trim() || pptPlan.trim()) return;

    const savedPlan = localStorage.getItem(pptDraftStorageKey) || localStorage.getItem(PPT_DRAFT_LEGACY_KEY);
    if (savedPlan) {
      setEditedPlan(savedPlan);
    }
  }, [docType, pptStage, editedPlan, pptDraftStorageKey, pptPlan]);

  useEffect(() => {
    if (docType !== 'ppt' || pptStage !== 'confirming') return;
    const activePlanText = editedPlan || pptPlan || '';
    const originalPlanText = pptPlan.trim();
    const isUserEditedPlan = Boolean(editedPlan.trim()) && editedPlan.trim() !== originalPlanText;
    if (!isUserEditedPlan && pptPlanManifest) return;

    const manifest = buildPptPlanManifestFromText(activePlanText);
    if (!manifest) return;
    setPptPlanManifest(manifest);
    if (manifest.total_slides > 0) {
      setExpectedSlideCount(manifest.total_slides);
    }
  }, [buildPptPlanManifestFromText, docType, pptPlan, pptStage, editedPlan]);

  const manifestChangeSummary = useMemo(() => {
    if (docType !== 'ppt' || pptStage !== 'confirming' || !basePptPlanManifest || !currentPptPlanManifest) {
      return null;
    }

    const changes: string[] = [];
    const baseTotal = basePptPlanManifest.total_slides || 0;
    const currentTotal = currentPptPlanManifest.total_slides || 0;
    if (baseTotal !== currentTotal) {
      changes.push(`页数从 ${baseTotal} 页变为 ${currentTotal} 页`);
    }

    const baseSlides = new Map<number, any>(
      Array.isArray(basePptPlanManifest.slides)
        ? basePptPlanManifest.slides.map((slide: any) => [slide.page, slide])
        : []
    );
    const currentSlides = Array.isArray(currentPptPlanManifest.slides) ? currentPptPlanManifest.slides : [];

    const changedTitles: string[] = [];
    const changedLayouts: string[] = [];
    for (const slide of currentSlides) {
      const page = slide?.page;
      if (!Number.isFinite(page)) continue;
      const baseSlide = baseSlides.get(page);
      if (!baseSlide) {
        changedTitles.push(`第${page}页已新增`);
        continue;
      }
      const baseTitle = (baseSlide.title || '').trim();
      const currentTitle = (slide.title || '').trim();
      const baseLayout = (baseSlide.layout_type || '').trim();
      const currentLayout = (slide.layout_type || '').trim();
      if (baseTitle !== currentTitle) {
        changedTitles.push(`第${page}页标题已修改`);
      }
      if (baseLayout !== currentLayout) {
        changedLayouts.push(`第${page}页布局已修改`);
      }
    }

    return {
      changed: changes.length > 0 || changedTitles.length > 0 || changedLayouts.length > 0,
      changes,
      changedTitles: changedTitles.slice(0, 6),
      changedLayouts: changedLayouts.slice(0, 6),
    };
  }, [basePptPlanManifest, currentPptPlanManifest, docType, pptStage]);

  // 辅助函数：将 JSON 字段名转换为中文标签
  const getFieldLabel = (key: string): string => {
    const normalizedKey = key
      .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
      .replace(/[\s-]+/g, '_')
      .toLowerCase();

    const labelMap: Record<string, string> = {
      title: '标题',
      document_title: '标题',
      report_title: '标题',
      paper_title: '标题',
      time: '时间',
      attendees: '参会人',
      sections: '章节内容',
      section: '章节内容',
      decisions: '决议事项',
      action_items: '行动项',
      actionitems: '行动项',
      summary: '概述',
      achievements: '关键成果',
      issues: '存在问题',
      next_steps: '下一步计划',
      nextsteps: '下一步计划',
      goals: '目标',
      schedule: '时间安排',
      resources: '资源',
      analysis: '分析',
      recommendations: '建议',
      conclusion: '结论',
      items: '项目列表',
      verses: '诗句',
      heading: '小节标题',
      content: '内容',
      id: '编号',
      type: '类型',
      category: '分类',
      question: '题目',
      question_text: '题目',
      questions: '题目',
      options: '选项',
      option: '选项',
      answer: '答案',
      answers: '答案',
      correct_answer: '正确答案',
      correctanswer: '正确答案',
      explanation: '解析',
      notes: '备注',
      note: '备注',
      score: '分值',
    };
    
    return labelMap[normalizedKey] || labelMap[key] || key;
  };

  const renderStructuredPreviewValue = (value: any, level = 0): ReactNode => {
    if (value === null || value === undefined || value === '') {
      return null;
    }

    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      return (
        <span className="text-sm ui-text-muted whitespace-pre-wrap leading-relaxed">
          {String(value)}
        </span>
      );
    }

    if (Array.isArray(value)) {
      return (
        <div className="space-y-2">
          {value.map((item, idx) => {
            if (item && typeof item === 'object' && !Array.isArray(item) && item.heading) {
              return (
                <div key={`${level}-section-${idx}`} className="border-l-2 border-[color:color-mix(in_srgb,var(--accent)_28%,transparent)] pl-4 space-y-2">
                  <h4 className="text-md font-medium ui-text">{item.heading}</h4>
                  {renderStructuredPreviewValue(item.content, level + 1)}
                </div>
              );
            }

            return (
              <div key={`${level}-item-${idx}`} className="flex items-start gap-2">
                <span className="ui-accent-text mt-1">•</span>
                <div className="min-w-0 flex-1">
                  {renderStructuredPreviewValue(item, level + 1)}
                </div>
              </div>
            );
          })}
        </div>
      );
    }

    if (typeof value === 'object') {
      return (
        <div className="ui-surface-soft rounded-lg border p-4 space-y-2">
          {Object.entries(value).map(([subKey, subValue]) => {
            if (subValue === null || subValue === undefined || subValue === '') return null;
            return (
              <div key={`${level}-${subKey}`} className="space-y-1">
                <div className="text-xs font-medium ui-text-dim tracking-wider">
                  {getFieldLabel(subKey)}
                </div>
                <div className="ml-2">
                  {renderStructuredPreviewValue(subValue, level + 1)}
                </div>
              </div>
            );
          })}
        </div>
      );
    }

    return <span className="text-sm ui-text-muted">{String(value)}</span>;
  };

  // 监听文档路径变化，加载文件列表
  useEffect(() => {
    const loadDocuments = async () => {
      if (!documentPaths || documentPaths.length === 0) {
        // 如果没有设置路径，使用默认假数据
        setDocuments([
          {
            id: '1',
            title: '2024 Q4 产品评审会议',
            type: 'word',
            date: '2024-12-20 14:30',
            content: '讨论了下一季度的产品路线图...'
          },
          {
            id: '2',
            title: '月度工作报告 - 12月',
            type: 'pdf',
            date: '2024-12-31 18:00',
            content: '本月完成的主要工作包括...'
          },
          {
            id: '3',
            title: '技术架构升级会议纪要',
            type: 'ppt',
            date: '2024-12-18 10:00',
            content: '关于微服务架构改造的讨论...'
          }
        ]);
        return;
      }

      try {
        const allFiles: any[] = [];
        
        // 遍历所有路径，读取文件
        for (const docPath of documentPaths) {
          try {
            const files = await window.electronAPI?.readDirectory(docPath.path, { includeDetails: false });
            
            if (files && files.length > 0) {
              // 为每个文件添加来源信息
              const filesWithSource = files.map(file => ({
                ...file,
                sourcePathId: docPath.id,
                sourceDisplayName: docPath.displayName || '',
                sourcePath: docPath.path
              }));
              allFiles.push(...filesWithSource);
            }
          } catch (error) {
            console.error(`[ERROR] 读取路径 ${docPath.path} 失败:`, error);
          }
        }

        if (allFiles.length > 0) {
          const docItems: DocumentItem[] = allFiles.map((file: any) => toDocumentItem(file));
          setDocuments(docItems);
        } else {
          setDocuments([]);
          setExpandedFolders(new Set());
        }
      } catch (error) {
        console.error('加载文档列表失败:', error);
        setDocuments([]);
        setExpandedFolders(new Set());
      }
    };

    loadDocuments();
  }, [documentPaths, getSmartRootFolderIds, reloadTrigger, selectedPathId, sortBy]); // 添加 reloadTrigger 依赖
  
  // 恢复保存的应用状态（优先从磁盘，localStorage 作为辅助）
  useEffect(() => {
    const restoreAppState = async () => {
      try {
        isRestoringState.current = true; // 标记开始恢复状态
        
        // 1. 先从磁盘加载（持久化数据最可靠）
        const savedState = await window.electronAPI?.loadAppState(DOCUMENT_LIST_STATE_NAMESPACE);
        if (savedState && Object.keys(savedState).length > 0) {
          // 恢复各个状态（使用 !== undefined 检查，允许空字符串等假值）
          if (savedState.selectedPathId !== undefined) {
            setSelectedPathId(savedState.selectedPathId);
          }
          if (savedState.sortBy !== undefined) {
            setSortBy(normalizeSortMode(savedState.sortBy));
          }
          if (savedState.searchKeyword !== undefined) {
            setSearchKeyword(savedState.searchKeyword);
          }
          if (savedState.collapsedGroups !== undefined) {
            setCollapsedGroups(new Set(savedState.collapsedGroups));
          }
          if (savedState.allCollapsed !== undefined) {
            setAllCollapsed(savedState.allCollapsed);
          }
          if (savedState.listWidth !== undefined) {
            setListWidth(savedState.listWidth);
          }
          if (savedState.rightPanelWidth !== undefined) {
            setRightPanelWidth(clampRightPanelWidth(savedState.rightPanelWidth));
          }

          // 同时写入 localStorage 作为缓存
          localStorage.setItem(DOC_LIST_CACHE_KEY, JSON.stringify(savedState));
          return;
        }
        
        // 2. 如果磁盘没有数据，尝试从 localStorage 读取
        const parsed = parseCachedJson<any>(localStorage.getItem(DOC_LIST_CACHE_KEY));
        if (parsed) {
          
          // 恢复各个状态
          if (parsed.selectedPathId !== undefined) setSelectedPathId(parsed.selectedPathId);
          if (parsed.sortBy !== undefined) setSortBy(normalizeSortMode(parsed.sortBy));
          if (parsed.searchKeyword !== undefined) setSearchKeyword(parsed.searchKeyword);
          if (parsed.collapsedGroups !== undefined) setCollapsedGroups(new Set(parsed.collapsedGroups));
          if (parsed.allCollapsed !== undefined) setAllCollapsed(parsed.allCollapsed);
          if (parsed.listWidth !== undefined) setListWidth(parsed.listWidth);
          if (parsed.rightPanelWidth !== undefined) setRightPanelWidth(clampRightPanelWidth(parsed.rightPanelWidth));
          
          return;
        }
      } catch (error) {
        console.error('[Restore:DocList] ❌ 恢复状态失败:', error);
      } finally {
        // 延迟重置标记，确保所有状态更新完成
        setTimeout(() => {
          isRestoringState.current = false;
        }, 100);
      }
    };
    
    restoreAppState();
  }, []);
  


  const handleNewDocument = () => {
    const newDoc: DocumentItem = {
      id: Date.now().toString(),
      title: `新${docType.toUpperCase()}文档 - ${new Date().toLocaleDateString()}`,
      type: docType,
      date: new Date().toLocaleString('zh-CN'),
      content: ''
    };
    setDocuments([newDoc, ...documents]);
  };

  const handleDeleteDocument = (id: string) => {
    setDocuments(documents.filter(d => d.id !== id));
  };

  const handleSelectDocument = (doc: DocumentItem) => {
    setInput(doc.content);
    setDocType(doc.type);
  };

  // 双击打开文件或展开文件夹
  const handleOpenFile = async (doc: DocumentItem) => {
    if (!doc.id || doc.id.startsWith('new-')) {
      return;
    }
    
    // 如果是文件夹，展开/折叠该文件夹
    if (doc.isDirectory) {
      toggleFolderExpand(doc);
      return;
    }
    
    try {
      const success = await window.electronAPI?.openFile(doc.id);
      if (!success) {
        console.error('打开文件失败');
      }
    } catch (error) {
      console.error('打开文件错误:', error);
    }
  };
  
  // 切换文件夹展开状态（懒加载）
  const toggleFolderExpand = async (folder: DocumentItem) => {
    const folderPath = folder.id;
    const isExpanded = expandedFolders.has(folderPath);
    
    if (isExpanded) {
      // 折叠：从集合中移除
      updateExpandedFolders(prev => {
        const newSet = new Set(prev);
        newSet.delete(folderPath);
        return newSet;
      });
    } else {
      const folderRelativePath = normalizeRelativePath(folder.relativePath);
      const hasLoadedChildren = documents.some(doc => {
        if (doc.id === folder.id || doc.sourcePathId !== folder.sourcePathId) return false;
        const relativePath = normalizeRelativePath(doc.relativePath);
        if (!folderRelativePath) return relativePath.includes('/');
        return relativePath.startsWith(`${folderRelativePath}/`);
      });

      if (hasLoadedChildren) {
        updateExpandedFolders(prev => new Set([...prev, folderPath]));
        return;
      }

      // 展开：读取文件夹内容并添加到列表
      try {
        const files = await window.electronAPI?.readDirectory(folderPath, { includeDetails: true });
        
        if (files && files.length > 0) {
          const childItems = files.map(file => {
            const relativePath = folder.relativePath ? `${folder.relativePath}/${file.name}` : file.name;
            return toDocumentItem(
              file,
              {
                sourcePathId: folder.sourcePathId,
                sourceDisplayName: folder.sourceDisplayName,
                sourcePath: folder.sourcePath
              },
              relativePath
            );
          });
          
          // 将子文件添加到列表中（在文件夹后面）
          setDocuments(prev => {
            const childIds = new Set(childItems.map(item => item.id));
            const newDocs = prev.filter(item => !childIds.has(item.id));
            const folderIndex = newDocs.findIndex(d => d.id === folderPath);
            if (folderIndex !== -1) {
              // 在文件夹后面插入子文件
              newDocs.splice(folderIndex + 1, 0, ...childItems);
            }
            return newDocs;
          });
          
          updateExpandedFolders(prev => new Set([...prev, folderPath]));
        } else {
          updateExpandedFolders(prev => new Set([...prev, folderPath]));
        }
      } catch (error) {
        console.error('[ERROR] 展开文件夹失败:', error);
      }
    }
  };

  // 开始内部拖拽（移动到文件夹）
  const handleInternalDragStart = (doc: DocumentItem, e: React.DragEvent) => {
    if (doc.isDirectory) {
      e.preventDefault();
      return;
    }
    
    setDraggedFile(doc);
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', doc.id);
  };

  // 开始外部文件拖拽（拖到资源管理器、桌面、聊天软件输入框等）
  const handleExternalDragStart = (doc: DocumentItem, e: React.DragEvent) => {
    if (doc.isDirectory || !doc.id) {
      e.preventDefault();
      return;
    }

    e.preventDefault();
    e.stopPropagation();
    window.electronAPI?.startDrag(doc.id);
  };

  // 拖拽进入文件夹
  const handleDragEnter = (folderId: string, e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragOverFolder(folderId);
  };

  // 拖拽离开文件夹
  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragOverFolder(null);
  };

  // 拖拽悬停在文件夹上
  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    e.dataTransfer.dropEffect = 'move';
  };

  // 放置文件到文件夹
  const handleDrop = async (targetFolder: DocumentItem, e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragOverFolder(null);
    
    if (!draggedFile || !targetFolder.isDirectory) {
      setDraggedFile(null);
      return;
    }
    
    // 验证源文件路径和目标文件夹路径
    if (!draggedFile.id || !targetFolder.id) {
      console.error('[Drop] 文件路径无效');
      setDraggedFile(null);
      return;
    }
    
    try {
      const result = await window.electronAPI?.moveFile(draggedFile.id, targetFolder.id);
      
      if (result && result.success) {
        alert(`文件 "${draggedFile.title}" 已移动到文件夹 "${targetFolder.title}"`);
        
        // 刷新文档列表
        setReloadTrigger(prev => prev + 1);
      } else {
        console.error('[Drop] 文件移动失败:', result?.error);
        alert(`移动文件失败: ${result?.error || '未知错误'}`);
      }
    } catch (error) {
      console.error('[Drop] 移动文件错误:', error);
      alert('移动文件时发生错误');
    } finally {
      setDraggedFile(null);
    }
  };

  // 智能整理文件
  const handleSmartOrganize = async () => {
    if (!documentPaths || documentPaths.length === 0) {
      alert('请先设置文档管理路径');
      return;
    }

    // 根据选中的路径确定整理目标
    let targetPath: string;
    let targetName: string;
    
    if (selectedPathId === 'all') {
      // 如果选择“所有路径”，默认整理第一个路径
      targetPath = documentPaths[0].path;
      targetName = documentPaths[0].displayName || targetPath.split(/[\\/]/).pop() || targetPath;
      
      if (documentPaths.length > 1) {
        if (!confirm(`当前选择了“所有路径”，将整理第一个路径："${targetName}"\n\n如需整理其他路径，请先在下拉菜单中选择。\n\n确认要继续吗？`)) {
          return;
        }
      }
    } else {
      // 使用选中的特定路径
      const selectedPath = documentPaths.find(p => p.id === selectedPathId);
      if (!selectedPath) {
        alert('未找到选中的路径');
        return;
      }
      targetPath = selectedPath.path;
      targetName = selectedPath.displayName || selectedPath.path.split(/[\\/]/).pop() || selectedPath.path;
      
      if (!confirm(`确认要智能整理 "${targetName}" 目录下的文件吗？\n\nAI 将分析文件名（而非文件格式），自动创建分类文件夹并移动文件。`)) {
        return;
      }
    }

    setIsOrganizing(true);
    setOrganizeResult(null);

    try {
      const response = await fetch(`${API_BASE}/organize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          directory_path: targetPath,
          vllm_url: vllmUrl || undefined,
          model: model || undefined,
          reasoning_depth: reasoningDepth,
          temperature,
          top_p: topP,
          max_tokens: maxTokens,
        })
      });

      if (!response.ok) {
        const errorText = await response.text();
        console.error('[ERROR] 后端返回错误:', errorText);
        throw new Error(`HTTP ${response.status}: ${errorText}`);
      }

      const result = await response.json();
      
      // 检查业务逻辑是否成功
      if (result.success === false) {
        console.error('[ERROR] 整理失败:', result.error);
        alert(`❌ 智能整理失败：${result.error || '未知错误'}`);
        return;
      }
      
      setOrganizeResult({
        organized: result.organized,
        total: result.total,
        categories: result.categories || []
      });
      
      // 立即触发重新加载文档列表
      setReloadTrigger(prev => prev + 1);

      const categoriesText = result.categories && result.categories.length > 0 
        ? result.categories.join('、') 
        : '无';
      alert(`✅ 整理完成！\n\n已整理 ${result.organized}/${result.total} 个文件\n创建的分类：${categoriesText}`);
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '未知错误';
      console.error('[ERROR] 智能整理异常:', error);
      alert(`❌ 智能整理失败：${errorMessage}\n\n请检查：\n1. 后端服务是否运行\n2. vLLM 是否可访问\n3. 控制台查看详细错误`);
    } finally {
      setIsOrganizing(false);
    }
  };

  // 刷新文档列表
  const handleRefreshList = async () => {
    if (!documentPaths || documentPaths.length === 0) {
      alert('请先设置文档管理路径');
      return;
    }

    setIsRefreshing(true);
    
    try {
      // 触发 useEffect 重新加载文件列表
      setReloadTrigger(prev => prev + 1);
      
      // 等待一小段时间让用户看到加载动画
      await new Promise(resolve => setTimeout(resolve, 500));
    } catch (error) {
      console.error('[ERROR] 刷新列表失败:', error);
      alert(`❌ 刷新失败：${error instanceof Error ? error.message : '未知错误'}`);
    } finally {
      setIsRefreshing(false);
    }
  };

  const loadRootDetails = async () => {
    if (!documentPaths || documentPaths.length === 0) return;

    try {
      const detailedItems: DocumentItem[] = [];

      for (const docPath of documentPaths) {
        if (selectedPathId !== 'all' && docPath.id !== selectedPathId) continue;

        const files = await window.electronAPI?.readDirectory(docPath.path, { includeDetails: true });
        if (!files) continue;

        detailedItems.push(...files.map((file: any) => toDocumentItem({
          ...file,
          sourcePathId: docPath.id,
          sourceDisplayName: docPath.displayName || '',
          sourcePath: docPath.path
        })));
      }

      if (detailedItems.length === 0) return;

      setDocuments(prev => {
        const detailedById = new Map(detailedItems.map(item => [item.id, item]));
        const existingIds = new Set(prev.map(item => item.id));
        const merged = prev.map(item => detailedById.get(item.id) || item);
        const newItems = detailedItems.filter(item => !existingIds.has(item.id));
        return [...merged, ...newItems];
      });
    } catch (error) {
      console.error('[ERROR] 读取根目录详情失败:', error);
    }
  };

  const collectFilesRecursively = useCallback(async (
    dirPath: string,
    source: { sourcePathId?: string; sourceDisplayName?: string; sourcePath?: string },
    parentRelativePath = ''
  ): Promise<DocumentItem[]> => {
    const items = await window.electronAPI?.readDirectory(dirPath, { includeDetails: true });
    if (!items || items.length === 0) return [];

    const results: DocumentItem[] = [];

    for (const item of items) {
      const relativePath = parentRelativePath ? `${parentRelativePath}/${item.name}` : item.name;

      if (item.isDirectory) {
        const nestedFiles = await collectFilesRecursively(item.path, source, relativePath);
        results.push(...nestedFiles);
      } else {
        results.push(toDocumentItem(item, source, relativePath));
      }
    }

    return results;
  }, []);

  const collectTreeEntriesRecursively = useCallback(async (
    dirPath: string,
    source: { sourcePathId?: string; sourceDisplayName?: string; sourcePath?: string },
    parentRelativePath = ''
  ): Promise<DocumentItem[]> => {
    const items = await window.electronAPI?.readDirectory(dirPath, { includeDetails: true });
    if (!items || items.length === 0) return [];

    const results: DocumentItem[] = [];

    for (const item of items) {
      const relativePath = parentRelativePath ? `${parentRelativePath}/${item.name}` : item.name;
      results.push(toDocumentItem(item, source, relativePath));

      if (item.isDirectory) {
        const nestedItems = await collectTreeEntriesRecursively(item.path, source, relativePath);
        results.push(...nestedItems);
      }
    }

    return results;
  }, []);

  const mergeDocumentItems = useCallback((current: DocumentItem[], incoming: DocumentItem[]) => {
    const incomingById = new Map(incoming.map(item => [item.id, item]));
    const existingIds = new Set(current.map(item => item.id));
    const merged = current.map(item => incomingById.get(item.id) || item);
    const newItems = incoming.filter(item => !existingIds.has(item.id));
    return [...merged, ...newItems];
  }, []);

  const loadAllSmartEntries = useCallback(async () => {
    if (!documentPaths || documentPaths.length === 0) return documents;

    const recursiveItems: DocumentItem[] = [];

    for (const docPath of documentPaths) {
      if (selectedPathId !== 'all' && docPath.id !== selectedPathId) continue;

      const items = await collectTreeEntriesRecursively(
        docPath.path,
        {
          sourcePathId: docPath.id,
          sourceDisplayName: docPath.displayName || '',
          sourcePath: docPath.path
        }
      );
      recursiveItems.push(...items);
    }

    if (recursiveItems.length === 0) {
      return documents;
    }

    let mergedDocuments = documents;
    setDocuments(prev => {
      mergedDocuments = mergeDocumentItems(prev, recursiveItems);
      return mergedDocuments;
    });
    return mergedDocuments;
  }, [collectTreeEntriesRecursively, documentPaths, documents, mergeDocumentItems, selectedPathId]);

  useEffect(() => {
    if (sortBy !== 'format' || !documentPaths || documentPaths.length === 0) return;

    let cancelled = false;

    const loadFormatModeFiles = async () => {
      try {
        const recursiveFiles: DocumentItem[] = [];

        for (const docPath of documentPaths) {
          if (selectedPathId !== 'all' && docPath.id !== selectedPathId) continue;

          const files = await collectFilesRecursively(
            docPath.path,
            {
              sourcePathId: docPath.id,
              sourceDisplayName: docPath.displayName || '',
              sourcePath: docPath.path
            }
          );
          recursiveFiles.push(...files);
        }

        if (cancelled || recursiveFiles.length === 0) return;

        setDocuments(prev => {
          const filesById = new Map(recursiveFiles.map(item => [item.id, item]));
          const existingIds = new Set(prev.map(item => item.id));
          const merged = prev.map(item => filesById.get(item.id) || item);
          const newItems = recursiveFiles.filter(item => !existingIds.has(item.id));
          return [...merged, ...newItems];
        });
      } catch (error) {
        console.error('[ERROR] 按文件类型读取递归文件失败:', error);
      }
    };

    loadFormatModeFiles();

    return () => {
      cancelled = true;
    };
  }, [collectFilesRecursively, documentPaths, reloadTrigger, selectedPathId, sortBy]);

  // 切换全部折叠/展开
  const toggleAllCollapse = async () => {
    if (sortBy === 'smart') {
      if (allCollapsed) {
        const fullyLoadedDocuments = await loadAllSmartEntries();
        const visibleExpansionKeys = getVisibleSmartExpansionKeys(fullyLoadedDocuments);
        if (visibleExpansionKeys.length === 0) return;
        updateExpandedFolders(prev => {
          const next = new Set(prev);
          visibleExpansionKeys.forEach(folderId => next.add(folderId));
          return next;
        });
      } else {
        const visibleExpansionKeys = getVisibleSmartExpansionKeys();
        if (visibleExpansionKeys.length === 0) return;
        updateExpandedFolders(prev => {
          const next = new Set(prev);
          visibleExpansionKeys.forEach(folderId => next.delete(folderId));
          return next;
        });
      }
      return;
    }

    if (allCollapsed) {
      // 展开所有：清空折叠集合
      setCollapsedGroups(new Set());
      setAllCollapsed(false);
    } else {
      // 折叠所有：获取所有分组 key
      const groups = getGroupedDocuments();
      const allKeys = new Set(groups.map(g => g.key));
      setCollapsedGroups(allKeys);
      setAllCollapsed(true);
    }
  };

  // 切换分组折叠状态
  const toggleGroupCollapse = (groupKey: string) => {
    setCollapsedGroups(prev => {
      const newSet = new Set(prev);
      if (newSet.has(groupKey)) {
        newSet.delete(groupKey);
      } else {
        newSet.add(groupKey);
      }
      return newSet;
    });
  };

  const countFiles = (docs: DocumentItem[]) => docs.filter(doc => !doc.isDirectory).length;

  const sortFiles = (docs: DocumentItem[]) => {
    return [...docs].sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'));
  };

  const createTreeNode = (key: string, title: string, folder?: DocumentItem): DocumentTreeNode => ({
    key,
    title,
    count: 0,
    docs: [],
    children: [],
    folder
  });

  const stripBasePath = (relativePath: string, basePath?: string) => {
    if (!basePath) return relativePath;
    if (relativePath === basePath) return '';
    if (relativePath.startsWith(`${basePath}/`)) return relativePath.slice(basePath.length + 1);
    return null;
  };

  const buildDocumentTree = (items: DocumentItem[], options?: {
    basePath?: string;
    includeDirectories?: boolean;
    keyPrefix?: string;
  }): DocumentTreeNode => {
    const basePath = normalizeRelativePath(options?.basePath);
    const includeDirectories = options?.includeDirectories ?? true;
    const keyPrefix = options?.keyPrefix ?? 'tree';
    const root = createTreeNode(`${keyPrefix}:root`, 'root');
    const nodeMap = new Map<string, DocumentTreeNode>();

    const ensureNode = (pathParts: string[], folder?: DocumentItem) => {
      let current = root;
      let currentPath = '';

      pathParts.forEach((part, index) => {
        currentPath = currentPath ? `${currentPath}/${part}` : part;
        const key = `${keyPrefix}:${currentPath}`;
        let node = nodeMap.get(key);

        if (!node) {
          node = createTreeNode(key, part, index === pathParts.length - 1 ? folder : undefined);
          nodeMap.set(key, node);
          current.children.push(node);
        } else if (folder && index === pathParts.length - 1) {
          node.folder = folder;
        }

        current = node;
      });

      return current;
    };

    if (includeDirectories) {
      items
        .filter(doc => doc.isDirectory)
        .sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'))
        .forEach(folder => {
          const relativePath = normalizeRelativePath(folder.relativePath || folder.title);
          const displayPath = stripBasePath(relativePath, basePath);
          if (displayPath === null || !displayPath) return;
          ensureNode(displayPath.split('/').filter(Boolean), folder);
        });
    }

    sortFiles(items.filter(doc => !doc.isDirectory)).forEach(doc => {
      const relativePath = normalizeRelativePath(doc.relativePath || doc.title);
      const displayPath = stripBasePath(relativePath, basePath);
      if (displayPath === null || !displayPath) return;

      const parts = displayPath.split('/').filter(Boolean);
      const folderParts = parts.slice(0, -1);
      const parent = folderParts.length > 0 ? ensureNode(folderParts) : root;
      parent.docs.push(doc);
    });

    const finalizeNode = (node: DocumentTreeNode) => {
      node.children.sort((a, b) => a.title.localeCompare(b.title, 'zh-CN'));
      node.docs = sortFiles(node.docs);
      node.children.forEach(finalizeNode);
      const loadedCount = countFiles(node.docs) + node.children.reduce((total, child) => total + child.count, 0);
      node.count = node.folder && node.folder.childCount !== undefined && loadedCount === 0
        ? node.folder.childCount
        : loadedCount;
      return node;
    };

    return finalizeNode(root);
  };

  const buildFlatDocumentTree = (items: DocumentItem[], keyPrefix: string): DocumentTreeNode => {
    const root = createTreeNode(`${keyPrefix}:root`, 'root');
    root.docs = sortFiles(items.filter(doc => !doc.isDirectory));
    root.count = countFiles(root.docs);
    return root;
  };

  const getFilteredDocuments = () => {
    return getFilteredDocumentsForState(documents);
  };

  const updateDocumentPaths = (updater: (paths: DocumentPathSetting[]) => DocumentPathSetting[]) => {
    onDocumentPathsChange?.(updater(documentPaths));
  };

  const handleAddDocumentPath = async () => {
    const path = await window.electronAPI?.selectFolder('document');
    if (!path) return;

    if (documentPaths.some(item => item.path === path)) {
      alert('该路径已存在！');
      return;
    }

    const newPath = {
      id: Date.now().toString(),
      path,
      displayName: ''
    };

    setSelectedPathId(newPath.id);
    setExpandedFolders(new Set());
    setCollapsedGroups(new Set());

    updateDocumentPaths(prev => [
      ...prev,
      newPath
    ]);
  };

  // 根据排序方式对文档进行分组和排序
  const getGroupedDocuments = (items: DocumentItem[] = documents) => {
    const filteredDocs = getFilteredDocumentsForState(items);
    const files = filteredDocs.filter(doc => !doc.isDirectory);

    if (sortBy === 'smart') {
      const groups = new Map<string, { key: string; title: string; docs: DocumentItem[] }>();

      if (selectedPathId === 'all') {
        documentPaths.forEach(pathItem => {
          groups.set(pathItem.id, {
            key: pathItem.id,
            title: getPathDisplayName(pathItem),
            docs: []
          });
        });
      } else {
        const selectedPath = documentPaths.find(pathItem => pathItem.id === selectedPathId);
        groups.set(selectedPathId, {
          key: selectedPathId,
          title: getPathDisplayName(selectedPath),
          docs: []
        });
      }

      filteredDocs.forEach(doc => {
        const key = doc.sourcePathId || 'unassigned';
        if (!groups.has(key)) {
          groups.set(key, {
            key,
            title: doc.sourceDisplayName || doc.folder || '未归档文档',
            docs: []
          });
        }
        groups.get(key)!.docs.push(doc);
      });

      return Array.from(groups.values())
        .filter(group => group.docs.length > 0)
        .map(group => {
          const tree = buildDocumentTree(group.docs, {
            includeDirectories: true,
            keyPrefix: `smart:${group.key}`
          });

          return {
            key: `smart:${group.key}`,
            title: group.title,
            count: tree.count,
            tree
          };
        });
    }

    if (sortBy === 'format') {
      const formatMap = new Map<string, { title: string; docs: DocumentItem[] }>();

      files.forEach(doc => {
        const formatGroup = getFormatGroupMeta(doc);
        if (!formatMap.has(formatGroup.key)) {
          formatMap.set(formatGroup.key, { title: formatGroup.title, docs: [] });
        }
        formatMap.get(formatGroup.key)!.docs.push(doc);
      });

      return Array.from(formatMap.entries())
        .sort(([a], [b]) => a.localeCompare(b, 'zh-CN'))
        .map(([formatKey, formatGroup]) => {
          const tree = buildFlatDocumentTree(formatGroup.docs, `format:${formatKey}`);

          return {
            key: `format:${formatKey}`,
            title: formatGroup.title,
            count: tree.count,
            tree
          };
        });
    }

    return [];
  };

  function collectTreeExpansionKeys(nodes: DocumentTreeNode[], keys = new Set<string>()) {
    nodes.forEach((node) => {
      const hasContent = node.children.length > 0 || node.docs.length > 0;
      if (hasContent) {
        keys.add(node.folder?.id || node.key);
      }
      if (node.children.length > 0) {
        collectTreeExpansionKeys(node.children, keys);
      }
    });
    return keys;
  }

  function getVisibleSmartExpansionKeys(items: DocumentItem[] = documents) {
    const keys = new Set<string>();
    getGroupedDocuments(items).forEach((group) => {
      collectTreeExpansionKeys(group.tree.children, keys);
    });
    return Array.from(keys);
  }

  useEffect(() => {
    const groups = getGroupedDocuments();
    if (groups.length === 0) {
      setAllCollapsed(false);
      return;
    }

    if (sortBy === 'smart') {
      const visibleExpansionKeys = getVisibleSmartExpansionKeys();
      if (visibleExpansionKeys.length === 0) {
        setAllCollapsed(false);
        return;
      }
      const hasExpandedFolder = visibleExpansionKeys.some(folderId => expandedFolders.has(folderId));
      setAllCollapsed(!hasExpandedFolder);
      return;
    }

    setAllCollapsed(groups.every(group => collapsedGroups.has(group.key)));
  }, [collapsedGroups, documents, expandedFolders, getSmartRootFolderIds, searchKeyword, selectedPathId, sortBy]);

  const renderDocumentCard = (doc: DocumentItem) => (
    <div
      key={doc.id}
      onClick={() => handleSelectDocument(doc)}
      onDoubleClick={() => handleOpenFile(doc)}
      draggable={!doc.isDirectory}
      onDragStart={(e) => handleExternalDragStart(doc, e)}
      className={`group p-3 rounded-lg border transition cursor-pointer ${
        doc.content === input
          ? 'ui-surface-accent-soft border doc-card doc-card--selected'
          : 'bg-[color:var(--accent-soft)] hover:bg-[color:var(--panel-hover)] border border-[color:color-mix(in_srgb,var(--accent)_24%,transparent)] hover:border-[color:var(--accent)] doc-card'
      } ${draggedFile?.id === doc.id ? 'opacity-50' : ''}`}
    >
      <div className="flex items-start justify-between mb-1">
        <div className="flex items-center gap-2 flex-1 min-w-0">
          <h3 className="text-sm font-semibold ui-text line-clamp-1">{doc.title}</h3>
          {doc.extension && (
            <span className="ui-badge-accent border px-1.5 py-0.5 rounded text-xs font-mono">
              {doc.extension.toUpperCase()}
            </span>
          )}
        </div>
        <button
          onClick={(e) => { e.stopPropagation(); handleDeleteDocument(doc.id); }}
          className="opacity-0 group-hover:opacity-100 p-1 hover:bg-[color:var(--danger-soft)] rounded transition"
          title="删除"
        >
          <Trash2 size={12} className="ui-danger-text" />
        </button>
      </div>

      <div className="flex items-center gap-2 text-xs ui-text-dim">
        <span className="ui-badge-muted border px-1.5 py-0.5 rounded">
          {formatFileSize(doc.size)}
        </span>
        {doc.date && (
          <div className="flex items-center gap-1 min-w-0">
            <Clock size={10} className="flex-shrink-0" />
            <span className="truncate">{doc.date}</span>
          </div>
        )}
      </div>
    </div>
  );

  const renderTreeNodes = (nodes: DocumentTreeNode[], depth = 0): ReactNode => {
    return nodes.map(node => {
      const expansionKey = node.folder?.id || node.key;
      const isExpanded = expandedFolders.has(expansionKey);
      const hasContent = node.children.length > 0 || node.docs.length > 0;

      return (
        <div key={node.key} className="space-y-2">
          <button
            onClick={() => {
              if (node.folder) {
                toggleFolderExpand(node.folder);
              } else {
                updateExpandedFolders(prev => {
                  const next = new Set(prev);
                  if (next.has(expansionKey)) {
                    next.delete(expansionKey);
                  } else {
                    next.add(expansionKey);
                  }
                  return next;
                });
              }
            }}
            onDragEnter={node.folder ? (e) => handleDragEnter(node.folder!.id, e) : undefined}
            onDragLeave={node.folder ? handleDragLeave : undefined}
            onDragOver={node.folder ? handleDragOver : undefined}
            onDrop={node.folder ? (e) => handleDrop(node.folder!, e) : undefined}
            className={`w-full flex items-center gap-2 px-2 py-2 rounded transition text-left ${
              node.folder && dragOverFolder === node.folder.id
                ? 'ui-surface-warning-soft border'
                : 'hover:bg-[color:var(--panel-hover)]'
            }`}
            style={{ paddingLeft: `${8 + depth * 14}px` }}
          >
            {isExpanded ? (
              <ChevronDown size={14} className="ui-text-dim flex-shrink-0" />
            ) : (
              <ChevronRight size={14} className="ui-text-dim flex-shrink-0" />
            )}
            {node.folder && <Folder size={14} className="text-[color:var(--folder-icon)] flex-shrink-0" />}
            <span className="text-xs font-semibold ui-text-dim uppercase tracking-wider truncate">
              {node.title}
            </span>
            <span className="text-xs ui-text-dim ml-auto">({node.count})</span>
          </button>

          {isExpanded && hasContent && (
            <div className="space-y-2">
              {renderTreeNodes(node.children, depth + 1)}
              {node.docs.map(doc => (
                <div key={doc.id} style={{ paddingLeft: `${depth * 14 + 16}px` }}>
                  {renderDocumentCard(doc)}
                </div>
              ))}
            </div>
          )}
        </div>
      );
    });
  };

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    isDragging.current = true;
    setIsDraggingUI(true); // 更新 UI 状态
    dragStartX.current = e.clientX;
    dragStartWidth.current = listWidth;

    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const handleMouseMove = (e: MouseEvent) => {
      if (!isDragging.current) return;

      const deltaX = e.clientX - dragStartX.current;
      const newWidth = dragStartWidth.current + deltaX;
      const clampedWidth = Math.min(Math.max(newWidth, 150), 400);

      // 直接操作 DOM，不触发 React 重渲染（优化性能）
      if (listContainerRef.current) {
        listContainerRef.current.style.width = `${clampedWidth}px`;
        listContainerRef.current.style.minWidth = `${clampedWidth}px`;
        
        // 同时更新内部容器的宽度
        const innerContainer = listContainerRef.current.querySelector('.inner-list-container');
        if (innerContainer) {
          (innerContainer as HTMLElement).style.width = `${clampedWidth}px`;
          (innerContainer as HTMLElement).style.minWidth = `${clampedWidth}px`;
        }
      }
    };

    const handleMouseUp = () => {
      if (!isDragging.current) return;

      // 计算最终宽度并更新状态（只触发一次重渲染）
      const deltaX = dragStartX.current !== 0 ? 0 : 0; // 需要重新获取最后的 clientX
      // 由于 mouseup 时无法获取 clientX，我们直接从 DOM 读取当前宽度
      if (listContainerRef.current) {
        const finalWidth = parseInt(listContainerRef.current.style.width) || listWidth;
        setListWidth(finalWidth);
      }

      isDragging.current = false;
      setIsDraggingUI(false); // 更新 UI 状态
      document.body.style.cursor = '';
      document.body.style.userSelect = '';

      document.removeEventListener('mousemove', handleMouseMove);
      document.removeEventListener('mouseup', handleMouseUp);
    };

    document.addEventListener('mousemove', handleMouseMove);
    document.addEventListener('mouseup', handleMouseUp);
  }, [listWidth]);

  const handleGenerate = async () => {
    if (!prompt.trim() && uploadedFiles.length === 0) return;
    
    // 如果是PPT类型，使用新架构：AI生成 SlideIR → 后端规范化/模板化 → 前端预览 → 直接导出 PPTX
    if (docType === 'ppt') {
      // 如果还没有生成计划，先执行阶段1
      if (pptStage === 'idle' || pptStage === 'completed') {
        await handleGeneratePPTPlan();
      } else if (pptStage === 'confirming') {
        // 用户已确认计划，现在让AI生成受限的 PPT 结构数据
        await handleGeneratePPTJSON();
      }
      return;
    }
    
    // 非PPT类型，使用原有逻辑
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    const requestController = new AbortController();
    abortControllerRef.current = requestController;

    setLoading(true);
    setOutput("");
    setThinkingProcess(""); // 清空之前的思考过程
    setParsedData(null); // 清空之前的解析数据

    onStatusUpdate?.({
      statusText: "AI思考中...",
      wordCount: 0,
      charCount: 0,
      progress: 0,
      isIndeterminate: true,
    });

    // 将文件格式映射为后端期望的文档模板类型
    // word/pdf → meeting（正式文档/纪要）
    // excel → report（结构化表格报告）
    // ppt 走独立三阶段流程，非此处处理；保留 ppt_json 作为后端独立模板类型
    const templateType = docType === 'word' || docType === 'pdf'
      ? 'meeting'
      : docType === 'excel'
        ? 'excel'
        : 'ppt_json';
    
    // 获取文件格式的中文名称，用于提示AI
    const formatNames: Record<string, string> = {
      word: 'Word文档',
      ppt: 'PPT演示文稿',
      pdf: 'PDF文档',
      excel: 'Excel电子表格'
    };
    const formatName = formatNames[docType];
      const combinedInput = `${prompt}\n${input}`;
      // 负向优先：用户明确不要图表时，即使出现"图表"字样也不注入图表指令
      const explicitlyForbidsVisuals = /不要图表|不需要图表|无需图表|不用图表|别生成图表|纯文字|只要文字|无图表/i.test(combinedInput);
      const requiresRealDataVisuals = !explicitlyForbidsVisuals && /真实数据|最新数据|公开数据|统计数据|联网数据|图表|饼图|柱状图|条形图|表格|市场环境分析|行业分析|竞品分析|市场规模|市场份额|增长率|同比|环比/i.test(combinedInput);

    try {
      // 组合用户输入；文件内容改由后端统一抽取，避免前端伪读取图片/Office 文件
      let combinedPrompt = '';
      
      // 添加最终输出格式要求（让AI知道要生成什么格式的文件）
      combinedPrompt += `=== 输出格式要求 ===\n请生成${formatName}格式的内容，注意：\n`;
      if (docType === 'word' || docType === 'pdf') {
        combinedPrompt += '- Word/PDF文档：只输出结构化关键内容，由系统负责最终排版与格式化\n';
        combinedPrompt += '- 优先使用 title、summary、sections、decisions、actionItems、conclusion 等字段\n';
        combinedPrompt += '- sections 内每一项尽量使用 { heading, content }，不要把 Questions、Options、Correct Answer 这类展示标签直接写成正文文案\n';
      } else if (docType === 'excel') {
        combinedPrompt += '- Excel电子表格：只输出结构化数据，由系统负责表格排版\n';
        combinedPrompt += '- 优先使用 title、columns、rows、summary、notes 等字段，不要输出额外说明文字\n';
      }
      combinedPrompt += '- 不要输出版式描述、样式说明、字段英文标签文本，尽量保持字段语义清晰、内容简洁\n';
      if (explicitlyForbidsVisuals) {
        combinedPrompt += '- 用户明确要求不要图表：禁止生成 visuals/charts/tables 字段，全部用正文文字表达\n';
      } else if (requiresRealDataVisuals) {
        combinedPrompt += '- 当前需求涉及真实数据或图表，请优先结合联网检索得到的最新公开资料组织内容\n';
        combinedPrompt += '- 请补充 data_sources 字段，列出来源名称、发布日期、链接、备注\n';
        combinedPrompt += '- 请补充 visuals 或 charts 字段，图表类型可选 pie、doughnut、bar、horizontal_bar、stacked_bar、line、area、radar、funnel、table\n';
        combinedPrompt += '- 每个图表的类型必须根据数据关系选择：占比/构成→pie，占比且强调总计→doughnut，类别对比→bar，排名/长标签→horizontal_bar，多系列构成叠加→stacked_bar，随时间变化/趋势→line，趋势且强调累计量级→area，多维度能力评估(3维以上)→radar，流程阶段转化/递减→funnel，多维明细→table\n';
        combinedPrompt += '- 图表的数量与类型由数据决定，不要固定输出多种图表；可以只有 1 个图表，数据不足时也可以不生成\n';
        combinedPrompt += '- 正文中每一组具有统计意义的数据（趋势、占比、对比、明细）都应生成一个配套图表；章节越多、数据越丰富，图表数量必须越多，禁止整篇只放 2-3 个图表\n';
        combinedPrompt += '- 图表对象优先使用 { type, title, source, unit, labels, values, columns, rows, insight } 这些字段\n';
        combinedPrompt += '- 每个图表会插入到与其标题语义最相关的章节之后；如需放到指定章节，给图表加 "section" 字段（值为目标章节 heading 原文），系统会精确落位\n';
        combinedPrompt += '- 如果公开资料不足以支撑某个图表，请减少图表数量并在 note/data_sources 中说明，不要编造数据\n';
      }
      // PPT类型已在上面处理并return，这里不需要再判断
      combinedPrompt += '\n';
      
      if (prompt.trim()) {
        combinedPrompt += `=== AI指令 ===\n${prompt}\n\n`;
      }
      
      if (input.trim()) {
        combinedPrompt += `=== 原始素材 ===\n${input}\n\n`;
      }

      const formData = new FormData();
      formData.append('prompt', combinedPrompt);
      formData.append('type', templateType);
      if (vllmUrl) {
        formData.append('vllm_url', vllmUrl);
      }
      if (model) {
        formData.append('model', model);
      }
      formData.append('reasoning_depth', reasoningDepth);
      formData.append('temperature', String(temperature));
      formData.append('top_p', String(topP));
      formData.append('max_tokens', String(maxTokens));
      formData.append('search_engine', searchEngine);
      appendUploadedFilesToFormData(formData);

      const res = await fetch(`${API_BASE}/document/upload`, {
        method: "POST",
        body: formData,
        signal: requestController.signal,
      });

      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: ${res.statusText}`);
      }

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      if (!reader) {
        throw new Error('PPT方案生成响应为空，请稍后重试');
      }

      let totalChars = 0;
      let chunkCount = 0;
      let controlBuffer = "";
      let previewOutput = "";
      let finalOutput = "";
      let isFinalPhase = false;
      const streamStartedAt = Date.now();

      const handleControlMessage = (line: string) => {
        if (line.startsWith(STREAM_PHASE_MARKER)) {
          try {
            const payload = JSON.parse(line.slice(STREAM_PHASE_MARKER.length));
            if (payload?.type === 'stream_phase') {
              isFinalPhase = payload.phase === 'final';
              if (payload.replace) {
                finalOutput = '';
                setOutput('');
              }
            }
          } catch (error) {
            console.warn('解析流阶段消息失败:', error);
          }
          return true;
        }
        if (!line.startsWith(STREAM_STATUS_MARKER)) return false;
        try {
          const payload = JSON.parse(line.slice(STREAM_STATUS_MARKER.length));
          if (payload?.type === 'web_research_status') {
            onStatusUpdate?.({
              statusText: payload.message || '联网检索中...',
              wordCount: 0,
              charCount: 0,
              progress: 0,
              isIndeterminate: true,
            });
            return true;
          }
        } catch (error) {
          console.warn('解析状态消息失败:', error);
        }
        return false;
      };

      while (true) {
        try {
          const { done, value } = await reader.read();
          if (done) break;
          if (requestController.signal.aborted) {
            await reader.cancel();
            return;
          }
          const rawText = decoder.decode(value);
          if (!rawText) continue;

          controlBuffer += rawText;
          const lines = controlBuffer.split('\n');
          controlBuffer = lines.pop() || '';

          let contentText = '';
          for (const line of lines) {
            // 阶段标记可能与前一行内容粘连（前一行未以换行结尾时），做行内检测兜底
            const markerIndex = line.indexOf(STREAM_PHASE_MARKER);
            if (markerIndex > 0) {
              const beforeMarker = line.slice(0, markerIndex);
              if (beforeMarker.trim()) {
                contentText += beforeMarker + '\n';
              }
              handleControlMessage(line.slice(markerIndex));
              continue;
            }
            if (!handleControlMessage(line)) {
              contentText += line + '\n';
            }
          }

          if (!contentText.trim()) continue;

          totalChars += contentText.length;
          chunkCount += 1;
          if (isFinalPhase) {
            finalOutput += contentText;
            setOutput(finalOutput);
          } else {
            previewOutput += contentText;
            setOutput(buildStreamingPreviewContent(previewOutput));
          }

          const estimatedProgress = estimateStreamingProgress({
            charCount: totalChars,
            chunkCount,
            startedAt: streamStartedAt,
            minProgress: 8,
            maxProgress: 90,
          });

          onStatusUpdate?.({
            statusText: "正在生成内容...",
            wordCount: Math.floor(totalChars / 4),
            charCount: totalChars,
            progress: estimatedProgress,
            isIndeterminate: false,
          });
        } catch (error) {
          if (error instanceof DOMException && error.name === 'AbortError') {
            return;
          }
          if (requestController.signal.aborted) {
            return;
          }
          // 读取单个 chunk 失败，继续
        }
      }

      if (requestController.signal.aborted) {
        return;
      }

      const trailingPrefixLength = getTrailingStreamPrefixLength(controlBuffer);
      const trailingText =
        trailingPrefixLength > 0 ? controlBuffer.slice(0, -trailingPrefixLength) : controlBuffer;
      if (trailingText.trim()) {
        totalChars += trailingText.length;
        chunkCount += 1;
        if (isFinalPhase) {
          finalOutput += trailingText;
          setOutput(finalOutput);
        } else {
          previewOutput += trailingText;
          setOutput(buildStreamingPreviewContent(previewOutput));
        }
      }

      if (isFinalPhase && finalOutput.trim()) {
        // 只有收到后端 [[STREAM]] final 标记后的内容才是可导出的结构化文档
        setParsedData(buildTextExportPayload(finalOutput.trim()));
        onStatusUpdate?.({
          statusText: "生成完成",
          wordCount: Math.floor(totalChars / 4),
          charCount: totalChars,
          progress: 100,
          isIndeterminate: false,
        });
      } else {
        // 流在未进入最终交付阶段就结束：后端生成中断（网络波动/服务异常），
        // 预览区内容只是规划与检索过程文本，绝不能当作文档导出
        const interruptedText = stripThinkingTags(previewOutput).trim();
        setOutput(
          (interruptedText ? interruptedText + "\n\n" : "") +
          "⚠️ 生成中断：后端未能输出最终文档（可能是网络波动或服务异常）。请重新生成，中断时的过程内容不会被导出。"
        );
        onStatusUpdate?.({
          statusText: "生成中断，请重新生成",
          wordCount: 0,
          charCount: totalChars,
          progress: 0,
          isIndeterminate: false,
        });
      }
    } catch (error) {
      if (requestController.signal.aborted) {
        setOutput("已取消生成");
        onStatusUpdate?.({
          statusText: "已取消",
          wordCount: 0,
          charCount: 0,
          progress: 0,
          isIndeterminate: false,
        });
        return;
      }
      if (error instanceof DOMException && error.name === 'AbortError') {
        setOutput("已取消生成");
        onStatusUpdate?.({
          statusText: "已取消",
          wordCount: 0,
          charCount: 0,
          progress: 0,
          isIndeterminate: false,
        });
      } else {
        console.error('❌ 文档生成失败:', error);
        const errorMsg = error instanceof Error ? error.message : '未知错误';
        setOutput(`生成失败：${errorMsg}\n\n请检查：\n1. 后端服务是否运行在 http://localhost:728\n2. vLLM 是否启动\n3. 网络连接是否正常`);
        onStatusUpdate?.({
          statusText: "生成失败",
          wordCount: 0,
          charCount: 0,
          progress: 0,
          isIndeterminate: false,
        });
      }
    } finally {
      setLoading(false);
      if (abortControllerRef.current === requestController) {
        abortControllerRef.current = null; // 清理
      }
    }
  };

  // 取消正在进行的生成任务
  const handleCancelGeneration = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setLoading(false);
      if (docType === 'ppt') {
        setPptStage(prev => (prev === 'generating' ? 'confirming' : 'idle'));
      }
      onStatusUpdate?.({
        statusText: "已取消",
        wordCount: 0,
        charCount: 0,
        progress: 0,
        isIndeterminate: false,
      });
    }
  };

  // 重新生成计划（保留用户编辑的内容作为参考）
  const handleRegeneratePlan = async () => {
    if (!prompt.trim() && uploadedFiles.length === 0) return;
    
    // 先取消当前正在进行的请求
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    setLoading(true);
    setPptStage('planning');
    
    // 询问用户是否保留当前编辑
    const shouldKeepEdit = window.confirm(
      '是否保留当前编辑的内容作为AI生成的参考？\n\n' +
      '点击“确定”将保留当前编辑，AI会在此基础上优化\n' +
      '点击“取消”将完全重新生成'
    );
    
    if (shouldKeepEdit && editedPlan) {
      // 将当前编辑的内容添加到prompt中作为参考
      const enhancedPrompt = `${prompt}\n\n【用户已编辑的计划草案，请在此基础上优化】\n${editedPlan}`;
      
      // 临时保存原始prompt
      const originalPrompt = prompt;
      setInput(enhancedPrompt); // 使用增强后的prompt
      
      // 调用生成计划函数
      await handleGeneratePPTPlan();
      
      // 恢复原始prompt
      setInput(originalPrompt);
    } else {
      // 完全重新生成
      await handleGeneratePPTPlan();
    }
  };

  // ========== PPT 三阶段流程函数 ==========

  /**
   * 从AI输出中稳健提取JSON内容
   * AI可能返回思考过程、解释文字等非JSON前缀/后缀，此函数尝试多种策略提取有效JSON
   */
  const extractJSON = (text: string): { json: string; success: boolean } => {
    // 策略1：从 ```json ... ``` 代码块中提取（支持多行内容）
    const codeBlockMatch = text.match(/```(?:json)?\s*\n?([\s\S]*?)\n?```/);
    if (codeBlockMatch) {
      const candidate = codeBlockMatch[1].trim();
      try {
        JSON.parse(candidate);
        return { json: candidate, success: true };
      } catch (e) {
        // 继续尝试其他策略
      }
    }

    // 策略2：使用深度追踪精确定位匹配的 {} 范围
    const firstBrace = text.indexOf('{');
    if (firstBrace !== -1) {
      let depth = 0;
      let inString = false;
      let escapeNext = false;
      let closingBrace = -1;

      for (let i = firstBrace; i < text.length; i++) {
        const ch = text[i];

        if (escapeNext) {
          escapeNext = false;
          continue;
        }

        if (ch === '\\') {
          escapeNext = true;
          continue;
        }

        if (ch === '"' && !escapeNext) {
          inString = !inString;
          continue;
        }

        // 只在字符串外部统计括号深度
        if (!inString) {
          if (ch === '{') depth++;
          else if (ch === '}') {
            depth--;
            if (depth === 0) {
              closingBrace = i;
              break;
            }
          }
        }
      }

      if (closingBrace > firstBrace) {
        const candidate = text.substring(firstBrace, closingBrace + 1).trim();
        try {
          JSON.parse(candidate);
          return { json: candidate, success: true };
        } catch (e) {
          console.warn('[WARN] extractJSON: 深度追踪提取的内容仍无法解析', e);
        }
      }
    }

    // 策略3：去掉所有非JSON前缀（如"思考过程"等中文文本）
    const cleaned = text.replace(/```json\s*\n?/g, '').replace(/```\s*\n?/g, '').trim();
    if (cleaned.startsWith('{')) {
      try {
        JSON.parse(cleaned);
        return { json: cleaned, success: true };
      } catch (e) {
        // 继续
      }
    }

    // 所有策略都失败，返回原始文本（调用方决定如何处理）
    console.warn('[WARN] extractJSON: 所有提取策略均失败');
    return { json: text, success: false };
  };

  /**
   * 阶段1：生成PPT计划（大纲）— 调用 /ppt/plan 端点
   */
  const handleGeneratePPTPlan = async () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const requestController = new AbortController();
    abortControllerRef.current = requestController;

    setLoading(true);
    setPptStage('planning');
    setOutput("");
    setParsedData(null);
    setBasePptPlanManifest(null);
    setPptPlanManifest(null);
    setExpectedSlideCount(0);

    onStatusUpdate?.({
      statusText: "正在生成PPT方案...",
      wordCount: 0,
      charCount: 0,
      progress: 0,
      isIndeterminate: true,
    });

    try {
      // 构建PPT计划生成提示词（自然语言，非JSON）
      let planPrompt = '';
      if (prompt.trim()) {
        planPrompt += `${prompt}\n\n`;
      }
      if (input.trim()) {
        planPrompt += `=== 原始素材 ===\n${input}\n\n`;
      }

      const formData = new FormData();
      formData.append('prompt', planPrompt);
      if (vllmUrl) {
        formData.append('vllm_url', vllmUrl);
      }
      if (model) {
        formData.append('model', model);
      }
      formData.append('reasoning_depth', reasoningDepth);
      formData.append('temperature', String(temperature));
      formData.append('top_p', String(topP));
      formData.append('max_tokens', String(maxTokens));
      formData.append('search_engine', searchEngine);
      appendUploadedFilesToFormData(formData);

      const res = await fetch(`${API_BASE}/ppt/plan/upload`, {
        method: "POST",
        signal: requestController.signal,
        body: formData,
      });

      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: ${res.statusText}`);
      }

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      if (!reader) {
        throw new Error('PPT方案生成响应为空，请稍后重试');
      }

      let accumulatedText = "";
      let controlBuffer = "";
      let serverManifest: any = null;
      let chunkCount = 0;
      const streamStartedAt = Date.now();

      const handleControlMessage = (line: string) => {
        if (!line.startsWith('[[STATUS]]')) return false;
        try {
          const payload = JSON.parse(line.slice('[[STATUS]]'.length));
          if (payload?.type === 'web_research_status') {
            onStatusUpdate?.({
              statusText: payload.message || '联网检索中...',
              wordCount: 0,
              charCount: 0,
              progress: 0,
              isIndeterminate: true,
            });
            return true;
          }
          if (payload?.type === 'ppt_plan_meta') {
            if (typeof payload.total_slides === 'number' && payload.total_slides > 0) {
              setExpectedSlideCount(payload.total_slides);
            }
            if (payload?.manifest && typeof payload.manifest === 'object') {
              serverManifest = payload.manifest;
              setBasePptPlanManifest(payload.manifest);
              setPptPlanManifest(payload.manifest);
            }
            return true;
          }
        } catch (error) {
          console.warn('解析状态消息失败:', error);
        }
        return false;
      };

      while (true) {
        try {
          const { done, value } = await reader.read();
          if (done) break;
          if (requestController.signal.aborted) {
            await reader?.cancel();
            return;
          }
          const rawText = decoder.decode(value);
          if (!rawText) continue;

          controlBuffer += rawText;
          const lines = controlBuffer.split('\n');
          controlBuffer = lines.pop() || '';

          let contentText = '';
          for (const line of lines) {
            // 阶段标记可能与前一行内容粘连（前一行未以换行结尾时），做行内检测兜底
            const markerIndex = line.indexOf(STREAM_PHASE_MARKER);
            if (markerIndex > 0) {
              const beforeMarker = line.slice(0, markerIndex);
              if (beforeMarker.trim()) {
                contentText += beforeMarker + '\n';
              }
              handleControlMessage(line.slice(markerIndex));
              continue;
            }
            if (!handleControlMessage(line)) {
              contentText += line + '\n';
            }
          }

          if (!contentText) continue;
          accumulatedText += contentText;
          chunkCount += 1;
          setOutput(stripThinkingTags(accumulatedText));

          const progress = estimateStreamingProgress({
            charCount: accumulatedText.length,
            chunkCount,
            startedAt: streamStartedAt,
            minProgress: 10,
            maxProgress: 88,
            expectedChars: 8000,
          });
          onStatusUpdate?.({
            statusText: `正在生成PPT方案... ${progress}%`,
            wordCount: accumulatedText.split(/\s+/).filter(Boolean).length,
            charCount: accumulatedText.length,
            progress,
            isIndeterminate: false,
          });
        } catch (e) {
          if (isAbortError(e) || requestController.signal.aborted) {
            return;
          }
          throw e;
        }
      }

      if (controlBuffer.trim() && !controlBuffer.trim().startsWith('[[STATUS]]')) {
        accumulatedText += controlBuffer;
        chunkCount += 1;
        setOutput(stripThinkingTags(accumulatedText));
      }

      if (requestController.signal.aborted) {
        return;
      }

      // /ppt/plan 返回的是自然语言计划文本，直接存储
      const planText = accumulatedText.trim();
      if (!planText) {
        throw new Error('未收到有效的 PPT 计划内容，请重新生成');
      }
      const fallbackManifest = buildPptPlanManifestFromText(planText);
      setPptPlan(planText);
      setEditedPlan(planText);
      if (fallbackManifest && !serverManifest) {
        setBasePptPlanManifest(fallbackManifest);
        setPptPlanManifest(fallbackManifest);
        if (fallbackManifest.total_slides > 0) {
          setExpectedSlideCount(fallbackManifest.total_slides);
        }
      }
      setPptStage('confirming');

      onStatusUpdate?.({
        statusText: "PPT方案已生成，请在右侧预览窗口中编辑",
        wordCount: planText.length,
        charCount: planText.length,
        progress: 100,
        isIndeterminate: false,
      });

    } catch (error) {
      if (isAbortError(error) || requestController.signal.aborted) {
        return;
      }
      console.error('❌ PPT计划生成失败:', error);
      setOutput(error instanceof Error ? error.message : '未知错误');
      setPptStage('idle');
      onStatusUpdate?.({
        statusText: "生成失败",
        wordCount: 0,
        charCount: 0,
        progress: 0,
        isIndeterminate: false,
      });
    } finally {
      setLoading(false);
      if (abortControllerRef.current === requestController) {
        abortControllerRef.current = null;
      }
    }
  };

  /**
   * 阶段2：用户确认计划后，让AI生成受限的 PPT 结构数据
   */
  const handleGeneratePPTJSON = async () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const requestController = new AbortController();
    abortControllerRef.current = requestController;

    setLoading(true);
    setPptStage('generating');
    setOutput("");
    setParsedData(null);

    onStatusUpdate?.({
      statusText: "正在生成PPT结构数据...",
      wordCount: 0,
      charCount: 0,
      progress: 0,
      isIndeterminate: true,
    });

    try {
      // 使用用户编辑后的计划作为输入
      const planText = editedPlan || pptPlan || '';
      const requestPlanManifest = resolvePptPlanManifest(parsedData, planText) || currentPptPlanManifest;
      const requestPlannedSlides =
        (requestPlanManifest?.total_slides && requestPlanManifest.total_slides > 0)
          ? requestPlanManifest.total_slides
          : (expectedSlideCount || undefined);
      const debugTraceId = `ppt-json-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

      // #region debug-point A:request-start
      fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"ppt-confirm-preview",runId:"pre-fix",hypothesisId:"A",traceId:debugTraceId,location:"components/DocumentGenerator.tsx:3385",msg:"[DEBUG] handleGeneratePPTJSON started",data:{planLength:planText.length,requestPlannedSlides:requestPlannedSlides??null,manifestTotalSlides:requestPlanManifest?.total_slides??null,manifestSlideCount:Array.isArray(requestPlanManifest?.slides)?requestPlanManifest.slides.length:null,pptStageBefore:pptStage,hadParsedData:Boolean(parsedData)},ts:Date.now()})}).catch(()=>{});
      // #endregion

      const res = await fetch(`${API_BASE}/ppt/generate-json`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: requestController.signal,
        body: JSON.stringify({ 
          prompt: planText,
          vllm_url: vllmUrl || undefined,
          model: model || undefined,
          reasoning_depth: reasoningDepth,
          temperature,
          top_p: topP,
          max_tokens: maxTokens,
          search_engine: searchEngine,
          planned_slides: requestPlannedSlides,
          plan_manifest: requestPlanManifest,
        })
      });

      if (!res.ok) {
        throw new Error(`HTTP ${res.status}: ${res.statusText}`);
      }

      const reader = res.body?.getReader();
      const decoder = new TextDecoder();
      if (!reader) {
        throw new Error('PPT结构生成响应为空，请稍后重试');
      }

      let accumulatedText = "";
      let normalizedPayloadHandled = false;
      const normalizedBlockPattern = /\[JSON_NORMALIZED\]\s*([\s\S]*?)\s*\[\/JSON_NORMALIZED\]/;
      const estimatedTotalSlides = Math.max(
        1,
        currentPptPlanManifest?.total_slides || expectedSlideCount || 0
      );
      const estimatedMaxChars = Math.max(4000, estimatedTotalSlides * 1200);
      let chunkCount = 0;
      const streamStartedAt = Date.now();

      const updatePptStructureProgress = (rawText: string) => {
        const visibleText = rawText.replace(normalizedBlockPattern, "").trim();
        if (!visibleText) return;

        const pageMatches = Array.from(
          visibleText.matchAll(/"page"\s*:\s*(\d+)/g),
          (match) => Number(match[1])
        ).filter((page) => Number.isFinite(page) && page > 0);
        const detectedPages = new Set(pageMatches).size;

        const progress = estimateStreamingProgress({
          charCount: visibleText.length,
          chunkCount,
          startedAt: streamStartedAt,
          minProgress: 12,
          maxProgress: 90,
          expectedChars: estimatedMaxChars,
          signalRatio: detectedPages > 0 ? detectedPages / estimatedTotalSlides : 0,
        });

        onStatusUpdate?.({
          statusText: `正在生成PPT结构数据... ${progress}%`,
          wordCount: visibleText.split(/\s+/).filter(Boolean).length,
          charCount: visibleText.length,
          progress,
          isIndeterminate: false,
        });
      };

      while (true) {
        try {
          const { done, value } = await reader.read();
          if (done) break;
          if (requestController.signal.aborted) {
            await reader?.cancel();
            return;
          }
          const text = decoder.decode(value);
          accumulatedText += text;
          chunkCount += 1;

          const normalizedMatch = accumulatedText.match(normalizedBlockPattern);
          if (normalizedMatch) {
            const normalizedJson = normalizedMatch[1].trim();
            try {
              const parsed = JSON.parse(normalizedJson);
              // #region debug-point B:normalized-match
              fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"ppt-confirm-preview",runId:"pre-fix",hypothesisId:"B",traceId:debugTraceId,location:"components/DocumentGenerator.tsx:3477",msg:"[DEBUG] matched JSON_NORMALIZED block",data:{accumulatedLength:accumulatedText.length,parsedKeys:Object.keys(parsed||{}).slice(0,20),slidesIsArray:Array.isArray(parsed?.slides),slidesLength:Array.isArray(parsed?.slides)?parsed.slides.length:null,totalSlides:parsed?.total_slides??null},ts:Date.now()})}).catch(()=>{});
              // #endregion
              applyNormalizedPptResult(parsed, normalizedJson, planText);
              normalizedPayloadHandled = true;
              return;
            } catch (e) {
              throw new Error(`规范化后的 PPT 结构数据无法解析: ${e instanceof Error ? e.message : String(e)}`);
            }
          }

          setOutput(stripThinkingTags(accumulatedText));
          updatePptStructureProgress(accumulatedText);
        } catch (e) {
          if (isAbortError(e) || requestController.signal.aborted) {
            return;
          }
          throw e;
        }
      }

      if (!normalizedPayloadHandled) {
        const normalizedMatch = accumulatedText.match(normalizedBlockPattern);
        if (normalizedMatch) {
          const normalizedJson = normalizedMatch[1].trim();
          try {
            const parsed = JSON.parse(normalizedJson);
            applyNormalizedPptResult(parsed, normalizedJson, planText);
            normalizedPayloadHandled = true;
          } catch (e) {
            throw new Error(`规范化后的 PPT 结构数据无法解析: ${e instanceof Error ? e.message : String(e)}`);
          }
        }
      }

      if (!normalizedPayloadHandled && accumulatedText.trim()) {
        const fallbackSource = accumulatedText.replace(normalizedBlockPattern, '').trim();
        const extracted = extractJSON(fallbackSource);
        if (extracted.success) {
          const parsed = JSON.parse(extracted.json);
          // #region debug-point C:fallback-parse
          fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"ppt-confirm-preview",runId:"pre-fix",hypothesisId:"C",traceId:debugTraceId,location:"components/DocumentGenerator.tsx:3514",msg:"[DEBUG] fallback extractJSON parsed payload",data:{fallbackLength:fallbackSource.length,parsedKeys:Object.keys(parsed||{}).slice(0,20),slidesIsArray:Array.isArray(parsed?.slides),slidesLength:Array.isArray(parsed?.slides)?parsed.slides.length:null,type:typeof parsed?.type==="string"?parsed.type:"",messagePreview:typeof parsed?.message==="string"?parsed.message.slice(0,120):""},ts:Date.now()})}).catch(()=>{});
          // #endregion
          applyNormalizedPptResult(parsed, extracted.json, planText);
          normalizedPayloadHandled = true;
        }
      }

      if (!normalizedPayloadHandled) {
        throw new Error('未收到可解析的 PPT 结构数据，请重新生成');
      }

      if (requestController.signal.aborted) {
        return;
      }

    } catch (error) {
      if (isAbortError(error) || requestController.signal.aborted) {
        return;
      }
      // #region debug-point D:generate-error
      fetch("http://127.0.0.1:7777/event",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sessionId:"ppt-confirm-preview",runId:"pre-fix",hypothesisId:"D",location:"components/DocumentGenerator.tsx:3528",msg:"[DEBUG] handleGeneratePPTJSON failed",data:{message:error instanceof Error?error.message:String(error),name:error instanceof Error?error.name:"Error"},ts:Date.now()})}).catch(()=>{});
      // #endregion
      console.error('❌ PPT结构生成失败:', error);
      setOutput(error instanceof Error ? error.message : '未知错误');
      setParsedData(null);
      setPptStage('confirming');  // 回退到确认阶段
      onStatusUpdate?.({
        statusText: "生成失败",
        wordCount: 0,
        charCount: 0,
        progress: 0,
        isIndeterminate: false,
      });
    } finally {
      setLoading(false);
      if (abortControllerRef.current === requestController) {
        abortControllerRef.current = null;
      }
    }
  };


  const handleExport = async () => {
    const inferExportDocType = (data: any): string => {
      if ((Array.isArray(data?.slide_ir) && data.slide_ir.length > 0) || (Array.isArray(data?.python_code) && data.python_code.length > 0)) return 'ppt';
      if (docType === 'ppt') return 'ppt';
      if (docType === 'excel' || (Array.isArray(data?.columns) && Array.isArray(data?.rows))) return 'excel';
      if (data?.summary || data?.achievements || data?.issues || data?.nextSteps) return 'report';
      if (data?.sections || data?.decisions || data?.actionItems || data?.time || data?.attendees) return 'meeting';
      return 'meeting';
    };

    if (!parsedData) {
      // 检查 output 是否为空
      if (!output || output.trim() === '') {
        alert('导出失败：AI 尚未返回任何内容，请等待生成完成');
        return;
      }

      // 生成中断的过程文本不可导出（没有结构化文档内容）
      if (output.includes('生成中断：后端未能输出最终文档')) {
        alert('导出失败：上次生成已中断，未产出完整文档。\n\n请重新生成，待生成完成后再导出。');
        return;
      }

      if (docType !== 'ppt') {
        try {
          const exportData = buildTextExportPayload(output);
          const title = exportData.title || `${docType.toUpperCase()} 文档`;
          const format = resolveExportFormat(exportData);
          const exportDocType = inferExportDocType(exportData);

          await requestExportFile({
            exportData,
            format,
            exportDocType,
            title,
          });
          return;
        } catch (e: any) {
          console.error('❌ 文档导出失败:', e.message);
          alert(`导出失败：文档内容暂时无法导出\n\n错误信息：${e.message}\n\n建议：\n1. 确认当前内容已生成完成\n2. 如仍失败，可重新生成后再试`);
          return;
        }
      }

      try {
        const cleaned = output.replace(/```json\n?/g, '').replace(/```\n?/g, '').trim();

        if (!cleaned.startsWith('{') || !cleaned.endsWith('}')) {
          throw new Error(`JSON 格式不完整（应以 { 开头，} 结尾）`);
        }

        const parsed = JSON.parse(cleaned);
        const resolvedPlanManifest = resolvePptPlanManifest(parsed, editedPlan || pptPlan || '');
        const normalizedParsed = {
          ...parsed,
          total_slides:
            (typeof parsed.total_slides === 'number' && parsed.total_slides > 0)
              ? parsed.total_slides
              : (resolvedPlanManifest?.total_slides || (Array.isArray(parsed.slides) ? parsed.slides.length : 0)),
          plan_manifest: resolvedPlanManifest
        };
        setParsedData(normalizedParsed);

        const title = normalizedParsed.title || `${docType.toUpperCase()} 文档`;
        const {
          exportData,
          exportPlan,
          exportPlanManifest,
          resolvedPlannedSlides,
          exportMode,
        } = buildExportRequestPayload(normalizedParsed);

        const format = resolveExportFormat(exportData);
        if (format === 'ppt' && exportMode === 'standard') {
          throw new Error('未检测到可导出的 PPT 结构数据（slide_ir/python_code）');
        }

        const exportDocType = inferExportDocType(exportData);

        await requestExportFile({
          exportData,
          format,
          exportDocType,
          exportPlan,
          exportPlanManifest,
          resolvedPlannedSlides,
          title,
        });
        return;
      } catch (e: any) {
        console.error('❌ PPT结构解析失败:', e.message);
        alert(`导出失败：PPT结构数据格式不正确\n\n错误信息：${e.message}\n\n可能原因：\n1. AI 返回的不是合法的结构化 JSON\n2. 结构数据不完整\n3. 包含了额外文本或 Markdown 标记\n\n建议：重新生成 PPT 后再试`);
        return;
      }
    }
    
    // 调用后端 API 导出文件
    try {
      const title = parsedData.title || `${docType.toUpperCase()} 文档`;
      const {
        exportData,
        exportPlan,
        exportPlanManifest,
        resolvedPlannedSlides,
        exportMode,
      } = buildExportRequestPayload(parsedData);

      const format = resolveExportFormat(exportData);
      if (format === 'ppt' && exportMode === 'standard') {
        throw new Error('当前结果不包含可导出的 PPT 结构数据，请重新生成 PPT');
      }

      const exportDocType = inferExportDocType(exportData);

      await requestExportFile({
        exportData,
        format,
        exportDocType,
        exportPlan,
        exportPlanManifest,
        resolvedPlannedSlides,
        title,
      });

    } catch (error: any) {
      console.error('❌ 导出失败:', error);
      alert(`导出失败：${error.message}\n\n请确保后端服务正在运行（http://localhost:728），且 PPT 已完成结构化生成`);
    }
  };

  // 自动保存应用状态（防抖 + localStorage 缓存）
  useEffect(() => {
    // 如果正在恢复状态，不执行自动保存
    if (isRestoringState.current) {
      return;
    }
    
    const appState = {
      selectedPathId,
      sortBy,
      searchKeyword,
      collapsedGroups: Array.from(collapsedGroups),
      allCollapsed,
      listWidth,
      rightPanelWidth, // 添加右侧面板宽度
      lastUpdated: new Date().toISOString()
    };
    
    // 1. 立即写入 localStorage（作为即时缓存）
    try {
      localStorage.setItem(DOC_LIST_CACHE_KEY, JSON.stringify(appState));
    } catch (error) {
      console.error('[AutoSave:Cache] ❌ 缓存失败:', error);
    }
    
    // 2. 记录待保存的数据
    pendingSaveRef.current = appState;
    
    // 3. 清除之前的定时器
    if (saveTimeoutRef.current) {
      clearTimeout(saveTimeoutRef.current);
    }
    
    // 4. 设置新的防抖定时器（500ms后写入磁盘）
    saveTimeoutRef.current = setTimeout(async () => {
      const dataToSave = pendingSaveRef.current;
      if (!dataToSave) return;
      
      try {
        const result = await window.electronAPI?.saveAppState(DOCUMENT_LIST_STATE_NAMESPACE, dataToSave);
        if (!result?.success) {
          console.error('[AutoSave:Disk] ❌ 保存到磁盘失败:', result?.error);
        }
      } catch (error) {
        console.error('[AutoSave:Disk] ❌ 保存到磁盘异常:', error);
      } finally {
        pendingSaveRef.current = null;
      }
    }, 500); // 500ms防抖
    
    // 5. 清理函数：组件卸载时清除定时器并立即保存
    return () => {
      if (saveTimeoutRef.current) {
        clearTimeout(saveTimeoutRef.current);
        saveTimeoutRef.current = null;
        
        // 如果有待保存的数据，立即保存
        if (pendingSaveRef.current) {
          window.electronAPI?.saveAppState(DOCUMENT_LIST_STATE_NAMESPACE, pendingSaveRef.current).then(result => {
            if (!result?.success) {
              console.error('[AutoSave:Cleanup] ❌ 清理时保存失败:', result?.error);
            }
          }).catch(error => {
            console.error('[AutoSave:Cleanup] ❌ 清理时保存异常:', error);
          });
          pendingSaveRef.current = null;
        }
      }
    };
  }, [selectedPathId, sortBy, searchKeyword, collapsedGroups, allCollapsed, listWidth, rightPanelWidth]);

  // ─── 渲染布局 ──────────────────────────────
  const canExport =
    docType === 'ppt'
      ? pptStage === 'completed' && (!!parsedData || !!output.trim())
      : !!parsedData || !!output.trim();

  return (
    <div className="document-generator-root flex h-full w-full bg-[color:var(--panel-bg-strong)]">
      {/* 左侧：文档列表（可折叠，带平滑动画） */}
      <div 
        ref={listContainerRef}
        className="flex-shrink-0 overflow-hidden"
        style={{ 
          width: collapsed ? 0 : listWidth, 
          minWidth: collapsed ? 0 : listWidth,
          transition: isDraggingUI ? 'none' : 'width 300ms ease-in-out, min-width 300ms ease-in-out'
        }}
      >
        <div 
          className="document-generator-list-panel inner-list-container flex flex-col h-full bg-white/5 backdrop-blur-md shadow-lg select-none"
          style={{ 
            width: listWidth, 
            minWidth: listWidth,
            transform: collapsed ? 'translateX(-100%)' : 'translateX(0)',
            transition: isDraggingUI ? 'none' : 'transform 300ms ease-in-out',
            overflow: 'hidden' // 恢复为 hidden
          }}
        >
            {/* 文档列表头部 */}
            <div className="p-4 border-b border-white/10">
              <div className="flex items-center justify-between mb-3">
                {/* 路径选择按钮（替代原来的"文档列表"标题） */}
                <div ref={pathDropdownAnchorRef} className="relative flex items-center gap-1.5">
                  {documentPaths && documentPaths.length > 0 ? (
                    <>
                      {/* 直接显示当前选中的路径名称，无边框 */}
                      <span className="doc-path-dropdown-label text-sm ui-text-muted font-medium">
                        {selectedPathId === 'all' 
                          ? '所有路径' 
                          : getPathDisplayName(documentPaths.find(p => p.id === selectedPathId))}
                      </span>
                      {/* 下拉三角按钮 */}
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          const nextOpen = !showPathDropdown;
                          if (nextOpen) {
                            updatePathDropdownPosition();
                          }
                          setShowPathDropdown(nextOpen);
                        }}
                        className="doc-path-dropdown-trigger p-0.5 hover:bg-white/10 rounded transition group"
                        title="点击选择文档路径"
                      >
                        <svg 
                          xmlns="http://www.w3.org/2000/svg" 
                          width="12" 
                          height="12" 
                          viewBox="0 0 24 24" 
                          fill="none" 
                          stroke="currentColor" 
                          strokeWidth="2" 
                          strokeLinecap="round" 
                          strokeLinejoin="round" 
                          className="doc-path-dropdown-chevron ui-text-dim group-hover:text-[color:var(--text-muted)] transition"
                        >
                          <polyline points="6 9 12 15 18 9"/>
                        </svg>
                      </button>
                    </>
                  ) : (
                    /* 没有路径时显示提示文字 */
                    <span className="doc-path-dropdown-empty text-sm ui-text-dim">未设置路径</span>
                  )}
                    
                    {/* 下拉菜单 */}
                    {showPathDropdown && documentPaths && documentPaths.length > 0 && (
                      <>
                        {/* 下拉菜单内容 - 使用 fixed 定位避免被 overflow 裁剪 */}
                        <div
                          ref={pathDropdownMenuRef}
                          className="doc-path-dropdown-menu fixed ui-panel-strong border rounded-lg shadow-xl z-50 min-w-[160px] py-1"
                          style={{
                            top: pathDropdownPosition?.top ?? 0,
                            left: pathDropdownPosition?.left ?? 0,
                            minWidth: pathDropdownPosition?.minWidth ? `${pathDropdownPosition.minWidth}px` : undefined,
                          }}
                          onClick={() => setShowPathDropdown(false)}
                        >
                          {/* 所有路径选项 */}
                          <button
                            onClick={() => {
                              setSelectedPathId('all');
                              setShowPathDropdown(false);
                            }}
                            className={`doc-path-dropdown-item w-full text-left px-3 py-2 text-sm transition ${
                              selectedPathId === 'all'
                                ? 'doc-path-dropdown-item--active bg-[color:var(--accent)] text-white'
                                : 'ui-text-muted hover:bg-[color:var(--panel-hover)]'
                            }`}
                          >
                            所有路径
                          </button>
                          
                          {/* 分隔线 */}
                          <div className="border-t border-white/10 my-1"></div>
                          
                          {/* 各个路径选项 */}
                          {documentPaths.map((docPath) => {
                            const displayName = getPathDisplayName(docPath);
                            return (
                              <button
                                key={docPath.id}
                                onClick={() => {
                                  setSelectedPathId(docPath.id);
                                  setShowPathDropdown(false);
                                }}
                                className={`doc-path-dropdown-item w-full text-left px-3 py-2 text-sm transition ${
                                  selectedPathId === docPath.id
                                    ? 'doc-path-dropdown-item--active bg-[color:var(--accent)] text-white'
                                    : 'ui-text-muted hover:bg-[color:var(--panel-hover)]'
                                }`}
                              >
                                {displayName}
                              </button>
                            );
                          })}
                        </div>
                      </>
                    )}
                  </div>
                
                <div className="flex items-center gap-1">
                  {/* 折叠/展开所有按钮 */}
                  <button 
                    onClick={toggleAllCollapse}
                    disabled={!documents || documents.length === 0}
                    className={`document-generator-toolbar-btn p-1.5 rounded transition ${
                      !documents || documents.length === 0
                        ? 'ui-surface-soft cursor-not-allowed' 
                        : 'hover:bg-[color:var(--panel-hover)]'
                    }`}
                    title={allCollapsed ? "展开所有" : "收起所有"}
                  >
                    {allCollapsed ? (
                      <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="document-generator-toolbar-icon ui-accent-text">
                        <polyline points="6 9 12 15 18 9"/>
                      </svg>
                    ) : (
                      <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="document-generator-toolbar-icon ui-text-muted">
                        <polyline points="18 15 12 9 6 15"/>
                      </svg>
                    )}
                  </button>
                  
                  {/* 刷新列表按钮 */}
                  <button 
                    onClick={handleRefreshList}
                    disabled={isRefreshing || !documentPaths || documentPaths.length === 0}
                    className={`document-generator-toolbar-btn p-1.5 rounded transition ${
                      isRefreshing || !documentPaths || documentPaths.length === 0
                        ? 'ui-surface-info-soft cursor-not-allowed' 
                        : 'hover:bg-[color:var(--panel-hover)]'
                    }`}
                    title="刷新文档列表"
                  >
                    {isRefreshing ? (
                      <Loader2 size={16} className="document-generator-toolbar-icon ui-info-text animate-spin" />
                    ) : (
                      <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="document-generator-toolbar-icon ui-info-text">
                        <path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>
                        <path d="M3 3v5h5"/>
                        <path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/>
                        <path d="M16 21h5v-5"/>
                      </svg>
                    )}
                  </button>
                  
                  {/* 智能整理按钮 */}
                  <button 
                    onClick={handleSmartOrganize}
                    disabled={isOrganizing || !documentPaths || documentPaths.length === 0}
                    className={`document-generator-toolbar-btn p-1.5 rounded transition ${
                      isOrganizing || !documentPaths || documentPaths.length === 0
                        ? 'ui-surface-accent-soft cursor-not-allowed' 
                        : 'hover:bg-[color:var(--panel-hover)]'
                    }`}
                    title="智能整理文件"
                  >
                    {isOrganizing ? (
                      <Loader2 size={16} className="document-generator-toolbar-icon ui-accent-text animate-spin" />
                    ) : (
                      <Sparkles size={16} className="document-generator-toolbar-icon ui-accent-text" />
                    )}
                  </button>
                  
                  {/* 排序设置按钮 */}
                  <button 
                    onClick={() => setShowSortSettings(true)}
                    className="document-generator-toolbar-btn p-1.5 hover:bg-white/10 rounded transition"
                    title="文档列表设置"
                  >
                    <Settings size={16} className="document-generator-toolbar-icon ui-text-dim" />
                  </button>
                </div>
              </div>

              {/* 搜索输入框 */}
              <div className="relative">
                <input
                  type="text"
                  value={searchKeyword}
                  onChange={(e) => setSearchKeyword(e.target.value)}
                  placeholder="支持关键词搜索"
                  className="document-generator-search-input ui-input w-full py-2 px-3 pl-9 rounded-lg transition"
                />
                <svg 
                  xmlns="http://www.w3.org/2000/svg" 
                  width="16" 
                  height="16" 
                  viewBox="0 0 24 24" 
                  fill="none" 
                  stroke="currentColor" 
                  strokeWidth="2" 
                  strokeLinecap="round" 
                  strokeLinejoin="round" 
                  className="absolute left-3 top-1/2 -translate-y-1/2 ui-text-dim"
                >
                  <circle cx="11" cy="11" r="8"/>
                  <path d="m21 21-4.3-4.3"/>
                </svg>
                {searchKeyword && (
                  <button
                    onClick={() => setSearchKeyword('')}
                    className="absolute right-3 top-1/2 -translate-y-1/2 ui-text-dim hover:text-[color:var(--text)] transition"
                    title="清除搜索"
                  >
                    <svg 
                      xmlns="http://www.w3.org/2000/svg" 
                      width="14" 
                      height="14" 
                      viewBox="0 0 24 24" 
                      fill="none" 
                      stroke="currentColor" 
                      strokeWidth="2" 
                      strokeLinecap="round" 
                      strokeLinejoin="round"
                    >
                      <path d="M18 6 6 18"/>
                      <path d="m6 6 12 12"/>
                    </svg>
                  </button>
                )}
              </div>
              <div className="text-[11px] ui-text-dim px-1">
              </div>
            </div>

            {/* 文档列表 */}
            <div ref={listRef} className="flex-1 overflow-y-auto p-3 space-y-4">
              {documents.length === 0 ? (
                <div className="text-center ui-text-dim py-8">
                  <FileText size={32} className="mx-auto mb-2 opacity-50" />
                  <p className="text-sm">暂无文档</p>
                </div>
              ) : getGroupedDocuments().length === 0 && searchKeyword ? (
                // 有搜索关键词但无匹配结果
                <div className="text-center ui-text-dim py-8">
                  <svg 
                    xmlns="http://www.w3.org/2000/svg" 
                    width="32" 
                    height="32" 
                    viewBox="0 0 24 24" 
                    fill="none" 
                    stroke="currentColor" 
                    strokeWidth="2" 
                    strokeLinecap="round" 
                    strokeLinejoin="round" 
                    className="mx-auto mb-2 opacity-50"
                  >
                    <circle cx="11" cy="11" r="8"/>
                    <path d="m21 21-4.3-4.3"/>
                  </svg>
                  <p className="text-sm">未找到匹配的文档</p>
                  <p className="text-xs mt-1 ui-text-dim">尝试使用其他关键词</p>
                </div>
              ) : (
                getGroupedDocuments().map((group) => {
                  const hideRootGroupTitle = sortBy === 'smart';
                  const isCollapsed = sortBy === 'smart' ? false : collapsedGroups.has(group.key);

                  return (
                    <div key={group.key} className="space-y-2">
                      {!hideRootGroupTitle && (
                        <button
                          onClick={() => {
                            if (isCollapsed) {
                              loadRootDetails();
                            }
                            toggleGroupCollapse(group.key);
                          }}
                          className="w-full flex items-center gap-2 px-2 py-2 hover:bg-white/5 rounded transition text-left"
                        >
                          {isCollapsed ? (
                            <ChevronRight size={14} className="ui-text-dim flex-shrink-0" />
                          ) : (
                            <ChevronDown size={14} className="ui-text-dim flex-shrink-0" />
                          )}
                          <span className="text-xs font-semibold ui-text-dim uppercase tracking-wider truncate">
                            {group.title}
                          </span>
                          <span className="text-xs ui-text-dim ml-auto">({group.count})</span>
                        </button>
                      )}

                      {!isCollapsed && (
                        <div className="space-y-2">
                          {renderTreeNodes(group.tree.children)}
                          {group.tree.docs.map((doc) => (
                            <div key={doc.id} className="pl-4">
                              {renderDocumentCard(doc)}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
        </div>
      </div>

      {/* 拖动分割线 - 独立于折叠状态 */}
      {!collapsed && (
        <div 
          onMouseDown={handleMouseDown}
          className={`document-generator-divider w-[2px] h-full cursor-col-resize hover:bg-[color:var(--accent)] flex-shrink-0 ${
            isDraggingUI ? 'bg-[color:var(--accent)]' : 'bg-[color:var(--border)]'
          }`}
        />
      )}

      {/* 右侧：输入区 + 预览区 */}
      <div className="flex-1 flex overflow-hidden pt-0 pb-0 pl-0 pr-0">
        {/* 左侧：输入区 */}
        <div 
          ref={leftPanelRef}
          className={`document-generator-editor-panel flex min-h-0 flex-col overflow-hidden bg-white/5 backdrop-blur-md border border-white/10 h-full shadow-xl ${
            collapsed ? 'w-full' : ''
          }`}
          style={{ width: `${100 - clampRightPanelWidth(rightPanelWidth)}%`, minWidth: `${MIN_EDITOR_PANEL_PERCENT}%` }}
        >
          {/* 文档类型选择 */}
          <div className="p-5">
            <div className="flex gap-2 justify-center">
              <button 
                onClick={() => setDocType('word')}
                className={`doc-type-btn py-2 px-4 rounded-lg border transition ${docType === 'word' ? 'doc-type-btn--active ui-badge-accent border text-white' : 'hover:bg-[color:var(--panel-hover)] border-[color:var(--border)] ui-text-dim'}`}
              >
                WORD
              </button>
              <button 
                onClick={() => setDocType('ppt')}
                className={`doc-type-btn py-2 px-4 rounded-lg border transition ${docType === 'ppt' ? 'doc-type-btn--active ui-badge-accent border text-white' : 'hover:bg-[color:var(--panel-hover)] border-[color:var(--border)] ui-text-dim'}`}
              >
                PPT
              </button>
              <button 
                onClick={() => setDocType('pdf')}
                className={`doc-type-btn py-2 px-4 rounded-lg border transition ${docType === 'pdf' ? 'doc-type-btn--active ui-badge-accent border text-white' : 'hover:bg-[color:var(--panel-hover)] border-[color:var(--border)] ui-text-dim'}`}
              >
                PDF
              </button>
              <button 
                onClick={() => setDocType('excel')}
                className={`doc-type-btn py-2 px-4 rounded-lg border transition ${docType === 'excel' ? 'doc-type-btn--active ui-badge-accent border text-white' : 'hover:bg-[color:var(--panel-hover)] border-[color:var(--border)] ui-text-dim'}`}
              >
                EXCEL
              </button>
            </div>
          </div>

          {/* 文件上传区域 */}
          <div className="flex-1 min-h-0 flex flex-col px-5">
            <h2 className="font-semibold ui-text-muted mb-3">上传素材</h2>
            
            {/* 上传按钮 */}
            <div className="mb-3">
              <input
                type="file"
                ref={fileInputRef}
                multiple
                accept="image/*,.txt,.md,.doc,.docx,.ppt,.pptx,.pdf,.xlsx,.xls,.csv,.json,.xml,.html,.htm,.yaml,.yml"
                style={{ display: 'none' }}
                onChange={(e) => {
                  if (e.target.files && e.target.files.length > 0) {
                    handleSelectedUploads(e.target.files);
                    // 清空 input，允许重复选择同一文件
                    e.target.value = '';
                  }
                }}
              />
              <button
                onClick={() => {
                  void handleUploadClick();
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsFileDragging(true);
                }}
                onDragEnter={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsFileDragging(true);
                }}
                onDragLeave={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  // 检查是否真的离开了按钮区域（而不是进入子元素）
                  const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
                  const x = e.clientX;
                  const y = e.clientY;
                  if (x < rect.left || x > rect.right || y < rect.top || y > rect.bottom) {
                    setIsFileDragging(false);
                  }
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setIsFileDragging(false);

                  void (async () => {
                    const newFiles = await collectDroppedFiles(e.dataTransfer);
                    if (newFiles.length > 0) {
                      addUploadedFiles(newFiles);
                    }
                  })();
                }}
                className={`doc-upload-dropzone w-full py-3 px-4 border border-dashed rounded-lg transition flex items-center justify-center gap-2 ${
                  isFileDragging 
                    ? 'doc-upload-dropzone--dragging ui-surface-accent-soft ui-accent-text' 
                    : 'bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] border-[color:var(--border)] ui-text-dim hover:text-[color:var(--text-muted)]'
                }`}
              >
                <Upload size={18} />
                <span>{isFileDragging ? '释放文件或文件夹以上传' : '点击上传素材，或拖拽文件/文件夹到此处'}</span>
              </button>
            </div>

            {/* 已上传文件列表 */}
            {uploadedFiles.length > 0 && (
              <div className="flex-1 min-h-0 overflow-y-auto space-y-2 pr-1">
                {uploadedFiles.map((file, index) => (
                  (() => {
                    const relativePath = getUploadedFileRelativePath(file);
                    const showRelativePath = relativePath && relativePath !== file.name;
                    return (
                      <div
                        key={`${buildUploadedFileKey(file)}-${index}`}
                        className="document-generator-uploaded-file flex items-center justify-between p-3 ui-surface-soft border rounded-lg group hover:border-[color:var(--accent)] transition"
                      >
                        <div className="flex items-center gap-3 flex-1 min-w-0">
                          {/* 文件编号标签 */}
                          <div className="document-generator-uploaded-badge flex-shrink-0 w-6 h-6 ui-badge-accent border rounded-full flex items-center justify-center text-xs font-bold">
                            {index + 1}
                          </div>
                          <FileIcon size={16} className="document-generator-uploaded-icon ui-accent-text flex-shrink-0" />
                          <div className="flex-1 min-w-0">
                            <div className="text-sm ui-text truncate">{file.name}</div>
                            {showRelativePath && (
                              <div className="text-[11px] ui-text-dim truncate" title={relativePath}>
                                {relativePath}
                              </div>
                            )}
                            <div className="text-xs ui-text-dim">
                              {(file.size / 1024).toFixed(1)} KB · 引用：[文件{index + 1}]
                            </div>
                          </div>
                        </div>
                        <button
                          onClick={() => setUploadedFiles(prev => prev.filter((_, i) => i !== index))}
                          className="p-1.5 ui-text-dim hover:text-[color:var(--danger)] hover:bg-[color:var(--danger-soft)] rounded transition opacity-0 group-hover:opacity-100"
                          title="删除文件"
                        >
                          <X size={14} />
                        </button>
                      </div>
                    );
                  })()
                ))}
              </div>
            )}

            {/* 空状态提示 */}
            {uploadedFiles.length === 0 && (
              <div className="flex-1 min-h-0 flex items-center justify-center ui-text-dim text-sm">
                暂无上传文件
              </div>
            )}
          </div>

          {/* AI提示词输入 */}
          <div className="shrink-0 px-5 pt-2 pb-3">
            <h2 className="font-semibold ui-text-muted mb-3">AI 指令</h2>
            <textarea 
              className="document-generator-prompt ui-input w-full min-h-[96px] h-24 p-3 rounded-lg shadow-sm resize-none transition text-sm"
              placeholder={uploadedFiles.length > 0 
                ? `例如：请参考[文件1]和[文件2]的内容，生成一份总结报告...`
                : "例如：请使用正式的商业文档风格，突出关键数据，结构清晰..."}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
            />
          </div>

          {/* 生成按钮 */}
          <div className="shrink-0 p-5 pt-0">
            <div className="flex gap-2">
              {/* 主生成按钮 - confirming阶段隐藏（由下方两个按钮替代） */}
              {!(docType === 'ppt' && pptStage === 'confirming') && (
                <button 
                  onClick={handleGenerate}
                  disabled={loading}
                  className={`document-generator-primary-action flex-1 py-3 px-6 rounded-lg font-medium flex items-center justify-center gap-2 transition ${
                    loading ? 'ui-btn-muted cursor-not-allowed' : 'ui-btn-primary'
                  } ${loading ? '' : 'doc-generate-btn'}`}
                >
                  {loading ? <Loader2 className="animate-spin" size={18} /> : null}
                  {loading ? (
                    pptStage === 'planning' ? "AI正在设计PPT方案..." :
                    pptStage === 'generating' ? "AI正在逐页生成PPT..." :
                    "AI 生成中..."
                  ) : (
                    docType === 'ppt' ? (
                      "生成PPT设计方案"
                    ) : "开始生成"
                  )}
                </button>
              )}
              
              {/* 取消按钮 - 生成中时显示，PPT 和非 PPT 共用 */}
              {loading && (docType !== 'ppt' || pptStage === 'planning' || pptStage === 'generating') && (
                <button
                  onClick={handleCancelGeneration}
                  className="document-generator-cancel-action ui-btn-danger py-3 px-4 rounded-lg font-medium flex items-center justify-center gap-2 transition"
                >
                  取消
                </button>
              )}
            </div>
            
            {/* PPT阶段提示 */}
            {docType === 'ppt' && pptStage === 'confirming' && (
              <div className="mt-3 space-y-2">
                <div className="ui-surface-warning-soft p-3 border rounded-lg">
                  <p className="text-sm ui-text">
                    💡 AI已生成PPT设计方案，请在右侧预览窗口中编辑和完善计划。确认无误后点击“确认并按计划生成PPT”开始逐页生成。
                  </p>
                </div>
                
                {/* 两个按钮：重新生成 + 确认生成 */}
                <div className="flex gap-2">
                  <button 
                    onClick={handleRegeneratePlan}
                    className="flex-1 py-2 px-4 rounded-lg font-medium flex items-center justify-center gap-2 transition border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] text-[color:var(--text)]"
                  >
                    <Sparkles size={16} />
                    重新生成计划
                  </button>
                  
                  <button 
                    onClick={handleGenerate}
                    disabled={loading}
                    className="document-generator-confirm-action flex-1 ui-btn-primary py-2 px-4 rounded-lg font-medium flex items-center justify-center gap-2 transition"
                  >
                    <FileText size={16} />
                    确认并按计划生成PPT
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* 拖动分割线 - 输入区和预览区之间 */}
        {!collapsed && (
          <div 
            onMouseDown={(e) => {
              e.preventDefault();
              isDraggingRight.current = true;
              rightDragStartX.current = e.clientX;
              rightDragStartWidth.current = rightPanelWidth;

              document.body.style.cursor = 'col-resize';
              document.body.style.userSelect = 'none';

              // 在闭包中捕获父容器引用和宽度，避免重复计算
              const parentContainer = e.currentTarget.parentElement as HTMLElement | null;
              const dividerWidth = (e.currentTarget as HTMLDivElement).offsetWidth || 2;
              const containerWidth = Math.max((parentContainer?.clientWidth || 1) - dividerWidth, 1);
              const startLeftWidth = leftPanelRef.current?.clientWidth || 0;
              const startRightWidth = rightPanelRef.current?.clientWidth || 0;
              const minPanelWidth = containerWidth * (MIN_EDITOR_PANEL_PERCENT / 100);

              const handleMouseMove = (moveEvent: MouseEvent) => {
                if (!isDraggingRight.current || !parentContainer) return;

                const deltaX = moveEvent.clientX - rightDragStartX.current;
                const unclampedRightWidth = startRightWidth - deltaX;
                const newRightWidth = Math.min(Math.max(unclampedRightWidth, minPanelWidth), containerWidth - minPanelWidth);
                const newLeftWidth = containerWidth - newRightWidth;

                // 直接操作 DOM，不触发 React 重渲染（优化性能）
                if (leftPanelRef.current && rightPanelRef.current) {
                  leftPanelRef.current.style.width = `${newLeftWidth}px`;
                  leftPanelRef.current.style.minWidth = `${newLeftWidth}px`;
                  rightPanelRef.current.style.width = `${newRightWidth}px`;
                  rightPanelRef.current.style.minWidth = `${newRightWidth}px`;
                }
              };

              const handleMouseUp = () => {
                if (!isDraggingRight.current) return;

                // 计算最终宽度并更新状态（只触发一次重渲染）
                if (rightPanelRef.current && leftPanelRef.current && parentContainer) {
                  const finalRightWidth = parseFloat(rightPanelRef.current.style.width) || rightPanelRef.current.clientWidth || 0;
                  
                  // 根据实际像素值反推百分比
                  const availableWidth = Math.max(parentContainer.clientWidth - dividerWidth, 1);
                  const newPercent = clampRightPanelWidth((finalRightWidth / availableWidth) * 100);
                  setRightPanelWidth(newPercent);

                  // 立即回写百分比宽度，避免当状态值未变化时 React 不重新写样式，
                  // 导致两栏退回内容宽度并在右侧留下大片空白。
                  leftPanelRef.current.style.width = `${100 - newPercent}%`;
                  leftPanelRef.current.style.minWidth = `${MIN_EDITOR_PANEL_PERCENT}%`;
                  rightPanelRef.current.style.width = `${newPercent}%`;
                  rightPanelRef.current.style.minWidth = `${MIN_EDITOR_PANEL_PERCENT}%`;
                }

                isDraggingRight.current = false;
                document.body.style.cursor = '';
                document.body.style.userSelect = '';

                document.removeEventListener('mousemove', handleMouseMove);
                document.removeEventListener('mouseup', handleMouseUp);
              };

              document.addEventListener('mousemove', handleMouseMove);
              document.addEventListener('mouseup', handleMouseUp);
            }}
            className={`document-generator-divider w-[2px] h-full cursor-col-resize hover:bg-[color:var(--accent)] flex-shrink-0 ${
              isDraggingRight.current ? 'bg-[color:var(--accent)]' : 'bg-[color:var(--border)]'
            }`}
          />
        )}

        {/* 右侧：预览与导出 - 紧贴右边缘 */}
        <div 
          ref={rightPanelRef}
          className={`document-generator-preview-panel flex flex-col bg-white/5 backdrop-blur-md border border-white/10 border-l-0 h-full shadow-xl ${
            collapsed ? 'w-full' : ''
          }`}
          style={{ width: `${clampRightPanelWidth(rightPanelWidth)}%`, minWidth: `${MIN_EDITOR_PANEL_PERCENT}%` }}
        >
          {/* 标题栏和导出按钮 */}
          <div className="flex justify-between items-center p-5">
            <h2 className="font-semibold ui-text-muted">
              {docType === 'ppt' && pptStage === 'confirming' ? 'PPT设计方案编辑' : '文档预览'}
            </h2>
            <button
              onClick={handleExport}
              disabled={!canExport}
              className={`px-4 py-2 rounded-lg flex items-center gap-2 transition ${
                canExport
                  ? 'document-generator-export-btn ui-btn-primary'
                  : 'ui-btn-muted opacity-60 cursor-not-allowed'
              }`}
            >
              <Download size={16} /> 导出 {docType === 'word' ? 'Word' : docType === 'ppt' ? 'PPT' : docType === 'pdf' ? 'PDF' : 'Excel'}
            </button>
          </div>
          
          {/* AI 生成中加载指示器 */}
          {loading && (
            <div className="px-5 pb-2 flex items-center gap-2 ui-accent-text">
              <Loader2 size={16} className="animate-spin" />
              <span className="text-xs">AI 思考中...</span>
            </div>
          )}

          {/* 预览内容区域 */}
          <div
            ref={previewBodyRef}
            className="document-generator-preview-body flex-1 bg-black/20 border-t border-white/10 overflow-auto"
          >
            {docType === 'ppt' && pptStage === 'confirming' ? (
              <div className="h-full flex flex-col px-5 py-5">
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center gap-2">
                    <FileText size={18} className="ui-info-text" />
                    <h3 className="text-sm font-semibold ui-info-text">PPT设计方案（可编辑）</h3>
                  </div>
                  <span className="text-xs ui-text-dim">{editedPlan.length} 字符</span>
                </div>
                {currentPptPlanManifest && (
                  <div className="mb-3 rounded-lg border border-cyan-500/20 bg-cyan-950/20 p-3">
                    <div className="flex items-center justify-between gap-3 mb-2">
                      <div className="text-sm font-semibold text-cyan-300">结构化页清单摘要</div>
                      <div className="text-xs text-cyan-200/80">
                        共 {currentPptPlanManifest.total_slides || 0} 页
                      </div>
                    </div>
                    <div className="max-h-32 overflow-y-auto space-y-1 pr-1">
                      {Array.isArray(currentPptPlanManifest.slides) && currentPptPlanManifest.slides.slice(0, 8).map((slide: any) => (
                        <div
                          key={slide.page}
                          className="text-xs ui-text ui-panel-strong border rounded px-2 py-1"
                        >
                          {`第${slide.page}页 | ${slide.title || '未识别标题'} | ${slide.layout_type || '未识别布局'}`}
                        </div>
                      ))}
                      {Array.isArray(currentPptPlanManifest.slides) && currentPptPlanManifest.slides.length > 8 && (
                        <div className="text-xs ui-text-dim">
                          仅展示前 8 页，剩余 {currentPptPlanManifest.slides.length - 8} 页已省略
                        </div>
                      )}
                    </div>
                  </div>
                )}
                {manifestChangeSummary?.changed && (
                  <div className="mb-3 rounded-lg border border-amber-500/20 bg-amber-950/20 p-3">
                    <div className="text-sm font-semibold text-amber-300 mb-2">编辑后结构变化提示</div>
                    <div className="space-y-1 text-xs text-amber-100/90">
                      {manifestChangeSummary.changes.map((item) => (
                        <div key={item}>{item}</div>
                      ))}
                      {manifestChangeSummary.changedTitles.map((item) => (
                        <div key={item}>{item}</div>
                      ))}
                      {manifestChangeSummary.changedLayouts.map((item) => (
                        <div key={item}>{item}</div>
                      ))}
                    </div>
                  </div>
                )}
                <textarea
                  value={editedPlan}
                  onChange={(e) => setEditedPlan(e.target.value)}
                  className="document-generator-plan-editor ui-panel-strong ui-text flex-1 min-h-0 w-full p-4 border rounded-lg font-mono text-sm leading-relaxed resize-none overflow-y-auto focus:outline-none focus:border-[color:var(--accent-2)]"
                  placeholder="请在这里编辑和完善 PPT 设计方案..."
                />
              </div>
            ) : (
              <div className="px-5 pb-5">
            {thinkingProcess && (
              // 显示AI的思考过程（新增！）
              <div className="document-generator-thinking-card ui-surface-accent-soft mb-6 p-4 border rounded-lg">
                <div className="flex items-center gap-2 mb-3">
                  <Sparkles size={18} className="ui-accent-text" />
                  <h3 className="text-sm font-semibold ui-accent-text">AI 思考与规划</h3>
                </div>
                <div className="text-xs ui-text-muted whitespace-pre-wrap leading-relaxed font-mono">
                  {thinkingProcess}
                </div>
              </div>
            )}
            
            {parsedData ? (
              // PPT 结果：显示幻灯片缩略图列表
              docType === 'ppt' && parsedData.slides && Array.isArray(parsedData.slides) ? (
                <div className="space-y-5">
                  {parsedData.validation?.repaired && (
                    <div className="rounded-lg border border-amber-500/25 bg-amber-950/20 p-3">
                      <div className="flex items-center gap-2 mb-2">
                        <AlertTriangle size={16} className="text-amber-300" />
                        <div className="text-sm font-semibold text-amber-300">
                          本次 PPT 结果经过后端自动修复
                        </div>
                      </div>
                      {Array.isArray(parsedData.validation?.warnings) && parsedData.validation.warnings.length > 0 && (
                        <div className="space-y-1 text-xs text-amber-100/90">
                          {parsedData.validation.warnings.slice(0, 6).map((item: string) => (
                            <div key={item}>{item}</div>
                          ))}
                        </div>
                      )}
                      {Array.isArray(parsedData.validation?.page_warnings) && parsedData.validation.page_warnings.length > 0 && (
                        <div className="mt-3 pt-3 border-t border-amber-500/15 space-y-2">
                          {parsedData.validation.page_warnings.slice(0, 6).map((item: any) => (
                            <div key={`page-warning-${item.page}`} className="text-xs text-amber-100/90">
                              <span className="font-medium text-amber-200">第 {item.page} 页：</span>
                              {(Array.isArray(item.warnings) ? item.warnings : []).join("；")}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <div className="text-sm font-semibold ui-text">页面预览</div>
                      <div className="text-xs ui-text-dim mt-1">
                        当前优先展示真实页面截图，一行显示两页；点击单页可放大查看。
                      </div>
                    </div>
                    <div className="text-xs ui-text-dim whitespace-nowrap">
                      共 {parsedData.slides.length} 页
                    </div>
                  </div>
                  <div className="grid grid-cols-2 gap-5">
                    {parsedData.slides.map((slide: any, idx: number) => (
                      <div key={idx} className="space-y-3">
                        {(() => {
                          const snapshotKey = getPptSlidePreviewKey(slide, idx);
                          const snapshotUrl = pptSlideSnapshotMap[snapshotKey];
                          const snapshotPending = Boolean(pptSlideSnapshotPending[snapshotKey]);
                          return (
                        <button
                          type="button"
                          onClick={() => setActivePptPreviewSlide(slide)}
                          className="group block w-full text-left rounded-2xl border border-[color:var(--border)] bg-white/55 p-3 transition hover:border-[color:var(--accent)] hover:bg-white/70"
                        >
                          <div className="mb-3 flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <div className="text-sm font-semibold ui-text">
                                第 {slide.slide_number || idx + 1} 页
                              </div>
                              <div className="mt-1 text-xs ui-text-dim line-clamp-2">
                                {slide.title || slide.heading || slide.layout_type || "未命名页面"}
                              </div>
                            </div>
                            <div className="shrink-0 rounded-full border border-[color:var(--border)] bg-white/80 px-2.5 py-1 text-[11px] ui-text-dim transition group-hover:border-[color:var(--accent)] group-hover:text-[color:var(--accent)]">
                              点击放大
                            </div>
                          </div>
                          <div className="overflow-hidden rounded-xl shadow-[0_10px_32px_rgba(15,23,42,0.12)] bg-white">
                            {snapshotUrl ? (
                              <img
                                src={snapshotUrl}
                                alt={`第 ${slide.slide_number || idx + 1} 页截图预览`}
                                className="block w-full h-auto select-none"
                              />
                            ) : (
                              <div
                                ref={(node) => {
                                  pptSlidePreviewRefs.current[snapshotKey] = node;
                                }}
                                className="relative"
                              >
                                <PPTSlidePreview
                                  slide={slide}
                                  themeStyle={parsedData.theme_style || ""}
                                  mode="full"
                                />
                                {snapshotPending && (
                                  <div className="absolute right-3 top-3 rounded-full bg-black/55 px-2.5 py-1 text-[11px] text-white">
                                    正在生成截图
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        </button>
                          );
                        })()}
                        {slide.validation?.repaired && Array.isArray(slide.validation?.warnings) && slide.validation.warnings.length > 0 && (
                          <div className="rounded-lg border border-amber-500/20 bg-amber-950/10 px-3 py-2 text-xs text-amber-100/90">
                            <div className="font-medium text-amber-300 mb-1">
                              第 {slide.slide_number || idx + 1} 页已自动修复
                            </div>
                            <div className="space-y-1">
                              {slide.validation.warnings.slice(0, 4).map((item: string) => (
                                <div key={`${slide.slide_number || idx + 1}-${item}`}>{item}</div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                // 其他文档类型：显示格式化后的文档内容
                <div className="ui-text space-y-4">
                {/* 标题 - 总是显示在最前面 */}
                {parsedData.title && (
                  <h1 className="text-2xl font-bold ui-accent-text mb-6">{parsedData.title}</h1>
                )}
                
                {/* 动态渲染其他字段 */}
                {Object.entries(parsedData).map(([key, value]) => {
                  // 跳过 title，因为已经单独显示了
                  if (key === 'title') return null;
                  
                  // 跳过空值
                  if (!value) return null;
                  
                  // 根据字段类型和名称智能渲染
                  const fieldName = getFieldLabel(key);
                  
                  return (
                    <div key={key} className="mb-6">
                      {/* 字段标题 */}
                      <h3 className="text-lg font-semibold ui-text mb-3">{fieldName}</h3>
                      
                      {/* 数组类型：列表或章节 */}
                      {Array.isArray(value) ? (
                        <div className="space-y-3">
                          {value.map((item: any, idx: number) => {
                            // 如果是章节对象 {heading, content}
                            if (typeof item === 'object' && item !== null && item.heading) {
                              return (
                                <div key={idx} className="border-l-2 border-[color:color-mix(in_srgb,var(--accent)_28%,transparent)] pl-4">
                                  <h4 className="text-md font-medium ui-text mb-2">
                                    {item.heading}
                                  </h4>
                                  <div className="text-sm ui-text-muted whitespace-pre-wrap leading-relaxed">
                                    {renderStructuredPreviewValue(item.content)}
                                  </div>
                                </div>
                              );
                            }
                            // 普通字符串列表
                            return (
                              <div key={idx} className="flex items-start gap-2">
                                <span className="ui-accent-text mt-1">•</span>
                                <div className="min-w-0 flex-1">
                                  {renderStructuredPreviewValue(item)}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      ) : typeof value === 'string' ? (
                        // 字符串类型：直接显示
                        <p className="text-sm ui-text-muted whitespace-pre-wrap leading-relaxed ui-surface-soft border p-4 rounded-lg">
                          {value}
                        </p>
                      ) : typeof value === 'object' ? (
                        // 对象类型：递归显示键值对
                        renderStructuredPreviewValue(value)
                      ) : (
                        // 其他类型：直接显示
                        <p className="text-sm ui-text-muted">{String(value)}</p>
                      )}
                    </div>
                  );
                })}
              </div>
              )  // 结束其他文档类型的条件渲染
            ) : output && !(docType === 'ppt' && pptStage === 'confirming') ? (
              // AI 正在生成中，显示原始流式输出
              <pre className="ui-text whitespace-pre-wrap font-mono text-sm leading-relaxed">{output}</pre>
            ) : (
              <div className="h-full flex items-center justify-center ui-text-dim">
                AI 生成的内容将显示在这里...
              </div>
            )}
              </div>
            )}
          </div>
        </div>
      </div>

      {activePptPreviewSlide && (
        <div
          className="fixed inset-0 z-[80] flex items-center justify-center bg-black/72 p-5 backdrop-blur-sm"
          onClick={() => setActivePptPreviewSlide(null)}
        >
          <div
            className="ui-panel w-[min(1400px,96vw)] max-h-[92vh] overflow-hidden rounded-2xl border border-white/10 shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-4 border-b border-[color:var(--border)] px-5 py-4">
              <div className="min-w-0">
                <div className="text-base font-semibold ui-text">
                  第 {activePptPreviewSlide.slide_number || 1} 页大图预览
                </div>
                <div className="mt-1 text-sm ui-text-dim truncate">
                  {activePptPreviewSlide.title || activePptPreviewSlide.heading || activePptPreviewSlide.layout_type || "页面预览"}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setActivePptPreviewSlide(null)}
                className="rounded-lg border border-[color:var(--border)] p-2 transition hover:bg-white/10"
                aria-label="关闭页面预览"
              >
                <X size={18} />
              </button>
            </div>
            <div className="max-h-[calc(92vh-74px)] overflow-auto p-5">
              <div className="mx-auto w-full max-w-[1240px]">
                {pptSlideSnapshotMap[String(activePptPreviewSlide.slide_number || 1)] ? (
                  <img
                    src={pptSlideSnapshotMap[String(activePptPreviewSlide.slide_number || 1)]}
                    alt={`第 ${activePptPreviewSlide.slide_number || 1} 页大图预览`}
                    className="block w-full h-auto rounded-xl shadow-[0_18px_48px_rgba(15,23,42,0.28)] select-none"
                  />
                ) : (
                  <PPTSlidePreview
                    slide={activePptPreviewSlide}
                    themeStyle={parsedData?.theme_style || ""}
                    mode="full"
                  />
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 排序设置对话框 */}
      {showSortSettings && (
        <div className="fixed inset-0 z-50 flex items-center justify-center ui-overlay backdrop-blur-sm">
          <div className="ui-panel border rounded-xl shadow-2xl w-[520px] max-w-[92vw] max-h-[85vh] overflow-hidden">
            {/* 对话框头部 */}
            <div className="flex items-center justify-between p-4 border-b border-[color:var(--border)]">
              <h2 className="text-lg font-semibold ui-text">文档列表设置</h2>
              <button 
                onClick={() => setShowSortSettings(false)}
                className="p-1 hover:bg-white/10 rounded transition"
              >
                <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="text-[color:var(--text-dim)]">
                  <path d="M18 6L6 18"/>
                  <path d="M6 6l12 12"/>
                </svg>
              </button>
            </div>
            
            {/* 对话框内容 */}
            <div className="doc-sort-settings-body p-6 space-y-6 overflow-y-auto max-h-[calc(85vh-133px)]">
              <div className="space-y-3">
                <div>
                  <h3 className="text-sm font-medium ui-text">文档路径</h3>
                  <p className="text-xs ui-text-dim mt-1">管理左侧文档列表读取的目录，可设置显示名称。</p>
                </div>

                <div className="space-y-2">
                  {documentPaths.length > 0 ? documentPaths.map((docPath) => (
                    <div key={docPath.id} className="doc-sort-settings-card flex items-center gap-2 p-3 bg-white/5 border border-white/10 rounded-lg">
                      <Folder size={14} className="text-[color:var(--folder-icon)] flex-shrink-0" />
                      <div className="min-w-0 flex-1 space-y-1">
                        <input
                          type="text"
                          value={docPath.displayName || ''}
                          onChange={(e) => {
                            const displayName = e.target.value;
                            updateDocumentPaths(prev => prev.map(item =>
                              item.id === docPath.id ? { ...item, displayName } : item
                            ));
                          }}
                          placeholder="显示名称（可选）"
                          className="doc-sort-settings-input w-full px-2 py-1 bg-transparent border-b border-[color:var(--border)] focus:outline-none focus:border-[color:var(--accent)] ui-text text-sm"
                        />
                        <div className="text-xs ui-text-dim truncate" title={docPath.path}>
                          {docPath.path}
                        </div>
                      </div>
                      <button
                        onClick={() => updateDocumentPaths(prev => prev.filter(item => item.id !== docPath.id))}
                        className="p-1.5 hover:bg-[color:var(--danger-soft)] rounded transition"
                        title="删除此路径"
                      >
                        <X size={14} className="ui-danger-text" />
                      </button>
                    </div>
                  )) : (
                    <div className="doc-sort-settings-empty text-center ui-text-dim text-sm py-6 bg-white/5 border border-dashed border-white/10 rounded-lg">
                      暂无文档路径
                    </div>
                  )}
                </div>

                <button
                  onClick={handleAddDocumentPath}
                  className="doc-sort-settings-add-btn w-full px-3 py-2 rounded-lg text-sm transition flex items-center justify-center gap-2"
                >
                  <Plus size={16} />
                  添加文档路径
                </button>
              </div>

              <div className="space-y-3">
                <div>
                  <h3 className="text-sm font-medium ui-text">排序方式</h3>
                  <p className="text-xs ui-text-dim mt-1">选择左侧文档列表的组织方式。</p>
                </div>

                <label className="doc-sort-settings-option flex items-center gap-3 p-3 rounded-lg border border-white/10 hover:bg-white/5 cursor-pointer transition">
                <input
                  type="radio"
                  name="sortBy"
                  checked={sortBy === 'smart'}
                  onChange={() => setSortBy('smart')}
                  className="doc-sort-settings-radio w-4 h-4 accent-[color:var(--accent)]"
                />
                <div className="flex-1">
                  <div className="text-sm font-medium ui-text">智能排列</div>
                  <div className="text-xs ui-text-dim mt-0.5">按实际路径结构显示文件夹和文件</div>
                </div>
              </label>

              <label className="doc-sort-settings-option flex items-center gap-3 p-3 rounded-lg border border-white/10 hover:bg-white/5 cursor-pointer transition">
                <input
                  type="radio"
                  name="sortBy"
                  checked={sortBy === 'format'}
                  onChange={() => setSortBy('format')}
                  className="doc-sort-settings-radio w-4 h-4 accent-[color:var(--accent)]"
                />
                <div className="flex-1">
                  <div className="text-sm font-medium ui-text">按文件格式排列</div>
                  <div className="text-xs ui-text-dim mt-0.5">按真实文件扩展名分组，如 .docx、.pdf、.xlsx</div>
                </div>
              </label>
              </div>
            </div>
            
            {/* 对话框底部按钮 */}
            <div className="flex justify-end gap-3 p-4 border-t border-white/10">
              <button 
                onClick={() => setShowSortSettings(false)}
                className="doc-sort-settings-close-btn ui-btn-secondary px-4 py-2 border rounded-lg transition"
              >
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
