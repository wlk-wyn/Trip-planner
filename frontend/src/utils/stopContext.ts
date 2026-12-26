import type { DaySchedule } from '../types'

export function resolveStop(prompt: string, day: number, stop?: DaySchedule['items'][number]) {
  if (!stop || /第[一二三四五六七八九十0-9]+天/.test(prompt)) return prompt
  const resolved = prompt.replace(/这个地方|这里|这个景点|这家餐厅|这家饭店|这家店|这家酒店|这一站/g, word => {
    if (word.startsWith('这家') && stop.kind !== (word === '这家酒店' ? 'hotel' : 'meal')) return word
    if (word === '这个景点' && stop.kind !== 'attraction') return word
    return stop.name
  })
  if (resolved === prompt) return prompt
  const contextual = `第${day}天，${resolved}`
  return contextual.length <= 1500 ? contextual : prompt
}

export function travelMinutes(schedule?: DaySchedule | null) {
  if (schedule?.status !== 'feasible' || schedule.segments.length !== schedule.items.length - 1) return null
  let total = 0
  for (const segment of schedule.segments) {
    if (segment.status !== 'verified' || segment.duration_minutes == null) return null
    total += segment.duration_minutes
  }
  return total
}
