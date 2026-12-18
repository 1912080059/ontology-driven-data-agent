import { ChatMessage, ExecutionSnapshot, RequestSummary } from '../types'

export function snapshot(overrides: Partial<ExecutionSnapshot> = {}): ExecutionSnapshot {
  return {
    request_id: 'request-1', elapsed_ms: 1200, remaining_ms: 8800, timeout_ms: 10000,
    max_tool_calls: 4, tool_calls: 2, stop_reason: null, stop_code: null,
    cancellation_requested: false, in_flight: { name: 'execute_sql', kind: 'tool', is_write: true },
    queue_wait_ms: 250, state: 'running', cooperative: true, ...overrides,
  }
}

export function summary(execution?: ExecutionSnapshot): RequestSummary {
  return {
    request_id: execution?.request_id ?? 'request-1', session_id: 'session-1', status: 'success',
    model_used: 'test', total_duration_ms: 1200, total_ms: 1200, llm_ms: 800, tools_ms: 400,
    turns: 1, llm_calls: 1, tool_calls: 2, total_prompt_tokens: 10, total_completion_tokens: 10,
    total_tokens: 20, estimated_cost_usd: 0, cache_hit: false, error_count: 0, timeline: [],
    ...(execution ? { execution } : {}),
  }
}

export function assistant(overrides: Partial<ChatMessage> = {}): ChatMessage {
  return { id: 'assistant-1', role: 'assistant', content: '', steps: [], status: 'streaming', ...overrides }
}