import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { MessageBubble } from './MessageBubble'
import { assistant } from '../test/executionFixtures'

afterEach(cleanup)

describe('session persistence warning', () => {
  it.each(['memory_only', 'unconfirmed'] as const)('shows %s alongside the answer without replay controls', (status) => {
    render(<MessageBubble message={assistant({
      content: '业务答案保留', status: 'complete', sessionPersistence: { status },
      retryInput: { text: '确认执行', confirmToken: 'write-token' },
    })} onRetry={vi.fn()} />)
    expect(screen.getByText('业务答案保留')).toBeTruthy()
    expect(screen.getByRole('status').textContent).toContain('已有回答保留')
    expect(screen.getByText(status === 'memory_only' ? '会话仅保留在服务内存' : '会话保存结果未确认')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull()
    expect(screen.queryByText('请求失败')).toBeNull()
  })

  it('keeps termination visible independently of save warning', () => {
    render(<MessageBubble message={assistant({
      content: '部分结果', status: 'error', sessionPersistence: { status: 'unconfirmed' },
      termination: { code: 'TOOL_BUDGET_EXCEEDED', message: '工具配额耗尽' },
    })} />)
    expect(screen.getByText('部分结果')).toBeTruthy()
    expect(screen.getByText('TOOL_BUDGET_EXCEEDED · 工具配额耗尽')).toBeTruthy()
    expect(screen.getByText('会话保存结果未确认')).toBeTruthy()
  })

  it('retains the business error but hides unsafe retry even with stale retryInput', () => {
    render(<MessageBubble message={assistant({
      content: '部分结果', status: 'error', errorText: '业务错误',
      sessionPersistence: { status: 'memory_only' }, retryInput: { text: '确认执行' },
    })} onRetry={vi.fn()} />)
    expect(screen.getByText('业务错误')).toBeTruthy()
    expect(screen.getByText('会话仅保留在服务内存')).toBeTruthy()
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull()
  })

  it('does not label acknowledged Redis acceptance as disk durability', () => {
    render(<MessageBubble message={assistant({
      content: '业务答案', status: 'complete', sessionPersistence: { status: 'saved' },
    })} />)
    expect(screen.getByText('业务答案')).toBeTruthy()
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.queryByText(/磁盘|永久|恰好一次/)).toBeNull()
  })
})