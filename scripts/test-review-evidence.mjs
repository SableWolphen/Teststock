import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileTime, paperReplay, monthlyReview } from '../docs/review-evidence.mjs';

const now = Date.parse('2026-12-04T01:00:00Z');
const day = ['2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03'];
function trade(i, symbol, exit) {
  const pnlUsd = Math.round(25000 * (exit / 100 * 0.9997 / 1.0003 - 1)) / 1000;
  return { day: day[i], symbol, entryT: day[i] + 'T15:00:00Z', entry: 100, exit, pnlUsd };
}
function fixture(trades = [trade(0, 'ABC', 102), trade(0, 'DEF', 102), trade(1, 'ABC', 99)]) {
  const stats = { trades: trades.length, wins: trades.filter(t => t.pnlUsd > 0).length,
    pnlUsd: Number(trades.reduce((a, t) => a + t.pnlUsd, 0).toFixed(2)) };
  return {
    schemaVersion: 1, positionUsd: 25, mode: 'paper', updatedAt: '2026-12-03T21:00:00.123456Z',
    days: [...day], strategies: { x: { name: 'Example', days: [...day], trades, stats } },
    leaderboard: [{ id: 'x', name: 'Example', ...stats }],
  };
}

test('use active dates, remove every trade on the best date, and stress both sides independently', () => {
  const data = fixture(), before = structuredClone(data);
  const [row] = paperReplay(data, now).rows;
  assert.equal(row.active, 2);
  assert.equal(row.days, 4);
  assert.equal(row.bestDay, day[0]);
  assert.equal(row.totalUsd, 0.705);
  assert.equal(row.withoutBest, -0.265);
  assert.deepEqual(row.months['2026-11'], { trades: 2, wins: 2, pnlUsd: 0.97 });
  assert.ok(Math.abs(row.stressed - 25 * (303 * 0.998 / 100.2 - 3)) < 1e-10);
  assert.deepEqual(data, before);
});

test('separate an actual zero from missing evidence; no leave-one-day result from one date', () => {
  const [none] = paperReplay(fixture([]), now).rows;
  assert.equal(none.totalUsd, null);
  assert.equal(none.stressed, null);
  const [one] = paperReplay(fixture([trade(0, 'ABC', 100.06)]), now).rows;
  assert.equal(one.totalUsd, 0);
  assert.equal(one.withoutBest, null);
  assert.ok(one.stressed < 0);
});

test('invalid or mixed provenance, duplicate and partial replays do not produce scores', () => {
  const changes = [
    d => { d.mode = 'live'; }, d => { d.positionUsd = 50; }, d => { d.days.push(day[0]); },
    d => { d.days[0] = '2026-11-31'; }, d => { d.strategies.x.days.shift(); },
    d => { d.strategies.x.stats.trades++; }, d => { d.leaderboard = []; },
    d => { d.updatedAt = '2026-12-04T02:00:00Z'; }, d => { d.updatedAt = '2026-12-03'; },
  ];
  for (const change of changes) {
    const data = fixture(); change(data);
    assert.equal(paperReplay(data, now), null, String(change));
  }
  const t = trade(0, 'ABC', 102);
  for (const fields of [{ mode:'live' }, { entry:0 }, { exit:NaN }, { pnlUsd:0.9 },
    { pnlUsd:'0.485' }, { entryT:'2026-12-01T15:00:00Z' }, { symbol:null }]) {
    const data = fixture([{...t}]); Object.assign(data.strategies.x.trades[0], fields);
    assert.equal(paperReplay(data, now), null, JSON.stringify(fields));
  }
  assert.equal(paperReplay(fixture([t, t]), now), null);
});

test('dated files, not page loads, determine age; invalid calendar dates stay unknown', () => {
  assert.equal(fileTime('2026-12-02T02:00:00+01:00', now).old, false);
  assert.equal(fileTime('2026-12-02T01:59:59+01:00', now).old, true);
  for (const v of [null, 0, '2026-11-31T00:00:00Z', '2026-12-01T24:00:00Z', '2026-12-01T00:00:00'])
    assert.equal(fileTime(v, now), null);
});

test('remove archived day-trade counts and hide inconsistent ledger snapshots', () => {
  const cell = { trades:1, wins:0, pnlUsd:-1 };
  const row = { name:'Ledger row', desk:'Record', money:'real', months:{ '2026-12':cell }, totalUsd:-1, trades:1, wins:0 };
  const data = {
    generatedAt:'2026-12-03T22:00:00+00:00', realTotals:cell,
    trades:[{ entered:'2026-12-02T15:00:00Z', exited:'2026-12-03T18:00:00Z', pnlUsd:-1 }],
    heatmap:{ rows:[row, {...row, name:'Old replay', desk:'Paper: day trading', money:'paper'}] },
  };
  const review = monthlyReview(data, now);
  assert.equal(review.archivedCount, 1);
  assert.deepEqual(review.rows, [row]);
  assert.equal(review.net, -1);
  assert.equal(monthlyReview({...data, realTotals:{...cell, pnlUsd:2}}, now), null);
  assert.equal(monthlyReview({...data, trades:[]}, now), null);
  assert.equal(monthlyReview({...data, heatmap:{rows:[{...row, money:'other'}]}}, now), null);
});

test('public review entry uses separate credential-free reads and no broker profit claims', () => {
  const html = readFileSync(new URL('../docs/review.html', import.meta.url), 'utf8');
  assert.match(html, /readFile\('claudebot-daytrade-paper', paperReplay\)/);
  assert.match(html, /readFile\('claudebot-review', monthlyReview\)/);
  assert.match(html, /credentials:'omit'/);
  assert.match(html, /Ledger result · unverified/);
  assert.doesNotMatch(html, /Real profit|Every real trade|>REAL<|d\.note|method:\s*['"]POST/i);
});

test('report only date markers and never interpret missing or zero-trade days as full price coverage', () => {
  const data = fixture();
  data.strategies.x.days.pop(); // other models may have recorded it
  const result = paperReplay(data, now);
  assert.deepEqual(result.coverage, { recordedDays:4, partialModelDays:1, knownMissingShortSession:false });
  assert.equal(result.rows[0].active, 2);
  assert.equal(result.rows[0].days, 3);
  assert.equal(result.rows[0].totalUsd, 0.705); // coverage context does not adjust scores
  assert.equal(Object.hasOwn(result.coverage, 'completeDays'), false);
});

test('the verified short-session example appears only inside a range that actually omits it', () => {
  const data = fixture();
  const add = date => {
    data.days.unshift(date);
    data.strategies.x.days.unshift(date);
  };
  assert.equal(paperReplay(data, now).coverage.knownMissingShortSession, false);
  add('2026-11-25');
  assert.equal(paperReplay(data, now).coverage.knownMissingShortSession, true);
  add('2026-11-27');
  const result = paperReplay(data, now);
  assert.equal(result.coverage.knownMissingShortSession, false);
  assert.equal(result.rows[0].active, 2);
  assert.equal(Object.hasOwn(result.coverage, 'completeDays'), false);
});
