/** Calendar dates for new planning only; never rewrite a saved itinerary. */
export function planningToday(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
}

export function validTripDate(value: unknown): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const instant = Date.parse(`${value}T00:00:00Z`)
  return Number.isFinite(instant) && new Date(instant).toISOString().slice(0, 10) === value && value.slice(0, 4) !== '0000'
}

export function newTripDateError(start: string, end: string, days: number, today = planningToday()): string {
  if (!validTripDate(start) || !validTripDate(end)) return '请选择有效的出发和返程日期'
  if (start < today) return '出发日期已经过去，请重新选择日期；已保存的历史行程仍可查看和编辑'
  const count = (Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86400000 + 1
  if (count < 1 || count > 30) return '返程不能早于出发，旅行天数须为1至30天'
  if (count !== days) return '旅行天数与起止日期不一致，请重新确认日期'
  return ''
}
