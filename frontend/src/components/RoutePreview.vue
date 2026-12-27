<template>
  <header>
    <strong>路线初稿</strong>
    <span>{{ elapsed }} 秒</span>
    <button type="button" :disabled="cancelling" @click="$emit('cancel')">{{ cancelling ? '正在取消…' : '取消生成' }}</button>
  </header>
  <nav v-if="days.length > 1" aria-label="查看已生成的日期">
    <button v-for="day in days" :key="day.date" type="button" :aria-pressed="day.date === current.date"
            @click="selected = day.date">第 {{ day.number }} 天</button>
  </nav>
  <div class="summary" role="status">
    <strong>{{ current.date }}</strong>
    <span>{{ previewStatus(current) }}</span>
  </div>
  <ol :key="current.date" :aria-label="`第 ${current.number} 天路线`">
    <li v-for="(stop, i) in current.stops" :key="i">
      <div class="stop">
        <time v-if="current.start_times?.[i]">{{ current.start_times[i] }}</time>
        <span v-else class="order">{{ i + 1 }}</span>
        <strong>{{ stop }}</strong>
        <small>{{ stopDetail(current, i) }}</small>
      </div>
      <p v-if="i + 1 < current.stops.length && current.phase !== 'outline'">
        {{ legDetail(current, i) }}
      </p>
    </li>
  </ol>
  <footer><div>{{ stage }}</div>地点和时间可能调整，完成后自动保存。</footer>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { PlanningRun } from '@/types'
import { previewDays, previewStatus, stopDetail, legDetail } from '@/utils/routePreview'

const props = defineProps<{
  preview: NonNullable<PlanningRun['route_preview']>
  elapsed: number
  stage: string
  cancelling: boolean
}>()
defineEmits<{ cancel: [] }>()
const selected = ref('')
const days = computed(() => previewDays(props.preview))
const current = computed(() => days.value.find(d => d.date === selected.value) ?? days.value[0])
</script>

<style scoped>
header, nav, .summary, .stop { display:flex; align-items:center; gap:10px; }
header strong { font-size:17px; }
header span { margin-right:auto; font-variant-numeric:tabular-nums; }
button { font:inherit; font-size:13px; color:var(--color-muted); border:0; background:none; padding:7px 0; cursor:pointer; }
button:disabled { opacity:.55; }
nav { overflow-x:auto; margin:14px 0 0; padding:3px; gap:5px; }
nav button { padding:8px 15px; white-space:nowrap; border-radius:22px; background:var(--color-subtle); }
nav button[aria-pressed=true] { background:var(--color-primary); color:var(--color-on-primary); }
.summary { margin:18px 0 12px; font-size:13px; justify-content:space-between; flex-wrap:wrap; }
ol { list-style:none; margin:0; padding:4px 6px 4px 0; max-height:43vh; overflow:auto; }
.stop { display:grid; grid-template-columns:45px 1fr auto; font-size:14px; }
.stop strong { overflow-wrap:anywhere; font-weight:550; }
time, .order { color:var(--color-primary); font-size:13px; font-variant-numeric:tabular-nums; }
.order { display:grid; place-items:center; border-radius:50%; background:var(--color-subtle); width:25px; height:25px; }
footer, header span, .summary span, small, p { color:var(--color-muted); font-size:12px; }
p { margin:5px 0 5px 12px; padding:3px 0 3px 42px; border-left:1px solid var(--color-border); }
footer div { margin-bottom:3px; color:var(--color-text); overflow-wrap:anywhere; }
footer { border-top:1px solid var(--color-border); margin-top:14px; padding-top:12px; line-height:1.6; }
@media (max-width:520px) {
  .stop { grid-template-columns:40px minmax(0,1fr); gap:3px 8px; }
  small:not(:empty) { grid-column:2; }
  p { padding-left:35px; }
}
@media (prefers-reduced-motion:no-preference) {
  ol { animation: show-day .24s ease-out; }
  @keyframes show-day { from { opacity:.35; transform:translateX(7px); } }
}
</style>
