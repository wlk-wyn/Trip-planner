import test from 'node:test'
import assert from 'node:assert/strict'
import { quoteJobs, quoteKey, quoteLabel } from '../src/utils/quoteJobs.ts'
import { lastQuote } from '../src/utils/ticketSnapshots.ts'
import { awaitTicketQuery } from '../src/utils/ticketQuery.ts'

const args = ['trip', 2, '2027-02-01', 'a', '2027-02-01']
const quote = {name:'湖',version:2,item_id:'a',visit_date:args[4],queried_at:'2027-01-01T01:00:00Z',content:'商品'}
const noop = () => {}

test('reopen joins one job, receives progress and saves by date and version', async () => {
  const values = new Map()
  globalThis.sessionStorage = { getItem: k => values.get(k), setItem: (k,v) => values.set(k,v) }
  const updates = []
  const jobs = quoteJobs(() => true, (_, name, state) => updates.push(state))
  let resolve
  const result = new Promise(done => { resolve = done })
  const first = jobs.run(args,'湖',async () => ({status:'pending',can_wait:true,elapsed_seconds:3}),
    async wait => { assert.equal(wait,true); return result },noop,noop)
  await Promise.resolve()
  let elapsed
  const second = jobs.run(args,'湖',assert.fail,assert.fail,s => { elapsed = s },noop)
  assert.equal(elapsed,3)
  assert.equal(first,second)
  resolve(quote)
  assert.equal(await second,quote)
  assert.deepEqual(updates,['pending',quote])
  assert.equal(jobs.pending(quoteKey(args,'湖')),false)
  assert.equal(lastQuote(quoteKey(args,'湖')).content,'商品')
  assert.equal(lastQuote(quoteKey([...args.slice(0,4),'2027-02-02'],'湖')),null)
  assert.equal(lastQuote(quoteKey(['trip',3,...args.slice(2)],'湖')),null)
})

test('alternate date survives background completion without crossing versions or places', async () => {
  const jobs = quoteJobs(() => true, noop)
  const visit = '2027-02-03'
  const alternate = [...args.slice(0,4), visit]
  const task = jobs.run(alternate, '湖', async () => ({ ...quote, visit_date: visit }), assert.fail, noop, noop)
  assert.equal(jobs.latestVisit(args, '湖'), visit)
  await task
  assert.equal(jobs.latestVisit(args, '湖'), visit)
  assert.equal(jobs.latestVisit(args, '山'), undefined)
  assert.equal(jobs.latestVisit(['trip', 3, ...args.slice(2)], '湖'), undefined)
})

test('timeline counts explicit linked prices without promising admission or stock', () => {
  assert.equal(quoteLabel({content: '[讲解（不含门票） ¥80/人](https://i.meituan.com/demo)'}), '1 条商品标价')
  for (const content of ['政策价 ¥30', '[门票 ¥1XX](https://i.meituan.com/demo)', '[门票 ¥99](https://example.org/)']) {
    assert.equal(quoteLabel({content}), '查看查询结果')
  }
})

test('ignore obsolete jobs and reject crossed quotes', async () => {
  let current = true
  const states = []
  const jobs = quoteJobs(() => current, (_,name,state) => states.push(state))
  await assert.rejects(jobs.run(args,'湖',async () => ({...quote,version:3}),assert.fail,noop,noop), /变化/)
  const pending = jobs.run(args,'湖',async () => quote,assert.fail,noop,noop)
  current = false
  assert.equal(await pending,null)
  assert.deepEqual(states,['pending','failed','pending'])
})

test('server wait returns as soon as ready and older servers retain polling delay', async () => {
  for (const can_wait of [true,false]) {
    const pauses = []
    await awaitTicketQuery(async () => ({status:'pending',can_wait}), async wait => {
      assert.equal(wait,can_wait)
      return quote
    }, () => true, noop, async ms => pauses.push(ms))
    assert.deepEqual(pauses,can_wait ? [] : [3000])
  }
})
