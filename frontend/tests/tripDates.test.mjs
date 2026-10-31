import test from 'node:test'
import assert from 'node:assert/strict'
import { validTripDate, newTripDateError, planningToday } from '../src/utils/tripDates.ts'

test('restored dates must be real ISO calendar dates rather than silently normalized',()=>{
  for(const date of ['2026-02-30','2026-02-29','2026-11-31','20261103','2026-1-01','0000-01-01','not a date',null]) assert.equal(validTripDate(date),false)
  assert.equal(validTripDate('2028-02-29'),true)
  assert.match(planningToday(),/^\d{4}-\d{2}-\d{2}$/)
})
test('fresh requests reject past dates, reversed or oversized ranges and mismatched day counts',()=>{
  const today='2026-11-03'
  assert.match(newTripDateError('2026-11-02','2026-11-03',2,today),/已经过去/)
  assert.match(newTripDateError('2026-11-04','2026-11-03',1,today),/早于/)
  assert.match(newTripDateError('2026-11-03','2026-12-03',30,today),/30天/)
  assert.match(newTripDateError('2026-11-03','2026-11-04',1,today),/不一致/)
  assert.match(newTripDateError('2026-02-30','2026-11-03',1,today),/有效/)
})
test('today, leap days and month or year boundaries have inclusive day counts',()=>{
  for(const [start,end,days] of [['2026-11-03','2026-11-03',1],['2026-12-31','2027-01-01',2],['2028-02-28','2028-03-01',3],['2026-11-03','2026-12-02',30]]) assert.equal(newTripDateError(start,end,days,'2026-11-03'),'')
})
