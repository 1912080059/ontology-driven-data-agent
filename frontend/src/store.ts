import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { ChatMessage, ExecutionSnapshot, GraphData, QueryResultTable, RequestSummary, SessionPersistence, SkillStep, StopRequest, TimingSummary } from './types'
import { executionFinished, executionStopCode, statusStopCode, TERMINAL_LABELS } from './execution'

let _idCounter = 0
function nanoId(): string {
  return `m${++_idCounter}_${Math.random().toString(36).slice(2, 7)}`
}

interface ChatStore {
  messages: ChatMessage[]
  sessionId: string | null
  isLoading: boolean
  abortController: AbortController | null
  activeMessageId: string | null
  graphData: GraphData | null
  graphOpen: boolean
  pendingConfirm: { token: string; plan: string; tool?: string } | null

  appendUserMessage: (text: string) => string
  appendAssistantMessage: () => string
  addSkillStep: (msgId: string, step: SkillStep) => void
  updateSkillStep: (msgId: string, skill: string, status: SkillStep['status'], duration_ms?: number, detail?: string, toolCallId?: string) => void
  appendAnswerChunk: (msgId: string, chunk: string) => void
  setAnswer: (msgId: string, text: string) => void
  addQueryResult: (msgId: string, table: QueryResultTable) => void
  setMessageError: (msgId: string, errorText: string, retryInput?: { text: string; confirmToken?: string }) => void
  dropMessagePair: (assistantId: string) => void
  setMessageTimings: (msgId: string, timings: TimingSummary) => void
  setMessageRequestSummary: (msgId: string, summary: RequestSummary) => boolean
  bindRequest: (msgId: string, requestId: string) => boolean
  setMessageExecution: (msgId: string, execution: ExecutionSnapshot) => boolean
  setExecutionUncertain: (msgId: string) => void
  setMessageTermination: (msgId: string, code: string, message?: string) => void
  setSessionPersistence: (msgId: string, receipt: SessionPersistence) => void
  setMessageStopRequest: (msgId: string, stop: StopRequest) => void
  setAwaitingConfirmation: (msgId: string, value: boolean) => void
  finishRequest: (msgId: string, controller: AbortController) => void
  mergeGraphData: (data: GraphData) => void
  clearGraphData: () => void
  setGraphOpen: (open: boolean) => void
  setSessionId: (id: string | null) => void
  setLoading: (v: boolean) => void
  setAbortController: (controller: AbortController | null) => void
  setPendingConfirm: (v: { token: string; plan: string; tool?: string } | null) => void
  hydrateSession: (sessionId: string, messages: ChatMessage[], graphData: GraphData | null) => void
  reset: () => void
}

function isStaleExecution(message: ChatMessage | undefined, incoming: ExecutionSnapshot): boolean {
  const current = message?.execution ?? message?.requestSummary?.execution
  // revision 只在同一请求内比较。升级后不允许无版本快照抹去版本水位；旧协议仍按到达顺序接收。
  return current?.request_id === incoming.request_id && current.revision !== undefined
    && (incoming.revision === undefined || incoming.revision < current.revision)
}

// 连嵌套 summary 中的快照也不落盘；恢复历史不恢复活动控制权，保留 uncertain 审计提示。
function withoutExecutionControl(message: ChatMessage): ChatMessage {
  const { execution, requestId, stopRequest, awaitingConfirmation, ...history } = message
  if (history.requestSummary) {
    const { execution: snapshot, ...summary } = history.requestSummary
    history.requestSummary = summary
  }
  return { ...history, status: history.status === 'streaming' ? 'complete' : history.status }
}

export const useChatStore = create<ChatStore>()(
  persist(
    (set, get) => ({
      messages: [],
      sessionId: null,
      isLoading: false,
      abortController: null,
      activeMessageId: null,
      graphData: null,
      graphOpen: false,
      pendingConfirm: null,

      appendUserMessage: (text) => {
        const id = nanoId()
        set((s) => ({
          messages: [...s.messages, { id, role: 'user', content: text, steps: [], status: 'complete' }],
        }))
        return id
      },

      appendAssistantMessage: () => {
        const id = nanoId()
        set((s) => ({
          messages: [...s.messages, { id, role: 'assistant', content: '', steps: [], status: 'streaming' }],
          activeMessageId: id,
        }))
        return id
      },

      addSkillStep: (msgId, step) =>
        set((s) => ({
          messages: s.messages.map((m) =>
            m.id === msgId ? { ...m, steps: [...m.steps, step] } : m,
          ),
        })),

      addQueryResult: (msgId, table) => set((s) => ({
        messages: s.messages.map((m) => m.id === msgId ? {
          ...m, queryResults: [...(m.queryResults ?? []).filter((t) => t.result_id !== table.result_id), table],
        } : m),
      })),

      updateSkillStep: (msgId, skill, status, duration_ms, detail, toolCallId) =>
        set((s) => ({
          messages: s.messages.map((m) => {
            if (m.id !== msgId) return m
            // 新事件按调用 ID 对齐；旧协议只推进一个待处理步骤。
            const index = m.steps.findIndex((st) => st.skill === skill
              && (!toolCallId || (status === 'calling' ? !st.tool_call_id : st.tool_call_id === toolCallId))
              && st.status === (status === 'calling' ? 'thinking' : 'calling'))
            if (index < 0) return m
            return {
              ...m,
              steps: m.steps.map((st, i) => i === index ? {
                ...st,
                status,
                ...(toolCallId ? { tool_call_id: toolCallId } : {}),
                ...(duration_ms !== undefined ? { duration_ms } : {}),
                ...(detail !== undefined ? { detail } : {}),
              } : st),
            }
          }),
        })),

      setAnswer: (msgId, text) =>
        set((s) => ({
          messages: s.messages.map((m) =>
            m.id === msgId && !m.termination ? { ...m, content: text, status: 'complete' } : m,
          ),
        })),

      setMessageError: (msgId, errorText, retryInput) =>
        set((s) => ({
          messages: s.messages.map((m) =>
            m.id === msgId && !m.termination ? {
              ...m, content: m.content || errorText, errorText, status: 'error',
              retryInput: m.sessionPersistence && m.sessionPersistence.status !== 'saved' ? undefined : retryInput,
            } : m,
          ),
        })),

      // 删除指定 assistant 消息及其紧邻的前一条 user 消息（重试时清理失败对）
      dropMessagePair: (assistantId) =>
        set((s) => {
          const index = s.messages.findIndex((m) => m.id === assistantId)
          if (index === -1) return {}
          const start = index > 0 && s.messages[index - 1].role === 'user' ? index - 1 : index
          return { messages: [...s.messages.slice(0, start), ...s.messages.slice(index + 1)] }
        }),

      appendAnswerChunk: (msgId, chunk) =>
        set((s) => ({
          messages: s.messages.map((m) =>
            m.id === msgId && !m.termination ? { ...m, content: m.content + chunk } : m,
          ),
        })),

      setMessageTimings: (msgId, timings) =>
        set((s) => ({
          messages: s.messages.map((m) =>
            m.id === msgId ? { ...m, timings } : m,
          ),
        })),

      bindRequest: (msgId, requestId) => {
        const state = get()
        const message = state.messages.find((m) => m.id === msgId && m.role === 'assistant')
        if (!requestId || state.activeMessageId !== msgId || !message
          || (message.requestId && message.requestId !== requestId)
          || state.messages.some((m) => m.id !== msgId && m.requestId === requestId)) return false
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? { ...m, requestId } : m) }))
        return true
      },

      setMessageExecution: (msgId, execution) => {
        if (isStaleExecution(get().messages.find((m) => m.id === msgId), execution)) return false
        if (!get().bindRequest(msgId, execution.request_id)) return false
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? { ...m, execution } : m) }))
        const code = executionStopCode(execution)
        if (code) get().setMessageTermination(msgId, code, execution.stop_reason || undefined)
        return true
      },

      setExecutionUncertain: (msgId) =>
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? {
          ...m, executionUncertain: !executionFinished(m.execution ?? m.requestSummary?.execution), retryInput: undefined,
        } : m) })),

      setMessageTermination: (msgId, code, message) =>
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? {
          ...m, status: code === 'REQUEST_CANCELLED' ? 'complete' : 'error',
          termination: { code, message: message || TERMINAL_LABELS[code] || code }, retryInput: undefined,
          awaitingConfirmation: false,
        } : m) })),

      setMessageStopRequest: (msgId, stopRequest) =>
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? { ...m, stopRequest, retryInput: undefined } : m) })),

      setSessionPersistence: (msgId, sessionPersistence) =>
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? {
          ...m, sessionPersistence,
          retryInput: sessionPersistence.status === 'saved' ? m.retryInput : undefined,
        } : m) })),

      setAwaitingConfirmation: (msgId, awaitingConfirmation) =>
        set((s) => ({ messages: s.messages.map((m) => m.id === msgId ? { ...m, awaitingConfirmation } : m) })),

      finishRequest: (msgId, controller) => {
        if (get().activeMessageId !== msgId || get().abortController !== controller) return
        set({ isLoading: false, abortController: null, activeMessageId: null })
      },

      setMessageRequestSummary: (msgId, summary) => {
        if (summary.execution && (summary.execution.request_id !== summary.request_id
          || isStaleExecution(get().messages.find((m) => m.id === msgId), summary.execution))) return false
        if (!get().bindRequest(msgId, summary.request_id)) return false
        set((s) => ({
          messages: s.messages.map((m) =>
            m.id === msgId ? { ...m, requestSummary: summary } : m,
          ),
        }))
        if (summary.execution) get().setMessageExecution(msgId, summary.execution)
        const code = executionStopCode(summary.execution) ?? statusStopCode(summary.status)
        if (code) get().setMessageTermination(msgId, code, summary.execution?.stop_reason || undefined)
        return true
      },

      mergeGraphData: (data) =>
        set((s) => {
          const nodeMap = new Map((s.graphData?.nodes ?? []).map((node) => [node.id, node]))
          const edgeMap = new Map((s.graphData?.edges ?? []).map((edge) => [edge.id, edge]))

          data.nodes.forEach((node) => nodeMap.set(node.id, node))
          data.edges.forEach((edge) => edgeMap.set(edge.id, edge))

          return {
            graphData: {
              nodes: Array.from(nodeMap.values()),
              edges: Array.from(edgeMap.values()),
            },
            graphOpen: true,
          }
        }),

      clearGraphData: () => set({ graphData: null, graphOpen: false }),
      setGraphOpen: (open) => set({ graphOpen: open }),

      setSessionId: (id) => set({ sessionId: id }),
      setLoading: (v) => set({ isLoading: v }),
      setAbortController: (controller) => set({ abortController: controller }),
      setPendingConfirm: (v) => set({ pendingConfirm: v }),
      hydrateSession: (sessionId, messages, graphData) => set({
        sessionId,
        messages: messages.map(withoutExecutionControl),
        graphData,
        graphOpen: Boolean(graphData && graphData.nodes.length > 0),
        isLoading: false,
        abortController: null,
        activeMessageId: null,
        pendingConfirm: null,
      }),
      reset: () => set({ messages: [], sessionId: null, isLoading: false, abortController: null, activeMessageId: null, graphData: null, graphOpen: false, pendingConfirm: null }),
    }),
    {
      name: 'bentiagent-chat-storage',
      // 只持久化消息和 sessionId，不持久化运行时状态
      partialize: (state) => ({
        messages: state.messages.map(withoutExecutionControl),
        sessionId: state.sessionId,
        graphData: state.graphData,
      }),
      merge: (persisted, current) => {
        const saved = persisted as Partial<ChatStore> | undefined
        return { ...current, sessionId: saved?.sessionId ?? null, graphData: saved?.graphData ?? null,
          messages: (saved?.messages ?? []).map(withoutExecutionControl) }
      },
    }
  )
)
