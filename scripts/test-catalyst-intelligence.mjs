import test from 'node:test';
import assert from 'node:assert/strict';
import {POLICY,classifyHeadline,normalizeNews,parseSecAtom,quote,confirm,updateLedger,runScan,summarize} from './catalyst-intelligence.mjs';
const NOW=Date.parse('2026-12-22T16:00:00Z'),MIN=60000,iso=t=>new Date(t).toISOString();
const clock={is_open:true,timestamp:iso(NOW),next_close:iso(NOW+5*60*MIN)};
const article={id:1,headline:'Acme wins government contract',source:'provider',created_at:iso(NOW-4*MIN),symbols:['ACME'],url:'https://example.com/story'};
const event=normalizeNews([article],NOW)[0];
const bars=Array.from({length:21},(_,i)=>({t:iso(NOW-(21-i)*MIN),h:i===20?10.1:10,c:i===20?10.04:9.98,v:i===20?250:100}));
const snap={latestQuote:{bp:10.04,ap:10.05,bs:100,as:100,t:iso(NOW-1000)}};
const qs={ACME:snap},bs={ACME:bars};
test('categories reject adverse, speculative and ambiguous multi-symbol stories',()=>{
 assert.equal(classifyHeadline('FDA denies approval'),'ADVERSE_OR_BINARY');
 assert.equal(classifyHeadline('Company may win contract'),'SPECULATIVE');
 assert.equal(classifyHeadline('FDA approves drug'),'FDA_REPORTED');
 assert.equal(normalizeNews([{...article,symbols:['ACME','OTHER']}],NOW)[0].eligibleForPaper,false);
 assert.equal(normalizeNews([{...article,created_at:iso(NOW+1)}],NOW).length,0);
 assert.equal(normalizeNews([article,{...article,id:9}],NOW).length,1);
});
test('SEC filings are primary-source diagnostic only',()=>{
 const xml='<feed><entry><title>8-K - ACME</title><updated>'+iso(NOW-1000)+'</updated><link href="https://www.sec.gov/Archives/edgar/data/1/test"/></entry></feed>';
 const result=parseSecAtom(xml,NOW);assert.equal(result.length,1);assert.equal(result[0].eligibleForPaper,false);
 assert.equal(parseSecAtom(xml.replace('www.sec.gov','fake.example'),NOW).length,0);
});
test('quotes enforce real positive size, time and crossing',()=>{
 assert.equal(quote({...snap.latestQuote,t:iso(NOW+1)},NOW),null);
 assert.equal(quote({...snap.latestQuote,bs:0},NOW),null);
 assert.equal(quote({...snap.latestQuote,bp:12},NOW),null);
 assert.equal(quote({...snap.latestQuote,t:iso(NOW-3*MIN)},NOW),null);
});
test('confirmation requires spread, 21 consecutive complete bars, breakout and volume',()=>{
 const q=quote(snap.latestQuote,NOW);
 assert.equal(confirm(event,bars,q,NOW,Date.parse(clock.next_close)),'PAPER_ELIGIBLE');
 assert.equal(confirm(event,bars.filter((_,i)=>i!==5),q,NOW,Date.parse(clock.next_close)),'INSUFFICIENT_BARS');
 assert.equal(confirm(event,bars,{...q,spread:.1},NOW,Date.parse(clock.next_close)),'QUOTE_OR_LIQUIDITY');
 assert.equal(confirm(event,[...bars.slice(0,20),{...bars[20],v:100}],q,NOW,Date.parse(clock.next_close)),'NO_CONFIRMED_BREAKOUT');
 assert.equal(confirm(event,bars,q,NOW,NOW+5*MIN),'TOO_CLOSE_TO_SESSION_END');
});
test('one independent hypothetical entry per symbol/session; actual later bid exit with costs',()=>{
 let r=updateLedger([], [event,event],qs,bs,NOW,clock,true);
 assert.equal(r.trades.length,1);assert.equal(r.summary.open,1);assert.equal(r.decisions[1].reason,'DUPLICATE_EPISODE');
 const later=NOW+30*MIN, laterQ={ACME:{latestQuote:{...snap.latestQuote,bp:10.3,ap:10.31,t:iso(later)}}};
 r=updateLedger(r.trades,[],laterQ,{},later,clock,false);
 assert.equal(r.trades[0].status,'CLOSED');assert.ok(r.trades[0].netUsd>0);
 assert.ok(r.trades[0].netUsd<10*(10.3/10.05-1));assert.equal(r.summary.closed,1);
});
test('missing clock does not prematurely erase an open observation; missed exit is unknown',()=>{
 let r=updateLedger([], [event],qs,bs,NOW,clock,true);
 r=updateLedger(r.trades,[],{}, {},NOW+10*MIN,null,false);assert.equal(r.trades[0].status,'OPEN');
 r=updateLedger(r.trades,[],{}, {},NOW+45*MIN,null,false);assert.equal(r.trades[0].status,'UNKNOWN');assert.equal(r.summary.closed,0);
});
test('market scan batches quotes/bars and never creates live action',async()=>{
 const calls=[];
 const get=async url=>{calls.push(url);if(url.includes('/clock'))return clock;if(url.includes('/news'))return{news:[article],next_page_token:null};if(url.includes('/snapshots'))return qs;if(url.includes('/bars'))return{bars:bs};throw Error('unexpected')};
 const report=await runScan({get,now:()=>NOW});
 assert.equal(report.liveOrdersEnabled,false);assert.equal(report.action,'NO_ACTION');assert.equal(report.trades.length,1);assert.equal(calls.length,4);
 assert.equal(report.summary.open,1);
});
test('provider failures or pagination truncation block new observations',async()=>{
 const get=async url=>{if(url.includes('/clock'))return clock;if(url.includes('/news'))return{news:[article],next_page_token:'repeat'};if(url.includes('/snapshots'))return qs;if(url.includes('/bars'))return{bars:bs};throw Error()};
 const r=await runScan({get,now:()=>NOW});assert.equal(r.sources.news,'PAGINATION_INVALID');assert.equal(r.trades.length,0);
 const failure=await runScan({get:async()=>{throw Error('secret error')},now:()=>NOW});assert.equal(failure.action,'NO_ACTION');assert.equal(failure.trades.length,0);assert.ok(!JSON.stringify(failure).includes('secret error'));
});
test('no synthetic profit on unknown trades and loss-aware summary',()=>{
 const s=summarize([{status:'UNKNOWN',netUsd:99},{status:'CLOSED',netUsd:2,session:'a',exitAt:iso(NOW)},{status:'CLOSED',netUsd:-3,session:'b',exitAt:iso(NOW+1)}]);
 assert.equal(s.netUsd,-1);assert.equal(s.profitFactor,2/3);assert.equal(s.maxDrawdownUsd,3);
});
test('conflicting adverse news forbids a paper entry',()=>{
 const adverse=normalizeNews([{...article,id:2,headline:'ACME announces secondary offering'}],NOW)[0];
 const r=updateLedger([], [event,adverse],qs,bs,NOW,clock,true);
 assert.equal(r.trades.length,0);assert.equal(r.decisions[0].reason,'CONFLICTING_ADVERSE_HEADLINE');
});

test('dashboard loads repository report, then fallback, and rejects unsafe or malformed input',async()=>{
 const {readFile}=await import('node:fs/promises');
 const {runInNewContext}=await import('node:vm');
 const html=await readFile(new URL('../docs/catalyst-intelligence.html',import.meta.url),'utf8');
 const code=html.split('<script type="module">')[1].split('</script>')[0].replace(';load();',';');
 const valid={generatedAt:iso(NOW),elapsedMs:450,mode:'FORWARD_PAPER_ONLY',action:'NO_ACTION',liveOrdersEnabled:false,coverage:{classified:0},summary:{closed:0,unknown:0,distinctSessions:0},sources:{news:'OK'},events:[],decisions:[]};
 for(const [responses,expected,count] of [
  [[valid],'latest repository report',1],
  [[null,valid],'deployed snapshot',2],
  [[null,null],'Research report is unavailable',2],
  [[{...valid,liveOrdersEnabled:true},null],'Research report is unavailable',2],
  [[{...valid,generatedAt:'invalid'},valid],'deployed snapshot',2]
 ]){
  const nodes=new Map(),urls=[];
  const node=()=>({textContent:'',className:'',disabled:false,append(){},replaceChildren(){},addEventListener(){}});
  const document={getElementById(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)},createElement:node};
  await runInNewContext(code+'\nload()',{document,AbortSignal:{timeout:()=>undefined},fetch:async url=>{const val=responses[urls.length];urls.push(url);return {ok:!!val,json:async()=>val}}});
  assert.ok(nodes.get('status').textContent.includes(expected));
  assert.equal(nodes.get('refresh').disabled,false);
  assert.equal(urls.length,count);
  assert.match(urls[0],/^https:\/\/raw\.githubusercontent\.com\/SableWolphen\/Teststock\/main\/docs\/data\/catalyst-intelligence\.json\?t=/);
  if(count===2)assert.equal(urls[1],'data/catalyst-intelligence.json');
 }
});

import {collect,issuer,annual,spending,sam,bulletin,awardEvents} from './contract-sources.mjs';
const release='https://www.war.gov/News/Contracts/Contract/Article/123/contracts-for-december/';
const stamp=iso(NOW-4*MIN);
const paragraph='<p>Lockheed Martin Corporation, Fort Worth, Texas, was awarded a $50,000,000 contract.</p>';
const sample={facts:{'us-gaap':{Revenues:{units:{USD:[{form:'10-K',fp:'FY',start:'2025-01-01',end:'2025-12-31',filed:'2026-02-01',val:50000000000}]}}}},cik:936468};
test('Exact names, filings, historical obligations and ambiguous recipients',()=>{
 assert.equal(issuer('LEIDOS, INC.')[0],'LDOS');assert.equal(issuer('Leidos Inc partners'),null);
 assert.equal(annual(sample,NOW).usd,5e10);assert.equal(annual(sample,NOW-365*86400000),null);
 const [r]=spending({results:[{'Recipient Name':'Leidos, Inc.','Transaction Amount':'123.00',generated_internal_id:'CONT_AWD_ABC'}]});
 assert.equal(r.usd,123);assert.equal(awardEvents({rows:[{...r,symbol:'LDOS',pct:1,date:stamp}]},NOW).length,0);
 assert.equal(sam({opportunitiesData:[{noticeId:'a'.repeat(32),award:{amount:'123',awardee:{name:'Leidos Inc'}}}]} )[0].usd,123);
 assert.ok(bulletin(paragraph.replace('contract','multiple award contract'),release,stamp)[0].ambiguous);
});
test('Collector failure isolation, real disclosure time, revenue comparison, breakout and paper-only tracking',async()=>{
 const read=async url=>{
  if(url.includes('RSS.ashx'))return '<rss><item><link>'+release+'</link><pubDate>'+stamp+'</pubDate></item></rss>';
  if(url===release)return paragraph;
  if(url.includes('companyfacts'))return sample;
  throw Error('unavailable');
 };
 const contracts=await collect(NOW,null,read,null,'test');
 assert.equal(contracts.status['SAM.gov'],'Key missing');assert.equal(contracts.status.USAspending,'Unavailable');
 assert.equal(contracts.rows[0].pct,0.1);assert.equal(awardEvents(contracts,NOW+31*MIN).length,0);
 assert.equal(await collect(NOW+MIN,contracts,read,null,'test'),contracts);
 const get=async url=>url.includes('/clock')?clock:url.includes('/news')?{news:[]}:url.includes('/snapshots')?{LMT:snap}:{bars:{LMT:bars}};
 const r=await runScan({get,contracts,now:()=>NOW});
 assert.equal(r.action,'NO_ACTION');assert.equal(r.contractSummary.open,1);assert.equal(r.trades[0].symbol,'LMT');
 assert.equal(confirm(r.events[0],bars.map(b=>({...b,v:100})),quote(snap.latestQuote,NOW),NOW,NOW+3600000),'NO_CONFIRMED_BREAKOUT');
});
test('Multiline awards, shared ceilings and a delayed agency retry',async()=>{
 const row=bulletin(paragraph.replace('was awarded','was\nawarded'),release,stamp)[0];
 assert.equal(row.usd,50000000);
 const shared=bulletin(paragraph.replace('was awarded','were awarded'),release,stamp)[0];
 assert.ok(shared.ambiguous);
 let attempts=0;
 const result=await collect(NOW,null,async(url,q)=>{
  if(!q)throw Error();
  if(!q.filters.agencies)return {results:[]};
  if(++attempts===1)throw Error();
  return {results:[{'Transaction Amount':50,generated_internal_id:'CONT_AWD_X','Awarding Agency':'Department of Defense','Recipient Name':'Example'}]};
 },null,null);
 assert.equal(result.status['Delayed defense'],'OK · 1');assert.equal(attempts,2);
});
test('Stale disclosures cannot enter paper observations',()=>{
 const r={source:'Defense',kind:'Announced value',date:stamp,usd:100,pct:0.5,symbol:'LMT',stale:true};
 assert.equal(awardEvents({rows:[r]},NOW).length,0);
});
