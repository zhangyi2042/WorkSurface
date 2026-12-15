"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  BarChart3,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FolderOpen,
  Loader2,
  RefreshCw,
} from "lucide-react";

export interface DataReportStudioProps {
  API_BASE: string;
  collapsed?: boolean;
  onStatusUpdate?: (status: {
    statusText: string;
    wordCount: number;
    charCount: number;
    progress: number;
    isIndeterminate: boolean;
  }) => void;
}

interface TemplateMeta {
  id: string;
  name: string;
  subtitle: string;
  color: string;
  cover_title: string;
}

interface ScannedFile {
  name: string;
  path?: string;
  rows: number;
  error?: string;
}

interface AnalysisDistributionItem {
  label: string;
  count: number;
  percent: number;
}

interface AnalysisSeriesItem {
  label: string;
  count: number;
  date?: string;
}

interface AnalysisMeta {
  report_title: string;
  project_name: string;
  product: string;
  subject: string;
  source: string;
  period_text: string;
}

interface AnalysisResult {
  dir: string;
  template: string;
  template_name: string;
  mode?: "visit" | "survey";
  native_mode?: "visit" | "survey";
  files: ScannedFile[];
  total_files: number;
  total: number;
  valid: number;
  invalid: number;
  efficiency: number;
  date_start: string;
  date_end: string;
  span_days: number;
  specialist_count: number;
  distribution: AnalysisDistributionItem[];
  weekly: AnalysisSeriesItem[];
  daily: AnalysisSeriesItem[];
  narratives: {
    distribution: string[];
    weekly: string[];
    daily: string[];
  };
  meta: AnalysisMeta;
}

const FALLBACK_TEMPLATES: TemplateMeta[] = [
  { id: "guanan", name: "冠安祺楚", subtitle: "红 · 任务完成量核定", color: "#C0392B", cover_title: "任务完成量核定报告" },
  { id: "shuyi", name: "书弈", subtitle: "绿 · 任务成果汇报", color: "#1F7A4D", cover_title: "任务成果报告" },
  { id: "fumingchi", name: "富明驰", subtitle: "默认 · 工作量结论", color: "#2F80ED", cover_title: "工作量结论报告" },
  { id: "yuguo", name: "榆果", subtitle: "蓝 · 项目运营简报", color: "#4A9FD8", cover_title: "项目运营简报" },
];

const readJsonSafely = async (response: Response) => {
  try {
    return await response.json();
  } catch {
    return null;
  }
};

const ensureOk = async (response: Response) => {
  if (response.ok) return response;
  const error = await readJsonSafely(response);
  throw new Error(error?.detail || error?.message || `HTTP ${response.status}`);
};

export default function DataReportStudio({ API_BASE, onStatusUpdate }: DataReportStudioProps) {
  const [dataDir, setDataDir] = useState("");
  const [files, setFiles] = useState<ScannedFile[]>([]);
  const [templates, setTemplates] = useState<TemplateMeta[]>(FALLBACK_TEMPLATES);
  const [templateId, setTemplateId] = useState("fumingchi");
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [dataType, setDataType] = useState<"visit" | "survey">("visit");
  const [respondent, setRespondent] = useState<"大众" | "患者" | "医生">("大众");
  const [overrides, setOverrides] = useState({ subject: "", project_name: "", product: "", source: "" });
  const [isScanning, setIsScanning] = useState(false);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [error, setError] = useState("");
  const metaEditedRef = useRef(false);
  const dataTypeTouchedRef = useRef(false);

  const selectedTemplate = useMemo(
    () => templates.find((item) => item.id === templateId) ?? templates[0],
    [templateId, templates],
  );

  const reportStatus = useCallback(
    (statusText: string, progress = 0, isIndeterminate = false) => {
      onStatusUpdate?.({
        statusText,
        wordCount: 0,
        charCount: 0,
        progress,
        isIndeterminate,
      });
    },
    [onStatusUpdate],
  );

  useEffect(() => {
    let cancelled = false;
    const loadTemplates = async () => {
      try {
        const response = await ensureOk(await fetch(`${API_BASE}/data-report/templates`));
        const payload = await response.json();
        if (!cancelled && Array.isArray(payload?.items) && payload.items.length) {
          setTemplates(payload.items);
        }
      } catch {
        // 后端未启动时使用内置模板元数据
      }
    };
    void loadTemplates();
    return () => {
      cancelled = true;
    };
  }, [API_BASE]);

  const applyAnalysisMeta = useCallback((result: AnalysisResult) => {
    if (!metaEditedRef.current) {
      setOverrides({
        subject: result.meta?.subject ?? "",
        project_name: result.meta?.project_name ?? "",
        product: result.meta?.product ?? "",
        source: result.meta?.source ?? "",
      });
    }
  }, []);

  const analyze = useCallback(
    async (path: string, template: string, type: "auto" | "visit" | "survey", respondentType: string) => {
      if (!path.trim()) return;
      setIsAnalyzing(true);
      setError("");
      reportStatus("正在分析问卷数据…", 30, true);
      try {
        const response = await ensureOk(
          await fetch(`${API_BASE}/data-report/analyze`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              path,
              template,
              data_type: type,
              respondent_type: respondentType,
            }),
          }),
        );
        const result = (await response.json()) as AnalysisResult;
        setAnalysis(result);
        if (!dataTypeTouchedRef.current) {
          setDataType(result.native_mode === "survey" ? "survey" : "visit");
        }
        applyAnalysisMeta(result);
        const unit = result.mode === "survey" ? "问卷" : "拜访";
        reportStatus(`分析完成，共 ${result.total} ${unit}`, 100, false);
      } catch (err) {
        const message = err instanceof Error ? err.message : "分析问卷数据失败";
        setAnalysis(null);
        setError(message);
        reportStatus(message, 0, false);
      } finally {
        setIsAnalyzing(false);
      }
    },
    [API_BASE, applyAnalysisMeta, reportStatus],
  );

  const scan = useCallback(
    async (path: string) => {
      const target = path.trim();
      if (!target) {
        setError("请先选择原始问卷报告数据存放路径");
        return;
      }
      setIsScanning(true);
      setError("");
      reportStatus("正在读取数据目录…", 15, true);
      try {
        const response = await ensureOk(
          await fetch(`${API_BASE}/data-report/scan`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: target }),
          }),
        );
        const result = await response.json();
        setFiles(Array.isArray(result?.files) ? result.files : []);
        if (!result?.total_files) {
          setError("该目录下未找到 Excel 或 CSV 数据文件");
          setAnalysis(null);
          return;
        }
        await analyze(
          target,
          templateId,
          dataTypeTouchedRef.current ? dataType : "auto",
          respondent,
        );
      } catch (err) {
        const message = err instanceof Error ? err.message : "读取数据目录失败";
        setFiles([]);
        setAnalysis(null);
        setError(message);
        reportStatus(message, 0, false);
      } finally {
        setIsScanning(false);
      }
    },
    [API_BASE, analyze, dataType, reportStatus, respondent, templateId],
  );

  const handleSelectFolder = useCallback(async () => {
    const electronAPI = (window as any).electronAPI;
    const selected = await electronAPI?.selectFolder?.("report");
    if (typeof selected === "string" && selected) {
      setDataDir(selected);
      metaEditedRef.current = false;
      dataTypeTouchedRef.current = false;
      await scan(selected);
    }
  }, [scan]);

  const handleTypeChange = useCallback(
    (next: "visit" | "survey") => {
      dataTypeTouchedRef.current = true;
      setDataType(next);
      if (analysis && dataDir.trim()) {
        void analyze(dataDir, templateId, next, respondent);
      }
    },
    [analysis, analyze, dataDir, respondent, templateId],
  );

  const handleRespondentChange = useCallback(
    (next: "大众" | "患者" | "医生") => {
      setRespondent(next);
      if (analysis && dataDir.trim()) {
        void analyze(dataDir, templateId, "survey", next);
      }
    },
    [analysis, analyze, dataDir, templateId],
  );

  const handleGenerate = useCallback(async () => {
    if (!dataDir.trim()) {
      setError("请先选择原始问卷报告数据存放路径");
      return;
    }
    setIsExporting(true);
    setError("");
    reportStatus("正在生成 PDF 报告…", 40, true);
    try {
      const response = await ensureOk(
        await fetch(`${API_BASE}/data-report/export`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            path: dataDir.trim(),
            template: templateId,
            data_type: dataType,
            respondent_type: respondent,
            meta: {
              subject: overrides.subject,
              project_name: overrides.project_name,
              product: overrides.product,
              source: overrides.source,
            },
          }),
        }),
      );
      const blob = await response.blob();
      const encodedName = response.headers.get("X-Report-Filename");
      const filename = encodedName
        ? decodeURIComponent(encodedName)
        : `${overrides.project_name || "问卷调研"}-数据报告.pdf`;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      document.body.removeChild(anchor);
      URL.revokeObjectURL(url);
      reportStatus("PDF 报告已生成", 100, false);
    } catch (err) {
      const message = err instanceof Error ? err.message : "生成 PDF 报告失败";
      setError(message);
      reportStatus(message, 0, false);
    } finally {
      setIsExporting(false);
    }
  }, [API_BASE, dataDir, dataType, overrides, reportStatus, respondent, templateId]);

  const templateColor = selectedTemplate?.color ?? "#2F80ED";
  const busy = isScanning || isAnalyzing || isExporting;
  const isSurvey = analysis?.mode === "survey";
  const subjectLabel =
    templateId === "guanan"
      ? "执行主体"
      : templateId === "shuyi"
        ? "服务机构"
        : templateId === "yuguo"
          ? "运营商"
          : "服务商";
  const specialistLabel = isSurvey ? "采集人" : "推广专员";
  const unitLabel = isSurvey ? "问卷" : "拜访";
  const trendLabel = isSurvey ? "调研" : "拜访";
  const distributionTitle = isSurvey ? "调研对象分布" : "拜访样本分布";
  const maxWeekly = Math.max(1, ...(analysis?.weekly ?? []).map((item) => item.count));
  const dailyPoints = useMemo(() => {
    const daily = analysis?.daily ?? [];
    if (!daily.length) return "";
    const max = Math.max(1, ...daily.map((item) => item.count));
    return daily
      .map((item, index) => {
        const x = daily.length === 1 ? 300 : (index / (daily.length - 1)) * 600;
        const y = 170 - (item.count / max) * 150;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  }, [analysis]);

  return (
    <div className="flex h-full w-full overflow-hidden">
      <div className="w-[340px] shrink-0 ui-panel border-r border-[color:var(--border)] h-full overflow-y-auto">
        <div className="p-4 space-y-4">
          <div className="flex items-center gap-2">
            <BarChart3 size={16} className="text-[color:var(--text-dim)]" />
            <div className="text-sm font-semibold ui-text">数据报告生成</div>
          </div>

          <div className="rounded-lg border border-[color:var(--border)] p-3 space-y-2">
            <div className="text-xs ui-text font-medium">原始问卷数据路径</div>
            <div className="flex items-center gap-2">
              <input
                value={dataDir}
                onChange={(event) => setDataDir(event.target.value)}
                placeholder="选择存放 Excel / CSV 的文件夹"
                className="min-w-0 flex-1 rounded-md border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-2 py-1.5 text-[11px] ui-text outline-none focus:border-[color:var(--accent)]"
              />
              <button
                type="button"
                onClick={handleSelectFolder}
                disabled={busy}
                className="shrink-0 rounded-md border border-[color:var(--border)] p-1.5 ui-text-muted hover:text-[color:var(--text)] hover:[background-color:var(--panel-hover)] disabled:opacity-50"
                title="选择文件夹"
              >
                <FolderOpen size={14} />
              </button>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  void scan(dataDir);
                }}
                disabled={busy || !dataDir.trim()}
                className="flex-1 rounded-md border border-[color:var(--border)] px-2 py-1.5 text-[11px] ui-text-muted hover:text-[color:var(--text)] hover:[background-color:var(--panel-hover)] disabled:opacity-50 flex items-center justify-center gap-1.5"
              >
                {isScanning ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                读取数据
              </button>
            </div>
            {files.length > 0 ? (
              <div className="space-y-1.5 pt-1">
                <div className="text-[10px] ui-text-dim">
                  已识别 {files.length} 个文件，共{" "}
                  {files.reduce((sum, file) => sum + (file.rows || 0), 0)} 条问卷记录
                </div>
                <div className="max-h-28 overflow-y-auto space-y-1">
                  {files.map((file) => (
                    <div key={file.path || file.name} className="flex items-center gap-1.5 text-[10px]">
                      <FileSpreadsheet size={11} className="shrink-0 text-[color:var(--text-dim)]" />
                      <span className="min-w-0 flex-1 truncate ui-text-muted" title={file.path || file.name}>
                        {file.name}
                      </span>
                      <span className="shrink-0 ui-text-dim">{file.error ? "读取失败" : `${file.rows} 条`}</span>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </div>

          <div className="rounded-lg border border-[color:var(--border)] p-3 space-y-2">
            <div className="text-xs ui-text font-medium">数据类型</div>
            <div className="grid grid-cols-2 gap-2">
              {(["visit", "survey"] as const).map((type) => {
                const active = dataType === type;
                return (
                  <button
                    key={type}
                    type="button"
                    onClick={() => handleTypeChange(type)}
                    disabled={busy}
                    className={`rounded-md border px-2 py-1.5 text-[11px] transition disabled:opacity-50 ${
                      active
                        ? "border-[color:var(--accent)] [background-color:var(--accent-soft)] text-[color:var(--accent)]"
                        : "border-[color:var(--border)] ui-text-muted hover:[background-color:var(--panel-hover)]"
                    }`}
                  >
                    {type === "visit" ? "拜访类" : "调研类"}
                  </button>
                );
              })}
            </div>
            {dataType === "survey" ? (
              <div className="space-y-1 pt-1">
                <div className="text-[10px] ui-text-dim">调研对象</div>
                <div className="grid grid-cols-3 gap-2">
                  {(["大众", "患者", "医生"] as const).map((item) => {
                    const active = respondent === item;
                    return (
                      <button
                        key={item}
                        type="button"
                        onClick={() => handleRespondentChange(item)}
                        disabled={busy}
                        className={`rounded-md border px-2 py-1.5 text-[11px] transition disabled:opacity-50 ${
                          active
                            ? "border-[color:var(--accent)] [background-color:var(--accent-soft)] text-[color:var(--accent)]"
                            : "border-[color:var(--border)] ui-text-muted hover:[background-color:var(--panel-hover)]"
                        }`}
                      >
                        {item}
                      </button>
                    );
                  })}
                </div>
                <div className="text-[10px] ui-text-dim">
                  调研报告的分布图将按所选对象显示为 100%。
                </div>
              </div>
            ) : (
              <div className="text-[10px] ui-text-dim">拜访报告使用拜访类统计文案与指标。</div>
            )}
          </div>

          <div className="rounded-lg border border-[color:var(--border)] p-3 space-y-2">
            <div className="text-xs ui-text font-medium">报告模板</div>
            <div className="grid grid-cols-2 gap-2">
              {templates.map((template) => {
                const active = template.id === templateId;
                return (
                  <button
                    key={template.id}
                    type="button"
                    onClick={() => setTemplateId(template.id)}
                    className={`rounded-lg border p-2 text-left transition ${
                      active
                        ? "border-[color:var(--accent)] [background-color:var(--accent-soft)]"
                        : "border-[color:var(--border)] hover:[background-color:var(--panel-hover)]"
                    }`}
                  >
                    <div className="flex items-center gap-1.5">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full"
                        style={{ backgroundColor: template.color }}
                      />
                      <span className="text-[11px] ui-text font-medium truncate">{template.name}</span>
                      {active ? <CheckCircle2 size={11} className="ml-auto shrink-0 text-[color:var(--accent)]" /> : null}
                    </div>
                    <div className="mt-1 text-[9px] ui-text-dim truncate">{template.subtitle}</div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-lg border border-[color:var(--border)] p-3 space-y-2">
            <div className="text-xs ui-text font-medium">报告信息</div>
            <label className="block space-y-1">
              <span className="text-[10px] ui-text-dim">{subjectLabel}</span>
              <input
                value={overrides.subject}
                onChange={(event) => {
                  metaEditedRef.current = true;
                  setOverrides((prev) => ({ ...prev, subject: event.target.value }));
                }}
                placeholder={`请填写${subjectLabel}`}
                className="w-full rounded-md border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-2 py-1.5 text-[11px] ui-text outline-none focus:border-[color:var(--accent)]"
              />
            </label>
            <label className="block space-y-1">
              <span className="text-[10px] ui-text-dim">项目名称</span>
              <input
                value={overrides.project_name}
                onChange={(event) => {
                  metaEditedRef.current = true;
                  setOverrides((prev) => ({ ...prev, project_name: event.target.value }));
                }}
                placeholder="默认取数据文件夹名称"
                className="w-full rounded-md border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-2 py-1.5 text-[11px] ui-text outline-none focus:border-[color:var(--accent)]"
              />
            </label>
            <label className="block space-y-1">
              <span className="text-[10px] ui-text-dim">产品名称</span>
              <input
                value={overrides.product}
                onChange={(event) => {
                  metaEditedRef.current = true;
                  setOverrides((prev) => ({ ...prev, product: event.target.value }));
                }}
                placeholder="默认取“通用名 / 产品名称”列"
                className="w-full rounded-md border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-2 py-1.5 text-[11px] ui-text outline-none focus:border-[color:var(--accent)]"
              />
            </label>
            <label className="block space-y-1">
              <span className="text-[10px] ui-text-dim">数据来源</span>
              <input
                value={overrides.source}
                onChange={(event) => {
                  metaEditedRef.current = true;
                  setOverrides((prev) => ({ ...prev, source: event.target.value }));
                }}
                placeholder="默认取“服务主体”"
                className="w-full rounded-md border border-[color:var(--border)] bg-[color:var(--panel-bg)] px-2 py-1.5 text-[11px] ui-text outline-none focus:border-[color:var(--accent)]"
              />
            </label>
            {analysis ? (
              <div className="text-[10px] ui-text-dim">
                统计区间：{analysis.date_start || "—"} ~ {analysis.date_end || "—"}
              </div>
            ) : null}
          </div>

          {error ? (
            <div className="flex items-start gap-2 rounded-lg border border-[color:var(--danger)] p-2 text-[11px] text-[color:var(--danger)]">
              <AlertCircle size={13} className="mt-0.5 shrink-0" />
              <span className="min-w-0 break-all">{error}</span>
            </div>
          ) : null}

          <button
            type="button"
            onClick={handleGenerate}
            disabled={busy || !dataDir.trim()}
            className="ui-btn-primary w-full rounded-lg px-3 py-2 text-sm flex items-center justify-center gap-2 disabled:opacity-50"
          >
            {isExporting ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
            生成 PDF 报告
          </button>

          <div className="text-[10px] ui-text-dim leading-relaxed">
            按所选模板还原封面与统计图表；分析文字由数据统计规则自动生成。
          </div>
        </div>
      </div>

      <div className="flex-1 h-full overflow-y-auto">
        <div className="p-6 space-y-5">
          {!analysis ? (
            <div className="h-full min-h-[420px] rounded-xl border border-dashed border-[color:var(--border)] flex flex-col items-center justify-center gap-2 text-center px-6">
              <BarChart3 size={28} className="text-[color:var(--text-dim)]" />
              <div className="text-sm ui-text-muted">选择原始问卷数据文件夹后开始分析</div>
              <div className="text-[11px] ui-text-dim">
                支持 .xlsx / .xlsm / .csv，自动汇总问卷量、有效率、样本分布与周/日趋势
              </div>
            </div>
          ) : (
            <>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-base font-semibold ui-text truncate">
                    {overrides.project_name || analysis.meta.project_name || "问卷调研数据报告"}
                  </div>
                  <div className="mt-1 text-[11px] ui-text-muted truncate">
                    {analysis.dir} · {analysis.total_files} 个文件
                  </div>
                </div>
                <span
                  className="shrink-0 rounded-md px-2 py-1 text-[10px] font-medium"
                  style={{ color: templateColor, backgroundColor: `${templateColor}14` }}
                >
                  {selectedTemplate?.name}模板
                </span>
              </div>

              <div className="grid grid-cols-4 gap-3">
                {[
                  { label: `${unitLabel}总数`, value: String(analysis.total) },
                  { label: `有效${unitLabel}`, value: String(analysis.valid) },
                  { label: `无效${unitLabel}`, value: String(analysis.invalid) },
                  { label: "有效率", value: `${analysis.efficiency.toFixed(1)}%` },
                ].map((item) => (
                  <div
                    key={item.label}
                    className="rounded-xl border border-[color:var(--border)] ui-panel-strong p-3"
                  >
                    <div className="text-[10px] ui-text-dim">{item.label}</div>
                    <div className="mt-1 text-xl font-semibold" style={{ color: templateColor }}>
                      {item.value}
                    </div>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="text-[11px] ui-text-muted">
                  统计区间：{analysis.date_start || "—"} ~ {analysis.date_end || "—"}
                </div>
                <div className="text-[11px] ui-text-muted text-right">
                  {specialistLabel} {analysis.specialist_count} 人 · 覆盖 {analysis.span_days} 天
                </div>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="rounded-xl border border-[color:var(--border)] ui-panel-strong p-4 space-y-3">
                  <div className="text-xs font-semibold ui-text">{distributionTitle}</div>
                  <div className="space-y-2">
                    {analysis.distribution.map((item, index) => (
                      <div key={item.label} className="space-y-1">
                        <div className="flex items-center justify-between text-[10px]">
                          <span className="ui-text-muted truncate">{item.label}</span>
                          <span className="ui-text-dim shrink-0">
                            {item.count} 份 · {item.percent.toFixed(2)}%
                          </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-[color:var(--panel-bg)] overflow-hidden">
                          <div
                            className="h-full rounded-full"
                            style={{
                              width: `${Math.max(2, item.percent)}%`,
                              backgroundColor: templateColor,
                              opacity: Math.max(0.35, 1 - index * 0.15),
                            }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="space-y-1 pt-1">
                    {analysis.narratives.distribution.map((line) => (
                      <div key={line} className="text-[11px] ui-text-muted leading-relaxed">
                        {line}
                      </div>
                    ))}
                  </div>
                </div>

                <div className="rounded-xl border border-[color:var(--border)] ui-panel-strong p-4 space-y-3">
                  <div className="text-xs font-semibold ui-text">周度{trendLabel}趋势</div>
                  <div className="flex h-28 items-end gap-2">
                    {analysis.weekly.map((item) => (
                      <div key={item.label} className="flex min-w-0 flex-1 flex-col items-center gap-1">
                        <div className="text-[9px] ui-text-dim">{item.count}</div>
                        <div className="flex w-full flex-1 items-end">
                          <div
                            className="w-full rounded-t"
                            style={{
                              height: `${Math.max(3, (item.count / maxWeekly) * 100)}%`,
                              backgroundColor: templateColor,
                              opacity: item.count === maxWeekly ? 1 : 0.7,
                            }}
                          />
                        </div>
                        <div className="w-full truncate text-center text-[9px] ui-text-dim">{item.label}</div>
                      </div>
                    ))}
                  </div>
                  <div className="space-y-1 pt-1">
                    {analysis.narratives.weekly.map((line) => (
                      <div key={line} className="text-[11px] ui-text-muted leading-relaxed">
                        {line}
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-[color:var(--border)] ui-panel-strong p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-semibold ui-text">日度{trendLabel}趋势</div>
                  <div className="text-[10px] ui-text-dim">共 {analysis.daily.length} 天</div>
                </div>
                <svg viewBox="0 0 600 180" className="h-32 w-full" preserveAspectRatio="none">
                  <line x1="0" y1="170" x2="600" y2="170" stroke="currentColor" strokeOpacity="0.12" strokeWidth="1" />
                  <line x1="0" y1="120" x2="600" y2="120" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" strokeDasharray="4 4" />
                  <line x1="0" y1="70" x2="600" y2="70" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" strokeDasharray="4 4" />
                  <line x1="0" y1="20" x2="600" y2="20" stroke="currentColor" strokeOpacity="0.08" strokeWidth="1" strokeDasharray="4 4" />
                  <polyline
                    points={dailyPoints}
                    fill="none"
                    stroke={templateColor}
                    strokeWidth="2"
                    strokeLinejoin="round"
                    strokeLinecap="round"
                  />
                </svg>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
