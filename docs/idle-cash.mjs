// Local illustration only. No account connection, persistence or order transport.
export function compareCash({cash, reserved, move, apy, days}) {
  if (![cash,reserved,move,apy,days].every(Number.isFinite) || cash<0 || reserved<0 ||
      reserved>cash || !Number.isInteger(days) || days<1 || days>365 ||
      move < -100 || move>100 || apy<0 || apy>100 ||
      ![cash,reserved].every(n=>Number.isSafeInteger(Math.round(n*100)) &&
        Math.abs(n*100-Math.round(n*100))<1e-7)) return null;
  const spare = (Math.round(cash*100)-Math.round(reserved*100))/100;
  const interest = Math.expm1(Math.log1p(apy/100)*days/365);
  const cost = .001;
  const netFactor = (1-cost)/(1+cost);
  const hold = spare*interest;
  const voo = spare*((1+move/100)*netFactor-1);
  return {spare, hold, voo, difference:voo-hold,
    breakEvenPct:spare ? ((1+interest)/netFactor-1)*100 : null};
}

const panel = globalThis.document?.getElementById('idle-comparison');
if (panel) {
  const output = panel.querySelector('output');
  const usd = n => n.toLocaleString('en-US',{style:'currency',currency:'USD'});
  function refresh() {
    const data = Object.fromEntries(Array.from(panel.querySelectorAll('input'), el=>[el.id.slice(5),el.valueAsNumber]));
    const r = compareCash(data);
    output.textContent = !r ? 'Check the amounts and ranges. Reserve cannot exceed cash.' :
      !r.spare ? 'All cash is reserved. No amount available to compare.' :
      usd(r.spare)+' after reserves · Cash interest '+usd(r.hold)+' · Fractional VOO gain or loss '+usd(r.voo)+
      ' · VOO minus cash '+usd(r.difference)+'. VOO would need to rise '+r.breakEvenPct.toFixed(3)+'% to match cash.';
  }
  panel.addEventListener('input',refresh);
  refresh();
}
