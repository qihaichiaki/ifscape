import {ptr} from './ui.js';
import {instants,sampled} from './timeline.js';
import {same} from './annotations.js';
import {cueChanges} from './audio-diff.js';

const omitted=new Set(['performance','resources','audio','logs','paused','generation','version','playtest']);
export const clean=state=>Object.fromEntries(Object.entries(state).filter(([k])=>!omitted.has(k)));
export const failure=(code,message)=>Object.assign(Error(message),{info:{code}});

export function rebuild(player,clip,times){
  const t=performance.now();
  const script={scene:clip.scene,seed:clip.seed,arrival:clip.arrival,steps:sampled(clip.steps,times),trackSessions:true,trackAudio:true};
  if(player.native)return player.call('rebuild',{script}).then(report=>verified(report,t));
  const report=player.api.control({op:'replayTo',script});
  return verified(report,t);
}
function verified(report,t){
  if(!report.ok)throw failure('replay_failed',report.errors?.join(' ')||'重播失败。');
  if(report.audioOverflow)throw failure('missing_audio','声音事件超过上限，无法核对。');
  const base=report.final.generation-report.sessionTicks.length;
  const checkpoints=report.snapshots.map(({name,state:s})=>({tick:+name.slice(1),scene:s.scene,frame:s.frame,
    generation:s.generation-base,seed:s.seed,snapshot:clean(s)}));
  return {report,checkpoints,ms:performance.now()-t};
}

function track(p,packet,times,proposal){
  const expected=proposal?packet.revision:packet;
  const label=proposal?'提案':'原版';
  const {report,checkpoints,ms}=rebuild(p,packet.recording,times);
  const rows=new Map(checkpoints.map(s=>[s.tick,s]));
  const required=proposal?expected.checkpoints:expected.interval?.checkpoints;
  const changed=required?.find(row=>!same(row,rows.get(row.tick)));
  if(changed||!same(clean(report.final),expected.snapshot))throw failure('state_drift',label+'的'+(changed?'第 '+changed.tick+' 步':'末态')+'与保存记录不同。');
  if(report.sessionTicks.length!==(proposal?expected.generation:expected.anchor.generation)||
     !proposal&&!same(report.sessionTicks,packet.history.map(s=>s.ticks)))
    throw failure('anchor_mismatch',label+'的场景沿革不同。');
  p.app.mix.warm(p,report.audioEvents);
  // Verified against exact digests above. Here a changed Lua hash should not
  // turn every single frame into an apparent change of behavior.
  for(const {snapshot:s} of rows.values())if(s.script?.files)s.script.files=Object.keys(s.script.files).sort();
  return {rows,cues:report.audioEvents,ms};
}

function collect(x,y,path,keys){
  if(x===y||keys.size>=128)return;
  if(x&&y&&typeof x==='object'&&typeof y==='object'&&Array.isArray(x)===Array.isArray(y)){
    for(const key of new Set([...Object.keys(x),...Object.keys(y)]))collect(x[key],y[key],path+'/'+ptr(key),keys);
  }else keys.add(path);
}
export const field=(s,key)=>key.slice(1).split('/').reduce((v,k)=>v?.[k.replace(/~1/g,'/').replace(/~0/g,'~')],s);
function crossed(rows,path,above,range){
  let prev;
  for(let i=Math.max(0,range.start-1);i<=range.end;i++){
    const v=field(rows.get(i).snapshot,path);
    if(typeof v!=='number')return;
    if(i>=range.start&&v>above&&(prev===undefined||prev<=above))return i;
    prev=v;
  }
}
export function eventPair(pair,path,above){
  if(typeof path!=='string'||!path.startsWith('/')||!Number.isFinite(above))return;
  const original=crossed(pair.a.rows,path,above,pair),proposal=crossed(pair.b.rows,path,above,pair);
  if(original===undefined||proposal===undefined)return;
  return {path,above,label:path+' > '+above,original,proposal};
}
function candidates(pair,changes,sounds){
  const rows=[],seen=new Set();
  function push(e){
    if(!e||e.original===e.proposal||rows.length>=16)return;
    const key=e.original+'/'+e.proposal;
    if(!seen.has(key)){seen.add(key);rows.push(e);}
  }
  for(const [path,start] of changes){
    if(!path.startsWith('/state/')||start<1)continue;
    const before=field(pair.a.rows.get(start-1).snapshot,path);
    if(typeof before==='number')push(eventPair(pair,path,before));
  }
  for(const {original:a,proposal:b} of sounds.rows){
    if(a?.file&&b?.file&&[a,b].every(e=>e.tick>=pair.start&&e.tick<=pair.end))
      push({label:a.file.split('/').at(-1),original:a.tick,proposal:b.tick});
  }
  return rows;
}

export function measure(primary,secondary,packet,iv){
  const steps=Math.min(600,Math.max(1,Math.floor(24000000/JSON.stringify(primary.last).length)));
  const end=Math.min(iv.end,Math.max(iv.focus+Math.floor(steps/2),iv.start+steps));
  const start=Math.max(iv.start,end-steps);
  const ticks=new Set(packet.interval?instants(packet.interval):[packet.anchor.ticks]);
  for(let i=Math.max(0,start-1);i<=end;i++)ticks.add(i);
  const times=[...ticks].sort((x,y)=>x-y);
  const a=track(primary,packet,times,false),b=track(secondary,packet,times,true);
  const ranges=[],keys=new Map();
  for(let tick=start;tick<=end;tick++){
    const x=a.rows.get(tick),y=b.rows.get(tick),changed=new Set();
    if(x.generation!==y.generation)changed.add('/generation');
    collect(x.snapshot,y.snapshot,'',changed);
    if(!changed.size)continue;
    const tail=ranges.at(-1);
    if(!tail||tick>tail.end+1)ranges.push({start:tick,end:tick});
    else tail.end=tick;
    for(const k of changed)if(!keys.has(k)&&keys.size<128)keys.set(k,tick);
  }
  const pair={start,end,a,b};
  const audioChanges=cueChanges(a.cues,b.cues,start,end);
  const cues=track=>track.cues.filter(e=>e.file).map(e=>({tick:e.tick,file:e.file}));
  const info={start,end,ranges,paths:[...keys.keys()],partial:start!==iv.start||end!==iv.end,
    sameAtEnd:ranges.at(-1)?.end!==end,audioSame:same(a.cues,b.cues),originalCues:cues(a).slice(0,64),
    proposalCues:cues(b).slice(0,64),checkpoints:packet.interval?.checkpoints.length||0,
    events:candidates(pair,keys,audioChanges),audioChanges,ms:[a.ms,b.ms]};
  return {...pair,info};
}
