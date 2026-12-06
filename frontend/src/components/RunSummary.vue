<template>
  <details v-if="run.metrics?.schema_version === 1" class="run-summary" :open="expanded || undefined">
    <summary><span>查看处理记录</span><span class="run-summary-time">{{ durationText(run.metrics.processing_seconds) }}</span></summary>
    <div class="run-summary-body">
      <dl>
        <div v-if="run.kind === 'create' && timing?.preview"><dt>提交到显示首日路线</dt><dd>{{ durationText((timing.preview - timing.start) / 1000) }}</dd></div>
        <div v-if="run.kind === 'create' && timing?.complete"><dt>提交到完整行程就绪</dt><dd>{{ durationText((timing.complete - timing.start) / 1000) }}</dd></div>
        <div v-if="run.metrics.queue_seconds != null"><dt>开始前等待</dt><dd>{{ durationText(run.metrics.queue_seconds) }}</dd></div>
        <div v-for="row in phaseRows(run.metrics)" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></div>
        <div><dt>模型调用</dt><dd>{{ run.metrics.model.calls }} 次<span v-if="run.metrics.model.in_flight"> · {{ run.metrics.model.in_flight }} 次等待响应</span><span v-if="run.metrics.model.failed_calls"> · {{ run.metrics.model.failed_calls }} 次未完成</span></dd></div>
        <div><dt>模型累计用时</dt><dd>{{ durationText(run.metrics.model.seconds) }}</dd></div>
        <div><dt>输入 Token</dt><dd>{{ tokensText(run.metrics.model.input_tokens, run.metrics.model.reported_input_tokens, run.metrics.model.input_tokens_reported_calls, run.metrics.model.calls) }}</dd></div>
        <div><dt>输出 Token</dt><dd>{{ tokensText(run.metrics.model.output_tokens, run.metrics.model.reported_output_tokens, run.metrics.model.output_tokens_reported_calls, run.metrics.model.calls) }}</dd></div>
      </dl>
      <p v-if="run.metrics.attempt > 1">这是恢复后的第 {{ run.metrics.attempt }} 次处理，未合并此前中断的用量。</p>
      <p v-if="run.status === 'cancelled' || run.metrics.model.in_flight">记录可能尚不完整，以最后保存的统计为准。</p>
      <p v-if="run.status === 'running'">执行中的统计会定期刷新，Token 通常在单次调用结束后回传。</p>
      <p>仅统计当前后台任务，不含提交前的需求理解或独立推荐。阶段耗时已包含模型与交通查询等待；模型累计用时含并行调用，不能与阶段时间相加。Token 以服务商回传为准，未回传不代表免费，此处不是费用账单。</p>
    </div>
  </details>
</template>

<script setup lang="ts">
import type { PlanningRun } from '@/types'
import { computed } from 'vue'
import { readPlanTiming } from '@/utils/planTiming'
import { durationText, tokensText, phaseRows } from '@/utils/runSummary'
const props = defineProps<{ run: PlanningRun; expanded?: boolean }>()
const timing = computed(() => readPlanTiming(props.run.id))
</script>

<style scoped>
.run-summary{margin:12px 0;border:1px solid var(--color-border);border-radius:12px;background:var(--color-surface);color:var(--color-text);text-align:left;font-size:12px}
summary{display:flex;align-items:center;gap:12px;padding:13px 16px;cursor:pointer;min-height:44px;list-style:none}
summary::-webkit-details-marker{display:none}summary::before{content:'›';font-size:18px;color:var(--color-muted)}details[open]>summary::before{transform:rotate(90deg)}
summary:focus-visible{outline:2px solid var(--travel-accent);outline-offset:3px;border-radius:10px}.run-summary-time{margin-left:auto;color:var(--color-muted);font-variant-numeric:tabular-nums}
.run-summary-body{padding:0 16px 14px}dl{display:grid;grid-template-columns:1fr 1fr;gap:16px 24px;margin:5px 0 16px}dl>div{min-width:0}dt{color:var(--color-muted);margin-bottom:4px}dd{margin:0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}p{color:var(--color-muted);font-size:11px;line-height:1.7;margin:6px 0 0}
@media(max-width:480px){dl{grid-template-columns:1fr;gap:12px}.run-summary{width:100%}}
</style>
