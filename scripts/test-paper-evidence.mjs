import assert from 'node:assert/strict';
import { test } from 'node:test';
import { evidenceView } from '../docs/paper-evidence.mjs';

const policy = {schemaVersion:1,mode:'PAPER_ONLY',brokerWritesAllowed:false,manualOrderSubmission:'USER_ONLY'};
const paper = {mode:'paper',updatedAt:'2026-12-02T20:00:00Z',strategies:{gap:{stats:{trades:25,pnlUsd:3.34}}}};
const confirmed = {sourceOfTruth:'ROBINHOOD_CONFIRMED_REAL_FILLS_ONLY',generatedAt:'2026-12-02T21:00:00Z',
  dataQuality:{closedStockJournalRows:1,closedRowsMissingDollarPnl:0,closedRowsNotReconciled:0},
  overall:{realizedPnlSamples:1,missingRealizedPnlSamples:0,realizedPnlDollars:-2}};
test('paper-only requires the valid central policy; dispatch cannot enable live', () => {
  assert.equal(evidenceView({policy,dispatch:{executionNeeded:true}}).orderStatus, 'No trade · Paper only');
  assert.equal(evidenceView({policy:{...policy,brokerWritesAllowed:true}}).orderStatus, 'No trade · Policy unverified');
  assert.equal(evidenceView().orderStatus, 'No trade · Policy unverified');
});
test('historical replay does not make a forward result', () => {
  const actual=evidenceView({paper});
  assert.equal(actual.replayValue,'+$3.34');
  assert.equal(actual.forwardValue,'Awaiting new sessions');
  assert.match(actual.replayDetail, /Not a forward result/);
});
test('fresh forward evidence shows benchmark, and zero can be a legitimate result', () => {
  const forwardGap={source:'FORWARD_PAPER_ONLY',updatedAt:'2026-12-03T21:00:00Z',
    summary:{sessions:1,trades:0,netPnlUsd:0,vooPnlUsd:1,cashPnlUsd:0,maxDrawdownPct:0}};
  const actual=evidenceView({paper:{...paper,forwardGap}});
  assert.equal(actual.forwardValue,'$0.00');
  assert.match(actual.forwardDetail, /VOO \+\$1\.00/);
  assert.match(actual.forwardDetail, /max drawdown/i);
  assert.equal(evidenceView({paper:{...paper,forwardGap:{...forwardGap,source:'HISTORICAL'}}}).forwardValue,'Awaiting new sessions');
});
test('broker dollar P&L is unavailable when incomplete or not confirmed', () => {
  assert.equal(evidenceView({real:confirmed}).brokerValue,'-$2.00');
  assert.equal(evidenceView({real:{...confirmed,sourceOfTruth:'PAPER'}}).brokerValue,'Unavailable');
  assert.equal(evidenceView({real:{...confirmed,overall:{...confirmed.overall,realizedPnlDollars:null}}}).brokerValue,'Unavailable');
  assert.equal(evidenceView({real:{...confirmed,dataQuality:{...confirmed.dataQuality,closedStockJournalRows:2}}}).brokerValue,'Unavailable');
});

function forwardRows(n, net, stress, voo=0) {
  let equity=100, stressEquity=100, tradeCount=0;
  const sessions=Array.from({length:n}, (_,i)=>{
    const gain=net(i), higher=stress(i);
    const trades=gain || higher ? [{netPnlUsd:gain,stressPnlUsd:higher}] : [];
    tradeCount+=trades.length;
    equity+=gain;
    stressEquity+=higher;
    return {date:new Date(Date.UTC(2026,11,3+i)).toISOString().slice(0,10),
      trades,equityUsd:equity,stressEquityUsd:stressEquity,vooEquityUsd:100+voo};
  });
  return {source:'FORWARD_PAPER_ONLY',rules:{version:'gap-v1',startingCashUsd:100,
    baseCostBpsPerSide:10,stressCostBpsPerSide:20},sessions,
    summary:{sessions:n,trades:tradeCount,netPnlUsd:equity-100,stressNetPnlUsd:stressEquity-100,
      vooPnlUsd:voo,cashPnlUsd:0}};
}
const gate = forwardGap => evidenceView({policy,paper:{...paper,forwardGap}});

test('reliability screen refuses small samples, including enough sessions but no trades', () => {
  assert.equal(gate().reliabilityLabel,'Awaiting forward data');
  assert.equal(gate(forwardRows(19,()=>1,()=>0.5)).reliabilityLabel,'Not enough evidence');
  assert.equal(gate(forwardRows(20,()=>0,()=>0)).reliabilityLabel,'Not enough evidence');
});
test('reliability screen rejects duplicate sessions and unsupported totals', () => {
  const duplicate=forwardRows(20,()=>1,()=>0.5);
  duplicate.sessions[1].date=duplicate.sessions[0].date;
  assert.equal(gate(duplicate).reliabilityLabel,'Evidence unavailable');
  const incorrect=forwardRows(20,()=>1,()=>0.5);
  incorrect.summary.stressNetPnlUsd=500;
  assert.equal(gate(incorrect).reliabilityLabel,'Evidence unavailable');
});
test('beating cash alone does not pass and neither does a single lucky day', () => {
  assert.match(gate(forwardRows(20,()=>1,()=>0.5,21)).reliabilityDetail,/did not beat both/);
  const result=gate(forwardRows(20,i=>i===0 ? 40 : -1,i=>i===0 ? 39 : -1.5));
  assert.equal(result.reliabilityLabel,'Paper screen not met');
  assert.match(result.reliabilityDetail,/removing the best day/);
});
test('a passing preliminary screen never changes order status', () => {
  const result=gate(forwardRows(20,()=>1,()=>0.5,8));
  assert.equal(result.reliabilityLabel,'Preliminary paper screen met');
  assert.equal(result.orderStatus,'No trade · Paper only');
  assert.match(result.reliabilityDetail,/not live approval/);
});

