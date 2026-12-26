import { ref, type Ref } from 'vue'
import dayjs from 'dayjs'
import message from 'ant-design-vue/es/message'
import type { TripFormData, TripIntakeData } from '@/types'
import { interpretTripIdea } from '@/services/api'
import { applyIntakeCosts, intakeCostConditions } from '@/utils/intakeCosts'
import { newTripDateError } from '@/utils/tripDates'
import type { useTripForm } from './useTripForm'
import type { usePlanningRun } from './usePlanningRun'

interface ReferenceControls {
  referenceBusy: Readonly<Ref<boolean>>
  referenceOpen: Ref<boolean>
  hasRecognizedCrop: () => boolean
}

export function useTripIntake(
  form: ReturnType<typeof useTripForm>,
  planning: ReturnType<typeof usePlanningRun>,
  { referenceBusy, referenceOpen, hasRecognizedCrop }: ReferenceControls
) {
  const {
    formData, tripIdea, intakeHistory, intakeNeedsBudget, budgetPending, pasteText,
    referenceSources, referenceCandidates, prepareReferences
  } = form
  const { loading, planningStage, resumePendingIfAny, runPlanning } = planning

  const intakeLoading = ref(false)
  const intakeResult = ref<TripIntakeData | null>(null)
  const handleIdeaKeydown = (event: KeyboardEvent) => {
    if (event.isComposing || window.matchMedia('(pointer: coarse)').matches) return
    event.preventDefault()
    void submitIdea()
  }

  const startPlanning = async () => {
    if (intakeLoading.value || loading.value || referenceBusy.value) return
    if (await resumePendingIfAny()) return
    if (tripIdea.value.trim()) { await submitIdea(); return }
    if (formData.city.trim() && formData.start_date && formData.end_date) { await handleSubmit(); return }
    tripIdea.value = '帮我安排这次旅行。'
    await submitIdea()
  }

  const submitIdea = async (suggested?: string) => {
    const clickedAt = Date.now()
    const content = (suggested || tripIdea.value).trim()
    if (!content || intakeLoading.value || loading.value || referenceBusy.value) return
    if (await resumePendingIfAny()) return
    intakeHistory.value.push({ role: 'user', content })
    intakeHistory.value = intakeHistory.value.slice(-12)
    tripIdea.value = ''
    intakeLoading.value = true
    try {
      const supplied = [formData.city && `目的地：${formData.city}`, formData.start_date && `出发日期：${formData.start_date.format('YYYY-MM-DD')}`, formData.end_date && `返程日期：${formData.end_date.format('YYYY-MM-DD')}`, formData.preferences.length && `偏好：${formData.preferences.join('、')}`, `交通：${formData.transportation}`, `住宿：${formData.accommodation}`, ...intakeCostConditions(formData)].filter(Boolean).join('；')
      const history = intakeHistory.value.map(turn => ({ ...turn }))
      if (supplied && history.length) history[history.length - 1].content += `\n已填写条件（本条新描述中的更改优先）：${supplied}`
      const response = await interpretTripIdea(history)
      if (!response.success || !response.data) throw new Error(response.message || '暂时无法理解需求')
      const result = response.data
      intakeResult.value = result
      intakeHistory.value.push({ role: 'assistant', content: result.reply })
      intakeHistory.value = intakeHistory.value.slice(-12)
      formData.city = result.city || ''
      formData.start_date = result.start_date ? dayjs(result.start_date) : null
      formData.end_date = result.end_date ? dayjs(result.end_date) : null
      if (result.travel_days) formData.travel_days = result.travel_days
      formData.transportation = result.transportation || '公共交通'
      formData.accommodation = result.accommodation || '经济型酒店'
      formData.preferences = result.preferences
      formData.free_text_input = result.free_text_input
      applyIntakeCosts(formData, result)
      if (result.budget_clarification !== undefined) intakeNeedsBudget.value = result.budget_clarification
      if (!result.ready) return

      intakeLoading.value = false
      await handleSubmit(clickedAt)
    } catch (error: any) {
      intakeHistory.value.pop()
      tripIdea.value = content
      message.error(error.message || '暂时无法理解需求，请重试或详细设置')
    } finally {
      intakeLoading.value = false
    }
  }

  const handleSubmit = async (clickedAt = Date.now()) => {
    if (loading.value || referenceBusy.value) return
    if (await resumePendingIfAny()) return
    if (budgetPending.value) {
      message.info('请补充预算信息，或选择“先规划，预算稍后再定”。也可以在详细设置中填写人数、房间数和目的地内全体预算。')
      document.getElementById('trip-idea')?.focus()
      return
    }
    if (!formData.city.trim()) {
      message.error('请告诉我目的地城市')
      return
    }
    if (!formData.start_date || !formData.end_date) {
      message.error('请选择日期')
      return
    }
    const dateError = newTripDateError(formData.start_date.format('YYYY-MM-DD'), formData.end_date.format('YYYY-MM-DD'), formData.travel_days)
    if (dateError) { message.error(dateError); return }

    planningStage.value = '正在提取攻略地点'
    if (pasteText.value.trim() || referenceSources.value.length) referenceOpen.value = true
    if (!await prepareReferences()) { referenceOpen.value = true; return }
    if (referenceCandidates.value.some(c => c.priority === 'required' && c.status !== 'matched')) {
      referenceOpen.value = true
      message.warning('请先确认必去地点的地图匹配，或改为可选')
      return
    }
    // 自动判断参考来源类型
    if (formData.reference_content && formData.reference_content.trim()) {
      formData.reference_type = hasRecognizedCrop() ? 'screenshot' : 'url'
    }

    const requestData: TripFormData = {
      city: formData.city,
      start_date: formData.start_date.format('YYYY-MM-DD'),
      end_date: formData.end_date.format('YYYY-MM-DD'),
      travel_days: formData.travel_days,
      daily_start_time: formData.daily_start_time,
      daily_end_time: formData.daily_end_time,
      buffer_minutes: formData.buffer_minutes,
      party_size: formData.party_size,
      room_count: formData.room_count,
      destination_budget: formData.destination_budget,
      budget_mode: formData.budget_mode,
      transportation: formData.transportation,
      accommodation: formData.accommodation,
      preferences: formData.preferences,
      free_text_input: formData.free_text_input,
      reference_type: formData.reference_type,
      reference_content: formData.reference_content,
      reference_mode: formData.reference_mode,
      reference_sources: referenceSources.value,
      reference_candidates: referenceCandidates.value
    }

    await runPlanning(requestData, clickedAt)
  }

  return {
    intakeLoading, intakeResult, handleIdeaKeydown, startPlanning, submitIdea, handleSubmit
  }
}
