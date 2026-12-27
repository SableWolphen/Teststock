const day=86400000, date=t=>new Date(t).toISOString().slice(0,10);
const norm=s=>String(s||'').toUpperCase().replace(/[^A-Z0-9]+/g,' ').trim();
const issuers=[
 ['LMT',936468,'Lockheed Martin Corporation','Lockheed Martin Corp'],
 ['RTX',101829,'RTX Corporation','Raytheon Company','Raytheon Technologies Corporation'],
 ['BA',12927,'The Boeing Company','Boeing Company'],
 ['NOC',1133421,'Northrop Grumman Corporation','Northrop Grumman Systems Corporation'],
 ['GD',40533,'General Dynamics Corporation','General Dynamics Electric Boat Corporation','Electric Boat Corporation'],
 ['LDOS',1336920,'Leidos Inc','Leidos Holdings Inc'],
 ['LHX',202058,'L3Harris Technologies Inc'],
 ['HII',1501585,'Huntington Ingalls Incorporated','Huntington Ingalls Industries Inc'],
 ['SAIC',1571123,'Science Applications International Corporation'],
 ['BAH',1443646,'Booz Allen Hamilton Inc'],
 ['CACI',16058,'CACI Inc Federal','CACI International Inc'],
 ['MSFT',789019,'Microsoft Corporation'],
 ['AMZN',1018724,'Amazon Web Services Inc'],
 ['ORCL',1341439,'Oracle America Inc'],
 ['IBM',51143,'International Business Machines Corporation'],
 ['MCK',927653,'McKesson Corporation','McKesson Medical Surgical Inc'],
 ['COR',1140859,'AmerisourceBergen Drug Corporation'],
].filter(x=>x[1]);
export function issuer(name){
 const matches=issuers.filter(([, ,...aliases])=>aliases.some(a=>norm(a)===norm(name)));
 return matches.length===1?matches[0]:null;
}
const amount=x=>{const s=String(x??'').replace(/^\$/,'').replaceAll(',','');return /^\d+(\.\d+)?$/.test(s)&&Number.isFinite(+s)&&+s>0?+s:null};
const plain=s=>String(s||'').replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g,'$1').replace(/&lt;/gi,'<').replace(/&gt;/gi,'>').replace(/<[^>]+>/g,' ').replace(/&(?:amp|#38);/gi,'&').replace(/&nbsp;|&#160;/gi,' ').replace(/\s+/g,' ').trim();
export function annual(data,now){
 const facts=data?.facts?.['us-gaap']||{};
 const rows=['RevenueFromContractWithCustomerExcludingAssessedTax','Revenues','SalesRevenueNet'].flatMap(k=>facts[k]?.units?.USD||[]);
 const x=rows.filter(r=>r.form==='10-K'&&r.fp==='FY'&&r.filed<=date(now)&&r.end<=r.filed&&now-Date.parse(r.end)<550*day&&Date.parse(r.end)-Date.parse(r.start)>=350*day&&Date.parse(r.end)-Date.parse(r.start)<=375*day&&Number.isFinite(r.val)&&r.val>0).sort((a,b)=>b.end.localeCompare(a.end)||b.filed.localeCompare(a.filed))[0];
 return x?{end:x.end,usd:x.val}:null;
}
export function spending(data){
 if(!Array.isArray(data?.results))throw Error();
 return data.results.flatMap(r=>{
 const usd=amount(r['Transaction Amount']),id=r.generated_internal_id;
 if(!usd||!r['Recipient Name']||!/^CONT_AWD_[\w.-]+$/.test(id))return [];
 return [{source:'USAspending',recipient:r['Recipient Name'],usd,date:r['Action Date'],agency:r['Awarding Agency'],ref:r['Award ID'],kind:'Obligation',url:'https://www.usaspending.gov/award/'+id}];
 });
}
export function sam(data){
 if(!Array.isArray(data?.opportunitiesData))throw Error();
 return data.opportunitiesData.flatMap(r=>{
 const a=r.award;
 if(!a?.awardee?.name||!/^[-a-z0-9]{16,50}$/i.test(r.noticeId))return [];
 return [{source:'SAM.gov',recipient:a.awardee.name,usd:amount(a.amount),date:r.postedDate,ref:a.number,kind:'Award notice',url:'https://sam.gov/opp/'+r.noticeId+'/view'}];
 });
}
export function bulletin(html,url,stamp){
 const rows=[];
 html=html.replace(/&lt;/gi,'<').replace(/&gt;/gi,'>').replace(/&#(?:36|x24);/gi,'$').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
 for(const block of html.split(/<\/?p\b[^>]*>|<br\s*\/?>|<\/div>/i)){
  const text=plain(block).replace(/\*/g,'');
  const match=text.match(/^(.{2,180}?),\s+([^$]{1,150}?)\b(?:is|was|has been|were|are) (?:being )?awarded (?:an? )?(?:[a-z-]+ ){0,6}\$([\d,.]+)/i);
  if(!match)continue;
  const [,first,rest,price]=match;
  const name=[first,...rest.split(',')].map(s=>s.trim());
  const recipient=name.slice(0,2).join(', ');
  const multi=/;|\b(?:JV|were|are)\b|joint venture|consortium|multiple award|shared ceiling|each awarded/i.test(match[0]+text.slice(match[0].length,match[0].length+130));
  rows.push({source:'Defense',recipient:issuer(recipient)?recipient:first,usd:amount(price),date:stamp,kind:multi?'Shared or ambiguous':'Announced value',ambiguous:multi,url});
 }
 return rows;
}
const rss='https://www.war.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=400&Site=945&max=10';
async function defense(read){
 const xml=await read(rss);
 const items=[...xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)];
 if(!items.length)throw Error();
 const rows=[];
 for(const [,item] of items.slice(0,3)){
  const tag=k=>item.match(new RegExp('<'+k+'[^>]*>([\\s\\S]*?)</'+k+'>','i'))?.[1]||'';
  const url=plain(tag('link')),stamp=Date.parse(plain(tag('pubDate')));
  if(!/^https:\/\/www\.(war|defense)\.gov\/News\/Contracts\/Contract\/Article\/\d+\/[a-z0-9-]+\/?$/i.test(url)||!Number.isFinite(stamp))continue;
  let body=[tag('content:encoded'),tag('description')].sort((a,b)=>b.length-a.length)[0].replace(/&lt;/g,'<').replace(/&gt;/g,'>');
  try{const html=await read(url);if(html.includes('$')||html.includes('&#36;'))body=html}catch{}
  const parsed=bulletin(body,url,new Date(stamp).toISOString());
  rows.push(...(parsed.length?parsed:[{source:'Defense',recipient:plain(tag('title')),date:date(stamp),kind:'Review bulletin',agency:body.length>1000?'Article needs review':'Summary only',url}]));
 }
 if(!rows.length)throw Error();
 return rows;
}
export async function collect(now,prior,read,samKey,ua){
 if(prior?.version===4&&now>=prior.at&&now-prior.at<15*60000&&prior.samConfigured===!!samKey)return prior;
 const status={},rows=[];
 const attempt=async(key,fn)=>{
  try{const out=await fn();status[key]='OK · '+out.length;rows.push(...out.map(r=>({...r,feed:key,collected:now})))}
  catch{
   const cached=(prior?.rows||[]).filter(r=>r.feed===key&&r.collected<=now&&now-r.collected<day);
   status[key]=cached.length?'Unavailable · cached '+new Date(cached[0].collected).toISOString():'Unavailable';
   rows.push(...cached.map(r=>({...r,stale:true})));
  }
 };
 const us='https://api.usaspending.gov/api/v2/search/spending_by_transaction/';
 const query=(start,end)=>({filters:{award_type_codes:['A','B','C','D'],time_period:[{start_date:date(now-start*day),end_date:date(now-end*day)}]},fields:['Award ID','Mod','Recipient Name','Action Date','Transaction Amount','Awarding Agency','Award Type'],sort:'Transaction Amount',order:'desc',limit:100,page:1});
 const md=t=>date(t).replace(/(\d+)-(\d+)-(\d+)/,'$2/$3/$1');
 async function historical(){
  for(const days of [100,94,92]){
   try{
    const body=query(days,90);
    if(days!==92)body.filters.agencies=[{type:'awarding',tier:'toptier',name:'Department of Defense'}];
    const records=spending(await read(us,body)).filter(r=>/defense|department of war|army|navy|air force/i.test(r.agency));
    if(records.length||days===92)return records;
   }catch{if(days===92)throw Error()}
   await new Promise(resolve=>setTimeout(resolve,700));
  }
 }
 const jobs=[attempt('Defense',()=>defense(read)),attempt('USAspending',async()=>{
  try{return spending(await read(us,query(6,0)))}catch{
   await new Promise(resolve=>setTimeout(resolve,1000));
   return spending(await read(us,query(4,0)));
  }
 }),
 attempt('Delayed defense',historical)];
 if(samKey)jobs.push(attempt('SAM.gov',async()=>sam(await read('https://api.sam.gov/opportunities/v2/search?'+new URLSearchParams({api_key:samKey,ptype:'a',postedFrom:md(now-3*day),postedTo:md(now),limit:100,offset:0})))));
 else status['SAM.gov']='Key missing';
 await Promise.all(jobs);
 const revenues={};
 for(const row of rows){
  const i=!row.ambiguous&&issuer(row.recipient);
  row.symbol=i?.[0]||null;
  if(!i||!ua||!row.usd)continue;
  const [symbol,cik]=i;
  if(!(symbol in revenues)&&Object.keys(revenues).length<12){
   await new Promise(resolve=>setTimeout(resolve,170));
   try{
    const data=await read('https://data.sec.gov/api/xbrl/companyfacts/CIK'+String(cik).padStart(10,'0')+'.json');
    revenues[symbol]=Number(data.cik)===cik?annual(data,now):null;
   }catch{revenues[symbol]=null}
  }
  if(revenues[symbol]){row.revenue=revenues[symbol];row.pct=100*row.usd/row.revenue.usd}
 }
 status['SEC annual revenue']=ua?Object.values(revenues).filter(Boolean).length+' of '+Object.keys(revenues).length+' matched issuers':'Contact missing';
 rows.sort((a,b)=>Number(!!b.symbol)-Number(!!a.symbol)||String(b.date).localeCompare(String(a.date))||b.usd-a.usd);
 return {version:4,at:now,samConfigured:!!samKey,status,rows};
}
export function awardEvents(report,now){
 return (report?.rows||[]).filter(r=>!r.stale&&r.source==='Defense'&&r.kind==='Announced value'&&r.symbol&&r.usd&&r.pct>0&&/T.*Z$/.test(r.date)&&Date.parse(r.date)<=now&&now-Date.parse(r.date)<=1800000)
 .map(r=>({id:r.url+'#'+r.symbol,category:'DEFENSE_ANNOUNCEMENT',headline:r.recipient+' · $'+r.usd,source:r.source,createdAt:r.date,discoveredAt:new Date(now).toISOString(),url:r.url,symbols:[r.symbol],eligibleForPaper:true}));
}
export function publicReader(ua){
 const end=Date.now()+35000;
 return async(url,body)=>{
 const host=new URL(url).hostname;
 if(!['api.sam.gov','api.usaspending.gov','www.war.gov','www.defense.gov','data.sec.gov'].includes(host)||!url.startsWith('https://')||Date.now()>=end)throw Error();
 const headers={'User-Agent':host==='data.sec.gov'?ua:'Teststock public contract research'};
 if(body)headers['Content-Type']='application/json';
 const official=host==='www.war.gov'||host==='www.defense.gov';
 const r=await fetch(url,{headers,redirect:official?'manual':'error',method:body?'POST':'GET',body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(Math.max(1,Math.min(body?11000:6500,end-Date.now())))});
 if(official&&[301,302,307,308].includes(r.status)&&r.headers.has('location')){
  const dest=new URL(r.headers.get('location'),url);
  if(['https://www.war.gov','https://www.defense.gov'].includes(dest.origin)&&dest.pathname.startsWith('/News/Contracts/')){
   const page=await fetch(dest,{headers,redirect:'error',signal:AbortSignal.timeout(4000)});
   if(page.ok)return page.text();
  }
 }
 if(!r.ok)throw Error();
 return host.startsWith('www.')?r.text():r.json();
 };
}
