import test from 'node:test'
import assert from 'node:assert/strict'
import { visibleResource } from '../src/utils/visibleResource.ts'

const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return {promise,resolve,reject}}

test('hidden containers do not request a resource, visible calls share one pending request',async()=>{
  let visible=false,calls=0
  const done=deferred(),applied=[]
  const resource=visibleResource(()=>visible,()=>{calls++;return done.promise},value=>applied.push(value))
  await resource.request();assert.equal(calls,0)
  visible=true
  const first=resource.request(),second=resource.request()
  assert.equal(first,second)
  await Promise.resolve();assert.equal(calls,1)
  done.resolve('SDK');await first
  assert.deepEqual(applied,['SDK'])
})

test('closing during loading does not construct a hidden renderer and reopening can try again',async()=>{
  let visible=true,calls=0
  const firstLoad=deferred(),applied=[]
  const resource=visibleResource(()=>visible,()=>++calls===1?firstLoad.promise:Promise.resolve('reopened'),value=>applied.push(value))
  const pending=resource.request();await Promise.resolve();visible=false;firstLoad.resolve('hidden');await pending
  assert.deepEqual(applied,[])
  visible=true;await resource.request()
  assert.deepEqual(applied,['reopened'])
})

test('leaving the page fences late initialization and all subsequent requests',async()=>{
  let calls=0
  const done=deferred(),applied=[]
  const resource=visibleResource(()=>true,()=>{calls++;return done.promise},value=>applied.push(value))
  const pending=resource.request();await Promise.resolve();resource.dispose()
  done.resolve('late');await pending;await resource.request()
  assert.deepEqual(applied,[]);assert.equal(calls,1)
})

test('failed resource requests release the shared operation so a manual retry works',async()=>{
  let calls=0
  const applied=[]
  const resource=visibleResource(()=>true,async()=>{if(++calls===1)throw Error('offline');return 'retry'},value=>applied.push(value))
  await assert.rejects(resource.request(),/offline/)
  await resource.request()
  assert.equal(calls,2);assert.deepEqual(applied,['retry'])
})

test('disposal before the queued load starts prevents the request itself',async()=>{
  let calls=0
  const resource=visibleResource(()=>true,async()=>{calls++;return 'unneeded'},()=>assert.fail('must not initialize'))
  const pending=resource.request();resource.dispose();await pending
  assert.equal(calls,0)
})
