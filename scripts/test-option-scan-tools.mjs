import test from 'node:test';
import assert from 'node:assert/strict';
import {pacedGet,paperList,affordable} from './option-scan-tools.mjs';
test('affordable paper contract survives ranking below public top 15',()=>{
 const cheap={ask:.20,bid:.19};
 const rows=[...Array(15).fill({ask:.8,bid:.79}),cheap];
 assert.deepEqual(paperList(rows),[cheap]);assert.equal(rows.length,16);
 for(const bid of [0,.10,.21,NaN])assert.equal(affordable({bid,ask:.20}),false);
});
test('bounded retries respect provider cooldown',async()=>{
 let now=0;const calls=[];
 const get=pacedGet({},{clock:()=>now,sleep:async ms=>{now+=ms},send:async()=>{calls.push(now);return calls.length===1?{status:429,headers:{get:()=>'7'}}:{ok:true,json:()=>42}}});
 assert.equal(await get('test'),42);assert.deepEqual(calls,[0,7000]);
 await get('test');assert.ok(calls[2]>=7360);
});
test('no retry on authentication failure, bounded rate-limit retries',async()=>{
 for(const status of [401,429]){
 let now=0,n=0;const get=pacedGet({},{clock:()=>now,sleep:async ms=>{now+=ms},send:async()=>{n++;return {status,headers:{get:()=>null}}}});
 await assert.rejects(get('test'));assert.equal(n,status===401?1:3);
 }
});