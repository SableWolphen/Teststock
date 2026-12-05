import {paperReliability} from './paper-reliability.mjs?v=1';
const confirmFillSource = 'ROBINHOOD_CONFIRMED_REAL_FILLS_ONLY';
const money = new Intl.NumberFormat('en-US', { style:'currency', currency:'USD', signDisplay:'exceptZero' });
const marketTime = new Intl.DateTimeFormat('en-US', { dateStyle:'medium', timeStyle:'short', timeZone:'America/New_York' });
const count = n => Number.isInteger(n) && n >= 0;
const dollars = n => Number.isFinite(n) ? money.format(Object.is(n, -0) ? 0 : n) : 'Unavailable';
const dateText = s => {
  if (typeof s !== 'string' || !/T.*(?:Z|[+-]\d\d:\d\d)$/.test(s)) return 'timestamp unavailable';
  const date = new Date(s);
  return Number.isFinite(date.getTime()) ? marketTime.format(date) + ' ET' : 'timestamp unavailable';
};
const pct = n => Number.isFinite(n) ? Math.abs(n).toFixed(2) + '%' : 'unavailable';

export function evidenceView({policy, paper, real, dispatch} = {}) {
  const paperOnly = policy?.schemaVersion === 1 && policy.mode === 'PAPER_ONLY' &&
    policy.brokerWritesAllowed === false && policy.manualOrderSubmission === 'USER_ONLY';
  const orderStatus = paperOnly ? 'No trade · Paper only' : 'No trade · Policy unverified';
  const orderDetail = paperOnly
    ? 'This version does not send live orders. You submit any real trade in Robinhood yourself, using only confirmed available cash.'
    : 'The paper-only policy is missing or invalid. This dashboard does not submit orders.';

  const replay = paper?.mode === 'paper' ? paper.strategies?.gap?.stats : null;
  const replayValue = count(replay?.trades) && replay.trades > 0 ? dollars(replay.pnlUsd) : 'Unavailable';
  const replayDetail = replayValue !== 'Unavailable'
    ? replay.trades + ' simulated trades · Updated ' + dateText(paper.updatedAt) + ' · Not a forward result.'
    : 'No validated historical gap replay available.';

  const f = paper?.forwardGap?.source === 'FORWARD_PAPER_ONLY' ? paper.forwardGap : null;
  const s = f?.summary;
  const hasForward = count(s?.sessions) && s.sessions > 0 && count(s?.trades) && Number.isFinite(s?.netPnlUsd);
  const forwardValue = hasForward ? dollars(s.netPnlUsd) : 'Awaiting new sessions';
  const forwardDetail = hasForward
    ? s.sessions + ' sessions · ' + s.trades + ' simulated trades · VOO ' + dollars(s.vooPnlUsd)
      + ' · Cash ' + dollars(s.cashPnlUsd) + ' · Max drawdown ' + pct(s.maxDrawdownPct)
      + ' · Updated ' + dateText(f.updatedAt)
    : 'The frozen gap test starts with fresh sessions. The historical replay does not count.';

  const reliability = paperReliability(paper?.forwardGap);

  const verified = real?.sourceOfTruth === confirmFillSource ? real.overall : null;
  const quality = real?.dataQuality;
  const full = verified && count(verified.realizedPnlSamples) && verified.realizedPnlSamples > 0 &&
    count(quality?.closedStockJournalRows) && quality.closedStockJournalRows === verified.realizedPnlSamples &&
    quality.closedRowsMissingDollarPnl === 0 && quality.closedRowsNotReconciled === 0 &&
    verified.missingRealizedPnlSamples === 0 && Number.isFinite(verified.realizedPnlDollars);
  const brokerValue = full ? dollars(verified.realizedPnlDollars) : 'Unavailable';
  const brokerDetail = full
    ? verified.realizedPnlSamples + ' closed stock trades tracked by Teststock · Updated ' + dateText(real.generatedAt) + ' · Not account-wide.'
    : (verified ? 'No complete, broker-confirmed dollar total for tracked closed stock trades. Updated ' + dateText(real.generatedAt) + '.'
      : 'No verified broker-fill snapshot. Not a live account reading.');

  const marketEvidence = dispatch?.schemaVersion && dispatch.boardPublishedAt
    ? 'Trade evidence published ' + dateText(dispatch.boardPublishedAt) + '. A fresh report does not verify live brokerage access.'
    : 'Published trade-evidence timestamp unavailable.';
  return {orderStatus, orderDetail, replayValue, replayDetail, forwardValue, forwardDetail,
    brokerValue, brokerDetail, marketEvidence, reliabilityLabel:reliability.label, reliabilityDetail:reliability.detail};
}

const fields = {
  orderStatus:'paper-order-status', orderDetail:'paper-order-detail', replayValue:'paper-replay-value',
  replayDetail:'paper-replay-detail', forwardValue:'paper-forward-value', forwardDetail:'paper-forward-detail',
  brokerValue:'paper-broker-value', brokerDetail:'paper-broker-detail', marketEvidence:'paper-market-evidence',
  reliabilityLabel:'paper-reliability-label', reliabilityDetail:'paper-reliability-detail'
};

async function published(path) {
  try {
    const r = await fetch(new URL('data/' + path, import.meta.url), {cache:'no-store', signal:AbortSignal.timeout(8000)});
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

async function loadPanel() {
  const [policy, paper, real, dispatch] = await Promise.all([
    published('execution-safety-mode.json'), published('claudebot-daytrade-paper.json'),
    published('adaptive-performance.json'), published('execution-dispatch.json')
  ]);
  for (const [key, value] of Object.entries(evidenceView({policy, paper, real, dispatch}))) {
    const el = document.getElementById(fields[key]);
    if (el) el.textContent = value;
  }
}
if (typeof document !== 'undefined' && document.getElementById('paper-evidence')) void loadPanel();
