#!/usr/bin/env node
// Local math only. Values must be read directly from the current Robinhood screen.
import fs from 'node:fs';
import {pathToFileURL} from 'node:url';

export function reviewManualCashBuy(input, now = Date.now()) {
  const reject = reason => ({status:'NO_TRADE',reason,brokerWrite:false});
  if (!input || input.assetClass !== 'EQUITY' || typeof input.symbol !== 'string' || !/^[A-Z][A-Z0-9.-]{0,9}$/.test(input.symbol))
    return reject('Only single-stock or ETF buy reviews are supported');
  const cash = input.unleveragedBuyingPowerCents;
  const reserve = input.reservedCashNotReflectedCents;
  const cost = input.maximumOrderCostCents;
  const fees = input.feeEstimateCents;
  if (![cash,reserve,cost,fees].every(x=>Number.isSafeInteger(x)&&x>=0) ||
      cost<=0 || !Number.isSafeInteger(cost+fees) || input.balanceConfirmedByUser!==true)
    return reject('Confirm unleveraged buying power, maximum cost, fees and unreflected reservations in cents');
  const seen = typeof input.observedAt === 'string' ? Date.parse(input.observedAt) : NaN;
  if (!Number.isFinite(now) || !Number.isFinite(seen) || seen>now || now-seen>120000)
    return reject('Cash observation is missing, stale or dated in the future');
  if (cost+fees>Math.max(0,cash-reserve))
    return reject('Maximum cost plus fees exceeds unleveraged cash after reservations');
  return {status:'CASH_CHECK_PASSES_ONLY',symbol:input.symbol,maximumCostWithFeesCents:cost+fees,
    brokerWrite:false,submission:'USER_ONLY',note:'Not a trade signal. Recheck available cash and price in Robinhood before choosing whether to submit.'};
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  try { console.log(JSON.stringify(reviewManualCashBuy(JSON.parse(fs.readFileSync(0,'utf8'))))); }
  catch { console.log(JSON.stringify({status:'NO_TRADE',reason:'Expected a valid local JSON cash review',brokerWrite:false})); process.exitCode=1; }
}

