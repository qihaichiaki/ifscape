import {$,btn,esc,num,clamp} from './ui.js';
import {sample} from './timing.js';
import {Player} from './player.js';
import {measure,eventPair,failure,field} from './measure.js';

const act=(action,ic,title,text='',cls='')=>btn('compare:'+action,ic,title,text,cls);
const sides={original:'原版',proposal:'提案',mute:'静音'};
const offsetText=d=>(d>0?'+':'')+d+' 步 · '+num(d*1000/60)+' ms';
const time=p=>({tick:p.ticks,frame:p.last?.frame,generation:p.last?.generation,scene:p.last?.scene});

const cueNames={play:'音效',prepare:'声音预热',bus:'总线',reverb:'混响',music:'音乐',stopMusic:'停止音乐',loop:'持续声源',stopLoop:'停止声源',volume:'总音量',reset:'重置'};
const cueFields={tick:'累计步',gain:'增益',pan:'声像',loop:'循环',slot:'声源槽位',rate:'倍率',fade:'渐变秒数',order:'同一步内顺序'};
function cueRow(row,i){
  const {original:a,proposal:b}=row,e=a||b;
  const fields=a&&b?row.fields:Object.keys(e).filter(k=>!['file','tick','kind'].includes(k));
  const values=fields.map(k=>{
    const value=(cue,order)=>k==='order'?order:(cue?.[k]??({rate:1,fade:0})[k]);
    const av=value(a,row.originalOrder),bv=value(b,row.proposalOrder);
    const format=x=>typeof x==='boolean'?(x?'是':'否'):num(av)===num(bv)?x:num(x);
    return (cueFields[k]||k)+' '+(a&&b?format(av)+' → '+format(bv):format(a?av:bv));
  });
  const jump=(id,t)=>act(id+':'+i,'clock','按原始时序定位第 '+t+' 步','第 '+t+' 步');
  const listen=(id,side)=>act(id+':'+i,'play','从声音前 12 步试听'+side,'试听'+side);
  return `<section class="cue-row"><b>${a&&b?'调整':b?'新增':'移除'} · ${esc(cueNames[e.kind]||e.kind)}</b>
    ${e.file?`<code>${esc(e.file)}</code>`:''}<div>${esc(values.join('　'))}</div>
    <div class="bar">${jump('cue',e.tick)}${a&&b&&a.tick!==b.tick?jump('cueB',b.tick):''}
      ${a?listen('listenA','原版'):''}${b?listen('listenB','提案'):''}</div></section>`;
}

export class Comparison{
  zoom=1;
  clean=true;
  constructor(review){
    this.r=review;this.app=review.app;this.a=review.p;
    this.b=new Player(this.app,true);
    this.mix=this.app.mix;
    new ResizeObserver(()=>this.magnify()).observe(this.b.target);
  }
  close(redraw=true){
    if(!this.active&&!this.b.frame)return;
    if(this.takeover)this.back();
    this.r.pause();this.mix.choose('original');
    this.b.close();this.active=false;
    this.zoom=1;this.sideField=null;this.magnify();
    $('#candidate').classList.remove('outside');
    this.takeover=this.pair=this.bound=this.alignment=this.args=null;
    this.r.dirty=true;
    $('#candidate').hidden=true;
    $('#studio').classList.remove('comparing','takeover');
    $('#gameMarks').hidden=false;
    if(this.app.state&&!this.app.closed)this.app.chrome();
    if(redraw)this.r.panel();
  }
  restoreData(){
    if(this.active)return {...this.args,revision:this.bound.revision,alignment:this.alignment,
      sound:this.takeover?this.returnPoint.sound:this.mix.side,zoom:this.zoom,clean:this.clean};
  }
  summary(){
    if(!this.active)return null;
    return {verified:true,key:this.bound.key,revision:this.bound.revision,copy:this.bound.copy,
      stamp:this.bound.stamp,files:this.bound.files,measurement:this.pair.info,
      alignment:this.alignment,delta:this.offset,original:time(this.a),proposal:time(this.b),
      zoom:this.zoom,clean:this.clean,returnTick:this.takeover?this.returnPoint.tick:null,
      takeover:this.takeover?.side||null,sound:this.mix.status(),outOfRange:this.outOfRange};
  }
  async operate(op,args){
    if(op==='compare.open'){
      if(!this.a.supports('compare'))throw failure('unsupported_target','双工程并排复验请使用 --target web。');
      if(!args.ref||!args.project)throw failure('bad_request','需要反馈编号和可信的提案工程。');
      await this.r.open(args.ref);
      await this.attach(args);
    }else{
      if(!this.active)throw failure('no_comparison','请先打开对应提案。');
      if(op==='compare.takeover')this.take(args.side||'proposal');
      else if(op==='compare.return')this.back();
      else if(op==='compare.close')this.close();
      else if(op==='compare.align')this.align(args);
      else if(op==='compare.sound')this.sound(args.side);
      else throw failure('unknown_operation','没有此对照操作。');
    }
    return this.summary();
  }
  async attach(args){
    if(!this.a.supports('compare'))throw failure('unsupported_target','双工程并排复验请使用 --target web。');
    const r=this.r,proposal=r.packet?.revision,started=performance.now();
    if(!r.verified||!proposal)throw failure('missing_revision','这条意见还没有提案。请先生成提案或导入提案包。');
    this.close();
    r.pause();r.setTool('');
    const cursor=this.a.ticks;
    this.app.busy('核对提案并准备第二个 Web 玩家…');
    try{
      const bind={...args,ref:r.ref,revision:proposal.id};
      const data=await this.app.op('compare.mount',bind);
      if(!data)throw this.app.lastFailure||Error('提案版本不匹配。');
      this.bound=data.mounted;
      await this.b.load(this.bound,'proposal/'+this.bound.key+'/');
      if(this.app.closed||!this.b.api)return;
      this.app.busy('按同一种子和输入核对原版、提案与区间…');
      await new Promise(resolve=>requestAnimationFrame(resolve));
      if(r.packet?.revision?.id!==proposal.id||this.app.state.dirty)throw Error('工程已改变，请重新打开。');
      this.pair=measure(this.a,this.b,r.packet,r.iv);
      this.active=true;this.args=bind;this.alignment=null;this.clean=true;
      this.sideField=this.pair.info.events[0]?.path||this.pair.info.paths.find(p=>p.startsWith('/state/'))||this.pair.info.paths[0];
      this.mix.choose('original');
      r.seek(cursor,true);
      $('#toast').hidden=true;
      this.app.chrome();r.changed();
      sample('attach',started,{ticks:r.iv.end-r.iv.start+1});
      this.app.log('原版与提案复验通过 · 每侧各 '+this.pair.info.checkpoints+' 个检查点 · 已对齐累计步');
    }catch(e){
      this.close();if(r.active&&this.a.api)r.seek(cursor,true);
      throw e;
    }finally{this.app.busy();}
  }
  get offset(){return this.alignment?this.alignment.proposal-this.alignment.original:0;}
  seek(tick,force=false,draw=true){
    if(!this.active)return;
    const t=tick+this.offset;
    this.outOfRange=t<0||t>this.r.limit();
    $('#candidate').classList.toggle('outside',this.outOfRange);
    if(!this.outOfRange)this.b.jump(this.r.clip,t,force,draw);
    if(draw)this.labels();
  }
  listen(){
    if(this.mix.side==='original')this.mix.move(this.a,this.r.speed);
    if(this.mix.side==='proposal'&&this.active){
      if(this.outOfRange)this.mix.silence();
      else this.mix.move(this.b,this.r.speed);
    }
  }
  sound(side){
    if(this.takeover&&side!=='mute'&&side!==this.takeover.side)throw Error('请返回意见再切换声道。');
    this.mix.choose(side);this.r.dirty=true;
    if(this.r.playing)this.listen();
    this.decorate();
  }
  capture(){
    if(!this.active||this.outOfRange)throw failure('no_proposal_frame','当前没有对应的提案画面。');
    this.b.flush();
    return {png:this.b.game.toDataURL('image/png')};
  }
  align(args){
    if(this.takeover)throw Error('请先返回意见。');
    const r=this.r;
    r.pause();
    let e=null;
    if(args.path!==undefined)e=eventPair(this.pair,args.path,args.above);
    else if(args.original!==undefined||args.proposal!==undefined)e=args;
    if(e===undefined)throw failure('event_unavailable','两侧区间没有同时出现这次越界事件。');
    if(e){
      if(![e.original,e.proposal].every(x=>Number.isInteger(x)&&x>=0&&x<=r.limit()))
        throw failure('interval_bounds','请指定两侧录制范围内的同一事件。');
      this.alignment={label:String(e.label||'手工对齐').slice(0,100),original:e.original,proposal:e.proposal};
    }else this.alignment=null;
    r.seek(e?.original??this.a.ticks);
    this.decorate();r.changed();
  }
  take(side){
    if(this.takeover||!['original','proposal'].includes(side)||this.outOfRange&&side==='proposal')
      throw failure('takeover_unavailable','无法从当前视图接管。');
    this.r.pause();
    this.returnPoint={tick:this.a.ticks,sound:this.mix.side};
    const member=this.takeover=side==='original'?this.a:this.b;
    this.mix.choose(this.returnPoint.sound==='mute'?'mute':side);
    member.pending.push({op:'clear'});member.step(0);
    this.decorate();this.r.changed();this.control('play');
  }
  control(op,args={}){
    const p=this.takeover;
    if(op==='freeze'||op==='resume'){this.back();return this.summary();}
    if(op==='toggle')op=this.r.playing?'pause':'play';
    if(!['play','pause','step','stop','drive'].includes(op))throw Error('请先返回意见再使用时间轴。');
    p.operate(op,args);this.r.playing=p.playing;
    this.app.frame(p.current(),true);
    return this.summary();
  }
  run(now){
    if(!this.takeover.playing)return;
    const p=this.takeover;
    p.pump(now);
    this.r.playing=p.playing;
    if(p.secondary)this.app.frame(p.current());
  }
  back(){
    if(!this.takeover)return;
    this.takeover.operate('pause');
    this.takeover=null;this.r.playing=false;
    this.mix.choose(this.returnPoint.sound);
    this.r.seek(this.returnPoint.tick,true);
    this.decorate();this.r.changed();
  }
  magnify(){
    const k=this.takeover?1:this.zoom;
    const marks=this.r.iv?.markers||[];
    const m=marks.find(m=>m.choice&&this.r.views[m.view]?.origin==='game')||marks.find(m=>this.r.views[m.view]?.origin==='game');
    const [x,y]=!m?[.5,.5]:m.to.map((v,i)=>(m.kind==='rect'?(v+m.from[i])/2:v)/this.r.views[m.view].mapping.design[i]);
    for(const p of [this.a,this.b]){
      const w=p.game.clientWidth*k,h=p.game.clientHeight*k;
      const dx=Math.max(0,(w-p.target.clientWidth)/2),dy=Math.max(0,(h-p.target.clientHeight)/2);
      p.game.style.transform=k===1?'':`translate(${clamp((.5-x)*w,-dx,dx)}px,${clamp((.5-y)*h,-dy,dy)}px) scale(${k})`;
    }
    $('#gameMarks').style.transform=this.a.game.style.transform;
  }
  labels(){
    if(!this.active)return;
    const label=(p,name)=>name+'　'+p.ticks+' 步　代次 '+(p.last?.generation||1)+' · 帧 '+(p.last?.frame??0);
    const values=$('#motionValues',this.r.root);
    if(values&&this.sideField){
      const value=p=>{
        const v=field(p.last,this.sideField);
        return v===undefined?'—':String(num(v)).slice(0,24);
      };
      values.textContent='A  '+value(this.a)+'     B  '+(this.outOfRange?'—':value(this.b));
    }
    $('#candidateLabel').textContent=this.outOfRange?'对齐后超出原录制':label(this.b,'B　提案');
    $('#gameLabel').textContent=label(this.a,'A　原版');
  }
  decorate(){
    const root=$('#studio'),solo=this.takeover;
    root.classList.toggle('comparing',!!this.active);
    root.classList.toggle('takeover',!!solo);
    $('#candidate').hidden=!this.active||solo===this.a;
    if(!this.active)return;
    $('#scene').hidden=true;$('#game').hidden=solo===this.b;
    $('#gameMarks').hidden=!!solo||!!this.clean;
    const tab=side=>act('sound:'+side,side==='mute'?'mute':'sound','监听 · '+sides[side],
      sides[side],this.mix.side===side?'on':'');
    const pop=solo?act('back','back','返回同一条意见 (F8)','返回意见　F8','primary'):
      act('align','clock','按同一事件对齐或返回原始时序',this.alignment?'时差 '+(this.offset>0?'+':'')+this.offset+' 步':'累计步同步')+
      act('zoom','search','以原标记为中心，同步放大两侧',this.zoom+'×')+
      act('clean',this.clean?'invisible':'visible','切换原件标记')+
      act('exit','close','退出提案对照');
    $('#viewbar').innerHTML=`<div class="pairbar"><strong>${solo?sides[solo.side]+' · 试玩中':'动态对照'}</strong>
      <span class="divider"></span>${solo?tab(solo.side):tab('original')+tab('proposal')}${tab('mute')}
      <span class="push"></span>${pop}${btn('expand','expand','最大化视口 (Shift+空格)')}</div>`;
    this.app.preview.mount();
    this.a.resize();this.b.resize();this.magnify();this.labels();
  }
  panel(){
    const r=this.r,proposal=r.packet?.revision,decision=r.packet?.decision;
    if(!proposal){
      if(r.receipt||r.meta)return `<div class="bar compare-cta">${act('refresh','reset','按编号重新查找提案','检查新提案')}</div>`;
      return '';
    }
    const summary=`<div class="compare-summary"><div class="bar"><strong>${this.active?'提案已复现':'有提案可复验'}</strong>
      ${act('details','history','版本、改动与原始时间','详情','push')}</div>
      <p>${esc(proposal.note)}</p></div>`;
    if(!this.active)return summary+`<div class="bar compare-cta">${act('mount','split','选择提案副本打开双画面','并排复验','primary')+act('refresh','reset','检查是否有新提案','刷新')}</div>`;
    if(this.takeover)return `<div class="compare-summary"><b>正在接管 · ${sides[this.takeover.side]}</b>
      <p>此处的新操作仅供试玩。返回后恢复原录制和对齐方式。</p>${act('back','back','返回同一条意见 (F8)','返回意见','primary')}</div>`;
    const data=this.pair.info,list=data.ranges;
    const first=list[0]?.start,meta=this.alignment;
    const sound=data.audioChanges.rows[0];
    const status=decision?`<p class="decision" data-decision="${esc(decision.status)}">${decision.status==='accepted'?'已接受本提案':'已要求继续调整'}　${esc(decision.note)}</p>`:
      `<div class="pair-actions">${act('changes','edit','请作者继续调整','继续调整')}${act('accepted','check','确认接受这份提案','接受提案','primary')}</div>`;
    const jump=(t,label)=>act('at:'+t,'','定位到第 '+t+' 步',label);
    return summary+`<div class="pair-info">
      <small>${data.partial?'抽取重点附近':'逐步检查'}　${data.start} – ${data.end} 步 · ${data.audioSame?'声音调用相同':'声音调用有变化'}</small>
      <p>${list.length?'变化在 '+list.slice(0,3).map(x=>x.start+'–'+x.end).join('、')+' 步'+(list.length>3?' 等':'')+' · '+(data.sameAtEnd?'末态相同':'末态不同'):'未检测到模拟差异'}</p>
      ${this.sideField?`<div class="watch-pair"><code class="clip" title="${esc(this.sideField)}">${esc(this.sideField)}</code><strong id="motionValues"></strong></div>`:''}
      <div class="bar jumps">${first===undefined?'':jump(Math.max(0,first-1),'前一帧')+jump(first,'变化开始')}${act('focus','','定位到当前区间重点','重点')+jump(data.end,'末尾')}</div>
      ${sound?act('jumpCue','clock','定位声音变化 · 详情可逐条试听','声音变化 · 第 '+(sound.original||sound.proposal).tick+' 步','cue-jump'):''}
      <div class="bar align-info">${act('align','clock','按共同事件对齐','事件对齐')}
        ${meta?act('reset','reset','恢复两侧原始时序','原始时序','push'):''}</div>
      ${meta?`<small class="wrap">${esc(meta.label)}<br>${meta.original} → ${meta.proposal}　${offsetText(this.offset)}</small>`:''}
      <div class="pair-actions">${act('take:original','play','接管原版','试玩原版')}${act('take:proposal','play','接管提案','试玩提案')}</div>
      ${status}</div>`;
  }
  dialog(){
    const r=this.r;
    r.pause();
    this.app.modal('并排复验 · 选择提案工程',`<p>当前工作台保留原版。请选择自己信任的提案副本，将在第二个独立玩家里运行。</p>
      <blockquote>${esc(r.packet.revision.note)}</blockquote>
      <label class="file-input"><input id="pathInput" aria-label="提案工程目录" placeholder="提案副本的路径">${btn('browse','folder','选择目录')}</label>
      <p class="error wrap" id="pairError"></p>`,
      btn('dismiss','','取消','取消')+act('confirm','split','复验此工程','核验并打开','primary'));
    const input=$('#pathInput');
    input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();$('[data-action="compare:confirm"]').click();}};
    input.focus();
  }
  async confirm(){
    const path=$('#pathInput').value.trim(),button=$('[data-action="compare:confirm"]');
    if(!path){$('#pairError').textContent='请先选择提案副本。';return;}
    $('#modal').close();button.disabled=true;
    try{await this.attach({project:path});}
    catch(e){
      this.dialog();$('#pathInput').value=path;$('#pairError').textContent=e.message;
    }
  }
  eventDialog(){
    this.r.pause();
    const rows=this.pair.info.events;
    const el=this.alignment||{original:this.a.ticks,proposal:this.b.ticks};
    this.app.modal('按共同事件对齐',`<p>左侧保持原始时序，右侧按事件时间差平移。两份录制和输入保持原样。</p>
      ${rows.length?`<h3>区间内检测到的状态或声音事件</h3>${rows.map((e,i)=>`<button class="alignment-row" data-action="compare:event:${i}">
        <code class="wrap">${esc(e.label)}</code><span>${e.original} → ${e.proposal}　${offsetText(e.proposal-e.original)}</span></button>`).join('')}`:''}
      <h3>指定同一动作出现的累计步</h3><div class="bar alignment-fields">
      <label>原版 <input id="aTick" type="number" step="1" min="0" value="${el.original}"></label>
      <label>提案 <input id="bTick" type="number" step="1" min="0" value="${el.proposal}"></label>
      </div><p class="error" id="eventError"></p>`,
      act('reset','reset','按原始累计步同步','恢复原始时序')+act('manual','clock','按指定时刻对齐','应用','primary'));
  }
  locateSound(tick,side=null){
    const r=this.r;
    r.pause();this.alignment=null;
    if(side)this.sound(side);
    r.seek(side?Math.max(0,tick-12):tick,true);
    this.decorate();r.changed();
    if(side)r.play(tick+30);
  }
  details(){
    this.r.pause();
    const p=this.r.packet,data=this.pair?.info;
    const keys=values=>values.map(path=>`<code class="wrap">${esc(path)}</code>`).join('');
    const cues=events=>keys(events.map(e=>e.tick+'　'+e.file));
    this.app.modal('提案详情',`<div class="pair-details">
      <h3>原始意见</h3><code>${esc(p.id)}</code><blockquote>${esc(p.note)}</blockquote>
      <h3>已保存的人工调整</h3>${keys((p.interval?.edits||[]).map(e=>e.path+'　'+JSON.stringify(e.before)+' → '+JSON.stringify(e.value)))||'无记录'}
      <h3>提案</h3><code>${esc(p.revision.id)}</code><blockquote>${esc(p.revision.note)}</blockquote>
      ${data?`<h3>改动文件</h3>${keys(this.bound.files.map(f=>f.path))||'内容身份一致'}
      <h3>原始时间 · ${data.start} – ${data.end} 步</h3>${keys(data.paths)||'此区间没有模拟差异'}
      ${data.audioChanges.total?`<h3>声音变化 · 区间内 ${data.audioChanges.within} / 全程 ${data.audioChanges.total}</h3>
      <p>按原始时序定位。试听从变化前 12 步开始，持续到变化后 30 步，保留标注区间。${data.audioChanges.truncated?'优先显示区间内的变化，共列 64 条。':''}</p>
      ${data.audioChanges.rows.map(cueRow).join('')}`:''}
      <h3>原版声音 · 累计步</h3>${cues(data.originalCues)||'无播放请求'}
      <h3>提案声音 · 累计步</h3>${cues(data.proposalCues)||'无播放请求'}
      <p>每侧展示前 64 次发声。音量、停止和重置也参与核对。脚本散列计入文件改动。</p>`:''}
      ${p.decision?`<h3>决定</h3><code>${esc(p.decision.id)}</code><blockquote>${esc(p.decision.note)}</blockquote>`:''}
      </div>`,act('images','camera','查看原始干净画面','查看原图')+btn('dismiss','','关闭','关闭'));
  }
  decision(status){
    this.r.pause();
    const accepted=status==='accepted',title=accepted?'接受这份提案':'请继续调整';
    const key=this.bound.key,revision=this.bound.revision;
    this.app.modal(title,`<p class="wrap">${esc(this.r.packet.revision.note)}</p>
      <code>${esc(revision)}</code><p>确认后在本机新增一份决定。原件、提案和两份工程都保留。</p>
      <textarea id="decisionNote" aria-label="复验意见" maxlength="16000" placeholder="${accepted?'可补充这次体验的感受':'还希望怎样调整？'}"></textarea>
      <p id="decisionError" class="error"></p>`,btn('dismiss','','取消','取消')+btn('recordDecision','save','确认保存决定','确认并保存','primary'));
    $('[data-action="recordDecision"]').onclick=async e=>{
      const button=e.currentTarget;button.disabled=true;
      const note=$('#decisionNote').value;
      const result=await this.app.op('feedback.decide',{status,note,confirmed:true,revision,key});
      if(result){
        this.r.packet.decision=result.decision;this.r.meta=result.receipt;
        this.r.changed();$('#modal').close();this.app.toast('决定已单独保存。');
      }else if($('#decisionError')){
        $('#decisionError').textContent=this.app.lastError;button.disabled=false;
      }
    };
  }
  async action(key){
    const [name,id]=key.split(':');
    const r=this.r;
    if(name==='mount')this.dialog();
    else if(name==='refresh')await r.open(r.meta?.id||r.receipt.id);
    else if(name==='confirm')await this.confirm();
    else if(name==='details')this.details();
    else if(['jumpCue','cue','cueB','listenA','listenB'].includes(name)){
      const row=this.pair.info.audioChanges.rows[+(id||0)];
      const cue=name==='cueB'||name==='listenB'?row.proposal:row.original||row.proposal;
      $('#modal').close();
      this.locateSound(cue.tick,name==='listenA'?'original':name==='listenB'?'proposal':null);
    }
    else if(name==='images')r.evidence(r.packet,{code:'original'});
    else if(name==='sound')this.sound(id);
    else if(name==='exit')this.close();
    else if(name==='clean'){this.clean=!this.clean;this.r.dirty=true;this.decorate();}
    else if(name==='zoom'){this.zoom=this.zoom===4?1:this.zoom*2;this.r.dirty=true;this.decorate();}
    else if(name==='at'){r.pause();r.seek(+id);}
    else if(name==='focus'){r.pause();r.seek(r.iv.focus);}
    else if(name==='take')this.take(id);
    else if(name==='back')this.back();
    else if(name==='align')this.eventDialog();
    else if(name==='manual'){
      try{this.align({original:$('#aTick').valueAsNumber,proposal:$('#bTick').valueAsNumber});$('#modal').close();}
      catch(e){$('#eventError').textContent=e.message;}
    }else if(name==='event'||name==='reset'){
      this.align(name==='reset'?{}:this.pair.info.events[+id]);$('#modal').close();
    }else if(name==='accepted'||name==='changes')this.decision(name);
  }
}
