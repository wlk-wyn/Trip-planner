import test from 'node:test'
import assert from 'node:assert/strict'
import { durationText, tokensText, phaseRows } from '../src/utils/runSummary.ts'

test('duration does not turn unknown or invalid observations into zero', () => {
  for (const value of [null, undefined, NaN, Infinity, -1]) assert.equal(durationText(value), '未知')
  assert.equal(durationText(0), '0 秒')
  assert.equal(durationText(0.02), '< 0.1 秒')
})
test('partial token reports show the known subtotal and reporting coverage', () => {
  assert.equal(tokensText(null, 0, 0, 1), '未回传')
  assert.equal(tokensText(0, 0, 1, 1), '0')
  assert.equal(tokensText(null, 12, 1, 2), '已回传 12（1/2 次）')
})
test('only supported stages appear, in itinerary order, without inventing missing stages', () => {
  assert.deepEqual(phaseRows({phases:{saving:0.2, planning:3, arbitrary:100}}), [
    {label:'安排行程与核实路线',value:'3 秒'}, {label:'保存结果',value:'0.2 秒'},
  ])
})
