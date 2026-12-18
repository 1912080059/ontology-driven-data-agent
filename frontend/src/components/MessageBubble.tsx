import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { AlertTriangle, Check, ChevronDown, ChevronRight, Copy, RotateCcw, Sparkles, UserRound } from 'lucide-react'
import { ChatMessage, RequestSummary, RequestTimelineItem, SKILL_LABELS, TimingSummary } from '../types'
import { SkillSteps } from './SkillSteps'
import { executionPresentation, stopRequestNotice, UNCERTAIN_NOTICE } from '../execution'
import { formatDuration } from '../format'
import { QueryResults } from './QueryResults'

interface Props {
  message: ChatMessage
  onRetry?: (messageId: string) => void
  retryDisabled?: boolean
}

function ThinkingDots() {
  return (
    <div className="flex h-5 items-center gap-1.5">
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-[#0f766e]" style={{ animationDelay: '0ms' }} />
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-[#0f766e]" style={{ animationDelay: '160ms' }} />
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-[#0f766e]" style={{ animationDelay: '320ms' }} />
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      const textarea = document.createElement('textarea')
      textarea.value = text
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
  }

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-transparent px-2 text-[11px] font-semibold text-[var(--app-muted)] transition-colors hover:border-[var(--app-line)] hover:bg-white hover:text-[var(--app-text)]"
      title={copied ? '已复制' : '复制内容'}
      aria-label={copied ? '已复制' : '复制内容'}
    >
      {copied ? <Check className="h-3.5 w-3.5 text-[#0f766e]" /> : <Copy className="h-3.5 w-3.5" />}
      <span className="hidden sm:inline">{copied ? '已复制' : '复制'}</span>
    </button>
  )
}

function timelineLabel(item: RequestTimelineItem): string {
  if (item.event === 'llm_call') {
    const tools = item.tools?.length
      ? item.tools.map((tool) => SKILL_LABELS[tool] ?? tool).join('、')
      : '最终判断'
    return `第 ${item.turn ?? '?'} 轮 LLM：${tools}`
  }
  if (item.event === 'tool_execute') {
    return `${SKILL_LABELS[item.tool ?? ''] ?? item.tool ?? '工具'}${item.success === false ? '失败' : '完成'}`
  }
  if (item.event === 'answer_stream') return '生成最终回答'
  if (item.event === 'user_input') return '收到用户问题'
  if (item.event === 'error') return '发生错误'
  return item.event
}

function PerformanceDetails({ summary, timings }: { summary?: RequestSummary; timings?: TimingSummary }) {
  const [open, setOpen] = useState(false)
  const totalMs = summary?.total_duration_ms ?? timings?.total_ms ?? 0
  const llmMs = summary?.llm_ms ?? timings?.llm_ms ?? 0
  const toolsMs = summary?.tools_ms ?? timings?.tools_ms ?? 0
  const otherMs = Math.max(totalMs - llmMs - toolsMs, 0)

  if (!summary) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-[var(--app-line)] pt-2.5 text-xs text-[var(--app-subtle)]">
        <span>LLM 思考 {formatDuration(llmMs)}</span>
        <span>·</span>
        <span>工具执行 {formatDuration(toolsMs)}</span>
        <span>·</span>
        <span className="font-medium text-[var(--app-muted)]">总计 {formatDuration(totalMs)}</span>
      </div>
    )
  }

  const rows = [
    { label: 'LLM 思考', value: llmMs, color: 'bg-gradient-to-r from-[#3d77c4] to-[#2c5fa3]' },
    { label: '工具执行', value: toolsMs, color: 'bg-gradient-to-r from-[#2ea394] to-[#0f766e]' },
    { label: '其他', value: otherMs, color: 'bg-[#c8d0c5]' },
  ].filter((row) => row.value > 0 || row.label !== '其他')

  return (
    <div className="border-t border-[var(--app-line)] pt-2.5 text-xs text-[var(--app-muted)]">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center justify-between gap-3 text-left transition-colors hover:text-[var(--app-text)]"
        title="查看性能详情"
        aria-expanded={open}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          {open ? <ChevronDown className="h-3.5 w-3.5 flex-shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 flex-shrink-0" />}
          <span className="font-semibold text-[var(--app-text)]">性能详情</span>
          <span className="truncate font-mono text-[11px] text-[var(--app-subtle)]">{summary.request_id}</span>
        </span>
        <span className="flex-shrink-0 font-medium">总计 {formatDuration(totalMs)}</span>
      </button>

      {open && (
        <div className="mt-3 space-y-3 rounded-xl border border-[var(--app-line)] bg-[var(--app-soft)] p-3">
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
            <span className="min-w-0 truncate">模型 {summary.model_used || '-'}</span>
            <span className="min-w-0 truncate">Token {(summary.total_tokens ?? 0).toLocaleString()}</span>
            <span className="min-w-0 truncate">费用 ¥{(summary.estimated_cost_usd ?? 0).toFixed(4)}</span>
            <span className="min-w-0 truncate">状态 {summary.status}</span>
          </div>

          <div className="space-y-1.5">
            {rows.map((row) => {
              const percent = totalMs > 0 ? Math.round((row.value / totalMs) * 100) : 0
              return (
                <div key={row.label} className="grid grid-cols-[4.5rem_1fr_3rem] items-center gap-2">
                  <span>{row.label}</span>
                  <div className="h-1.5 overflow-hidden rounded-full bg-[var(--app-strong)]">
                    <div className={`h-full rounded-full ${row.color}`} style={{ width: `${Math.max(percent, row.value > 0 ? 4 : 0)}%` }} />
                  </div>
                  <span className="text-right tabular-nums text-[var(--app-subtle)]">{formatDuration(row.value)}</span>
                </div>
              )
            })}
          </div>

          {(summary.timeline?.length ?? 0) > 0 && (
            <div className="space-y-1 border-t border-[var(--app-line)] pt-2">
              {(summary.timeline ?? []).slice(0, 8).map((item, index) => (
                <div key={`${item.event}-${item.offset_ms}-${index}`} className="flex items-center justify-between gap-3 text-[var(--app-subtle)]">
                  <span className="truncate">{timelineLabel(item)}</span>
                  <span className="flex-shrink-0 tabular-nums">+{formatDuration(item.offset_ms)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function PersistenceNotice({ message }: { message: Props['message'] }) {
  const receipt = message.sessionPersistence
  if (!receipt || receipt.status === 'saved') return null
  return (
    <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-6 text-amber-900">
      <strong className="flex items-center gap-1.5"><AlertTriangle className="h-3.5 w-3.5" />
        {receipt.status === 'memory_only' ? '会话仅保留在服务内存' : '会话保存结果未确认'}
      </strong>
      <p>{receipt.status === 'memory_only'
        ? '本次会话未写入 Redis，服务重启后可能无法恢复。'
        : 'Redis 可能已写入，但未获得确认；服务重启后能否恢复尚不确定。'}</p>
      <p>这不改变业务结果或终止原因；已有回答保留，请勿因此重复执行业务。</p>
    </div>
  )
}

export function MessageBubble({ message, onRetry, retryDisabled }: Props) {
  const isStreaming = message.status === 'streaming'
  const isError = message.status === 'error'

  if (message.role === 'user') {
    return (
      <article className="flex animate-fade-in flex-row-reverse gap-3">
        <div className="grid h-8 w-8 flex-shrink-0 place-items-center rounded-xl bg-[var(--app-blue-soft)] text-[var(--app-blue)]">
          <UserRound className="h-4 w-4" aria-hidden="true" />
        </div>
        <div className="min-w-0 max-w-[86%] rounded-2xl rounded-tr-md border border-[#cadcf3] bg-[#f5f9ff] px-4 py-3 shadow-[0_2px_8px_-6px_rgba(44,95,163,0.5)]">
          <div className="mb-1 flex items-center justify-between gap-3">
            <span className="text-[11px] font-semibold text-[var(--app-muted)]">用户查询</span>
            <CopyButton text={message.content} />
          </div>
          <div className="whitespace-pre-wrap text-[15px] font-semibold leading-7 text-[var(--app-text)]">
            {message.content}
          </div>
        </div>
      </article>
    )
  }

  const agentAvatar = (
    <div className="grid h-8 w-8 flex-shrink-0 place-items-center rounded-xl bg-gradient-to-br from-[#12857b] to-[#2c5fa3] text-white shadow-[0_6px_14px_-8px_rgba(15,118,110,0.9)]">
      <Sparkles className="h-4 w-4" aria-hidden="true" />
    </div>
  )

  if (isError && !message.termination && !message.stopRequest && !message.executionUncertain) {
    return (
      <article className="flex animate-fade-in items-start gap-3">
        {agentAvatar}
        <div className="min-w-0 flex-1 overflow-hidden rounded-2xl rounded-tl-md border border-red-200 bg-red-50/70 shadow-[0_2px_10px_-8px_rgba(182,66,66,0.6)]">
          <div className="flex min-h-[42px] items-center justify-between gap-3 border-b border-red-200 px-4 text-xs font-semibold text-red-700">
            <span className="flex items-center gap-2"><AlertTriangle className="h-4 w-4" />请求失败</span>
          </div>
          <div className="space-y-3 p-4">
            {message.steps.length > 0 && <SkillSteps steps={message.steps} active={false} />}
            <div className="whitespace-pre-wrap text-sm leading-relaxed text-red-800">{message.content}</div>
            {message.errorText && message.errorText !== message.content && <p role="alert" className="whitespace-pre-wrap text-sm text-red-800">{message.errorText}</p>}
            <PersistenceNotice message={message} />
            {message.retryInput && onRetry && (!message.sessionPersistence || message.sessionPersistence.status === 'saved') && (
              <button
                type="button"
                onClick={() => onRetry(message.id)}
                disabled={retryDisabled}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-red-300 bg-white px-3 text-xs font-semibold text-red-700 transition-colors hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                重试
              </button>
            )}
          </div>
        </div>
      </article>
    )
  }

  return (
    <article className="flex animate-fade-in items-start gap-3">
      {agentAvatar}
      <div className="min-w-0 flex-1 overflow-hidden rounded-2xl rounded-tl-md border border-[var(--app-line)] bg-white shadow-[0_8px_24px_-20px_rgba(19,32,26,0.5)]">
        <div className="flex min-h-[42px] items-center justify-between gap-3 border-b border-[var(--app-line)] bg-[#fbfdfb] px-4 text-xs font-semibold text-[var(--app-muted)]">
          <span className="flex items-center gap-2">Agent 回答</span>
          {!isStreaming && message.content && <CopyButton text={message.content} />}
        </div>
        <div className="space-y-3 p-4">
          <PersistenceNotice message={message} />
          {(message.termination || message.stopRequest || message.executionUncertain) && (
            <div className="execution-boundary" role="status">
              <strong>{executionPresentation(message).label}</strong>
              {message.termination && <p>{message.termination.code} · {message.termination.message}</p>}
              {message.stopRequest && <p>{stopRequestNotice(message.stopRequest, message.executionUncertain)}</p>}
              {message.executionUncertain && <p>{UNCERTAIN_NOTICE}</p>}
              {message.termination && <p>本次请求触发终止条件；已有内容保留，可能是不完整回答。进行中的调用需返回后停止，已执行写操作不会回滚。</p>}
            </div>
          )}
          {message.steps.length > 0 && <SkillSteps steps={message.steps} active={isStreaming && !message.stopRequest && !message.termination} />}

          {isStreaming && message.steps.length === 0 && <ThinkingDots />}

          {isStreaming && message.steps.length > 0 && !message.content && (
            <div className="flex items-center gap-2 text-xs text-[var(--app-subtle)]">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#0f766e]" />
              正在生成回答…
            </div>
          )}

          {message.queryResults?.map((table) => <QueryResults key={table.result_id} table={table} />)}

          {message.content && (
            <div className="prose-chat">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
            </div>
          )}

          {!isStreaming && (message.requestSummary || message.timings) && (
            <PerformanceDetails summary={message.requestSummary} timings={message.timings} />
          )}
        </div>
      </div>
    </article>
  )
}