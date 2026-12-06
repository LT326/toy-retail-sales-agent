<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
</script>

<template>
  <div class="layout">
    <header class="topbar">
      <div class="brand">星橙玩具 · 智能导购</div>
      <nav class="nav">
        <RouterLink to="/chat">对话</RouterLink>
        <RouterLink to="/products">商品</RouterLink>
        <RouterLink to="/orders">订单</RouterLink>
        <RouterLink to="/eval">评估</RouterLink>
        <RouterLink to="/kb">知识库</RouterLink>
      </nav>
    </header>
    <main class="content">
      <RouterView />
    </main>
  </div>
</template>
