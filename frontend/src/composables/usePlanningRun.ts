import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import message from 'ant-design-vue/es/message'
import type { PlanningRun, TripFormData } from '@/types'
import { selectSavedTrip, startCreateRun, readCreateRun, cancelCreateRun, watchRun } from '@/services/trips'
import { stageFreshPlan } from '@/utils/freshPlan'
import { recordLatency } from '@/utils/latency'
import { markPlanTiming } from '@/utils/planTiming'
import { runMissing } from '@/utils/serviceError'
import { connectPlan, readPendingPlan, clearPendingPlan, PENDING_PLAN_KEY, type PendingPlan } from '@/utils/pendingPlan'

export function usePlanningRun() {
  const router = useRouter()
  const loading = ref(false)
  const pendingPlan = ref<PendingPlan | null>(null)
  const recoveryError = ref('')
  const planningStage = ref('正在规划你的旅程')
  const elapsedSeconds = ref(0)
  let loadingTimer: ReturnType<typeof setInterval> | null = null
  const planRunId = ref('')
  const observedRun = ref<PlanningRun | null>(null)
  const cancellingPlan = ref(false)
  let homeDisposed = false
  let startTime: number | undefined

  function stopPlanningUi() {
    if (loadingTimer) clearInterval(loadingTimer)
    loadingTimer = null
    loading.value = false
    planRunId.value = ''
    cancellingPlan.value = false
  }

  function refreshPendingPlan() {
    pendingPlan.value = readPendingPlan(localStorage)
  }

  async function runPlanning(request: TripFormData | null, clickedAt?: number) {
    if (loading.value || homeDisposed) return
    startTime = request ? clickedAt : undefined
    loading.value = true
    observedRun.value = null
    recoveryError.value = ''
    planningStage.value = request ? '正在提交规划需求' : '正在连接上次规划'
    elapsedSeconds.value = 0
    loadingTimer = setInterval(() => elapsedSeconds.value += 1, 1000)
    try {
      const run = await connectPlan(localStorage, request, { read: readCreateRun, submit: startCreateRun }, () => crypto.randomUUID())
      if (run && !homeDisposed) {
        if (clickedAt) markPlanTiming(run.id, 'start', clickedAt)
        await followPlanRun(run, !!request, localStorage.getItem('tripOwner'))
      }
    } catch (error: any) {
      if (homeDisposed) return
      refreshPendingSafely()
      if (runMissing(error) && pendingPlan.value?.accepted) {
        await clearPendingPlan(localStorage, pendingPlan.value.id)
        pendingPlan.value = null
        message.warning('上次规划记录已不存在，请重新提交需求。')
      } else {
        recoveryError.value = pendingPlan.value ? '暂时无法确认上次规划的状态，请恢复连接后继续查看。系统会沿用原需求，不会另开一份规划。' : recoveryError.value
        message.error(error.message || '暂时无法连接规划服务，请稍后继续查看')
      }
    } finally {
      refreshPendingSafely()
      stopPlanningUi()
    }
  }

  function refreshPendingSafely() {
    try { refreshPendingPlan() }
    catch (error: any) { recoveryError.value = error.message || '无法读取浏览器恢复记录' }
  }

  async function resumePendingIfAny(): Promise<boolean> {
    if (loading.value) return true
    try { refreshPendingPlan() }
    catch (error: any) { recoveryError.value = error.message || '无法读取浏览器恢复记录'; return true }
    if (!pendingPlan.value) { recoveryError.value = ''; return false }
    await runPlanning(null)
    return true
  }

  function pendingStorageChanged(event: StorageEvent) {
    if (event.key === PENDING_PLAN_KEY || event.key === null) refreshPendingSafely()
  }

  async function followPlanRun(run: PlanningRun, fresh: boolean, owner: string | null) {
    observedRun.value = run
    planRunId.value = run.id
    elapsedSeconds.value = run.elapsed_seconds || 0
    planningStage.value = run.stage
    const final = await watchRun(run.id, () => readCreateRun(run.id), latest => {
      observedRun.value = latest
      planningStage.value = latest.stage || planningStage.value
    }, () => homeDisposed)
    if (homeDisposed) return
    if (final.status !== 'succeeded' || !final.result) {
      await clearPendingPlan(localStorage, run.id)
      throw new Error(final.error || (final.status === 'cancelled' ? '已取消生成' : '生成未完成，请稍后重试'))
    }
    selectSavedTrip(final.result)
    markPlanTiming(run.id, 'complete')
    if (startTime != null) recordLatency('complete', Date.now() - startTime)
    await clearPendingPlan(localStorage, run.id)
    sessionStorage.removeItem('tripChat')
    message.success('旅行计划已生成并保存')
    if (fresh && owner) stageFreshPlan(final.result, owner)
    router.push({ path: '/result', query: { trip: final.result.id } })
  }

  const firstRouteCard = ref<HTMLElement | null>(null)
  watch(() => observedRun.value?.route_preview?.ready_at, async preview => {
    const id = observedRun.value?.id
    if (!preview || !id) return
    await nextTick()
    if (!homeDisposed && firstRouteCard.value && observedRun.value?.id === id) {
      firstRouteCard.value.scrollIntoView({ block: 'nearest', behavior: 'instant' })
      markPlanTiming(id, 'preview')
      if (startTime != null) recordLatency('preview', Date.now() - startTime)
    }
  }, { flush: 'post' })

  async function cancelPlanning() {
    if (!planRunId.value) return
    cancellingPlan.value = true
    try { await cancelCreateRun(planRunId.value) }
    catch (e: any) { message.error(e.message); cancellingPlan.value = false }
  }

  // A generation keeps running on the server; reattach after a refresh or navigation.
  onMounted(async () => {
    window.addEventListener('storage', pendingStorageChanged)
    await resumePendingIfAny()
  })

  onUnmounted(() => {
    homeDisposed = true
    window.removeEventListener('storage', pendingStorageChanged)
    if (loadingTimer) clearInterval(loadingTimer)
  })

  return {
    loading, pendingPlan, recoveryError, planningStage, elapsedSeconds, observedRun, planRunId,
    cancellingPlan, cancelPlanning, resumePendingIfAny, firstRouteCard, runPlanning
  }
}
