<template>
  <section class="schedule" :class="day.schedule?.status" aria-label="当天时间线">
    <div class="schedule-heading"><span>{{ day.schedule?.window_start || day.start_time || '09:00' }} — {{ day.schedule?.window_end || day.end_time || '20:00' }}</span>
      <template v-if="!editing">
        <span>{{ day.attractions.length }} 个景点 · {{ visibleMeals(day).length }} 餐</span>
        <span v-if="minutes != null && minutes > 0">预计交通 {{ minutes }} 分钟</span>
      </template>
    </div>
    <div v-if="editing" class="time-controls">
      <label>出发时间<input type="time" :value="day.start_time || '09:00'" @input="day.start_time = ($event.target as HTMLInputElement).value" /></label>
      <label>结束时间<input type="time" :value="day.end_time || '20:00'" @input="day.end_time = ($event.target as HTMLInputElement).value" /></label>
      <label>每段缓冲（分钟）<a-input-number :value="day.buffer_minutes ?? undefined" :min="0" :max="60" @update:value="value => day.buffer_minutes = value == null ? null : Number(value)" /></label>
      <p>保存时重新校验；下方为上次保存的时间表。</p>
    </div>
    <p v-if="availabilityIssue" class="time-explanation">{{ availabilityIssue }}</p>
    <template v-if="day.schedule">
      <details v-if="day.schedule.conflicts.length" class="conflict-details"><summary>{{ day.schedule.conflicts.length }} 项时间冲突 · 查看原因</summary><ul class="conflicts"><li v-for="text in day.schedule.conflicts" :key="text">{{ text }}</li></ul></details>
      <p v-if="missingSegments.length" class="time-explanation">{{ missingSegments.length }} 段交通耗时未获取，相关到达时间暂时无法计算。 <button type="button" class="schedule-action" :disabled="actionsDisabled" @click="emit('recheck')">重查当天交通</button></p>
      <button v-if="availabilityIssue || day.schedule.conflicts.length" type="button" class="schedule-action" :disabled="actionsDisabled" @click="emit('fix')">查看调整方案 →</button>
      <ol class="timeline"><li v-for="({ item, segment, photo, admission }, i) in stops" :key="item.id" :data-stop-kind="item.kind">
        <p v-if="(waitingBefore(day, i) ?? 0) >= 15" class="stop-wait">下一项安排前预留 {{ waitingBefore(day, i) }} 分钟</p>
        <div class="timeline-stop" :data-stop-id="item.id" :class="{ 'is-selected': selectedId === item.id }">
          <div class="stop-time" :class="{ 'time-unknown': !item.start_time }"><strong>{{ item.start_time || '时间待核实' }}</strong></div>
          <span class="stop-dot" :class="item.kind" aria-hidden="true"></span>
          <div class="stop-content">
            <div class="stop-text">
            <div class="stop-title">
              <h4><button type="button" :aria-pressed="selectedId === item.id" :aria-label="`在地图查看${item.name}`" @click="emit('select', item.id)">{{ item.name }}<span aria-hidden="true"> ↗</span></button></h4>
              <button v-if="ticketEnabled && !editing && item.kind === 'attraction'" type="button" class="stop-ticket" @click="emit('tickets', item.id)">门票与预约<template v-if="quotes?.[item.id]"> · {{ quotes[item.id] }}</template></button>
            </div>
            <p class="stop-meta">
              {{ item.kind === 'hotel' && item.duration_minutes === 0 ? (i === 0 ? '从住宿出发' : '返回住宿') : kindLabel(item.kind) }}<template v-if="item.duration_minutes > 0"> {{ item.duration_minutes }} 分钟<template v-if="item.end_time"> · 至 {{ item.end_time }}</template></template><template v-if="item.fixed"> · {{ entryLabel(item.id) }}</template>
            </p>
              <p v-if="ticketEnabled && !editing && admission" class="stop-meta admission-summary">
                <span>门票 {{ admission.ticket }}</span><span>预约 {{ admission.reservation }}</span>
              </p>
              <p v-if="visitGateLabel(day, item.id)" class="gate-reference">{{ visitGateLabel(day, item.id) }} · 门址参考</p>
            </div>
            <PlaceThumbnail v-if="photo" :key="JSON.stringify(photo)" :image="photo.image" :load="() => loadPhoto(photo.name)" />
          </div>
        </div>
        <details v-if="segment" class="transfer transfer-detail">
            <summary>
              <span class="transfer-label">{{ routeMode(segment) }}{{ segment.status === 'verified' && segment.duration_minutes != null ? ` ${segment.duration_minutes} 分钟` : ' · 耗时待确认' }}</span>
              <span class="transfer-chevron" aria-hidden="true">›</span>
            </summary>
            <div class="transfer-body">
              <p class="transfer-endpoints">{{ segment.from_name }} → {{ segment.to_name }}</p>
              <p v-if="routeGateLabel(segment)" class="gate-reference">{{ routeGateLabel(segment) }}</p>
              <a v-if="officialGateUrl(segment)" :href="officialGateUrl(segment)!" target="_blank" rel="noopener noreferrer">官方参观方向 ↗</a>
              <p>{{ routeTitle(segment) }}<span v-if="segment.distance_meters != null"> · {{ distanceText(segment.distance_meters) }}</span><span v-if="segment.fare != null"> · ¥{{ segment.fare }}</span></p>
              <ol v-if="segment.legs?.length"><li v-for="(leg, legIndex) in segment.legs" :key="legIndex">{{ legText(leg) }}</li></ol>
              <p v-if="segment.taxi_cost != null">打车约 ¥{{ segment.taxi_cost }}（高德参考价，以实际计价为准）</p>
              <p v-if="segment.note">{{ segment.note }}</p>
            </div>
        </details>
      </li></ol>
      <p v-if="!day.schedule.items.length" class="schedule-empty">当天暂无地点安排，可通过旅行助手补充。</p>
      <details class="schedule-basis"><summary>时间依据与注意事项</summary><p v-if="day.schedule.solver_note">{{ day.schedule.solver_note }}</p><p>已知耗时下限 {{ day.schedule.minimum_minutes }} 分钟 / 可用 {{ day.schedule.available_minutes }} 分钟</p><p v-for="text in day.schedule.warnings" :key="text">{{ text }}</p><p v-for="(segment, i) in day.schedule.segments.filter(s => s.checked_at)" :key="i">{{ segment.from_name }} → {{ segment.to_name }} · 查询于 {{ new Date(segment.checked_at!).toLocaleString() }}</p></details>
    </template>
    <p v-else class="schedule-empty">以下为建议顺序，时间表待校验。 <button type="button" class="schedule-action" :disabled="actionsDisabled" @click="emit('recheck')">校验当天时间</button></p>
  </section>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { travelMinutes } from '@/utils/stopContext'
import { visibleMeals } from '@/utils/dayPresentation'
import type { DayPlan, DaySchedule, RouteSegment } from '@/types'
import type { AdmissionStatus } from '@/types/admission'
import { admissionLabels } from '@/utils/admissionStatus'
import PlaceThumbnail from '@/components/PlaceThumbnail.vue'
import { distanceText, legText, routeTitle, modeLabel } from '@/utils/route'
import { waitingBefore } from '@/utils/scheduleWait'
import { visitGateLabel, routeGateLabel, officialGateUrl } from '@/utils/routingPoints'
const props = defineProps<{ day: DayPlan; quotes?: Record<string, string>; editing: boolean; selectedId?: string; availabilityIssue?: string; ticketEnabled?: boolean; actionsDisabled?: boolean; loadPhoto: (name: string) => Promise<string | null>; admissions?: Record<string, AdmissionStatus> }>()
const emit = defineEmits<{ select: [id: string]; tickets: [id: string]; fix: []; recheck: [] }>()
const minutes = computed(() => travelMinutes(props.day.schedule))
const stops = computed(() => {
  const schedule = props.day.schedule
  return schedule?.items.map((item, index) => ({
    item, segment: schedule.segments[index], photo: stopPhoto(item),
    admission: item.kind === 'attraction' ? admissionLabels(props.admissions?.[item.id], props.day.date) : null,
  })) || []
})
function stopPhoto(item: DaySchedule['items'][number]) {
  if (item.kind === 'attraction') {
    const place = props.day.attractions.find((place, index) => place.item_id === item.id || item.id === `attraction-${index}`)
      || props.day.attractions.find(place => place.name === item.name)
    return place?.name ? { name: place.name, image: place.image_url } : null
  }
  if (item.kind === 'meal') {
    const meal = props.day.meals.find((meal, index) => meal.item_id === item.id || item.id === `meal-${index}` || meal.type === item.id)
      || props.day.meals.find(meal => (meal.restaurant || meal.name) === item.name)
    const name = meal?.restaurant || meal?.name
    return name ? { name, image: meal?.image_url } : null
  }
  return null
}
const missingSegments = computed(() => props.day.schedule?.segments.filter(segment => segment.status !== 'verified' || segment.duration_minutes == null) || [])
function routeMode(segment: RouteSegment) {
  if (segment.mode !== 'transit') return modeLabel(segment.mode)
  const rides = segment.legs?.filter(leg => leg.kind !== 'walk') || []
  if (rides.length && rides.every(leg => leg.kind === 'bus')) return '公交'
  if (rides.length && rides.every(leg => leg.kind === 'subway')) return '地铁'
  return modeLabel(segment.mode)
}
const kindLabel = (kind: string) => ({ attraction: '游览', meal: '用餐', hotel: '住宿' }[kind] || '安排')
const entryLabel = (id: string) => {
  const place = props.day.attractions.find(place => place.item_id === id)
  return place?.entry_window ? `入场 ${place.entry_window.start}—${place.entry_window.end}` : `固定 ${place?.fixed_start_time || ''}`
}
</script>
<style scoped>
.schedule { margin: 14px 0; color: var(--color-text); font-size: 13px; }
.schedule-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 16px; color: var(--color-muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.schedule-action { padding: 3px 0; border: 0; background: transparent; color: var(--travel-accent); font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.schedule-action:disabled { color: var(--color-muted); cursor: not-allowed; }
.time-controls { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 16px; }
.time-controls label { display: flex; flex-direction: column; gap: 5px; }
.time-controls input { max-width: 140px; }
.time-controls p { width: 100%; margin: 0; color: var(--color-muted); }
.timeline { margin: 10px 0; padding: 0; list-style: none; }
.timeline > li { position: relative; }
.timeline > li:not(:last-child)::before { content: ''; position: absolute; left: 72px; top: 16px; bottom: -16px; width: 1px; background: var(--color-border); }
.schedule-heading span:first-child { color: var(--color-text); font-weight: 600; }
.timeline-stop { scroll-margin-block: 145px 85px; display: grid; grid-template-columns: 57px 12px minmax(0, 1fr); gap: 10px; padding: 6px 0 7px; }
.stop-time strong { font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; }
.time-unknown strong { color: var(--color-muted); font-size: 11px; font-weight: 400; }
.stop-dot { width: 9px; height: 9px; margin: 6px auto 0; background: var(--color-text); border: 2px solid var(--color-surface); box-shadow: 0 0 0 1px var(--color-border); border-radius: 50%; z-index: 1; }
.stop-dot.meal, .stop-dot.hotel { background: var(--color-surface); }
.stop-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; }
.stop-content { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; min-width: 0; overflow-wrap: anywhere; }
.stop-text { min-width: 0; }
.stop-content h4 { min-width: 0; margin: 0; font-size: 15px; font-weight: 600; }
.stop-content h4 button { padding: 0; border: 0; background: none; color: inherit; cursor: pointer; font: inherit; text-align: left; }
.stop-content h4 button span { color: var(--color-muted); font-size: 11px; }
.timeline-stop.is-selected .stop-content { background: var(--agent-tint); outline: 4px solid var(--agent-tint); border-radius: 6px; }
.stop-meta, .gate-reference { margin: 2px 0 0; font-size: 11px; line-height: 1.6; color: var(--color-muted); }
.admission-summary { display: flex; flex-wrap: wrap; gap: 2px 10px; }
.stop-dot.meal { background: #a1602a; }
:global(html[data-theme=dark]) .stop-dot.meal { background: #e4a361; }
.stop-ticket { padding: 2px 0; border: 0; background: none; color: var(--travel-accent); font: inherit; font-size: 11px; cursor: pointer; }
.transfer { margin: 0 0 5px 89px; color: var(--color-muted); font-size: 12px; }
.transfer > summary { display: flex; align-items: center; gap: 7px; min-height: 28px; cursor: pointer; list-style: none; }
.transfer > summary::-webkit-details-marker { display: none; }
.transfer-label { color: var(--color-text); }
.transfer-chevron { display: inline-block; font-size: 16px; line-height: 1; }
.transfer[open] .transfer-chevron { transform: rotate(90deg); }
.transfer-body { padding: 8px 10px; border: 1px solid var(--color-border); border-radius: 8px; background: var(--color-surface); overflow-wrap: anywhere; }
.transfer-body p { margin: 0 0 3px; }
.transfer-body ol { margin: 4px 0; padding-inline-start: 18px; line-height: 1.7; }
.transfer-endpoints { color: var(--color-text); font-weight: 600; }
.stop-wait { margin: 0 0 3px 89px; color: var(--color-muted); font-size: 11px; }
.schedule-basis { border-top: 1px solid var(--color-border); padding-top: 9px; color: var(--color-muted); font-size: 11px; overflow-wrap: anywhere; }
.schedule-basis summary, .conflict-details summary { cursor: pointer; }
.schedule-empty, .time-explanation { color: var(--color-muted); font-size: 12px; line-height: 1.7; }
.conflict-details { margin: 8px 0; color: var(--color-warning); font-size: 12px; }
.conflicts { padding-inline-start: 20px; }
@media (max-width:640px) {
  .transfer > summary, .schedule-basis summary, .conflict-details summary { min-height: 44px; }
  .stop-ticket, .stop-content h4 button { min-height: 44px; }
  .stop-meta, .stop-ticket { font-size: 12px; }
  .stop-time { margin-top: 11px; }
  .stop-dot { margin-top: 17px; }
}
</style>
