type PlanTiming = { start: number; preview?: number; complete?: number }
const key = (id: string) => 'travel.planTiming.' + id

export function readPlanTiming(id: string): PlanTiming | null {
  try { return JSON.parse(sessionStorage.getItem(key(id)) || 'null') } catch { return null }
}

export function markPlanTiming(id: string, mark: keyof PlanTiming, at = Date.now()) {
  const timing = readPlanTiming(id) || (mark === 'start' ? { start: at } as PlanTiming : null)
  if (!timing) return
  timing[mark] ??= at
  try { sessionStorage.setItem(key(id), JSON.stringify(timing)) } catch { /* Optional local measurements. */ }
}
