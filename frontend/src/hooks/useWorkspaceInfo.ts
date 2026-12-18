import { useCallback, useEffect, useState } from 'react'
import { apiHeaders } from '../api'
import type { OntologyInfo } from '../types'

interface LlmInfo {
  provider?: string
  model?: string
}

interface HealthInfo {
  status?: string
  redis?: string
  semantic_cache?: {
    enabled?: boolean
    size?: number
    hits?: number
    misses?: number
    hit_rate?: string
  }
}

const HEALTH_POLL_MS = 30_000

async function fetchJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: apiHeaders() })
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  return res.json() as Promise<T>
}

/** 工作区信息：本体/LLM 配置挂载时拉取，健康状态 30s 轮询（页面不可见时暂停），各接口独立失败降级。 */
export function useWorkspaceInfo() {
  const [ontology, setOntology] = useState<OntologyInfo | null>(null)
  const [llm, setLlm] = useState<LlmInfo | null>(null)
  const [health, setHealth] = useState<HealthInfo | null>(null)

  const refreshConfig = useCallback(async () => {
    const [ontologyResult, llmResult] = await Promise.allSettled([
      fetchJson<OntologyInfo>('/api/config/ontology'),
      fetchJson<LlmInfo>('/api/config/llm'),
    ])
    setOntology(ontologyResult.status === 'fulfilled' && !ontologyResult.value.error ? ontologyResult.value : null)
    setLlm(llmResult.status === 'fulfilled' ? llmResult.value : null)
  }, [])

  const refreshHealth = useCallback(async () => {
    try {
      setHealth(await fetchJson<HealthInfo>('/api/health'))
    } catch {
      setHealth(null)
    }
  }, [])

  useEffect(() => {
    void refreshConfig()
    void refreshHealth()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void refreshHealth()
    }, HEALTH_POLL_MS)
    const onVisibility = () => {
      if (document.visibilityState === 'visible') void refreshHealth()
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [refreshConfig, refreshHealth])

  return { ontology, llm, health }
}
