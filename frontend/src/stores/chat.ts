/** 对话状态（Pinia）：会话、消息、事件流、购物车。 */

import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getJson, streamChat, type ChatEvent } from '@/api/client'

export interface ToolCall {
  name: string
  args: Record<string, unknown>
  result: unknown
}

export interface Message {
  role: 'user' | 'assistant'
  content: string
  streaming?: boolean
  tools?: ToolCall[]
  gate?: string
  notes?: string[]
}

export interface SessionItem {
  session_id: string
  user_id: string
  title: string
  created_at: string
}

export const useChatStore = defineStore('chat', () => {
  const userId = ref('demo_customer')
  const sessionId = ref('')
  const sessions = ref<SessionItem[]>([])
  const messages = ref<Message[]>([])
  const cart = ref<Array<{ name: string; qty: number; unit_price: number }>>([])
  const sending = ref(false)
  const lastUsage = ref<Record<string, number>>({})
  const lastCost = ref(0)
  const error = ref('')

  async function loadSessions() {
    const data = await getJson<{ sessions: SessionItem[] }>('/sessions', {
      user_id: userId.value,
    })
    sessions.value = data.sessions
  }

  async function loadCart() {
    const data = await getJson<{
      items: Array<{ name: string; qty: number; unit_price: number }>
    }>('/cart', { user_id: userId.value })
    cart.value = data.items
  }

  async function loadHistory(sessionIdValue: string) {
    const data = await getJson<{
      messages: Array<{ role: string; content: string }>
    }>(`/sessions/${sessionIdValue}/messages`)
    messages.value = data.messages.map((m) => ({
      role: m.role === 'user' ? 'user' : 'assistant',
      content: m.content,
    }))
  }

  async function selectSession(sessionIdValue: string) {
    sessionId.value = sessionIdValue
    await loadHistory(sessionIdValue)
    await loadCart()
  }

  function newSession() {
    sessionId.value = ''
    messages.value = []
    error.value = ''
  }

  async function send(text: string) {
    const content = text.trim()
    if (!content || sending.value) return
    sending.value = true
    error.value = ''
    messages.value.push({ role: 'user', content })
    const reply: Message = { role: 'assistant', content: '', streaming: true, tools: [], notes: [] }
    messages.value.push(reply)

    try {
      for await (const event of streamChat({
        user_id: userId.value,
        session_id: sessionId.value,
        message: content,
      })) {
        handleEvent(event, reply)
      }
    } catch (err) {
      error.value = err instanceof Error ? err.message : String(err)
    } finally {
      reply.streaming = false
      sending.value = false
      await loadCart()
      await loadSessions()
    }
  }

  function handleEvent(event: ChatEvent, reply: Message) {
    switch (event.type) {
      case 'session':
        sessionId.value = String(event.session_id)
        break
      case 'token':
        reply.content += String(event.content ?? '')
        break
      case 'tool':
        reply.tools?.push({
          name: String(event.name),
          args: (event.args as Record<string, unknown>) ?? {},
          result: event.result,
        })
        break
      case 'gate':
        reply.gate = String(event.gate)
        break
      case 'correction':
        reply.notes?.push(`真实性纠偏（${event.kind}）`)
        break
      case 'audit':
        if (event.passed === false) {
          reply.notes?.push(`计价审计拦截：${JSON.stringify(event.violations)}`)
        }
        break
      case 'route':
        reply.notes?.push(`意图路由：${event.intent}`)
        break
      case 'answer':
        // 最终回答以 answer 事件为准（闸门/兜底话术由程序生成）
        reply.content = String(event.answer ?? reply.content)
        break
      case 'done':
        lastUsage.value = (event.usage as Record<string, number>) ?? {}
        lastCost.value = Number(event.cost ?? 0)
        if (event.answer) reply.content = String(event.answer)
        break
      case 'error':
        error.value = String(event.message ?? '未知错误')
        break
      default:
        break
    }
  }

  return {
    userId,
    sessionId,
    sessions,
    messages,
    cart,
    sending,
    lastUsage,
    lastCost,
    error,
    loadSessions,
    loadCart,
    loadHistory,
    selectSession,
    newSession,
    send,
  }
})
