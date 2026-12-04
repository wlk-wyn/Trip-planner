import test from 'node:test'
import assert from 'node:assert/strict'
import { admissionLabels } from '../src/utils/admissionStatus.ts'
import { officialVisitUrl } from '../src/utils/providerContent.ts'

test('free and reservation status are independent fields', () => {
  const state = {visit_date:'2026-12-08', ticket:'free', reservation:'unverified'}
  assert.deepEqual(admissionLabels(state,state.visit_date),{ticket:'免费（常规参考）',reservation:'待核实'})
  assert.equal(admissionLabels({...state,reservation:'required'},state.visit_date).reservation,'需要（常规参考）')
})
test('missing and different-date results default to unverified', () => {
  const expected = {ticket:'待核实',reservation:'待核实'}
  assert.deepEqual(admissionLabels(undefined,'2026-12-08'),expected)
  assert.deepEqual(admissionLabels({visit_date:'2026-12-08',ticket:'free',reservation:'not_required'},'2026-12-09'),expected)
  assert.deepEqual(admissionLabels({visit_date:'2026-12-08',ticket:'no-value',reservation:'other'},'2026-12-08'),expected)
})
test('only allowlisted HTTPS official-source URLs link out', () => {
  const source='https://www.ehangzhou.gov.cn/2021-04/22/c_276895.htm'
  assert.equal(officialVisitUrl(source),source)
  assert.equal(officialVisitUrl('https://www.ehangzhou.gov.cn.example.org/page'),null)
})
