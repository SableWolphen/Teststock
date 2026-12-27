// Explicitly select the quote feed and preserve its provenance.
// Auto only falls back after a definitive entitlement denial; missing/stale
// quotes or other errors never imply indicative eligibility.
export function createOptionQuoteSource({get,mode='auto',onFallback=()=>{}}) {
 if (!['auto','opra','indicative'].includes(mode)) throw new Error('Unsupported option feed');
 let feed=mode==='auto'?'opra':mode;
 let lastSuccessfulFeed=null,opraDenied=false;
 const cache=new Map();
 async function load(underlying,selected) {
   const key=(Array.isArray(underlying)?'exact:':'chain:')+selected+':'+underlying;
   if(!cache.has(key)){
     const exact=Array.isArray(underlying);
     const q=new URLSearchParams({feed:selected,limit:'1000'});
     if(exact)q.set('symbols',underlying.join(','));
     const raw=await get('https://data.alpaca.markets/v1beta1/options/snapshots'+(exact?'':'/'+encodeURIComponent(underlying))+'?'+q);
     cache.set(key,raw);
   }
   lastSuccessfulFeed=selected;
   return {raw:cache.get(key),feed:selected};
 }
 return {
   async contracts(symbols) {
     if(!Array.isArray(symbols)||!symbols.length||symbols.length>100||symbols.some(x=>typeof x!=='string'||!x||x.includes(',')))throw Error('Invalid contracts');
     return this.chain([...new Set(symbols)]);
   },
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
