import { computed, reactive, ref, watch } from 'vue'
import dayjs, { type Dayjs } from 'dayjs'
import message from 'ant-design-vue/es/message'
import type { ChatTurn, ReferenceCandidate, ReferenceSource, TripFormData } from '@/types'
import type { TripFormDraft } from '@/utils/tripDraft'
import { needsBudgetClarification } from '@/utils/intakeCosts'
import { validTripDate } from '@/utils/tripDates'
import { analyzeReferences } from '@/services/trips'

export function useTripForm() {
  const tripIdea = ref('')
  const intakeHistory = ref<ChatTurn[]>([])
  const draftKey = 'tripFormDraft'
  const readDraft = (): Partial<TripFormData> & { idea_text?: string; intake_needs_budget?: boolean; intake_history?: ChatTurn[] } => {
    try {
      const parsed = JSON.parse(sessionStorage.getItem(draftKey) || '{}')
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
    } catch {
      return {}
    }
  }
  const draft = readDraft()
  tripIdea.value = typeof draft.idea_text === 'string' ? draft.idea_text.slice(0, 1500) : ''
  const intakeNeedsBudget = ref(draft.intake_needs_budget === true)
  intakeHistory.value = Array.isArray(draft.intake_history) ? draft.intake_history
    .filter(turn => turn && ['user', 'assistant'].includes(turn.role) && typeof turn.content === 'string')
    .slice(-12).map(turn => ({ role: turn.role, content: turn.content.slice(0, 1500) })) : []
  const draftDate = (value: unknown): Dayjs | null =>
    validTripDate(value) ? dayjs(value) : null

  const formData = reactive<TripFormDraft>({
    city: draft.city || '',
    start_date: draftDate(draft.start_date),
    end_date: draftDate(draft.end_date),
    travel_days: draft.travel_days || 1,
    daily_start_time: draft.daily_start_time || '09:00',
    daily_end_time: draft.daily_end_time || '20:00',
    buffer_minutes: draft.buffer_minutes ?? 15,
    party_size: draft.party_size ?? null,
    room_count: draft.room_count ?? null,
    destination_budget: draft.destination_budget ?? null,
    budget_mode: draft.budget_mode === 'deferred' ? 'deferred' : 'active',
    transportation: draft.transportation || '公共交通',
    accommodation: draft.accommodation || '经济型酒店',
    preferences: Array.isArray(draft.preferences) ? draft.preferences : [],
    free_text_input: draft.free_text_input || '',
    reference_type: draft.reference_type || 'none',
    reference_content: draft.reference_content || '',
    reference_mode: draft.reference_mode || 'flexible',
    reference_sources: draft.reference_sources || [],
    reference_candidates: draft.reference_candidates || []
  })
  const budgetPending = computed(() => needsBudgetClarification(formData, formData.travel_days, intakeNeedsBudget.value))

  const pasteText = ref('')
  const referenceSources = ref<ReferenceSource[]>(draft.reference_sources?.length ? draft.reference_sources : draft.reference_content?.trim() ? [{ id: crypto.randomUUID(), type: 'text', title: '之前的攻略', url: '', text: draft.reference_content }] : [])
  const referenceCandidates = ref<ReferenceCandidate[]>(draft.reference_candidates || [])
  const refsAnalyzing = ref(false)
  const refsError = ref('')
  let analyzedKey = ''
  const refsKey = () => JSON.stringify([formData.city, referenceSources.value])
  analyzedKey = draft.reference_candidates?.length ? refsKey() : ''
  let firstSourceWatch = true
  const rememberedCandidates = ref<ReferenceCandidate[]>(draft.reference_candidates || [])
  function addSource(text: string, title: string, type: ReferenceSource['type'], url = '') {
    const existing = referenceSources.value.find(source => type !== 'text' && source.type === type && (url ? source.url === url : source.title === title))
    if (existing) { existing.text = text.trim().slice(0, 15000); return }
    if (referenceSources.value.length >= 12) { message.warning('最多添加 12 篇攻略'); return }
    referenceSources.value.push({ id: crypto.randomUUID(), type, title, url, text: text.trim().slice(0, 15000) })
  }
  function addPastedSource() {
    if (!pasteText.value.trim()) return
    if (referenceSources.value.length >= 12) { message.warning('最多添加 12 篇攻略'); return }
    addSource(pasteText.value, `攻略 ${referenceSources.value.length + 1}`, 'text')
    pasteText.value = ''
    formData.reference_mode = formData.reference_mode === 'flexible' ? 'hybrid' : formData.reference_mode
  }
  watch(referenceSources, () => {
    if (!firstSourceWatch) { analyzedKey = ''; referenceCandidates.value = [] }
    firstSourceWatch = false
    refsError.value = ''
    formData.reference_sources = referenceSources.value
    formData.reference_content = referenceSources.value.map(s => `【${s.title}】\n${s.text}`).join('\n\n')
  }, { deep: true, immediate: true })
  watch(referenceCandidates, value => { formData.reference_candidates = value; if (value.length) rememberedCandidates.value = JSON.parse(JSON.stringify(value)) }, { deep: true })
  watch(() => formData.city, () => { analyzedKey = ''; referenceCandidates.value = [] })
  async function prepareReferences(): Promise<boolean> {
    if (pasteText.value.trim()) { addPastedSource(); await Promise.resolve(); if (pasteText.value.trim()) return false }
    if (!referenceSources.value.length) return true
    if (!formData.city.trim()) { refsError.value = '请先确认目的地城市'; return false }
    if (analyzedKey === refsKey()) return true
    refsAnalyzing.value = true; refsError.value = ''
    const key = refsKey()
    try {
      const data = await analyzeReferences(formData.city, referenceSources.value)
      if (key !== refsKey()) { refsError.value = '攻略或城市已变化，请重新提取'; return false }
      referenceCandidates.value = data.candidates.map(candidate => {
        const previous = rememberedCandidates.value.find(c => c.id === candidate.id)
        if (!previous) return candidate
        const place = candidate.options.find(p => p.poi_id && p.poi_id === previous.place?.poi_id)
        return { ...candidate, priority: previous.priority, ...(place ? { place, status: 'matched' as const } : {}) }
      })
      analyzedKey = key
      if (!data.candidates.length) message.info('没有提取到具体地点，原文仍会作为偏好参考')
      return true
    } catch(e: any) { refsError.value = e.message; return false }
    finally { refsAnalyzing.value = false }
  }
  watch([formData, intakeNeedsBudget, intakeHistory, tripIdea], () => {
    try {
      sessionStorage.setItem(draftKey, JSON.stringify({
        ...formData,
        idea_text: tripIdea.value,
        intake_needs_budget: intakeNeedsBudget.value,
        intake_history: intakeHistory.value,
        start_date: formData.start_date?.format('YYYY-MM-DD') || '',
        end_date: formData.end_date?.format('YYYY-MM-DD') || ''
      }))
    } catch { /* 浏览器禁用存储时仍可正常填写 */ }
  }, { deep: true, immediate: true })

  // 监听日期变化,自动计算旅行天数
  watch([() => formData.start_date, () => formData.end_date], ([start, end]) => {
    if (start && end) {
      const days = end.diff(start, 'day') + 1
      if (days > 0 && days <= 30) {
        formData.travel_days = days
      } else if (days > 30) {
        message.warning('旅行天数不能超过30天')
        formData.end_date = null
      } else {
        message.warning('结束日期不能早于开始日期')
        formData.end_date = null
      }
    }
  })

  return {
    formData, tripIdea, intakeHistory, intakeNeedsBudget, budgetPending, pasteText, referenceSources,
    referenceCandidates, refsAnalyzing, refsError, addSource, addPastedSource, prepareReferences
  }
}
