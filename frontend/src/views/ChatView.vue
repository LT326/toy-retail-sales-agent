<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { useChatStore } from '@/stores/chat'

const store = useChatStore()
const input = ref('')
const inputEl = ref<HTMLInputElement | null>(null)
const hint = ref('')
let hintTimer: ReturnType<typeof setTimeout> | undefined

// 空状态给出的示例问题，点击即发
const EXAMPLES = [
  '给4岁孩子推荐200元以内的礼物',
  '你们店卖的最火的一款礼物是什么？',
  '恐龙乐园积木有货吗？',
  '退换货要几天？',
]

onMounted(async () => {
  await store.loadSessions()
  await store.loadCart()
})

async function send() {
  const text = input.value
  input.value = ''
  await store.send(text)
}

// 「确认下单」按钮只负责把这句话发出去，判定仍由后端闸门看顾客原话
async function confirmOrder() {
  await store.send('确认下单')
}

// 「新建」必须给出看得见的反馈：清空消息与输入框、聚焦输入框、提示已开启新对话
function startNew() {
  store.newSession()
  input.value = ''
  hint.value = '已开启新对话，直接输入问题即可'
  if (hintTimer) clearTimeout(hintTimer)
  hintTimer = setTimeout(() => {
    hint.value = ''
  }, 2500)
  nextTick(() => inputEl.value?.focus())
}
</script>

<template>
  <div class="chat-layout">
    <!-- 左侧：会话列表 -->
    <aside class="panel sidebar">
      <div class="row" style="justify-content: space-between">
        <h3>会话</h3>
        <button @click="startNew">新建</button>
      </div>
      <div
        v-for="s in store.sessions"
        :key="s.session_id"
        class="session-item"
        :class="{ active: s.session_id === store.sessionId }"
        @click="store.selectSession(s.session_id)"
      >
        <div class="title">{{ s.title || '新会话' }}</div>
        <div class="muted">{{ s.session_id.slice(0, 8) }}</div>
      </div>
      <p v-if="!store.sessions.length" class="muted">还没有会话，发一句话试试。</p>
    </aside>

    <!-- 中间：消息流 -->
    <section class="panel chat-main">
      <div class="messages">
        <div v-if="!store.messages.length" class="empty">
          <p class="empty-title">开始一段新对话</p>
          <p class="muted">可以这样问：</p>
          <div class="examples">
            <button
              v-for="(q, i) in EXAMPLES"
              :key="i"
              class="chip"
              :disabled="store.sending"
              @click="store.send(q)"
            >
              {{ q }}
            </button>
          </div>
        </div>
        <div v-for="(m, i) in store.messages" :key="i" class="msg" :class="m.role">
          <div class="bubble">{{ m.content || (m.streaming ? '…' : '') }}</div>
        </div>
      </div>

      <p v-if="store.error" class="error">{{ store.error }}</p>
      <p v-if="hint" class="hint">{{ hint }}</p>

      <div class="row input-row">
        <input
          ref="inputEl"
          v-model="input"
          style="flex: 1"
          placeholder="例如：给4岁孩子推荐200元以内的礼物"
          @keyup.enter="send"
        />
        <button class="primary" :disabled="store.sending" @click="send">发送</button>
        <button :disabled="store.sending" @click="confirmOrder">确认下单</button>
      </div>
    </section>

    <!-- 右侧：购物车 -->
    <aside class="panel sidebar">
      <div class="row" style="justify-content: space-between">
        <h3>购物车</h3>
        <button @click="store.loadCart()">刷新</button>
      </div>
      <table v-if="store.cart.length">
        <thead>
          <tr>
            <th>商品</th>
            <th>数量</th>
            <th>单价</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in store.cart" :key="item.name">
            <td>{{ item.name }}</td>
            <td>{{ item.qty }}</td>
            <td>{{ item.unit_price }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="muted">购物车是空的。</p>
      <p class="muted">优惠与应付金额以结算结果为准。</p>
    </aside>
  </div>
</template>

<style scoped>
.chat-layout {
  display: grid;
  grid-template-columns: 220px 1fr 260px;
  gap: 12px;
  height: 100%;
}

.sidebar {
  overflow-y: auto;
}

.session-item {
  padding: 8px;
  border-radius: 6px;
  cursor: pointer;
}

.session-item.active {
  background: var(--brand-soft);
}

.session-item .title {
  font-weight: 600;
}

.chat-main {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.messages {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-right: 4px;
}

.empty {
  margin: auto 0;
  text-align: center;
}

.empty-title {
  font-size: 16px;
  font-weight: 600;
  margin-bottom: 4px;
}

.examples {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: center;
  margin-top: 8px;
}

.chip {
  border: 1px solid var(--border);
  background: var(--panel);
  border-radius: 999px;
  padding: 6px 12px;
  cursor: pointer;
}

.chip:hover:not(:disabled) {
  border-color: var(--brand);
  color: var(--brand);
}

.msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.msg.user {
  align-items: flex-end;
}

.bubble {
  max-width: 78%;
  padding: 8px 12px;
  border-radius: 10px;
  background: #f1f3f9;
  white-space: pre-wrap;
}

.msg.user .bubble {
  background: var(--brand);
  color: #fff;
}

.hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--brand);
}

.input-row {
  margin-top: 10px;
}
</style>
