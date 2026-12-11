import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import { evaluateOptionEntry, evaluateStockEntry, evaluateExitOrder, evaluateAccountBrakes, daysToExpiration, cashOnlyBudget, DEFAULT_LIMITS } from './account-risk-gate.mjs';

// 2026-10-29 10:30 New York (EDT) — inside the entry window.
const NOW = Date.parse('2026-10-29T14:30:00Z');

const smallAccount = (over = {}) => ({ accountValue: 64, dayStartValue: 64, peakValue: 76, cash: 64, unleveragedBuyingPower: 64, openRisk: 0, entriesToday: 0, losingExitsToday: 0, underlyingsTradedToday: [], ...over });
const bigAccount = (over = {}) => ({ accountValue: 10000, dayStartValue: 10000, peakValue: 10000, cash: 10000, unleveragedBuyingPower: 10000, openRisk: 0, entriesToday: 0, losingExitsToday: 0, underlyingsTradedToday: [], ...over });
const goodContract = (over = {}) => ({ underlying: 'SPY', kind: 'LONG_CALL', bid: 1.95, ask: 2.0, expirationDate: '2026-11-27', openInterest: 2000, volume: 800, ...over });

test('replay 2026-10-29: F 12C expiring next day is blocked', () => {
  const r = evaluateOptionEntry({ account: smallAccount(), contract: { underlying: 'F', kind: 'LONG_CALL', bid: 0.28, ask: 0.3, expirationDate: '2026-10-30', openInterest: 5000, volume: 3000 }, now: NOW });
  assert.equal(r.allowed, false);
  assert.ok(r.reasons.includes('EXPIRES_TOO_SOON'));
  assert.ok(r.reasons.includes('CONTRACT_TOO_LARGE_FOR_ACCOUNT')); // $30 premium vs $3.20 premium budget
  assert.equal(r.maxContracts, 0);
});

test('replay 2026-10-29: SOFI 18C at $0.30 is too large for a $64 account', () => {
  const r = evaluateOptionEntry({ account: smallAccount(), contract: { underlying: 'SOFI', kind: 'LONG_CALL', bid: 0.28, ask: 0.3, expirationDate: '2026-11-06', openInterest: 4000, volume: 900 }, now: NOW });
  assert.equal(r.allowed, false);
  assert.deepEqual(r.reasons, ['DRAWDOWN_LIMIT', 'CONTRACT_TOO_LARGE_FOR_ACCOUNT']);
});

test('replay 2026-10-29: AAL 13.5C at $0.14 is a lottery ticket', () => {
  const r = evaluateOptionEntry({ account: smallAccount({ accountValue: 31, cash: 31, unleveragedBuyingPower: 31, entriesToday: 1, losingExitsToday: 2, underlyingsTradedToday: ['F', 'SOFI'] }), contract: { underlying: 'AAL', kind: 'LONG_CALL', bid: 0.12, ask: 0.14, expirationDate: '2026-11-06', openInterest: 3000, volume: 500 }, now: NOW });
  assert.equal(r.allowed, false);
  for (const code of ['LOTTERY_PREMIUM', 'SPREAD_TOO_WIDE', 'DAILY_LOSS_LIMIT', 'LOSING_STREAK_PAUSE']) assert.ok(r.reasons.includes(code), code);
});

test('a liquid 29-DTE contract on a funded account is allowed and sized by % of account', () => {
  const r = evaluateOptionEntry({ account: bigAccount(), contract: goodContract(), now: NOW });
  assert.equal(r.allowed, true, r.reasons.join());
  assert.equal(r.maxContracts, 1); // aggregate 2% cap = $200 / $200
});

test('open risk room shrinks contract count', () => {
  const r = evaluateOptionEntry({ account: bigAccount({ openRisk: 40 }), contract: goodContract({ bid: 0.77, ask: 0.8 }), now: NOW });
  assert.equal(r.allowed, true);
  assert.equal(r.maxContracts, 2); // (200 - 40) / 80
  const full = evaluateOptionEntry({ account: bigAccount({ openRisk: 190 }), contract: goodContract(), now: NOW });
  assert.equal(full.allowed, false);
  assert.ok(full.reasons.includes('TOTAL_OPEN_RISK_LIMIT'));
});

test('daily loss and drawdown brakes scale with account size', () => {
  assert.ok(evaluateAccountBrakes(bigAccount({ accountValue: 9900 }), DEFAULT_LIMITS, NOW).reasons.includes('DAILY_LOSS_LIMIT'));
  assert.equal(evaluateAccountBrakes(bigAccount({ accountValue: 9950 }), DEFAULT_LIMITS, NOW).allowed, true);
  const dd = evaluateAccountBrakes(bigAccount({ peakValue: 10600 }), DEFAULT_LIMITS, NOW);
  assert.ok(dd.reasons.includes('DRAWDOWN_LIMIT'));
});

test('no same-day re-entry, entry caps, and the entry window', () => {
  assert.ok(evaluateOptionEntry({ account: bigAccount({ underlyingsTradedToday: ['spy'] }), contract: goodContract(), now: NOW }).reasons.includes('SAME_DAY_REENTRY'));
  assert.ok(evaluateOptionEntry({ account: bigAccount({ entriesToday: 2 }), contract: goodContract(), now: NOW }).reasons.includes('DAILY_ENTRY_LIMIT'));
  assert.ok(evaluateOptionEntry({ account: bigAccount(), contract: goodContract(), now: Date.parse('2026-10-29T13:35:00Z') }).reasons.includes('OUTSIDE_ENTRY_WINDOW'));
  assert.ok(evaluateOptionEntry({ account: bigAccount(), contract: goodContract(), now: Date.parse('2026-10-29T19:30:00Z') }).reasons.includes('OUTSIDE_ENTRY_WINDOW'));
});

test('missing inputs fail closed', () => {
  const r = evaluateOptionEntry({ account: {}, contract: {}, now: NOW });
  assert.equal(r.allowed, false);
  assert.ok(r.reasons.includes('ACCOUNT_VALUES_UNVERIFIED'));
  const r2 = evaluateOptionEntry({ account: bigAccount({ underlyingsTradedToday: undefined }), contract: goodContract(), now: NOW });
  assert.ok(r2.reasons.includes('TODAY_TRADES_UNVERIFIED'));
});

test('stock entries need a stop and are sized by 0.5% risk', () => {
  const r = evaluateStockEntry({ account: bigAccount(), order: { symbol: 'AAPL', entryPrice: 200, stopPrice: 194 }, now: NOW });
  assert.equal(r.allowed, true, r.reasons.join());
  assert.equal(r.maxShares, 8.3333); // $50 / $6, rounded down
  assert.ok(evaluateStockEntry({ account: bigAccount(), order: { symbol: 'AAPL', entryPrice: 200 }, now: NOW }).reasons.includes('STOP_REQUIRED_BELOW_ENTRY'));
  // Small accounts can still buy a fractional, defined-risk stock position.
  const small = evaluateStockEntry({ account: smallAccount({ accountValue: 25, dayStartValue: 25, peakValue: 25, cash: 25, unleveragedBuyingPower: 25 }), order: { symbol: 'F', entryPrice: 12.5, stopPrice: 12 }, now: NOW });
  assert.equal(small.allowed, true, small.reasons.join());
  assert.equal(small.maxShares, 0.25); // $0.125 / $0.50
});

test('option exits must be limit orders, never stop-market', () => {
  assert.equal(evaluateExitOrder({ assetClass: 'option', type: 'limit', limitPrice: 0.25, bid: 0.24 }).allowed, true);
  const sm = evaluateExitOrder({ assetClass: 'option', type: 'market', trigger: 'stop' });
  assert.equal(sm.allowed, false);
  assert.ok(sm.reasons.includes('NO_STOP_MARKET_ON_OPTIONS'));
  assert.equal(evaluateExitOrder({ assetClass: 'stock', type: 'market' }).allowed, true);
});

test('days to expiration uses the New York calendar day', () => {
  assert.equal(daysToExpiration('2026-10-30', NOW), 1);
  assert.equal(daysToExpiration('2026-11-06', NOW), 8);
  assert.ok(Number.isNaN(daysToExpiration('soon', NOW)));
});

test('daily loss cap shrinks to 5% of equity on small accounts', async () => {
  const { effectiveDailyLossLimitCents } = await import('./daily-loss-guard.mjs');
  assert.equal(effectiveDailyLossLimitCents(6400, 8000), 320); // $64 account -> $3.20, not $80
  assert.equal(effectiveDailyLossLimitCents(1000000, 8000), 8000); // fixed cap still binds on big accounts
  assert.equal(effectiveDailyLossLimitCents(undefined, 8000), null);
  for(const equity of [null,0,-1,NaN,Infinity]) assert.equal(effectiveDailyLossLimitCents(equity,8000),null);
  assert.equal(effectiveDailyLossLimitCents(6400,8000,10),null);
});

test('risk limits may be tightened but never weakened or disabled',()=>{
  for(const limits of [{maxOptionPremiumPctOfAccount:100},{maxDailyLossPctOfDayStart:NaN},{minOptionDte:0},{maxTotalOpenRiskPctOfAccount:undefined},{allowSameDayReentrySameUnderlying:true},{typo:1}]) {
    assert.equal(evaluateOptionEntry({account:bigAccount(),contract:goodContract(),limits,now:NOW}).allowed,false);
    assert.equal(evaluateStockEntry({account:bigAccount(),order:{symbol:'AAPL',entryPrice:200,stopPrice:194},limits,now:NOW}).allowed,false);
  }
  const reduced=evaluateOptionEntry({account:bigAccount(),contract:goodContract(),limits:{maxOptionPremiumPctOfAccount:2},now:NOW});
  assert.equal(reduced.allowed,true);assert.equal(reduced.maxContracts,1);
});

test('missing trade counters, invalid dates, symbols and clocks fail closed',()=>{
  assert.equal(evaluateAccountBrakes(bigAccount({entriesToday:undefined}),DEFAULT_LIMITS,NOW).allowed,false);
  assert.equal(evaluateAccountBrakes(bigAccount({losingExitsToday:undefined}),DEFAULT_LIMITS,NOW).allowed,false);
  assert.equal(evaluateOptionEntry({account:bigAccount(),contract:goodContract({underlying:''}),now:NOW}).allowed,false);
  assert.equal(evaluateOptionEntry({account:bigAccount(),contract:goodContract(),now:NaN}).allowed,false);
  assert.ok(Number.isNaN(daysToExpiration('2026-02-30',NOW)));
  assert.equal(evaluateStockEntry({account:bigAccount(),order:{entryPrice:200,stopPrice:194},now:NOW}).allowed,false);
});

test('stock size shrinks to remaining aggregate risk capacity',()=>{
  const r=evaluateStockEntry({account:bigAccount({openRisk:190}),order:{symbol:'AAPL',entryPrice:200,stopPrice:194},now:NOW});
  assert.equal(r.allowed,true,r.reasons.join());
  assert.ok(r.maxShares>0&&r.maxShares*6<=10);
  const unknown=evaluateStockEntry({account:bigAccount({openRisk:undefined}),order:{symbol:'AAPL',entryPrice:200,stopPrice:194},now:NOW});
  assert.equal(unknown.allowed,false);assert.ok(unknown.reasons.includes('OPEN_RISK_UNVERIFIED'));
});

test('risk CLI runs on Windows paths and returns a blocked decision for missing account data',()=>{
  const run=spawnSync(process.execPath,[fileURLToPath(new URL('./account-risk-gate.mjs',import.meta.url)),'entry',JSON.stringify({order:{symbol:'ABC',entryPrice:100,stopPrice:95}})],{encoding:'utf8'});
  assert.equal(run.status,2,run.stderr);
  assert.equal(JSON.parse(run.stdout).allowed,false);
});

test('strict cash-only rule rejects missing unleveraged balance, including margin accounts', () => {
  const unverified = bigAccount({ unleveragedBuyingPower: undefined, cash: 10000 });
  const option = evaluateOptionEntry({ account: unverified, contract: goodContract(), now: NOW });
  const stock = evaluateStockEntry({ account: unverified, order: { symbol: 'AAPL', entryPrice: 200, stopPrice: 194 }, now: NOW });
  assert.equal(option.allowed, false);
  assert.equal(stock.allowed, false);
  assert.ok(option.reasons.includes('UNLEVERAGED_FUNDS_UNVERIFIED'));
  assert.ok(stock.reasons.includes('UNLEVERAGED_FUNDS_UNVERIFIED'));
});

test('margin borrowing capacity cannot fund stock or options entries', () => {
  const marginAccount = bigAccount({ accountValue: 10000, cash: 10000, unleveragedBuyingPower: 18, buyingPower: 20000 });
  const options = evaluateOptionEntry({ account: marginAccount, contract: goodContract(), now: NOW });
  assert.equal(options.allowed, false);
  assert.equal(options.maxContracts, 0);
  const stock = evaluateStockEntry({ account: marginAccount, order: { symbol: 'AAPL', entryPrice: 200, stopPrice: 194 }, now: NOW });
  assert.equal(stock.allowed, true);
  assert.ok(stock.maxShares * 200 <= 18);
  assert.deepEqual(cashOnlyBudget(marginAccount), { verified: true, available: 18, reason: null });
});

test('verified unleveraged funds cap size even if displayed cash is larger', () => {
  const acct = bigAccount({ cash: 10000, unleveragedBuyingPower: 250, buyingPower: 30000 });
  const option = evaluateOptionEntry({ account: acct, contract: goodContract(), now: NOW });
  assert.equal(option.allowed, true);
  assert.equal(option.maxContracts, 1);
  assert.ok(evaluateStockEntry({ account: acct, order: { symbol: 'AAPL', entryPrice: 200, stopPrice: 194 }, now: NOW }).maxShares <= 1.25);
});

test('new risk ceilings cannot be restored by callers',()=>{
  for(const limits of [{maxStockRiskPctOfAccount:2},{maxTotalOpenRiskPctOfAccount:30},{maxDailyLossPctOfDayStart:5},{maxDrawdownPctFromPeak:25},{maxOptionPremiumPctOfAccount:15}]) {
    assert.equal(evaluateStockEntry({account:bigAccount(),order:{symbol:'AAPL',entryPrice:200,stopPrice:194},limits,now:NOW}).allowed,false);
  }
});
