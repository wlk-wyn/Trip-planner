<template>
  <a-modal open title="本页使用耗时" :footer="null" @cancel="emit('close')">
    <table>
      <thead><tr><th>操作</th><th>次数</th><th>最近</th><th>中位数</th><th>P95</th></tr></thead>
      <tbody><tr v-for="row in rows" :key="row.label">
        <th scope="row">{{ row.label }}</th><td>{{ row.count }}</td>
        <td>{{ show(row.last) }}</td><td>{{ show(row.median) }}</td><td>{{ show(row.p95) }}</td>
      </tr></tbody>
    </table>
    <p>仅统计当前标签页最近 200 条成功计时。单位为秒，每类满 20 条才显示 P95。重新打开可刷新。</p>
    <p>规划从提交到显示初稿、收到完整行程分别计时。助手和查价计至收到结果，包含网络等待。恢复已有任务不计入。</p>
  </a-modal>
</template>
<script setup lang="ts">
import { latencyRows } from '@/utils/latency'
const emit = defineEmits<{ close: [] }>()
const rows = latencyRows()
const show = (ms?: number) => ms == null ? '—' : ms < 10 ? '<0.01' : (ms / 1000).toFixed(2)
</script>
<style scoped>
table { width:100%; font-size:clamp(11px, 3vw, 13px); font-variant-numeric:tabular-nums; }
td,th { text-align:right; padding:10px 2px; border-bottom:1px solid var(--color-border); }
th:first-child { text-align:left; font-weight:500; }
p { font-size:12px; color:var(--color-muted); margin:12px 0 0; }
</style>
