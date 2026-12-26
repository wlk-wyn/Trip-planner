import { computed, nextTick, ref, type Ref } from 'vue'
import message from 'ant-design-vue/es/message'
import type AgentPanel from '@/components/AgentPanel.vue'
import { chatSnapshot } from '@/utils/chatSnapshot'
import { recordLatency } from '@/utils/latency'
import { resolveStop } from '@/utils/stopContext'
import type { DaySchedule, ChatTurn, PlanningRun, SavedTrip, TripPlan } from '@/types'
import { applyChatProposal, listRuns, readRun, readTrip } from '@/services/trips'
import { proposalImpact } from '@/utils/proposalImpact'
import { useTripRuns } from './useTripRuns'

interface TripWorkspace {
  savedId: Ref<string>
  savedVersion: Ref<number>
  tripPlan: Ref<TripPlan | null>
  activeDays: Ref<number[]>
  focusedPlace: Ref<DaySchedule['items'][number] | undefined>
  saving: Ref<boolean>
  editMode: Ref<boolean>
  diyMode: Ref<boolean>
  lastSummary: Ref<string[]>
  applySaved: (trip: SavedTrip) => void
  ensureSaved: () => Promise<void>
  loadVersions: () => Promise<void>
  refreshMaps: () => Promise<void>
}

export function useTripAssistant(workspace: TripWorkspace) {
  const {
    savedId, savedVersion, tripPlan, activeDays, focusedPlace, saving, editMode, diyMode, lastSummary,
    applySaved, ensureSaved, loadVersions, refreshMaps
  } = workspace
  const {
    activeRun, runBusy, runElapsed, runConnectionIssue, beginRun, awaitRun, cancelCurrentRun,
    pendingRunKey, proposalKey, isDisposed
  } = useTripRuns(savedId, savedVersion)

  type AgentMessage = ChatTurn & { actions?: string[]; changed?: boolean }
  const chatMessages = ref<AgentMessage[]>([])
  const chatInput = ref('')
  const chatLoading = ref(false)
  const busy = computed(() => saving.value || chatLoading.value || runBusy.value)
  const agentOpen = ref(false)
  const agentLauncher = ref<HTMLButtonElement | null>(null)
  const agentPanel = ref<InstanceType<typeof AgentPanel> | null>(null)
  async function openAgent() {
    agentOpen.value = true
    await nextTick()
    const input = document.getElementById('agent-input') as HTMLTextAreaElement | null
    if (input && !input.disabled && window.matchMedia('(pointer: fine)').matches) input.focus({ preventScroll: true })
    else document.getElementById('agent-close')?.focus({ preventScroll: true })
  }
  function closeAgent() {
    if (!agentOpen.value) return
    agentOpen.value = false
    agentLauncher.value?.focus({ preventScroll: true })
  }
  const proposal = ref<PlanningRun['result']>(null)
  const impact = computed(() => proposal.value && tripPlan.value ? proposalImpact(tripPlan.value, proposal.value.plan) : [])
  function showProposal(result: NonNullable<PlanningRun['result']>) {
    if (!result.proposal || result.proposal.applied || result.version !== savedVersion.value) return
    proposal.value = result
    localStorage.setItem(proposalKey(), result.proposal.run_id)
    agentOpen.value = true
    void agentPanel.value?.scrollToEnd()
  }
  function dismissProposal() {
    proposal.value = null
    localStorage.removeItem(proposalKey())
  }
  async function acceptProposal() {
    const id = proposal.value?.proposal?.run_id
    if (!id || busy.value || editMode.value || diyMode.value) return
    saving.value = true
    try {
      const saved = await applyChatProposal(savedId.value, id)
      dismissProposal()
      applySaved(saved)
      lastSummary.value = saved.change_summary || []
      message.success('已采用方案，可在版本记录中撤销')
      await loadVersions()
      await refreshMaps()
    } catch (e: any) {
      if (e.status === 409) {
        dismissProposal()
        applySaved(await readTrip(savedId.value))
      }
      message.error(e.message)
    } finally { saving.value = false }
  }
  async function optimizeCurrentDay() {
    if (saving.value || chatLoading.value || editMode.value || diyMode.value || !tripPlan.value) return
    const day = tripPlan.value.days[Number(activeDays.value[0] || 0)]
    if (!day) return
    saving.value = true
    try {
      await ensureSaved()
      await optimizeDates([day.date])
    } catch(e: any) { if (!isDisposed()) message.error(e.message) }
    finally { saving.value = false }
  }
  /** Optimize one or more days in a single run; the result is one undoable version. */
  async function optimizeDates(dates: string[]) {
    const result = await beginRun('optimize', dates.length === 1 ? dates[0] : dates)
    if (isDisposed()) return
    applySaved(await readTrip(savedId.value))
    lastSummary.value = [result.optimization?.note || '路线已检查', ...(result.change_summary || [])]
    await loadVersions(); await refreshMaps()
    if (result.optimization?.status === 'feasible_under_assumptions') message.success(dates.length > 1 ? '变动日期的路线已优化，可撤销' : '当天路线已优化，可撤销')
    else message.info(result.optimization?.note || '保留原安排')
  }
  async function reconnectRun() {
    if (!savedId.value) return
    try {
      const pending = localStorage.getItem(pendingRunKey())
      const runs = await listRuns(savedId.value)
      const previous = localStorage.getItem(proposalKey())
      if (previous) {
        const candidate = runs.find(item => item.id === previous) || await readRun(savedId.value, previous)
        if (candidate.result?.proposal && !candidate.result.proposal.applied && candidate.result.version === savedVersion.value) showProposal(candidate.result)
        else dismissProposal()
      }
      const run = runs.find(item => item.id === pending) || runs.find(item => ['queued', 'running'].includes(item.status))
      if (!run) { activeRun.value = runs.find(item => item.metrics) || null; localStorage.removeItem(pendingRunKey()); return }
      if (run.kind === 'chat') chatLoading.value = true
      else saving.value = true
      const result = await awaitRun(run)
      if (result.proposal) { showProposal(result); return }
      applySaved(await readTrip(savedId.value))
      lastSummary.value = result.change_summary || []
      await loadVersions(); await refreshMaps()
      message.success('任务已完成，结果已恢复')
    } catch(e: any) { if (!isDisposed()) message.warning(e.message) }
    finally { chatLoading.value = false; saving.value = false }
  }
  const agentPrompts = computed(() => {
    const day = `第${(activeDays.value[0] || 0) + 1}天`
    if (focusedPlace.value) return ['这里附近有什么餐厅推荐？', '这一站安排了多久？', `${day}轻松一点`]
    return [`${day}轻松一点`, `${day}附近有什么餐厅推荐？`, `${day}路上要多久？`]
  })
  const agentActionLabels: Record<string, string> = {
    search_attractions: '景点', search_hotels: '酒店', search_restaurants: '餐厅', check_weather: '天气', read_reference: '攻略'
  }
  const formatAgentActions = (actions: string[]) => [...new Set(actions.map(action => agentActionLabels[action] || action))].join('、')
  const sendAgentMessage = async (preset?: string) => {
    const original = (preset ?? chatInput.value).trim()
    const prompt = resolveStop(original, (activeDays.value[0] ?? 0) + 1, focusedPlace.value)
    if (!prompt || !tripPlan.value || proposal.value || busy.value || editMode.value || diyMode.value) return
    agentOpen.value = true
    chatLoading.value = true
    const started = performance.now()
    const beforeMessages = [...chatMessages.value]
    try {
      await ensureSaved()
      chatInput.value = ''
      chatMessages.value.push({ role: 'user', content: prompt })
      await nextTick()
      void agentPanel.value?.scrollToEnd()
      const response = await beginRun('chat', prompt)
      if (response.proposal) {
        chatMessages.value = beforeMessages
        showProposal(response)
        recordLatency('chat', performance.now() - started)
        return
      }
      const snapshot = chatSnapshot(response, savedId.value, savedVersion.value, prompt)
      applySaved(snapshot ?? await readTrip(savedId.value))
      recordLatency('chat', performance.now() - started)
      if (response.changed) {
        lastSummary.value = response.change_summary || []
        try { await loadVersions() } catch { message.warning('修改已保存，记录暂时无法读取') }
        await refreshMaps()
        message.success('行程已更新，可撤销上次修改')
      }
      await nextTick()
      void agentPanel.value?.scrollToEnd()
    } catch(e: any) {
      if (isDisposed()) return
      chatMessages.value = beforeMessages
      chatInput.value = original
      message.error(e.message || '本次调整失败，原行程保留')
    } finally { chatLoading.value = false }
  }

  return {
    agentOpen, agentLauncher, agentPanel, openAgent, closeAgent, agentPrompts, formatAgentActions,
    chatMessages, chatInput, chatLoading, sendAgentMessage, proposal, impact, acceptProposal, dismissProposal,
    busy, activeRun, runBusy, runElapsed, runConnectionIssue, cancelCurrentRun, reconnectRun,
    optimizeCurrentDay, optimizeDates
  }
}
