import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, Database, Network, Sparkles } from 'lucide-react'
import { Header } from './components/Header'
import { ChatMessages } from './components/ChatMessages'
import { InputBar } from './components/InputBar'
import { SettingsModal } from './components/SettingsModal'
import { SessionList } from './components/SessionList'
import { GraphPanel } from './components/GraphPanel'
import { ExecutionPanel } from './components/ExecutionPanel'
import { useStreamingChat } from './hooks/useStreamingChat'
import { useWorkspaceInfo } from './hooks/useWorkspaceInfo'
import { useSessions } from './hooks/useSessions'
import { useChatStore } from './store'
import { APP_LOGO_TEXT, APP_NAME, APP_TAGLINE, ONTOLOGY_FALLBACK_LABEL, buildExamples } from './branding'

export default function App() {
  const { messages, isLoading, sendMessage, retryMessage, startNewChat, switchSession, stopGeneration } = useStreamingChat()
  const sessionId = useChatStore((s) => s.sessionId)
  const graphData = useChatStore((s) => s.graphData)
  const setGraphOpen = useChatStore((s) => s.setGraphOpen)
  const pendingConfirm = useChatStore((s) => s.pendingConfirm)
  const activeMessageId = useChatStore((s) => s.activeMessageId)
  const setPendingConfirm = useChatStore((s) => s.setPendingConfirm)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [inspectorOpen, setInspectorOpen] = useState(true)
  const [newChatNotice, setNewChatNotice] = useState('')
  const [objectTypesOpen, setObjectTypesOpen] = useState(false)
  const [sidebarError, setSidebarError] = useState('')
  const { ontology, llm, health } = useWorkspaceInfo()
  const { sessions, fetchSessions } = useSessions()
  const latestAssistant = [...messages].reverse().find((message) => message.role === 'assistant')
  const showInspector = inspectorOpen
  const sidebarSessions = sessions.slice(0, 5)
  const objectTypes = ontology?.object_types ?? []
  const redisReady = health ? (health.redis === 'configured' || health.redis === 'connected') : false

  useEffect(() => {
    if (!newChatNotice) return
    const timeout = window.setTimeout(() => setNewChatNotice(''), 4000)
    return () => window.clearTimeout(timeout)
  }, [newChatNotice])

  // 挂载、消息完成、会话切换后刷新会话列表
  useEffect(() => {
    if (!isLoading) fetchSessions()
  }, [isLoading, sessionId, fetchSessions])

  const handleSidebarSession = async (targetId: string) => {
    if (targetId === sessionId) return
    setSidebarError('')
    try {
      await switchSession(targetId)
    } catch (err) {
      setSidebarError(err instanceof Error ? err.message : '无法恢复该会话')
    }
  }

  const handleSendMessage = (text: string, confirmToken?: string) => {
    setNewChatNotice('')
    void sendMessage(text, confirmToken)
  }

  return (
    <div className="h-screen overflow-hidden p-3 text-[var(--app-text)] lg:p-4">
      <div className={`grid h-full overflow-hidden rounded-2xl border border-[var(--app-line)] bg-white shadow-[0_30px_70px_-32px_rgba(16,40,30,0.38)] ${showInspector ? 'lg:grid-cols-[260px_minmax(0,1fr)_392px]' : 'lg:grid-cols-[260px_minmax(0,1fr)]'} grid-cols-1`}>
        <aside className="hidden min-h-0 border-r border-[var(--app-line)] bg-[#f7faf7] lg:grid lg:grid-rows-[72px_minmax(0,1fr)_auto]">
          <div className="flex items-center gap-3 border-b border-[var(--app-line)] px-4">
            <div className="grid h-9 w-9 flex-shrink-0 place-items-center rounded-xl bg-gradient-to-br from-[#12857b] via-[#0f766e] to-[#2c5fa3] text-[12px] font-extrabold tracking-wide text-white shadow-[0_8px_18px_-10px_rgba(15,118,110,0.95)]">
              {APP_LOGO_TEXT}
            </div>
            <div className="min-w-0">
              <div className="truncate text-[15px] font-bold leading-5 text-[var(--app-text)]">{APP_NAME}</div>
              <div className="truncate text-[11px] text-[var(--app-muted)]">{APP_TAGLINE}</div>
            </div>
          </div>

          <div className="min-h-0 overflow-y-auto px-3 py-3 scrollbar-thin">
            <div className="mb-2 px-1.5 text-[11px] font-bold uppercase tracking-[0.12em] text-[var(--app-subtle)]">工作区</div>
            <div className="mb-2 rounded-xl border border-[var(--app-line)] bg-white p-3 shadow-[0_1px_2px_rgba(19,32,26,0.04)]">
              <div className="flex items-center justify-between gap-2">
                <span className="flex min-w-0 items-center gap-2 text-[13px] font-semibold text-[var(--app-text)]">
                  <span className="grid h-6 w-6 flex-shrink-0 place-items-center rounded-lg bg-[var(--app-green-soft)] text-[#0f766e]">
                    <Database className="h-3.5 w-3.5" aria-hidden="true" />
                  </span>
                  <span className="truncate" title={ontology?.name || ontology?.filename || ONTOLOGY_FALLBACK_LABEL}>
                    {ontology?.name || ontology?.filename || ONTOLOGY_FALLBACK_LABEL}
                  </span>
                </span>
                <span className="flex-shrink-0 rounded-full bg-[var(--app-green-soft)] px-2 py-0.5 text-[10px] font-semibold text-[#0f766e]">当前</span>
              </div>
              <div className="mt-2.5 grid grid-cols-2 gap-2 border-t border-[var(--app-line)] pt-2.5">
                <div>
                  <div className="text-[10px] text-[var(--app-subtle)]">对象类</div>
                  <div className="text-sm font-extrabold tabular-nums text-[var(--app-text)]">{ontology?.object_types_count ?? '—'}</div>
                </div>
                <div>
                  <div className="text-[10px] text-[var(--app-subtle)]">编排方式</div>
                  <div className="pt-0.5 text-[12px] font-bold text-[var(--app-text)]">LLM 自主决策</div>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setObjectTypesOpen((v) => !v)}
              disabled={!objectTypes.length}
              className="mb-1 flex h-9 w-full items-center justify-between rounded-xl px-2.5 text-left text-[13px] font-medium text-[var(--app-muted)] transition-colors hover:bg-white disabled:cursor-default disabled:hover:bg-transparent"
            >
              <span className="flex min-w-0 items-center gap-2"><Network className="h-3.5 w-3.5 flex-shrink-0" />本体对象类</span>
              <span className="flex flex-shrink-0 items-center gap-1 rounded-full bg-[var(--app-strong)] px-2 py-0.5 text-[10px] font-semibold text-[var(--app-muted)]">
                {ontology?.object_types_count ?? '—'}
                {objectTypes.length > 0 && (objectTypesOpen ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />)}
              </span>
            </button>
            {objectTypesOpen && objectTypes.length > 0 && (
              <div className="mb-2 flex max-h-44 flex-wrap gap-1 overflow-y-auto rounded-xl border border-[var(--app-line)] bg-white p-2 scrollbar-thin">
                {objectTypes.map((type) => (
                  <span key={type} className="rounded-md border border-[var(--app-line)] bg-[var(--app-soft)] px-1.5 py-0.5 text-[11px] text-[var(--app-muted)]">{type}</span>
                ))}
              </div>
            )}

            <div className="mb-2 mt-5 flex items-center justify-between px-1.5">
              <span className="text-[11px] font-bold uppercase tracking-[0.12em] text-[var(--app-subtle)]">最近会话</span>
              {sessions.length > 0 && <span className="text-[10px] tabular-nums text-[var(--app-subtle)]">{sessions.length} 条</span>}
            </div>
            {sidebarError && (
              <div className="mb-1.5 rounded-xl border border-red-200 bg-red-50 px-2.5 py-1.5 text-[11px] text-red-700">{sidebarError}</div>
            )}
            {sidebarSessions.length > 0 ? sidebarSessions.map((session) => {
              const active = session.session_id === sessionId
              return (
                <button
                  key={session.session_id}
                  type="button"
                  onClick={() => { void handleSidebarSession(session.session_id) }}
                  className={`mb-1.5 block w-full rounded-xl border px-3 py-2 text-left transition-all ${
                    active
                      ? 'border-[#bfe2db] bg-[var(--app-green-soft)] shadow-[0_1px_2px_rgba(15,118,110,0.08)]'
                      : 'border-transparent text-[var(--app-muted)] hover:border-[var(--app-line)] hover:bg-white'
                  }`}
                >
                  <div className={`truncate text-[13px] font-semibold ${active ? 'text-[#0b5f59]' : 'text-[var(--app-text)]'}`}>{session.title}</div>
                  <div className="mt-1 truncate text-[11px] text-[var(--app-subtle)]">
                    {session.created_at ? new Date(session.created_at).toLocaleString('zh-CN') : ''} · {session.message_count == null ? '消息数未知' : `${session.message_count} 条消息`}
                  </div>
                </button>
              )
            }) : (
              <div className="rounded-xl border border-dashed border-[var(--app-line-strong)] bg-white/60 px-3 py-4 text-xs leading-5 text-[var(--app-subtle)]">
                新对话会显示在这里
              </div>
            )}
            {sessions.length > sidebarSessions.length && (
              <button
                type="button"
                onClick={() => setHistoryOpen(true)}
                className="block w-full rounded-xl px-2.5 py-1.5 text-left text-[11px] font-semibold text-[#0f766e] transition-colors hover:bg-white"
              >
                查看全部 {sessions.length} 条会话 →
              </button>
            )}
          </div>

          <div className="border-t border-[var(--app-line)] p-3">
            <div className="space-y-2 rounded-xl border border-[var(--app-line)] bg-white p-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[var(--app-muted)]">
                  <span className={`h-1.5 w-1.5 rounded-full ${health ? 'bg-[#10b981]' : 'bg-[var(--app-subtle)]'}`} aria-hidden="true" />
                  服务状态
                </span>
                <strong className={health ? 'text-[#0f766e]' : 'text-[var(--app-subtle)]'}>{health ? '在线' : '离线'}</strong>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[var(--app-muted)]">
                  <Sparkles className="h-3 w-3 text-[var(--app-subtle)]" aria-hidden="true" />
                  模型
                </span>
                <strong className="max-w-[130px] truncate text-[var(--app-text)]" title={llm?.model || '由 .env 或配置文件提供'}>{llm?.model || '默认配置'}</strong>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[var(--app-muted)]">Redis 会话</span>
                <span className={redisReady ? 'text-[#0f766e]' : 'text-[var(--app-subtle)]'}>
                  {health ? (redisReady ? '已配置' : '未配置') : '未知'}
                </span>
              </div>
              {health?.semantic_cache?.hit_rate != null && (
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[var(--app-muted)]">缓存命中率</span>
                  <span className="font-semibold tabular-nums text-[var(--app-text)]">{health.semantic_cache.hit_rate}</span>
                </div>
              )}
            </div>
          </div>
        </aside>

        <main className="grid min-h-0 grid-rows-[72px_minmax(0,1fr)_auto] bg-[#fbfcfb]">
          <Header
            onNewChat={() => {
              if (startNewChat()) setNewChatNotice('已开始新对话，发送首条消息后将创建会话。')
            }}
            onOpenSettings={() => setSettingsOpen(true)}
            onOpenHistory={() => setHistoryOpen(true)}
            onToggleGraph={() => {
              const nextOpen = !showInspector
              setInspectorOpen(nextOpen)
              setGraphOpen(nextOpen)
            }}
            graphAvailable={Boolean(graphData && graphData.nodes.length > 0)}
            sessionId={sessionId}
            requestId={latestAssistant?.requestId ?? latestAssistant?.requestSummary?.request_id}
            isLoading={isLoading}
          />
          <ChatMessages
            messages={messages}
            isLoading={isLoading}
            onExampleClick={handleSendMessage}
            onRetry={retryMessage}
            ontologyBadge={ontology?.name || ontology?.filename || undefined}
            examples={buildExamples(ontology?.object_types)}
            objectTypesCount={ontology?.object_types_count}
          />
          <div>
          {pendingConfirm && (
            <div className="mx-4 mb-2 rounded-2xl border border-amber-300 bg-gradient-to-br from-amber-50 to-[#fff9ee] p-3.5 text-sm shadow-[0_10px_28px_-20px_rgba(156,100,24,0.8)]">
              <div className="mb-1.5 flex items-center gap-2 font-semibold text-amber-800">
                <AlertTriangle className="h-4 w-4" aria-hidden="true" />
                高危写操作待确认
              </div>
              <pre className="mb-2.5 max-h-40 overflow-auto whitespace-pre-wrap rounded-xl border border-amber-200 bg-white/70 p-2.5 text-xs text-amber-900 scrollbar-thin">{pendingConfirm.plan}</pre>
              <div className="flex gap-2">
                <button
                  disabled={isLoading}
                  className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-amber-700 disabled:opacity-50"
                  onClick={() => handleSendMessage('确认执行', pendingConfirm.token)}
                >确认执行</button>
                <button
                  disabled={isLoading}
                  className="rounded-lg border border-amber-400 bg-white px-3 py-1.5 text-xs font-semibold text-amber-800 transition-colors hover:bg-amber-100 disabled:opacity-50"
                  onClick={() => { setPendingConfirm(null); handleSendMessage('取消该操作') }}
                >取消</button>
              </div>
            </div>
          )}
          <details className="mx-4 mb-2 max-h-64 overflow-y-auto lg:hidden">
            <summary className="cursor-pointer py-2 text-xs font-semibold text-[var(--app-muted)]">运行控制与审计</summary>
            <ExecutionPanel message={latestAssistant} active={isLoading && activeMessageId === latestAssistant?.id} onStop={stopGeneration} />
          </details>
          <InputBar onSend={handleSendMessage} onStop={stopGeneration} disabled={isLoading} />
          </div>
        </main>

        {showInspector && (
          <div className="hidden min-h-0 border-l border-[var(--app-line)] lg:block">
            <GraphPanel
              data={graphData}
              onClose={() => setInspectorOpen(false)}
              requestSummary={latestAssistant?.requestSummary}
              message={latestAssistant}
              active={isLoading && activeMessageId === latestAssistant?.id}
              onStop={stopGeneration}
            />
          </div>
        )}
      </div>

      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} />
      <SessionList
        open={historyOpen}
        currentSessionId={sessionId}
        onSwitch={switchSession}
        onClose={() => setHistoryOpen(false)}
      />
      {newChatNotice && (
        <div className="fixed bottom-24 left-1/2 z-[60] flex w-[min(440px,calc(100vw-2rem))] -translate-x-1/2 items-center justify-between gap-3 rounded-xl border border-[#bfe2db] bg-white px-3.5 py-3 text-sm text-[#0b5f59] shadow-[0_18px_36px_-16px_rgba(15,118,110,0.45)]">
          <span className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 flex-shrink-0 text-[#0f766e]" aria-hidden="true" />{newChatNotice}</span>
          <button type="button" onClick={() => setNewChatNotice('')} className="shrink-0 text-xs font-semibold text-[#0f766e]">知道了</button>
        </div>
      )}
    </div>
  )
}