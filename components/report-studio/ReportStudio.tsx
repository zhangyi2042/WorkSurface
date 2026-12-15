"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { buildStreamingPreviewContent } from "@/utils/aiResponseFilter";
import { estimateStreamingProgress } from "@/utils/streamProgress";
import {
  ArrowDown,
  ArrowUp,
  Download,
  FileText,
  FolderOpen,
  Image as ImageIcon,
  Loader2,
  Plus,
  Save,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";

import {
  addGalleryAssets,
  createWorkspace,
  deleteGalleryAsset,
  fetchReportTemplates,
  getWorkspace,
  listGalleryAssets,
  removeReportAsset,
  saveReportTemplates,
  selectGalleryAsset,
  uploadDataFile,
  uploadQuestionnaires,
} from "./reportApi";
import type { GalleryAssetItem, ReportSectionTemplate, ReportStudioProps, WorkspaceSummary } from "./types";

const parseFilenameFromDisposition = (contentDisposition: string | null, fallback: string) => {
  if (!contentDisposition) return fallback;
  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      return utf8Match[1];
    }
  }
  const plainMatch = contentDisposition.match(/filename="?([^"]+)"?/i);
  return plainMatch?.[1] || fallback;
};

const getPreviewUrl = (apiBase: string, previewUrl?: string | null, filePath?: string | null) => {
  if (previewUrl) {
    if (/^https?:\/\//i.test(previewUrl)) return previewUrl;
    return `${apiBase}${previewUrl}`;
  }
  if (!filePath) return "";
  return encodeURI(`file:///${filePath.replace(/\\/g, "/")}`);
};

const REPORT_STREAM_STATUS_MARKER = "[[STATUS]]";
const REPORT_STREAM_PHASE_MARKER = "[[STREAM]]";

const getTrailingStatusPrefixLength = (text: string) => {
  const markers = [REPORT_STREAM_STATUS_MARKER, REPORT_STREAM_PHASE_MARKER];
  const maxCheckLength = Math.min(
    text.length,
    Math.max(...markers.map((marker) => marker.length - 1))
  );
  for (let length = maxCheckLength; length > 0; length -= 1) {
    const suffix = text.slice(-length);
    if (markers.some((marker) => marker.startsWith(suffix))) {
      return length;
    }
  }
  return 0;
};

type SortableSectionCardProps = {
  section: ReportSectionTemplate;
  selected: boolean;
  savedStatusText: string;
  savedStatusClassName: string;
  canMoveUp: boolean;
  canMoveDown: boolean;
  cardRef: (node: HTMLDivElement | null) => void;
  onSelect: () => void;
  onToggleEnabled: () => void;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onDelete: () => void;
};

function SortableSectionCard({
  section,
  selected,
  savedStatusText,
  savedStatusClassName,
  canMoveUp,
  canMoveDown,
  cardRef,
  onSelect,
  onToggleEnabled,
  onMoveUp,
  onMoveDown,
  onDelete,
}: SortableSectionCardProps) {
  return (
    <div
      ref={cardRef}
      role="button"
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") onSelect();
      }}
      className={`report-studio-section-card w-full text-left rounded-xl border p-3 cursor-pointer transition-[background-color,border-color,box-shadow,opacity] duration-150 ease-out ${
        selected
          ? "report-studio-section-card--selected border-purple-500 bg-purple-500/15"
          : "border-white/10 bg-white/5 hover:bg-white/10"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="min-w-0">
            <div className="text-sm text-gray-100 font-medium truncate">{section.title}</div>
            <div className="text-xs text-gray-400 mt-1 line-clamp-2">{section.description}</div>
          </div>
        </div>
        <div
          role="switch"
          aria-checked={section.enabled}
          tabIndex={0}
          onClick={(event) => {
            event.stopPropagation();
            onToggleEnabled();
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              event.stopPropagation();
              onToggleEnabled();
            }
          }}
          className={`report-studio-switch relative mt-0.5 inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border transition-[background-color,border-color,box-shadow] outline-none ${
            section.enabled
              ? "report-studio-switch--active"
              : "report-studio-switch--inactive"
          }`}
          title={section.enabled ? "点击停用该章节" : "点击启用该章节"}
        >
          <span
            className={`absolute top-[2px] h-[18px] w-[18px] rounded-full bg-white shadow-sm transition-transform ${
              section.enabled ? "translate-x-[20px]" : "translate-x-[2px]"
            }`}
          />
        </div>
      </div>
      <div className="flex items-center justify-between mt-3 text-xs text-gray-500">
        <div className="flex items-center gap-2 min-w-0">
          <span>{section.enabled ? "已启用" : "已停用"}</span>
          <span className="text-gray-600">|</span>
          <span className={`truncate ${savedStatusClassName}`} title={savedStatusText}>
            {savedStatusText}
          </span>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              onMoveUp();
            }}
            disabled={!canMoveUp}
            className="inline-flex items-center justify-center rounded-md p-1.5 text-gray-300 hover:bg-white/10 hover:text-gray-100 transition disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent"
            title="上移"
            aria-label="上移"
          >
            <ArrowUp size={14} />
          </button>
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              onMoveDown();
            }}
            disabled={!canMoveDown}
            className="inline-flex items-center justify-center rounded-md p-1.5 text-gray-300 hover:bg-white/10 hover:text-gray-100 transition disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:bg-transparent"
            title="下移"
            aria-label="下移"
          >
            <ArrowDown size={14} />
          </button>
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              onDelete();
            }}
            className="report-studio-template-delete-btn inline-flex items-center gap-1 rounded-md px-2 py-1 text-red-300 hover:bg-red-500/10 hover:text-red-200 transition"
            title="删除模板"
            aria-label="删除模板"
          >
            <Trash2 size={13} />
          </button>
        </div>
      </div>
    </div>
  );
}

export default function ReportStudio({
  API_BASE,
  onStatusUpdate,
  collapsed = false,
  maxTokens = 4096,
  searchEngine = "auto",
  reportPath = "",
  vllmUrl = "",
  model = "",
  reasoningDepth = "medium",
  temperature = 0.7,
  topP = 0.95,
}: ReportStudioProps) {
  const [workspace, setWorkspace] = useState<WorkspaceSummary | null>(null);
  const [templates, setTemplates] = useState<ReportSectionTemplate[]>([]);
  const [reportTitle, setReportTitle] = useState("调研分析报告");
  const [selectedSectionId, setSelectedSectionId] = useState("");
  const [sectionContents, setSectionContents] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [uploadingData, setUploadingData] = useState(false);
  const [uploadingQuestionnairesState, setUploadingQuestionnairesState] = useState(false);
  const [savingTemplates, setSavingTemplatesState] = useState(false);
  const [buildingReport, setBuildingReport] = useState(false);
  const [generatingSectionId, setGeneratingSectionId] = useState("");
  const [workspaceError, setWorkspaceError] = useState("");
  const [buildMessage, setBuildMessage] = useState("");
  const [useData, setUseData] = useState(true);
  const [insertCharts, setInsertCharts] = useState(true);
  const [questionnaireHorizontal, setQuestionnaireHorizontal] = useState(true);
  const [appendQuestionnaire, setAppendQuestionnaire] = useState(false);
  const [showGallery, setShowGallery] = useState(false);
  const [galleryAssetType, setGalleryAssetType] = useState<"cover" | "background">("cover");
  const [galleryItems, setGalleryItems] = useState<GalleryAssetItem[]>([]);
  const [loadingGallery, setLoadingGallery] = useState(false);
  const [addingGalleryItems, setAddingGalleryItems] = useState(false);
  const [selectingGalleryItem, setSelectingGalleryItem] = useState("");
  const [removingGalleryItem, setRemovingGalleryItem] = useState("");
  const galleryUploadInputRef = useRef<HTMLInputElement>(null);
  const sectionPreviewRef = useRef<HTMLTextAreaElement | null>(null);
  const templatesRef = useRef<ReportSectionTemplate[]>([]);
  const templateCardRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const previousTemplatePositionsRef = useRef<Record<string, DOMRect>>({});

  const enabledSections = useMemo(
    () => templates.filter((section) => section.enabled),
    [templates]
  );

  const selectedSection = useMemo(
    () => templates.find((section) => section.id === selectedSectionId) || null,
    [templates, selectedSectionId]
  );

  const dataFileFolderPath = useMemo(() => {
    const rawPath = String(workspace?.data_file?.path || "").trim();
    if (!rawPath) return "";
    const normalizedPath = rawPath.replace(/[\\/]+$/, "");
    const lastSeparatorIndex = Math.max(
      normalizedPath.lastIndexOf("\\"),
      normalizedPath.lastIndexOf("/")
    );
    return lastSeparatorIndex >= 0 ? normalizedPath.slice(0, lastSeparatorIndex) : normalizedPath;
  }, [workspace?.data_file?.path]);

  useLayoutEffect(() => {
    const nextPositions: Record<string, DOMRect> = {};
    for (const section of templates) {
      const node = templateCardRefs.current[section.id];
      if (node) {
        nextPositions[section.id] = node.getBoundingClientRect();
      }
    }

    for (const section of templates) {
      const node = templateCardRefs.current[section.id];
      const previous = previousTemplatePositionsRef.current[section.id];
      const next = nextPositions[section.id];
      if (!node || !previous || !next) continue;
      const deltaX = previous.left - next.left;
      const deltaY = previous.top - next.top;
      if (!deltaX && !deltaY) continue;

      node.style.transition = "none";
      node.style.transform = `translate3d(${deltaX}px, ${deltaY}px, 0)`;
      node.style.willChange = "transform";

      requestAnimationFrame(() => {
        const distance = Math.hypot(deltaX, deltaY);
        const duration = Math.max(180, Math.min(320, Math.round(170 + distance * 0.18)));
        node.style.transition = `transform ${duration}ms cubic-bezier(0.22, 1, 0.36, 1)`;
        node.style.transform = "";
        const handleTransitionEnd = () => {
          node.style.transition = "";
          node.style.willChange = "";
          node.removeEventListener("transitionend", handleTransitionEnd);
        };
        node.addEventListener("transitionend", handleTransitionEnd);
      });
    }

    previousTemplatePositionsRef.current = nextPositions;
  }, [templates]);

  const commitTemplates = useCallback(
    (
      value:
        | ReportSectionTemplate[]
        | ((prev: ReportSectionTemplate[]) => ReportSectionTemplate[])
    ) => {
      setTemplates((prev) => {
        const next = typeof value === "function" ? value(prev) : value;
        templatesRef.current = next;
        return next;
      });
    },
    []
  );

  const syncWorkspace = useCallback(
    async (workspaceId: string) => {
      const latest = await getWorkspace(API_BASE, workspaceId);
      setWorkspace(latest);
      const savedSections = latest.sections || {};
      if (Object.keys(savedSections).length > 0) {
        setSectionContents((prev) => {
          const next = { ...prev };
          for (const [sectionId, sectionValue] of Object.entries(savedSections)) {
            next[sectionId] = sectionValue.content || "";
          }
          return next;
        });
      }
      if (latest.report_title) {
        setReportTitle(latest.report_title);
      }
    },
    [API_BASE]
  );

  useEffect(() => {
    let cancelled = false;
    const bootstrap = async () => {
      setLoading(true);
      try {
        const templateSections = await fetchReportTemplates(API_BASE);
        const lastWorkspaceId =
          typeof window !== "undefined" ? window.localStorage.getItem("report-studio-workspace-id") : "";
        let nextWorkspace = null;
        if (lastWorkspaceId) {
          try {
            nextWorkspace = await getWorkspace(API_BASE, lastWorkspaceId);
          } catch {
            nextWorkspace = null;
          }
        }
        if (!nextWorkspace) {
          nextWorkspace = await createWorkspace(API_BASE, reportTitle, reportPath);
        }
        if (cancelled) return;
        templatesRef.current = templateSections;
        setTemplates(templateSections);
        setWorkspace(nextWorkspace);
        setReportTitle(nextWorkspace.report_title || reportTitle);
        const firstEnabled = templateSections.find((section) => section.enabled) || templateSections[0];
        if (firstEnabled) setSelectedSectionId(firstEnabled.id);
        setSectionContents(
          Object.fromEntries(
            Object.entries(nextWorkspace.sections || {}).map(([sectionId, section]) => [
              sectionId,
              section.content || "",
            ])
          )
        );
        setWorkspaceError("");
      } catch (error: any) {
        if (!cancelled) {
          setWorkspaceError(error.message || "初始化报告生成工作区失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    bootstrap();
    return () => {
      cancelled = true;
    };
  }, [API_BASE]);

  useEffect(() => {
    if (!workspace?.id || typeof window === "undefined") return;
    window.localStorage.setItem("report-studio-workspace-id", workspace.id);
  }, [workspace?.id]);

  useEffect(() => {
    templatesRef.current = templates;
  }, [templates]);

  useEffect(() => {
    if (!selectedSectionId || generatingSectionId !== selectedSectionId) return;
    const node = sectionPreviewRef.current;
    if (!node) return;
    node.scrollTop = node.scrollHeight;
  }, [generatingSectionId, sectionContents, selectedSectionId]);

  const updateTemplateField = useCallback(
    (sectionId: string, field: keyof ReportSectionTemplate, value: any) => {
      commitTemplates((prev) =>
        prev.map((section) => (section.id === sectionId ? { ...section, [field]: value } : section))
      );
    },
    [commitTemplates]
  );

  const moveTemplateByStep = useCallback((sectionId: string, direction: "up" | "down") => {
    if (!sectionId) return;
    commitTemplates((prev) => {
      const oldIndex = prev.findIndex((item) => item.id === sectionId);
      if (oldIndex < 0) return prev;
      const targetIndex = direction === "up" ? oldIndex - 1 : oldIndex + 1;
      if (targetIndex < 0 || targetIndex >= prev.length) return prev;

      const next = [...prev];
      const [moved] = next.splice(oldIndex, 1);
      next.splice(targetIndex, 0, moved);
      return next;
    });
  }, [commitTemplates]);

  const handleAddTemplate = useCallback(() => {
    const currentTemplates = templatesRef.current;
    const existingIds = new Set(currentTemplates.map((section) => section.id));
    let counter = currentTemplates.length + 1;
    let nextId = `custom_section_${counter}`;
    while (existingIds.has(nextId)) {
      counter += 1;
      nextId = `custom_section_${counter}`;
    }

    const newTemplate: ReportSectionTemplate = {
      id: nextId,
      title: `新增章节${counter}`,
      description: "请补充章节说明",
      enabled: true,
      prompt_template:
        "请根据原始调研数据撰写本章节正文内容。\n重要要求：\n1. 只输出正文，不要重复章节标题\n2. 必须严格围绕主数据文件对应的调研主题展开，不要写无关内容\n3. 结合原始数据展开分析，不要脱离数据泛化输出\n4. 语言正式、专业、客观\n\n【原始调研数据】\n{data_text}",
      word_count_range: [600, null],
    };

    commitTemplates((prev) => [...prev, newTemplate]);
    setSelectedSectionId(newTemplate.id);
    setSectionContents((prev) => ({ ...prev, [newTemplate.id]: "" }));
  }, [commitTemplates]);

  const handleDeleteTemplate = useCallback(
    (sectionId: string) => {
      const remainingTemplates = templatesRef.current.filter((section) => section.id !== sectionId);
      commitTemplates(remainingTemplates);
      setSectionContents((prev) => {
        const next = { ...prev };
        delete next[sectionId];
        return next;
      });

      if (selectedSectionId === sectionId) {
        setSelectedSectionId(remainingTemplates[0]?.id || "");
      }
    },
    [commitTemplates, selectedSectionId]
  );

  const handleUploadDataFile = useCallback(
    async (file: File | null) => {
      if (!file || !workspace?.id) return;
      setUploadingData(true);
      setBuildMessage("");
      onStatusUpdate?.({
        statusText: "正在解析报告素材...",
        wordCount: 0,
        charCount: 0,
        progress: 10,
        isIndeterminate: true,
      });
      try {
        const payload = await uploadDataFile(API_BASE, workspace.id, file);
        const reusedExisting = Boolean((payload as any).reused_existing);
        setReportTitle(payload.report_title || reportTitle);
        setSectionContents({});
        const nextWorkspaceId = payload.workspace_id || payload.id || workspace.id;
        await syncWorkspace(nextWorkspaceId);
        onStatusUpdate?.({
          statusText: reusedExisting
            ? `已加载资源库中的主数据，识别到 ${payload.question_count || 0} 个问题`
            : `素材解析完成，识别到 ${payload.question_count || 0} 个问题`,
          wordCount: 0,
          charCount: payload.data_file?.text_length || 0,
          progress: 100,
          isIndeterminate: false,
        });
      } catch (error: any) {
        setWorkspaceError(error.message || "素材上传失败");
      } finally {
        setUploadingData(false);
      }
    },
    [API_BASE, onStatusUpdate, reportTitle, syncWorkspace, workspace?.id]
  );

  const handleUploadQuestionnaires = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0 || !workspace?.id) return;
      setUploadingQuestionnairesState(true);
      try {
        await uploadQuestionnaires(API_BASE, workspace.id, Array.from(files));
        await syncWorkspace(workspace.id);
      } catch (error: any) {
        setWorkspaceError(error.message || "问卷上传失败");
      } finally {
        setUploadingQuestionnairesState(false);
      }
    },
    [API_BASE, syncWorkspace, workspace?.id]
  );

  const handleOpenDataFileLocation = useCallback(async () => {
    setWorkspaceError("");
    setBuildMessage("");

    if (!dataFileFolderPath) {
      setWorkspaceError("当前还没有可打开的主数据文件存放位置");
      return;
    }

    try {
      const opened = await window.electronAPI?.openFile(dataFileFolderPath);
      if (!opened) {
        setWorkspaceError("打开主数据文件存放位置失败");
        return;
      }
      setBuildMessage(`已打开主数据文件存放位置：${dataFileFolderPath}`);
    } catch (error: any) {
      setWorkspaceError(error?.message || "打开主数据文件存放位置失败");
    }
  }, [dataFileFolderPath]);

  const refreshGalleryItems = useCallback(
    async (assetType: "cover" | "background") => {
      setLoadingGallery(true);
      try {
        const items = await listGalleryAssets(API_BASE, assetType);
        setGalleryItems(items);
      } catch (error: any) {
        setWorkspaceError(error.message || "加载图库失败");
      } finally {
        setLoadingGallery(false);
      }
    },
    [API_BASE]
  );

  const openAssetGallery = useCallback(
    async (assetType: "cover" | "background") => {
      setGalleryAssetType(assetType);
      setShowGallery(true);
      setWorkspaceError("");
      await refreshGalleryItems(assetType);
    },
    [refreshGalleryItems]
  );

  const handleAddGalleryItems = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0) return;
      setAddingGalleryItems(true);
      setWorkspaceError("");
      try {
        const items = await addGalleryAssets(API_BASE, galleryAssetType, Array.from(files));
        setGalleryItems(items);
      } catch (error: any) {
        setWorkspaceError(error.message || "添加图库图片失败");
      } finally {
        setAddingGalleryItems(false);
        if (galleryUploadInputRef.current) galleryUploadInputRef.current.value = "";
      }
    },
    [API_BASE, galleryAssetType]
  );

  const handleSelectGalleryItem = useCallback(
    async (storedName: string) => {
      if (!workspace?.id) return;
      setSelectingGalleryItem(storedName);
      setWorkspaceError("");
      setBuildMessage("");
      try {
        await selectGalleryAsset(API_BASE, workspace.id, galleryAssetType, storedName);
        await syncWorkspace(workspace.id);
        setShowGallery(false);
      } catch (error: any) {
        setWorkspaceError(error.message || "选择图库图片失败");
      } finally {
        setSelectingGalleryItem("");
      }
    },
    [API_BASE, galleryAssetType, syncWorkspace, workspace?.id]
  );

  const handleDeleteGalleryItem = useCallback(
    async (storedName: string) => {
      setRemovingGalleryItem(storedName);
      setWorkspaceError("");
      try {
        const items = await deleteGalleryAsset(API_BASE, galleryAssetType, storedName);
        setGalleryItems(items);
      } catch (error: any) {
        setWorkspaceError(error.message || "移除图库图片失败");
      } finally {
        setRemovingGalleryItem("");
      }
    },
    [API_BASE, galleryAssetType]
  );

  const handleRemoveAsset = useCallback(
    async (assetType: "cover" | "background") => {
      if (!workspace?.id) return;
      setWorkspaceError("");
      setBuildMessage("");
      try {
        await removeReportAsset(API_BASE, workspace.id, assetType);
        await syncWorkspace(workspace.id);
      } catch (error: any) {
        setWorkspaceError(error.message || `移除${assetType === "cover" ? "封面图" : "底图"}失败`);
      }
    },
    [API_BASE, syncWorkspace, workspace?.id]
  );

  const handleSaveTemplates = useCallback(async () => {
    setSavingTemplatesState(true);
    try {
      const saved = await saveReportTemplates(API_BASE, templatesRef.current);
      commitTemplates(saved);
      setBuildMessage("章节模板已保存");
    } catch (error: any) {
      setWorkspaceError(error.message || "模板保存失败");
    } finally {
      setSavingTemplatesState(false);
    }
  }, [API_BASE, commitTemplates]);

  const persistTemplatesForGeneration = useCallback(async () => {
    const saved = await saveReportTemplates(API_BASE, templatesRef.current);
    commitTemplates(saved);
    return saved;
  }, [API_BASE, commitTemplates]);

  const generateSection = useCallback(
    async (section: ReportSectionTemplate) => {
      if (!workspace?.id) return;
      setGeneratingSectionId(section.id);
      setSelectedSectionId(section.id);
      setWorkspaceError("");
      setBuildMessage("");
      let previewText = "";
      let finalText = "";
      let chunkCount = 0;
      const streamStartedAt = Date.now();
      let isFinalPhase = false;
      onStatusUpdate?.({
        statusText: `正在生成：${section.title}`,
        wordCount: 0,
        charCount: 0,
        progress: 15,
        isIndeterminate: true,
      });

      try {
        await persistTemplatesForGeneration();
        const response = await fetch(
          `${API_BASE}/report-studio/workspaces/${workspace.id}/sections/${section.id}/generate`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              report_title: reportTitle,
              max_tokens: maxTokens,
              search_engine: searchEngine,
              vllm_url: vllmUrl || undefined,
              model: model || undefined,
              reasoning_depth: reasoningDepth,
              temperature,
              top_p: topP,
              use_data: useData,
              insert_charts: insertCharts,
            }),
          }
        );

        if (!response.ok) {
          const error = await response.json().catch(() => ({}));
          throw new Error(error.detail || `HTTP ${response.status}`);
        }

        const reader = response.body?.getReader();
        const decoder = new TextDecoder();
        let controlBuffer = "";

        const handleControlMessage = (line: string) => {
          if (line.startsWith(REPORT_STREAM_PHASE_MARKER)) {
            try {
              const payload = JSON.parse(line.slice(REPORT_STREAM_PHASE_MARKER.length));
              if (payload?.type === "report_stream") {
                isFinalPhase = payload.phase === "final";
                if (payload.replace) {
                  finalText = "";
                  setSectionContents((prev) => ({ ...prev, [section.id]: "" }));
                }
              }
            } catch {}
            return true;
          }

          if (!line.startsWith(REPORT_STREAM_STATUS_MARKER)) return false;
          try {
            const payload = JSON.parse(line.slice(REPORT_STREAM_STATUS_MARKER.length));
            const currentLength = (isFinalPhase ? finalText : previewText).length;
            if (payload?.type === "web_research_status") {
              onStatusUpdate?.({
                statusText: payload.message || "正在联网补充资料...",
                wordCount: 0,
                charCount: currentLength,
                progress: 20,
                isIndeterminate: true,
              });
            } else if (payload?.type === "report_progress") {
              const stage = String(payload.stage || "");
              const stageProgress =
                stage === "planning"
                  ? 18
                  : stage === "research"
                    ? 22
                    : stage === "retry"
                      ? 28
                      : stage === "quality_check"
                        ? 82
                        : stage === "repairing"
                          ? 88
                          : stage === "finalizing"
                            ? 92
                            : stage === "persisting"
                              ? 96
                              : 35;
              onStatusUpdate?.({
                statusText: payload.message || "正在处理...",
                wordCount: Math.floor(currentLength / 4),
                charCount: currentLength,
                progress: stageProgress,
                isIndeterminate: true,
              });
            }
          } catch {}
          return true;
        };

        const extractContentFromStreamBuffer = (buffer: string) => {
          let remaining = buffer;
          let contentText = "";

          while (remaining) {
            const statusIndexCandidates = [
              remaining.indexOf(REPORT_STREAM_STATUS_MARKER),
              remaining.indexOf(REPORT_STREAM_PHASE_MARKER),
            ].filter((value) => value >= 0);
            const statusIndex =
              statusIndexCandidates.length > 0 ? Math.min(...statusIndexCandidates) : -1;

            if (statusIndex === -1) {
              const trailingPrefixLength = getTrailingStatusPrefixLength(remaining);
              if (trailingPrefixLength > 0) {
                contentText += remaining.slice(0, -trailingPrefixLength);
                remaining = remaining.slice(-trailingPrefixLength);
              } else {
                contentText += remaining;
                remaining = "";
              }
              break;
            }

            if (statusIndex > 0) {
              contentText += remaining.slice(0, statusIndex);
              remaining = remaining.slice(statusIndex);
              continue;
            }

            const lineEndIndex = remaining.indexOf("\n");
            if (lineEndIndex === -1) break;

            const line = remaining.slice(0, lineEndIndex);
            handleControlMessage(line);
            remaining = remaining.slice(lineEndIndex + 1);
          }

          return { contentText, remaining };
        };

        while (reader) {
          const { done, value } = await reader.read();
          if (done) break;
          const rawText = decoder.decode(value, { stream: true });
          if (!rawText) continue;

          controlBuffer += rawText;
          const parsed = extractContentFromStreamBuffer(controlBuffer);
          controlBuffer = parsed.remaining;
          const contentText = parsed.contentText;

          if (!contentText) continue;
          chunkCount += 1;
          if (isFinalPhase) {
            finalText += contentText;
            setSectionContents((prev) => ({ ...prev, [section.id]: finalText }));
          } else {
            previewText += contentText;
            setSectionContents((prev) => ({
              ...prev,
              [section.id]: buildStreamingPreviewContent(previewText),
            }));
          }
          const currentLength = (isFinalPhase ? finalText : previewText).length;
          onStatusUpdate?.({
            statusText:
              isFinalPhase ? `正在整理最终结果：${section.title}` : `正在生成：${section.title}`,
            wordCount: Math.floor(currentLength / 4),
            charCount: currentLength,
            progress: estimateStreamingProgress({
              charCount: currentLength,
              chunkCount,
              startedAt: streamStartedAt,
              minProgress: 18,
              maxProgress: 90,
            }),
            isIndeterminate: false,
          });
        }

        controlBuffer += decoder.decode();
        const finalParsed = extractContentFromStreamBuffer(controlBuffer);
        const trailingContent = finalParsed.remaining.startsWith(REPORT_STREAM_STATUS_MARKER)
          || finalParsed.remaining.startsWith(REPORT_STREAM_PHASE_MARKER)
          ? finalParsed.contentText
          : finalParsed.contentText + finalParsed.remaining;

        if (trailingContent) {
          if (isFinalPhase) {
            finalText += trailingContent;
            setSectionContents((prev) => ({ ...prev, [section.id]: finalText }));
          } else {
            previewText += trailingContent;
            setSectionContents((prev) => ({
              ...prev,
              [section.id]: buildStreamingPreviewContent(previewText),
            }));
          }
        }

        await syncWorkspace(workspace.id);
        setBuildMessage(`章节已自动保存：${section.title}`);
        const completedText = finalText || previewText;
        onStatusUpdate?.({
          statusText: `章节生成完成：${section.title}`,
          wordCount: Math.floor(completedText.length / 4),
          charCount: completedText.length,
          progress: 100,
          isIndeterminate: false,
        });
      } catch (error: any) {
        setWorkspaceError(error.message || `章节生成失败：${section.title}`);
      } finally {
        setGeneratingSectionId("");
      }
  }, [
    API_BASE,
    insertCharts,
    vllmUrl,
    maxTokens,
    onStatusUpdate,
    persistTemplatesForGeneration,
    reportTitle,
    searchEngine,
    sectionContents,
    syncWorkspace,
    useData,
    workspace,
  ]);

  const handleGenerateAll = useCallback(async () => {
    for (const section of enabledSections) {
      // eslint-disable-next-line no-await-in-loop
      await generateSection(section);
    }
  }, [enabledSections, generateSection]);

  const handleBuildReport = useCallback(async () => {
    if (!workspace?.id) return;
    if (appendQuestionnaire && !workspace.questionnaire_files?.length) {
      setWorkspaceError("已开启“问卷样本”，请先上传问卷文件后再导出报告");
      return;
    }
    setBuildingReport(true);
    setWorkspaceError("");
    setBuildMessage("");
    onStatusUpdate?.({
      statusText: "正在组装 Word 报告...",
      wordCount: 0,
      charCount: 0,
      progress: 15,
      isIndeterminate: true,
    });
    try {
      const sections = templates.map((section) => ({
        id: section.id,
        title: section.title,
        enabled: section.enabled,
        content: sectionContents[section.id] || workspace.sections?.[section.id]?.content || "",
      }));

      const response = await fetch(`${API_BASE}/report-studio/workspaces/${workspace.id}/build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          report_title: reportTitle,
          output_dir: reportPath || "",
          sections,
          append_questionnaires: appendQuestionnaire,
          questionnaire_horizontal: questionnaireHorizontal,
          insert_charts: insertCharts,
        }),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || `HTTP ${response.status}`);
      }

      const blob = await response.blob();
      const filename = parseFilenameFromDisposition(
        response.headers.get("Content-Disposition"),
        `${reportTitle || "调研分析报告"}.docx`
      );
      const savedPath = response.headers.get("X-Saved-Path");
      const url = window.URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      document.body.removeChild(anchor);
      window.URL.revokeObjectURL(url);

      setBuildMessage(savedPath ? `已导出并落盘：${savedPath}` : `已导出文件：${filename}`);
      onStatusUpdate?.({
        statusText: "报告导出完成",
        wordCount: 0,
        charCount: 0,
        progress: 100,
        isIndeterminate: false,
      });
    } catch (error: any) {
      setWorkspaceError(error.message || "报告导出失败");
    } finally {
      setBuildingReport(false);
    }
  }, [
    API_BASE,
    appendQuestionnaire,
    insertCharts,
    onStatusUpdate,
    questionnaireHorizontal,
    reportPath,
    reportTitle,
    sectionContents,
    templates,
    workspace,
  ]);

  const toggleChips = [
    {
      key: "useData",
      label: "使用原数据",
      checked: useData,
      onToggle: () => setUseData((prev) => !prev),
    },
    {
      key: "insertCharts",
      label: "插入图表",
      checked: insertCharts,
      onToggle: () => setInsertCharts((prev) => !prev),
    },
    {
      key: "questionnaireHorizontal",
      label: "样本横排",
      checked: questionnaireHorizontal,
      onToggle: () => setQuestionnaireHorizontal((prev) => !prev),
    },
    {
      key: "appendQuestionnaire",
      label: "问卷样本",
      checked: appendQuestionnaire,
      onToggle: () => setAppendQuestionnaire((prev) => !prev),
    },
  ];

  const getSectionSavedStatusText = useCallback(
    (sectionId: string) => {
      if (!workspace?.data_file) {
        return "未生成";
      }
      const savedContent = workspace.sections?.[sectionId]?.content || "";
      return savedContent.trim() ? "已生成" : "未生成";
    },
    [workspace?.data_file, workspace?.sections]
  );

  if (loading) {
    return (
      <div className="w-full h-full flex items-center justify-center text-gray-300">
        <Loader2 className="animate-spin mr-2" size={18} />
        正在初始化报告工作区...
      </div>
    );
  }

  return (
    <div className="report-studio-root w-full h-full flex gap-4 overflow-hidden">
      <aside
        className={`shrink-0 h-full overflow-hidden transition-all duration-300 ease-out ${
          collapsed ? "w-0 -translate-x-6 opacity-0" : "w-[320px] translate-x-0 opacity-100"
        }`}
      >
        <div className="report-studio-panel w-[320px] h-full flex flex-col gap-4 bg-white/5 backdrop-blur-md p-5 rounded-xl border border-white/10 shadow-xl overflow-hidden">
          <div className="report-studio-card min-h-0 flex-1 rounded-lg border border-white/10 bg-black/20 p-4 flex flex-col">
            <div className="flex items-center justify-between">
              <div>
                <div className="text-sm font-medium text-gray-200">章节模板列表</div>
                <div className="text-xs text-gray-500 mt-1"></div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={handleAddTemplate}
                  className="report-studio-icon-btn inline-flex h-9 w-9 items-center justify-center rounded-lg bg-white/10 hover:bg-white/15 text-gray-100 transition"
                  title="新增模板"
                  aria-label="新增模板"
                >
                  <Plus size={16} />
                </button>
                <button
                  onClick={handleSaveTemplates}
                  disabled={savingTemplates}
                  className="report-studio-icon-btn inline-flex h-9 w-9 items-center justify-center rounded-lg bg-white/10 hover:bg-white/15 text-gray-100 transition disabled:opacity-60"
                  title="保存模板"
                  aria-label="保存模板"
                >
                  {savingTemplates ? <Loader2 className="animate-spin" size={16} /> : <Save size={16} />}
                </button>
              </div>
            </div>

            <div className="mt-4 flex-1 overflow-auto space-y-2 pr-1">
              {templates.map((section) => {
                const sectionIndex = templates.findIndex((item) => item.id === section.id);
                const savedStatusText = getSectionSavedStatusText(section.id);
                const savedStatusClassName = workspace?.sections?.[section.id]?.content?.trim()
                  ? "text-emerald-300"
                  : "text-gray-500";
                return (
                  <SortableSectionCard
                    key={section.id}
                    section={section}
                    selected={selectedSectionId === section.id}
                    canMoveUp={sectionIndex > 0}
                    canMoveDown={sectionIndex < templates.length - 1}
                    cardRef={(node) => {
                      templateCardRefs.current[section.id] = node;
                    }}
                    savedStatusText={savedStatusText}
                    savedStatusClassName={savedStatusClassName}
                    onSelect={() => setSelectedSectionId(section.id)}
                    onToggleEnabled={() => updateTemplateField(section.id, "enabled", !section.enabled)}
                    onMoveUp={() => moveTemplateByStep(section.id, "up")}
                    onMoveDown={() => moveTemplateByStep(section.id, "down")}
                    onDelete={() => handleDeleteTemplate(section.id)}
                  />
                );
              })}
            </div>
          </div>

          <div className="report-studio-card min-h-0 flex-1 rounded-lg border border-white/10 bg-black/20 p-4 flex flex-col">
            <div className="flex items-center gap-2 text-gray-200 text-sm font-medium">
              <ImageIcon size={16} />
              封面与底图
            </div>
            <div className="mt-4 grid grid-cols-1 gap-4 flex-1 min-h-0 overflow-auto pr-1">
              <div className="space-y-3">
                <div className="text-xs text-gray-400">封面</div>
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => openAssetGallery("cover")}
                  onContextMenu={(event) => {
                    event.preventDefault();
                    if (workspace?.cover_image?.path) {
                      handleRemoveAsset("cover");
                    }
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      openAssetGallery("cover");
                    }
                  }}
                  className="report-studio-asset-tile h-40 rounded-lg border border-white/10 bg-white/5 overflow-hidden cursor-pointer hover:border-purple-400/40 hover:bg-white/10 transition outline-none focus:border-purple-400/60"
                  title={workspace?.cover_image?.path ? "左键打开封面图库，右键移除当前封面图" : "左键打开封面图库"}
                >
                  {workspace?.cover_image?.path ? (
                    <img
                      src={getPreviewUrl(API_BASE, workspace.cover_image.preview_url, workspace.cover_image.path)}
                      alt="封面图预览"
                      className="w-full h-full object-cover pointer-events-none"
                    />
                  ) : (
                    <div className="report-studio-asset-empty w-full h-full flex flex-col items-center justify-center text-xs text-gray-500 gap-2 pointer-events-none">
                      <ImageIcon size={18} />
                      未选择封面图
                    </div>
                  )}
                </div>
              </div>

              <div className="space-y-3">
                <div className="text-xs text-gray-400">底图</div>
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => openAssetGallery("background")}
                  onContextMenu={(event) => {
                    event.preventDefault();
                    if (workspace?.background_image?.path) {
                      handleRemoveAsset("background");
                    }
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      openAssetGallery("background");
                    }
                  }}
                  className="report-studio-asset-tile h-40 rounded-lg border border-white/10 bg-white/5 overflow-hidden cursor-pointer hover:border-purple-400/40 hover:bg-white/10 transition outline-none focus:border-purple-400/60"
                  title={workspace?.background_image?.path ? "左键打开底图库，右键移除当前底图" : "左键打开底图库"}
                >
                  {workspace?.background_image?.path ? (
                    <img
                      src={getPreviewUrl(
                        API_BASE,
                        workspace.background_image.preview_url,
                        workspace.background_image.path
                      )}
                      alt="底图预览"
                      className="w-full h-full object-cover pointer-events-none"
                    />
                  ) : (
                    <div className="report-studio-asset-empty w-full h-full flex flex-col items-center justify-center text-xs text-gray-500 gap-2 pointer-events-none">
                      <ImageIcon size={18} />
                      未选择底图
                    </div>
                  )}
                </div>
              </div>
            </div>
            <div className="text-xs text-gray-500 leading-5">
              左键点击图片打开对应图库，右键点击图片移除当前已选图片。
            </div>
          </div>
        </div>
      </aside>

      <div className="report-studio-panel flex-1 min-w-0 flex flex-col gap-4 bg-white/5 backdrop-blur-md p-5 rounded-xl border border-white/10 h-full shadow-xl overflow-hidden">
        <div className="report-studio-toolbar flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-3">
              <div className="report-studio-chip-group flex flex-wrap items-center gap-1 rounded-lg p-1">
                {toggleChips.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    onClick={item.onToggle}
                    className={`report-studio-chip inline-flex items-center justify-center rounded-md px-4 py-1.5 text-sm transition ${
                      item.checked
                        ? "report-studio-chip--active"
                        : ""
                    }`}
                    title={item.label}
                    aria-pressed={item.checked}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
         
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handleGenerateAll}
              disabled={(useData && !workspace?.data_file) || !!generatingSectionId}
              className="report-studio-primary-btn inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-gradient-to-r from-purple-600 to-blue-600 text-white disabled:opacity-60"
            >
              {generatingSectionId ? <Loader2 className="animate-spin" size={16} /> : <Sparkles size={16} />}
              生成全部章节
            </button>
            <button
              onClick={handleBuildReport}
              disabled={buildingReport || enabledSections.length === 0}
              className="report-studio-primary-btn report-studio-primary-btn--export inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-gradient-to-r from-emerald-600 to-green-600 text-white disabled:opacity-60"
            >
              {buildingReport ? <Loader2 className="animate-spin" size={16} /> : <Download size={16} />}
              导出 Word
            </button>
          </div>
        </div>

        <div className="report-studio-summary-grid grid grid-cols-1 xl:grid-cols-[minmax(240px,1fr)_minmax(240px,1fr)_minmax(240px,1fr)] gap-4">
          <div className="report-studio-card rounded-lg border border-white/10 bg-black/20 p-4 space-y-3">
            <div className="flex items-center gap-2 text-gray-200 text-sm font-medium">
              <FileText size={16} />
              主数据文件
            </div>
            <label className="block">
              <input
                type="file"
                className="hidden"
                accept=".pdf,.docx,.txt,.xlsx,.xls"
                onChange={(event) => handleUploadDataFile(event.target.files?.[0] || null)}
              />
              <span className="report-studio-upload-btn inline-flex w-full items-center justify-center gap-2 px-3 py-2 rounded-lg bg-purple-600/70 hover:bg-purple-600 text-white cursor-pointer">
                {uploadingData ? <Loader2 className="animate-spin" size={16} /> : <Upload size={16} />}
                上传主数据文件
              </span>
            </label>
            <div className="text-xs text-gray-400 leading-5">
              {workspace?.data_file
                ? `已上传：${workspace.data_file.original_name} · 识别文本 ${workspace.data_file.text_length} 字`
                : useData
                  ? "支持 PDF、DOCX、TXT、XLSX"
                  : "已关闭“使用原数据”，可不上传素材文件"}
            </div>
            <div className="text-xs text-gray-500 leading-5">
              图表提取：{workspace?.charts?.length || 0} 张
              {" · "}
              问题识别：{workspace?.data_file?.question_count || 0} 个
            </div>
            <div className="flex items-center justify-end pt-1">
              <button
                type="button"
                onClick={handleOpenDataFileLocation}
                disabled={!dataFileFolderPath}
                className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-gray-300 border border-white/10 bg-white/5 hover:bg-white/10 hover:text-gray-100 transition disabled:cursor-not-allowed disabled:opacity-40"
                title={dataFileFolderPath ? "打开主数据文件存放位置" : "请先上传主数据文件"}
              >
                <FolderOpen size={14} />
                打开位置
              </button>
            </div>
          </div>

          <div className="report-studio-card rounded-lg border border-white/10 bg-black/20 p-4 space-y-3">
            <div className="flex items-center gap-2 text-gray-200 text-sm font-medium">
              <FileText size={16} />
              问卷样本
            </div>
            <label className="block">
              <input
                type="file"
                multiple
                className="hidden"
                accept=".pdf,.docx,.txt"
                onChange={(event) => handleUploadQuestionnaires(event.target.files)}
              />
              <span className="report-studio-questionnaire-upload-btn inline-flex w-full items-center justify-center gap-2 px-3 py-2 rounded-lg cursor-pointer transition">
                {uploadingQuestionnairesState ? (
                  <Loader2 className="animate-spin" size={16} />
                ) : (
                  <Upload size={16} />
                )}
                上传问卷样本
              </span>
            </label>
            <div className="text-xs text-gray-400 leading-5">
              支持分批累计上传，重新上传主数据后会自动清空旧样本。当前已上传 {workspace?.questionnaire_files?.length || 0} 个问卷文件，
              {appendQuestionnaire ? "导出时会附在报告末尾" : "当前未启用附加到报告"}
            </div>
          </div>

          <div className="report-studio-card rounded-lg border border-white/10 bg-black/20 p-4 space-y-3">
            <div className="flex items-center gap-2 text-gray-200 text-sm font-medium">
              <FileText size={16} />
              报告标题
            </div>
            <div>
              <input
                value={reportTitle}
                onChange={(event) => setReportTitle(event.target.value)}
                className="report-studio-input w-full px-3 py-2 bg-white/5 border border-white/10 rounded-lg text-gray-100 outline-none focus:border-purple-500"
                placeholder="请输入报告标题"
              />
            </div>
            <div className="text-xs text-gray-500 leading-5">
              用于章节生成上下文和最终导出的 Word 文件标题。
            </div>
          </div>
        </div>

        {workspaceError && (
          <div className="report-studio-alert report-studio-alert--error rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
            {workspaceError}
          </div>
        )}
        {buildMessage && (
          <div className="report-studio-alert report-studio-alert--success rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
            {buildMessage}
          </div>
        )}

        {selectedSection ? (
          <div className="grid grid-cols-[380px_1fr] gap-4 min-h-0 flex-1 overflow-hidden">
            <div className="report-studio-card rounded-xl border border-white/10 bg-black/20 p-4 flex flex-col gap-4 min-h-0 overflow-hidden">
              <div className="space-y-3 min-h-0 flex-1 overflow-auto pr-2">
                <div>
                  <div className="text-xs text-gray-400 mb-1">章节标题</div>
                  <input
                    value={selectedSection.title}
                    onChange={(event) => updateTemplateField(selectedSection.id, "title", event.target.value)}
                    className="report-studio-input w-full px-3 py-2 bg-white/5 border border-white/10 rounded-lg text-gray-100 outline-none focus:border-purple-500"
                  />
                </div>
                <div>
                  <div className="text-xs text-gray-400 mb-1">章节说明</div>
                  <textarea
                    value={selectedSection.description}
                    onChange={(event) =>
                      updateTemplateField(selectedSection.id, "description", event.target.value)
                    }
                    className="report-studio-input w-full min-h-[90px] px-3 py-2 bg-white/5 border border-white/10 rounded-lg text-gray-100 outline-none resize-none focus:border-purple-500"
                  />
                </div>
                <div>
                  <div className="text-xs text-gray-400 mb-1">提示词模板</div>
                  <textarea
                    value={selectedSection.prompt_template}
                    onChange={(event) =>
                      updateTemplateField(selectedSection.id, "prompt_template", event.target.value)
                    }
                    className="report-studio-input w-full min-h-[260px] px-3 py-2 pr-4 bg-white/5 border border-white/10 rounded-lg text-gray-100 outline-none resize-none overflow-y-auto overflow-x-hidden [scrollbar-gutter:stable] focus:border-purple-500"
                  />
                </div>
              </div>
            </div>

            <div className="report-studio-card rounded-xl border border-white/10 bg-black/20 p-4 flex flex-col gap-4 min-h-0 min-w-0 overflow-hidden">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="text-base font-medium text-gray-100">{selectedSection.title}</div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => generateSection(selectedSection)}
                    disabled={(useData && !workspace?.data_file) || !!generatingSectionId || !selectedSection.enabled}
                    className="report-studio-primary-btn inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-purple-600/80 hover:bg-purple-600 text-white disabled:opacity-60"
                  >
                    {generatingSectionId === selectedSection.id ? (
                      <Loader2 className="animate-spin" size={16} />
                    ) : (
                      <Sparkles size={16} />
                    )}
                    生成章节
                  </button>
                </div>
              </div>

              <textarea
                ref={sectionPreviewRef}
                value={sectionContents[selectedSection.id] || ""}
                onChange={(event) =>
                  setSectionContents((prev) => ({ ...prev, [selectedSection.id]: event.target.value }))
                }
                className="report-studio-input flex-1 min-h-0 px-4 py-3 bg-white/5 border border-white/10 rounded-lg text-gray-100 outline-none resize-none focus:border-purple-500 leading-7"
                placeholder="章节生成内容会显示在这里，也可以手动补充或修改..."
              />
            </div>
          </div>
        ) : (
          <div className="report-studio-empty-state flex-1 flex items-center justify-center text-gray-500">
            当前没有可用章节模板。
          </div>
        )}
      </div>

      {showGallery && (
        <div className="report-studio-gallery-backdrop fixed inset-0 z-[90] bg-black/70 backdrop-blur-sm flex items-center justify-center p-6">
          <div className="report-studio-gallery-modal w-full max-w-6xl h-[78vh] rounded-2xl border border-white/10 bg-[#17171c]/95 shadow-2xl flex flex-col overflow-hidden">
            <div className="flex items-center justify-between gap-4 px-6 py-4 border-b border-white/10">
              <div className="report-studio-gallery-copy">
                <div className="report-studio-gallery-title text-lg font-semibold text-gray-100">
                  {galleryAssetType === "cover" ? "封面图库" : "底图库"}
                </div>
                <div className="report-studio-gallery-help text-xs text-gray-400 mt-1">已添加进图库的文件会自动保存，原图可以删除</div>
              </div>
              <div className="flex items-center gap-2">
                <input
                  ref={galleryUploadInputRef}
                  type="file"
                  multiple
                  accept="image/png,image/jpeg,image/jpg,image/webp,image/bmp,image/gif"
                  className="hidden"
                  onChange={(event) => handleAddGalleryItems(event.target.files)}
                />
                <button
                  type="button"
                  onClick={() => galleryUploadInputRef.current?.click()}
                  className="report-studio-primary-btn inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-purple-600/80 hover:bg-purple-600 text-white"
                >
                  {addingGalleryItems ? <Loader2 className="animate-spin" size={16} /> : <Upload size={16} />}
                  添加图片到库
                </button>
                <button
                  type="button"
                  onClick={() => setShowGallery(false)}
                  className="report-studio-secondary-btn inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-white/10 hover:bg-white/15 text-gray-100"
                >
                  关闭
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-auto p-6">
              {loadingGallery ? (
                <div className="h-full flex items-center justify-center text-gray-400 gap-2">
                  <Loader2 className="animate-spin" size={18} />
                  正在加载图库...
                </div>
              ) : galleryItems.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center text-gray-500 gap-2">
                  <div className="text-lg text-gray-300">图库为空</div>
                  <div className="text-sm">点击右上角“添加图片到库”后即可选择。</div>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
                  {galleryItems.map((item) => (
                    <div
                      key={item.stored_name}
                      className="report-studio-gallery-card rounded-xl border border-white/10 bg-white/5 p-4 flex flex-col gap-3"
                    >
                      <div className="h-56 rounded-lg overflow-hidden bg-black/20 border border-white/10">
                        <img
                          src={getPreviewUrl(API_BASE, item.preview_url, item.path)}
                          alt={item.original_name}
                          className="w-full h-full object-contain"
                        />
                      </div>
                      <div className="text-sm text-gray-200 break-all line-clamp-2">{item.original_name}</div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleSelectGalleryItem(item.stored_name)}
                          disabled={selectingGalleryItem === item.stored_name}
                          className="report-studio-primary-btn inline-flex flex-1 items-center justify-center gap-2 px-3 py-2 rounded-lg bg-purple-600/80 hover:bg-purple-600 text-white disabled:opacity-60"
                        >
                          {selectingGalleryItem === item.stored_name ? (
                            <Loader2 className="animate-spin" size={16} />
                          ) : (
                            <ImageIcon size={16} />
                          )}
                          选择
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteGalleryItem(item.stored_name)}
                          disabled={removingGalleryItem === item.stored_name}
                          className="report-studio-secondary-btn inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-white/10 hover:bg-red-500/15 text-gray-200 disabled:opacity-60"
                        >
                          {removingGalleryItem === item.stored_name ? (
                            <Loader2 className="animate-spin" size={16} />
                          ) : (
                            <Trash2 size={16} />
                          )}
                          移除
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
