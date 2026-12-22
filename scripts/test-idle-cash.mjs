import test from 'node:test';
import assert from 'node:assert/strict';
import {compareCash} from '../docs/idle-cash.mjs';
const scenario={cash:10,reserved:1,move:0,apy:4,days:365};
test('reserve stays outside both alternatives and a flat ETF incurs costs',()=>{
  const r=compareCash(scenario);
  assert.equal(r.spare,9);
  assert.ok(Math.abs(r.hold-.36)<1e-10);
  assert.ok(r.voo<0);
  assert.ok(Math.abs(compareCash({...scenario,move:r.breakEvenPct}).difference)<1e-10);
});
test('zero available funds and losses do not manufacture profits',()=>{
  assert.equal(compareCash({...scenario,reserved:10}).breakEvenPct,null);
  assert.equal(compareCash({...scenario,move:-100}).voo,-9);
  assert.equal(compareCash({...scenario,apy:0}).hold,0);
});
test('reject invalid amounts, horizons and returns',()=>{
  for(const patch of [{cash:NaN},{reserved:-1},{reserved:11},{cash:3.333},{move:-101},{apy:Infinity},{days:0},{days:1.1}]){
    assert.equal(compareCash({...scenario,...patch}),null);
  }
});
test('dashboard uses local inputs and clears results on invalid reserves',async t=>{
  const html=(await import('node:fs')).readFileSync(new URL('../docs/index.html',import.meta.url),'utf8');
  const inputs=Array.from(html.matchAll(/<input id="(idle-[^"]+)"[^>]+value="([^"]+)"/g),
    ([,id,value])=>({id,valueAsNumber:Number(value)}));
  assert.equal(inputs.length,5);
  let refresh;
  const output={};
  const panel={querySelectorAll:()=>inputs,querySelector:()=>output,addEventListener:(event,cb)=>{refresh=cb}};
  globalThis.document={getElementById:id=>html.includes('id="'+id+'"')?panel:null};
  t.after(()=>{delete globalThis.document});
  await import('../docs/idle-cash.mjs?test');
  assert.match(output.textContent,/VOO minus cash/);
  inputs.find(x=>x.id==='idle-reserved').valueAsNumber=99;
  refresh();
  assert.match(output.textContent,/cannot exceed/);
});
