// app/page.tsx - 主页面（仅保留导航栏和布局）
"use client";
import { useState, useEffect, useRef, useCallback } from "react";
import { Settings, Minus, Square, X, PanelLeftClose, PanelLeftOpen, ChevronDown } from "lucide-react";

// 导入四个功能组件
import DocumentGenerator from "@/components/DocumentGenerator";
import MediaGenerator from "@/components/MediaGenerator";
import ReportGenerator from "@/components/ReportGenerator";
import DataReportStudio from "@/components/data-report-studio/DataReportStudio";
import StampGenerator from "@/components/StampGenerator";
import SmartChatModule from "@/components/smart-chat/SmartChatModule";
import StatusBar from "@/components/StatusBar";
import { RELEASE_RUNTIME } from "@/lib/releaseManifest";

const MAIN_PAGE_STATE_NAMESPACE = 'mainPage';
const APP_SETTINGS_CACHE_KEY = 'app-settings';
const DEFAULT_VLLM_URL = RELEASE_RUNTIME.vllmUrl;
const THEME_OPTIONS = [
  { value: 'purple', label: '靛紫', swatch: 'linear-gradient(135deg, rgb(168 85 247), rgb(99 102 241))' },
  { value: 'pink', label: '粉色', swatch: 'linear-gradient(135deg, rgb(244 114 182), rgb(236 72 153))' },
  { value: 'gray', label: '浅灰', swatch: 'linear-gradient(135deg, rgb(148 163 184), rgb(71 85 105))' },
  { value: 'beige', label: '棕黄', swatch: 'linear-gradient(135deg, rgb(251 191 36), rgb(217 119 6))' },
  { value: 'sky', label: '湛蓝', swatch: 'linear-gradient(135deg, rgb(56 189 248), rgb(59 130 246))' },
  { value: 'emerald', label: '翠绿', swatch: 'linear-gradient(135deg, rgb(52 211 153), rgb(13 148 136))' },
  { value: 'black', label: '纯黑', swatch: 'linear-gradient(135deg, rgb(39 39 42), rgb(9 9 11))' },
  { value: 'white', label: '暖白', swatch: 'linear-gradient(135deg, rgb(255 251 247), rgb(255 237 224))' },
] as const;
const REASONING_DEPTH_OPTIONS = [
  { value: 'off', label: '关闭推理' },
  { value: 'low', label: '轻度推理' },
  { value: 'medium', label: '标准推理' },
  { value: 'high', label: '深度推理' },
] as const;

const parseCachedJson = <T,>(value: string | null): T | null => {
  if (!value) return null;
  try {
    return JSON.parse(value) as T;
  } catch {
    return null;
  }
};

const sanitizeVllmUrl = (url: string) => {
  let normalized = String(url || "").trim();
  while (normalized.length >= 2) {
    const wrappedByPair =
      (normalized.startsWith("`") && normalized.endsWith("`")) ||
      (normalized.startsWith('"') && normalized.endsWith('"')) ||
      (normalized.startsWith("'") && normalized.endsWith("'"));
    if (!wrappedByPair) break;
    normalized = normalized.slice(1, -1).trim();
  }
  return normalized.replace(/\s+/g, "");
};

const normalizeVllmBaseUrl = (url: string) => {
  const trimmed = sanitizeVllmUrl(url).replace(/\/+$/, "");
  if (!trimmed) return "";
  if (trimmed.endsWith("/models")) return trimmed.slice(0, -"/models".length);
  if (trimmed.endsWith("/chat/completions")) return trimmed.slice(0, -"/chat/completions".length);
  if (trimmed.endsWith("/completions")) return trimmed.slice(0, -"/completions".length);
  return trimmed;
};

const buildVllmModelsUrlCandidates = (url: string) => {
  const baseUrl = normalizeVllmBaseUrl(url);
  if (!baseUrl) return [];
  const candidates = baseUrl.endsWith("/v1")
    ? [`${baseUrl}/models`]
    : [`${baseUrl}/v1/models`, `${baseUrl}/models`];
  return Array.from(new Set(candidates.map((item) => item.replace(/\/+$/, ""))));
};

const SUPPORTED_SEARCH_ENGINES = new Set(["auto", "360", "sogou", "bing", "shenma"]);

const normalizeSearchEngineSetting = (value: string | undefined | null) => {
  const normalized = String(value || "").trim().toLowerCase();
  if (!normalized || normalized === "baidu") return "auto";
  return SUPPORTED_SEARCH_ENGINES.has(normalized) ? normalized : "auto";
};

type VllmModelItem = {
  id: string;
  object?: string;
  owned_by?: string;
};

type AppSettings = {
  documentPaths: Array<{ id: string; path: string; displayName?: string }>;
  mediaPath: string;
  reportPath: string;
  vllmUrl: string;
  selectedModel: string;
  reasoningDepth: string;
  temperature: number;
  topP: number;
  comfyuiUrl: string;
  showStampGenerator: boolean;
  maxTokens: number;
  searchEngine: string;
  uiTheme: string;
  vllmModelsCache: VllmModelItem[];
};

export default function Home() {
  // 页面切换（四个标签页）
  const [activeTab, setActiveTab] = useState<'chat' | 'document' | 'multimedia' | 'report' | 'dataReport' | 'stamp'>('document');
  
  // 窗口折叠状态（控制文档列表显示/隐藏）
  const [collapsed, setCollapsed] = useState(false);
  
  // 设置对话框状态
  const [showSettings, setShowSettings] = useState(false);
  const [showComfyuiSetting, setShowComfyuiSetting] = useState(false);
  const [hasHydrated, setHasHydrated] = useState(false);
  
  // 设置项
  const [settings, setSettings] = useState<AppSettings>({
    documentPaths: [] as Array<{ id: string; path: string; displayName?: string }>, // 文档管理路径列表
    mediaPath: '',
    reportPath: '',
    vllmUrl: DEFAULT_VLLM_URL,
    selectedModel: '',
    reasoningDepth: 'medium',
    temperature: 0.7,
    topP: 0.95,
    comfyuiUrl: RELEASE_RUNTIME.comfyuiUrl,
    showStampGenerator: true,
    maxTokens: 4096,  // AI 生成的最大 token 数（全局设置）
    searchEngine: 'auto',
    uiTheme: 'white',
    vllmModelsCache: [],
  });

  const [maxTokensInput, setMaxTokensInput] = useState(() => String(4096));
  const [temperatureInput, setTemperatureInput] = useState(() => String(0.7));
  const [topPInput, setTopPInput] = useState(() => String(0.95));
  const [vllmModels, setVllmModels] = useState<VllmModelItem[]>([]);
  const [isLoadingModels, setIsLoadingModels] = useState(false);
  const [modelListMessage, setModelListMessage] = useState('');
  const [appVersion, setAppVersion] = useState('');
  
  // 用于防抖保存的 ref
  const saveTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const pendingSaveRef = useRef<any>(null); // 待保存的数据
  const isLoadingSettings = useRef(false); // 标记是否正在加载设置
  const [isMainPageStateReady, setIsMainPageStateReady] = useState(false);
  
  // Python 后端地址（统一固定使用 127.0.0.1，避免 localhost 在 Electron 环境下不稳定）
  const API_BASE = RELEASE_RUNTIME.apiBaseUrl;
  const resolvedVllmUrl = sanitizeVllmUrl(settings.vllmUrl);
  const isStampGeneratorEnabled = settings.showStampGenerator !== false;
  
  // 状态栏数据
  const defaultStatusBar = {
    statusText: "就绪",
    wordCount: 0,
    charCount: 0,
    progress: 0,
    isIndeterminate: false,
  };

  const [statusBar, setStatusBar] = useState(defaultStatusBar);
  
  // 用于管理状态栏自动复位的定时器
  const hideProgressTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  
  // 状态栏更新回调
  const handleStatusUpdate = useCallback((status: {
    statusText: string;
    wordCount: number;
    charCount: number;
    progress: number;
    isIndeterminate: boolean;
  }) => {
    // 清除之前的隐藏定时器
    if (hideProgressTimeoutRef.current) {
      clearTimeout(hideProgressTimeoutRef.current);
      hideProgressTimeoutRef.current = null;
    }

    // 更新状态
    setStatusBar(status);

    const statusText = status.statusText.trim();
    const isCompletedStatus = !status.isIndeterminate && status.progress >= 100;
    const isFailedStatus = statusText.includes("失败");
    const isCancelledStatus = statusText.includes("取消");

    // 任务结束后自动回到空闲态，避免状态文案和进度条长期残留
    if (isCompletedStatus || isFailedStatus || isCancelledStatus) {
      hideProgressTimeoutRef.current = setTimeout(() => {
        setStatusBar(defaultStatusBar);
        hideProgressTimeoutRef.current = null;
      }, isCompletedStatus ? 3000 : 5000);
    }
  }, []);

  useEffect(() => {
    setMaxTokensInput(String(settings.maxTokens));
  }, [settings.maxTokens]);

  useEffect(() => {
    setTemperatureInput(String(settings.temperature));
  }, [settings.temperature]);

  useEffect(() => {
    setTopPInput(String(settings.topP));
  }, [settings.topP]);

  useEffect(() => {
    setHasHydrated(true);
  }, []);

  useEffect(() => {
    let mounted = true;
    const loadAppVersion = async () => {
      try {
        const result = await window.electronAPI?.getAppVersion?.();
        if (!mounted) return;
        if (result?.success && typeof result.version === 'string') {
          setAppVersion(result.version);
        }
      } catch {
        // noop
      }
    };
    void loadAppVersion();
    return () => {
      mounted = false;
    };
  }, []);

  // 组件卸载时清理定时器
  useEffect(() => {
    return () => {
      if (hideProgressTimeoutRef.current) {
        clearTimeout(hideProgressTimeoutRef.current);
        hideProgressTimeoutRef.current = null;
      }
    };
  }, []);

  // 监听后端服务状态
  useEffect(() => {
    console.log('\n' + '='.repeat(80));
    console.log('🔌 [Frontend] 初始化后端服务监听...');
    
    const unsubscribe = (window as any).electronAPI?.onBackendStatus((data: { running: boolean; message: string }) => {
      console.log('📡 [Backend Status]', data.message);
      console.log('   运行状态:', data.running ? '✅ 运行中' : '❌ 已停止');
      console.log('='.repeat(80) + '\n');
      
      // 更新状态栏显示后端状态
      if (data.running) {
        setStatusBar(prev => ({
          ...prev,
          statusText: '后端服务就绪',
        }));
      }
    });
    
    // 检查初始状态
    const checkInitialStatus = async () => {
      try {
        const response = await fetch(`${API_BASE}/health`);
        if (response.ok) {
          console.log('✅ [Frontend] 后端服务初始检查：运行中');
        } else {
          console.warn('⚠️  [Frontend] 后端服务初始检查：响应异常');
        }
      } catch (error: any) {
        console.error('❌ [Frontend] 后端服务初始检查：无法连接');
        console.error('   错误信息:', error.message);
        console.log('   请等待后端服务启动...');
      }
    };
    
    checkInitialStatus();
    
    return () => {
      if (unsubscribe) unsubscribe();
      console.log('🔌 [Frontend] 后端服务监听已取消');
    };
  }, []);

  // 加载保存的设置（优先从磁盘，localStorage 作为辅助）
  useEffect(() => {
    const loadSavedSettings = async () => {
      try {
        console.log('[Settings] 开始加载设置...');
        isLoadingSettings.current = true; // 标记开始加载
        
        // 1. 先从磁盘加载（持久化数据最可靠）
        const savedSettings = await window.electronAPI?.loadSettings();
        if (savedSettings && Object.keys(savedSettings).length > 0) {
          const normalizedSavedSettings = {
            ...savedSettings,
            searchEngine: normalizeSearchEngineSetting(savedSettings.searchEngine),
          };
          console.log('[Settings] ✅ 从磁盘加载设置:', JSON.stringify(savedSettings, null, 2));
          const cachedModels = Array.isArray(normalizedSavedSettings.vllmModelsCache)
            ? normalizedSavedSettings.vllmModelsCache.filter((item: any) => item && typeof item.id === 'string' && item.id.trim())
            : [];
          setSettings(prev => ({
            ...prev,
            ...normalizedSavedSettings,
            vllmModelsCache: cachedModels,
          }));
          setVllmModels(cachedModels);
          if (cachedModels.length) {
            setModelListMessage(`已恢复 ${cachedModels.length} 个模型`);
          }
          
          // 同时写入 localStorage 作为缓存
          localStorage.setItem(APP_SETTINGS_CACHE_KEY, JSON.stringify({
            ...normalizedSavedSettings,
            vllmModelsCache: cachedModels,
          }));
          console.log('[Settings] ✅ 已同步到 localStorage 缓存');
          return;
        }
        
        // 2. 如果磁盘没有数据，尝试从 localStorage 读取（可能是上次会话的缓存）
        const cachedSettings = parseCachedJson<AppSettings>(localStorage.getItem(APP_SETTINGS_CACHE_KEY));
        if (cachedSettings) {
          const normalizedCachedSettings = {
            ...cachedSettings,
            searchEngine: normalizeSearchEngineSetting(cachedSettings.searchEngine),
          };
          console.log('[Settings] ⚠️ 磁盘无数据，从 localStorage 缓存加载');
          const cachedModels = Array.isArray(normalizedCachedSettings.vllmModelsCache)
            ? normalizedCachedSettings.vllmModelsCache.filter((item) => item && typeof item.id === 'string' && item.id.trim())
            : [];
          setSettings(prev => ({
            ...prev,
            ...normalizedCachedSettings,
            vllmModelsCache: cachedModels,
          }));
          setVllmModels(cachedModels);
          if (cachedModels.length) {
            setModelListMessage(`已恢复 ${cachedModels.length} 个模型`);
          }
          return;
        }
        
        console.log('[Settings] 未找到保存的设置，使用默认值');
      } catch (error) {
        console.error('[Settings] ❌ 加载设置失败:', error);
      } finally {
        // 延迟重置标记，确保 setSettings 完成并触发了 useEffect
        setTimeout(() => {
          isLoadingSettings.current = false;
          console.log('[Settings] 加载标记已重置，允许自动保存');
        }, 100);
      }
    };
    
    loadSavedSettings();
  }, []);

  // 恢复应用状态（包括激活的标签页）
  useEffect(() => {
    const restoreAppState = async () => {
      try {
        const savedState = await window.electronAPI?.loadAppState(MAIN_PAGE_STATE_NAMESPACE);
        if (savedState && savedState.activeTab) {
          console.log('[Restore:MainPage] 恢复激活标签页:', savedState.activeTab);
          setActiveTab(savedState.activeTab);
        }
      } catch (error) {
        console.error('[Restore:MainPage] 恢复应用状态失败:', error);
      } finally {
        setIsMainPageStateReady(true);
      }
    };
    
    restoreAppState();
  }, []);

  // Segmented Control 滑动指示器位置（四个标签页）
  const [sliderPosition, setSliderPosition] = useState({ left: 0, width: 0 });
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([null, null, null, null, null, null]);
  
  useEffect(() => {
    const index = activeTab === 'chat' ? 0 : activeTab === 'document' ? 1 : activeTab === 'multimedia' ? 2 : activeTab === 'report' ? 3 : activeTab === 'dataReport' ? 4 : 5;
    if (tabRefs.current[index]) {
      setSliderPosition({ left: tabRefs.current[index]!.offsetLeft, width: tabRefs.current[index]!.offsetWidth });
    }

    const handleResize = () => {
      if (tabRefs.current[index]) {
        setSliderPosition({ left: tabRefs.current[index]!.offsetLeft, width: tabRefs.current[index]!.offsetWidth });
      }
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, [activeTab]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!showSettings) return;
      if (!event.ctrlKey || event.key !== 'F11') return;

      event.preventDefault();
      setShowComfyuiSetting(prev => !prev);
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [showSettings]);

  const loadModelList = useCallback(async () => {
    const vllmUrl = resolvedVllmUrl;
    if (!vllmUrl) {
      setModelListMessage('请先填写模型服务地址');
      setVllmModels([]);
      return;
    }

    setIsLoadingModels(true);
    setModelListMessage('');
    try {
      let response: Response | null = null;
      let lastError = "";
      let payload:
        | { data?: Array<{ id?: string; object?: string; owned_by?: string }> }
        | null = null;

      if (window.electronAPI?.fetchVllmModels) {
        try {
          payload = await window.electronAPI.fetchVllmModels(vllmUrl);
        } catch (error: any) {
          lastError = error?.message || "鏃犳硶鐩磋繛妯″瀷鏈嶅姟";
        }
      }

      if (!payload) {
        for (const modelsUrl of buildVllmModelsUrlCandidates(vllmUrl)) {
          try {
            const directResponse = await fetch(modelsUrl);
            if (directResponse.ok) {
              response = directResponse;
              break;
            }
            lastError = `HTTP ${directResponse.status}`;
          } catch (error: any) {
            lastError = error?.message || "鏃犳硶鐩磋繛妯″瀷鏈嶅姟";
          }
        }

        if (!response) {
          const proxyResponse = await fetch(
            `${API_BASE}/vllm/models?vllm_url=${encodeURIComponent(vllmUrl)}`
          );
          response = proxyResponse;
        }

        if (!response.ok) {
          let detail = `HTTP ${response.status}`;
          try {
            const errorPayload = await response.json() as { detail?: string };
            if (errorPayload?.detail) {
              detail = errorPayload.detail;
            }
          } catch {
            if (lastError) {
              detail = lastError;
            }
          }
          throw new Error(detail);
        }

        payload = await response.json() as { data?: Array<{ id?: string; object?: string; owned_by?: string }> };
      }

      const models = Array.isArray(payload.data)
        ? payload.data
            .map((item) => ({
              id: String(item.id || '').trim(),
              object: item.object,
              owned_by: item.owned_by,
            }))
            .filter((item) => item.id)
        : [];

      setVllmModels(models);
      setModelListMessage(models.length ? `已读取 ${models.length} 个模型` : '未读取到可用模型');
      setSettings((prev) => {
        const nextSelectedModel = models.some((item) => item.id === prev.selectedModel)
          ? prev.selectedModel
          : (models[0]?.id || '');
        return {
          ...prev,
          selectedModel: nextSelectedModel,
          vllmModelsCache: models,
        };
      });
    } catch (error: any) {
      setModelListMessage(`读取失败：${error?.message || '无法连接模型服务'}`);
    } finally {
      setIsLoadingModels(false);
    }
  }, [API_BASE, resolvedVllmUrl, settings.selectedModel]);

  useEffect(() => {
    if (!showSettings) {
      setShowComfyuiSetting(false);
    }
  }, [showSettings]);

  useEffect(() => {
    if (!isStampGeneratorEnabled && activeTab === 'stamp') {
      setActiveTab('document');
    }
  }, [activeTab, isStampGeneratorEnabled]);

  useEffect(() => {
    const themeValue = String((settings as any).uiTheme || "white");
    document.documentElement.dataset.uiTheme = themeValue;
  }, [settings.uiTheme]);

  // 自动保存激活的标签页（立即保存，四个标签页）
  useEffect(() => {
    if (!isMainPageStateReady) {
      return;
    }

    const saveState = async () => {
      try {
        await window.electronAPI?.saveAppState(MAIN_PAGE_STATE_NAMESPACE, { activeTab });
        console.log('[AutoSave:MainPage] 标签页状态已保存:', activeTab);
      } catch (error) {
        console.error('[AutoSave:MainPage] 保存标签页失败:', error);
      }
    };

    saveState();
  }, [activeTab, isMainPageStateReady]);

  // 自动保存设置（防抖 + localStorage 缓存）
  useEffect(() => {
    // 如果正在加载设置，跳过自动保存
    if (isLoadingSettings.current) {
      console.log('[AutoSave] ⏸️ 跳过保存（正在加载设置）');
      return;
    }
    
    console.log('[AutoSave] settings 变化，准备保存:', JSON.stringify(settings, null, 2));
    
    // 1. 立即写入 localStorage（作为即时缓存）
    try {
      localStorage.setItem(APP_SETTINGS_CACHE_KEY, JSON.stringify(settings));
      console.log('[AutoSave:Cache] ✅ 设置已缓存到 localStorage');
    } catch (error) {
      console.error('[AutoSave:Cache] ❌ 缓存失败:', error);
    }
    
    // 2. 记录待保存的数据
    pendingSaveRef.current = settings;
    console.log('[AutoSave] pendingSaveRef 已更新');
    
    // 3. 清除之前的定时器
    if (saveTimeoutRef.current) {
      console.log('[AutoSave] 清除之前的定时器');
      clearTimeout(saveTimeoutRef.current);
    }
    
    // 4. 设置新的防抖定时器（500ms后写入磁盘）
    console.log('[AutoSave] 设置 500ms 防抖定时器');
    saveTimeoutRef.current = setTimeout(async () => {
      const dataToSave = pendingSaveRef.current;
      console.log('[AutoSave:Disk] 定时器触发，待保存数据:', dataToSave ? '存在' : 'null');
      if (!dataToSave) {
        console.log('[AutoSave:Disk] ⚠️ 无数据可保存');
        return;
      }
      
      try {
        console.log('[AutoSave:Disk] 开始保存到磁盘:', JSON.stringify(dataToSave, null, 2));
        const result = await window.electronAPI?.saveSettings(dataToSave);
        console.log('[AutoSave:Disk] IPC 调用结果:', result);
        if (result?.success) {
          console.log('[AutoSave:Disk] ✅ 设置已保存到磁盘');
          // 同步通知后端更新模块级变量（热更新 vLLM 地址等）
          try {
            await fetch(`${API_BASE}/settings/update`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(dataToSave),
            });
            console.log('[AutoSave:Disk] ✅ 已通知后端更新设置');
          } catch (backendErr) {
            console.warn('[AutoSave:Disk] ⚠️ 通知后端失败（不影响使用）:', backendErr);
          }
        } else {
          console.error('[AutoSave:Disk] ❌ 保存到磁盘失败:', result?.error);
        }
      } catch (error) {
        console.error('[AutoSave:Disk] ❌ 保存到磁盘异常:', error);
      } finally {
        pendingSaveRef.current = null;
        console.log('[AutoSave:Disk] pendingSaveRef 已清空');
      }
    }, 500); // 500ms防抖
    
    // 5. 清理函数：组件卸载时清除定时器并立即保存
    return () => {
      console.log('[AutoSave:Cleanup] useEffect 清理函数被调用');
      if (saveTimeoutRef.current) {
        console.log('[AutoSave:Cleanup] 清除防抖定时器');
        clearTimeout(saveTimeoutRef.current);
        saveTimeoutRef.current = null;
        
        // 如果有待保存的数据，立即保存
        if (pendingSaveRef.current) {
          console.log('[AutoSave:Cleanup] 检测到待处理数据，立即保存');
          console.log('[AutoSave:Cleanup] 待保存数据:', JSON.stringify(pendingSaveRef.current, null, 2));
          window.electronAPI?.saveSettings(pendingSaveRef.current).then(result => {
            console.log('[AutoSave:Cleanup] IPC 调用结果:', result);
            if (result?.success) {
              console.log('[AutoSave:Cleanup] ✅ 清理时保存成功');
            } else {
              console.error('[AutoSave:Cleanup] ❌ 清理时保存失败:', result?.error);
            }
          }).catch(error => {
            console.error('[AutoSave:Cleanup] ❌ 清理时保存异常:', error);
          });
          pendingSaveRef.current = null;
        } else {
          console.log('[AutoSave:Cleanup] ⚠️ 无待处理数据');
        }
      } else {
        console.log('[AutoSave:Cleanup] ⚠️ 无活动定时器');
      }
    };
  }, [settings]);

  const reasoningDepthIndex = Math.max(
    0,
    REASONING_DEPTH_OPTIONS.findIndex((option) => option.value === settings.reasoningDepth)
  );

  return (
    <div className="ui-app-shell h-screen flex flex-col ui-app">
      {/* 标题栏 - 贯穿整个宽度 */}
      <div 
        className="ui-topbar-shell h-10 ui-topbar backdrop-blur-md flex items-center px-4 select-none relative"
        style={{ WebkitAppRegion: 'drag' } as any}
      >
        {/* 折叠按钮 - 绝对定位左侧 */}
        <button
          onClick={() => setCollapsed(!collapsed)}
          className="ui-topbar-toggle-btn w-8 h-6 flex items-center justify-center hover:[background-color:var(--panel-hover)] rounded transition absolute left-4"
          style={{ WebkitAppRegion: 'no-drag' } as any}
        >
          {collapsed ? <PanelLeftOpen size={14} className="text-[color:var(--text-dim)]" /> : <PanelLeftClose size={14} className="text-[color:var(--text-dim)]" />}
        </button>
        
        {/* 中间导航按钮 - Segmented Control（绝对定位居中） */}
        <div 
          className="ui-nav-shell absolute left-1/2 -translate-x-1/2 flex items-center" 
          style={{ WebkitAppRegion: 'no-drag' } as any}
        >
          {/* 背景容器 + 滑动指示器 */}
          <div className="ui-nav-track relative flex items-center backdrop-blur-sm rounded-[9px] px-1 h-8 overflow-hidden [background-color:var(--control-bg)]">
            {/* 滑动白色指示器 */}
            <div
              className="ui-nav-indicator absolute top-0.5 bottom-0.5 backdrop-blur-md rounded-[7px] shadow-lg transition-all duration-300 ease-out [background-color:var(--control-active-bg)]"
              style={{
                left: `${sliderPosition.left}px`,
                width: `${sliderPosition.width}px`,
              }}
            />
            
            {/* 按钮 */}
            <button
              ref={(el) => { tabRefs.current[0] = el; }}
              onClick={() => setActiveTab('chat')}
              className={`ui-nav-tab ${activeTab === 'chat' ? 'ui-nav-tab--active' : ''} relative z-10 flex items-center gap-1.5 px-3 h-full rounded-[7px] text-xs font-medium transition-colors duration-300 ${
                activeTab === 'chat'
                  ? 'text-[color:var(--control-active-text)]'
                  : 'text-[color:var(--control-text)] hover:text-[color:var(--control-text-hover)]'
              }`}
            >
              智能对话
            </button>

            <button
              ref={(el) => { tabRefs.current[1] = el; }}
              onClick={() => setActiveTab('document')}
              className={`ui-nav-tab ${activeTab === 'document' ? 'ui-nav-tab--active' : ''} relative z-10 flex items-center gap-1.5 px-3 h-full rounded-[7px] text-xs font-medium transition-colors duration-300 ${
                activeTab === 'document'
                  ? 'text-[color:var(--control-active-text)]'
                  : 'text-[color:var(--control-text)] hover:text-[color:var(--control-text-hover)]'
              }`}
            >
              文档生成
            </button>
            
            <button
              ref={(el) => { tabRefs.current[2] = el; }}
              onClick={() => setActiveTab('multimedia')}
              className={`ui-nav-tab ${activeTab === 'multimedia' ? 'ui-nav-tab--active' : ''} relative z-10 flex items-center gap-1.5 px-3 h-full rounded-[7px] text-xs font-medium transition-colors duration-300 ${
                activeTab === 'multimedia'
                  ? 'text-[color:var(--control-active-text)]'
                  : 'text-[color:var(--control-text)] hover:text-[color:var(--control-text-hover)]'
              }`}
            >
              多媒体生成
            </button>

            <button
              ref={(el) => { tabRefs.current[3] = el; }}
              onClick={() => setActiveTab('report')}
              className={`ui-nav-tab ${activeTab === 'report' ? 'ui-nav-tab--active' : ''} relative z-10 flex items-center gap-1.5 px-3 h-full rounded-[7px] text-xs font-medium transition-colors duration-300 ${
                activeTab === 'report'
                  ? 'text-[color:var(--control-active-text)]'
                  : 'text-[color:var(--control-text)] hover:text-[color:var(--control-text-hover)]'
              }`}
            >
              报告生成
            </button>

            <button
              ref={(el) => { tabRefs.current[4] = el; }}
              onClick={() => setActiveTab('dataReport')}
              className={`ui-nav-tab ${activeTab === 'dataReport' ? 'ui-nav-tab--active' : ''} relative z-10 flex items-center gap-1.5 px-3 h-full rounded-[7px] text-xs font-medium transition-colors duration-300 ${
                activeTab === 'dataReport'
                  ? 'text-[color:var(--control-active-text)]'
                  : 'text-[color:var(--control-text)] hover:text-[color:var(--control-text-hover)]'
              }`}
            >
              数据报告生成
            </button>

            {isStampGeneratorEnabled && (
              <button
                ref={(el) => { tabRefs.current[5] = el; }}
                onClick={() => setActiveTab('stamp')}
                className={`ui-nav-tab ${activeTab === 'stamp' ? 'ui-nav-tab--active' : ''} relative z-10 flex items-center gap-1.5 px-3 h-full rounded-[7px] text-xs font-medium transition-colors duration-300 ${
                  activeTab === 'stamp'
                    ? 'text-[color:var(--control-active-text)]'
                    : 'text-[color:var(--control-text)] hover:text-[color:var(--control-text-hover)]'
                }`}
              >
                印章生成
              </button>
            )}
          </div>
        </div>
        
        {/* 窗口控制按钮 - 绝对定位右侧 */}
        <div className="ui-window-controls absolute right-4 flex items-center gap-1" style={{ WebkitAppRegion: 'no-drag' } as any}>
          {/* 设置按钮 */}
          <button 
            onClick={() => setShowSettings(true)}
            className="ui-topbar-settings-btn ui-window-control-btn w-8 h-6 flex items-center justify-center hover:[background-color:var(--panel-hover)] rounded transition"
          >
            <Settings size={12} className="text-[color:var(--text-dim)]" />
          </button>
          
          <button 
            onClick={() => window.electronAPI?.minimize()}
            className="ui-window-control-btn w-8 h-6 flex items-center justify-center hover:[background-color:var(--panel-hover)] rounded transition"
          >
            <Minus size={12} />
          </button>
          <button 
            onClick={() => window.electronAPI?.maximize()}
            className="ui-window-control-btn w-8 h-6 flex items-center justify-center hover:[background-color:var(--panel-hover)] rounded transition"
          >
            <Square size={12} />
          </button>
          <button 
            onClick={() => window.electronAPI?.close()}
            className="ui-window-control-btn ui-window-control-btn--close w-8 h-6 flex items-center justify-center hover:[background-color:var(--danger)] rounded transition"
          >
            <X size={12} />
          </button>
        </div>
      </div>

      {/* 设置对话框 */}
      {showSettings && (
        <div 
          className="settings-modal-backdrop fixed inset-0 z-50 flex items-center justify-center ui-overlay backdrop-blur-sm"
          onClick={() => setShowSettings(false)}
        >
          <div 
            className="settings-modal settings-modal-root ui-panel border rounded-xl shadow-2xl w-[560px] max-w-[92vw]"
            onClick={(e) => e.stopPropagation()}
          >
            {/* 对话框头部 */}
            <div className="settings-modal-header flex items-center justify-between p-4 border-b border-[color:var(--border)]">
              <div className="flex items-center gap-2">
                <h2 className="settings-modal-title text-lg font-semibold ui-text">软件设置</h2>
                <span className="text-xs ui-text-dim">{appVersion ? `v${appVersion}` : '读取中...'}</span>
              </div>
              <button 
                onClick={() => setShowSettings(false)}
                className="settings-modal-close-btn p-1 hover:[background-color:var(--panel-hover)] rounded transition"
              >
                <X size={18} className="text-[color:var(--text-dim)]" />
              </button>
            </div>
            
            {/* 对话框内容 */}
            <div className="settings-modal-body p-6 space-y-4">
              {/* vLLM URL */}
              <div className="settings-modal-section">
                <label className="settings-modal-label block text-sm font-medium ui-text-muted mb-2">
                  AI 模型服务地址 (vLLM)
                </label>
                <div className="flex items-center gap-2">
                  <input 
                    type="text" 
                    value={settings.vllmUrl}
                    onChange={(e) => setSettings({...settings, vllmUrl: e.target.value})}
                    placeholder="http://localhost:1234/v1"
                    className="flex-1 px-3 py-2 ui-input border rounded-lg text-sm"
                  />
                  <button
                    type="button"
                    onClick={loadModelList}
                    disabled={isLoadingModels}
                    className="px-3 py-2 rounded-lg text-sm border border-[color:var(--border)] bg-[color:var(--panel-bg)] hover:bg-[color:var(--panel-hover)] transition disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {isLoadingModels ? '读取中...' : '读取模型列表'}
                  </button>
                </div>
                <p className="settings-modal-help text-xs ui-text-dim mt-1">后端调用 AI 模型的地址</p>
                {modelListMessage ? (
                  <p className="settings-modal-help text-xs ui-text-dim mt-1">{modelListMessage}</p>
                ) : null}
              </div>

              <div className="settings-modal-section">
                <label className="settings-modal-label block text-sm font-medium ui-text-muted mb-2">
                  已选择模型
                </label>
                <div className="settings-modal-input-row relative">
                  <select
                    value={settings.selectedModel}
                    onChange={(e) => setSettings({ ...settings, selectedModel: e.target.value })}
                    className="settings-modal-select w-full appearance-none px-3 py-2 pr-10 ui-input ui-select border rounded-lg text-sm"
                  >
                    {vllmModels.length === 0 ? (
                      <option value="">请先读取模型列表</option>
                    ) : null}
                    {vllmModels.map((model) => (
                      <option key={model.id} value={model.id}>
                        {model.id}
                      </option>
                    ))}
                  </select>
                  <ChevronDown
                    size={16}
                    className="settings-modal-select-icon pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[color:var(--text-dim)]"
                  />
                </div>
                <p className="settings-modal-help text-xs ui-text-dim mt-1">
                  当前选中的模型会作为全局默认模型配置保存
                </p>
              </div>

              <div className="settings-modal-section">
                <label className="settings-modal-label block text-sm font-medium ui-text-muted mb-2">
                  模型参数
                </label>
                <div>
                  <div className="text-xs ui-text-muted mb-1.5">推理深度</div>
                  <div
                    className="relative grid grid-cols-4 rounded-xl p-1 border overflow-hidden"
                    style={{
                      background: 'var(--panel-soft, rgba(255,255,255,0.04))',
                      borderColor: 'var(--border-subtle, rgba(255,255,255,0.08))',
                    }}
                  >
                    <div
                      className="absolute top-1 bottom-1 rounded-[9px] shadow-md transition-all duration-300 ease-out"
                      style={{
                        left: `calc(${reasoningDepthIndex * 25}% + 4px)`,
                        width: 'calc(25% - 8px)',
                        background: 'var(--accent)',
                        boxShadow: '0 6px 16px rgba(0,0,0,0.14)',
                      }}
                    />
                    {REASONING_DEPTH_OPTIONS.map((option) => {
                      const isActive = settings.reasoningDepth === option.value;
                      return (
                        <button
                          key={option.value}
                          type="button"
                          onClick={() => setSettings({ ...settings, reasoningDepth: option.value })}
                          className="relative z-10 px-3 py-2 rounded-[9px] text-sm transition-colors duration-300 whitespace-nowrap"
                          style={{
                            color: isActive ? 'var(--accent-foreground, #fff)' : 'var(--text-main)',
                          }}
                          aria-pressed={isActive}
                        >
                          {option.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3 mt-3">
                  <div>
                    <div className="text-xs ui-text-muted mb-1.5">Temperature（不懂勿改）</div>
                    <input
                      type="number"
                      min="0"
                      max="2"
                      step="0.05"
                      value={temperatureInput}
                      onChange={(e) => {
                        const raw = e.target.value;
                        setTemperatureInput(raw);
                        if (raw === '') return;
                        const parsed = parseFloat(raw);
                        if (Number.isNaN(parsed)) return;
                        setSettings({ ...settings, temperature: parsed });
                      }}
                      onBlur={() => {
                        const raw = temperatureInput.trim();
                        if (!raw) {
                          setTemperatureInput(String(settings.temperature));
                          return;
                        }
                        const parsed = parseFloat(raw);
                        if (Number.isNaN(parsed)) {
                          setTemperatureInput(String(settings.temperature));
                          return;
                        }
                        setSettings({ ...settings, temperature: parsed });
                        setTemperatureInput(String(parsed));
                      }}
                      className="w-full px-3 py-2 ui-input border rounded-lg text-sm [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                    />
                  </div>
                  <div>
                    <div className="text-xs ui-text-muted mb-1.5">Top P（不懂勿改）</div>
                    <input
                      type="number"
                      min="0"
                      max="1"
                      step="0.05"
                      value={topPInput}
                      onChange={(e) => {
                        const raw = e.target.value;
                        setTopPInput(raw);
                        if (raw === '') return;
                        const parsed = parseFloat(raw);
                        if (Number.isNaN(parsed)) return;
                        setSettings({ ...settings, topP: parsed });
                      }}
                      onBlur={() => {
                        const raw = topPInput.trim();
                        if (!raw) {
                          setTopPInput(String(settings.topP));
                          return;
                        }
                        const parsed = parseFloat(raw);
                        if (Number.isNaN(parsed)) {
                          setTopPInput(String(settings.topP));
                          return;
                        }
                        setSettings({ ...settings, topP: parsed });
                        setTopPInput(String(parsed));
                      }}
                      className="w-full px-3 py-2 ui-input border rounded-lg text-sm [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                    />
                  </div>
                </div>
                <div className="mt-3">
                  <div className="text-xs ui-text-muted mb-1.5">Max Tokens</div>
                  <input 
                    type="number" 
                    min="100"
                    max="1000000"
                    value={maxTokensInput}
                    onChange={(e) => {
                      const raw = e.target.value;
                      setMaxTokensInput(raw);
                      if (raw === "") {
                        return;
                      }
                      const parsed = parseInt(raw, 10);
                      if (Number.isNaN(parsed)) {
                        return;
                      }
                      setSettings({ ...settings, maxTokens: parsed });
                    }}
                    onBlur={() => {
                      const raw = maxTokensInput.trim();
                      if (!raw) {
                        setMaxTokensInput(String(settings.maxTokens));
                        return;
                      }
                      const parsed = parseInt(raw, 10);
                      if (Number.isNaN(parsed)) {
                        setMaxTokensInput(String(settings.maxTokens));
                        return;
                      }
                      setSettings({ ...settings, maxTokens: parsed });
                      setMaxTokensInput(String(parsed));
                    }}
                    className="w-full px-3 py-2 ui-input border rounded-lg text-sm [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                  />
                </div>
                <p className="settings-modal-help text-xs ui-text-dim mt-1">
                  统一维护当前模型的常用参数，原来的最大 Token 设置已合并到这里
                </p>
              </div>

              <div className="text-xs text-gray-500">
              </div>

              {showComfyuiSetting && (
                <div className="settings-modal-section">
                  <label className="settings-modal-label block text-sm font-medium ui-text-muted mb-2">
                    图片生成服务地址 (ComfyUI)
                  </label>
                  <input
                    type="text"
                    value={settings.comfyuiUrl}
                    onChange={(e) => setSettings({...settings, comfyuiUrl: e.target.value})}
                    placeholder="http://localhost:8189"
                    className="w-full px-3 py-2 ui-input border rounded-lg text-sm"
                  />
                  <p className="settings-modal-help text-xs ui-text-dim mt-1">多媒体模块会将图片生成请求发送到该 ComfyUI 服务</p>

                  <div className="mt-4 flex items-center justify-between rounded-lg border border-[color:var(--border)] px-3 py-3">
                    <div>
                      <div className="text-sm font-medium ui-text">显示印章生成模块</div>
                      <p className="settings-modal-help text-xs ui-text-dim mt-1">
                        关闭后将隐藏顶部菜单栏中的“印章生成”入口
                      </p>
                    </div>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={isStampGeneratorEnabled}
                      onClick={() => setSettings({ ...settings, showStampGenerator: !isStampGeneratorEnabled })}
                      className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                        isStampGeneratorEnabled ? 'bg-[color:var(--accent)]' : 'bg-[color:var(--panel-hover)]'
                      }`}
                    >
                      <span
                        className={`inline-block h-5 w-5 transform rounded-full bg-white transition-transform ${
                          isStampGeneratorEnabled ? 'translate-x-5' : 'translate-x-0.5'
                        }`}
                      />
                    </button>
                  </div>
                </div>
              )}
              
              {/* Max Tokens */}
              <div className="settings-modal-section">
                <label className="settings-modal-label block text-sm font-medium ui-text-muted mb-2">
                  联网搜索引擎
                </label>
                <div className="settings-modal-input-row relative">
                  <select
                    value={settings.searchEngine}
                    onChange={(e) => setSettings({...settings, searchEngine: e.target.value})}
                    className="settings-modal-select w-full appearance-none px-3 py-2 pr-10 ui-input ui-select border rounded-lg text-sm"
                  >
                    <option value="auto">自动</option>
                    <option value="360">360搜索</option>
                    <option value="sogou">搜狗搜索</option>
                    <option value="bing">必应搜索</option>
                    <option value="shenma">神马搜索</option>
                  </select>
                  <ChevronDown
                    size={16}
                    className="settings-modal-select-icon pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[color:var(--text-dim)]"
                  />
                </div>
                <p className="settings-modal-help text-xs ui-text-dim mt-1">用于联网检索增强。选择“自动”时会按内置优先级依次回退。</p>
              </div>

              <div className="settings-modal-section">
                <label className="settings-modal-label block text-sm font-medium ui-text-muted mb-2">
                  界面主题
                </label>
                <div className="settings-modal-theme-grid flex flex-wrap items-center gap-3">
                  {THEME_OPTIONS.map((theme) => {
                    const isActive = settings.uiTheme === theme.value;
                    return (
                      <button
                        key={theme.value}
                        type="button"
                        onClick={() => setSettings({ ...settings, uiTheme: theme.value as any })}
                        className={`settings-modal-theme-swatch relative h-8 w-8 rounded-full transition ${
                          isActive
                            ? 'ring-2 ring-[color:var(--accent)] ring-offset-2 ring-offset-[color:var(--panel-bg)] scale-105'
                            : 'hover:scale-105'
                        }`}
                        style={{
                          background: theme.swatch,
                          border: theme.value === 'white' ? '1px solid rgba(120, 113, 108, 0.22)' : '1px solid rgba(255, 255, 255, 0.12)',
                          boxShadow: isActive
                            ? '0 0 0 1px rgba(255,255,255,0.12), 0 8px 18px rgba(0,0,0,0.18)'
                            : '0 6px 16px rgba(0,0,0,0.16)',
                        }}
                        aria-label={`切换到${theme.label}主题`}
                        title={theme.label}
                      >
                        {isActive ? (
                          <span className="pointer-events-none absolute inset-0 flex items-center justify-center">
                            <span className={`h-2.5 w-2.5 rounded-full ${theme.value === 'white' ? 'bg-stone-700/80' : 'bg-white/90'}`} />
                          </span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              </div>

            </div>
          </div>
        </div>
      )}

      {/* 主体内容区域 */}
      <main className="ui-main-content flex-1 flex overflow-hidden h-full">
        {/* 智能对话 */}
        {(hasHydrated || activeTab === 'chat') && (
          <div className={`ui-tab-panel ui-tab-panel--chat ${activeTab === 'chat' ? 'ui-tab-panel--active w-full h-full' : 'hidden'}`}>
            <SmartChatModule
              API_BASE={API_BASE}
              onStatusUpdate={handleStatusUpdate}
              vllmUrl={resolvedVllmUrl}
              model={settings.selectedModel}
              reasoningDepth={settings.reasoningDepth}
              temperature={settings.temperature}
              topP={settings.topP}
              collapsed={collapsed}
              maxTokens={settings.maxTokens}
              searchEngine={settings.searchEngine}
            />
          </div>
        )}

        {/* 文档生成 */}
        {(hasHydrated || activeTab === 'document') && (
          <div className={`ui-tab-panel ui-tab-panel--document ${activeTab === 'document' ? 'ui-tab-panel--active w-full h-full' : 'hidden'}`}>
            <DocumentGenerator
              API_BASE={API_BASE}
              onStatusUpdate={handleStatusUpdate}
              collapsed={collapsed}
              documentPaths={settings.documentPaths}
              onDocumentPathsChange={(documentPaths) => setSettings(prev => ({ ...prev, documentPaths }))}
              vllmUrl={resolvedVllmUrl}
              model={settings.selectedModel}
              reasoningDepth={settings.reasoningDepth}
              temperature={settings.temperature}
              topP={settings.topP}
              maxTokens={settings.maxTokens}
              searchEngine={settings.searchEngine}
            />
          </div>
        )}
        
        {/* 多媒体生成 */}
        {(hasHydrated || activeTab === 'multimedia') && (
          <div className={`ui-tab-panel ui-tab-panel--multimedia ${activeTab === 'multimedia' ? 'ui-tab-panel--active w-full h-full' : 'hidden'}`}>
            <MediaGenerator 
              API_BASE={API_BASE} 
              onStatusUpdate={handleStatusUpdate}
              collapsed={collapsed}
              vllmUrl={resolvedVllmUrl}
              model={settings.selectedModel}
              reasoningDepth={settings.reasoningDepth}
              temperature={settings.temperature}
              topP={settings.topP}
              comfyuiUrl={settings.comfyuiUrl}
              mediaPath={settings.mediaPath}
              maxTokens={settings.maxTokens}
            />
          </div>
        )}
        
        {/* 报告生成 */}
        {(hasHydrated || activeTab === 'report') && (
          <div className={`ui-tab-panel ui-tab-panel--report ${activeTab === 'report' ? 'ui-tab-panel--active w-full h-full' : 'hidden'}`}>
            <ReportGenerator 
              API_BASE={API_BASE} 
              onStatusUpdate={handleStatusUpdate}
              collapsed={collapsed}
              maxTokens={settings.maxTokens}
              searchEngine={settings.searchEngine}
              reportPath={settings.reportPath}
              vllmUrl={resolvedVllmUrl}
              model={settings.selectedModel}
              reasoningDepth={settings.reasoningDepth}
              temperature={settings.temperature}
              topP={settings.topP}
            />
          </div>
        )}

        {(hasHydrated || activeTab === 'dataReport') && (
          <div className={`ui-tab-panel ui-tab-panel--data-report ${activeTab === 'dataReport' ? 'ui-tab-panel--active w-full h-full' : 'hidden'}`}>
            <DataReportStudio API_BASE={API_BASE} onStatusUpdate={handleStatusUpdate} />
          </div>
        )}

        {isStampGeneratorEnabled && (hasHydrated || activeTab === 'stamp') && (
          <div className={`ui-tab-panel ui-tab-panel--stamp ${activeTab === 'stamp' ? 'ui-tab-panel--active w-full h-full' : 'hidden'}`}>
            <StampGenerator onStatusUpdate={handleStatusUpdate} collapsed={collapsed} />
          </div>
        )}
      </main>

      {/* 底部状态栏 - 贯穿整个宽度 */}
      <StatusBar
        statusText={statusBar.statusText}
        wordCount={statusBar.wordCount}
        charCount={statusBar.charCount}
        progress={statusBar.progress}
        isIndeterminate={statusBar.isIndeterminate}
      />
    </div>
  );
}
