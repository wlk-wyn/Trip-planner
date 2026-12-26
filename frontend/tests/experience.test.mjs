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
