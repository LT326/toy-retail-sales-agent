<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getJson, postJson } from '@/api/client'

interface Product {
  name: string
  category: string
  age: string
  price: number
  stock: number
}

const userId = ref('demo_customer')
const keyword = ref('')
const ageGroup = ref('')
const maxPrice = ref('')
const products = ref<Product[]>([])
const message = ref('')
const error = ref('')

async function search() {
  error.value = ''
  try {
    const data = await getJson<{ products: Product[] }>('/products', {
      keyword: keyword.value,
      age_group: ageGroup.value,
      max_price: maxPrice.value,
    })
    products.value = data.products
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

async function addToCart(name: string) {
  message.value = ''
  error.value = ''
  try {
    await postJson('/cart/items', { user_id: userId.value, name, qty: 1 })
    message.value = `已加购：${name}`
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(search)
</script>

<template>
  <div class="panel">
    <h3>商品目录</h3>
    <div class="row">
      <input v-model="keyword" placeholder="关键词：恐龙 / 积木 / 毛绒" />
      <input v-model="ageGroup" placeholder="年龄：4" style="width: 90px" />
      <input v-model="maxPrice" placeholder="价格上限" style="width: 110px" />
      <button class="primary" @click="search">检索</button>
      <span class="muted">顾客标识</span>
      <input v-model="userId" style="width: 150px" />
    </div>

    <p v-if="message" class="muted">{{ message }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid" style="margin-top: 12px">
      <div v-for="p in products" :key="p.name" class="card">
        <div class="name">{{ p.name }}</div>
        <div class="muted">{{ p.category }} · {{ p.age }}</div>
        <div class="price">¥{{ p.price }}</div>
        <div class="muted">库存 {{ p.stock }} 件</div>
        <button @click="addToCart(p.name)">加购</button>
      </div>
    </div>
    <p v-if="!products.length" class="muted">没有命中商品，换个关键词试试。</p>
  </div>
</template>

<style scoped>
.card {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.name {
  font-weight: 600;
}

.price {
  color: var(--brand);
  font-weight: 700;
}
</style>
