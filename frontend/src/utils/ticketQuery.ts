import type { TicketQueryState, TicketQueryResult } from '../services/trips'
import { TripServiceError } from './serviceError.ts'

/** Start once; polling never creates a provider query. The result page owns the watcher, even while the panel is closed. */
export async function awaitTicketQuery(start: () => Promise<TicketQueryState>, poll: (wait: boolean) => Promise<TicketQueryState>,
  active: () => boolean, progress: (seconds: number) => void,
  pause: (ms: number) => Promise<void> = ms => new Promise(resolve => setTimeout(resolve, ms)),
  connection: (recovering: boolean) => void = () => {}) {
  let state: TicketQueryState | undefined
  let failures = 0
  const transportFailure = (error: unknown) => error instanceof TripServiceError && error.status === undefined
  try { state = await start() }
  catch (error) {
    if (!active()) return null
    if (!transportFailure(error)) throw error
    // A lost POST response does not prove the job was rejected. Read only;
    // never resubmit or clear a supplier failure while recovering the response.
    failures = 1
    connection(true)
  }
  for (let attempt = 0; attempt < 46 && active(); attempt++) {
    if (typeof state?.content === 'string') return state as TicketQueryResult
    if (state && state.status !== 'pending') throw new Error('后台查询记录已结束，请手动重新查询')
    if (state) progress(state.elapsed_seconds ?? 0)
    // Read immediately after an ambiguous submit; subsequent failures back off.
    const wait = state?.can_wait === true && !failures
    if (failures && (state || failures > 1)) await pause(3000)
    else if (state && !wait) await pause(Math.max(1, state.retry_after_seconds ?? 3) * 1000)
    if (!active()) return null
    try {
      const next = await poll(wait)
      if (!active()) return null
      state = next
      failures = 0
      connection(false)
    } catch (error) {
      if (!active()) return null
      if (!transportFailure(error)) throw error
      connection(true)
      if (++failures >= 3) throw new Error('连接仍未恢复，后台查询可能仍在进行；请稍后重新打开查看，不必重复提交')
    }
  }
  if (!active()) return null
  throw new Error('供应商仍未返回结果，可以关闭窗口稍后再查看；不会自动重复发起查询')
}
