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
