<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getJson, postJson } from '@/api/client'

interface OrderItem {
  name: string
  qty: number
  unit_price: number
  line_total: number
}

interface Order {
  order_no: string
  user_id: string
  member: boolean
  status: string
  items: OrderItem[]
  amounts: {
    subtotal: number
    full_reduction: number
    member_discount: number
    total_discount: number
    discount_capped: boolean
    final_total: number
  }
  created_at: string
}

const userId = ref('')
const orders = ref<Order[]>([])
const error = ref('')
const message = ref('')

async function load() {
  error.value = ''
  try {
    const data = await getJson<{ orders: Order[] }>('/orders', { user_id: userId.value })
    orders.value = data.orders
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

async function cancel(orderNo: string) {
  message.value = ''
  error.value = ''
  try {
    await postJson(`/orders/${orderNo}/cancel`, {})
    message.value = `已取消订单 ${orderNo}，库存已回滚`
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(load)
</script>

<template>
  <div class="panel">
    <h3>订单（店员视角：取消走人工通道）</h3>
    <div class="row">
      <input v-model="userId" placeholder="顾客标识（留空看全部）" style="width: 220px" />
      <button class="primary" @click="load">查询</button>
    </div>

    <p v-if="message" class="muted">{{ message }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <table style="margin-top: 12px">
      <thead>
        <tr>
          <th>订单号</th>
          <th>顾客</th>
          <th>明细</th>
          <th>金额</th>
          <th>状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="o in orders" :key="o.order_no">
          <td>{{ o.order_no }}</td>
          <td>
            {{ o.user_id }}
            <span v-if="o.member" class="tag">会员</span>
          </td>
          <td>
            <div v-for="item in o.items" :key="item.name">
              {{ item.name }} × {{ item.qty }}（¥{{ item.unit_price }}）
            </div>
          </td>
          <td>
            <div>小计 ¥{{ o.amounts.subtotal }}</div>
            <div class="muted">
              满减 {{ o.amounts.full_reduction }} · 会员折 {{ o.amounts.member_discount }}
            </div>
            <div>
              <strong>应付 ¥{{ o.amounts.final_total }}</strong>
              <span v-if="o.amounts.discount_capped" class="tag warn">优惠封顶</span>
            </div>
          </td>
          <td>
            <span class="tag" :class="o.status === '已取消' ? 'danger' : 'ok'">
              {{ o.status }}
            </span>
          </td>
          <td>
            <button :disabled="o.status === '已取消'" @click="cancel(o.order_no)">
              取消
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <p v-if="!orders.length" class="muted">还没有订单。</p>
  </div>
</template>
