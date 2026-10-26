import type { RunMetrics } from '../types'

export function durationText(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '未知'
  if (value > 0 && value < 0.1) return '< 0.1 秒'
  return `${value.toLocaleString('zh-CN', { maximumFractionDigits: 1 })} 秒`
}

export function tokensText(value: number | null | undefined, reported: number, known: number, calls: number): string {
  if (typeof value === 'number' && Number.isInteger(value) && value >= 0) return value.toLocaleString('zh-CN')
  if (known > 0 && reported >= 0) return `已回传 ${reported.toLocaleString('zh-CN')}（${known}/${calls} 次）`
  return '未回传'
}

export function phaseRows(metrics: RunMetrics): { label: string; value: string }[] {
  const phases: Record<string, string> = { planning: '安排行程与核实路线', pricing: '补充费用参考', saving: '保存结果' }
  return Object.entries(phases).filter(([key]) => key in metrics.phases)
    .map(([key, label]) => ({ label, value: durationText(metrics.phases[key]) }))
}
