import {$,esc,num,errorLabel} from './ui.js';
import {sample as motion} from './motion-data.js';
import {choices} from './focus.js';
import {recordedRoom} from './motion-replay.js';
import {cameraKey} from './sequence-data.js';
import {follow} from './sequence-follow.js';

// The replay is a temporary backdrop. Only ordinary keys enter sequence
// history. Detaching it never seeks the user's player or publishes a file.
export class Tracking{
  constructor(t){
    this.t=t;
    this.room=recordedRoom(t.app);
    if(!this.room||this.room.start>=this.room.end)return;
    const {start,end}=this.room;
    const entity=t.live.entities[t.id];
    const id=entity?.mesh?.model&&!entity.mesh.model.startsWith('@')?t.id:'';
    this.options={id,node:'',start:Math.max(start,end-180),end,smooth:9,stride:6,mode:'track',lift:0};
  }
  mount(){
    const host=$('#seqTracking');
    if(!this.options){
      host.innerHTML='<p class="hint">试玩一段后暂停，可从录制中提取人物跟拍镜头。</p>';
      return;
    }
    const {t,room,options:v}=this;
    const input=(key,label,lo,hi,step=1)=>`<label>${label}<input id="take-${key}" type="number"
      aria-label="跟拍${label}" value="${v[key]}" min="${lo}" max="${hi}" step="${step}"></label>`;
    host.innerHTML=`<details id="seqFollow">
      <summary>实战跟拍 <span>T${room.start} – ${room.end}</span></summary>
      <div class="seq-line">
        <input id="takeActor" value="${esc(v.id)}" list="takeActors" aria-label="跟拍对象" placeholder="模型对象 ID">
        <datalist id="takeActors"></datalist>
        <input id="takeNode" value="${esc(v.node)}" list="takeNodes" aria-label="跟拍挂点" placeholder="原点或骨骼">
        <datalist id="takeNodes"></datalist>
      </div>
      <div class="seq-line">${input('start','起点 T',room.start,room.end-1)}${input('end','终点 T',room.start+1,room.end)}</div>
      <div class="seq-line">
        <select id="takeMode" aria-label="跟拍方式">
          <option value="track">随目标移动</option><option value="tripod">原地转向</option>
        </select>
        ${input('lift','目标升高 m',-1e5,1e5,'any')}
      </div>
      <div class="seq-line">${input('smooth','平滑 步',0,30)}${input('stride','键距 步',1,60)}</div>
      <p class="hint">从序列开头替换镜头轨，保留其他轨道。跟移沿用当前拍摄方向和距离。留空挂点取模型原点。</p>
      <div class="seq-line"><button id="seqFit" class="primary">生成跟拍</button><span id="takeStats"></span></div>
    </details>`;
    const details=$('#seqFollow'),id=$('#takeActor'),node=$('#takeNode');
    let names=[],labels;
    const actors=(search='')=>{
      const list=$('#takeActors'),q=search.toLowerCase();
      list.replaceChildren();
      for(const key in t.live.entities){
        const file=t.live.entities[key].mesh?.model;
        if(file&&!file.startsWith('@')&&key.toLowerCase().includes(q))list.append(new Option(key,key));
        if(list.children.length>=96)break;
      }
    };
    const nodes=async()=>{
      const key=id.value,e=t.live.entities[key];
      const list=$('#takeNodes');
      names=[];labels=null;
      list.replaceChildren();
      if(!e?.mesh?.model||e.mesh.model.startsWith('@'))return;
      try{
        const {motion:info}=await motion(t.player.api,{id:key},{info:true});
        if(!id.isConnected||key!==id.value)return;
        names=info.nodes.map(n=>n[1]).filter(Boolean);
        labels=info.nodeLabels;
        choices(list,names,node.value,labels);
        if(!v.node&&!v.explicit&&!this.pending){
          const view=t.player.observer.framedCamera(key,t.camera,[key]);
          if(view)$('#take-lift').value=v.lift=num(view.target[1]-info.origin[1]);
        }
      }catch(error){t.message(errorLabel(error),true);}
    };
    details.ontoggle=()=>{
      if(!details.open||!details.isConnected)return;
      actors();nodes();
    };
    id.oninput=()=>{
      actors(id.value);v.id=id.value;v.node=node.value='';
      names=[];labels=null;$('#takeNodes').replaceChildren();
      v.explicit=false;v.lift=0;$('#take-lift').value=0;
    };
    id.onchange=nodes;
    node.oninput=()=>{
      v.node=node.value;
      choices($('#takeNodes'),names,node.value,labels);
      if(!v.explicit)$('#take-lift').value=v.lift=0;
    };
    node.onchange=()=>{if(!node.value)nodes();};
    for(const k of ['start','end','stride','smooth','lift']){
      const field=$('#take-'+k);
      field.oninput=()=>{v[k]=field.valueAsNumber;if(k==='lift')v.explicit=true;};
    }
    const mode=$('#takeMode');
    mode.value=v.mode;mode.onchange=()=>{v.mode=mode.value;};
    $('#seqFit').onclick=()=>this.pending?this.cancel():this.launch();
    this.update();
  }
  update(){
    const button=$('#seqFit');
    if(!button)return;
    for(const input of $('#seqFollow').querySelectorAll('input,select'))input.disabled=!!this.pending;
    button.textContent=this.pending?'取消提取':this.t.cameraReplay?'重新生成':'生成跟拍';
    const stats=$('#takeStats'),report=this.t.cameraReplay?.report;
    stats.removeAttribute('title');
    if(this.pending)stats.textContent='独立回放中…';
    else if(report){
      const {framing:f,generated}=report;
      stats.textContent='已生成 '+generated.length+' 键 · 入框 '+f.inside+'/'+f.steps;
      stats.title='仅检查目标点投影，不判断遮挡。生成时的构图偏差中位数 '+
        (f.medianPx===null?'不可用':num(f.medianPx)+' px')+'。后续手动编辑不更新此读数。';
    }else stats.textContent='最长 600 步，可一次撤销';
  }
  cancel(){
    this.pending?.abort();this.pending=null;
    this.update();
  }
  release(){
    this.controller?.abort();
    this.controller=null;
    this.t.cameraReplay=null;
    this.t.reference=null;
    this.t.frame.classList.remove('paired');
  }
  refresh(){
    const {t}=this,active=!!t.cameraReplay;
    const back=$('#seqReturn'),focus=$('#trialFocus');
    if(back)back.hidden=!active;
    if(focus)focus.hidden=active;
    const game=$('#lightSource option[value="game"]');
    if(game)game.textContent=active?'冻结帧机位':'玩家镜头';
    this.update();
  }
  detach(){
    this.cancel();this.release();this.refresh();
    this.t.schedule();
  }
  async launch(){
    const {t,room}=this,{seq}=t;
    t.stopClock();
    const {current,at}=seq;
    const invalid=$('#seqFollow input:invalid');
    if(invalid){invalid.reportValidity();return;}
    const controller=this.pending=new AbortController();
    this.update();
    try{
      const {id,node,start,end,smooth,stride,lift,mode}=this.options;
      if(!id)throw Error('请选择要跟拍的模型对象。');
      const args={id,node,scene:room.scene,generation:room.generation,ticks:t.player.ticks,
        replay:{start,end},at:seq.begin,smooth,stride,mode,offset:[0,lift,0],camera3d:cameraKey(t.camera)};
      const take=await follow(t.app,args,controller.signal);
      if(!t.desk.isConnected||seq!==t.seq||current!==seq.current||at!==seq.at||this.pending!==controller)
        throw Error('序列已变化，请重新提取。');
      t.edit(()=>{
        seq.path(take.report.generated);
        this.release();
        this.controller=controller;
        t.cameraReplay=take;
        this.refresh();
      },'已替换镜头轨 · 画面同步录制，空格播放。'+
        (t.reviewClip?'带回编辑会暂存到当前页面，结束回看后可另存。':'保存时只写镜头键和原有轨道。'));
    }catch(error){
      if(this.pending===controller&&t.desk.isConnected)t.message(errorLabel(error),true);
    }finally{
      if(this.controller!==controller)controller.abort();
      if(this.pending===controller){this.pending=null;this.update();}
    }
  }
}
