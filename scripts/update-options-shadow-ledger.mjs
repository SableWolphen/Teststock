import {affordable} from './option-scan-tools.mjs';
import fs from 'node:fs/promises';
import {createOptionQuoteSource} from './options-quote-source.mjs';
import {openNewShadowTrades,resolveOptionShadowTrade,summarizeShadowTrades,newYorkSession,validOptionQuote} from './options-shadow-engine.mjs';

// Phase 1 of the options shadow-evidence pipeline (2026-09-25, user-requested: a real,
// properly-gated options-execution policy). This script never places an order and never
// touches Robinhood -- it only paper-tracks what would have happened to the best STANDARD
// (non-0DTE/weekly) candidate small-account-options.json finds each day, using real live
// Alpaca option quotes to resolve outcomes. Live execution is a separate, later, deliberate
// step gated on this evidence -- see docs/data/options-profitability-admission.json.
const read=async(f,x=null)=>{try{return JSON.parse(await fs.readFile(f,'utf8'));}catch{return x;}};
const key=process.env.ALPACA_API_KEY||process.env.APCA_API_KEY_ID,secret=process.env.ALPACA_API_SECRET||process.env.APCA_API_SECRET_KEY;
if(!key||!secret)throw new Error('Missing Alpaca secrets');
const headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret};
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const get=async u=>{
  let lastError;
  for(let attempt=0;attempt<5;attempt++){
    const r=await fetch(u,{headers,redirect:'error',signal:AbortSignal.timeout(8000)});
    if(r.ok)return r.json();
    lastError=Object.assign(new Error(`Alpaca HTTP ${r.status}`),{status:r.status});
    if(r.status!==429&&r.status<500)throw lastError;
    const retryAfter=Number(r.headers.get('retry-after')||0);
    const waitMs=retryAfter>0?retryAfter*1000:Math.min(20000,1000*(2**attempt));
    console.warn(`Alpaca ${r.status} on option snapshot fetch; retrying in ${waitMs}ms (attempt ${attempt+1}/5)`);
    await sleep(waitMs);
  }
  throw lastError;
};
const quoteSource=createOptionQuoteSource({get,mode:process.env.ALPACA_OPTIONS_FEED||'auto',onFallback:()=>console.warn('OPRA unavailable; indicative quotes are research-only and cannot qualify for admission.')});

const exactQuotes=new Map();
async function collectQuotes(rows){
 const symbols=[...new Set(rows.map(x=>x.contract).filter(Boolean))];
 for(let i=0;i<symbols.length;i+=100){
   const batch=symbols.slice(i,i+100);
   try{
     const {raw,feed}=await quoteSource.contracts(batch);
     for(const symbol of batch)if(raw.snapshots?.[symbol])exactQuotes.set(symbol,{snapshot:raw.snapshots[symbol],feed});
   }catch{console.warn('Exact quote batch unavailable. Missing observations will remain unverified.');}
 }
}
async function liveSnapshotFor(underlying,contract){
  try{
    const {snapshot:s,feed}=exactQuotes.get(contract)||{};
    if(!s)return null;
    const qx=s.latestQuote||s.latest_quote||{};
    const bid=Number(qx.bp??qx.bid_price??0),ask=Number(qx.ap??qx.ask_price??0);
    const snapshot={bid,ask,quoteAt:qx.t??qx.timestamp??null,feed};
    return validOptionQuote(snapshot,new Date().toISOString())?snapshot:null;
  }catch{
    console.warn(`Options shadow ledger snapshot unavailable for ${underlying} ${contract}`);
    return null;
  }
}

const scan=await read('docs/data/small-account-options.json',{candidates:[]});
const policy=await read('docs/data/probability-first-policy.json',{options:{seedLane:{}}});
const seedPolicy=policy.options?.seedLane||{};
let ledger=await read('docs/data/options-shadow-trades.json',{schemaVersion:1,generatedAt:null,trades:[]});
ledger.trades=Array.isArray(ledger.trades)?ledger.trades:[];

const nowIso=new Date().toISOString(),todayIso=nowIso.slice(0,10);
const marketSession=newYorkSession(nowIso);

const openTrades=ledger.trades.filter(x=>x.status==='OPEN');
await collectQuotes(openTrades);
for(const trade of openTrades){
  const snapshot=await liveSnapshotFor(trade.underlying,trade.contract);
  const observedAt=new Date().toISOString();
  const resolved=resolveOptionShadowTrade(trade,snapshot,observedAt,newYorkSession(observedAt));
  const idx=ledger.trades.findIndex(x=>x.id===trade.id);
  if(idx>=0)ledger.trades[idx]=resolved;
}

const allowNew=String(process.env.SHADOW_OPEN_NEW||'true').toLowerCase()!=='false';
// Re-query exact contracts before opening; scan scores are context, never entry quotes.
const freshCandidates=[];
const shortlist=allowNew&&marketSession.entryAllowed?(scan.paperCandidates??scan.candidates??[]).slice(0,50):[];
await collectQuotes(shortlist);
for(const candidate of shortlist) {
  const quote=await liveSnapshotFor(candidate.underlying,candidate.contract);
  if(quote&&affordable(quote)&&validOptionQuote(quote,new Date().toISOString()))freshCandidates.push({...candidate,bid:quote.bid,ask:quote.ask,oneContractPremiumDollars:quote.ask*100,quoteAt:quote.quoteAt,quoteFeed:quote.feed});
}
const entryObservedAt=new Date().toISOString();
const entrySession=newYorkSession(entryObservedAt);
const newTrades=allowNew?openNewShadowTrades({
  candidates:freshCandidates.filter(c=>validOptionQuote({...c,feed:c.quoteFeed},entryObservedAt)),
  existingTrades:ledger.trades,
  todayIso:entrySession.date,
  nowIso:entryObservedAt,
  maxNewPerUtcDay:5,
  marketSession:entrySession,
  maxPremiumDollars:Number(seedPolicy.maxOrderUsd||20),
  allowedDteBuckets:Array.isArray(seedPolicy.allowedDteBuckets)&&seedPolicy.allowedDteBuckets.length?seedPolicy.allowedDteBuckets:['STANDARD','WEEKLY'],
}):[];
ledger.trades.push(...newTrades);

const terminalOptionTrades=ledger.trades.filter(t=>t.status!=='OPEN').slice(-20000);const openOptionTrades=ledger.trades.filter(t=>t.status==='OPEN').slice(-3000);ledger.trades=[...terminalOptionTrades,...openOptionTrades];
ledger.generatedAt=new Date().toISOString();
ledger.summary=summarizeShadowTrades(ledger.trades);
ledger.quoteData=quoteSource.status();
ledger.rules=[
  'Paper-only: no order is ever placed by this script. Tracks up to five highest-scoring live-lane-eligible WEEKLY/STANDARD contracts per New York trading day, with at most one contract per underlying and subject to the active whole-contract premium cap.',
  'Resolution uses real live Alpaca option quotes for the exact same contract, re-queried on every run -- never fabricates an outcome from missing data. If a contract has no snapshot data at/after its expiry, it is marked UNKNOWN rather than guessed WIN/LOSS.',
  'Entries require a fresh exact-contract quote and use its ask; exits use its bid. Only version 4 evidence with fresh OPRA entry/exit provenance may count toward admission. Indicative observations and legacy records stay research-only; quoted prices do not prove fills.',
  'The intraday profit floor moves to break-even after +20%, locks +15% after +35%, then trails 20% below the executable bid high-water mark after +50%. It never moves down.',
  'New shadow entries stop at 15:30 New York time and open positions resolve at the executable bid from 15:50 onward; any missed close is reconciled on the next quote and flagged.',
  'This evidence may unlock a capped, reduced-size shadow-to-live seed lane once independent sample/win-rate thresholds pass -- see options-profitability-admission.json. It can never create or loosen a hard execution gate on its own, and does not itself authorize any live order.',
];
await fs.writeFile('docs/data/options-shadow-trades.json',JSON.stringify(ledger,null,2)+'\n');
console.log(`Options shadow ledger: ${ledger.trades.length} trade(s), ${newTrades.length} new, ${JSON.stringify(ledger.summary)}`);

