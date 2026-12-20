// Timeline ticks denote completed updates. An edge logged at tick t is
// consumed by update t+1. Never move a right-boundary edge into this cut.
import {checkFrame,checkSample} from './sequence-data.js';
import {num} from './ui.js';

export const inputName=e=>e.op==='key'?e.key+(e.down?' 按下':' 松开'):e.op==='clear'?'清除输入':
  e.op==='pad'?'手柄 '+(e.player??1)+' · '+(e.connected===false?'已断开':
    [e.buttons?.join('+'),e.left&&'左 '+e.left.map(num).join(','),e.right&&'右 '+e.right.map(num).join(','),
     e.lt&&'LT '+num(e.lt),e.rt&&'RT '+num(e.rt)].filter(Boolean).join(' ')||'回中'):
  e.op==='mouse'?[
    e.button&&e.button+(e.down?' 按下':' 松开'),e.wheel&&'滚轮 '+num(e.wheel),
    (e.button||e.wheel?'':'指针移动 ')+num(e.x)+', '+num(e.y)
  ].filter(Boolean).join(' · '):e.op;

export const directory='assets/inputs/';
export const commandLimit=8192;
export const count=r=>(r.initial?.length||0)+(r.steps||r).length;
export const recordingOf=p=>p.review.active?p.review.clip:p.player.trace();

// A short recording with dense gamepad state may hit the JSON value
// limit before it hits the command limit. Report the first fitting action.
export function capacity(recording){
  if(count(recording)>commandLimit)return '超过 8192 条指令，请缩短选区。';
  let values=0;
  const visit=v=>{
    ++values;
    if(v&&typeof v==='object')for(const child of Object.values(v))visit(child);
  };
  visit(recording);
  if(values>30000)return '超过 30000 个数据值，请缩短选区。';
  if(new TextEncoder().encode(JSON.stringify(recording)+'\n').length>512*1024)return '超过 512 KiB，请缩短选区。';
  return '';
}

export function destinationIssue(name,source,assets){
  if(!name)return '请填写轨道文件名。';
  if(!/^[\p{L}\p{N}_-][\p{L}\p{N}_ .-]{0,79}$/u.test(name)||/\.(json|iffeedback)$/i.test(name)||
     /^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]) *(\.|$)/i.test(name))
    return '请填简短的文件名，省略扩展名。可用文字、数字、横线、下划线和内部的空格或点。';
  const file=directory+name+'.json';
  if(file!==source&&assets.some(a=>a.path.toLowerCase()===file.toLowerCase()))
    return '同名轨道已存在。请选择新名称，或从来源列表打开要更新的文件。';
  return '';
}

export function invalid(message,code='invalid_input'){
  const error=Error(message);error.info={code};throw error;
}

export async function sampleInput(api,recording,options={},owner=null){
  const reply=await api.control({op:'observe',inputTrack:{...options,recording}});
  if(!reply.ok||!reply.inputTrack)invalid(reply.errors?.join(' ')||'无法解析输入轨道。');
  if(owner)checkSample(owner,reply);
  return reply.inputTrack;
}

// Span generation is sparse, even when a button stays held for minutes.
export function controls(steps){
  const events=[];
  let tick=0;
  for(const command of steps){
    if(command.op==='advance')tick+=command.frames;
    else events.push({tick,command});
  }
  return events;
}

// These bands indicate physical activity, not the thresholded logical
// buttons. Only native InputTrack decides edges and trigger hysteresis.
export function timeline(recording,duration){
  const events=controls(recording.steps);
  const actions=events.filter(e=>e.command.op!=='mouse'||e.command.button||e.command.wheel);
  const bands=[],held=[new Set(),new Set(),new Set()],since=[0,0,0];
  const update=(lane,id,on,at)=>{
    const keys=held[lane],active=keys.size>0;
    if(id===null)keys.clear();else if(on)keys.add(id);else keys.delete(id);
    if(!active&&keys.size)since[lane]=at;
    if(active&&!keys.size&&at>since[lane])bands.push({lane,start:since[lane],end:at});
  };
  const apply=(c,at)=>{
    if(c.op==='key')update(0,c.key,c.down,at);
    if(c.op==='mouse'&&c.button)update(1,c.button,c.down,at);
    if(c.op==='pad')update(2,c.player??1,
      c.buttons?.length||c.left?.some(Boolean)||c.right?.some(Boolean)||c.lt||c.rt,at);
    if(c.op==='clear')for(let i=0;i<3;i++)update(i,null,false,at);
  };
  for(const c of recording.initial||[])apply(c,0);
  for(const {command,tick} of events)apply(command,tick+1);
  apply({op:'clear'},duration);
  return {events,actions,bands};
}

export function eventIndex(actions,tick){
  let lo=0,hi=actions.length;
  while(lo<hi){
    const mid=(lo+hi)>>>1;
    if(actions[mid].tick+1<tick)lo=mid+1;else hi=mid;
  }
  return lo;
}

export function adjacent(actions,tick,direction,duration){
  const lo=eventIndex(actions,tick+(direction>0?1:0));
  const row=actions[direction>0?lo:lo-1];
  return row?row.tick+1:direction>0?duration:0;
}

export function batch(events,start,end){
  const steps=[];
  let tick=start;
  const advance=to=>{
    if(to>tick)steps.push({op:'advance',frames:to-tick});
    tick=to;
  };
  let lo=0,hi=events.length;
  while(lo<hi){
    const m=(lo+hi)>>>1;
    if(events[m].tick<start)lo=m+1;else hi=m;
  }
  for(let i=lo;i<events.length&&events[i].tick<end;i++){
    advance(events[i].tick);
    steps.push(events[i].command);
  }
  advance(end);
  return steps;
}

export function roomsOf(clip){
  const history=clip.history||[];
  if(!clip.recordedTicks)return [];
  if(!history.length||history[0].ticks!==0)invalid('缺少开局输入记录。','missing_history');
  const rooms=[];
  for(const [i,h] of history.entries()){
    const end=Math.min(clip.recordedTicks,history[i+1]?.ticks??clip.recordedTicks);
    if(end>h.ticks)rooms.push({start:h.ticks,end,generation:h.generation,scene:h.scene});
  }
  return rooms;
}

export function defaultRange(app,clip){
  if(!app.review.active)return {start:0,end:clip.recordedTicks};
  let {start,end}=app.review.iv;
  if(start===end){
    if(start)start--;else if(clip.recordedTicks)end=1;
  }
  return {start,end};
}

// Scene replacement creates a fresh controller. Native slicing then
// preserves controls held before the cut, but only within this generation.
export async function roomSlice(player,events,room,start,end){
  const steps=batch(events,room.start,end);
  const {recording}=await sampleInput(player.api,steps,{start:start-room.start,end:end-room.start},player);
  return {scene:room.scene,generation:room.generation,start,end,duration:end-start,commands:count(recording),recording};
}

function fields(request,allowed){
  if(Object.keys(request).some(k=>!['scene','generation','ticks',...allowed].includes(k)))
    invalid('请检查输入取样的请求字段。');
}

function frozen(app,args){
  checkFrame(app,args);
  if(app.player.content!==app.state.content)invalid('当前已挂载的预览与草稿不符。','stale_revision');
  const {last,ticks}=app.player;
  return {scene:last.scene,generation:last.generation,frame:last.frame,ticks};
}

export async function extractInput(app,args){
  const state=frozen(app,args);
  fields(args,['start','end','summary']);
  const clip=recordingOf(app),range=defaultRange(app,clip);
  const {start=range.start,end=range.end,summary=false}=args;
  if(!clip.recordedTicks)invalid('暂停前请先试玩几步。','missing_history');
  if(!Number.isInteger(start)||!Number.isInteger(end)||!(0<=start&&start<end&&end<=clip.recordedTicks))
    invalid('输入区间需要覆盖至少一个已录制的模拟步。','interval_bounds');
  if(typeof summary!=='boolean')invalid('summary 需要布尔值。');
  const rooms=roomsOf(clip).filter(r=>r.start<end&&r.end>start);
  if(rooms.length>128)invalid('一次最多提取 128 段，请缩短选区。','input_limit');
  const clips=[],events=controls(clip.steps);
  let total=0;
  for(const room of rooms){
    const row=await roomSlice(app.player,events,room,Math.max(room.start,start),Math.min(room.end,end));
    total+=row.commands;
    const issue=capacity(row.recording);
    if(summary){
      if(issue)row.issue=issue;
      delete row.recording;
    }else{
      if(issue)invalid(issue,'input_limit');
      if(total>commandLimit)invalid('输入过长。可先传 summary:true 查看分段，随后缩短选区。','input_limit');
    }
    clips.push(row);
  }
  return {...state,start,end,clips};
}

export async function sampleRecording(app,args){
  const state=frozen(app,args);
  fields(args,['recording','start','end','times','image','at']);
  const {recording,start,end,times,image=false,at}=args;
  if(typeof image!=='boolean'||(at!==undefined&&!image))invalid('只有 image:true 才使用 at 指定预览步。');
  const data=await sampleInput(app.player.api,recording,{start,end,times},app.player);
  const issue=data.recording&&capacity(data.recording);
  if(issue)invalid(issue,'input_limit');
  return {...state,...data};
}
