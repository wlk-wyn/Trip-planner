import { ref, watch, type Ref } from 'vue'
import message from 'ant-design-vue/es/message'
import type { TripPlan } from '@/types'
import { VISIT_MIME } from '@/components/DayArrange.vue'

interface DraftContext {
  tripPlan: Ref<TripPlan | null>
  originalPlan: Ref<TripPlan | null>
  editMode: Ref<boolean>
  diyMode: Ref<boolean>
  saving: Ref<boolean>
  refreshMaps: () => Promise<void>
}

export function useTripDraft({ tripPlan, originalPlan, editMode, diyMode, saving, refreshMaps }: DraftContext) {
  const draftUndo = ref<string[]>([])
  let lastDraft: string | null = null
  const autoOptimize = ref(readAutoOptimize())
  function readAutoOptimize() { try { return localStorage.getItem('autoOptimizeAfterEdit') !== 'off' } catch { return true } }
  watch(autoOptimize, value => { try { localStorage.setItem('autoOptimizeAfterEdit', value ? 'on' : 'off') } catch { /* preference only */ } })
  /** Snapshot after each structural draft change; undo restores the previous snapshot. */
  function recordDraft() {
    if (!tripPlan.value) return
    const previous = lastDraft ?? (originalPlan.value ? JSON.stringify(originalPlan.value) : null)
    if (previous) draftUndo.value = [...draftUndo.value.slice(-49), previous]
    lastDraft = JSON.stringify(tripPlan.value)
  }
  function resetDraftHistory() { draftUndo.value = []; lastDraft = null }
  function undoDraft() {
    if (saving.value) return
    const previous = draftUndo.value.at(-1)
    if (!previous) return
    draftUndo.value = draftUndo.value.slice(0, -1)
    tripPlan.value = JSON.parse(previous)
    lastDraft = previous
    void refreshMaps()
  }
  function onUndoKey(event: KeyboardEvent) {
    if (!(editMode.value || diyMode.value) || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'z' || event.shiftKey) return
    const target = event.target as HTMLElement | null
    if (target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))) return
    event.preventDefault()
    undoDraft()
  }
  const reorderVisit = (dayIdx: number, from: number, to: number) => {
    const list = tripPlan.value?.days[dayIdx]?.attractions
    if (!list || to < 0 || to >= list.length) return
    const [moved] = list.splice(from, 1)
    list.splice(to, 0, moved)
    draftChanged(dayIdx)
  }
  const moveVisit = (dayIdx: number, itemIdx: number, targetDay: number) => {
    if (!tripPlan.value || dayIdx === targetDay) return
    const source = tripPlan.value.days[dayIdx], target = tripPlan.value.days[targetDay]
    const place = source?.attractions[itemIdx]
    if (!place || !target) return
    if ((tripPlan.value.ticket_bookings || []).some(b => b.status === 'recorded' && b.day_date === source.date && b.item_id === place.item_id)) { message.warning('该景点已录入预订，请先处理预订记录再跨日移动'); return }
    if (place.locked || place.fixed_start_time || place.entry_window) { message.warning('锁定或有固定预约的景点不能移动'); return }
    if (source.attractions.length < 2) { message.warning('每天至少保留一个景点'); return }
    source.attractions.splice(itemIdx, 1)
    target.attractions.push(place)
    draftChanged(targetDay, false); draftChanged(dayIdx)
    message.success(`已把${place.name}移到第 ${targetDay + 1} 天，保存后生效`)
  }
  const toggleVisitLock = (dayIdx: number, itemIdx: number) => {
    const place = tripPlan.value?.days[dayIdx]?.attractions[itemIdx]
    if (!place) return
    place.locked = !place.locked
    recordDraft()
  }
  const dropDay = ref(-1)
  const onTabDragOver = (event: DragEvent, index: number) => {
    if (!(editMode.value || diyMode.value) || !event.dataTransfer?.types.includes(VISIT_MIME)) return
    event.preventDefault()
    dropDay.value = index
  }
  const onTabDrop = (event: DragEvent, index: number) => {
    dropDay.value = -1
    const raw = event.dataTransfer?.getData(VISIT_MIME)
    if (!raw) return
    event.preventDefault()
    const { day, index: itemIdx } = JSON.parse(raw) as { day: number; index: number }
    moveVisit(day, itemIdx, index)
  }
  const draftChanged = (dayIdx: number, record = true) => {
    if (record) recordDraft()
    const day = tripPlan.value!.days[dayIdx]
    day.schedule = null
    day.visit_order = []
    day.planned_start_times = {}
    day.route_notes = ''
    void refreshMaps()
  }

  return {
    draftUndo, autoOptimize, resetDraftHistory, undoDraft, onUndoKey, reorderVisit, moveVisit,
    toggleVisitLock, dropDay, onTabDragOver, onTabDrop, draftChanged
  }
}
