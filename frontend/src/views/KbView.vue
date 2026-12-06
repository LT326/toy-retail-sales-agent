<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getJson, postJson } from '@/api/client'

interface KbDoc {
  id: number
  title: string
  source_path: string
  chunk_count: number
}

interface KbChunk {
  id: number
  chunk_index: number
  parent_title: string
  content: string
}

interface Hit {
  id: number
  doc_title: string
  content: string
  score: number
}

const docs = ref<KbDoc[]>([])
const chunks = ref<KbChunk[]>([])
const selectedDoc = ref<number | null>(null)
const title = ref('')
const content = ref('')
const query = ref('')
const hits = ref<Hit[]>([])
const message = ref('')
const error = ref('')

async function loadDocs() {
  const data = await getJson<{ documents: KbDoc[] }>('/kb/documents')
  docs.value = data.documents
}

async function showChunks(docId: number) {
  selectedDoc.value = docId
  const data = await getJson<{ chunks: KbChunk[] }>(`/kb/documents/${docId}/chunks`)
  chunks.value = data.chunks
}

async function createDoc() {
  message.value = ''
  error.value = ''
  try {
    const result = await postJson<{ chunks: number; skipped: boolean }>('/kb/documents', {
      title: title.value,
      content: content.value,
    })
    message.value = result.skipped
      ? '内容未变，已跳过重新灌库'
      : `已灌入 ${result.chunks} 个切块`
    title.value = ''
    content.value = ''
    await loadDocs()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

async function search() {
  message.value = ''
  error.value = ''
  try {
    const data = await postJson<{ hits: Hit[]; error?: string }>('/kb/search', {
      query: query.value,
      top_k: 3,
    })
    if (data.error) {
      error.value = data.error
      hits.value = []
      return
    }
    hits.value = data.hits
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(loadDocs)
</script>

<template>
  <div class="kb-layout">
    <div class="panel">
      <h3>知识库文档</h3>
      <table>
        <thead>
          <tr>
            <th>标题</th>
            <th>切块</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="d in docs" :key="d.id">
            <td>{{ d.title }}</td>
            <td>{{ d.chunk_count }}</td>
            <td><button @click="showChunks(d.id)">看切块</button></td>
          </tr>
        </tbody>
      </table>
      <p v-if="!docs.length" class="muted">还没有文档，先在右边新增一篇。</p>

      <div v-if="selectedDoc" style="margin-top: 12px">
        <h3>切块明细</h3>
        <div v-for="c in chunks" :key="c.id" class="chunk">
          <div class="muted">#{{ c.chunk_index }} · {{ c.parent_title }}</div>
          <div>{{ c.content }}</div>
        </div>
      </div>
    </div>

    <div class="panel">
      <h3>新增 / 更新文档</h3>
      <div class="col">
        <input v-model="title" placeholder="标题，例如：门店活动细则" />
        <textarea v-model="content" rows="8" placeholder="Markdown 正文，按 ## 小节写效果最好"></textarea>
        <button class="primary" @click="createDoc">灌入知识库</button>
      </div>
      <p v-if="message" class="muted">{{ message }}</p>
      <p v-if="error" class="error">{{ error }}</p>

      <h3 style="margin-top: 16px">检索测试</h3>
      <div class="row">
        <input v-model="query" style="flex: 1" placeholder="例如：退换货要几天" />
        <button @click="search">检索</button>
      </div>
      <div v-for="h in hits" :key="h.id" class="chunk">
        <div class="muted">[{{ h.id }}] 《{{ h.doc_title }}》 score={{ h.score }}</div>
        <div>{{ h.content }}</div>
      </div>
      <p v-if="!hits.length" class="muted">检索结果会显示在这里。</p>
    </div>
  </div>
</template>

<style scoped>
.kb-layout {
  display: grid;
  gap: 12px;
  grid-template-columns: 1fr 1fr;
  align-items: start;
}

.col {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.chunk {
  border-top: 1px solid var(--border);
  padding: 8px 0;
  white-space: pre-wrap;
}
</style>
