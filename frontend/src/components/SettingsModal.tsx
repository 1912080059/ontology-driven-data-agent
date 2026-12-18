import { useState, useEffect } from 'react'
import { Settings, X } from 'lucide-react'
import { apiHeaders, apiJsonHeaders } from '../api'
import type { OntologyInfo } from '../types'

interface LLMConfig {
  provider: string
  api_mode: 'chat' | 'responses'
  base_url: string
  api_key: string
  model: string
  timeout: number
  verify_ssl: boolean
}

interface Props {
  open: boolean
  onClose: () => void
}

export function SettingsModal({ open, onClose }: Props) {
  const [llmConfig, setLlmConfig] = useState<LLMConfig>({
    provider: 'openai',
    api_mode: 'responses',
    base_url: '',
    api_key: '',
    model: '',
    timeout: 60,
    verify_ssl: true,
  })
  const [ontology, setOntology] = useState<OntologyInfo | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  const loadSettings = () => {
    setLoading(true)
    setError('')
    Promise.all([
      fetch('/api/config/llm', { headers: apiHeaders() }),
      fetch('/api/config/ontology', { headers: apiHeaders() }),
    ])
      .then(async ([llmResponse, ontologyResponse]) => {
        if (!llmResponse.ok || !ontologyResponse.ok) throw new Error('无法加载当前设置')
        const [llm, ontologyInfo] = await Promise.all([
          llmResponse.json() as Promise<LLMConfig>,
          ontologyResponse.json() as Promise<OntologyInfo>,
        ])
        setLlmConfig(llm)
        setOntology(ontologyInfo)
      })
      .catch((loadError: Error) => setError(loadError.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    if (!open) return
    loadSettings()
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

  const save = async () => {
    setSaving(true)
    setMsg('')
    setError('')
    if (llmConfig.base_url && !/^https?:\/\/\S+$/.test(llmConfig.base_url)) {
      setSaving(false)
      setError('Base URL 必须是 http 或 https 地址')
      return
    }
    if (!Number.isInteger(llmConfig.timeout) || llmConfig.timeout < 1 || llmConfig.timeout > 600) {
      setSaving(false)
      setError('超时必须在 1 到 600 秒之间')
      return
    }
    try {
      const res = await fetch('/api/config/llm', {
        method: 'PUT',
        headers: apiJsonHeaders(),
        body: JSON.stringify(llmConfig),
      })
      if (res.ok) {
        setMsg('已保存，新对话将使用新配置')
      } else {
        const payload = await res.json().catch(() => ({})) as { detail?: string }
        setError(payload.detail || '保存失败')
      }
    } catch {
      setError('网络错误，请检查服务连接后重试')
    } finally {
      setSaving(false)
    }
  }

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#0f1c17]/40 backdrop-blur-sm" onClick={onClose}>
      <div className="mx-4 w-full max-w-lg overflow-hidden rounded-2xl border border-[var(--app-line)] bg-white shadow-2xl" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[var(--app-line)] px-5 py-4">
          <div className="flex items-center gap-2">
            <Settings className="h-5 w-5 text-[#0f766e]" />
            <h2 className="text-base font-bold text-[var(--app-text)]">系统设置</h2>
          </div>
          <button onClick={onClose} className="rounded-lg p-1.5 text-[var(--app-muted)] transition-colors hover:bg-[var(--app-soft)] hover:text-[var(--app-text)]">
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="max-h-[70vh] space-y-5 overflow-y-auto px-5 py-5 scrollbar-thin">
          {loading && <p className="text-sm text-[var(--app-subtle)]">正在加载当前设置…</p>}
          {error && (
            <div className="flex items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              <span>{error}</span>
              {!saving && <button type="button" onClick={loadSettings} className="font-semibold underline">重试</button>}
            </div>
          )}
          {/* LLM 配置 */}
          <section className="space-y-3">
            <h3 className="text-sm font-bold text-[var(--app-text)]">LLM 模型配置</h3>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-[var(--app-muted)]">Provider</label>
                <select
                  value={llmConfig.provider}
                  onChange={(e) => setLlmConfig({
                    ...llmConfig,
                    provider: e.target.value,
                    api_mode: e.target.value === 'openai' ? llmConfig.api_mode : 'chat',
                  })}
                  className="w-full rounded-lg border border-[var(--app-line)] px-3 py-2 text-sm outline-none focus:border-[#0f766e]"
                >
                  <option value="openai">OpenAI / 兼容协议</option>
                  <option value="anthropic">Anthropic Claude</option>
                  <option value="azure">Azure OpenAI</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[var(--app-muted)]">API 模式</label>
                <select
                  value={llmConfig.api_mode}
                  onChange={(e) => setLlmConfig({ ...llmConfig, api_mode: e.target.value as 'chat' | 'responses' })}
                  disabled={llmConfig.provider !== 'openai'}
                  className="w-full rounded-lg border border-[var(--app-line)] px-3 py-2 text-sm outline-none focus:border-[#0f766e] disabled:bg-[var(--app-soft)]"
                >
                  <option value="chat">Chat Completions</option>
                  <option value="responses">Responses</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[var(--app-muted)]">Model</label>
                <input
                  value={llmConfig.model}
                  onChange={(e) => setLlmConfig({ ...llmConfig, model: e.target.value })}
                  className="w-full rounded-lg border border-[var(--app-line)] px-3 py-2 text-sm outline-none focus:border-[#0f766e]"
                  placeholder="qwen-max / gpt-4 / claude-3-5-sonnet..."
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-[var(--app-muted)]">Base URL</label>
              <input
                value={llmConfig.base_url}
                onChange={(e) => setLlmConfig({ ...llmConfig, base_url: e.target.value })}
                className="w-full rounded-lg border border-[var(--app-line)] px-3 py-2 text-sm outline-none focus:border-[#0f766e]"
                placeholder="https://api.openai.com/v1"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-[var(--app-muted)]">API Key</label>
              <input
                value={llmConfig.api_key}
                onChange={(e) => setLlmConfig({ ...llmConfig, api_key: e.target.value })}
                className="w-full rounded-lg border border-[var(--app-line)] px-3 py-2 font-mono text-sm outline-none focus:border-[#0f766e]"
                placeholder="sk-..."
                type="password"
              />
            </div>

            <div className="w-24">
              <label className="mb-1 block text-xs font-medium text-[var(--app-muted)]">超时(秒)</label>
              <input
                type="number"
                value={llmConfig.timeout}
                onChange={(e) => setLlmConfig({ ...llmConfig, timeout: Number(e.target.value) })}
                className="w-full rounded-lg border border-[var(--app-line)] px-3 py-2 text-sm outline-none focus:border-[#0f766e]"
              />
            </div>
            <label className="flex items-center gap-2 text-sm text-[var(--app-muted)]">
              <input
                type="checkbox"
                checked={llmConfig.verify_ssl}
                onChange={(e) => setLlmConfig({ ...llmConfig, verify_ssl: e.target.checked })}
                className="h-4 w-4 accent-[#0f766e]"
              />
              验证 TLS 证书
            </label>
          </section>

          {/* 本体文件信息 */}
          <section className="space-y-2">
            <h3 className="text-sm font-bold text-[var(--app-text)]">本体知识图谱</h3>
            {ontology ? (
              <div className="space-y-1 rounded-lg border border-[var(--app-line)] bg-[var(--app-soft)] p-3 text-sm">
                <p><span className="text-[var(--app-muted)]">文件：</span>{ontology.filename}</p>
                {ontology.name && <p><span className="text-[var(--app-muted)]">名称：</span>{ontology.name}</p>}
                {ontology.object_types_count != null && (
                  <p><span className="text-[var(--app-muted)]">实体数：</span>{ontology.object_types_count}</p>
                )}
                {ontology.object_types && ontology.object_types.length > 0 && (
                  <div className="flex flex-wrap gap-1 mt-1">
                    {ontology.object_types.map((t) => (
                      <span key={t} className="rounded border border-[#bfe2db] bg-[var(--app-green-soft)] px-2 py-0.5 text-xs text-[#0f766e]">{t}</span>
                    ))}
                  </div>
                )}
                {ontology.error && <p className="text-red-600">本体摘要加载失败：{ontology.error}</p>}
              </div>
            ) : (
              <p className="text-sm text-[var(--app-subtle)]">加载中…</p>
            )}
          </section>
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between border-t border-[var(--app-line)] bg-[var(--app-soft)] px-5 py-4">
          {msg && <span className="text-sm text-[#0f766e]">{msg}</span>}
          {!msg && <span />}
          <button
            onClick={save}
            disabled={saving || loading}
            className="rounded-lg bg-[var(--app-text)] px-5 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#26312b] disabled:opacity-50"
          >
            {saving ? '保存中…' : '保存配置'}
          </button>
        </div>
      </div>
    </div>
  )
}
