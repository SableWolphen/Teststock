// Research display only. No order, allocation, or execution decisions.
const minSessions = 20;
const minTrades = 20;
const start = 100;
const money = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', signDisplay: 'exceptZero',
});
const signed = n => money.format(Math.abs(n) < 0.005 ? 0 : n);
const near = (a, b) => Number.isFinite(a) && Math.abs(a - b) <= 0.0001;
const validDate = date => typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) &&
  Number.isFinite(Date.parse(date)) && new Date(date).toISOString().slice(0, 10) === date;
const unavailable = {
  label: 'Evidence unavailable',
  detail: 'The forward ledger is incomplete or inconsistent. Historical replay cannot substitute for it.',
};

export function paperReliability(forward) {
  if (!forward) return {
    label: 'Awaiting forward data',
    detail: 'A preliminary screen needs 20 new sessions and 20 simulated trades. No live orders.',
  };
  const { rules, sessions, summary } = forward;
  if (forward.source !== 'FORWARD_PAPER_ONLY' || rules?.version !== 'gap-v1' ||
      rules.startingCashUsd !== start || rules.baseCostBpsPerSide !== 10 ||
      rules.stressCostBpsPerSide !== 20 || !Array.isArray(sessions) || !sessions.length) return unavailable;
  let date = '', equity = start, stressEquity = start, trades = 0, bestDay = 0, bestStressDay = 0;
  for (const row of sessions) {
    if (!validDate(row?.date) || row.date < '2026-12-03' || row.date <= date ||
        !Array.isArray(row.trades) || !Number.isFinite(row.vooEquityUsd) || row.vooEquityUsd <= 0) return unavailable;
    let net = 0, stress = 0;
    for (const trade of row.trades) {
      if (!Number.isFinite(trade?.netPnlUsd) || !Number.isFinite(trade.stressPnlUsd) ||
          trade.stressPnlUsd > trade.netPnlUsd) return unavailable;
      net += trade.netPnlUsd;
      stress += trade.stressPnlUsd;
    }
    if (!near(row.equityUsd, equity + net) || !near(row.stressEquityUsd, stressEquity + stress)) return unavailable;
    bestDay = Math.max(bestDay, row.equityUsd - equity);
    bestStressDay = Math.max(bestStressDay, row.stressEquityUsd - stressEquity);
    date = row.date;
    equity = row.equityUsd;
    stressEquity = row.stressEquityUsd;
    trades += row.trades.length;
  }
  const net = equity - start, stress = stressEquity - start;
  const voo = sessions.at(-1).vooEquityUsd - start;
  if (summary?.sessions !== sessions.length || summary.trades !== trades || summary.cashPnlUsd !== 0 ||
      !near(summary.netPnlUsd, net) || !near(summary.stressNetPnlUsd, stress) ||
      !near(summary.vooPnlUsd, voo)) return unavailable;
  const sample = sessions.length + ' sessions / ' + trades + ' trades';
  const costs = 'Higher costs: ' + signed(stress) + ' · Without best day: ' + signed(net - bestDay) +
    ' (higher costs: ' + signed(stress - bestStressDay) + ').';
  if (sessions.length < minSessions || trades < minTrades) {
    return {label:'Not enough evidence', detail:sample + ' · Need at least 20 of each. ' + costs};
  }
  const failures = [];
  if (net <= Math.max(voo, 0) + 0.0001) failures.push('did not beat both VOO and cash');
  if (stress <= 0.0001) failures.push('did not profit at higher costs');
  if (net - bestDay <= 0.0001 || stress - bestStressDay <= 0.0001) {
    failures.push('profit did not survive removing the best day');
  }
  return failures.length
    ? {label:'Paper screen not met', detail:sample + ' · ' + failures.join('; ') + '. ' + costs}
    : {label:'Preliminary paper screen met', detail:sample + ' · ' + costs + ' Keep testing; not live approval.'};
}

