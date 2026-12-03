import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import test from 'node:test';
import {loadExecutionSafetyMode} from './execution-safety-mode.mjs';
import {reviewManualCashBuy} from './manual-cash-review.mjs';

test('checked-in policy permits no broker mutation; malformed, live or missing policy fails closed',()=>{
  assert.deepEqual(loadExecutionSafetyMode(),{valid:true,mode:'PAPER_ONLY',brokerWritesAllowed:false,manualOrderSubmission:'USER_ONLY'});
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'teststock-paper-'));
  try {
    const file=path.join(dir,'policy.json');
    assert.equal(loadExecutionSafetyMode(file).valid,false);
    for (const payload of ['{', '{"schemaVersion":1,"mode":"LIVE","brokerWritesAllowed":true}']) {
      fs.writeFileSync(file,payload);
      assert.equal(loadExecutionSafetyMode(file).valid,false);
      assert.equal(loadExecutionSafetyMode(file).brokerWritesAllowed,false);
    }
  } finally { fs.rmSync(dir,{recursive:true,force:true}); }
});

test('paper executor never writes; env overrides and probe combinations cannot enable live',()=>{
  const executor='scripts/chatgpt-executor.mjs';
  const env={...process.env,OPENAI_API_KEY:'',ROBINHOOD_MCP_OAUTH_TOKEN:'',TESTSTOCK_LIVE_TRADING:'I_UNDERSTAND_REAL_ORDERS'};
  const paper=spawnSync(process.execPath,[executor],{encoding:'utf8',env:{...env,TESTSTOCK_EXECUTION_MODE:'paper'}});
  assert.equal(paper.status,0,paper.stderr);
  assert.equal(JSON.parse(paper.stdout).broker_write,false);
  for (const flag of [[],['--probe'],['--mcp-probe']]) {
    const live=spawnSync(process.execPath,[executor,...flag],{encoding:'utf8',env:{...env,TESTSTOCK_EXECUTION_MODE:'live'}});
    assert.equal(live.status,1);
    assert.match(JSON.parse(live.stdout).error,/LIVE_DISABLED/);
  }
  assert.doesNotMatch(fs.readFileSync(executor,'utf8'),/\b(?:place|cancel|replace|exercise)_(?:equity|option|crypto)_order\b/);
});

test('ClaudeBot governor denies buys and sells under the same shared policy',()=>{
  const python=process.env.PYTHON || (process.platform==='win32'?'python':'python3');
  for (const side of ['buy','sell']) {
    const result=spawnSync(python,['claudebot/governor.py','check',JSON.stringify({desk:'dip',side,symbol:'VOO'})],{encoding:'utf8'});
    assert.ifError(result.error);
    assert.equal(result.status,1,`${python} unexpected status: ${result.stderr || result.stdout || '(no output)'}`);
    assert.ok(result.stdout?.trim(),`${python} returned no governor JSON: ${result.stderr || '(no stderr)'}`);
    assert.equal(JSON.parse(result.stdout).allow,false);
    assert.match(result.stdout,/PAPER_ONLY/);
  }
});

test('manual sizing is cash-only, fresh, fail-closed, and never submits an order',()=>{
  const now=Date.parse('2026-12-03T15:00:00Z');
  const input={assetClass:'EQUITY',symbol:'VOO',unleveragedBuyingPowerCents:900,
    reservedCashNotReflectedCents:100,maximumOrderCostCents:790,feeEstimateCents:10,
    balanceConfirmedByUser:true,observedAt:'2026-12-03T14:59:40Z'};
  const pass=reviewManualCashBuy(input,now);
  assert.equal(pass.status,'CASH_CHECK_PASSES_ONLY');
  assert.equal(pass.submission,'USER_ONLY');
  assert.equal(pass.brokerWrite,false);
  for (const patch of [{feeEstimateCents:11},{balanceConfirmedByUser:false},{assetClass:'OPTION'},
    {unleveragedBuyingPowerCents:undefined},{reservedCashNotReflectedCents:-1},{observedAt:'2026-12-03T14:56:00Z'},
    {observedAt:'2026-12-03T15:01:00Z'}]) assert.equal(reviewManualCashBuy({...input,...patch},now).status,'NO_TRADE');
});
