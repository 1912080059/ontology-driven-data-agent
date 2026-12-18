import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useStreamingChat } from './useStreamingChat'
import { useChatStore } from '../store'
import { snapshot, summary } from '../test/executionFixtures'
import { executionPresentation } from '../execution'

const encoder = new TextEncoder()
const interruptedNotice = '事件流中断，在途操作仍可能完成；核实后再操作'

function sse(event: object): string {
  return `data: ${JSON.stringify(event)}\n\n`
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

function activeStream(events: object[]): Response {
  return new Response(new ReadableStream<Uint8Array>({
    start(controller) { events.forEach((event) => controller.enqueue(encoder.encode(sse(event)))) },
  }))
}

function streamResponse(chunks: string[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)))
      controller.close()
    },
  })
  return new Response(stream, { status: 200 })
}

function disconnectedResponse(events: object[]): Response {
  let index = 0
  return new Response(new ReadableStream<Uint8Array>({
    pull(controller) {
      if (index < events.length) controller.enqueue(encoder.encode(sse(events[index++])))
      else controller.error(new TypeError('network connection lost'))
    },
  }))
}

describe('useStreamingChat', () => {
  beforeEach(() => {
    localStorage.clear()
    useChatStore.getState().reset()
    vi.restoreAllMocks()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('keeps complete structured query rows from SSE independently of the short answer', async () => {
    const table = { result_id: 'R1', columns: ['id'], row_count: 24,
      rows: Array.from({ length: 24 }, (_, i) => ({ id: `order-${i}` })) }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'session', request_id: 'table-request', session_id: 'table-session' }),
      sse({ type: 'query_result', table }),
      sse({ type: 'answer', text: '本次返回 24 条订单。' }),
      sse({ type: 'done' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询销售订单') })
    const message = useChatStore.getState().messages.slice(-1)[0]
    expect(message.content).toBe('本次返回 24 条订单。')
    expect(message.queryResults).toEqual([table])
    expect(message.status).toBe('complete')
    useChatStore.getState().hydrateSession('table-session', [message], null)
    expect(useChatStore.getState().messages[0].queryResults?.[0].rows).toHaveLength(24)
  })

  it.each(['saved', 'memory_only', 'unconfirmed', 'legacy'])('separates persistence %s from the completed answer', async (status) => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'session', request_id: 'persistence', session_id: 's' }),
      sse({ type: 'answer', text: '业务已完成' }),
      sse(status === 'legacy'
        ? { type: 'error', code: 'SESSION_SAVE_FAILED', message: '保存异常', hint: '重试' }
        : { type: 'session_persistence', status, retryable: false }),
      sse({ type: 'done' }),
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认执行', 'write-token') })
    const message = useChatStore.getState().messages.slice(-1)[0]
    expect(message).toMatchObject({ content: '业务已完成', status: 'complete',
      sessionPersistence: { status: status === 'legacy' ? 'unconfirmed' : status } })
    expect(message.retryInput).toBeUndefined()
    expect(message.errorText).toBeUndefined()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it.each(['memory_only', 'unconfirmed', 'legacy'])('preserves termination and partial answer with %s persistence', async (status) => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'answer_chunk', text: '部分业务结果' }),
      sse({ type: 'error', code: 'DEADLINE_EXCEEDED', message: '时限耗尽' }),
      sse(status === 'legacy'
        ? { type: 'error', code: 'SESSION_SAVE_FAILED', message: 'save failed' }
        : { type: 'session_persistence', status }),
      sse({ type: 'done' }),
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认执行', 'write-token') })
    const message = useChatStore.getState().messages.slice(-1)[0]
    expect(message).toMatchObject({ content: '部分业务结果', status: 'error',
      termination: { code: 'DEADLINE_EXCEEDED', message: '时限耗尽' },
      sessionPersistence: { status: status === 'legacy' ? 'unconfirmed' : status } })
    expect(message.retryInput).toBeUndefined()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('does not replay legacy HTTP SESSION_SAVE_FAILED', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 'SESSION_SAVE_FAILED', message: 'save failed', hint: '重试',
    }), { status: 500 }))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认写入', 'write-token') })
    const message = useChatStore.getState().messages.slice(-1)[0]
    expect(message).toMatchObject({ sessionPersistence: { status: 'unconfirmed' } })
    expect(message.content).toContain('未收到业务答案')
    expect(message.retryInput).toBeUndefined()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('ignores a persistence receipt from a different request', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'session', request_id: 'current', session_id: 's' }),
      sse({ type: 'answer', text: '当前答案' }),
      sse({ type: 'session_persistence', request_id: 'other', status: 'memory_only' }),
      sse({ type: 'done', request_id: 'current' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    expect(useChatStore.getState().messages.slice(-1)[0].sessionPersistence).toBeUndefined()
  })

  it.each(['future_status', null])('treats unknown persistence status %s as unconfirmed', async (status) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'answer', text: '当前答案' }),
      sse({ type: 'session_persistence', status, retryable: true }),
      sse({ type: 'done' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      status: 'complete', content: '当前答案', sessionPersistence: { status: 'unconfirmed' },
    })
  })

  it('parses split SSE chunks, skips malformed JSON, and keeps processing events', async () => {
    useChatStore.getState().setSessionId('existing-session')
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      'data: {"type":"session","session_id":"restored-',
      'session"}\n\n',
      'data: not-json\n\n',
      'data: {"type":"thinking","skill":"semantic_retrieval"}\n\n',
      'data: {"type":"skill_start","skill":"semantic_retrieval","params_preview":"{\\"q\\":1}"}\n\n',
      'data: {"type":"skill_end","skill":"semantic_retrieval","success":true,"duration_ms":12,"result_preview":"ok"}\n\n',
      'data: {"type":"answer_chunk","text":"企业"}\n\n',
      'data: {"type":"pending_confirmation","confirm_token":"confirm-1","plan":"修改企业","tool":"func_execute"}\n\n',
      'data: {"type":"answer","text":"企业信息"}\n\n',
      'data: {"type":"done"}\n\n',
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())

    await act(async () => {
      await result.current.sendMessage('查询企业', 'original-confirm')
    })

    const request = fetchMock.mock.calls[0][1] as RequestInit
    expect(JSON.parse(request.body as string)).toEqual({
      message: '查询企业',
      session_id: 'existing-session',
      confirm_token: 'original-confirm',
    })

    const state = useChatStore.getState()
    expect(state.sessionId).toBe('restored-session')
    expect(state.isLoading).toBe(false)
    expect(state.abortController).toBeNull()
    expect(state.pendingConfirm).toEqual({
      token: 'confirm-1',
      plan: '修改企业',
      tool: 'func_execute',
    })
    expect(state.messages.slice(-1)[0]).toMatchObject({
      role: 'assistant',
      content: '企业信息',
      status: 'complete',
      steps: [
        {
          skill: 'semantic_retrieval',
          status: 'done',
          duration_ms: 12,
          detail: '出参:\nok',
        },
      ],
    })
  })

  it('preserves distinct details for repeated retrievals and a failed query retry', async () => {
    const calls = [
      { skill: 'semantic_retrieval', params: '产品、工作中心', result: 'P3', success: true },
      { skill: 'semantic_retrieval', params: '产品、工序', result: 'P4', success: true },
      { skill: 'semantic_retrieval', params: '工艺路线、工作中心', result: 'P5', success: true },
      { skill: 'semantic_retrieval', params: '产品、工艺路线', result: 'P6', success: true },
      { skill: 'query_data', params: '工艺路线.id', result: 'ambiguous id', success: false },
      { skill: 'query_data', params: '工序.sequence', result: '两条工序', success: true },
    ]
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      ...calls.flatMap((call, index) => [
        // 同一轮多个调用、以及没有 thinking 事件的调用都要独立保留。
        ...(index % 2 === 0 ? [sse({ type: 'thinking', skill: call.skill })] : []),
        sse({ type: 'skill_start', skill: call.skill, params_preview: call.params }),
        sse({ type: 'skill_end', skill: call.skill, params_preview: call.params,
          success: call.success, duration_ms: index + 10,
          ...(call.success ? { result_preview: call.result } : { error_msg: call.result }) }),
      ]),
      sse({ type: 'done' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('FusionServer 2288 工艺路线') })
    expect(useChatStore.getState().messages.slice(-1)[0].steps).toEqual(
      calls.map((call, index) => ({
        skill: call.skill, status: call.success ? 'done' : 'error', duration_ms: index + 10,
        detail: `入参:\n${call.params}\n\n${call.success ? '出参' : '错误'}:\n${call.result}`,
      })),
    )
  })

  it('records an actionable retry when the HTTP response fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({
        code: 'LLM_TIMEOUT',
        message: '模型超时',
        hint: '稍后重试',
      }),
      {
        status: 503,
        headers: { 'Content-Type': 'application/json' },
      },
    )))
    const { result } = renderHook(() => useStreamingChat())

    await act(async () => {
      await result.current.sendMessage('查询企业', 'confirm-2')
    })

    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      status: 'error',
      content: '[LLM_TIMEOUT] 模型超时\n\n建议：稍后重试',
      retryInput: { text: '查询企业', confirmToken: 'confirm-2' },
    })
    expect(useChatStore.getState().isLoading).toBe(false)
    expect(useChatStore.getState().abortController).toBeNull()
  })

  it.each(['STREAM_BACKPRESSURE', 'STREAM_SERIALIZATION_FAILED'])('fails closed for SSE %s without losing partial output', async (code) => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([[
      sse({ type: 'execution_status', execution: snapshot() }),
      sse({ type: 'pending_confirmation', confirm_token: 'old-token', plan: '写操作' }),
      sse({ type: 'answer_chunk', text: '部分回答' }),
      sse({ type: 'error', code, message: '内部错误', hint: '重试' }),
      // 同一网络 chunk 中的迟到事件也不能覆盖错误或恢复写操作入口。
      sse({ type: 'answer', text: '全部完成' }),
      sse({ type: 'request_summary', ...summary(snapshot({ state: 'completed', in_flight: null })) }),
      sse({ type: 'pending_confirmation', confirm_token: 'late-token', plan: '重复写操作' }),
      sse({ type: 'done' }),
    ].join('')]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认写操作', 'original-token') })
    const state = useChatStore.getState()
    const message = state.messages.slice(-1)[0]!
    expect(message).toMatchObject({
      content: '部分回答', status: 'error', errorText: `[${code}] ${interruptedNotice}`,
      executionUncertain: true, awaitingConfirmation: false,
      execution: { state: 'running', in_flight: { is_write: true } },
    })
    expect(message.termination).toBeUndefined()
    expect(message.retryInput).toBeUndefined()
    expect(executionPresentation(message).label).toContain('终态未确认')
    expect(state.pendingConfirm).toBeNull()
    expect(state.isLoading).toBe(false)
    expect(state.abortController).toBeNull()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('does not treat a preceding completed snapshot as proof after a fail-closed stream error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'execution_status', execution: snapshot({ state: 'completed', in_flight: null }) }),
      sse({ type: 'answer', text: '已有回答' }),
      sse({ type: 'error', code: 'STREAM_BACKPRESSURE' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message).toMatchObject({ content: '已有回答', status: 'error', executionUncertain: true })
    expect(executionPresentation(message).label).not.toBe('运行已结束')
  })

  it.each(['STREAM_BACKPRESSURE', 'STREAM_SERIALIZATION_FAILED'])('does not retry HTTP %s either', async (code) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code }), { status: 503 })))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认', 'write-token') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message).toMatchObject({ errorText: `[${code}] ${interruptedNotice}`, executionUncertain: true })
    expect(message.retryInput).toBeUndefined()
  })

  it.each(['empty', 'partial', 'confirmation', 'in-flight-answer', 'in-flight-summary', 'generic-error', 'wrong-done'])('marks natural EOF without done uncertain: %s', async (kind) => {
    const events: object[] = kind === 'empty' ? [] : [
      { type: 'execution_status', execution: snapshot() },
      { type: 'answer_chunk', text: '部分回答' },
    ]
    if (kind === 'confirmation') events.push({ type: 'pending_confirmation', confirm_token: 'token', plan: '写操作' })
    if (kind === 'in-flight-answer') events.push({ type: 'answer', text: '表面完成' })
    if (kind === 'in-flight-summary') events.push({ type: 'request_summary', ...summary() })
    if (kind === 'generic-error') events.push({ type: 'error', code: 'LLM_TIMEOUT', message: '超时' })
    if (kind === 'wrong-done') events.push({ type: 'done', request_id: 'other-request' })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(events.map(sse))))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('写操作', 'write-token') })
    const state = useChatStore.getState()
    const message = state.messages.slice(-1)[0]!
    expect(message).toMatchObject({ status: 'error', errorText: interruptedNotice, executionUncertain: true, awaitingConfirmation: false })
    expect(message.retryInput).toBeUndefined()
    if (kind !== 'empty') expect(message.content).toBe(kind === 'in-flight-answer' ? '表面完成' : '部分回答')
    expect(state.pendingConfirm).toBeNull()
    expect(state.isLoading).toBe(false)
  })

  it.each(['answer', 'answer_cached', 'summary', 'confirmation-summary'])('accepts a normal legacy %s without inventing a done requirement', async (kind) => {
    const events: object[] = kind === 'summary' ? [{ type: 'request_summary', ...summary() }]
      : kind === 'confirmation-summary' ? [
        { type: 'request_summary', ...summary(), status: 'pending_confirmation' },
        { type: 'pending_confirmation', confirm_token: 'token', plan: '写操作' },
      ] : [{ type: kind, text: '完整回答' }]
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse(events.map(sse))))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message.executionUncertain).not.toBe(true)
    expect(message.errorText).toBeUndefined()
    if (kind === 'confirmation-summary') expect(useChatStore.getState().pendingConfirm?.token).toBe('token')
  })

  it.each([
    [false, undefined], [true, undefined], [false, 'write-token'], [true, 'write-token'],
  ] as const)('never replays after a read failure (request ID received=%s, token=%s)', async (withRequestId, confirmToken) => {
    const fetchMock = vi.fn().mockResolvedValue(disconnectedResponse([
      ...(withRequestId ? [{ type: 'execution_status', execution: snapshot() }] : []),
      { type: 'answer_chunk', text: '部分回答' },
      { type: 'pending_confirmation', confirm_token: 'token', plan: '写操作' },
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认', confirmToken) })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message).toMatchObject({ content: '部分回答', errorText: interruptedNotice, executionUncertain: true, awaitingConfirmation: false })
    expect(message.requestId).toBe(withRequestId ? 'request-1' : undefined)
    expect(message.retryInput).toBeUndefined()
    expect(useChatStore.getState().pendingConfirm).toBeNull()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('does not apply legacy EOF compatibility to a network failure after an answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(disconnectedResponse([
      { type: 'answer', text: '已有回答' },
      { type: 'request_summary', ...summary(snapshot({ state: 'completed', in_flight: null })) },
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message).toMatchObject({ content: '已有回答', errorText: interruptedNotice, executionUncertain: true })
    expect(message.retryInput).toBeUndefined()
  })

  it('keeps a read-only session GET HTTP failure separate from chat stream uncertainty', async () => {
    const state = useChatStore.getState()
    state.appendUserMessage('已有问题')
    const id = state.appendAssistantMessage()
    state.setAnswer(id, '已有回答')
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: '无法读取会话' }), { status: 503 }))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => {
      await expect(result.current.switchSession('session-2')).rejects.toThrow('无法读取会话')
    })
    expect(fetchMock.mock.calls[0][0]).toBe('/api/session/session-2')
    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({ id, content: '已有回答', status: 'complete' })
    expect(useChatStore.getState().messages.slice(-1)[0].executionUncertain).not.toBe(true)
  })

  it.each([undefined, 'write-token'])('does not infer non-dispatch from a fetch rejection (confirmToken=%s)', async (confirmToken) => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('请求', confirmToken) })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message).toMatchObject({ status: 'error', errorText: interruptedNotice, executionUncertain: true })
    expect(message.requestId).toBeUndefined()
    expect(message.retryInput).toBeUndefined()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('treats a successful HTTP response without a body as an interrupted stream', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 200 })))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('确认', 'write-token') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message.executionUncertain).toBe(true)
    expect(message.retryInput).toBeUndefined()
  })

  it('recognizes explicit done even without EOF and ignores subsequent events', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(activeStream([
      { type: 'answer_chunk', text: '回答' },
      { type: 'done' },
      { type: 'pending_confirmation', confirm_token: 'late-token', plan: '错误确认' },
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const state = useChatStore.getState()
    expect(state.isLoading).toBe(false)
    expect(state.pendingConfirm).toBeNull()
    expect(state.messages.slice(-1)[0]).toMatchObject({ content: '回答', status: 'complete' })
    expect(state.messages.slice(-1)[0].executionUncertain).not.toBe(true)
  })

  it('keeps normal SSE error retry when explicit done confirms stream completion', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(streamResponse([
      sse({ type: 'error', code: 'LLM_TIMEOUT', message: '模型超时' }), sse({ type: 'done' }),
    ])).mockResolvedValueOnce(streamResponse([sse({ type: 'answer', text: '重试成功' }), sse({ type: 'done' })]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message.retryInput).toEqual({ text: '查询', confirmToken: undefined })
    expect(message.executionUncertain).not.toBe(true)
    await act(async () => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(useChatStore.getState().messages.slice(-1)[0].content).toBe('重试成功')
  })

  it('stops an active request without marking it as retryable failure', async () => {
    const fetchMock = vi.fn((_url: string, options: RequestInit) => new Promise<Response>((_resolve, reject) => {
      options.signal?.addEventListener('abort', () => {
        reject(new DOMException('aborted', 'AbortError'))
      })
    }))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())

    let request: Promise<void>
    act(() => {
      request = result.current.sendMessage('长时间查询')
    })
    expect(useChatStore.getState().isLoading).toBe(true)
    expect(useChatStore.getState().abortController).not.toBeNull()

    act(() => {
      result.current.stopGeneration()
    })
    await act(async () => {
      await request!
    })

    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      content: '',
      status: 'complete',
      stopRequest: { status: 'unavailable' },
      executionUncertain: true,
    })
    expect(useChatStore.getState().messages.slice(-1)[0]?.retryInput).toBeUndefined()
    expect(useChatStore.getState().isLoading).toBe(false)
    expect(useChatStore.getState().abortController).toBeNull()
  })

  it('initiates authenticated bodyless cancel before abort, preserves text and accepts only 202', async () => {
    const cancellation = deferred<Response>()
    let chatSignal: AbortSignal | undefined
    const fetchMock = vi.fn((url: string, options: RequestInit) => {
      if (url === '/api/chat') {
        chatSignal = options.signal as AbortSignal
        return Promise.resolve(activeStream([
          { type: 'execution_status', execution: snapshot({ request_id: 'request/with space' }) },
          { type: 'answer_chunk', text: '已有部分结果' },
        ]))
      }
      expect(chatSignal?.aborted).toBe(false)
      expect(url).toBe('/api/requests/request%2Fwith%20space/cancel')
      expect(options.method).toBe('POST')
      expect(options.headers).toHaveProperty('X-API-Key')
      expect(options).not.toHaveProperty('body')
      expect(options).not.toHaveProperty('signal')
      return cancellation.promise
    })
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    let request!: Promise<void>
    act(() => { request = result.current.sendMessage('写操作') })
    await waitFor(() => expect(useChatStore.getState().messages.slice(-1)[0]?.content).toBe('已有部分结果'))
    act(() => { result.current.stopGeneration(); result.current.stopGeneration() })
    expect(chatSignal?.aborted).toBe(true)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(useChatStore.getState().messages.slice(-1)[0]?.stopRequest?.status).toBe('submitting')
    await act(async () => {
      cancellation.resolve(new Response(null, { status: 202 }))
      await request
    })
    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      content: '已有部分结果', stopRequest: { status: 'accepted' }, status: 'complete',
      executionUncertain: true,
    })
    expect(useChatStore.getState().messages.slice(-1)[0]?.execution?.state).toBe('running')
    expect(useChatStore.getState().messages.slice(-1)[0]?.retryInput).toBeUndefined()
  })

  it.each(['http', 'network'] as const)('reports cancellation %s failure without claiming backend stopped', async (failure) => {
    vi.stubGlobal('fetch', vi.fn((url: string) => url === '/api/chat'
      ? Promise.resolve(activeStream([{ type: 'execution_status', execution: snapshot() }]))
      : failure === 'http' ? Promise.resolve(new Response(null, { status: 503 })) : Promise.reject(new Error('offline'))))
    const { result } = renderHook(() => useStreamingChat())
    let request!: Promise<void>
    act(() => { request = result.current.sendMessage('查询') })
    await waitFor(() => expect(useChatStore.getState().messages.slice(-1)[0]?.execution).toBeDefined())
    await act(async () => { result.current.stopGeneration(); await request })
    await waitFor(() => expect(useChatStore.getState().messages.slice(-1)[0]?.stopRequest?.status).toBe('failed'))
    expect(useChatStore.getState().messages.slice(-1)[0]?.execution?.state).toBe('running')
  })

  it('ignores late old response/events/finalizer after a new request starts', async () => {
    const oldResponse = deferred<Response>()
    const newResponse = deferred<Response>()
    vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(oldResponse.promise).mockReturnValueOnce(newResponse.promise))
    const { result } = renderHook(() => useStreamingChat())
    let first!: Promise<void>
    let second!: Promise<void>
    act(() => {
      first = result.current.sendMessage('旧问题')
      result.current.stopGeneration()
      second = result.current.sendMessage('新问题')
    })
    const currentId = useChatStore.getState().activeMessageId
    const currentController = useChatStore.getState().abortController
    await act(async () => {
      oldResponse.resolve(streamResponse([
        sse({ type: 'session', session_id: 'stale-session' }),
        sse({ type: 'execution_status', execution: snapshot() }),
        sse({ type: 'pending_confirmation', confirm_token: 'stale-token', plan: 'stale' }),
        sse({ type: 'graph_update', data: { nodes: [{ id: 'stale', label: 'stale' }], edges: [] } }),
        sse({ type: 'answer', text: '过期答案' }),
      ]))
      await first
    })
    expect(useChatStore.getState().activeMessageId).toBe(currentId)
    expect(useChatStore.getState().abortController).toBe(currentController)
    expect(useChatStore.getState().isLoading).toBe(true)
    expect(useChatStore.getState().sessionId).toBeNull()
    expect(useChatStore.getState().pendingConfirm).toBeNull()
    expect(useChatStore.getState().graphData).toBeNull()
    expect(useChatStore.getState().messages.slice(-1)[0]?.execution).toBeUndefined()
    await act(async () => {
      newResponse.resolve(streamResponse([sse({ type: 'answer', text: '新答案' })]))
      await second
    })
    expect(useChatStore.getState().messages.slice(-1)[0]?.content).toBe('新答案')
  })

  it('keeps a late cancel acknowledgement on the old assistant only', async () => {
    const cancellation = deferred<Response>()
    const next = deferred<Response>()
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(activeStream([{ type: 'execution_status', execution: snapshot() }]))
      .mockReturnValueOnce(cancellation.promise)
      .mockReturnValueOnce(next.promise))
    const { result } = renderHook(() => useStreamingChat())
    let first!: Promise<void>
    let second!: Promise<void>
    act(() => { first = result.current.sendMessage('旧问题') })
    await waitFor(() => expect(useChatStore.getState().messages.slice(-1)[0]?.requestId).toBe('request-1'))
    act(() => { result.current.stopGeneration(); second = result.current.sendMessage('新问题') })
    await act(async () => { cancellation.resolve(new Response(null, { status: 202 })); await first })
    expect(useChatStore.getState().messages[1].stopRequest?.status).toBe('accepted')
    expect(useChatStore.getState().messages.slice(-1)[0]?.stopRequest).toBeUndefined()
    expect(useChatStore.getState().isLoading).toBe(true)
    await act(async () => { next.resolve(streamResponse([sse({ type: 'answer', text: '新答案' })])); await second })
  })

  it.each(['REQUEST_CANCELLED', 'DEADLINE_EXCEEDED', 'TOOL_BUDGET_EXCEEDED'])('keeps partial output and prevents retry for SSE %s', async (code) => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'answer_chunk', text: '部分回答' }),
      sse({ type: 'error', code, message: '终止条件' }),
      sse({ type: 'answer', text: '不能覆盖部分回答' }),
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('长查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message.content).toBe('部分回答')
    expect(message.termination?.code).toBe(code)
    expect(message.retryInput).toBeUndefined()
    act(() => { result.current.retryMessage(message.id) })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it.each(['REQUEST_CANCELLED', 'DEADLINE_EXCEEDED', 'TOOL_BUDGET_EXCEEDED'])('treats HTTP %s as non-retryable termination', async (code) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code, message: '终止条件' }), { status: 409 })))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    expect(useChatStore.getState().messages.slice(-1)[0]?.termination?.code).toBe(code)
    expect(useChatStore.getState().messages.slice(-1)[0]?.retryInput).toBeUndefined()
  })

  it.each([false, true])('accepts request_summary with execution=%s', async (withExecution) => {
    const requestSummary = summary(withExecution ? snapshot({ state: 'completed', in_flight: null }) : undefined)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'answer', text: '结果' }), sse({ type: 'request_summary', ...requestSummary }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message.requestId).toBe('request-1')
    expect(message.execution).toEqual(requestSummary.execution)
    expect(message.requestSummary).toMatchObject(requestSummary)
    expect(message.timings?.total_ms).toBe(1200)
  })

  it('rejects mismatched IDs before binding, then accepts the correct execution snapshot', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'request_summary', ...summary(), request_id: 'wrong', execution: snapshot() }),
      sse({ type: 'execution_status', request_id: 'wrong', execution: snapshot() }),
      sse({ type: 'execution_status', execution: snapshot() }),
      sse({ type: 'execution_status', execution: snapshot({ request_id: 'stale', tool_calls: 99 }) }),
      sse({ type: 'answer', text: '结果' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    const message = useChatStore.getState().messages.slice(-1)[0]!
    expect(message.requestId).toBe('request-1')
    expect(message.execution?.tool_calls).toBe(2)
    expect(message.requestSummary).toBeUndefined()
  })

  it('clears pending confirmation when summary triggers termination, without reviving it on a late event', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'pending_confirmation', confirm_token: 'old-token', plan: '写操作' }),
      sse({ type: 'answer_chunk', text: '部分结果' }),
      sse({ type: 'request_summary', ...summary(snapshot({ stop_code: 'DEADLINE_EXCEEDED', stop_reason: 'deadline', state: 'stopped' })) }),
      sse({ type: 'pending_confirmation', confirm_token: 'late-token', plan: '写操作' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    expect(useChatStore.getState().pendingConfirm).toBeNull()
    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      content: '部分结果', awaitingConfirmation: false, termination: { code: 'DEADLINE_EXCEEDED' },
    })
  })

  it.each([
    ['cancelled', 'REQUEST_CANCELLED'], ['deadline_exceeded', 'DEADLINE_EXCEEDED'],
    ['tool_budget_exceeded', 'TOOL_BUDGET_EXCEEDED'],
  ])('handles summary-only %s as termination and clears pending confirmation', async (status, code) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'pending_confirmation', confirm_token: 'token', plan: '写操作' }),
      sse({ type: 'answer_chunk', text: '部分结果' }),
      sse({ type: 'request_summary', ...summary(), status }),
      sse({ type: 'pending_confirmation', confirm_token: 'late-token', plan: '过期操作' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('查询') })
    expect(useChatStore.getState().pendingConfirm).toBeNull()
    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      content: '部分结果', termination: { code }, awaitingConfirmation: false,
    })
    expect(useChatStore.getState().messages.slice(-1)[0].retryInput).toBeUndefined()
  })

  it('ignores out-of-order callbacks without clearing confirmation or overwriting summary timings', async () => {
    const current = snapshot({ revision: 10, state: 'completed', status: 'pending_confirmation', in_flight: null })
    const stale = snapshot({ revision: 9, state: 'stopping', stop_code: 'DEADLINE_EXCEEDED' })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      sse({ type: 'request_summary', ...summary(current), status: 'pending_confirmation' }),
      sse({ type: 'pending_confirmation', confirm_token: 'current-token', plan: '写操作' }),
      sse({ type: 'execution_status', execution: stale }),
      sse({ type: 'request_summary', ...summary(stale), status: 'deadline_exceeded', total_ms: 9999 }),
      sse({ type: 'answer', text: '请确认' }),
    ])))
    const { result } = renderHook(() => useStreamingChat())
    await act(async () => { await result.current.sendMessage('写操作') })
    const state = useChatStore.getState()
    expect(state.pendingConfirm?.token).toBe('current-token')
    expect(state.messages.slice(-1)[0]).toMatchObject({
      execution: current, awaitingConfirmation: true, content: '请确认',
      requestSummary: { status: 'pending_confirmation', execution: current }, timings: { total_ms: 1200 },
    })
    expect(state.messages.slice(-1)[0].termination).toBeUndefined()
  })

  it.each([false, true])('marks abort uncertain only without a confirmed drained snapshot (finished=%s)', async (finished) => {
    vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(url === '/api/chat'
      ? activeStream([{ type: 'execution_status', execution: snapshot({
        revision: 2, state: finished ? 'cancelled' : 'stopping',
        stop_code: 'REQUEST_CANCELLED', cancellation_requested: true,
        ...(finished ? { in_flight: null } : {}),
      }) }])
      : new Response(null, { status: 202 }))))
    const { result } = renderHook(() => useStreamingChat())
    let request!: Promise<void>
    act(() => { request = result.current.sendMessage('写操作') })
    await waitFor(() => expect(useChatStore.getState().messages.slice(-1)[0]?.execution?.revision).toBe(2))
    await act(async () => { result.current.stopGeneration(); await request })
    expect(useChatStore.getState().messages.slice(-1)[0]?.executionUncertain).toBe(!finished)
  })
})
