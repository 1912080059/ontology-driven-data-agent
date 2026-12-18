import { GitBranch, History, Plus, Settings, Sparkles } from 'lucide-react'
import { APP_NAME } from '../branding'

interface Props {
  onNewChat: () => void
  onOpenSettings: () => void
  onOpenHistory: () => void
  onToggleGraph: () => void
  graphAvailable: boolean
  sessionId?: string | null
  requestId?: string
  isLoading?: boolean
}

function shortId(id?: string | null): string {
  if (!id) return 'new-session'
  return id.length > 16 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id
}

const ghostButton = 'inline-flex h-9 items-center gap-1.5 rounded-xl border border-[var(--app-line)] bg-white px-3 text-xs font-semibold text-[var(--app-muted)] shadow-[0_1px_2px_rgba(19,32,26,0.04)] transition-all hover:border-[var(--app-line-strong)] hover:bg-[var(--app-soft)] hover:text-[var(--app-text)] active:translate-y-px'

export function Header({
  onNewChat,
  onOpenSettings,
  onOpenHistory,
  onToggleGraph,
  graphAvailable,
  sessionId,
  requestId,
  isLoading,
}: Props) {
  return (
    <header className="flex min-w-0 items-center justify-between gap-4 border-b border-[var(--app-line)] bg-white/80 px-4 backdrop-blur lg:px-5">
      <div className="flex min-w-0 items-center gap-3">
        <div className="hidden h-9 w-9 flex-shrink-0 place-items-center rounded-xl bg-[var(--app-green-soft)] text-[var(--app-green)] sm:grid">
          <Sparkles className="h-4 w-4" aria-hidden="true" />
        </div>
        <div className="min-w-0">
          <h1 className="truncate text-[15px] font-bold leading-5 text-[var(--app-text)]" title={APP_NAME}>对话工作台</h1>
          <p className="mt-0.5 flex min-w-0 items-center gap-1.5 truncate text-[11px] text-[var(--app-muted)]">
            <span className="font-mono">{shortId(sessionId)}</span>
            <span className="text-[var(--app-line-strong)]" aria-hidden="true">/</span>
            <span className="truncate font-mono" title={requestId}>{requestId || '等待请求'}</span>
            <span
              className={`ml-0.5 inline-flex flex-shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                isLoading
                  ? 'bg-[var(--app-green-soft)] text-[var(--app-green)]'
                  : 'bg-[var(--app-strong)] text-[var(--app-muted)]'
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${isLoading ? 'animate-pulse bg-[var(--app-green)]' : 'bg-[var(--app-subtle)]'}`} aria-hidden="true" />
              {isLoading ? '执行中' : '就绪'}
            </span>
          </p>
        </div>
      </div>
      <div className="flex flex-shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={onToggleGraph}
          className={`${ghostButton} hidden sm:inline-flex`}
          title={graphAvailable ? '打开 / 关闭图谱与 Trace 面板' : '暂无图谱数据'}
        >
          <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
          图谱
        </button>
        <button type="button" onClick={onOpenHistory} className={`${ghostButton} hidden sm:inline-flex`} title="历史对话">
          <History className="h-3.5 w-3.5" aria-hidden="true" />
          历史
        </button>
        <button type="button" onClick={onOpenSettings} className={ghostButton} title="系统设置">
          <Settings className="h-3.5 w-3.5" aria-hidden="true" />
          设置
        </button>
        <button
          type="button"
          onClick={onNewChat}
          className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-gradient-to-br from-[#12857b] to-[#0b5f59] px-3.5 text-xs font-semibold text-white shadow-[0_6px_16px_rgba(15,118,110,0.28)] transition-all hover:-translate-y-px hover:brightness-105 active:translate-y-px"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          新对话
        </button>
      </div>
    </header>
  )
}