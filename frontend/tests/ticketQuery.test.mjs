import test from 'node:test'
import assert from 'node:assert/strict'
import { awaitTicketQuery } from '../src/utils/ticketQuery.ts'
import { officialTicketReference } from '../src/utils/factDescription.ts'

test('pending price queries start once and only poll for completion',async()=>{
  let starts=0,polls=0
  const result=await awaitTicketQuery(async()=>{starts++;return {status:'pending'}},async()=>{polls++;return {status:'completed',content:'public result'}},()=>true,()=>{},async()=>{})
  assert.equal(result.content,'public result');assert.equal(starts,1);assert.equal(polls,1)
})
test('closing a price panel stops polling without restarting the supplier',async()=>{
  let active=true,polls=0
  const result=await awaitTicketQuery(async()=>({status:'pending'}),async()=>{polls++;return {}},()=>active,()=>{},async()=>{active=false})
  assert.equal(result,null);assert.equal(polls,0)
})
test('expired state and supplier errors are not automatically resubmitted',async()=>{
  let calls=0
  await assert.rejects(awaitTicketQuery(async()=>{calls++;return {status:'not_started'}},async()=>({}),()=>true,()=>{},async()=>{}),/手动/)
  assert.equal(calls,1)
  await assert.rejects(awaitTicketQuery(async()=>({status:'pending'}),async()=>{throw Error('限额')},()=>true,()=>{},async()=>{}),/限额/)
})
test('cached and older synchronous responses render immediately without polling',async()=>{
  const result=await awaitTicketQuery(async()=>({content:'cached',cached:true}),()=>assert.fail(),()=>true,()=>assert.fail(),async()=>assert.fail())
  assert.equal(result.cached,true)
})
test('official references remain dated references; changed dates, user edits and model prices do not inherit them',()=>{
  const place={poi_id:'public',ticket_price:60,cost_status:'estimated',cost_source:'官网公示成人门票参考',price_evidence:{source:'official',poi_id:'public',recorded_at:'2026-10-22T00:00:00Z',applies_on:'2026-10-27',scope:'成人大门票',source_url:'https://www.dpm.org.cn/singles_detail/257830.html',document_hash:'public'}}
  assert.equal(officialTicketReference(place,'2026-10-27',Date.parse('2026-10-26T00:00:00Z')).stale,true)
  assert.equal(officialTicketReference(place,'2026-10-28'),null)
  assert.equal(officialTicketReference({...place,cost_status:'confirmed'},'2026-10-27'),null)
  assert.equal(officialTicketReference({...place,price_evidence:{...place.price_evidence,source:'model'}},'2026-10-27'),null)
})
