import { useCallback, useRef } from 'react'
import { apiHeaders, apiJsonHeaders } from '../api'
import { useChatStore } from '../store'
import { ChatMessage, ExecutionSnapshot, GraphData, QueryResultTable, RequestSummary, SKILL_LABELS } from '../types'
import { executionFinished, executionStopCode, isTerminalCode, statusStopCode } from '../execution'

const STREAM_INTERRUPTED_NOTICE = '事件流中断，在途操作仍可能完成；核实后再操作'

function isStreamFailure(code: unknown): boolean {
  return code === 'STREAM_BACKPRESSURE' || code === 'STREAM_SERIALIZATION_FAILED'
}

type ToolDecision = { tool: string; params: Record<string, unknown> }
type SessionDetail = {
  session_id: string
  messages: ChatMessage[]
  graph_data: GraphData | null
}

function describeToolPurpose(tool: string): string {
  switch (tool) {
    case 'semantic_retrieval':
      return '先识别用户问题中的实体和关系路径，为后续查询建立本体约束。'
    case 'query_data':
      return '根据本体路径编译并执行查询，拿到真实数据用于组织最终回答。'
    case 'handle_data':
      return '对查询结果做整理、统计或格式转换。'
    case 'query_action':
      return '检查当前问题是否命中业务规则或动作约束。'
    case 'add_action':
      return '注册新的业务动作规则，供后续增删改操作复用。'
    case 'func_execute':
    case 'func_excute':
      return '执行外部业务函数，获取当前问题所需的业务结果。'
    default:
      return '调用该工具补齐回答所需的信息。'
  }
}

function buildThinkingDetail(turn: number | undefined, decisions?: ToolDecision[]): string {
  const lines = [
    `第 ${turn ?? '?'} 轮思考`,
    '目标：判断当前信息是否足够回答，并决定下一步行动。',
  ]

  if (!decisions || decisions.length === 0) {
    lines.push('结论：已有信息足够，开始组织最终回答。')
    return lines.join('\n')
  }

  const toolNames = decisions.map(d => SKILL_LABELS[d.tool] ?? d.tool).join('、')
  lines.push(`结论：还需要调用 ${toolNames}。`)

  decisions.forEach((decision, index) => {
    const label = SKILL_LABELS[decision.tool] ?? decision.tool
    lines.push('')
    lines.push(`${index + 1}. ${label}`)
    lines.push(`原因：${describeToolPurpose(decision.tool)}`)
    lines.push(`入参：\n${JSON.stringify(decision.params ?? {}, null, 2)}`)
  })

  return lines.join('\n')
}

export function useStreamingChat() {
  const messages = useChatStore((s) => s.messages)
  const isLoading = useChatStore((s) => s.isLoading)
  const navigationVersion = useRef(0)

  const stopGeneration = useCallback(() => {
    const state = useChatStore.getState()
    const { abortController: controller, activeMessageId: assistantId } = state
    if (!controller || !assistantId) return
    const message = state.messages.find((m) => m.id === assistantId)
    const requestId = message?.requestId ?? message?.execution?.request_id ?? message?.requestSummary?.request_id
    if (requestId) {
      state.setMessageStopRequest(assistantId, { status: 'submitting' })
      // 必须在 abort 前发起，且不能复用聊天的 signal，否则取消接口也会被中断。
      try {
        void fetch(`/api/requests/${encodeURIComponent(requestId)}/cancel`, {
          method: 'POST', headers: apiHeaders(),
        }).then((response) => {
          useChatStore.getState().setMessageStopRequest(assistantId, response.status === 202
            ? { status: 'accepted' }
            : { status: 'failed', detail: `HTTP ${response.status}` })
        }).catch(() => {
          useChatStore.getState().setMessageStopRequest(assistantId, { status: 'failed', detail: '取消接口连接失败' })
        })
      } catch {
        state.setMessageStopRequest(assistantId, { status: 'failed', detail: '无法发起取消请求' })
      }
    } else {
      state.setMessageStopRequest(assistantId, { status: 'unavailable' })
    }
    state.setExecutionUncertain(assistantId)
    controller.abort()
    state.setPendingConfirm(null)
    state.setAwaitingConfirmation(assistantId, false)
    state.setAnswer(assistantId, message?.content ?? '')
    state.finishRequest(assistantId, controller)
  }, [])

  const sendMessage = useCallback(async (text: string, confirmToken?: string) => {
    const state = useChatStore.getState()
    if (state.isLoading || !text.trim()) return
    navigationVersion.current++

    state.setPendingConfirm(null)
    state.appendUserMessage(text)
    const assistantId = state.appendAssistantMessage()
    state.setLoading(true)

    // 创建 AbortController 用于取消请求
    const controller = new AbortController()
    state.setAbortController(controller)
    const ownsRequest = () => {
      const current = useChatStore.getState()
      return !controller.signal.aborted && current.activeMessageId === assistantId && current.abortController === controller
    }
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
    const cancelReader = () => { void reader?.cancel().catch(() => undefined) }
    // done 只由同一请求的显式事件设置；EOF、answer 和 HTTP 成功都不是 done。
    let receivedDone = false
    let receivedFinalAnswer = false
    const markStreamInterrupted = (code?: string) => {
      const store = useChatStore.getState()
      const detail = `${code ? `[${code}] ` : ''}${STREAM_INTERRUPTED_NOTICE}`
      store.setMessageError(assistantId, detail)
      store.setExecutionUncertain(assistantId)
      store.setPendingConfirm(null)
      store.setAwaitingConfirmation(assistantId, false)
      // 断流可能丢失后续事件，不能用最后一个快照抵消此次传输不确定性。
      // 与用户主动停止时认可已排空终态的行为分开处理；已有 termination 也不能屏蔽断流提示。
      useChatStore.setState((s) => ({ messages: s.messages.map((m) => m.id === assistantId
        ? { ...m, content: m.content || detail, errorText: detail, status: 'error', executionUncertain: true } : m) }))
    }

    // 用于将 thinking → skill_start 的步骤更新从"等待"升为"调用中"
    let lastThinkingSkill: string | null = null

    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: apiJsonHeaders(),
        body: JSON.stringify({
          message: text,
          session_id: useChatStore.getState().sessionId ?? undefined,
          confirm_token: confirmToken || undefined,
        }),
        signal: controller.signal,
      })
      if (!ownsRequest()) {
        void res.body?.cancel().catch(() => undefined)
        return
      }

      if (!res.ok) {
        let detail = `请求失败（HTTP ${res.status}）`
        let errorCode: string | undefined
        try {
          const payload = await res.json() as { code?: string; message?: string; hint?: string }
          errorCode = payload.code
          const code = payload.code ? `[${payload.code}] ` : ''
          const hint = payload.hint ? `\n\n建议：${payload.hint}` : ''
          detail = `${code}${payload.message || detail}${hint}`
        } catch {
          // Keep HTTP status fallback.
        }
        if (!ownsRequest()) return
        if (errorCode === 'SESSION_SAVE_FAILED') {
          state.setSessionPersistence(assistantId, { status: 'unconfirmed', reason: 'legacy_save_failed' })
          state.setAnswer(assistantId, '未收到业务答案，请核实业务结果；不要因保存异常重复执行。')
        }
        else if (isStreamFailure(errorCode)) markStreamInterrupted(errorCode)
        else if (isTerminalCode(errorCode)) state.setMessageTermination(assistantId, errorCode, detail)
        else state.setMessageError(assistantId, detail, { text, confirmToken })
        return
      }

      if (!res.body) {
        markStreamInterrupted()
        return
      }

      reader = res.body.getReader()
      controller.signal.addEventListener('abort', cancelReader, { once: true })
      const decoder = new TextDecoder()
      let buffer = ''

      while (!receivedDone) {
        const { done, value } = await reader.read()
        if (done || !ownsRequest()) break

        buffer += decoder.decode(value, { stream: true })
        const parts = buffer.split('\n\n')
        buffer = parts.pop() ?? ''

        for (const part of parts) {
          const line = part.trim()
          if (!line.startsWith('data:')) continue
          const jsonStr = line.slice(5).trim()
          if (!jsonStr) continue

          let event: Record<string, unknown>
          try {
            event = JSON.parse(jsonStr) as Record<string, unknown>
          } catch {
            continue
          }

          const store = useChatStore.getState()
          // 包括 session、graph、confirmation 和 finally 在内，旧流均不能修改新请求。
          if (!ownsRequest()) break
          const snapshot = event.type === 'execution_status' ? event.execution as ExecutionSnapshot | undefined : undefined
          if (snapshot && typeof event.request_id === 'string' && event.request_id !== snapshot.request_id) continue
          if (event.type === 'request_summary' && event.execution
            && (event.execution as ExecutionSnapshot).request_id !== event.request_id) continue
          const requestId = snapshot?.request_id ?? event.request_id
          if (typeof requestId === 'string' && !store.bindRequest(assistantId, requestId)) continue

          switch (event.type) {
            case 'session_persistence': {
              const status = event.status === 'saved' || event.status === 'memory_only'
                ? event.status : 'unconfirmed'
              store.setSessionPersistence(assistantId, {
                status, reason: typeof event.reason === 'string' ? event.reason : undefined,
              })
              break
            }

            case 'done':
              receivedDone = true
              break

            case 'execution_status':
              if (snapshot?.request_id && store.setMessageExecution(assistantId, snapshot)
                && executionStopCode(snapshot)) store.setPendingConfirm(null)
              break

            case 'session':
              store.setSessionId(event.session_id as string)
              break

            case 'queued': {
              const detail = event.message as string | undefined
              store.addSkillStep(assistantId, { skill: 'queue', status: 'calling', detail })
              break
            }

            case 'thinking': {
              const skill = event.skill as string
              lastThinkingSkill = skill
              store.addSkillStep(assistantId, { skill, status: 'thinking' })
              break
            }

            case 'skill_start': {
              const skill = event.skill as string
              const toolCallId = event.tool_call_id as string | undefined
              const paramsPreview = event.params_preview as string | undefined
              const detail = paramsPreview ? `入参:\n${paramsPreview}` : undefined
              if (lastThinkingSkill === skill) {
                store.updateSkillStep(assistantId, skill, 'calling', undefined, detail, toolCallId)
                lastThinkingSkill = null
              } else {
                store.addSkillStep(assistantId, { skill, status: 'calling', detail,
                  ...(toolCallId ? { tool_call_id: toolCallId } : {}) })
              }
              break
            }

            case 'query_result': {
              const table = event.table as QueryResultTable | undefined
              if (table && typeof table.result_id === 'string' && Array.isArray(table.rows)
                && Array.isArray(table.columns)) store.addQueryResult(assistantId, table)
              break
            }

            case 'skill_end': {
              const skill = event.skill as string
              const duration_ms = event.duration_ms as number | undefined
              const paramsPreview = event.params_preview as string | undefined
              const resultPreview = event.result_preview as string | undefined
              const errorMsg = event.error_msg as string | undefined
              const paramsSection = paramsPreview ? `入参:\n${paramsPreview}` : ''
              const resultSection = resultPreview
                ? `\n\n出参:\n${resultPreview}`
                : errorMsg
                ? `\n\n错误:\n${errorMsg}`
                : ''
              const detail = (paramsSection + resultSection).trim() || undefined
              store.updateSkillStep(assistantId, skill,
                (event.success as boolean) ? 'done' : 'error', duration_ms, detail,
                event.tool_call_id as string | undefined)
              break
            }

            case 'llm_thinking': {
              const duration_ms = event.duration_ms as number
              const turn = event.turn as number | undefined
              const decisions = event.decisions as ToolDecision[] | undefined
              const detail = buildThinkingDetail(turn, decisions)
              store.addSkillStep(assistantId, { skill: 'llm', status: 'done', duration_ms, detail })
              break
            }

            case 'timing_summary': {
              store.setMessageTimings(assistantId, {
                total_ms: event.total_ms as number,
                llm_ms: event.llm_ms as number,
                tools_ms: event.tools_ms as number,
              })
              break
            }

            case 'request_summary': {
              const summary = event as unknown as RequestSummary
              if (summary.execution && summary.execution.request_id !== summary.request_id) break
              if (!store.setMessageRequestSummary(assistantId, summary)) break
              if (executionStopCode(summary.execution) || statusStopCode(summary.status)) store.setPendingConfirm(null)
              store.setMessageTimings(assistantId, {
                total_ms: summary.total_ms ?? summary.total_duration_ms,
                llm_ms: summary.llm_ms,
                tools_ms: summary.tools_ms,
              })
              break
            }

            case 'graph_update':
              store.mergeGraphData(event.data as GraphData)
              break

            case 'answer_chunk':
              store.appendAnswerChunk(assistantId, event.text as string)
              break

            case 'pending_confirmation': {
              if (store.messages.find((m) => m.id === assistantId)?.termination) break
              store.setAwaitingConfirmation(assistantId, true)
              store.setPendingConfirm({
                token: event.confirm_token as string,
                plan: event.plan as string,
                tool: event.tool as string | undefined,
              })
              break
            }

            case 'answer':
              store.setAnswer(assistantId, event.text as string)
              receivedFinalAnswer = typeof event.text === 'string'
              break

            case 'answer_cached':
              if (event.cache && typeof event.cache === 'object') {
                const cache = event.cache as { kind?: string; similarity?: number }
                const detail = cache.similarity != null
                  ? `命中类型：${cache.kind || 'cache'}\n相似度：${cache.similarity}`
                  : `命中类型：${cache.kind || 'cache'}`
                store.addSkillStep(assistantId, { skill: 'semantic_cache', status: 'done', detail })
              }
              store.setAnswer(assistantId, event.text as string)
              receivedFinalAnswer = typeof event.text === 'string'
              break

            case 'budget_warning': {
              const detail = [
                event.message as string,
                event.total_tokens != null ? `累计 Token：${event.total_tokens}` : '',
              ].filter(Boolean).join('\n')
              store.addSkillStep(assistantId, { skill: 'budget', status: 'done', detail })
              break
            }

            case 'model_downgraded': {
              const detail = [
                `从：${event.from || '-'}`,
                `到：${event.to || '-'}`,
                `原因：${event.reason || '-'}`,
              ].join('\n')
              store.addSkillStep(assistantId, { skill: 'model_fallback', status: 'done', detail })
              break
            }

            case 'error': {
              if (event.code === 'SESSION_SAVE_FAILED') {
                store.setSessionPersistence(assistantId, { status: 'unconfirmed', reason: 'legacy_save_failed' })
                break
              }
              if (isStreamFailure(event.code)) {
                markStreamInterrupted(event.code as string)
                // fail-closed 之后的 answer/confirmation/done 不能恢复可信终态或重试入口。
                return
              }
              const code = event.code ? `[${event.code as string}] ` : ''
              const hint = event.hint ? `\n\n建议：${event.hint as string}` : ''
              if (isTerminalCode(event.code)) {
                store.setMessageTermination(assistantId, event.code, event.message as string | undefined)
                store.setPendingConfirm(null)
              } else {
                store.setMessageError(assistantId, `${code}${event.message as string}${hint}`, { text, confirmToken })
              }
              break
            }
          }
          if (receivedDone) break
        }
      }
      if (ownsRequest() && !receivedDone) {
        const message = useChatStore.getState().messages.find((m) => m.id === assistantId)
        const execution = message?.execution ?? message?.requestSummary?.execution
        const summaryStatus = message?.requestSummary?.status
        // 仅兼容旧协议明确的正常回答/摘要；部分 chunk、确认事件以及仍在途的快照不算终态。
        const legacySuccess = !message?.errorText && !message?.termination
          && (!execution || executionFinished(execution))
          && (!summaryStatus || ['success', 'cache_hit', 'pending_confirmation'].includes(summaryStatus))
          && (receivedFinalAnswer || Boolean(summaryStatus))
        if (!legacySuccess) markStreamInterrupted()
      }
    } catch {
      if (!ownsRequest()) return
      // fetch/read 失败不能证明未派发：即使尚无 request_id，也不能重放写确认令牌。
      markStreamInterrupted()
    } finally {
      controller.signal.removeEventListener('abort', cancelReader)
      cancelReader()
      // 确保消息不会停留在 streaming 状态
      const { messages: msgs, setAnswer } = useChatStore.getState()
      const msg = msgs.find((m) => m.id === assistantId)
      if (ownsRequest() && msg && msg.status === 'streaming') {
        setAnswer(assistantId, msg.content || '（响应已中断）')
      }
      useChatStore.getState().finishRequest(assistantId, controller)
    }
  }, [])

  const retryMessage = useCallback((messageId: string) => {
    const state = useChatStore.getState()
    if (state.isLoading) return
    const target = state.messages.find((m) => m.id === messageId)
    if (!target?.retryInput || target.termination || target.stopRequest || target.executionUncertain) return
    if (target.sessionPersistence && target.sessionPersistence.status !== 'saved') return
    const { text, confirmToken } = target.retryInput
    state.dropMessagePair(messageId)
    void sendMessage(text, confirmToken)
  }, [sendMessage])

  const startNewChat = useCallback(() => {
    const state = useChatStore.getState()
    if ((state.messages.length > 0 || state.isLoading)
      && !window.confirm('开始新对话将清空当前视图，是否继续？')) {
      return false
    }
    navigationVersion.current++
    stopGeneration()
    state.reset()
    return true
  }, [stopGeneration])

  const switchSession = useCallback(async (sessionId: string) => {
    const version = ++navigationVersion.current
    const response = await fetch(`/api/session/${sessionId}`, { headers: apiHeaders() })
    if (!response.ok) {
      const payload = await response.json().catch(() => ({})) as { detail?: string }
      throw new Error(payload.detail || '无法恢复该会话')
    }
    const detail = await response.json() as SessionDetail
    if (version !== navigationVersion.current) return false
    const state = useChatStore.getState()
    stopGeneration()
    state.hydrateSession(detail.session_id, detail.messages, detail.graph_data)
    return true
  }, [stopGeneration])

  return { messages, isLoading, sendMessage, retryMessage, startNewChat, switchSession, stopGeneration }
}
