// Read-only public snapshots. A log entry, live flag, gate request or account
// total is never an order receipt and never proves an execution.
const UNKNOWN = 'Not verified';

function timestamp(value) {
  // Reject local dates and values Date.parse would silently coerce (e.g. 0).
  if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(value)) return NaN;
  const date = Date.parse(value.slice(0, 10));
  if (!Number.isFinite(date) || new Date(date).toISOString().slice(0, 10) !== value.slice(0, 10)) return NaN;
  return Date.parse(value);
}

export function snapshotTime(value) {
  const t = timestamp(value);
  return Number.isFinite(t) ? new Date(t).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : UNKNOWN;
}

export function optionsSetting(config) {
  return config?.enabled === true ? 'Enabled' : config?.enabled === false ? 'Disabled' : UNKNOWN;
}

function healthAt(health, now) {
  const age = (now - timestamp(health?.generatedAt)) / 60000;
  if (!(age >= 0)) return { risk: UNKNOWN, freshness: 'Missing or invalid snapshot time' };
  // The file specifies per-input age limits, not a single expiry time.
  const limits = Object.entries(health?.freshnessMaximumAgeMinutes || {});
  const complete = limits.length && limits.every(([key, max]) =>
    Number.isFinite(max) && max > 0 && Number.isFinite(health.freshness?.[key]) && health.freshness[key] >= 0);
  const stale = complete && limits.some(([key, max]) => health.freshness[key] + age > max);
  const freshness = !complete ? 'Input freshness unknown' : stale ? 'Stale inputs' : 'Inputs within age limits';
  let risk = UNKNOWN;
  if (health.newRiskPermission === 'BLOCKED') risk = 'Blocked';
  else if (complete && !stale && health.status === 'OK') {
    if (health.newRiskPermission === 'REDUCED') risk = 'Reduced';
    if (health.newRiskPermission === 'ALLOWED') risk = 'Allowed in snapshot';
  }
  return { risk, freshness };
}

// Summarize known gate.py reasons only. Do not echo free text, trade details,
// or arbitrary fields which may claim a submission or a fill.
function signals(reasons) {
  if (!Array.isArray(reasons)) return [];
  const labels = new Set();
  for (const reason of reasons) {
    if (typeof reason !== 'string') continue;
    if (/^options desk: dip signal on [A-Z]/.test(reason)) labels.add('Options dip');
    if (/^Dip desk: buy [A-Z]/.test(reason)) labels.add('ETF entry');
    if (/^Dip desk: sell [A-Z]/.test(reason)) labels.add('ETF exit');
    if (/^crypto trend desk: .+ \(buy check\)$/.test(reason)) labels.add('Crypto entry');
    if (/^crypto trend desk: .+ \(sell\)$/.test(reason)) labels.add('Crypto exit');
  }
  return [...labels];
}

export function gateAt(gate, now = Date.now()) {
  const at = timestamp(gate?.generatedAt), until = timestamp(gate?.freshUntil);
  const validTime = at <= now && until > at;
  const valid = validTime && now < until && typeof gate.needed === 'boolean' &&
    typeof gate.callClaude === 'boolean' && (!gate.callClaude || gate.needed) &&
    Array.isArray(gate.reasons) && gate.reasons.every(x => typeof x === 'string');
  const freshness = !validTime ? 'Missing or invalid dates' : now >= until ? 'Stale' : valid ? 'Within window' : 'Invalid gate data';
  const checks = !valid ? UNKNOWN : gate.callClaude ? 'Check requested'
    : gate.needed ? 'Check flagged, no new request' : 'No check requested';
  const entries = signals(gate?.reasons);
  const signal = !valid ? UNKNOWN : entries.length ? entries.join(' · ')
    : gate.needed ? 'Check only' : 'None reported';
  const last = timestamp(gate?.lastCallAt);
  const prior = last < at && at <= now ? signals(gate.lastCallReasons) : [];
  const history = last < at && at <= now
    ? `Previous request: ${snapshotTime(gate.lastCallAt)}${prior.length ? ' · ' + prior.join(' · ') : ''}.` : '';
  return { valid, freshness, checks, signal, history };
}

export function evidencePanel({ health, obc, gate }, now = Date.now()) {
  const canonical = healthAt(health, now), review = gateAt(gate, now);
  // Only the reviewed, fixed labels and formatted dates above reach HTML.
  return `<section class="g-panel evidence" aria-labelledby="evidence-title">
    <div class="g-head"><h2 id="evidence-title">Trade status</h2><span>Read-only · Public records</span></div>
    <dl class="e-stages">
      <div><dt>Signal</dt><dd>${review.signal}</dd></div>
      <div><dt>Order submitted</dt><dd class="warn">Not verified</dd></div>
      <div><dt>Filled</dt><dd class="warn">Not verified</dd></div>
    </dl>
    <p>A signal is an idea. Only a broker receipt confirms an order. Check Robinhood for the quantity filled and price.</p>
    <dl class="e-sources">
      <div><dt><a href="https://github.com/SableWolphen/Teststock/blob/main/docs/data/live-trading-health.json">Teststock · New risk</a></dt>
        <dd><strong class="${canonical.risk === 'Blocked' ? 'down' : ''}">${canonical.risk}</strong> · ${canonical.freshness}
          <small>Snapshot: ${snapshotTime(health?.generatedAt)}</small></dd></div>
      <div><dt><a href="https://github.com/SableWolphen/Teststock/blob/main/claudebot/optbuy_config.json">ClaudeBot · Options setting</a></dt>
        <dd><strong>${optionsSetting(obc)}</strong> in source
          <small>Undated setting. Not proof the bot ran or permission to trade.</small></dd></div>
      <div><dt><a href="https://github.com/SableWolphen/Teststock/blob/main/docs/data/claudebot-gate.json">ClaudeBot · Gate check</a></dt>
        <dd><strong>${review.checks}</strong> · ${review.freshness}
          <small>Snapshot: ${snapshotTime(gate?.generatedAt)}<br>Expires: ${snapshotTime(gate?.freshUntil)}</small></dd></div>
    </dl>
    ${review.history ? `<p>${review.history} A request does not confirm a run.</p>` : ''}
  </section>`;
}
