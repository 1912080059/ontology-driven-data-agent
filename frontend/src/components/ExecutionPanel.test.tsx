import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ExecutionPanel } from './ExecutionPanel'
import { MessageBubble } from './MessageBubble'
import { executionPresentation, formatExecutionMs, STOP_NOTICE, stopRequestNotice, UNCERTAIN_NOTICE } from '../execution'
import { assistant, snapshot, summary } from '../test/executionFixtures'

afterEach(cleanup)

describe('execution display rules', () => {
  it('shows sampled quota, time, queue and write/cooperative boundaries', () => {
    const onStop = vi.fn()
    render(<ExecutionPanel message={assistant({ execution: snapshot() })} active onStop={onStop} />)
    expect(screen.getByText('运行中')).toBeTruthy()
    expect(screen.getByText('2 / 4')).toBeTruthy()
    expect(screen.getByText('8.8 s')).toBeTruthy()
    expect(screen.getByText('排队时间')).toBeTruthy()
    expect(screen.getByText('0.3 s')).toBeTruthy()
    expect(screen.getByText(/tool · 写操作 · 不会回滚/)).toBeTruthy()
    expect(screen.getByText(/仅在检查点停止/)).toBeTruthy()
    expect(screen.getByRole('meter').getAttribute('aria-valuenow')).toBe('50')
    fireEvent.click(screen.getByRole('button', { name: '请求停止当前运行' }))
    expect(onStop).toHaveBeenCalledTimes(1)
  })

  it('keeps legacy protocol values unknown rather than inventing a budget or trust score', () => {
    render(<ExecutionPanel message={assistant({ status: 'complete', requestSummary: summary() })} active={false} onStop={vi.fn()} />)
    expect(screen.getByText(/兼容旧协议/)).toBeTruthy()
    expect(screen.queryByRole('meter')).toBeNull()
    expect(screen.getByText(/不代表答案正确/)).toBeTruthy()
    expect((screen.getByRole('button') as HTMLButtonElement).disabled).toBe(true)
    expect(formatExecutionMs(undefined)).toBe('—')
    expect(formatExecutionMs(null)).toBe('—')
  })

  it('distinguishes accepted cancellation from actual backend completion', () => {
    render(<ExecutionPanel message={assistant({ execution: snapshot(), stopRequest: { status: 'accepted' } })} active={false} onStop={vi.fn()} />)
    expect(screen.getByText('停止已受理 · 未确认结束')).toBeTruthy()
    expect(screen.getByText(stopRequestNotice({ status: 'accepted' })!)).toBeTruthy()
    expect(screen.queryByText('运行已结束')).toBeNull()
    expect(screen.getByText('execute_sql')).toBeTruthy()
  })

  it('shows cancellation failure without claiming success', () => {
    render(<ExecutionPanel message={assistant({ stopRequest: { status: 'failed', detail: 'HTTP 503' } })} active={false} onStop={vi.fn()} />)
    expect(screen.getByText(/仅已中断前端连接，后端可能仍在执行/)).toBeTruthy()
    expect(screen.queryByText(STOP_NOTICE)).toBeNull()
  })

  it.each([
    ['queued', '排队等待'],
    ['pending_confirmation', '等待确认'],
    ['error', '运行失败'],
  ])('labels %s without deriving answer correctness', (state, label) => {
    expect(executionPresentation(assistant({ execution: snapshot({ state }) }), true).label).toBe(label)
  })

  it('does not present a disconnected running snapshot as live execution', () => {
    expect(executionPresentation(assistant({ execution: snapshot(), status: 'complete' }), false).label)
      .toBe('连接已结束 · 后端状态未确认')
  })

  it('shows pending confirmation even when the transport has completed', () => {
    expect(executionPresentation(assistant({ status: 'complete', awaitingConfirmation: true }), false).label).toBe('等待确认')
    expect(executionPresentation(assistant({
      status: 'complete', awaitingConfirmation: true,
      execution: snapshot({ state: 'completed', in_flight: null }),
    })).label).toBe('等待确认')
  })

  it.each([
    ['error', '运行失败'], ['pending_confirmation', '等待确认'], ['success', '运行已结束'],
  ])('uses completed snapshot business status %s instead of assuming success', (status, label) => {
    expect(executionPresentation(assistant({ execution: snapshot({ state: 'completed', status, in_flight: null }) })).label).toBe(label)
  })

  it.each([
    ['cancelled', '请求触发取消'], ['deadline_exceeded', '运行时限已耗尽'],
    ['tool_budget_exceeded', '工具调用配额已耗尽'],
  ])('recognizes %s without requiring stop_code', (state, label) => {
    expect(executionPresentation(assistant({ execution: snapshot({ state, in_flight: null, cancellation_requested: true }) })).label).toBe(label)
  })

  it.each([
    ['cancelled', '请求触发取消'], ['deadline_exceeded', '运行时限已耗尽'],
    ['tool_budget_exceeded', '工具调用配额已耗尽'], ['pending_confirmation', '等待确认'],
  ] as const)('recognizes legacy summary status %s without a snapshot', (status, label) => {
    expect(executionPresentation(assistant({ status: 'complete', requestSummary: { ...summary(), status } })).label).toBe(label)
  })

  it.each(['stopping', 'cancelled', 'completed', 'deadline_exceeded', 'tool_budget_exceeded'])('never calls %s ended while an operation is in flight', (state) => {
    const message = assistant({ execution: snapshot({ state, cancellation_requested: true }) })
    const label = executionPresentation(message, true).label
    expect(label).toContain('等待进行中的调用返回')
    expect(label).not.toContain('已结束')
  })

  it('does not treat stop_reason alone as proof of completion', () => {
    expect(executionPresentation(assistant({ execution: snapshot({ stop_reason: 'reason', in_flight: null }) })).label)
      .toBe('连接已结束 · 后端状态未确认')
    expect(executionPresentation(assistant({ execution: snapshot({ state: 'stopping', in_flight: null }) })).label)
      .toContain('等待后端结束确认')
  })

  it('shows explicit uncertainty after abort even when cancellation was accepted', () => {
    const message = assistant({ status: 'complete', execution: snapshot(), stopRequest: { status: 'accepted' }, executionUncertain: true })
    render(<ExecutionPanel message={message} active={false} onStop={vi.fn()} />)
    expect(screen.getByText('连接已中断 · 后端终态未确认')).toBeTruthy()
    expect(screen.getByText(UNCERTAIN_NOTICE)).toBeTruthy()
    expect(screen.queryByText('运行已结束')).toBeNull()
    expect(stopRequestNotice({ status: 'submitting' })).toContain('尚未获后端受理确认')
  })

  it('retains uncertainty on a cancelled message with partial output', () => {
    render(<MessageBubble message={assistant({
      content: '部分结果', status: 'complete', executionUncertain: true,
      execution: snapshot({ state: 'stopping', stop_code: 'REQUEST_CANCELLED' }),
      termination: { code: 'REQUEST_CANCELLED', message: 'user_cancelled' },
      stopRequest: { status: 'accepted' },
    })} />)
    expect(screen.getByText('部分结果')).toBeTruthy()
    expect(screen.getByText(UNCERTAIN_NOTICE)).toBeTruthy()
    expect(screen.getByText(/等待进行中的调用返回/)).toBeTruthy()
  })

  it.each(['REQUEST_CANCELLED', 'DEADLINE_EXCEEDED', 'TOOL_BUDGET_EXCEEDED'])('shows %s and preserves partial output with no retry action', (code) => {
    render(<MessageBubble message={assistant({
      content: '已有部分回答', status: code === 'REQUEST_CANCELLED' ? 'complete' : 'error',
      steps: [{ skill: 'execute_sql', status: 'calling' }],
      termination: { code, message: '后端终止原因' }, retryInput: { text: '不应允许重试' },
    })} onRetry={vi.fn()} />)
    expect(screen.getByText('已有部分回答')).toBeTruthy()
    expect(screen.getByText(`${code} · 后端终止原因`)).toBeTruthy()
    expect(screen.getByText(/可能是不完整回答/)).toBeTruthy()
    expect(screen.getByText('状态未确认 · 流已结束')).toBeTruthy()
    expect(screen.queryByText('执行中')).toBeNull()
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull()
  })
})