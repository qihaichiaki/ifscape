import {$,$$,clamp,icon} from './ui.js';

const labels={loading:'载入中',offline:'已断开',background:'后台',scene:'切到游戏查看',
  ready:'待运行',paused:'已暂停',sampling:'采样中',running:'播放中',tail:'尾音播放中'};
const valid=n=>Number.isInteger(n)&&(n===0||n>=5&&n<=60);
const value=n=>n==null?'—':n.toFixed(1);
const round=n=>Math.round(n*100)/100;
const WINDOW_MS=2000;

// Only the game surface participates in this clock. The scene observer,
// input, audio, fixed steps and UI continue at their own cadence.
export class Preview {
  cap=0;
  compact=false;
  points=[];
  constructor(app){
    this.app=app;
    this.busy=$('#busy');
    this.panel=$('#previewPanel');
    const button=this.button=document.createElement('button');
    button.id='previewButton';
    button.setAttribute('aria-label','预览帧率与上限');
    button.setAttribute('aria-controls','previewPanel');
    button.setAttribute('aria-expanded','false');
    button.innerHTML='<span class="preview-rate"></span><span class="preview-interval"></span>'+
      '<span class="preview-cap"></span>'+icon('down',13);
    button.onclick=()=>this.panel.hidden?this.open():this.close();
    $('#previewClose').onclick=()=>this.close();
    for(const item of $$('[data-limit]',this.panel))item.onclick=()=>this.save(+item.dataset.limit,this.compact);
    const custom=$('#previewCustom');
    $('#previewSet').onclick=()=>{
      if(!valid(custom.valueAsNumber)||custom.valueAsNumber===0){
        this.notice('请输入 5 至 60 的整数。',true);custom.focus();return;
      }
      this.save(custom.valueAsNumber,this.compact);
    };
    custom.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)$('#previewSet').click();};
    $('#previewCompact').onchange=e=>this.save(this.cap,e.target.checked);
    // A mouse click on a preset must not steal a held key from the game.
    for(const node of [button,this.panel])node.addEventListener('mousedown',e=>{
      if(e.target.closest('button')&&document.activeElement.matches('#game,#candidate'))e.preventDefault();
    });
    document.addEventListener('pointerdown',e=>{
      if(!this.panel.hidden&&!button.contains(e.target)&&!this.panel.contains(e.target))this.close();
    });
    document.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&!this.panel.hidden){e.preventDefault();e.stopPropagation();this.close();}
    },true);
    document.addEventListener('visibilitychange',()=>{
      // Browsers may stop animation callbacks entirely in background tabs.
      if(document.hidden)this.app.mix.silence();
      else{
        const now=performance.now(),review=app.review;
        review.previous=(review.compare.takeover||app.player).previous=now;
      }
      this.reset();this.refresh();
    });
    const observer=new ResizeObserver(()=>this.position());
    // Once the viewport hits its minimum width, only its docks resize.
    for(const dock of $$('#viewbar,#left,#right,#bottom'))observer.observe(dock);
  }
  configure(prefs){
    this.saved=prefs;
    this.compact=prefs.compact;
    this.limit(prefs.limit);
  }
  limit(cap){
    if(!valid(cap))throw Error('预览上限无效。');
    if(this.cap!==cap){this.cap=cap;this.reset();}
    this.customValue();
    this.refresh();this.render();
    return this.summary();
  }
  async save(cap,compact){
    if(this.saving)return;
    this.saving=true;
    const controls=$$('button:not(#previewClose),input',this.panel);
    for(const el of controls)el.disabled=true;
    try{
      const result=await this.app.op('preview.save',{revision:this.saved.revision,limit:cap,compact},undefined,e=>{
        this.notice(e.info?.code==='stale_preview'?'其他窗口已改动偏好，已重新读取，请核对后重试。':'偏好未保存。'+e.message,true);
      });
      if(result){
        this.configure(result);
        this.notice('已保存到本机，重开工作台仍有效。');
      }else{
        const latest=await this.app.op('preview.get');
        if(latest)this.configure(latest);
      }
    }finally{
      this.saving=false;
      for(const el of controls)el.disabled=false;
      this.render();
    }
  }
  customValue(){
    $('#previewCustom').value=[0,30,60].includes(this.cap)?'':this.cap;
  }
  // Use the same accumulated simulation time that drives the player. Gating
  // a second time against RAF timestamps jitters on 120/144/160 Hz displays.
  // A late batch may span several deadlines. Present its final tick just once.
  due(frames){
    this.refresh();
    if(!this.cap)return true;
    const rate=60*this.speed;
    this.credit+=frames*this.cap;
    if(this.credit<rate)return false;
    this.credit%=rate;
    return true;
  }
  reset(){
    this.points.length=0;
    this.steps=0;this.credit=0;this.lastUpdate=null;
  }
  progress(player,advanced,drawn){
    if(player!==(this.app.review.compare.takeover||this.app.player))return;
    const time=performance.now();
    this.refresh(time);
    if(this.phase!=='sampling')return;
    this.steps+=advanced;
    if(!drawn)return;
    // This timestamp follows the successful drawImage, never the RAF callback.
    const points=this.points;
    points.push({time,steps:this.steps});
    while(points.length>2&&(points[1].time<=time-WINDOW_MS||points.length>180))points.shift();
  }
  refresh(now=performance.now()){
    const app=this.app,r=app.review,c=r.compare,p=c.takeover||app.player;
    const mode=c.takeover?'takeover-'+p.side:c.active?'compare':r.active?'review':'game';
    const speed=r.active&&!c.takeover?r.speed:p.speed;
    const playing=r.active&&!c.takeover?r.playing:p.playing;
    const phase=!app.connected?'offline':!this.busy.hidden||!p.last?'loading':document.hidden?'background':
      p.target.hidden?'scene':!playing?p.ticks||r.active?'paused':'ready':r.active&&!c.takeover&&r.tail?'tail':'sampling';
    if(phase!==this.phase||mode!==this.mode||speed!==this.speed){
      this.reset();
      this.phase=phase;this.mode=mode;this.speed=speed;
    }
    // Throttle DOM updates, independently of the samples themselves.
    if(this.lastUpdate!=null&&(phase!=='sampling'||now-this.lastUpdate<200))return;
    this.lastUpdate=now;
    const points=this.points,first=points[0],last=points.at(-1);
    const ms=first?last.time-first.time:0,intervals=Math.max(0,points.length-1);
    const steps=first?last.steps-first.steps:0;
    const ready=ms>=500&&intervals>=3&&now-last.time<1000;
    this.data={state:ready?'running':phase,mode,speed,limit:this.cap,frames:points.length,intervals,steps,
      windowMs:round(ms),fromMs:first?round(first.time):null,toMs:last?round(last.time):null,
      fps:ready?round(1000*intervals/ms):null,intervalMs:ready?round(ms/intervals):null,
      stepsPerSecond:ready?round(1000*steps/ms):null};
    this.gaps=ready?points.slice(1).map((p,i)=>p.time-points[i].time):[];
    this.render();
  }
  summary(){
    if(this.app.player.host.clock==='player')return {state:'external',target:this.app.state.target,fps:null,intervalMs:null,stepsPerSecond:null};
    this.refresh();
    return this.data;
  }
  mount(){
    if(!this.app.player.supports('previewLimit'))return;
    const bar=$('#viewbar'),anchor=$('[data-action="expand"]',bar);
    const visible=!$('#game').hidden||!$('#candidate').hidden;
    if(visible&&anchor)anchor.before(this.button);
    else this.button.remove();
    this.refresh();this.position();
  }
  position(){
    const panel=this.panel;
    if(panel.hidden)return;
    const bar=$('#viewbar').getBoundingClientRect();
    const right=$('#right').getBoundingClientRect(),left=$('#left').getBoundingClientRect();
    const bottom=$('#bottom').getBoundingClientRect();
    const anchor=this.button.isConnected?this.button.getBoundingClientRect().right:bar.right;
    // Compact controls, including their hit areas, need 210 × 208 px.
    const side=[right,left].find(r=>r.width>=216&&r.bottom-bar.bottom>=212);
    let width=Math.min(302,innerWidth-12),top=bar.bottom,end=innerHeight-6;
    let x=anchor-width,placement='overlay';
    if(side){
      width=Math.min(width,side.width-6);
      x=side===right?side.left:side.right-width;
      placement=side===right?'right':'left';
      end=side.bottom-4;
    }else if(bottom.width>=530&&bottom.height>=188){
      // Leave the dock tabs and the timeline transport accessible.
      placement='bottom';
      width=Math.min(680,bottom.width-12);
      x=clamp(anchor-width,bottom.left+6,bottom.right-width-6);
      top=bottom.top+72;end=bottom.bottom-4;
    }
    panel.dataset.placement=placement;
    panel.classList.toggle('dense',width<272||end-top<322);
    panel.style.width=width+'px';
    panel.style.maxHeight=Math.max(0,end-top)+'px';
    panel.style.left=clamp(x,6,innerWidth-width-6)+'px';
    panel.style.top=top+'px';
  }
  open(){
    if(!this.app.player.supports('previewLimit')){this.app.toast('播放器自行呈现画面。按 F8 取回当前画面。');return;}
    this.panel.hidden=false;
    this.button.setAttribute('aria-expanded','true');
    this.notice('');
    this.customValue();
    this.render();this.position();
    if(document.activeElement===this.button)$('[data-limit].on',this.panel)?.focus();
  }
  close(){
    if(this.panel.contains(document.activeElement)&&this.button.isConnected)this.button.focus({preventScroll:true});
    this.panel.hidden=true;this.button.setAttribute('aria-expanded','false');
  }
  notice(text,error=false){
    $('#previewNotice').textContent=text;
    $('#previewNotice').classList.toggle('error',error);
  }
  render(){
    if(this.app.player.host.clock==='player'){
      const hint=$('#previewLine');
      if(hint)hint.textContent=this.app.player.host.label+' 播放器自行呈现画面。此处只统计工作台耗时。';
      return;
    }
    const d=this.data;
    if(!d)return;
    const live=d.state==='running',cap=this.cap?'上限 '+this.cap:'自动';
    const rate=live?value(d.fps)+' FPS':'FPS · '+labels[d.state];
    const interval=live?' · '+value(d.intervalMs)+' ms':'';
    const button=this.button;
    button.dataset.state=d.state;button.dataset.limit=String(this.cap);
    button.disabled=this.app.closed||!this.app.connected||!this.busy.hidden;
    button.classList.toggle('compact',this.compact);
    button.title='游戏预览　'+rate+interval+' · '+cap+'　点击调整上限';
    $('.preview-rate',button).textContent=this.compact?'FPS':rate;
    $('.preview-interval',button).textContent=interval;
    $('.preview-cap',button).textContent=' · '+cap;
    const line=$('#previewLine');
    if(line)line.textContent='游戏预览　'+rate+interval+' · '+cap+
      (live?' · '+value(d.stepsPerSecond)+' 步/s · 近 '+(d.windowMs/1000).toFixed(1)+' 秒':'');
    if(this.panel.hidden)return;
    $('#previewState').textContent=labels[d.state]+(live?' · '+d.speed+'×':'')+' · '+cap;
    $('#previewFps').textContent=value(d.fps);
    $('#previewMs').textContent=value(d.intervalMs);
    $('#previewSteps').textContent=value(d.stepsPerSecond);
    $('#previewRange').textContent=live?'近 '+(d.windowMs/1000).toFixed(1)+' 秒　'+d.frames+' 幅画面 · '+d.steps+' 步':
      d.state==='sampling'?'等待连续画面…':'切至游戏视口，按 F5 播放后开始采样。';
    if(!this.saving)$('#previewCompact').checked=this.compact;
    for(const el of $$('[data-limit]',this.panel)){
      el.classList.toggle('on',+el.dataset.limit===this.cap);
      el.setAttribute('aria-pressed',String(+el.dataset.limit===this.cap));
    }
    const gaps=this.gaps;
    const scale=Math.max(35,...gaps);
    $('#previewChart polyline').setAttribute('points',live?gaps.map((n,i)=>
      round(i*280/(gaps.length-1))+','+round(38-36*n/scale)).join(' '):'');
    if(live)$('#previewRange').textContent+=' · 最长 '+value(Math.max(...gaps))+'\u00a0ms';
  }
}
