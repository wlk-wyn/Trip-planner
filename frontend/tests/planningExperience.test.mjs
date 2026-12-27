import test from 'node:test'
import assert from 'node:assert/strict'
import { proposalImpact } from '../src/utils/proposalImpact.ts'
import { rememberQuote, lastQuote } from '../src/utils/ticketSnapshots.ts'
import { markPlanTiming, readPlanTiming } from '../src/utils/planTiming.ts'

function storage() {
  const values = new Map()
  globalThis.sessionStorage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) }
}

test('reopening shows only a dated prior quote belonging to the requested place and date', () => {
  storage()
  const quote = { content: '门票 ¥80', queried_at: '2026-12-01T12:00:00Z', cached: false }
  rememberQuote('trip:A:12-10', quote)
  assert.equal(lastQuote('trip:A:12-11'), null)
  assert.equal(lastQuote('trip:B:12-10'), null)
  assert.deepEqual(lastQuote('trip:A:12-10'), { ...quote, cached: true })
  rememberQuote('trip:A:12-10', { ...quote, content: '门票 ¥70' })
  assert.equal(lastQuote('trip:A:12-10').content, '门票 ¥70')
})

test('resuming a run preserves the original submit and first preview times', () => {
  storage()
  markPlanTiming('A', 'start', 1000)
  markPlanTiming('A', 'preview', 3000)
  markPlanTiming('A', 'start', 4000)
  markPlanTiming('A', 'preview', 5000)
  markPlanTiming('A', 'complete', 7000)
  assert.deepEqual(readPlanTiming('A'), { start: 1000, preview: 3000, complete: 7000 })
})

test('proposal compares walking and hotel arrival only with verified route times', () => {
  const day = { date: '2026-12-10', attractions: [{ name: '山顶', item_id: 'a' }], meals: [],
    schedule: { status: 'feasible', items: [{ kind: 'attraction' }, { kind: 'hotel', start_time: '18:20' }],
      segments: [{ mode: 'walking', status: 'verified', duration_minutes: 30 }] } }
  const before = { days: [day] }, after = structuredClone(before)
  after.days[0].attractions = []
  after.days[0].schedule.segments[0].duration_minutes = 10
  assert.deepEqual(proposalImpact(before, after)[0].lines, ['移除景点：山顶', '预计步行减少 20 分钟', '预计 18:20 回到酒店'])
  after.days[0].schedule.status = 'unverified'
  assert.deepEqual(proposalImpact(before, after)[0].lines, ['移除景点：山顶', '交通耗时待核实'])
})

test('proposal shows changed stop order, skips missing or identical routes', () => {
  const items = ['酒店', '西湖', '午餐', '灵隐寺'].map((name, i) => ({ name, kind: i ? 'attraction' : 'hotel' }))
  const before = { days: [{ date: '2026-12-10', attractions: [], meals: [], schedule: { items, segments: [], status: 'unverified' } }] }
  const after = structuredClone(before)
  const day = after.days[0]
  day.schedule.items.reverse()
  assert.deepEqual(proposalImpact(before, after)[0].route, { before: '西湖 → 午餐 → 灵隐寺', after: '灵隐寺 → 午餐 → 西湖' })
  day.schedule.items.reverse()
  day.schedule.items[0].start_time = '08:00'
  assert.equal(proposalImpact(before, after)[0].route, null)
  day.schedule = null
  assert.equal(proposalImpact(before, after)[0].route, null)
})
