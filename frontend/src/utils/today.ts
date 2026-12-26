import type { TripPlan } from '../types'
import { placesById } from './handbook.ts'
import { navigationTarget } from './routingPoints.ts'
import { amapNavigationUrl } from './route.ts'

export function todayRoute(days: TripPlan['days'], date: string, clock: string) {
  const index = days.findIndex(day => day.date === date)
  const day = days[index]
  if (!day) return null
  const schedule = day.schedule
  if (!schedule || schedule.status !== 'feasible' || !schedule.items.length ||
      schedule.items.some(item => !item.start_time || (item.duration_minutes > 0 && !item.end_time))) {
    return { index, label: '请查看当天时间线并确认安排', stops: [] }
  }
  const i = schedule.items.findIndex(item => (item.end_time || item.start_time!) > clock)
  if (i < 0) return { index, label: '今日计划时段已结束', stops: [] }
  const current = schedule.items[i].start_time! <= clock
  const places = placesById(day)
  const stops = schedule.items.slice(i, i + (current ? 2 : 1)).map(item => {
    const place = places[item.id]
    const target = navigationTarget(day, item.id, place ? { ...place, name: item.name } : undefined)
    const url = target ? amapNavigationUrl(target.longitude, target.latitude, target.name,
      day.transportation === '步行' ? 'walking' : day.transportation === '自驾' ? 'driving' : 'transit') : ''
    return { item, url, gate: target?.gate }
  })
  return { index, label: current ? '按计划正在进行' : '下一站', stops }
}
