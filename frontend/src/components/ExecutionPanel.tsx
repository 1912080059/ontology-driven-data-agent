import { Activity, Square } from 'lucide-react'
import { ChatMessage } from '../types'
import { executionPresentation, formatExecutionMs, STOP_NOTICE, stopRequestNotice, UNCERTAIN_NOTICE } from '../execution'

interface Props {
  message?: ChatMessage
  active: boolean
  onStop: () => void
}

export function ExecutionPanel({ message, active, onStop }: Props) {
  const execution = message?.execution ?? message?.requestSummary?.execution
  const presentation = executionPresentation(message, active)
  const notice = stopRequestNotice(message?.stopRequest, message?.executionUncertain)
  const quota = execution && execution.max_tool_calls > 0
    ? Math.min(100, Math.max(0, execution.tool_calls / execution.max_tool_calls * 100)) : 0
  const requestId = message?.requestId ?? execution?.request_id ?? message?.requestSummary?.request_id

  return (
    <section className="execution-panel" aria-label="运行控制与审计">
      <header className="execution-panel__header">
        <h2><Activity size={14} aria-hidden="true" />运行控制与审计</h2>
        <button type="button" onClick={onStop} disabled={!active || Boolean(message?.stopRequest) || Boolean(message?.termination)}
          aria-label="请求停止当前运行" title="协作式停止不保证立即中断，写操作不会回滚">
          <Square size={11} aria-hidden="true" />请求停止
        </button>
      </header>
      <div className={`execution-state execution-state--${presentation.tone}`} role="status">
        <span aria-hidden="true" className="execution-state__dot" />{presentation.label}
      </div>
      <div className="execution-request-id" title={requestId}>REQUEST · {requestId || '尚未取得请求 ID'}</div>

      {!execution ? (
        <p className="execution-note">{active ? '等待后端运行快照。' : '未提供运行快照（兼容旧协议）。'}配额、时限和排队时间未知。</p>
      ) : (
        <>
          <div className="execution-quota">
            <div><span>工具调用配额</span><strong>{execution.tool_calls} / {execution.max_tool_calls}</strong></div>
            <div className="execution-meter" role="meter" aria-label="工具配额使用比例" aria-valuemin={0} aria-valuemax={100} aria-valuenow={quota}
              aria-valuetext={`已用 ${execution.tool_calls} 次，上限 ${execution.max_tool_calls} 次`}>
              <span style={{ width: `${quota}%` }} />
            </div>
          </div>
          <dl className="execution-metrics">
            <div><dt>剩余时间</dt><dd>{formatExecutionMs(execution.remaining_ms)}</dd></div>
            <div><dt>运行时限</dt><dd>{formatExecutionMs(execution.timeout_ms)}</dd></div>
            <div><dt>已用时间</dt><dd>{formatExecutionMs(execution.elapsed_ms)}</dd></div>
            <div><dt>排队时间</dt><dd>{formatExecutionMs(execution.queue_wait_ms)}</dd></div>
          </dl>
          <p className="execution-note">截至最近后端快照；非实时倒计时。state: {execution.state}</p>
          <div className={`execution-flight ${execution.in_flight?.is_write ? 'execution-flight--write' : ''}`}>
            <span>采样时进行中</span>
            {execution.in_flight ? <>
              <strong>{execution.in_flight.name}</strong>
              <span>{execution.in_flight.kind} · {execution.in_flight.is_write ? '写操作 · 不会回滚' : '非写调用'}</span>
            </> : <strong>无进行中的调用</strong>}
          </div>
          <p className="execution-note">{execution.cooperative
            ? '协作式停止：仅在检查点停止，进行中的调用需返回后才能停止。'
            : '后端未声明协作式停止，不能保证立即中断。'}已执行写操作不会回滚。</p>
        </>
      )}
      {(message?.termination || execution?.stop_reason || execution?.stop_code) && (
        <div className="execution-boundary">
          <strong>停止原因 · {message?.termination?.code || execution?.stop_code || '未提供代码'}</strong>
          <p>{message?.termination?.message || execution?.stop_reason || '未提供原因'}</p>
        </div>
      )}
      {(notice || execution?.cancellation_requested) && (
        <p className="execution-boundary" role="status">{notice || STOP_NOTICE}</p>
      )}
      {message?.executionUncertain && <p className="execution-boundary" role="status">{UNCERTAIN_NOTICE}</p>}
      <p className="execution-note">运行状态仅用于执行审计，不代表答案正确；请结合工具结果核验。</p>
    </section>
  )
}