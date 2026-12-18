import { useState, useEffect } from 'react'
import { MessageSquare, Trash2 } from 'lucide-react'
import { apiHeaders } from '../api'
import { useSessions } from '../hooks/useSessions'

interface Props {
  open: boolean
  currentSessionId: string | null
  onSwitch: (sessionId: string) => Promise<boolean>
  onClose: () => void
}

export function SessionList({ open, currentSessionId, onSwitch, onClose }: Props) {
  const { sessions, loading, persistence, error: fetchError, fetchSessions, removeSession } = useSessions()
  const [switchingId, setSwitchingId] = useState<string | null>(null)
  const [actionError, setActionError] = useState('')
  const error = actionError || fetchError

  useEffect(() => {
    if (open) {
      setActionError('')
      fetchSessions()
    }
  }, [open, fetchSessions])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

  const deleteSession = async (sid: string, e: React.MouseEvent) => {
    e.stopPropagation()
    if (!window.confirm('确定删除此历史对话吗？该操作无法撤销。')) return
    setActionError('')
    try {
      const response = await fetch(`/api/session/${sid}`, { method: 'DELETE', headers: apiHeaders() })
      if (!response.ok) throw new Error('删除对话失败')
      removeSession(sid)
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '删除对话失败')
    }
  }

  const selectSession = async (sessionId: string) => {
    setSwitchingId(sessionId)
    setActionError('')
    try {
      await onSwitch(sessionId)
      onClose()
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '无法恢复该会话')
    } finally {
      setSwitchingId(null)
    }
  }

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0f1c17]/40 backdrop-blur-sm" onClick={onClose}>
      <div
        className="mx-4 w-full max-w-md overflow-hidden rounded-2xl border border-[var(--app-line)] bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-[var(--app-line)] px-5 py-4">
          <MessageSquare className="h-5 w-5 text-[#0f766e]" />
          <h2 className="text-base font-bold text-[var(--app-text)]">历史对话</h2>
        </div>

        <div className="max-h-[60vh] overflow-y-auto scrollbar-thin">
          {persistence === 'memory' && (
            <p className="border-b border-amber-200 bg-amber-50 px-5 py-2 text-xs text-amber-800">Redis 不可用，历史对话仅在当前服务运行期可恢复。</p>
          )}
          {error && (
            <div className="flex items-center justify-between gap-3 border-b border-red-200 bg-red-50 px-5 py-2 text-xs text-red-700">
              <span>{error}</span>
              <button type="button" onClick={fetchSessions} className="font-semibold underline">重试</button>
            </div>
          )}
          {loading && <p className="py-6 text-center text-sm text-[var(--app-subtle)]">加载中…</p>}
          {!loading && sessions.length === 0 && (
            <p className="py-6 text-center text-sm text-[var(--app-subtle)]">暂无历史对话</p>
          )}
          {sessions.map((s) => (
            <div
              key={s.session_id}
              onClick={() => { void selectSession(s.session_id) }}
              className={`flex cursor-pointer items-center justify-between border-l-4 px-5 py-3 transition-colors hover:bg-[var(--app-soft)]
                ${s.session_id === currentSessionId ? 'border-[#0f766e] bg-[var(--app-green-soft)]' : 'border-transparent'}`}
            >
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-[var(--app-text)]">{s.title}</p>
                <p className="mt-0.5 text-xs text-[var(--app-subtle)]">
                  {switchingId === s.session_id ? '正在恢复对话…' : `${s.created_at ? new Date(s.created_at).toLocaleString('zh-CN') : ''} · ${s.message_count == null ? '消息数未知' : `${s.message_count} 条消息`}`}
                </p>
              </div>
              <button
                onClick={(e) => deleteSession(s.session_id, e)}
                disabled={switchingId === s.session_id}
                className="ml-2 flex-shrink-0 rounded-lg p-1.5 text-[var(--app-subtle)] transition-colors hover:bg-red-50 hover:text-[#b64242]"
                title="删除对话"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>

        <div className="border-t border-[var(--app-line)] bg-[var(--app-soft)] px-5 py-3 text-right">
          <button
            onClick={onClose}
            className="rounded-lg border border-[var(--app-line)] bg-white px-4 py-2 text-sm font-semibold text-[var(--app-muted)] transition-colors hover:text-[var(--app-text)]"
          >
            关闭
          </button>
        </div>
      </div>
    </div>
  )
}
