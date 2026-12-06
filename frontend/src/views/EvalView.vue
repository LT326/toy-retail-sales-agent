<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getJson, postJson } from '@/api/client'

interface Scenario {
  id: string
  name: string
  turns: string[]
  default_run: boolean
}

interface EvalResult {
  scenario_id: string
  name: string
  passed: boolean
  detail: string
  llm_calls: number
  prompt_tokens: number
  completion_tokens: number
  elapsed_ms: number
  cost: number
  replies: string[]
}

interface EvalRunRow {
  id: number
  scenario_id: string
  scenario_name: string
  passed: boolean
  llm_calls: number
  cost: number
  created_at: string
}

const scenarios = ref<Scenario[]>([])
const results = ref<EvalResult[]>([])
const history = ref<EvalRunRow[]>([])
const running = ref(false)
const error = ref('')

async function loadScenarios() {
  const data = await getJson<{ scenarios: Scenario[] }>('/eval/scenarios')
  scenarios.value = data.scenarios
}

async function loadHistory() {
  const data = await getJson<{ runs: EvalRunRow[] }>('/eval/runs', { limit: 20 })
  history.value = data.runs
}

async function run(scenarioId = '') {
  running.value = true
  error.value = ''
  try {
    const data = await postJson<{ results: EvalResult[] }>('/eval/run', {
      scenario_id: scenarioId,
      user_id: 'ui_eval',
    })
    results.value = data.results
    await loadHistory()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    running.value = false
  }
}

onMounted(async () => {
  await loadScenarios()
  await loadHistory()
})
</script>

<template>
  <div class="eval-layout">
    <div class="panel">
      <h3>场景清单</h3>
      <div class="row" style="margin-bottom: 8px">
        <button class="primary" :disabled="running" @click="run()">
          跑默认三场景（T-01~T-03）
        </button>
        <span class="muted">会真实调用大模型，产生 token 费用</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>编号</th>
            <th>场景</th>
            <th>轮次</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in scenarios" :key="s.id">
            <td>{{ s.id }}</td>
            <td>
              {{ s.name }}
              <span v-if="s.default_run" class="tag ok">默认</span>
            </td>
            <td>
              <div v-for="(t, i) in s.turns" :key="i" class="muted">{{ i + 1 }}. {{ t }}</div>
            </td>
            <td>
              <button :disabled="running" @click="run(s.id)">运行</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="panel">
      <h3>本次结果</h3>
      <p v-if="error" class="error">{{ error }}</p>
      <p v-if="running" class="muted">运行中，请稍候…</p>
      <div v-for="r in results" :key="r.scenario_id" class="result">
        <div class="row">
          <span class="tag" :class="r.passed ? 'ok' : 'danger'">
            {{ r.passed ? '通过' : '失败' }}
          </span>
          <strong>{{ r.scenario_id }} {{ r.name }}</strong>
        </div>
        <div class="muted">结论：{{ r.detail }}</div>
        <div class="muted">
          LLM {{ r.llm_calls }} 次 · token {{ r.prompt_tokens }}+{{ r.completion_tokens }} ·
          {{ r.elapsed_ms }}ms · 估算 {{ r.cost }} 元
        </div>
        <div v-for="(reply, i) in r.replies" :key="i" class="reply">
          第 {{ i + 1 }} 轮：{{ reply }}
        </div>
      </div>
      <p v-if="!results.length && !running" class="muted">点上面的按钮跑一次。</p>
    </div>

    <div class="panel">
      <h3>历史记录</h3>
      <table>
        <thead>
          <tr>
            <th>时间</th>
            <th>场景</th>
            <th>结果</th>
            <th>调用</th>
            <th>成本</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="h in history" :key="h.id">
            <td class="muted">{{ h.created_at.slice(0, 19).replace('T', ' ') }}</td>
            <td>{{ h.scenario_id }}</td>
            <td>
              <span class="tag" :class="h.passed ? 'ok' : 'danger'">
                {{ h.passed ? '通过' : '失败' }}
              </span>
            </td>
            <td>{{ h.llm_calls }}</td>
            <td>{{ h.cost }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!history.length" class="muted">暂无历史。</p>
    </div>
  </div>
</template>

<style scoped>
.eval-layout {
  display: grid;
  gap: 12px;
  grid-template-columns: 1.2fr 1fr 0.8fr;
  align-items: start;
}

.result {
  border-top: 1px solid var(--border);
  padding: 8px 0;
}

.reply {
  font-size: 12px;
  color: var(--muted);
  margin-top: 2px;
}
</style>
