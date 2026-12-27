import {awardEvents,collect,publicReader} from './contract-sources.mjs';
import {createHash} from 'node:crypto';
import {readFile, writeFile, rename, mkdir} from 'node:fs/promises';
import {dirname, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const MIN=60_000;
export const POLICY=Object.freeze({version:1,lookbackMinutes:45,entryNewsAgeMinutes:30,maxSymbols:10,maxPages:3,
  maxOpen:2,holdMinutes:30,exitGraceMinutes:10,maxQuoteAgeMinutes:2,maxSpread:0.003,minPrice:5,
  minVolumeRatio:2,maxChase:0.015,slippageBpsPerSide:10,notionalUsd:10, maxLedger:1000});
const POLICY_ID='CATALYST_CONTINUATION_V1';
const DATA='https://data.alpaca.markets', API='https://paper-api.alpaca.markets';
const hash=s=>createHash('sha256').update(s).digest('hex').slice(0,24);
const ts=x=>typeof x==='string'&&x?Date.parse(x):NaN;
const iso=x=>new Date(x).toISOString();
const num=x=>typeof x==='number'&&Number.isFinite(x)&&x>0;
const clean=(s,max=220)=>typeof s==='string'?s.replace(/[\u0000-\u001f\u007f]/g,' ').replace(/\s+/g,' ').trim().slice(0,max):'';
const symbolOK=s=>typeof s==='string'&&/^[A-Z][A-Z0-9.-]{0,9}$/.test(s);
const fresh=(t,now,max)=>Number.isFinite(ts(t))&&ts(t)<=now&&now-ts(t)<=max;
const sessionDate=t=>new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'}).format(t);
const safeURL=s=>{try{const u=new URL(s);return u.protocol==='https:'&&!u.username&&!u.password?u.href:null}catch{return null}};
const adverse=/\b(?:denies|denied|rejects?|rejected|complete response letter|misses|cuts guidance|bankrupt|chapter 11|offering|investigation|lawsuit|halt(?:ed)?|recall|withdraws|terminates|warning letter|not approved)\b/i;
const speculative=/\b(?:could|might|may|expects?|expected|rumou?r|potential|anticipates?|seeks?|plans?|preview|watchlist|analyst|reportedly|if)\b/i;
export function classifyHeadline(title){
  if(adverse.test(title))return 'ADVERSE_OR_BINARY';
  if(speculative.test(title))return 'SPECULATIVE';
  if(/\b(?:fda|food and drug administration)\b/i.test(title)&&/\b(?:approves|approved|approval|clearance|cleared)\b/i.test(title))return 'FDA_REPORTED';
  if(/\b(?:awarded|wins|secures|receives)\b/i.test(title)&&/\b(?:contract|award|order)\b/i.test(title))return 'CONTRACT_REPORTED';
  if(/\b(?:raises|raised|increases)\b/i.test(title)&&/\b(?:guidance|outlook)\b/i.test(title))return 'GUIDANCE_RAISE_REPORTED';
  if(/\b(?:beats|exceeds|tops)\b/i.test(title)&&/\b(?:earnings|estimates|revenue|eps)\b/i.test(title))return 'EARNINGS_BEAT_REPORTED';
  if(/\b(?:merger|acquisition|acquires|buyout)\b/i.test(title))return 'M&A_REPORTED';
  if(/\b(?:buyback|repurchase)\b/i.test(title))return 'BUYBACK_REPORTED';
  return 'OTHER';
}
const eligible=new Set(['FDA_REPORTED','CONTRACT_REPORTED','GUIDANCE_RAISE_REPORTED','EARNINGS_BEAT_REPORTED']);
export function normalizeNews(raw,now){
  const seen=new Set(),out=[];
  for(const n of raw){
    const headline=clean(n?.headline),source=clean(n?.source,80),createdAt=n?.created_at;
    const syms=Array.isArray(n?.symbols)?[...new Set(n.symbols.filter(symbolOK))]:[];
    if(!headline||!source||!fresh(createdAt,now,POLICY.lookbackMinutes*MIN)||!syms.length)continue;
    const type=classifyHeadline(headline);
    if(type==='OTHER')continue;
    const key=hash(headline.toLowerCase().replace(/[^a-z0-9]+/g,' ')+':'+syms.slice().sort().join(','));
    if(seen.has(key))continue;seen.add(key);
    out.push({id:key,providerId:clean(String(n.id??''),60),headline,source,createdAt,discoveredAt:iso(now),url:safeURL(n.url),
      symbols:syms.slice(0,10),category:type,verifiedPrimary:false,eligibleForPaper:eligible.has(type)&&syms.length===1});
  }
  return out.sort((a,b)=>ts(b.createdAt)-ts(a.createdAt)||a.id.localeCompare(b.id));
}
// Only SEC-origin Atom links; filing title is a diagnostic, never an entry signal.
export function parseSecAtom(xml,now){
  const decode=s=>clean(s?.replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&apos;/g,"'"));
  const rows=[];
  for(const m of String(xml).matchAll(/<entry\b[^>]*>([\s\S]*?)<\/entry>/gi)){
    const b=m[1],title=decode(b.match(/<title(?:\s[^>]*)?>([\s\S]*?)<\/title>/i)?.[1]),
      updated=b.match(/<updated>([^<]+)<\/updated>/i)?.[1],
      link=b.match(/<link\b[^>]*\bhref="([^"]+)"/i)?.[1],url=safeURL(link?.replace(/&amp;/g,'&'));
    if(!title||!fresh(updated,now,POLICY.lookbackMinutes*MIN)||!url||new URL(url).hostname!=='www.sec.gov')continue;
    if(!/^8-K\s/i.test(title))continue;
    rows.push({id:hash(url),headline:title,source:'SEC EDGAR',createdAt:updated,discoveredAt:iso(now),url,symbols:[],
      category:'SEC_8K_FILING',verifiedPrimary:true,eligibleForPaper:false});
  }return rows.slice(0,50);
}
export function quote(q,now){
  if(!q||!num(q.bp)||!num(q.ap)||q.ap<q.bp||!num(q.bs)||!num(q.as)||!fresh(q.t,now,POLICY.maxQuoteAgeMinutes*MIN))return null;
  return {bid:q.bp,ask:q.ap,at:q.t,spread:(q.ap-q.bp)/((q.ap+q.bp)/2)};
}
export function confirm(event,bars,q,now,close){
  if(!event?.eligibleForPaper||!fresh(event.createdAt,now,POLICY.entryNewsAgeMinutes*MIN))return 'EVENT_NOT_ELIGIBLE';
  if(!q||q.ask<POLICY.minPrice||q.spread>POLICY.maxSpread)return 'QUOTE_OR_LIQUIDITY';
  if(close-now<(POLICY.holdMinutes+POLICY.exitGraceMinutes+5)*MIN)return 'TOO_CLOSE_TO_SESSION_END';
  const completed=Array.isArray(bars)?bars.filter(b=>ts(b?.t)+MIN<=now).sort((a,b)=>ts(a.t)-ts(b.t)).slice(-21):[];
  if(completed.length!==21||!fresh(completed.at(-1).t,now,3*MIN))return 'INSUFFICIENT_BARS';
  if(completed.some((b,i)=>!num(b.h)||!num(b.c)||!num(b.v)||(i&&ts(b.t)-ts(completed[i-1].t)!==MIN)))return 'SPARSE_OR_INVALID_BARS';
  const last=completed.at(-1),prior=completed.slice(0,-1),high=Math.max(...prior.map(b=>b.h)),avg=prior.reduce((s,b)=>s+b.v,0)/prior.length;
  if(ts(last.t)<ts(event.createdAt)||last.c<=high||last.v<avg*POLICY.minVolumeRatio||q.bid<high||q.ask>high*(1+POLICY.maxChase))return 'NO_CONFIRMED_BREAKOUT';
  return 'PAPER_ELIGIBLE';
}
export function summarize(trades){
 const closed=trades.filter(t=>t.status==='CLOSED'&&Number.isFinite(t.netUsd)),g=closed.reduce((s,t)=>s+Math.max(0,t.netUsd),0),l=closed.reduce((s,t)=>s+Math.max(0,-t.netUsd),0);
 let equity=0,peak=0,drawdown=0;for(const t of closed.slice().sort((a,b)=>ts(a.exitAt)-ts(b.exitAt))){equity+=t.netUsd;peak=Math.max(peak,equity);drawdown=Math.max(drawdown,peak-equity);}
 return {closed:closed.length,unknown:trades.filter(t=>t.status==='UNKNOWN').length,open:trades.filter(t=>t.status==='OPEN').length,
 distinctSessions:new Set(closed.map(t=>t.session)).size,netUsd:equity,averageNetUsd:closed.length?equity/closed.length:null,
 winRate:closed.length?closed.filter(t=>t.netUsd>0).length/closed.length:null,profitFactor:l?g/l:null,maxDrawdownUsd:closed.length?drawdown:null};
}
export function updateLedger(previous,events,snapshots,bars,now,clock,canEnter){
 const trades=structuredClone(previous),day=sessionDate(now),close=ts(clock?.next_close),sessionOpen=clock?.is_open===true&&Number.isFinite(close)&&close>now;
 for(const t of trades.filter(t=>t.status==='OPEN')){
   const due=ts(t.dueAt),deadline=ts(t.deadlineAt);
   if(t.session!==day||clock?.is_open===false||now>deadline){t.status='UNKNOWN';t.reason='MISSED_EXIT_OR_SESSION_CLOSED';continue}
   if(!sessionOpen||now<due)continue;
   const q=quote(snapshots[t.symbol]?.latestQuote,now);
   if(!q||ts(q.at)<due||ts(q.at)<=ts(t.entryQuoteAt))continue;
   const entry=t.entryAsk*(1+POLICY.slippageBpsPerSide/10000),exit=q.bid*(1-POLICY.slippageBpsPerSide/10000);
   t.status='CLOSED';t.exitAt=iso(now);t.exitQuoteAt=q.at;t.exitBid=q.bid;t.netUsd=POLICY.notionalUsd*(exit/entry-1);t.reason='TIMED_OBSERVATION';
 }
 const decisions=[];
 for(const e of events.filter(e=>e.eligibleForPaper).slice(0,POLICY.maxSymbols)){
   const symbol=e.symbols[0],q=quote(snapshots[symbol]?.latestQuote,now);
   let reason=!canEnter||!sessionOpen?'RESEARCH_DATA_UNAVAILABLE':confirm(e,bars[symbol],q,now,close);
   if(events.some(other=>other.category==='ADVERSE_OR_BINARY'&&other.symbols.includes(symbol)))reason='CONFLICTING_ADVERSE_HEADLINE';
   if(trades.some(t=>t.symbol===symbol&&t.session===day)||trades.some(t=>t.eventId===e.id))reason='DUPLICATE_EPISODE';
   else if(trades.filter(t=>t.status==='OPEN').length>=POLICY.maxOpen||trades.length>=POLICY.maxLedger||trades.filter(t=>t.session===day).length>=POLICY.maxOpen)reason='PAPER_CAP';
   decisions.push({eventId:e.id,symbol,category:e.category,reason});
   if(reason!=='PAPER_ELIGIBLE')continue;
   trades.push({id:hash(symbol+':'+day),eventId:e.id,symbol,category:e.category,session:day,status:'OPEN',mode:'HYPOTHETICAL',
     enteredAt:iso(now),entryQuoteAt:q.at,entryAsk:q.ask,notionalUsd:POLICY.notionalUsd,
     dueAt:iso(now+POLICY.holdMinutes*MIN),deadlineAt:iso(Math.min(close-5*MIN,now+(POLICY.holdMinutes+POLICY.exitGraceMinutes)*MIN))});
 }
 return {trades,decisions,summary:summarize(trades)};
}
const endpoint=(host,path,params={})=>host+path+'?'+new URLSearchParams(params);
export async function runScan({get,previous=[],now=()=>Date.now(),secEnabled=false,contracts=null}){
 const started=now(),sourceStatus={},raw=[];let clock=null,events=[],snapshots={},bars={};
 const bounded=async(key,url,kind='json')=>{try{const result=await get(url,kind);sourceStatus[key]='OK';return result}catch{sourceStatus[key]='UNAVAILABLE';return null}};
 const secPromise=secEnabled?bounded('sec','https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&owner=exclude&count=100&output=atom','text'):Promise.resolve(null);
 if(!secEnabled)sourceStatus.sec='NOT_CONFIGURED';
 const clockPromise=bounded('clock',API+'/v2/clock');
 const newsPromise=(async()=>{let pageToken=null;const tokens=new Set();for(let i=0;i<POLICY.maxPages;i++){
   const data=await bounded('news',endpoint(DATA,'/v1beta1/news',{start:iso(started-POLICY.lookbackMinutes*MIN),sort:'desc',limit:'50',include_content:'false',...(pageToken?{page_token:pageToken}:{})}));
   if(!data||!Array.isArray(data.news)){sourceStatus.news='UNAVAILABLE';break}raw.push(...data.news);
   pageToken=data.next_page_token;if(!pageToken)break;
   if(typeof pageToken!=='string'||tokens.has(pageToken)){sourceStatus.news='PAGINATION_INVALID';break}tokens.add(pageToken);
   if(i===POLICY.maxPages-1)sourceStatus.news='TRUNCATED';
 }})();
 const [c,sec]=await Promise.all([clockPromise,secPromise,newsPromise]);
 const observed=now();clock=c&&typeof c.is_open==='boolean'&&fresh(c.timestamp,observed,2*MIN)&&Number.isFinite(ts(c.next_close))?c:null;
 if(!clock)sourceStatus.clock='INVALID_OR_STALE';
 const secRows=sec?parseSecAtom(sec,observed):[];
 if(sec&&typeof sec==='string'&&!/<feed\b/i.test(sec))sourceStatus.sec='INVALID_PAYLOAD';
 events=[...awardEvents(contracts,observed),...normalizeNews(raw,observed)];
 const paperEvents=events.filter(e=>e.eligibleForPaper);
 const symbols=[...new Set([...previous.filter(t=>t.status==='OPEN').map(t=>t.symbol),...paperEvents.map(e=>e.symbols[0])])].filter(symbolOK).slice(0,POLICY.maxSymbols);
 if(clock?.is_open&&symbols.length){
   const [qs,bs]=await Promise.all([
     bounded('snapshots',endpoint(DATA,'/v2/stocks/snapshots',{symbols:symbols.join(','),feed:'iex'})),
     bounded('bars',endpoint(DATA,'/v2/stocks/bars',{symbols:symbols.join(','),feed:'iex',timeframe:'1Min',start:iso(observed-45*MIN),end:iso(observed),limit:'1000',adjustment:'raw'}))
   ]);
   if(qs&&typeof qs==='object'&&!Array.isArray(qs))snapshots=qs;else sourceStatus.snapshots='INVALID_OR_UNAVAILABLE';
   if(bs&&typeof bs.bars==='object'&&!bs.next_page_token)bars=bs.bars??{};else sourceStatus.bars='INVALID_TRUNCATED_OR_UNAVAILABLE';
 }
 const finished=now();
 if(clock&&!fresh(clock.timestamp,finished,2*MIN)){clock=null;sourceStatus.clock='INVALID_OR_STALE';}
 const updated=updateLedger(previous,events,snapshots,bars,finished,clock,sourceStatus.news==='OK'&&sourceStatus.clock==='OK'&&sourceStatus.snapshots==='OK'&&sourceStatus.bars==='OK');
 return {schemaVersion:1,policyVersion:POLICY_ID,generatedAt:iso(finished),elapsedMs:finished-started,mode:'FORWARD_PAPER_ONLY',liveOrdersEnabled:false,action:'NO_ACTION',
  contracts,contractSummary:summarize(updated.trades.filter(t=>['DEFENSE_ANNOUNCEMENT','CONTRACT_REPORTED'].includes(t.category))),
  sources:sourceStatus,coverage:{articles:raw.length,classified:events.length,primaryFilings:secRows.length,symbolsRequested:symbols.length},
  events:[...events,...secRows].slice(0,100),decisions:updated.decisions,trades:updated.trades,summary:updated.summary,
  limitations:['Reported headlines are not verified primary announcements. SEC 8-K filings are informational only.','IEX quotes and bars are limited coverage; modeled fills are hypothetical.','GitHub schedule can delay or drop runs; missed exits are unknown.','No broker transport, options trade, admission or execution-dispatch integration.']};
}
const OUTPUT='docs/data/catalyst-intelligence.json';
async function main(){
 const key=process.env.ALPACA_API_KEY,secret=process.env.ALPACA_API_SECRET,secUA=process.env.SEC_USER_AGENT;
 const deadline=Date.now()+90_000;
 async function get(url,kind){
   const u=new URL(url),isSec=u.origin==='https://www.sec.gov';
   if(!isSec&&![DATA,API].includes(u.origin))throw Error('invalid endpoint');
   if(!isSec&&(!key||!secret))throw Error('missing data credentials');
   const headers=isSec?{'User-Agent':secUA,'Accept':'application/atom+xml'}:{'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret};
   const remaining=deadline-Date.now();if(remaining<=0)throw Error('deadline');
   const r=await fetch(url,{headers,redirect:'error',signal:AbortSignal.timeout(Math.min(10_000,remaining))});
   if(!r.ok)throw Error('request failed');
   return kind==='text'?r.text():r.json();
 }
 let prior,previous=[];try{const old=JSON.parse(await readFile(OUTPUT,'utf8'));if(old.schemaVersion!==1||old.policyVersion!==POLICY_ID||!Array.isArray(old.trades)||old.trades.length>POLICY.maxLedger||old.trades.some(t=>!symbolOK(t.symbol)||!['OPEN','CLOSED','UNKNOWN'].includes(t.status)))throw Error('invalid existing ledger');prior=old.contracts;previous=old.trades}catch(e){if(e.code!=='ENOENT')throw e;}
 const contracts=await collect(Date.now(),prior,publicReader(secUA),process.env.SAM_API_KEY,secUA);
 const report=await runScan({get,previous,contracts,secEnabled:Boolean(secUA)});
 await mkdir(dirname(OUTPUT),{recursive:true});await writeFile(OUTPUT+'.tmp',JSON.stringify(report,null,2)+'\n');await rename(OUTPUT+'.tmp',OUTPUT);
 console.log(JSON.stringify({mode:report.mode,elapsedMs:report.elapsedMs,sources:report.sources,coverage:report.coverage,summary:report.summary}));
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href)main().catch(()=>{console.error('Catalyst research failed; previous ledger preserved.');process.exitCode=1});
