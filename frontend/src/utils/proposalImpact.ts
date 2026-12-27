import type { DaySchedule, TripPlan } from '../types'
import { travelMinutes } from './stopContext.ts'
import { editPreview } from './editPreview.ts'

function walkingMinutes(schedule?: DaySchedule | null) {
  if (!schedule || schedule.status !== 'feasible' || schedule.segments.length !== schedule.items.length - 1) return null
  let sum = 0
  for (const segment of schedule.segments) {
    if (segment.status !== 'verified') return null
    if (segment.mode === 'walking' || segment.mode === '步行') {
      if (segment.duration_minutes == null) return null
      sum += segment.duration_minutes
    } else if (segment.mode !== 'driving' && segment.mode !== '自驾') {
      const walks = segment.legs?.filter(leg => leg.kind === 'walk')
      if (!walks?.length) return null
      for (const leg of walks) {
        if (leg.duration_minutes == null) return null
        sum += leg.duration_minutes
      }
    }
  }
  return sum
}

function routeChange(old?: DaySchedule | null, next?: DaySchedule | null) {
  const stops = (schedule?: DaySchedule | null) => schedule?.items.filter(item => item.kind !== 'hotel').map(item => item.name)
  const before = stops(old)
  const after = stops(next)
  if (!before?.length || !after?.length || !before.every(Boolean) || !after.every(Boolean)) return null
  if (before.length === after.length && before.every((name, index) => name === after[index])) return null
  return { before: before.join(' → '), after: after.join(' → ') }
}

export function proposalImpact(before: TripPlan, after: TripPlan) {
  const edits = editPreview(before, after)
  return after.days.flatMap((day, index) => {
    const original = before.days.find(item => item.date === day.date)
    const lines = edits.find(edit => edit.date === day.date)?.lines.slice() || []
    const schedule = day.schedule
    const old = original?.schedule
    if (!lines.length && JSON.stringify(old?.items) === JSON.stringify(schedule?.items)
        && JSON.stringify(original?.visit_order) === JSON.stringify(day.visit_order)) return []
    if (!lines.length) lines.push('调整当天路线或时间')
    const was = walkingMinutes(old)
    const now = walkingMinutes(schedule)
    const previousTravel = travelMinutes(old)
    const travel = travelMinutes(schedule)
    if (previousTravel != null && travel != null && travel !== previousTravel &&
        (was == null || now == null || travel - previousTravel !== now - was)) {
      lines.push(`预计交通总时长${travel < previousTravel ? '减少' : '增加'} ${Math.abs(travel - previousTravel)} 分钟`)
    }
    const last = schedule?.items.at(-1)
    const end = last?.end_time || last?.start_time
    if (was != null && now != null && was !== now) lines.push(`预计步行${now < was ? '减少' : '增加'} ${Math.abs(was - now)} 分钟`)
    if (schedule?.status === 'feasible' && end) lines.push(`预计 ${end} ${last?.kind === 'hotel' ? '回到酒店' : '结束当天行程'}`)
    if (schedule?.status === 'conflict') lines.push('调整后仍有时间冲突')
    else if (!schedule || schedule.status === 'unverified') lines.push('交通耗时待核实')
    return [{ day: index + 1, lines, route: routeChange(old, schedule) }]
  })
}
