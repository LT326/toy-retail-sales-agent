<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useChatStore } from '@/stores/chat'

const store = useChatStore()
const input = ref('')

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
</script>

<template>
  <div class="chat-layout">
    <!-- 左侧：会话列表 -->
    <aside class="panel sidebar">
      <div class="row" style="justify-content: space-between">
        <h3>会话</h3>
        <button @click="store.newSession()">新建</button>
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
        <div v-for="(m, i) in store.messages" :key="i" class="msg" :class="m.role">
          <div class="bubble">{{ m.content || (m.streaming ? '…' : '') }}</div>
          <div v-if="m.tools?.length" class="tools">
            <span v-for="(t, j) in m.tools" :key="j" class="tag">
              工具 {{ t.name }}
            </span>
          </div>
          <div v-if="m.gate" class="tools">
            <span class="tag warn">确认闸门：{{ m.gate }}</span>
          </div>
          <div v-if="m.notes?.length" class="tools">
            <span v-for="(n, j) in m.notes" :key="j" class="tag">{{ n }}</span>
          </div>
        </div>
      </div>

      <p v-if="store.error" class="error">{{ store.error }}</p>

      <div class="row input-row">
        <input
          v-model="input"
          style="flex: 1"
          placeholder="例如：给4岁孩子推荐200元以内的礼物"
          @keyup.enter="send"
        />
        <button class="primary" :disabled="store.sending" @click="send">发送</button>
        <button :disabled="store.sending" @click="confirmOrder">确认下单</button>
      </div>
      <div class="muted usage">
        本轮 LLM {{ store.lastUsage.llm_calls ?? 0 }} 次 · token
        {{ store.lastUsage.prompt_tokens ?? 0 }}+{{ store.lastUsage.completion_tokens ?? 0 }}
        · 估算 {{ store.lastCost }} 元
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
      <p class="muted">金额以计价工具为准，前端不做任何计算。</p>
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

.tools {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.input-row {
  margin-top: 10px;
}

.usage {
  margin-top: 6px;
  font-size: 12px;
}
</style>
