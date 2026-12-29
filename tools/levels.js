// One slot per race for ski time (0), one per numbered range visit (1..4).
function splitGaps(src, [,course,...ranges]){
 const samples=[];
 const best=src.bestShootingTenths??src.bestRangeTenths;
 if(src.ski&&course!=null)samples.push([src.ski,0,(course-src.bestCourseTenths)/(10*src.km)]);
 ranges.forEach((t,i)=>{
  if(t!=null)samples.push([src.stance[i]==='P'?'prone':'standing',i+1,(t-best[i])/10]);
 });
 return samples;
}
function medianShift(rows){
 const values=rows.map(x=>x.diff).sort((a,b)=>a-b);
 const m=values.length>>1;
 return values.length%2?values[m]:(values[m-1]+values[m])/2;
}
function chooseShift(pool,local,config){
 let kind=config.method, used=pool;
 if(kind==='none'||kind==='base')return {kind,shift:0,peers:0,used:0};
 if(kind==='race'){
  if(local.length>=config.minPeers)used=local;
  else kind='fallback';
 }
 if(kind==='leader'||kind==='five'){
  const n=kind==='leader'?1:5;
  if(pool.length>=n)used=pool.slice(0,n);
  else kind='fallback';
 }
 if(!used.length)return {kind:'missing',shift:null,peers:local.length,used:0};
 const result={kind,shift:medianShift(used),peers:local.length,used:used.length};
 if(kind==='leader'||kind==='five')result.names=used.map(x=>x.name);
 return result;
}
function buildLevels(season,sex,config){
 const keys=['speed','endurance','prone','standing'];
 const slots=season.sources.map(src=>Array(src.stance.length+1).fill(null));
 const adjusted=new Map();
 const id=p=>p.nat+'|'+p.name;
 let upper=new Map();
 for(const cup of ['SWRL','SIBU','JIBU','ALL']){
  const rows=season.profiles.filter(p=>p.sex===sex&&p.view===cup);
  const pool=Object.fromEntries(keys.map(k=>[k,[]]));
  const local=new Map();
  const leaders=['leader','five'].includes(config.method);
  if(cup!=='ALL'&&cup!=='SWRL'&&config.method!=='none'){
   for(const p of rows){
    const ref=upper.get(id(p));
    if(!ref||Math.min(p.n,ref.n)<config.minStarts)continue;
    if(leaders&&(!p.eligible||!ref.eligible))continue;
    const high=adjusted.get(ref);
    for(const k of keys){
     if(high[k]!=null&&p.gaps[k]!=null)
      pool[k].push({name:p.name,raw:p.gaps[k],diff:high[k]-p.gaps[k]});
    }
    for(const entry of p.splits){
     const i=entry[0];
     for(const [k,j,raw] of splitGaps(season.sources[i],entry)){
      if(high[k]==null)continue;
      const key=i+':'+j;
      if(!local.has(key))local.set(key,[]);
      local.get(key).push({diff:high[k]-raw});
     }
    }
   }
   if(leaders)for(const k of keys)pool[k].sort((a,b)=>a.raw-b.raw||a.name.localeCompare(b.name));
  }
  // The next level always receives an average already on the WC scale.
  // ALL reuses the same slot shifts, with one weight per usable observation.
  for(const p of rows){
   const sums={speed:0,endurance:0,prone:0,standing:0};
   for(const entry of p.splits){
    const i=entry[0];
    for(const [k,j] of splitGaps(season.sources[i],entry)){
     if(!slots[i][j]){
      slots[i][j]=chooseShift(pool[k],local.get(i+':'+j)||[],cup==='SWRL'?{method:'base'}:config);
     }
     const shift=slots[i][j].shift;
     sums[k]=shift==null||sums[k]==null?null:sums[k]+shift;
    }
   }
   const gaps={};
   for(const k of keys){
    gaps[k]=p.gaps[k]==null||sums[k]==null?null:p.gaps[k]+sums[k]/p.gapCounts[k];
   }
   adjusted.set(p,gaps);
  }
  upper=new Map(rows.map(p=>[id(p),p]));
 }
 return {adjusted,slots};
}
