<template>
  <section class="edit-preview" aria-label="待保存修改">
    <div class="edit-preview-heading"><strong>待保存修改</strong><span>{{ changes.length ? `${changes.length} 天有调整` : '暂未修改地点或时间' }}</span></div>
    <details v-if="changes.length">
      <summary>查看改动</summary>
      <article v-for="day in changes" :key="day.date"><h3>第 {{ day.dayIndex + 1 }} 天 · {{ day.date }}</h3><ul><li v-for="(line, index) in day.lines" :key="index">{{ line }}</li></ul></article>
    </details>
    <p>修改仍在草稿中。保存时会检查变动日期；尚未确认的交通、开放时间与费用会保留提示。</p>
  </section>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import type { TripPlan } from '@/types'
import { editPreview } from '@/utils/editPreview'
const props = defineProps<{ before: TripPlan | null; after: TripPlan | null }>()
const changes = computed(() => editPreview(props.before, props.after))
</script>
<style scoped>
.edit-preview{margin:14px 0;padding:16px 20px;border:1px solid var(--color-border);border-radius:12px;background:var(--color-surface);font-size:12px;color:var(--color-text)}.edit-preview-heading{display:flex;gap:12px;align-items:center}.edit-preview-heading span,p{color:var(--color-muted)}p{margin:10px 0 0;line-height:1.7}summary{cursor:pointer;min-height:44px;display:flex;align-items:center;color:var(--travel-accent)}summary:focus-visible{outline:2px solid var(--travel-accent);outline-offset:3px}h3{font-size:12px;margin:10px 0 5px}ul{margin:0;padding-left:18px;line-height:1.9;overflow-wrap:anywhere}@media(max-width:480px){.edit-preview{padding:14px}.edit-preview-heading{justify-content:space-between}}
</style>
