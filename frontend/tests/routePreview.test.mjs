import test from 'node:test'
import assert from 'node:assert/strict'
import { previewDays, previewStatus, stopDetail, legDetail } from '../src/utils/routePreview.ts'

test('retain date identities across streaming gaps and older snapshots', () => {
  const preview = { date:'2027-01-01', stops:['西湖'], later_days:[{date:'2027-01-03', number:3, stops:['公园']}] }
  const rows = previewDays(preview)
  assert.deepEqual(rows.map(d => d.number), [1,3])
  assert.equal(previewStatus(rows[1]), '景点初稿')
  assert.equal(stopDetail(rows[0], 0), '')
  assert.equal(preview.number, undefined)
})

test('show verified zero, missing legs and real stop durations separately', () => {
  const day = {phase:'routing', stops:['住宿','早餐','公园'], kinds:['hotel','meal','attraction'],
    stay_minutes:[0,30,90], travel_minutes:[0,null], modes:['walking',null]}
  assert.equal(previewStatus(day), '交通已查 1/2 段')
  assert.equal(legDetail(day,0), '步行 0 分钟')
  assert.equal(legDetail(day,1), '正在查交通…')
  assert.equal(stopDetail(day,1), '用餐 30 分钟')
  assert.equal(stopDetail(day,2), '游览 90 分钟')
  assert.equal(legDetail({...day,phase:'scheduled'},1),'交通待核实')
  assert.match(previewStatus({...day,status:'conflict'}),/冲突/)
})
