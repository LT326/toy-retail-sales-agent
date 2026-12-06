import { createRouter, createWebHistory } from 'vue-router'
import ChatView from './views/ChatView.vue'
import ProductsView from './views/ProductsView.vue'
import OrdersView from './views/OrdersView.vue'
import EvalView from './views/EvalView.vue'
import KbView from './views/KbView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/chat' },
    { path: '/chat', name: 'chat', component: ChatView },
    { path: '/products', name: 'products', component: ProductsView },
    { path: '/orders', name: 'orders', component: OrdersView },
    { path: '/eval', name: 'eval', component: EvalView },
    { path: '/kb', name: 'kb', component: KbView },
  ],
})
