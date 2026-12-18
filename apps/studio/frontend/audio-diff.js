// Keep the event matching contract in sync with toolchain/inspection/cues.py. Only
// compare requests from two verified replays, never audio-device timing.
function groups(events){
  const tracks=new Map(),counts=new Map();
  let session=0;
  for(const cue of events){
    if(cue.kind==='reset')session++;
    const key=JSON.stringify([session,cue.kind,cue.file]);
    const order=(counts.get(cue.tick)||0)+1;
    counts.set(cue.tick,order);
    if(!tracks.has(key))tracks.set(key,[]);
    tracks.get(key).push({cue,order});
  }
  return {tracks,counts};
}

function* pairs(a,b){
  // Equal times are anchors. Never match across an anchor or reset.
  let i=0,j=0,x=0,y=0;
  while(x<a.length&&y<b.length){
    const delta=a[x].cue.tick-b[y].cue.tick;
    if(delta<0)x++;
    else if(delta>0)y++;
    else{
      while(i<x||j<y)yield [i<x?a[i++]:null,j<y?b[j++]:null];
      yield [a[x++],b[y++]];
      i=x;j=y;
    }
  }
  while(i<a.length||j<b.length)yield [a[i++],b[j++]];
}

export function cueChanges(original,proposal,start,end){
  const left=groups(original),right=groups(proposal),changes=[];
  let within=0;
  for(const key of new Set([...left.tracks.keys(),...right.tracks.keys()])){
    for(const [x,y] of pairs(left.tracks.get(key)||[],right.tracks.get(key)||[])){
      const a=x?.cue||null,b=y?.cue||null;
      const row={original:a,proposal:b,fields:[],change:a&&b?'modified':b?'added':'removed'};
      if(a&&b){
        row.fields=[...new Set([...Object.keys(a),...Object.keys(b)])].filter(k=>a[k]!==b[k]).sort();
        if(a.tick===b.tick&&left.counts.get(a.tick)===right.counts.get(b.tick)&&x.order!==y.order){
          row.fields.push('order');
          row.originalOrder=x.order;
          row.proposalOrder=y.order;
        }
        if(!row.fields.length)continue;
      }
      const times=[a,b].filter(Boolean).map(e=>e.tick);
      const inside=times.some(t=>start<=t&&t<=end);
      if(inside)within++;
      changes.push({inside,tick:Math.min(...times),row});
    }
  }
  changes.sort((u,v)=>v.inside-u.inside||u.tick-v.tick);
  return {total:changes.length,within,truncated:changes.length>64,rows:changes.slice(0,64).map(c=>c.row)};
}
