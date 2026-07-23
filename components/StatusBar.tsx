// components/StatusBar.tsx - 底部状态栏组件
import { Activity, CheckCircle2, AlertCircle } from "lucide-react";

interface StatusBarProps {
  // 左边：文字信息
  statusText: string;           // 状态文本（如"就绪"、"生成中..."）
  wordCount?: number;           // 已生成字数
  charCount?: number;           // 字符数
  
  // 右边：进度条
  progress: number;             // 进度 (0-100)
  isIndeterminate?: boolean;    // 不确定模式（无限滚动）
}

export default function StatusBar({ 
  statusText, 
  wordCount = 0, 
  charCount = 0,
  progress,
  isIndeterminate = false
}: StatusBarProps) {
  const clampProgress = (value: number) => {
    if (Number.isNaN(value)) return 0;
    return Math.min(100, Math.max(0, value));
  };
  const shineAnimationStyle = `
    @keyframes status-bar-shine {
      0% {
        transform: translateX(-160%);
      }
      100% {
        transform: translateX(260%);
      }
    }
  `;
  const normalizedStatusText = statusText.trim();
  const isReady = normalizedStatusText === "就绪" || normalizedStatusText === "后端服务就绪";
  const isFailed = normalizedStatusText.includes("失败");
  const isCancelled = normalizedStatusText.includes("取消");
  const normalizedProgress = clampProgress(progress);
  const isCompleted = !isIndeterminate && normalizedProgress >= 100;
  const displayProgress = !isIndeterminate && !isReady && !isFailed && !isCancelled && !isCompleted
    ? Math.min(normalizedProgress, 92)
    : normalizedProgress;
  const showProgress = isIndeterminate || displayProgress > 0;
  const statusToneColor = isFailed
    ? "var(--danger)"
    : isCancelled
      ? "var(--status-warning)"
      : isReady
        ? "var(--status-success)"
        : isCompleted
          ? "var(--status-success-strong)"
          : "var(--status-info)";

  const statusIcon = isFailed ? (
    <AlertCircle size={14} className="flex-shrink-0" style={{ color: statusToneColor }} />
  ) : isCancelled ? (
    <AlertCircle size={14} className="flex-shrink-0" style={{ color: statusToneColor }} />
  ) : isReady || isCompleted ? (
    <CheckCircle2 size={14} className="flex-shrink-0" style={{ color: statusToneColor }} />
  ) : (
    <Activity size={14} className="animate-pulse flex-shrink-0" style={{ color: statusToneColor }} />
  );

  return (
    <div className="status-bar-root h-8 bg-black/40 backdrop-blur-md border-t border-white/10 flex items-center justify-between px-3 select-none relative">
      <style>{shineAnimationStyle}</style>
      {/* 左边：状态信息 */}
      <div className="flex items-center gap-3 text-sm min-w-[280px] max-w-none overflow-hidden">
        {/* 运行状态图标 */}
        {statusIcon}
        
        {/* 状态文本和字数统计 - 横向排列 */}
        <div className="flex items-center gap-3 overflow-hidden">
          {/* 状态文本 */}
          <span className="status-bar-text font-medium whitespace-nowrap" style={{ color: statusToneColor }}>
            {statusText}
          </span>
          
          {/* 字数统计 */}
          {(wordCount > 0 || charCount > 0) && (
            <div className="status-bar-meta flex items-center gap-2 text-xs text-gray-400 whitespace-nowrap">
              <span>{charCount} 字符</span>
              {wordCount > 0 && <span>|</span>}
              {wordCount > 0 && <span>{wordCount} 词</span>}
            </div>
          )}
        </div>
      </div>
      
      {/* 中间：名称（绝对定位居中） */}
      <div className="absolute left-1/2 -translate-x-1/2 flex items-center gap-2">
        <span className="status-bar-brand text-sm text-gray-500 font-medium tracking-wide">
          深界智能 - WorkSurface
        </span>
      </div>
      
      {/* 右边：进度条（仅在任务进行中或存在进度时显示） */}
      {showProgress && (
        <div className="flex items-center gap-2 min-w-[160px] max-w-[160px] ml-auto">
          <span className="status-bar-progress-text text-sm text-gray-400 min-w-[3ch] text-right">
            {isIndeterminate ? "..." : `${Math.round(displayProgress)}%`}
          </span>
          <div className="flex-1 h-1.5 bg-white/10 rounded-full overflow-hidden relative">
            {/* 不确定状态：无限滚动动画 */}
            {isIndeterminate ? (
              <div 
                className="h-full rounded-full animate-progress-indeterminate absolute overflow-hidden"
                style={{
                  width: '60%',
                  background: 'var(--primary-gradient)',
                }}
              >
                <div
                  className="absolute inset-y-0 w-1/3 pointer-events-none"
                  style={{
                    background: 'linear-gradient(90deg, rgba(255,255,255,0), rgba(255,255,255,0.65), rgba(255,255,255,0))',
                    filter: 'blur(1px)',
                    animation: 'status-bar-shine 1.8s linear infinite',
                  }}
                />
              </div>
            ) : (
              /* 确定状态：固定进度 */
              <div 
                className="h-full rounded-full transition-all duration-300 ease-out relative overflow-hidden"
                style={{
                  width: `${displayProgress}%`,
                  background: displayProgress >= 100 
                    ? 'linear-gradient(90deg, var(--status-success), var(--status-success-strong))' 
                    : displayProgress > 0 
                      ? 'var(--primary-gradient)'
                      : 'transparent',
                }}
              >
                {displayProgress > 0 && (
                  <div
                    className="absolute inset-y-0 w-1/4 pointer-events-none"
                    style={{
                      background: 'linear-gradient(90deg, rgba(255,255,255,0), rgba(255,255,255,0.75), rgba(255,255,255,0))',
                      filter: 'blur(1px)',
                      animation: 'status-bar-shine 2s linear infinite',
                    }}
                  />
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
