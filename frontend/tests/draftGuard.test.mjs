import test from 'node:test'
import assert from 'node:assert/strict'
import { createRenderer, h, nextTick, ref } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { useDraftGuard } from '../src/utils/draftGuard.ts'

// A real RouterView/guard lifecycle in a tiny in-memory renderer. No browser, API or user data.
async function page(active=false,saving=false) {
  const previous=globalThis.window
  const events=new EventTarget()
  globalThis.window=events
  const dirty=ref(active),busy=ref(saving)
  let guard
  const node=()=>({children:[],parent:null})
  const renderer=createRenderer({
    createElement:node,createText:node,createComment:node,setText(){},setElementText(){},patchProp(){},
    insert(child,parent){child.parent=parent;parent.children.push(child)},
    remove(child){const p=child.parent;if(p)p.children=p.children.filter(c=>c!==child)},
    parentNode:child=>child.parent,nextSibling:()=>null,
  })
  const router=createRouter({history:createMemoryHistory(),routes:[
    {path:'/edit',component:{setup(){guard=useDraftGuard(dirty,busy);return()=>h('div')}}},
    {path:'/',component:{render:()=>h('div')}},
  ]})
  const app=renderer.createApp({render:()=>h(RouterView)}).use(router)
  await router.push('/edit');await router.isReady();app.mount(node());await nextTick()
  return {router,dirty,busy,get guard(){return guard},
    unload(){const event=new Event('beforeunload',{cancelable:true});events.dispatchEvent(event);return event.defaultPrevented},
    close(){app.unmount();globalThis.window=previous},
  }
}
const guardReady=()=>new Promise(resolve=>setImmediate(resolve))

test('reading and reverted work navigate normally and do not block native unload',async()=>{
  const p=await page()
  try {
    assert.equal(p.unload(),false)
    p.dirty.value=true;assert.equal(p.unload(),true)
    p.dirty.value=false;assert.equal(p.unload(),false)
    await p.router.push('/')
    assert.equal(p.router.currentRoute.value.path,'/')
  } finally {p.close()}
})

test('continue editing rejects navigation and retains unload protection; explicit discard allows it',async()=>{
  const p=await page(true)
  try {
    let pending=p.router.push('/');await guardReady()
    assert.equal(p.guard.open.value,true)
    p.guard.stay();await pending
    assert.equal(p.router.currentRoute.value.path,'/edit')
    assert.equal(p.dirty.value,true);assert.equal(p.unload(),true)
    pending=p.router.push('/');await guardReady()
    p.guard.leave();await pending;await nextTick()
    assert.equal(p.router.currentRoute.value.path,'/')
    assert.equal(p.unload(),false)
  } finally {p.close()}
})

test('saving cannot be abandoned and a completed save closes a pending prompt safely',async()=>{
  const p=await page(true,true)
  try {
    const pending=p.router.push('/');await guardReady()
    p.guard.leave();await nextTick()
    assert.equal(p.guard.open.value,true)
    assert.equal(p.router.currentRoute.value.path,'/edit')
    p.busy.value=false;p.dirty.value=false;await pending
    assert.equal(p.guard.open.value,false)
    assert.equal(p.router.currentRoute.value.path,'/edit')
    assert.equal(p.unload(),false)
  } finally {p.close()}
})

test('overlapping navigation attempts share one decision and do not leave promises hanging',async()=>{
  const p=await page(true)
  try {
    const first=p.router.push('/');await guardReady()
    const second=p.router.push('/');await guardReady()
    assert.equal(p.guard.open.value,true)
    p.guard.stay();await Promise.all([first,second])
    assert.equal(p.router.currentRoute.value.path,'/edit')
    assert.equal(p.guard.open.value,false)
  } finally {p.close()}
})
