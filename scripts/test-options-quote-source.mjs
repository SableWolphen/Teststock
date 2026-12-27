import test from 'node:test';
import assert from 'node:assert/strict';
import {createOptionQuoteSource} from './options-quote-source.mjs';
const actualFeed=url=>new URL(url).searchParams.get('feed');
test('auto uses OPRA if available, including cached results',async()=>{
 const calls=[];const source=createOptionQuoteSource({get:async u=>{calls.push(actualFeed(u));return {snapshots:{}}}});
 assert.equal((await source.chain('SPY')).feed,'opra');
 assert.equal((await source.chain('SPY')).feed,'opra');assert.deepEqual(calls,['opra']);
 assert.deepEqual(source.status(),{requestedMode:'auto',lastSuccessfulFeed:'opra',opraDenied:false});
});
test('auto falls back only on entitlement denial and labels indicative accurately',async()=>{
 const calls=[];let notices=0;const source=createOptionQuoteSource({get:async u=>{const f=actualFeed(u);calls.push(f);if(f==='opra')throw Object.assign(Error('Forbidden'),{status:403});return {snapshots:{}}},onFallback:()=>notices++});
 assert.equal((await source.chain('SPY')).feed,'indicative');assert.equal((await source.chain('QQQ')).feed,'indicative');assert.deepEqual(calls,['opra','indicative','indicative']);assert.equal(notices,1);assert.equal(source.status().opraDenied,true);
});
test('network and rate-limit errors cannot silently change the feed',async()=>{
 for (const status of [401,429,500,undefined]) {
 const calls=[];const source=createOptionQuoteSource({get:async u=>{calls.push(actualFeed(u));throw Object.assign(Error('error'),{status})}});
 await assert.rejects(source.chain('SPY'));assert.deepEqual(calls,['opra']);assert.equal(source.status().lastSuccessfulFeed,null);
 }
});
test('explicit OPRA never falls back and indicative never pretends to be OPRA',async()=>{
 const opra=createOptionQuoteSource({mode:'opra',get:async()=>{throw Object.assign(Error('denied'),{status:403})}});await assert.rejects(opra.chain('SPY'));assert.equal(opra.status().lastSuccessfulFeed,null);
 const indi=createOptionQuoteSource({mode:'indicative',get:async()=>({snapshots:{}})});assert.equal((await indi.chain('SPY')).feed,'indicative');
});

test('exact quotes use one symbol request, preserving the selected feed',async()=>{
 const urls=[];const source=createOptionQuoteSource({get:async u=>{urls.push(new URL(u));return {snapshots:{}}}});
 const a='ABC270115C00010000',b='XYZ270115P00020000';
 assert.equal((await source.contracts([a,b,a])).feed,'opra');
 assert.equal(urls.length,1);assert.equal(urls[0].pathname,'/v1beta1/options/snapshots');
 assert.equal(urls[0].searchParams.get('symbols'),a+','+b);
 await assert.rejects(source.contracts(Array(101).fill(a)));
 await assert.rejects(source.contracts([]));
});
