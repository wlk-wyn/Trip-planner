<template>
  <section v-if="today" aria-label="今日出行" class="today">
    <header><strong>今日出行 · {{ today.label }}</strong><button v-if="today.index !== selected" type="button" @click="emit('show', today.index)">查看今天 ↗</button></header>
    <div v-for="({item,url,gate}, i) in today.stops" :key="item.id">
      <span>{{ i ? '下一站 · ' : '' }}{{ item.start_time }} {{ item.name }}{{ item.fixed ? ' · 时间已固定' : '' }}</span>
      <a v-if="url" :href="url" target="_blank" rel="noopener noreferrer">{{ gate ? '入口导航' : '高德导航' }} ↗</a>
    </div>
    <small>按北京时间和计划推算，未使用实时定位</small>
  </section>
</template>
<script setup lang="ts">
import { ref, computed, onUnmounted } from 'vue'
import type { TripPlan } from '@/types'
import { todayRoute } from '@/utils/today'
import { planningToday } from '@/utils/tripDates'
const props = defineProps<{ days: TripPlan['days']; selected: number }>()
const emit = defineEmits<{ show: [index: number] }>()
const now = ref(new Date())
const timer = setInterval(() => { now.value = new Date() }, 15000)
onUnmounted(() => clearInterval(timer))
const time = new Intl.DateTimeFormat('en-GB', {timeZone:'Asia/Shanghai', hour:'2-digit', minute:'2-digit', hourCycle:'h23'})
const today = computed(() => todayRoute(props.days, planningToday(), time.format(now.value)))
</script>
<style scoped>
.today { padding: 14px 16px; background: var(--color-subtle); border-radius: 16px; font-size: 13px; margin-bottom: 12px; }
header, .today div { display:flex; justify-content:space-between; align-items:center; gap:12px; overflow-wrap:anywhere; }
button, a { cursor:pointer; white-space:nowrap; color:var(--travel-accent); font:inherit; border:0; background:transparent; padding:8px 0; }
small { color:var(--color-muted); }
</style>
