/**
 * 后端接口封装：REST + SSE。
 *
 * SSE 用 fetch + ReadableStream（EventSource 只支持 GET，而对话是 POST）。
 */

export interface ChatEvent {
  type: string
  [key: string]: unknown
}

const BASE = import.meta.env.VITE_API_BASE || '/api'

function buildUrl(path: string, params?: Record<string, unknown>): string {
  const url = new URL(`${BASE}${path}`, window.location.origin)
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value))
      }
    }
  }
  return url.pathname + url.search
}

async function handle<T>(resp: Response): Promise<T> {
  if (!resp.ok) {
    let detail = resp.statusText
    try {
      const body = await resp.json()
      detail = body.detail || JSON.stringify(body)
    } catch {
      /* 忽略解析失败 */
    }
    throw new Error(detail)
  }
  return resp.json() as Promise<T>
}

export function getJson<T>(path: string, params?: Record<string, unknown>): Promise<T> {
  return fetch(buildUrl(path, params)).then((r) => handle<T>(r))
}

export function postJson<T>(path: string, body: unknown): Promise<T> {
  return fetch(buildUrl(path), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).then((r) => handle<T>(r))
}

export function delJson<T>(path: string, params?: Record<string, unknown>): Promise<T> {
  return fetch(buildUrl(path, params), { method: 'DELETE' }).then((r) => handle<T>(r))
}

/** 流式对话：逐事件产出（后端每条事件是一行 `data: {...}`）。 */
export async function* streamChat(
  body: { user_id: string; session_id: string; message: string },
  signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const resp = await fetch(buildUrl('/chat/stream'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!resp.ok || !resp.body) {
    throw new Error(`对话请求失败：${resp.status}`)
  }
  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() ?? ''
    for (const line of lines) {
      const trimmed = line.trim()
      if (!trimmed.startsWith('data:')) continue
      const payload = trimmed.slice(5).trim()
      if (payload === '[DONE]') return
      try {
        yield JSON.parse(payload) as ChatEvent
      } catch {
        /* 忽略半包 */
      }
    }
  }
}
