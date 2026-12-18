import { CheckCircle2, ChevronDown, Circle, Loader2, XCircle } from 'lucide-react'
import { SkillStep, SKILL_LABELS } from '../types'
import { formatDuration } from '../format'

interface Props {
  steps: SkillStep[]
  active?: boolean
}

const statusClass: Record<SkillStep['status'], string> = {
  thinking: 'text-[var(--app-subtle)] bg-white border-[var(--app-line)]',
  calling: 'text-[#2c5fa3] bg-[var(--app-blue-soft)] border-[#c3d7f1]',
  done: 'text-[#0f766e] bg-[var(--app-green-soft)] border-[#b9e2da]',
  error: 'text-[#b64242] bg-red-50 border-red-200',
}

const statusText: Record<SkillStep['status'], string> = {
  thinking: '准备调用',
  calling: '执行中',
  done: '已完成',
  error: '执行失败',
}

function StatusIcon({ status }: { status: SkillStep['status'] }) {
  switch (status) {
    case 'thinking': return <Circle className="h-3.5 w-3.5 animate-pulse" />
    case 'calling': return <Loader2 className="h-3.5 w-3.5 animate-spin" />
    case 'done': return <CheckCircle2 className="h-3.5 w-3.5" />
    case 'error': return <XCircle className="h-3.5 w-3.5" />
  }
}

export function SkillSteps({ steps, active = true }: Props) {
  return (
    <div className="space-y-2.5 border-b border-[var(--app-line)] pb-3">
      <div className="flex items-center justify-between gap-3 text-xs font-semibold text-[var(--app-muted)]">
        <span className="flex items-center gap-1.5">
          <span className={`h-1.5 w-1.5 rounded-full ${active ? 'animate-pulse bg-[#0f766e]' : 'bg-[var(--app-subtle)]'}`} aria-hidden="true" />
          执行链路
        </span>
        <span className="rounded-full bg-[var(--app-strong)] px-2 py-0.5 text-[11px] font-medium text-[var(--app-muted)]">{steps.length} 步</span>
      </div>

      <div className="grid gap-1.5">
        {steps.map((step, index) => {
          const hasDetail = Boolean(step.detail?.trim())
          const unconfirmed = !active && (step.status === 'calling' || step.status === 'thinking')
          const shownStatus = unconfirmed ? 'thinking' : step.status

          return (
            <details key={`${step.skill}-${index}`} className="group rounded-xl border border-[var(--app-line)] bg-[var(--app-soft)] transition-colors open:bg-white">
              <summary
                onClick={(event) => {
                  if (!hasDetail) event.preventDefault()
                }}
                className={`grid min-h-[48px] list-none grid-cols-[28px_minmax(0,1fr)_auto_auto] items-center gap-2.5 px-2.5 py-2 [&::-webkit-details-marker]:hidden ${hasDetail ? 'cursor-pointer' : 'cursor-default'}`}
              >
                <span className={`flex h-7 w-7 items-center justify-center rounded-lg border ${statusClass[shownStatus]}`}>
                  {unconfirmed ? <Circle className="h-3.5 w-3.5" /> : <StatusIcon status={step.status} />}
                </span>
                <div className="min-w-0">
                  <div className="truncate text-[13px] font-semibold text-[var(--app-text)]">
                    {SKILL_LABELS[step.skill] ?? step.skill}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-[var(--app-muted)]">
                    {unconfirmed ? '状态未确认 · 流已结束' : statusText[step.status]}
                  </div>
                </div>
                {step.duration_ms != null && (
                  <span className="rounded-md bg-white px-1.5 py-0.5 text-[11px] tabular-nums text-[var(--app-muted)] ring-1 ring-inset ring-[var(--app-line)]">{formatDuration(step.duration_ms)}</span>
                )}
                {hasDetail ? (
                  <ChevronDown className="h-3.5 w-3.5 text-[var(--app-subtle)] transition-transform group-open:rotate-180" aria-hidden="true" />
                ) : (
                  <span className="h-3.5 w-3.5" />
                )}
              </summary>
              {hasDetail && (
                <pre className="max-h-44 overflow-auto whitespace-pre-wrap break-words border-t border-[var(--app-line)] bg-white px-3 py-2 font-mono text-[11px] leading-relaxed text-[var(--app-muted)] scrollbar-thin">
                  {step.detail}
                </pre>
              )}
            </details>
          )
        })}
      </div>
    </div>
  )
}