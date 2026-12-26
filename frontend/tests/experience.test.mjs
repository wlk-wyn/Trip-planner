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

import { todayRoute } from '../src/utils/today.ts'
import { travelDefaults } from '../src/utils/travelDefaults.ts'
test('defaults isolate travel choices from trip data', () => {
  const data = {city:'北京',reference_content:'private',preferences:['美食'],daily_start_time:'09:00',daily_end_time:'18:00',buffer_minutes:10,transportation:'步行',accommodation:'民宿'}
  const saved = travelDefaults(data)
  data.preferences.push('自然')
  assert.deepEqual(saved.preferences,['美食'])
  assert.equal(saved.city,undefined)
  assert.equal(saved.reference_content,undefined)
  assert.equal(travelDefaults({...data,daily_end_time:'06:00'}),null)
})
test('today follows the plan, including transfers and unavailable times', () => {
  const days = [{date:'2026-10-01',attractions:[],meals:[],schedule:{status:'feasible',segments:[],items:[
    {id:'a',name:'湖',start_time:'09:00',end_time:'10:00',duration_minutes:60},
    {id:'b',name:'塔',start_time:'11:00',end_time:'12:00',duration_minutes:60}
  ]}}]
  const at = t => todayRoute(days,days[0].date,t)
  assert.equal(todayRoute(days,'2026-10-02','09:00'),null)
  assert.equal(at('09:30').stops.length,2)
  assert.equal(at('10:00').stops[0].item.id,'b')
  assert.equal(at('10:01').stops[0].url,'')
  assert.equal(at('12:00').stops.length,0)
  days[0].schedule.status='conflict'
  assert.equal(at('09:30').stops.length,0)
})
