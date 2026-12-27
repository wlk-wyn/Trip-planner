import type { PlanningRun, PreviewDay } from '../types'

export function previewDays(preview: NonNullable<PlanningRun['route_preview']>) {
  const { later_days = [], ...first } = preview
  return [{ ...first, number: 1 }, ...later_days]
}

export function previewStatus(day: PreviewDay) {
  if (day.status === 'conflict') return '时间有冲突，仍需调整'
  if (day.status === 'unverified') return '部分交通待核实'
  if (day.phase === 'scheduled') return '预计时间'
  if (day.phase === 'routing') {
    const checked = day.travel_minutes?.filter(v => v != null).length ?? 0
    return day.stops.length > 1 ? `交通已查 ${checked}/${day.stops.length - 1} 段` : '正在排时间'
  }
  return '景点初稿'
}

export function stopDetail(day: PreviewDay, i: number) {
  const kind = day.kinds?.[i]
  if (kind === 'hotel') return i === 0 ? '出发' : '返回'
  const minutes = day.stay_minutes?.[i]
  if (!minutes) return ''
  return `${kind === 'meal' ? '用餐' : '游览'} ${minutes} 分钟`
}

export function legDetail(day: PreviewDay, i: number) {
  const minutes = day.travel_minutes?.[i]
  if (minutes == null) return day.phase === 'routing' ? '正在查交通…' : '交通待核实'
  const mode = day.modes?.[i]
  const label = mode === 'walking' ? '步行' : mode === 'driving' ? '驾车' : mode === 'transit' ? '公交/地铁' : '交通'
  return `${label} ${minutes} 分钟`
}
