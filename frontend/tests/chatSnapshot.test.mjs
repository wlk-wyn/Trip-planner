import test from 'node:test'
import assert from 'node:assert/strict'
import { chatSnapshot } from '../src/utils/chatSnapshot.ts'

test('use only a fresh complete response matching the submitted prompt and trip', () => {
  const result = {id:'a', version:4, request:{}, plan:{days:[{}]}, chat:[
    ...Array(20).fill({role:'assistant',content:'earlier'}),
    {role:'user', content:'time?'}, {role:'assistant',content:'09:00'}
  ]}
  const read = data => chatSnapshot(data,'a',4,'time?')
  assert.equal(read(result).chat.length,20)
  assert.equal(result.chat.length,22)
  assert.equal(read({...result,version:5}).version,5)
  for (const patch of [{version:3},{version:6},{id:'b'},{chat:[]},{plan:null},{request:null}]) {
    assert.equal(read({...result,...patch}),null)
  }
  assert.equal(chatSnapshot(result,'a',4,'change'),null)
})
