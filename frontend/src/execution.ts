import { ChatMessage, ExecutionSnapshot } from './types'

export const STOP_NOTICE = '已请求停止；进行中的调用需返回后停止，已执行写操作不会回滚'
export const UNCERTAIN_NOTICE = '前端连接已中断，可能丢失 SSE 终态；后端是否结束未确认（uncertain），仍可能在执行，已执行写操作不会回滚。'
export const TERMINAL_LABELS: Record<string, string> = {
  REQUEST_CANCELLED: '请求触发取消',
  DEADLINE_EXCEEDED: '运行时限已耗尽',
  TOOL_BUDGET_EXCEEDED: '工具调用配额已耗尽',
}

export function isTerminalCode(code: unknown): code is string {
  return typeof code === 'string' && Object.prototype.hasOwnProperty.call(TERMINAL_LABELS, code)
}

export function stopRequestNotice(stop: ChatMessage['stopRequest'], uncertain = false): string | undefined {
  if (!stop) return undefined
  if (stop.status === 'failed') return `停止请求未获确认：${stop.detail || '网络异常'}。仅已中断前端连接，后端可能仍在执行；已执行写操作不会回滚。`
  if (stop.status === 'unavailable') return '尚未取得请求 ID，无法发送后端停止请求。仅已中断前端连接，后端可能仍在执行；已执行写操作不会回滚。'
  const notice = stop.status === 'submitting' ? '正在发送停止请求，尚未获后端受理确认。' : `停止请求已受理。${STOP_NOTICE}`
  return uncertain ? `${notice}是否结束仍需后端确认。` : notice
}

const STOP_STATES: Record<string, string> = {
  cancelled: 'REQUEST_CANCELLED', deadline_exceeded: 'DEADLINE_EXCEEDED',
  timeout: 'DEADLINE_EXCEEDED', tool_budget_exceeded: 'TOOL_BUDGET_EXCEEDED',
}

const FINISHED_STATES = [
  'completed', 'complete', 'finished', 'stopped', 'cancelled', 'success',
  'deadline_exceeded', 'tool_budget_exceeded',
]

export function statusStopCode(status?: string | null): string | undefined {
  return status && Object.prototype.hasOwnProperty.call(STOP_STATES, status) ? STOP_STATES[status] : undefined
}

export function executionStopCode(execution?: ExecutionSnapshot): string | undefined {
  if (execution && isTerminalCode(execution.stop_code)) return execution.stop_code
  return statusStopCode(execution?.state) ?? statusStopCode(execution?.status)
}

export function executionFinished(execution?: ExecutionSnapshot): boolean {
  return Boolean(execution && !execution.in_flight && FINISHED_STATES.includes(execution.state))
}

export function executionPresentation(message?: ChatMessage, active = false) {
  const execution = message?.execution ?? message?.requestSummary?.execution
  const status = execution?.status ?? message?.requestSummary?.status
  const code = message?.termination?.code ?? executionStopCode(execution) ?? statusStopCode(status)
  const stopping = execution?.state === 'stopping' || Boolean(execution?.in_flight && (
    code || execution.cancellation_requested || execution.stop_reason || FINISHED_STATES.includes(execution.state)
  ))
  if (stopping) {
    return { label: `${code && isTerminalCode(code) ? TERMINAL_LABELS[code] : '正在停止'} · ${execution?.in_flight ? '等待进行中的调用返回' : '等待后端结束确认'}${message?.executionUncertain || !active ? ' · 终态未确认' : ''}`,
      tone: code && code !== 'REQUEST_CANCELLED' ? 'danger' : 'warning' }
  }
  if (message?.executionUncertain) return { label: '连接已中断 · 后端终态未确认', tone: 'warning' }
  if (code && isTerminalCode(code)) {
    return { label: TERMINAL_LABELS[code], tone: code === 'REQUEST_CANCELLED' ? 'warning' : 'danger' }
  }
  if (executionFinished(execution)) {
    if (status === 'error' || ['error', 'failed'].includes(execution?.state ?? '')) return { label: '运行失败', tone: 'danger' }
    if (status === 'pending_confirmation' || (execution?.status == null && message?.awaitingConfirmation)) return { label: '等待确认', tone: 'warning' }
    return { label: '运行已结束', tone: 'neutral' }
  }
  if (message?.stopRequest) {
    return { label: message.stopRequest.status === 'accepted' ? '停止已受理 · 未确认结束'
      : message.stopRequest.status === 'submitting' ? '正在请求停止'
      : '后端停止未确认', tone: 'warning' }
  }
  if (execution?.cancellation_requested) return { label: '已请求停止 · 等待调用返回', tone: 'warning' }
  if (message?.awaitingConfirmation || status === 'pending_confirmation' || ['pending_confirmation', 'awaiting_confirmation', 'waiting_confirmation'].includes(execution?.state ?? '')) {
    return { label: '等待确认', tone: 'warning' }
  }
  if (message?.status === 'error' || ['error', 'failed'].includes(execution?.state ?? '') || status === 'error') {
    return { label: '运行失败', tone: 'danger' }
  }
  if (active) return { label: execution?.state === 'queued' ? '排队等待' : '运行中', tone: 'running' }
  if (execution) {
    return { label: '连接已结束 · 后端状态未确认', tone: 'warning' }
  }
  return { label: message ? '响应已结束' : '等待请求', tone: 'neutral' }
}

export function formatExecutionMs(value?: number | null): string {
  return value == null || !Number.isFinite(value) ? '—' : `${(Math.max(0, value) / 1000).toFixed(1)} s`
}