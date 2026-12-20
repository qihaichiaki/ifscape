import {$,$$,icon,num,esc,errorLabel} from './ui.js';
import {sample,tracks,startKeys,cameraKey} from './sequence-data.js';

const prefix='assets/sequences/';
const basename=file=>file.slice(prefix.length,-5);
const vec=(name,label)=>`<div class="seq-vec"><span>${label}</span>${['X','Y','Z'].map((axis,i)=>
  `<label class="component axis-${i}"><span>${axis}</span><input type="number" required step="any" aria-label="${label} ${axis}"
    data-camera="${name}" data-axis="${i}"></label>`).join('')}</div>`;

export const editorHead=`<div class="lighting-budget" hidden></div>
  <div class="seq-head">
    <div class="seq-line">${icon('folder',14)}
      <select id="seqOpen" aria-label="打开已有序列"></select>
      <button id="seqNew" title="从当前镜头新建序列">${icon('plus',13)}新建</button></div>
    <div class="seq-line"><label for="seqName">文件名</label><input id="seqName" maxlength="80" spellcheck="false">.json
      <select id="seqBasis" aria-label="首键缺省值的来源" title="每条轨道首键缺省的字段从何处继承。只影响预览。">
        <option value="scene">继承开局</option><option value="live">继承现场</option>
      </select>
    </div>
  </div>
  <div class="seq-key">
    <div class="seq-line"><strong id="seqMarker"></strong>
      <span class="push"></span><span id="seqCount" class="muted"></span></div>
    <div class="seq-line">
      <label title="移动整个组合键">秒 <input id="seqKeyAt" type="number" step="any" aria-label="组合键秒数"></label>
      <select id="seqEase" aria-label="出键插值" title="从这个组合键到各轨道的下个键">
        <option value="smooth">缓入缓出</option><option value="spline">镜头曲线</option>
        <option value="linear">线性</option><option value="hold">保持 · 切换</option>
      </select>
      <button id="seqRemove" title="移除当前轨道此处的键">${icon('trash',13)}删键</button>
    </div>
  </div>`;

export class SequencePane{
  constructor(t){
    this.t=t;
    this.name=$('#seqName');
    this.open=$('#seqOpen');
    $('#seqBasis').onchange=e=>{
      t.basis=e.target.value;
      t.setup();
      t.reference=t.plotted=null;
      t.schedule();
    };
    this.open.onchange=()=>{
      const file=this.open.value;
      this.open.value=this.file||'';
      if(file)t.confirm(()=>this.load(file));
    };
    this.name.oninput=()=>{this.updateCode();t.schedule();};
    $('#seqNew').onclick=()=>t.confirm(()=>this.newFile());
    $('#seqKeyAt').onchange=e=>t.retime(e.target.valueAsNumber);
    $('#seqKeyAt').onkeydown=e=>{if(e.key==='Enter')e.target.blur();};
    $('#seqEase').onchange=e=>t.retime(t.seq.at,e.target.value);
    $('#seqRemove').onclick=()=>t.edit(()=>t.seq.remove(t.section));
    this.choose();
  }
  choose(file='',source=null){
    this.file=file;
    this.source=source;
    const list=[...this.t.files.keys()].filter(k=>k.startsWith(prefix)&&k.endsWith('.json')&&!k.slice(prefix.length).includes('/'));
    this.open.innerHTML='<option value="" disabled>打开已有序列…</option>'+list.map(key=>
      `<option value="${esc(key)}">${esc(basename(key))}</option>`).join('');
    this.open.value=file;
    this.open.disabled=!list.length;
    let suggested='shot';
    const taken=new Set(list.map(k=>k.toLowerCase()));
    for(let i=2;taken.has(prefix+suggested+'.json');i++)suggested='shot-'+i;
    this.name.value=file?basename(file):suggested;
    this.initialName=this.name.value;
    this.updateCode();
  }
  get destination(){return prefix+this.name.value.trim()+'.json';}
  get dirty(){return this.name.value!==this.initialName||this.t.seq.dirty;}
  get changed(){return this.file!==this.destination||this.t.seq.dirty;}
  newFile(){
    const t=this.t;
    this.choose();
    t.replace(startKeys(t.camera));
  }
  async load(file){
    const t=this.t;
    t.stopClock();
    t.desk.inert=true;
    const data=await t.app.op('sequence.read',{file},undefined,e=>t.message(errorLabel(e),true));
    try{
      if(!data||!t.desk.isConnected||!t.dialog.open)return;
      if(data.stamp!==t.s.stamp||data.revision!==t.s.revision)throw Error('源文件版本已变化，请关闭后重试。');
      await sample(t.player.api,{...t.base,keys:data.keys});
      if(!t.desk.isConnected||!t.dialog.open)return;
      this.choose(file,data.source);
      t.replace(data.keys);
    }catch(error){t.message('保留原文件，请另存。'+errorLabel(error),true);}
    finally{t.desk.inert=false;}
  }
  update(){
    const t=this.t,{seq,section}=t,active=seq.active;
    const cut=!!active?.cutFrom;
    $('#lightSplit').title=cut?'在同一时刻对比前镜与后镜':'对比序列首帧与当前画面';
    const name=k=>cut&&k==='camera3d'?(seq.before?'前镜终点':'后镜起点'):tracks[k];
    $('#seqMarker').textContent=active?Object.keys(tracks).filter(k=>active[k]).map(name).join(' · '):
      '调整即记键';
    $('#seqCount').textContent=seq.keys.length+' 个时刻';
    const at=$('#seqKeyAt');
    if(document.activeElement!==at)at.value=active?active.at:'';
    at.disabled=$('#seqEase').disabled=!active;
    $('#seqEase').value=active?.ease||'smooth';
    const remove=$('#seqRemove');
    remove.title=cut&&section==='camera3d'?'移除这个切点的前后镜头，保留同刻其他轨道':'移除 '+tracks[section]+' 键，同一时刻的其他轨道不变';
    remove.disabled=!active?.[section]||seq.keys.length===1&&Object.keys(tracks).filter(k=>active[k]).length===1;
    const split=$('#seqCut');
    if(split){
      const earlier=seq.keys.some(k=>k.at<seq.at&&k.camera3d);
      $('#seqShots').hidden=!cut;
      $('#seqTemplates').hidden=cut;
      split.disabled=!earlier||t.readBack;
      split.title=earlier?'用当前取景结束前镜。再拖动画面或选书签作为新机位。':'先移到首个镜头键之后';
      $('#seqBefore').setAttribute('aria-pressed',seq.before);
      $('#seqAfter').setAttribute('aria-pressed',!seq.before);
      $('#seqJoin').textContent=seq.before?'只留前镜':'只留后镜';
    }
    this.name.title=this.destination;
    this.title();
  }
  title(){
    const {t}=this,flag=this.dirty?' ●':'';
    const take=t.cameraReplay;
    const clock=take?'实战 T'+take.tick(t.seq.at)+' · '+take.report.id+(take.report.node?' / '+take.report.node:''):
      '冻结于第 '+t.player.ticks+' 步';
    $('.dialog-head strong',t.dialog).textContent='镜头序列'+flag+'　·　'+clock;
  }
  camera(){
    const {t}=this;
    const paths=t.s.assets.filter(f=>f.type==='json'&&f.path.startsWith('assets/')&&!f.path.startsWith(prefix));
    t.panel.innerHTML=`<h3>运镜轨迹 <span>俯视 · 单击定位</span></h3>
      <canvas id="seqPlot" title="横向 X，纵向 Z。圆点为引擎采样，白色标记为当前视线。"></canvas>
      <div class="seq-line seq-template" id="seqTemplates">
        <button id="seqStill" title="将镜头轨换成当前取景">固定镜头</button>
        <button id="seqPush" title="从当前取景缓慢推近">轻推镜头</button>
        <button id="seqCut">＋ 硬切</button>
      </div>
      <div class="seq-line seq-template" id="seqShots" hidden>
        <button id="seqBefore" title="检查与调整切换前的终点">前镜终点</button>
        <button id="seqAfter" title="切换到此刻实际播放的新镜头">后镜起点</button>
        <button id="seqJoin" title="移除硬切，保留当前机位作为普通镜头键"></button>
      </div>
      <section id="seqTracking"></section>
      <h3>机位与朝向 <span>世界坐标</span>
        <button id="seqAim" aria-pressed="false" title="点选画面中的物体表面，设为注视目标。Ctrl + 单击也可直接取点。">取目标</button></h3>
      ${vec('eye','机位')+vec('target','目标')+vec('up','上方')}
      <label class="seq-line"><input id="seqOrtho" type="checkbox">正交投影</label>
      <section id="seqOptics"></section>
      <details id="seqPathPanel"><summary>路径转镜头</summary>
        <select id="seqPath" aria-label="路径来源">
          <option value="">本序列的机位点</option>
          ${paths.map(f=>`<option value="${esc(f.path)}">${esc(f.path.slice(7))}</option>`).join('')}
        </select>
        <div class="seq-line"><label>时长 s <input id="seqLength" type="number" step="any" min=".01" max="86400"
          value="${num(Math.max(.01,t.seq.end-t.seq.begin||4))}"></label>
          <label>键数 <input id="seqKeys" type="number" min="2" max="128" value="24"></label></div>
        <label class="seq-line"><input id="seqFixed" type="checkbox" checked>始终看向当前目标</label>
        <button id="seqGenerate">用等距机位替换镜头轨</button>
        <p class="hint">原生曲线按距离取点，键间直线近似。保留其他轨道及重合时刻的插值。</p>
      </details>
      <details id="seqScript"><summary>在 Lua 中播放</summary>
        <textarea readonly rows="6" spellcheck="false" aria-label="序列调用代码"></textarea>
        <p class="hint">先保存文件，再把两行分别放到脚本 start 和 update 中。取样后不要再用其他逻辑覆盖镜头。</p>
      </details>
      <p class="hint">直接拖动画面即可记键。左右键单步，按住 Shift 跳到相邻键。拖动菱形可移动整个组合键。</p>`;
    t.optics.mount($('#seqOptics'));
    t.tracking.mount();
    $('#seqCut').onclick=()=>t.edit(()=>t.seq.cut(t.camera),'前镜终点已固定 · 拖动画面或从左上角选书签，设置后镜起点');
    $('#seqBefore').onclick=()=>t.side(true);
    $('#seqAfter').onclick=()=>t.side(false);
    $('#seqJoin').onclick=()=>t.edit(()=>t.seq.join(),'已保留当前机位，前后镜头重新插值');
    for(const [id,push] of [['seqStill',false],['seqPush',true]]){
      $('#'+id).onclick=()=>t.edit(()=>{
        const keys=startKeys(t.camera,push),{begin,end}=t.seq;
        keys[0].at=begin;
        if(push)keys[1].at=end>begin?end:begin+4;
        t.seq.path(keys);
      });
    }
    $('#seqGenerate').onclick=()=>this.path();
    $('#seqAim').onclick=()=>t.aimMode(!t.aiming);
    $('#seqScript textarea').onfocus=e=>e.target.select();
    $('#seqPlot').onclick=e=>{
      const c=e.target,r=c.getBoundingClientRect(),i=c.points?.reduce((pick,[x,y],index)=>{
        const d=Math.hypot(e.clientX-r.left-x,e.clientY-r.top-y);
        return d<pick.d?{index,d}:pick;
      },{d:24}).index;
      if(i!==undefined)t.seek(t.plotTimes[i]);
    };
    this.coordinates();
    this.updateCode();
  }
  coordinates(active){
    const {t}=this;
    for(const input of $$('[data-camera]',t.panel)){
      if(input!==active)input.value=num(t.camera[input.dataset.camera][+input.dataset.axis]);
    }
    if($('#seqOrtho'))$('#seqOrtho').checked=t.camera.ortho;
  }
  updateCode(){
    const code=$('#seqScript textarea');
    if(code)code.value='-- start(c)\nc.sequence3D("shot", c.readJson('+JSON.stringify(this.destination)+
      '))\n\n-- update(c)\nc.sample3D("shot", c.worldTime)';
  }
  async path(){
    const {t}=this,{seq}=t;
    t.stopClock();
    const file=$('#seqPath').value;
    const args={count:$('#seqKeys').valueAsNumber,duration:$('#seqLength').valueAsNumber,start:seq.begin};
    if($('#seqFixed').checked)args.target=t.camera.target;
    try{
      t.desk.inert=true;
      if(file){
        const data=await t.app.op('sequence.read',{file,kind:'path'},undefined,e=>t.message(errorLabel(e),true));
        if(!data||!t.desk.isConnected||!t.dialog.open)return;
        if(data.stamp!==t.s.stamp||data.revision!==t.s.revision)throw Error('路径已更新，请重试。');
        args.path=data.path;
      }else{
        const keys=seq.keys.filter(k=>k.camera3d);
        if(keys.some(k=>k.cutFrom))throw Error('硬切的机位不能连成一条路径。请先合并切点，或选择外部路径。');
        if(keys.length<2||keys.length>128)throw Error('请选择 2 到 128 个不同的机位。');
        const points=[];
        for(let i=0;i<keys.length;i+=64){
          const times=keys.slice(i,i+64).map(k=>k.at);
          const rows=(await sample(t.player.api,{...t.base,keys:seq.keys,times,cameraOnly:true})).sequence.samples;
          points.push(...rows.map(k=>k.camera3d.eye));
        }
        args.path=points;
      }
      if(!Number.isInteger(args.count)||!Number.isFinite(args.duration))throw Error('请填写键数和时长。');
      const {generated,distance}=(await sample(t.player.api,{...t.base,...args})).sequence;
      if(!t.desk.isConnected||!t.dialog.open)return;
      generated[0].camera3d={...cameraKey(t.camera),...generated[0].camera3d};
      t.edit(()=>seq.path(generated),'路径 '+num(distance)+' m · 已生成 '+generated.length+' 个镜头键');
    }catch(error){t.message(errorLabel(error),true);}
    finally{t.desk.inert=false;}
  }
}
