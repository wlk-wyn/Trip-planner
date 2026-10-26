import type { TicketQueryState, TicketQueryResult } from '../services/trips'

/** Start once; polling never creates a provider query. Closing the panel stops polling. */
export async function awaitTicketQuery(start: () => Promise<TicketQueryState>, poll: () => Promise<TicketQueryState>,
  active: () => boolean, progress: (seconds: number) => void,
  pause: (ms: number) => Promise<void> = ms => new Promise(resolve => setTimeout(resolve, ms))) {
  let state = await start()
  for (let attempt = 0; attempt < 46 && active(); attempt++) {
    if (typeof state.content === 'string') return state as TicketQueryResult
    if (state.status !== 'pending') throw new Error('后台查询记录已结束，请手动重新查询')
    progress(state.elapsed_seconds ?? 0)
    await pause(3000)
    if (!active()) return null
    state = await poll()
  }
  if (!active()) return null
  throw new Error('供应商仍未返回结果，可以关闭窗口稍后再查看；不会自动重复发起查询')
}
