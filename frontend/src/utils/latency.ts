const key = 'travel.latency.v1'
const labels = {
  preview: '首份路线', complete: '完整行程', chat: '助手回复或方案',
  quote: '门票查询', cached: '命中报价缓存', refresh: '主动更新报价',
}
type Category = keyof typeof labels
type Sample = { kind: Category; ms: number }

function samples(): Sample[] {
  try {
    const rows = JSON.parse(sessionStorage.getItem(key) || '[]')
    return Array.isArray(rows) ? rows.filter(r => r && Object.prototype.hasOwnProperty.call(labels, r.kind)
      && Number.isFinite(r.ms) && r.ms >= 0) : []
  } catch { return [] }
}

export function recordLatency(kind: Category, ms: number) {
  if (!Number.isFinite(ms) || ms < 0) return
  try {
    sessionStorage.setItem(key, JSON.stringify([...samples().slice(-199), { kind, ms: Math.round(ms) }]))
  } catch { /* Optional tab-local metrics must never block a task. */ }
}

export function latencyRows() {
  const all = samples()
  return (Object.keys(labels) as Category[]).map(kind => {
    const times = all.filter(r => r.kind === kind).map(r => r.ms)
    const last = times.at(-1)
    times.sort((a,b) => a-b)
    const count = times.length
    const mid = Math.floor(count / 2)
    return { label: labels[kind], count, last,
      median: !count ? undefined : count % 2 ? times[mid] : (times[mid-1] + times[mid]) / 2,
      p95: count >= 20 ? times[Math.ceil(count * .95) - 1] : undefined }
  })
}
