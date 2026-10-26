import type { TripPlan, DayPlan, Attraction, Meal, Hotel } from '../types'

type Place = Attraction | Meal | Hotel
const generatedFields = new Set(['schedule', 'budget', 'image_url', 'visit_order', 'planned_start_times', 'route_notes'])
function editableValue(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(editableValue)
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value)
    .filter(([key, item]) => !generatedFields.has(key) && item !== undefined)
    .sort(([a], [b]) => a.localeCompare(b)).map(([key, item]) => [key, editableValue(item)]))
  return value
}
/** Generated schedules/photos may change without an edit; amounts, locks and text are user work. */
export function hasDraftChanges(before: TripPlan | null, after: TripPlan | null): boolean {
  return !!before && !!after && JSON.stringify(editableValue(before)) !== JSON.stringify(editableValue(after))
}
const identity = (place: Place) => JSON.stringify([place.poi_id, place.name, place.address, place.location?.longitude, place.location?.latitude])
const key = (place: Place) => place.item_id || place.poi_id || `${place.name}:${place.address || ''}`
const routingPlace = (place: Place) => [key(place), identity(place), 'visit_duration' in place ? place.visit_duration : null,
  'type' in place ? place.type : null, 'fixed_start_time' in place ? place.fixed_start_time : null,
  'entry_window' in place ? place.entry_window : null]
const routingDay = (day: DayPlan) => JSON.stringify([day.start_time, day.end_time, day.buffer_minutes, day.transportation,
  day.visit_order || [], day.attractions.map(routingPlace), day.meals.map(routingPlace), day.hotel ? routingPlace(day.hotel) : null])

/** Ignore photo/description-only updates; replacements with stable visit IDs still affect routing. */
export function arrangementChangedDates(before: TripPlan | null, after: TripPlan | null): string[] {
  if (!before || !after) return []
  const originals = new Map(before.days.map(day => [day.date, day]))
  return after.days.filter(day => {
    const old = originals.get(day.date)
    return !old || routingDay(old) !== routingDay(day)
  }).map(day => day.date)
}

export function editPreview(before: TripPlan | null, after: TripPlan | null): { date: string; dayIndex: number; lines: string[] }[] {
  if (!before || !after) return []
  return after.days.flatMap((day, dayIndex) => {
    const old = before.days.find(item => item.date === day.date)
    if (!old) return [{ date: day.date, dayIndex, lines: ['新增日期'] }]
    const lines: string[] = []
    for (const [label, previous, current] of [
      ['景点', old.attractions, day.attractions], ['餐厅', old.meals, day.meals],
      ['住宿', old.hotel ? [old.hotel] : [], day.hotel ? [day.hotel] : []],
    ] as [string, Place[], Place[]][]) {
      const originals = new Map(previous.map(place => [key(place), place]))
      const remaining = new Set(current.map(key))
      for (const place of previous) if (!remaining.has(key(place))) lines.push(`移除${label}：${place.name}`)
      for (const place of current) {
        const original = originals.get(key(place))
        if (!original) { lines.push(`添加${label}：${place.name}`); continue }
        if (identity(original) !== identity(place)) { lines.push(`替换${label}：${original.name} → ${place.name}`); continue }
        if ('visit_duration' in original && 'visit_duration' in place && original.visit_duration !== place.visit_duration)
          lines.push(`${place.name}停留：${original.visit_duration} → ${place.visit_duration} 分钟`)
        if (JSON.stringify(['fixed_start_time' in original ? original.fixed_start_time : null, 'entry_window' in original ? original.entry_window : null]) !==
            JSON.stringify(['fixed_start_time' in place ? place.fixed_start_time : null, 'entry_window' in place ? place.entry_window : null])) lines.push(`更新${place.name}的入场时间`)
        if (('description' in original ? original.description : undefined) !== ('description' in place ? place.description : undefined)) lines.push(`更新${place.name}的说明`)
        const costFields = ['ticket_price', 'estimated_cost', 'cost_status', 'cost_source', 'nightly_quote'] as const
        const costs = (item: Place) => costFields.map(field => (item as unknown as Record<string, unknown>)[field] ?? null)
        if (JSON.stringify(costs(original)) !== JSON.stringify(costs(place))) lines.push(`更新${place.name}的费用信息`)
        if (original.locked !== place.locked) lines.push(`${place.locked ? '锁定' : '解锁'}${place.name}`)
        if ('type' in original && 'type' in place && original.type !== place.type) lines.push(`调整${place.name}的餐次`)
      }
      const retainedBefore = previous.filter(place => remaining.has(key(place))).map(key)
      const retainedAfter = current.filter(place => originals.has(key(place))).map(key)
      if (JSON.stringify(retainedBefore) !== JSON.stringify(retainedAfter)) lines.push(`调整${label}顺序`)
    }
    if (old.start_time !== day.start_time || old.end_time !== day.end_time || old.buffer_minutes !== day.buffer_minutes) lines.push('调整当天出发、结束或缓冲时间')
    if (old.transportation !== day.transportation) lines.push('调整当天交通方式')
    return lines.length ? [{ date: day.date, dayIndex, lines }] : []
  })
}
