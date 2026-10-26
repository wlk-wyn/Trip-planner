<template>
  <section ref="preview" class="edit-preview" aria-label="待保存修改">
    <div class="edit-preview-heading"><strong>待保存修改</strong><span>{{ changes.length ? `${changes.length} 天有调整` : '暂未修改地点或时间' }}</span></div>
    <details v-if="changes.length" ref="details">
      <summary>查看改动</summary>
      <article v-for="day in changes" :key="day.date"><h3>第 {{ day.dayIndex + 1 }} 天 · {{ day.date }}</h3><ul><li v-for="(line, index) in day.lines" :key="index">{{ line }}</li></ul></article>
    </details>
    <p>修改仍在草稿中。保存时会检查变动日期；尚未确认的交通、开放时间与费用会保留提示。</p>
    <div v-if="controls" class="mobile-edit-bar" role="group" aria-label="草稿操作">
      <button type="button" class="review" :disabled="saving" @click="reviewChanges"><strong>{{ changes.length ? `${changes.length} 天有调整` : '草稿未保存' }}</strong><span>查看改动 ↑</span></button>
      <button type="button" :disabled="saving || !canUndo" @click="emit('undo')">撤销</button>
      <button type="button" :disabled="saving" @click="emit('cancel')">取消</button>
      <button type="button" class="save" :disabled="saving" :aria-busy="saving" @click="emit('save')">{{ saving ? '保存中…' : '保存修改' }}</button>
    </div>
  </section>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import type { TripPlan } from '@/types'
import { editPreview } from '@/utils/editPreview'
const props = defineProps<{ before: TripPlan | null; after: TripPlan | null; controls?: boolean; saving?: boolean; canUndo?: boolean }>()
const emit = defineEmits<{ undo: []; cancel: []; save: [] }>()
const changes = computed(() => editPreview(props.before, props.after))
const preview = ref<HTMLElement | null>(null)
const details = ref<HTMLDetailsElement | null>(null)
function reviewChanges() {
  if (details.value) details.value.open = true
  preview.value?.scrollIntoView({ block: 'start', behavior: 'instant' })
  details.value?.querySelector('summary')?.focus({ preventScroll: true })
}
</script>
<style scoped>
.edit-preview{margin:14px 0;padding:16px 20px;border:1px solid var(--color-border);border-radius:12px;background:var(--color-surface);font-size:12px;color:var(--color-text)}.edit-preview-heading{display:flex;gap:12px;align-items:center}.edit-preview-heading span,p{color:var(--color-muted)}p{margin:10px 0 0;line-height:1.7}summary{cursor:pointer;min-height:44px;display:flex;align-items:center;color:var(--travel-accent)}summary:focus-visible{outline:2px solid var(--travel-accent);outline-offset:3px}h3{font-size:12px;margin:10px 0 5px}ul{margin:0;padding-left:18px;line-height:1.9;overflow-wrap:anywhere}@media(max-width:480px){.edit-preview{padding:14px}.edit-preview-heading{justify-content:space-between}}
</style>
<style scoped>
.edit-preview{scroll-margin-top:72px}.mobile-edit-bar{display:none}
@media(max-width:640px){
  .edit-preview{scroll-margin-top:20px}
  .mobile-edit-bar{position:fixed;inset:auto 0 0;z-index:80;display:flex;align-items:center;gap:6px;padding:10px 12px calc(10px + env(safe-area-inset-bottom));border-top:1px solid var(--color-border);background:var(--color-surface);box-shadow:0 -6px 24px #00000008}
  .mobile-edit-bar button{min-height:44px;min-width:44px;flex-shrink:0;padding:8px;border:1px solid var(--color-border);border-radius:12px;background:var(--color-surface);color:var(--color-text);font:inherit;font-size:12px;cursor:pointer}
  .mobile-edit-bar .review{flex:1;min-width:0;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;border:0;padding:2px 4px;text-align:left;line-height:1.6}
  .review strong{font-size:11px;font-weight:500}.review span{font-size:10px;color:var(--color-muted)}
  .mobile-edit-bar .save{min-width:80px;background:var(--travel-accent-fill,#0071e3);color:#fff;border-color:transparent}
  .mobile-edit-bar button:disabled{opacity:.5;cursor:not-allowed}.mobile-edit-bar button:focus-visible{outline:2px solid var(--travel-accent,#0071e3);outline-offset:2px}
}
</style>
