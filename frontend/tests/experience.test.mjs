import test from 'node:test'
import assert from 'node:assert/strict'
import { stageFreshPlan, takeFreshPlan } from '../src/utils/freshPlan.ts'
import { awaitTicketQuery } from '../src/utils/ticketQuery.ts'

test('only the intended navigation can consume a new plan once', () => {
  const trip = { id: 'a' }
  for (const [id, owner] of [['a','other'], ['b','me']]) {
    stageFreshPlan(trip, 'me')
    assert.equal(takeFreshPlan(id, owner), undefined)
  }
  stageFreshPlan(trip, 'me')
  assert.equal(takeFreshPlan('a','me'), trip)
  assert.equal(takeFreshPlan('a','me'), undefined)
})

test('ticket status uses service delay then normal cadence', async () => {
  const waits = []
  await awaitTicketQuery(async () => ({status:'pending',retry_after_seconds:1}),
    async () => waits.length === 1 ? {status:'pending'} : {content:'done'},
    () => true, () => {}, async ms => waits.push(ms))
  assert.deepEqual(waits, [1000,3000])
})

import { resolveStop, travelMinutes } from '../src/utils/stopContext.ts'
test('selected place respects explicit days and incompatible kinds', () => {
  const meal = {name:'面馆',kind:'meal'}
  assert.equal(resolveStop('把这家店换掉',2,meal),'第2天，把面馆换掉')
  assert.equal(resolveStop('这里附近呢',2,meal),'第2天，面馆附近呢')
  assert.equal(resolveStop('第1天这里呢',2,meal),'第1天这里呢')
  assert.equal(resolveStop('这个景点',2,meal),'这个景点')
  assert.equal(resolveStop('这里',2),'这里')
})
test('transport totals require complete verified segments', () => {
  const day = {status:'feasible',items:[{},{}],segments:[{duration_minutes:25,status:'verified'}]}
  assert.equal(travelMinutes(day),25)
  day.segments[0].duration_minutes = null
  assert.equal(travelMinutes(day),null)
  day.segments = []
  assert.equal(travelMinutes(day),null)
})
