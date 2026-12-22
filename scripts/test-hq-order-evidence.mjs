import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { evidencePanel, gateAt, optionsSetting, snapshotTime } from '../docs/hq-evidence.mjs';

const when = '2026-12-17T14:30:00.150123Z';
const now = Date.parse(when);
const gate = {
  generatedAt: when, freshUntil: '2026-12-17T15:15:00Z',
  needed: false, callClaude: false, reasons: [],
  lastCallAt: '2026-12-16T20:50:30Z',
  lastCallReasons: ['Dip holding: verify broker position, open orders and protective exits',
    'options desk: dip signal on TEST', 'Dip desk: sell ETF (stop)']
};
const health = {
  generatedAt: when, status: 'DEGRADED', newRiskPermission: 'BLOCKED',
  freshness: { signalAgeMinutes: 19 }, freshnessMaximumAgeMinutes: { signalAgeMinutes: 20 }
};
const requested = { ...gate, needed: true, callClaude: true, reasons: gate.lastCallReasons, lastCallAt: when };

function unverified(html) {
  assert.match(html, /<dt>Order submitted<\/dt><dd[^>]*>Not verified<\/dd>/);
  assert.match(html, /<dt>Filled<\/dt><dd[^>]*>Not verified<\/dd>/);
}

test('a blocked Teststock snapshot and enabled ClaudeBot source are separate from a prior request', () => {
  const html = evidencePanel({ gate, health, obc: { enabled: true } }, now);
  assert.match(html, /Teststock · New risk[\s\S]*Blocked/);
  assert.match(html, /ClaudeBot · Options setting[\s\S]*Enabled/);
  assert.match(html, /ClaudeBot · Gate check[\s\S]*No check requested/);
  assert.match(html, /Signal<\/dt><dd>None reported/);
  assert.match(html, /Previous request: 2026-12-16 20:50 UTC · Options dip · ETF exit/);
  assert.match(html, /Snapshot: 2026-12-17 14:30 UTC/);
  assert.match(html, /Expires: 2026-12-17 15:15 UTC/);
  unverified(html);
});

test('even an explicit signal and requested review do not confirm a run, submission or fill', () => {
  const html = evidencePanel({
    health, gate: { ...requested, orderSubmitted: true, filled: true },
    bled: { mode: 'live', trades: [{ mode: 'live', pnlUsd: 50 }] },
    privateBroker: { positionsCount: 1, realizedPnlUsd: 50 }, obc: { enabled: true }
  }, now);
  assert.match(html, /Signal<\/dt><dd>Options dip · ETF exit/);
  assert.match(html, /Check requested/);
  assert.doesNotMatch(html, /Previous request/);
  unverified(html);
});

test('reconciliation checks, check failures and suppressed repeated requests are not fresh orders', () => {
  const review = { ...gate, needed: true, reasons: ['Dip holding: verify broker position',
    'options signal check failed (timeout); full run checks live', '<img src=x> FILLED'] };
  assert.equal(gateAt(review, now).checks, 'Check flagged, no new request');
  assert.equal(gateAt(review, now).signal, 'Check only');
  const html = evidencePanel({ gate: review }, now);
  assert.doesNotMatch(html, /<img|FILLED/);
  unverified(html);
});

test('expired, missing, malformed, contradictory and future-dated gates fail closed', () => {
  for (const bad of [undefined, {}, { ...requested, freshUntil: when },
    { ...requested, generatedAt: '2026-12-17T14:31:00Z' }, { ...requested, freshUntil: null },
    { ...requested, reasons: {} }, { ...requested, needed: false }, { ...requested, callClaude: 'true' }]) {
    assert.equal(gateAt(bad, now).signal, 'Not verified');
    unverified(evidencePanel({ gate: bad }, now));
  }
  assert.equal(gateAt(requested, Date.parse(requested.freshUntil)).freshness, 'Stale');
  assert.equal(optionsSetting({ enabled: 'false' }), 'Not verified');
  assert.equal(optionsSetting({ enabled: false }), 'Disabled');
  for (const bad of [0, 'invalid', '2026-12-17', '2026-02-31T15:00:00Z']) {
    assert.equal(snapshotTime(bad), 'Not verified');
  }
});

test('health input age includes time elapsed since the snapshot; stale data cannot suggest permission', () => {
  const allowed = { ...health, status: 'OK', newRiskPermission: 'ALLOWED' };
  assert.match(evidencePanel({ health: allowed }, now), /Inputs within age limits/);
  const stale = evidencePanel({ health: allowed }, now + 61000);
  assert.match(stale, /Stale inputs/);
  assert.doesNotMatch(stale, /Allowed/);
  assert.match(evidencePanel({ health }, now + 61000), /Blocked<\/strong> · Stale inputs/);
  assert.doesNotMatch(evidencePanel({ health: { ...allowed, freshness: {} } }, now), /Allowed/);
  assert.doesNotMatch(evidencePanel({ health: allowed }, now - 1), /Allowed/);
});

test('the public HQ renders evidence even without a ledger and never requests a private summary', () => {
  const script = readFileSync(new URL('../docs/hq.js', import.meta.url), 'utf8');
  const index = readFileSync(new URL('../docs/index.html', import.meta.url), 'utf8');
  assert.match(index, /<script type="module" src="hq\.js\?v=/);
  assert.match(script, /evidencePanel\(D\)[\s\S]*if \(!D\.dled\)[\s\S]*el\.innerHTML = evidence/);
  assert.match(script, /credentials: 'omit'/);
  assert.doesNotMatch(script, /\/api\/broker|credentials: 'include'|Real money so far|live by your order|sells at the next check|Take-profit order rests/);
});
