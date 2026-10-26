import test from 'node:test'
import assert from 'node:assert/strict'
import { arrangementChangedDates, editPreview } from '../src/utils/editPreview.ts'

const place = (id, name) => ({ item_id:id, poi_id:id, name, address:'address', location:{longitude:116,latitude:40},visit_duration:90,description:'说明' })
const plan = () => ({days:[{date:'2026-11-01',attractions:[place('a','景点甲'),place('b','景点乙')],meals:[{...place('m','餐厅甲'),type:'lunch'}],transportation:'步行'}, {date:'2026-11-02',attractions:[place('c','景点丙')],meals:[],transportation:'步行'}]})

test('replacement with the same visit ID still requires route optimization for that day only', () => {
  const before=plan(),after=structuredClone(before)
  after.days[0].meals[0]={...after.days[0].meals[0],poi_id:'new-poi',name:'新餐厅'}
  assert.deepEqual(arrangementChangedDates(before,after),['2026-11-01'])
  assert.deepEqual(editPreview(before,after)[0].lines,['替换餐厅：餐厅甲 → 新餐厅'])
})
test('metadata and description changes do not trigger automatic route optimization', () => {
  const before=plan(),after=structuredClone(before)
  Object.assign(after.days[0].attractions[0],{description:'新说明',image_url:'photo',rating:5})
  assert.deepEqual(arrangementChangedDates(before,after),[])
  assert.deepEqual(editPreview(before,after)[0].lines,['更新景点甲的说明'])
})
test('reorder, duration and cross-day moves are scoped to the affected dates', () => {
  const before=plan(),after=structuredClone(before)
  after.days[0].attractions.reverse()
  assert.deepEqual(editPreview(before,after)[0].lines,['调整景点顺序'])
  after.days[0].attractions[0].visit_duration=60
  assert.ok(editPreview(before,after)[0].lines.some(line=>line.includes('90 → 60')))
  after.days[1].attractions.push(after.days[0].attractions.pop())
  assert.deepEqual(arrangementChangedDates(before,after),['2026-11-01','2026-11-02'])
  assert.equal(editPreview(before,after).length,2)
})
test('reverting a draft clears its summary without modifying either plan', () => {
  const before=plan(),snapshot=JSON.stringify(before)
  assert.deepEqual(editPreview(before,structuredClone(before)),[])
  assert.deepEqual(arrangementChangedDates(null,before),[])
  assert.equal(JSON.stringify(before),snapshot)
})
