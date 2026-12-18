export type SkillStatus = 'thinking' | 'calling' | 'done' | 'error'

export interface OntologyInfo {
  filename?: string
  name?: string
  object_types_count?: number
  object_types?: string[]
  error?: string
}

export interface SkillStep {
  tool_call_id?: string
  skill: string
  status: SkillStatus
  duration_ms?: number
  detail?: string
}

export interface TimingSummary {
  total_ms: number
  llm_ms: number
  tools_ms: number
}

/** 服务端采样值；前端不推算完成状态或预算。 */
export interface ExecutionSnapshot {
  request_id: string
  /** 同一请求内单调递增；旧后端可能不提供。 */
  revision?: number
  status?: string | null
  elapsed_ms: number
  remaining_ms: number
  timeout_ms: number
  max_tool_calls: number
  tool_calls: number
  stop_reason: string | null
  stop_code: string | null
  cancellation_requested: boolean
  in_flight: { name: string; kind: string; is_write: boolean; [key: string]: unknown } | null
  queue_wait_ms: number | null
  state: string
  cooperative: boolean
}

export interface StopRequest {
  status: 'submitting' | 'accepted' | 'failed' | 'unavailable'
  detail?: string
}

export interface RequestTimelineItem {
  offset_ms: number
  event: string
  turn?: number
  tool?: string
  tools?: string[]
  duration_ms?: number
  success?: boolean
  message?: string
  code?: string
  kind?: string
  similarity?: number
  fallback_activated?: boolean
}

export interface RequestSummary {
  request_id: string
  session_id: string
  status: 'success' | 'error' | 'max_turns' | 'cache_hit' | 'cancelled' | 'timeout' | 'stopped' | 'deadline_exceeded' | 'tool_budget_exceeded' | 'pending_confirmation'
  execution?: ExecutionSnapshot
  model_used: string
  total_duration_ms: number
  total_ms: number
  llm_ms: number
  tools_ms: number
  turns: number
  llm_calls: number
  tool_calls: number
  total_prompt_tokens: number
  total_completion_tokens: number
  total_tokens: number
  estimated_cost_usd: number
  cache_hit: boolean
  cache_kind?: string
  semantic_cache_similarity?: number | null
  semantic_cache_direct?: boolean
  budget_status?: string
  budget_total_tokens?: number
  budget_limits?: { soft?: number; hard?: number; max?: number }
  fallback_activated?: boolean
  fallback_attempts?: Array<Record<string, unknown>>
  error_count: number
  timeline: RequestTimelineItem[]
  message_preview?: string
  answer_preview?: string
}

/** 会话保存回执独立于业务结果；saved 仅表示 Redis 已接受。 */
export interface SessionPersistence {
  status: 'saved' | 'memory_only' | 'unconfirmed'
  reason?: string
}

export interface QueryResultTable {
  result_id: string
  columns: string[]
  rows: Record<string, unknown>[]
  row_count: number
  query_limit?: number | null
  possibly_more?: boolean
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  queryResults?: QueryResultTable[]
  steps: SkillStep[]
  status: 'complete' | 'streaming' | 'error'
  timings?: TimingSummary
  requestSummary?: RequestSummary
  requestId?: string
  execution?: ExecutionSnapshot
  stopRequest?: StopRequest
  awaitingConfirmation?: boolean
  /** 前端连接中断，可能丢失 SSE 终态；不表示后端已停止。 */
  executionUncertain?: boolean
  termination?: { code: string; message: string }
  sessionPersistence?: SessionPersistence
  errorText?: string
  /** 失败时保存原始请求入参，用于重试 */
  retryInput?: { text: string; confirmToken?: string }
}

export interface GraphNode {
  id: string
  label: string
  properties?: Array<Record<string, unknown>>
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  label: string
}

export interface GraphData {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export const SKILL_LABELS: Record<string, string> = {
  semantic_retrieval: '语义检索',
  recall_history: '回查历史',
  query_data: '查询数据',
  handle_data: '数据处理',
  query_action: '业务规则检查',
  add_action: '注册业务动作',
  func_excute: '执行业务函数',
  func_execute: '执行业务函数',
  llm: 'LLM 思考',
  queue: '排队等待',
  semantic_cache: '语义缓存',
  budget: 'Token 预算',
  model_fallback: '模型降级',
}
