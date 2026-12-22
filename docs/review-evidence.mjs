// Public files only. Do not infer broker activity from a ledger or a simulation.
const dateKey = day => typeof day === 'string' && /^\d{4}-\d\d-\d\d$/.test(day) &&
  Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0, 10) === day;
const timestamp = value => typeof value === 'string' && dateKey(value.slice(0, 10)) &&
  /^.{10}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(value)
  ? Date.parse(value) : NaN;
const count = n => Number.isSafeInteger(n) && n >= 0;
const positive = n => Number.isFinite(n) && n > 0;
const sum = values => values.reduce((a, b) => a + b, 0);
const cents = v => Math.round(v * 100);

// Verified NYSE early close and present in the independent stock-intraday-forward
// artifact. This is a documented example, not a holiday calendar or live input.
const KNOWN_SHORT_SESSION = '2026-11-27';

export function fileTime(value, now = Date.now()) {
  const at = timestamp(value);
  if (!Number.isFinite(at) || at > now) return null;
  return { at, old: now - at > 48 * 3600000, label: new Date(at).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' };
}

// Match daytrade_backtest.py: charge both sides, not an extra fee on net P&L.
function modeledPnl(trade, rate) {
  return 25 * (trade.exit / trade.entry * (1 - rate) / (1 + rate) - 1);
}

function strategyRow(s, days, at) {
  if (!s?.name || typeof s.name !== 'string' || !Array.isArray(s.trades) || !Array.isArray(s.days) ||
      !s.days.length || new Set(s.days).size !== s.days.length || !s.days.every(day => days.has(day))) return null;
  const covered = new Set(s.days), seen = new Set(), daily = new Map(), months = {};
  let stressed = 0, wins = 0;
  for (const t of s.trades) {
    if (t?.mode !== undefined && t.mode !== 'paper') return null;
    if (!covered.has(t?.day) || typeof t.symbol !== 'string' || !/^[A-Z][A-Z.\-]{0,11}$/.test(t.symbol) ||
        !(timestamp(t.entryT) <= at) || t.entryT.slice(0, 10) !== t.day ||
        !positive(t.entry) || !positive(t.exit) || !Number.isFinite(t.pnlUsd)) return null;
    // The replay records at most one entry per strategy / symbol / day.
    const key = t.day + '/' + t.symbol;
    if (seen.has(key)) return null;
    seen.add(key);
    // P&L is stored to mills, prices to four decimals. Reject unexplained differences.
    const mills = Math.round(t.pnlUsd * 1000);
    if (!Number.isSafeInteger(mills) || mills / 1000 !== t.pnlUsd ||
        Math.abs(t.pnlUsd - modeledPnl(t, 0.0003)) > 0.001) return null;
    daily.set(t.day, (daily.get(t.day) || 0) + mills);
    const cell = months[t.day.slice(0, 7)] ??= { trades: 0, wins: 0, pnlUsd: 0 };
    cell.trades++;
    cell.pnlUsd += mills;
    if (mills > 0) { wins++; cell.wins++; }
    stressed += modeledPnl(t, 0.002);
  }
  for (const cell of Object.values(months)) cell.pnlUsd /= 1000;
  const total = sum([...daily.values()]);
  if (s.stats?.trades !== seen.size || s.stats.wins !== wins ||
      !Number.isFinite(s.stats.pnlUsd) || Math.abs(total / 1000 - s.stats.pnlUsd) > 0.00501) return null;
  const [bestDay, best] = [...daily.entries()].sort((a, b) => b[1] - a[1])[0] ?? [];
  return {
    name: s.name, money: 'paper', months, trades: seen.size, wins, days: covered.size,
    active: daily.size, bestDay, last: [...covered].sort().at(-1),
    totalUsd: seen.size ? total / 1000 : null,
    withoutBest: daily.size > 1 ? (total - best) / 1000 : null,
    stressed: seen.size ? stressed : null,
  };
}

export function paperReplay(data, now = Date.now()) {
  const time = fileTime(data?.updatedAt, now);
  if (!time || data.liveOrdersEnabled === true || data.mode !== 'paper' || data.schemaVersion !== 1 || data.positionUsd !== 25 ||
      !Array.isArray(data.days) || !data.days.length || !data.strategies ||
      typeof data.strategies !== 'object' || Array.isArray(data.strategies)) return null;
  const days = new Set(data.days);
  if (days.size !== data.days.length || !data.days.every(d => dateKey(d) && Date.parse(d) <= time.at)) return null;
  const rows = Object.values(data.strategies).map(s => strategyRow(s, days, time.at));
  if (!rows.length || rows.some(r => !r) || new Set(rows.map(r => r.name)).size !== rows.length) return null;
  // If a strategy goes missing, never publish a misleading smaller denominator.
  const board = data.leaderboard;
  if (!Array.isArray(board) || board.length !== rows.length || new Set(board.map(r => r?.id)).size !== rows.length ||
      !board.every(r => r && Object.hasOwn(data.strategies, r.id) &&
        r.name === data.strategies[r.id].name && r.trades === data.strategies[r.id].stats.trades)) return null;
  const dates = [...days].sort(), first = dates[0], last = dates.at(-1);
  // We can verify data recorded for each model, not that each fund had valid bars.
  const modelDates = Object.values(data.strategies).map(s => new Set(s.days));
  const partialModelDays = dates.filter(d => modelDates.some(covered => !covered.has(d))).length;
  return { time, rows, last, coverage: {
    recordedDays: dates.length, partialModelDays,
    knownMissingShortSession: first <= KNOWN_SHORT_SESSION && KNOWN_SHORT_SESSION <= last &&
      !days.has(KNOWN_SHORT_SESSION),
  } };
}

const dayDesk = 'Paper: day trading';
const validCell = cell => count(cell?.trades) && count(cell.wins) && cell.wins <= cell.trades && Number.isFinite(cell.pnlUsd);

export function monthlyReview(data, now = Date.now()) {
  const time = fileTime(data?.generatedAt, now);
  const rows = data?.heatmap?.rows;
  if (!time || !Array.isArray(rows) || !Array.isArray(data.trades)) return null;
  for (const r of rows) {
    if (!['real', 'paper'].includes(r?.money) || typeof r.name !== 'string' || !Number.isFinite(r.totalUsd) ||
        !r.months || typeof r.months !== 'object' || Array.isArray(r.months)) return null;
    const cells = Object.values(r.months);
    if (!Object.keys(r.months).every(m => dateKey(m + '-01') && Date.parse(m + '-01') <= time.at) ||
        !cells.every(validCell) || sum(cells.map(c => c.trades)) !== r.trades ||
        sum(cells.map(c => c.wins)) !== r.wins ||
        Math.abs(sum(cells.map(c => c.pnlUsd)) - r.totalUsd) > 0.0051 * (cells.length + 1)) return null;
  }
  const trades = data.trades;
  if (!trades.every(t => Number.isFinite(t?.pnlUsd) && timestamp(t.entered) <= timestamp(t.exited) &&
      timestamp(t.exited) <= time.at)) return null;
  const wins = trades.filter(t => t.pnlUsd > 0).length;
  const net = sum(trades.map(t => t.pnlUsd));
  // The file calls these "real" but it has no broker receipts.
  const ledger = rows.filter(r => r.money === 'real');
  if (data.realTotals?.trades !== trades.length || data.realTotals.wins !== wins ||
      !Number.isFinite(data.realTotals.pnlUsd) || cents(data.realTotals.pnlUsd) !== cents(net) ||
      sum(ledger.map(r => r.trades)) !== trades.length || sum(ledger.map(r => r.wins)) !== wins ||
      Math.abs(sum(ledger.map(r => r.totalUsd)) - net) > 0.0051 * (ledger.length + 1)) return null;
  const archived = rows.filter(r => r.money === 'paper' && r.desk === dayDesk);
  return { time, trades, wins, net, archivedCount: sum(archived.map(r => r.trades)),
    rows: rows.filter(r => !archived.includes(r)) };
}
