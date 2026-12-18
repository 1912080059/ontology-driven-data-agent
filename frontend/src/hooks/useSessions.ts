import { useCallback, useState } from 'react'
import { apiHeaders } from '../api'

interface SessionItem {
  session_id: string
  title: string
  created_at: string
  message_count: number | null
  source: 'memory' | 'redis'
  persistence: 'memory' | 'redis'
}

/** 会话列表数据源：侧栏与历史弹窗共用，调用方决定拉取时机。 */
export function useSessions() {
  const [sessions, setSessions] = useState<SessionItem[]>([])
  const [loading, setLoading] = useState(false)
  const [persistence, setPersistence] = useState<'memory' | 'redis'>('memory')
  const [error, setError] = useState('')

  const fetchSessions = useCallback(() => {
    setLoading(true)
    setError('')
    fetch('/api/sessions', { headers: apiHeaders() })
      .then(async (r) => {
        if (!r.ok) throw new Error('无法读取历史对话')
        return r.json() as Promise<{ sessions?: SessionItem[]; persistence?: 'memory' | 'redis' }>
      })
      .then((data) => {
        setSessions(data.sessions || [])
        setPersistence(data.persistence || 'memory')
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false))
  }, [])

  const removeSession = useCallback((sessionId: string) => {
    setSessions((prev) => prev.filter((s) => s.session_id !== sessionId))
  }, [])

  return { sessions, loading, persistence, error, fetchSessions, removeSession }
}
