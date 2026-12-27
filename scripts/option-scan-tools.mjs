// Paper research only. Never use the simulated cap for live order sizing.
export const paperCap=20;
export function affordable({bid,ask}) {
 return Number.isFinite(bid)&&Number.isFinite(ask)&&bid>0&&ask>=bid&&ask*100<=paperCap&&(ask-bid)*200/(ask+bid)<=10;
}
export function paperList(ranked){
 return ranked.filter(affordable).slice(0,50);
}
// Serialize request starts, keeping responses concurrent. Share cooldowns across workers.
export function pacedGet(headers,{send=fetch,clock=Date.now,sleep=ms=>new Promise(r=>setTimeout(r,ms))}={}){
 let next=0,queue=Promise.resolve();
 const deadline=clock()+360000;
 async function slot(){
   while(clock()<next){
     if(next>=deadline)throw Error('Scan budget exhausted');
     await sleep(next-clock());
   }
   if(clock()>=deadline)throw Error('Scan budget exhausted');
   next=clock()+360;
 }
 return async url=>{
   for(let i=0;i<3;i++){
     const turn=queue.then(slot);queue=turn.catch(()=>{});await turn;
     const res=await send(url,{headers,redirect:'error',signal:AbortSignal.timeout(8000)});
     if(res.ok)return res.json();
     if(res.status!==429)throw Error('Alpaca '+res.status);
     const wait=Number(res.headers.get('retry-after'))*1000;
     next=Math.max(next,clock()+Math.max(2000*(i+1),Number.isFinite(wait)?wait:0));
   }
   throw Error('Alpaca 429 after retries');
 };
}
