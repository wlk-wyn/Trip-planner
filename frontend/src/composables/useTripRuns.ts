import { computed, onUnmounted, ref, watch, type Ref } from 'vue'
import message from 'ant-design-vue/es/message'
import type { PlanningRun } from '@/types'
import { startRun, readRun, cancelRun, watchRun } from '@/services/trips'
import { runMissing, runWatchRejected } from '@/utils/serviceError'

export function useTripRuns(savedId: Ref<string>, savedVersion: Ref<number>) {
  const activeRun = ref<PlanningRun | null>(null)
  const runElapsed = ref(0)
  let runClock: number | undefined
  watch(activeRun, run => {
    window.clearInterval(runClock)
    runClock = undefined
    runElapsed.value = run?.elapsed_seconds || 0
    if (!run || !['queued', 'running'].includes(run.status)) return
    const baseline = runElapsed.value, received = performance.now()
    // Continue an observed duration while SSE sends only heartbeat comments.
    runClock = window.setInterval(() => {
      runElapsed.value = baseline + Math.floor((performance.now()-received)/1000)
    }, 1000)
  })
  onUnmounted(() => window.clearInterval(runClock))
  const runBusy = computed(() => !!activeRun.value && ['queued', 'running'].includes(activeRun.value.status))
  const runConnectionIssue = ref('')
  let runDisposed = false
  const pendingRunKey = () => `pendingRun:${savedId.value}`
  const proposalKey = () => `chatProposal:${savedId.value}`
  async function awaitRun(run: PlanningRun) {
    activeRun.value = run
    if (['queued', 'running'].includes(run.status)) {
      const tripId = savedId.value
      try {
        activeRun.value = await watchRun(run.id, async () => {
          try { const latest = await readRun(tripId, run.id); runConnectionIssue.value = ''; return latest }
          catch (e) { runConnectionIssue.value = '连接暂时中断，正在重新连接…'; throw e }
        }, latest => { activeRun.value = latest }, () => runDisposed)
      } catch (error) {
        if (runWatchRejected(error) && activeRun.value?.id === run.id) {
          activeRun.value = null
          runConnectionIssue.value = ''
          const key = `pendingRun:${tripId}`
          if (runMissing(error) && localStorage.getItem(key) === run.id) localStorage.removeItem(key)
        }
        throw error
      }
    }
    if (runDisposed) throw new Error('页面已关闭，任务继续执行')
    if (activeRun.value.result?.proposal && !activeRun.value.result.proposal.applied)
      localStorage.setItem(proposalKey(), run.id)
    localStorage.removeItem(pendingRunKey())
    if (activeRun.value.status !== 'succeeded' || !activeRun.value.result) throw new Error(activeRun.value.error || (activeRun.value.status === 'cancelled' ? '任务已取消，原行程保留' : '任务未完成，原行程保留'))
    return activeRun.value.result
  }
  async function beginRun(kind: 'chat' | 'optimize', value: string | string[]) {
    const requestId = crypto.randomUUID()
    localStorage.setItem(pendingRunKey(), requestId)
    const run = await startRun(savedId.value, savedVersion.value, kind, value, requestId)
    localStorage.setItem(pendingRunKey(), run.id)
    return awaitRun(run)
  }
  async function cancelCurrentRun() {
    if (!activeRun.value) return
    try { activeRun.value = await cancelRun(savedId.value, activeRun.value.id) }
    catch (e: any) { message.error(e.message) }
  }

  onUnmounted(() => { runDisposed = true })

  return {
    activeRun, runBusy, runElapsed, runConnectionIssue, beginRun, awaitRun, cancelCurrentRun,
    pendingRunKey, proposalKey, isDisposed: () => runDisposed
  }
}
