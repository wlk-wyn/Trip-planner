import test from 'node:test'
import assert from 'node:assert/strict'
import { latencyRows, recordLatency } from '../src/utils/latency.ts'

test('latency separates actions, ignores invalid measurements and limits retention', () => {
  const store = new Map()
  globalThis.sessionStorage = {getItem:k => store.get(k), setItem:(k,v) => store.set(k,v)}
  for (let n=1; n<=19; n++) recordLatency('chat',n)
  recordLatency('chat',-1)
  recordLatency('chat',NaN)
  assert.equal(latencyRows()[2].p95,undefined)
  recordLatency('chat',20)
  assert.deepEqual(latencyRows()[2], {label:'助手回复或方案',count:20,last:20,median:10.5,p95:19})
  for (let n=0; n<201; n++) recordLatency('cached',12)
  assert.equal(latencyRows()[2].count,0)
  assert.equal(latencyRows()[4].count,200)
  delete globalThis.sessionStorage
  assert.doesNotThrow(() => recordLatency('chat',30))
})
