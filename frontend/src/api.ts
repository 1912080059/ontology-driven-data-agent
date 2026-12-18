declare const __AGENT_API_KEY__: string

type ApiHeaders = Record<string, string>

const agentApiKey = __AGENT_API_KEY__ || 'demo-key'

export function apiHeaders(headers: ApiHeaders = {}): ApiHeaders {
  return {
    ...headers,
    'X-API-Key': agentApiKey,
  }
}

export function apiJsonHeaders(headers: ApiHeaders = {}): ApiHeaders {
  return apiHeaders({
    'Content-Type': 'application/json',
    ...headers,
  })
}