// Explicitly select the quote feed and preserve its provenance.
// Auto only falls back after a definitive entitlement denial; missing/stale
// quotes or other errors never imply indicative eligibility.
export function createOptionQuoteSource({get,mode='auto',onFallback=()=>{}}) {
 if (!['auto','opra','indicative'].includes(mode)) throw new Error('Unsupported option feed');
 let feed=mode==='auto'?'opra':mode;
 let lastSuccessfulFeed=null,opraDenied=false;
 const cache=new Map();
 async function load(underlying,selected) {
   const key=selected+':'+underlying;
   if(!cache.has(key)){
     const q=new URLSearchParams({feed:selected,limit:'1000'});
     const raw=await get('https://data.alpaca.markets/v1beta1/options/snapshots/'+encodeURIComponent(underlying)+'?'+q);
     cache.set(key,raw);
   }
   lastSuccessfulFeed=selected;
   return {raw:cache.get(key),feed:selected};
 }
 return {
   async chain(underlying) {
     const selected=feed;
     try{return await load(underlying,selected);}
     catch(e){
       if(mode!=='auto'||selected!=='opra'||e?.status!==403)throw e;
       opraDenied=true;feed='indicative';onFallback();
       return load(underlying,feed);
     }
   },
   status(){return {requestedMode:mode,lastSuccessfulFeed,opraDenied};}
 };
}
