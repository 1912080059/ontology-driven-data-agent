import { beforeEach, describe, expect, it } from 'vitest'
import { ChatMessage, GraphData } from './types'
import { useChatStore } from './store'
import { snapshot, summary } from './test/executionFixtures'

const restoredMessages: ChatMessage[] = [
  { id: 'history-user', role: 'user', content: '查询企业', steps: [], status: 'complete' },
  { id: 'history-assistant', role: 'assistant', content: '企业信息', steps: [], status: 'complete' },
]

const graph: GraphData = {
  nodes: [{ id: 'enterprise', label: '企业' }],
  edges: [],
}

describe('chat session state', () => {
  beforeEach(() => {
    localStorage.clear()
    useChatStore.getState().reset()
  })

  it('hydrates a selected history session atomically', () => {
    useChatStore.getState().appendUserMessage('旧会话内容')

    useChatStore.getState().hydrateSession('restored-session', restoredMessages, graph)

    const state = useChatStore.getState()
    expect(state.sessionId).toBe('restored-session')
    expect(state.messages).toEqual(restoredMessages)
    expect(state.graphData).toEqual(graph)
    expect(state.graphOpen).toBe(true)
    expect(state.isLoading).toBe(false)
  })

  it('binds execution to one assistant/request and rejects late or mismatched snapshots', () => {
    const state = useChatStore.getState()
    const first = state.appendAssistantMessage()
    state.setMessageExecution(first, snapshot())
    state.setMessageExecution(first, snapshot({ request_id: 'wrong-request', tool_calls: 99 }))
    const second = state.appendAssistantMessage()
    state.setMessageExecution(second, snapshot({ request_id: 'request-2' }))
    state.setMessageExecution(first, snapshot({ tool_calls: 88 }))
    state.setMessageExecution(second, snapshot({ tool_calls: 77 }))
    expect(useChatStore.getState().messages[0].execution?.tool_calls).toBe(2)
    expect(useChatStore.getState().messages[1].execution?.request_id).toBe('request-2')
    expect(useChatStore.getState().messages[1].execution?.tool_calls).toBe(2)
  })

  it('accepts legacy summary and prevents mismatched nested execution', () => {
    const state = useChatStore.getState()
    const id = state.appendAssistantMessage()
    state.setMessageRequestSummary(id, summary())
    expect(useChatStore.getState().messages[0].requestSummary).toEqual(summary())
    expect(useChatStore.getState().messages[0].execution).toBeUndefined()
    state.setMessageRequestSummary(id, { ...summary(), execution: snapshot({ request_id: 'wrong' }) })
    expect(useChatStore.getState().messages[0].execution).toBeUndefined()
  })

  it('rejects older same-request revisions, including nested summaries and their termination side effects', () => {
    const state = useChatStore.getState()
    const id = state.appendAssistantMessage()
    const current = snapshot({ revision: 5, state: 'completed', status: 'pending_confirmation', in_flight: null })
    state.setMessageExecution(id, current)
    state.setAwaitingConfirmation(id, true)
    const stale = snapshot({ revision: 4, stop_code: 'REQUEST_CANCELLED', state: 'stopping' })
    expect(state.setMessageExecution(id, stale)).toBe(false)
    expect(state.setMessageRequestSummary(id, summary(stale))).toBe(false)
    expect(useChatStore.getState().messages[0]).toMatchObject({ execution: current, awaitingConfirmation: true })
    expect(useChatStore.getState().messages[0].termination).toBeUndefined()
    expect(useChatStore.getState().messages[0].requestSummary).toBeUndefined()
    expect(state.setMessageExecution(id, current)).toBe(true)
    expect(state.setMessageRequestSummary(id, summary({ ...current, revision: 6 }))).toBe(true)
    expect(state.setMessageExecution(id, snapshot({ revision: 5 }))).toBe(false)
    expect(useChatStore.getState().messages[0].execution?.revision).toBe(6)
  })

  it('does not regress a terminal snapshot to an older in-flight callback', () => {
    const state = useChatStore.getState()
    const id = state.appendAssistantMessage()
    const terminal = snapshot({ revision: 9, state: 'cancelled', in_flight: null })
    state.setMessageExecution(id, terminal)
    expect(state.setMessageExecution(id, snapshot({ revision: 8, state: 'stopping' }))).toBe(false)
    expect(useChatStore.getState().messages[0]).toMatchObject({ execution: terminal, termination: { code: 'REQUEST_CANCELLED' } })
  })

  it('accepts unversioned legacy snapshots but does not erase an established revision', () => {
    const state = useChatStore.getState()
    const id = state.appendAssistantMessage()
    expect(state.setMessageExecution(id, snapshot())).toBe(true)
    expect(state.setMessageExecution(id, snapshot({ tool_calls: 3 }))).toBe(true)
    expect(useChatStore.getState().messages[0].execution?.tool_calls).toBe(3)
    state.setMessageExecution(id, snapshot({ revision: 10 }))
    expect(state.setMessageExecution(id, snapshot({ tool_calls: 4 }))).toBe(false)
    const next = state.appendAssistantMessage()
    expect(state.setMessageExecution(next, snapshot({ request_id: 'request-2', revision: 0 }))).toBe(true)
    expect(useChatStore.getState().messages[1].execution?.revision).toBe(0)
  })

  it('applies terminal summary without dropping partial text or enabling retry', () => {
    const state = useChatStore.getState()
    const id = state.appendAssistantMessage()
    state.appendAnswerChunk(id, '部分答案')
    state.setMessageRequestSummary(id, summary(snapshot({ stop_code: 'TOOL_BUDGET_EXCEEDED', stop_reason: 'quota', state: 'stopped' })))
    state.setAnswer(id, '迟到的最终答案')
    state.setMessageError(id, '普通错误', { text: '重试' })
    expect(useChatStore.getState().messages[0]).toMatchObject({
      content: '部分答案', status: 'error', termination: { code: 'TOOL_BUDGET_EXCEEDED', message: 'quota' },
    })
    expect(useChatStore.getState().messages[0].retryInput).toBeUndefined()
  })

  it('does not let an old finalizer clear the new request controller', () => {
    const state = useChatStore.getState()
    const first = state.appendAssistantMessage()
    const oldController = new AbortController()
    state.setAbortController(oldController)
    const second = state.appendAssistantMessage()
    const currentController = new AbortController()
    state.setAbortController(currentController)
    state.setLoading(true)
    state.finishRequest(first, oldController)
    expect(useChatStore.getState().isLoading).toBe(true)
    expect(useChatStore.getState().activeMessageId).toBe(second)
    expect(useChatStore.getState().abortController).toBe(currentController)
  })

  it('excludes both message and nested summary controls from localStorage and rehydration', async () => {
    const state = useChatStore.getState()
    const id = state.appendAssistantMessage()
    state.setMessageRequestSummary(id, summary(snapshot()))
    state.setMessageStopRequest(id, { status: 'accepted' })
    state.setAwaitingConfirmation(id, true)
    const saved = JSON.parse(localStorage.getItem('bentiagent-chat-storage')!)
    const persistedMessage = saved.state.messages[0]
    for (const key of ['execution', 'requestId', 'stopRequest', 'awaitingConfirmation']) {
      expect(persistedMessage).not.toHaveProperty(key)
    }
    expect(persistedMessage.requestSummary).not.toHaveProperty('execution')
    expect(saved.state).not.toHaveProperty('activeMessageId')
    // 即使旧版本留下了运行态，也不恢复控制权。
    saved.state.messages = useChatStore.getState().messages
    saved.state.isLoading = true
    saved.state.activeMessageId = id
    localStorage.setItem('bentiagent-chat-storage', JSON.stringify(saved))
    state.reset()
    localStorage.setItem('bentiagent-chat-storage', JSON.stringify(saved))
    await useChatStore.persist.rehydrate()
    expect(useChatStore.getState().activeMessageId).toBeNull()
    expect(useChatStore.getState().isLoading).toBe(false)
    expect(useChatStore.getState().messages[0].execution).toBeUndefined()
    expect(useChatStore.getState().messages[0].requestSummary?.execution).toBeUndefined()
  })

  it('resets local state without creating a backend session', () => {
    useChatStore.getState().hydrateSession('existing-session', restoredMessages, graph)

    useChatStore.getState().reset()

    const state = useChatStore.getState()
    expect(state.sessionId).toBeNull()
    expect(state.messages).toEqual([])
    expect(state.graphData).toBeNull()
    expect(state.pendingConfirm).toBeNull()
  })

  it('appends unique messages and completes a streamed answer', () => {
    const userId = useChatStore.getState().appendUserMessage('查询企业')
    const assistantId = useChatStore.getState().appendAssistantMessage()

    useChatStore.getState().appendAnswerChunk(assistantId, '企业')
    useChatStore.getState().appendAnswerChunk(assistantId, '信息')
    useChatStore.getState().setAnswer(assistantId, '企业信息')

    const [user, assistant] = useChatStore.getState().messages
    expect(user.id).toBe(userId)
    expect(user).toMatchObject({ role: 'user', content: '查询企业', status: 'complete' })
    expect(assistant.id).toBe(assistantId)
    expect(assistant.id).not.toBe(user.id)
    expect(assistant).toMatchObject({ role: 'assistant', content: '企业信息', status: 'complete' })
  })

  it('stores retry input and drops only the failed message pair', () => {
    useChatStore.getState().appendUserMessage('第一问')
    const firstAssistantId = useChatStore.getState().appendAssistantMessage()
    useChatStore.getState().setAnswer(firstAssistantId, '第一答')
    useChatStore.getState().appendUserMessage('失败问题')
    const failedAssistantId = useChatStore.getState().appendAssistantMessage()

    useChatStore.getState().setMessageError(
      failedAssistantId,
      '请求失败',
      { text: '失败问题', confirmToken: 'token-1' },
    )

    expect(useChatStore.getState().messages.slice(-1)[0]).toMatchObject({
      status: 'error',
      content: '请求失败',
      retryInput: { text: '失败问题', confirmToken: 'token-1' },
    })

    useChatStore.getState().dropMessagePair(failedAssistantId)

    expect(useChatStore.getState().messages.map((message) => message.content)).toEqual([
      '第一问',
      '第一答',
    ])
  })

  it('matches concurrent same-name completions by call ID', () => {
    const store = useChatStore.getState()
    const id = store.appendAssistantMessage()
    store.addSkillStep(id, { skill: 'semantic_retrieval', status: 'calling', tool_call_id: 'a', detail: 'first' })
    store.addSkillStep(id, { skill: 'semantic_retrieval', status: 'calling', tool_call_id: 'b', detail: 'second' })
    store.updateSkillStep(id, 'semantic_retrieval', 'done', 20, 'second result', 'b')
    store.updateSkillStep(id, 'semantic_retrieval', 'error', 10, 'first error', 'a')
    store.updateSkillStep(id, 'semantic_retrieval', 'done', 99, 'late overwrite', 'a')
    expect(useChatStore.getState().messages[0].steps.map(s => [s.tool_call_id, s.status, s.duration_ms, s.detail])).toEqual([
      ['a', 'error', 10, 'first error'], ['b', 'done', 20, 'second result'],
    ])
  })

  it('updates only the matching skill step', () => {
    const assistantId = useChatStore.getState().appendAssistantMessage()
    useChatStore.getState().addSkillStep(assistantId, {
      skill: 'semantic_retrieval',
      status: 'calling',
    })
    useChatStore.getState().addSkillStep(assistantId, {
      skill: 'execute_sql',
      status: 'calling',
    })

    useChatStore.getState().updateSkillStep(
      assistantId,
      'semantic_retrieval',
      'done',
      12,
      '找到路径',
    )

    expect(useChatStore.getState().messages[0].steps).toEqual([
      {
        skill: 'semantic_retrieval',
        status: 'done',
        duration_ms: 12,
        detail: '找到路径',
      },
      { skill: 'execute_sql', status: 'calling' },
    ])
  })

  it('merges graph data by id and lets incoming data replace stale values', () => {
    useChatStore.getState().mergeGraphData({
      nodes: [{ id: 'enterprise', label: '旧企业' }],
      edges: [{ id: 'owns', source: 'enterprise', target: 'order', label: '旧关系' }],
    })

    useChatStore.getState().mergeGraphData({
      nodes: [
        { id: 'enterprise', label: '企业' },
        { id: 'order', label: '订单' },
      ],
      edges: [{ id: 'owns', source: 'enterprise', target: 'order', label: '拥有' }],
    })

    const state = useChatStore.getState()
    expect(state.graphData?.nodes).toEqual([
      { id: 'enterprise', label: '企业' },
      { id: 'order', label: '订单' },
    ])
    expect(state.graphData?.edges).toEqual([
      { id: 'owns', source: 'enterprise', target: 'order', label: '拥有' },
    ])
    expect(state.graphOpen).toBe(true)
  })

  it('keeps the graph closed when hydrating an empty graph', () => {
    useChatStore.getState().hydrateSession('empty-graph', restoredMessages, {
      nodes: [],
      edges: [],
    })

    expect(useChatStore.getState().graphOpen).toBe(false)
  })

  it('persists only session data and excludes runtime state', () => {
    useChatStore.getState().setSessionId('persisted-session')
    useChatStore.getState().appendUserMessage('持久化消息')
    useChatStore.getState().setLoading(true)
    useChatStore.getState().setAbortController(new AbortController())
    useChatStore.getState().setPendingConfirm({ token: 'secret', plan: '写操作' })

    const persisted = JSON.parse(localStorage.getItem('bentiagent-chat-storage') ?? '{}')

    expect(Object.keys(persisted.state).sort()).toEqual(['graphData', 'messages', 'sessionId'])
    expect(persisted.state.sessionId).toBe('persisted-session')
    expect(persisted.state.messages).toHaveLength(1)
    expect(persisted.state).not.toHaveProperty('isLoading')
    expect(persisted.state).not.toHaveProperty('abortController')
    expect(persisted.state).not.toHaveProperty('pendingConfirm')
  })
})
