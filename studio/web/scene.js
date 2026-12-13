import {$,btn,esc,clamp,ptr,num} from './ui.js';
import {mapPoint} from './player.js';
import {add,sub,unit,units,dot,len,mul,dist,pose,world,midpoint,rad,deg,rotate,cameraBasis,
        lens,round,angles,rotation,mm,transpose,inverseVec} from './geometry.js';
import {Guides} from './guides.js';
import {captureKey,formatKey,flightHint} from './shortcuts.js';

const property={move:'position',rotate:'rotation',scale:'scale'};
const names={move:'移动',rotate:'旋转',scale:'缩放'};
const inside=([x,y],canvas)=>x>=0&&y>=0&&x<canvas.width&&y<canvas.height;
const locked=(e)=>e.isComposing||e.target.closest?.('input,textarea,select,[contenteditable=true]');

export class Scene{
  keys=new Set();
  constructor(player){
    this.player=player;
    this.app=player.app;
    this.root=$('#scene');
    this.canvas=player.overlay;
    this.guides=new Guides(this);
    this.bind();
  }
  reset(){
    clearTimeout(this.wheelTimer);
    this.clearFlight();
    this.draft=this.preview=this.drag=this.hit=null;
    this.keys.clear();
  }
  camera(){
    const s=this.app.state;
    return this.draft||s.editorCamera;
  }
  box(e){
    return e.mesh&&this.app.state.assets.find(f=>f.path===e.mesh.model)?.box;
  }
  anchor(e,tr){
    const box=this.box(e);
    return box?world(tr,midpoint(...box)):e.mesh&&this.hit?.id===e.id&&this.hit.surface?.local?
      world(tr,this.hit.surface.local):tr.origin;
  }
  hidden(){
    const s=this.app.state,v=s.view;
    const set=new Set(v.hidden),entities=this.player.last?.entities||{};
    for(const e of Object.values(entities)){
      if(e.sprite&&v.hiddenLayers.includes(e.sprite.layer))set.add(e.id);
      for(let p=e.parent;p;p=entities[p]?.parent)if(set.has(p)){set.add(e.id);break;}
    }
    return [...set];
  }
  request(game=false){
    return game?{op:'observe'}:{op:'observe',['camera'+this.app.state.dimension]:this.camera(),
      hidden:this.hidden(),preview:this.preview||{}};
  }
  render(force=false){
    if(!this.player.api||!this.player.last||!force&&this.app.state.view.mode==='game')return;
    const result=this.player.api.control(this.request());
    if(!result.ok)throw Error(result.errors?.join(' ')||'场景绘制失败。');
    this.player.scene.getContext('2d',{alpha:false}).drawImage(this.player.canvas,0,0);
    this.guides.draw();
    const cam=this.camera();
    $('#sceneLabel').textContent=cam.center?'2D  ·  '+Math.round(cam.zoom*100)+'%':cam.ortho?'正交':'透视  ·  '+num(cam.fov)+'°';
  }
  pick(point,rect,view='scene'){
    if(!Array.isArray(point)||point.length!==2||!point.every(Number.isFinite))throw Error('需要设计像素坐标。');
    if(!inside(point,this.canvas))return {id:'',surface:null,bounds:null,coverage:[],reason:'outside'};
    const args={...this.request(view==='game'),point};
    if(rect)args.rect=rect;
    const result=this.player.api.control(args);
    if(!result.ok)throw Error(result.errors?.join(' ')||'拾取失败。');
    return result.pick;
  }
  update(camera){
    this.draft=camera;
    this.render();
  }
  async finishView(){
    clearTimeout(this.wheelTimer);
    if(!this.draft||this.pendingView===this.draft)return;
    const camera=this.draft;
    this.pendingView=camera;
    await this.app.op('view',{camera});
    if(this.pendingView===camera)this.pendingView=null;
    if(this.draft===camera){this.draft=null;this.render();}
  }
  async setCamera(camera){
    this.draft=null;
    return this.app.op('view',{camera});
  }
  focus(){
    const id=this.app.state.selection,entities=this.player.last.entities,e=entities[id],cam=this.camera();
    if(!e)return this.setCamera({});
    const tr=pose(entities,id),p=this.anchor(e,tr),box=this.box(e);
    let next;
    if(cam.center){
      const size=e.sprite?.size||[180,180];
      const zoom=clamp(Math.min(this.canvas.width/(size[0]*len(tr.axes[0])),this.canvas.height/(size[1]*len(tr.axes[1])))*.52,.02,32);
      next={center:p.slice(0,2),zoom};
    }else{
      const span=box?len(sub(...box).map((v,i)=>v*len(tr.axes[i]))):3;
      const distance=clamp(.61*span/Math.tan(rad(cam.fov)/2),cam.near*4,cam.far*.85);
      // Move along the line of sight. Keeping the old off-axis tilt when
      // focusing a low object would often put the camera below the floor.
      const dir=unit(sub(p,cam.eye));
      const ray=len(dir)&&Math.abs(dot(dir,unit(cam.up)))<.997?dir:cameraBasis(cam).front;
      next={...cam,target:p,height:Math.max(span*1.24,.1),eye:sub(p,mul(ray,distance))};
    }
    this.setCamera(next);
  }
  projection(){
    const cam=this.camera();
    if(cam.center)return;
    const {front}=cameraBasis(cam),k=Math.tan(rad(cam.fov)/2)*2;
    this.setCamera({...cam,ortho:!cam.ortho,...(cam.ortho?
      {eye:sub(cam.target,mul(front,cam.height/k))}:{height:dist(cam.eye,cam.target)*k})});
  }
  wheel(e){
    if(!this.player.api||this.drag||this.app.review?.marking)return;
    e.preventDefault();
    const cam=this.camera(),k=Math.exp(-clamp(e.deltaY*(e.deltaMode?20:1),-360,360)*.0018);
    if(cam.center){
      const c=this.canvas,p=mapPoint(c,e),point=lens(cam,c.width,c.height).unproject(p).slice(0,2);
      const zoom=clamp(cam.zoom*k,.02,80);
      this.update({center:add(point,mul(sub(cam.center,point),cam.zoom/zoom)),zoom});
    }else if(cam.ortho)this.update({...cam,height:clamp(cam.height/k,.01,cam.far*2)});
    else {
      const d=clamp(dist(cam.eye,cam.target)/k,cam.near*1.5,cam.far*.95);
      this.update({...cam,eye:sub(cam.target,mul(cameraBasis(cam).front,d))});
    }
    clearTimeout(this.wheelTimer);
    this.wheelTimer=setTimeout(()=>this.finishView(),145);
  }
  navigate(dx,dy){
    const {kind}=this.drag,cam=this.camera();
    const l=lens(cam,this.canvas.width,this.canvas.height);
    if(kind==='pan'){
      const delta=mul(sub(mul(l.up,dy),mul(l.right,dx)),l.pixel(cam.target));
      this.update(cam.center?{...cam,center:add(cam.center,delta)}:
        {...cam,eye:add(cam.eye,delta),target:add(cam.target,delta)});
    }else {
      const dir=sub(cam.target,cam.eye),axis=unit(cam.up);
      let v=rotate(dir,axis,-dx*.004/this.guides.u);
      const right=cameraBasis({...cam,target:add(cam.eye,v)}).right;
      const raised=rotate(v,right,-dy*.004/this.guides.u);
      if(Math.abs(dot(unit(raised),axis))<.998)v=raised;
      this.update({...cam,...(kind==='orbit'?{eye:sub(cam.target,v)}:{target:add(cam.eye,v)})});
    }
  }
  canFly(){
    return this.app.state?.dimension==='3d'&&!this.root.hidden&&this.player.last&&
      !this.app.review?.marking&&!this.app.review?.compare.active&&!$('#modal').open&&!this.app.closed;
  }
  flightUI(){
    const active=!!this.flying;
    this.root.classList.toggle('flying',active);
    const button=$('[data-action="fly"]');
    if(button){
      button.classList.toggle('on',active);
      button.setAttribute('aria-pressed',String(active));
    }
    const hint=$('#flightHint');
    hint.hidden=!active;
    if(active)hint.textContent=flightHint(this.app.bindings);
  }
  toggleFlight(){
    if(this.flying){this.exitFlight();return;}
    if(this.drag||!this.canFly())return;
    this.keys.clear();
    this.flyTime=0;
    this.flying=true;
    this.root.focus({preventScroll:true});
    this.root.style.cursor='';
    this.flightUI();
  }
  clearFlight(){
    this.flying=false;
    this.keys.clear();
    this.root.style.cursor='';
    this.flightUI();
  }
  exitFlight(){
    if(!this.flying&&this.drag?.kind!=='fly')return;
    const id=this.drag?.pointer;
    this.drag=null;
    if(id!=null&&this.root.hasPointerCapture(id))this.root.releasePointerCapture(id);
    this.clearFlight();
    this.finishView();
  }
  fly(t){
    if(!this.flying&&this.drag?.kind!=='fly')return;
    if(!this.canFly()){this.exitFlight();return;}
    const keys=this.keys,b=this.app.bindings,k=key=>Number(keys.has(b['fly.'+key]));
    const dt=clamp(t-(this.flyTime||t),0,70)/1000;
    this.flyTime=t;
    if(!keys.size||!dt)return;
    const cam=this.camera(),l=cameraBasis(cam);
    const v=add(add(mul(l.front,k('forward')-k('back')),mul(l.right,k('right')-k('left'))),mul(unit(cam.up),k('up')-k('down')));
    if(!len(v))return;
    const fast=b['fly.boost']==='Shift'?keys.has('ShiftLeft')||keys.has('ShiftRight'):k('boost');
    const delta=mul(unit(v),dt*Math.max(1,dist(cam.eye,cam.target)*.45)*(fast?3:1));
    this.update({...cam,eye:add(cam.eye,delta),target:add(cam.target,delta)});
  }
  begin(e){
    if(!e.isPrimary||this.drag||!this.player.last||this.app.review?.marking)return;
    const b=this.app.bindings,button=captureKey(e);
    const plain=b['fly.boost']==='Shift'&&e.shiftKey?button?.replace('Shift+',''):button;
    const hold=b.holdFly&&(button===b.holdFly||plain===b.holdFly);
    if(this.flying){
      if(button!==b.look&&plain!==b.look)return;
    }else if(e.button===2&&!hold&&button!==b.pan&&button!==b.orbit)return;
    e.preventDefault();
    const s=this.app.state;
    this.root.focus({preventScroll:true});
    const p=mapPoint(this.canvas,e),l=this.guides.lens;
    if(!l)return;
    clearTimeout(this.wheelTimer);
    let kind='hit',handle;
    if(this.flying)kind='fly';
    else if(!l.flat&&hold)kind='fly';
    else if(!l.flat&&button===b.orbit)kind='orbit';
    else if(button===b.pan||e.button===0&&(this.keys.has(b.panKey)||s.tool==='hand'))kind='pan';
    else if(e.button===0&&inside(p,this.canvas)){
      const guides=this.guides;
      handle=guides.hit(p);
      if(!handle){
        const hit=this.pick(p);
        if(!hit.id||hit.id!==s.selection||!guides.pivot||!s.document.values.entities[hit.id]){
          this.hit=hit;this.app.select(hit.id);
          if(this.draft)this.finishView();
          return;
        }
        handle={index:s.tool==='rotate'?2:-1,dir:units[2]};
      }
      const id=s.selection,doc=s.document.values.entities;
      const parent=pose(doc,doc[id].parent);
      this.drag={kind:s.tool,p,handle,id,start:p,lens:l,initial:doc[id],parent,revision:s.revision,
        coordinates:s.view.space,localOrientation:rotation(doc[id].rotation),...guides.pivot};
      this.player.operate('pause');
    }else return;
    if(kind!=='hit')this.drag={kind,p,start:p};
    this.drag.pointer=e.pointerId;
    if(!this.flying)this.flyTime=0;
    this.root.setPointerCapture(e.pointerId);
    this.root.style.cursor=kind==='hit'?'grabbing':kind==='fly'?'crosshair':'grab';
  }
  transform(e,p){
    const d=this.drag,{kind,initial,handle,anchor,parent,pivot,lens:l}=d,axis=handle.index;
    const v=sub(p,d.start),snap=this.app.state.view.snap||e.ctrlKey;
    const field=property[kind],base=initial[field],amount=(x,step)=>snap?Math.round(x/step)*step:x;
    let value;
    if(kind==='move'){
      let delta;
      if(axis===-1){
        const each=l.flat?8:.25;
        delta=mul(sub(mul(l.right,v[0]),mul(l.up,v[1])),l.pixel(anchor));
        if(snap)delta=delta.map(x=>amount(x,each));
      }else{
        const screen=sub(handle.points[1],handle.points[0]);
        const k=amount(dot(v,screen)/dot(screen,screen)*76*l.pixel(anchor)*this.guides.u,l.flat?8:.25);
        delta=mul(handle.dir,k);
      }
      value=add(base,inverseVec(parent.axes,delta));
    }else if(kind==='scale'){
      const k=axis===-1?(v[0]-v[1])/(100*this.guides.u):dot(v,unit(sub(handle.points[1],pivot)))/(76*this.guides.u);
      const ratio=Math.max(.01,amount(1+k,.1));
      value=base.map((x,i)=>axis===-1||i===axis?x*ratio:x);
    }else{
      const start=sub(d.start,pivot),now=sub(p,pivot);
      let diff=Math.atan2(now[1],now[0])-Math.atan2(start[1],start[0]);
      if(!l.flat){
        const facing=dot(handle.dir,l.front);
        if(Math.abs(facing)<.12)diff=(v[0]-v[1])/(58*this.guides.u);
        else diff*=Math.sign(facing);
      }
      diff=rad(amount(deg(diff),15));
      const orientation=mm(parent.orientation,d.localOrientation);
      value=l.flat?[base[0],base[1],base[2]+deg(diff)]:
        angles(mm(transpose(parent.orientation),orientation.map(row=>rotate(row,handle.dir,diff))));
    }
    this.preview={id:d.id,[field]:round(value)};
    this.render();
    $('#statusInfo').textContent=names[kind]+'  '+round(value).map(num).join('   ');
  }
  move(e){
    if(!this.player.last||this.app.review?.marking)return;
    const d=this.drag,p=mapPoint(this.canvas,e);
    if(!d){
      if(this.flying)return;
      const handle=this.guides.hit(p),index=handle?.index;
      if(index!==this.guides.hover){this.guides.hover=index;this.guides.draw();}
      this.root.style.cursor=this.app.state.tool==='hand'?'grab':handle?'grab':'default';
      return;
    }
    if(!d.changed&&dist(d.start,p)<2*this.guides.u)return;
    d.changed=true;
    if(property[d.kind])this.transform(e,p);
    else this.navigate(...sub(p,d.p));
    d.p=p;
  }
  async end(cancel=false){
    const d=this.drag;
    if(cancel||(!this.flying&&d?.kind==='fly'))this.keys.clear();
    if(!d)return;
    this.drag=null;
    this.root.style.cursor='';
    $('#statusInfo').textContent='';
    if(property[d.kind]){
      const change=this.preview;
      if(change&&!cancel){
        const field=property[d.kind];
        if(d.revision!==this.app.state.revision)this.app.toast('属性已变化，未覆盖其他修改。',true);
        else await this.app.op('edit',{path:'/entities/'+ptr(d.id)+'/'+field,value:change[field],
          label:names[d.kind]+' · '+d.id},d.revision);
      }
      if(this.preview===change)this.preview=null;
      this.render();
    }else if(cancel){this.draft=null;this.render();}
    else await this.finishView();
  }
  key(e){
    if(locked(e))return;
    const b=this.app.bindings,code=e.code,up=e.type==='keyup';
    const consume=()=>{e.preventDefault();e.stopPropagation();};
    if(up){
      // A modifier can change between keydown and keyup.
      if(this.keys.delete(code)){
        consume();
        if(this.flying&&!this.drag)this.finishView();
      }
      return;
    }
    if(this.flying||this.drag?.kind==='fly'){
      if(code==='Escape'||captureKey(e)===b.fly){
        consume();
        if(!e.repeat)this.exitFlight();
        return;
      }
      if(e.ctrlKey||e.metaKey||e.altKey)return;
      const boost=b['fly.boost']==='Shift'&&/^Shift(Left|Right)$/.test(code);
      if(boost||['forward','back','left','right','up','down','boost'].some(k=>code===b['fly.'+k])){
        consume();
        if(!e.repeat)this.keys.add(code);
        return;
      }
      // Unmapped letters must not switch tools underneath the camera.
      if(!/^F[5-8]$/.test(code))consume();
    }else if(code==='Escape'&&this.drag){consume();this.end(true);}
    else if(code===b.panKey&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey&&
      !(code==='Space'&&this.app.review?.active)&&!this.app.review?.marking){
      consume();if(!e.repeat)this.keys.add(code);
    }
  }
  bind(){
    const root=this.root;
    const interrupt=()=>{
      if(this.flying||this.drag?.kind==='fly')this.exitFlight();
      else this.end(true);
    };
    root.addEventListener('pointerdown',e=>this.begin(e));
    root.addEventListener('pointermove',e=>this.move(e));
    root.addEventListener('pointerup',()=>this.end());
    root.addEventListener('pointercancel',interrupt);
    root.addEventListener('lostpointercapture',e=>{if(this.drag?.pointer===e.pointerId)interrupt();});
    root.addEventListener('contextmenu',e=>e.preventDefault());
    root.addEventListener('wheel',e=>this.wheel(e),{passive:false});
    root.addEventListener('dblclick',e=>{if(!this.flying&&!this.app.review?.marking&&e.button===0&&!e.altKey&&!e.shiftKey&&!e.ctrlKey)this.focus();});
    root.addEventListener('blur',interrupt);
    window.addEventListener('blur',interrupt);
    document.addEventListener('visibilitychange',()=>{if(document.hidden)interrupt();});
    for(const type of ['keydown','keyup'])root.addEventListener(type,e=>this.key(e));
  }
  options(anchor){
    const {app}=this,s=app.state,v=s.view,flat=s.dimension==='2d';
    const toggle=(key,title,shortcut)=>[title,()=>app.op('view',{[key]:!v[key]}),v[key]?'visible':'invisible',shortcut];
    const hint=id=>formatKey(app.bindings[id]);
    const rows=[['聚焦选择',()=>this.focus(),'focus',hint('focus')],['回到场景初始视角',()=>this.setCamera({}),'reset'],
      ['匹配当前玩家镜头',()=>this.setCamera(this.player.last['camera'+s.dimension]),'game'],
      ['将观察镜头应用到场景…',()=>this.apply(),'camera'],null,
      toggle('axes','参考轴'),toggle('grid','网格',hint('grid')),toggle('frustum',flat?'玩家画面边界':'玩家相机视锥'),
      toggle('colliders','碰撞体'),toggle('snap','吸附','Ctrl')];
    if(!flat)rows.splice(1,0,[this.camera().ortho?'切换透视':'切换正交',()=>this.projection(),'cube',hint('projection')]);
    const layers=[...new Set(Object.values(this.player.last.entities).filter(e=>e.sprite).map(e=>e.sprite.layer))].sort((a,b)=>b-a);
    if(layers.length)rows.push(null,['精灵图层…',()=>this.layers(layers),'layers']);
    rows.push(['镜头书签…',()=>this.bookmarks(),'bookmark']);
    app.pop(rows,anchor);
  }
  layers(layers){
    const hidden=new Set(this.app.state.view.hiddenLayers);
    this.app.modal('精灵图层',layers.map(layer=>`<label class="layer-row"><input type="checkbox" value="${layer}" ${hidden.has(layer)?'':'checked'}> 图层 ${layer}<span class="muted push clip">${esc(Object.values(this.player.last.entities).filter(e=>e.sprite?.layer===layer).map(e=>e.id).join('、'))}</span></label>`).join('')+'<p class="hint">仅影响场景视口。游戏画面保持原样。</p>',btn('dismiss','','完成','完成','primary'));
    $('#modal .dialog-body').onchange=e=>{
      const n=+e.target.value;
      if(e.target.checked)hidden.delete(n);else hidden.add(n);
      this.app.op('view',{hiddenLayers:[...hidden]});
    };
  }
  apply(){
    const app=this.app;
    app.modal('应用观察镜头','将当前视角写入场景草稿。脚本在运行时仍可能接管镜头。可用 Ctrl + Z 撤销。',
      btn('dismiss','','取消','取消')+btn('confirm','','应用到草稿','应用到草稿','primary'));
    $('#modal [data-action="confirm"]').onclick=async()=>{$('#modal').close();await this.finishView();app.op('applyCamera');};
  }
  bookmarks(){
    const {app}=this,s=app.state;
    app.modal('镜头书签',`<div class="file-input"><input id="bookmarkName" placeholder="命名当前视角" maxlength="60" aria-label="书签名称">${btn('saveView','bookmark','保存当前视角','保存','primary')}</div><div id="bookmarkList">${s.bookmarks.map((b,i)=>`<div class="layer-row"><button class="bookmark clip" data-go="${i}">${esc(b.name)}</button>${btn('removeView:'+i,'close','移除书签','','push')}</div>`).join('')}</div><p class="hint">书签跟随本机工程副本。想改变玩家视角，请使用「应用到场景」。</p>`);
    const field=$('#bookmarkName');
    field.focus();
    field.onkeydown=e=>{if(!e.isComposing&&e.key==='Enter'){e.preventDefault();$('#modal [data-action="saveView"]').click();}};
    $('#modal [data-action="saveView"]').onclick=async()=>{
      if(await app.op('bookmark',{name:field.value,camera:this.camera()}))this.bookmarks();
    };
    $('#bookmarkList').onclick=async e=>{
      const go=e.target.closest('[data-go]'),remove=e.target.closest('[data-action]');
      if(go){$('#modal').close();this.setCamera(s.bookmarks[+go.dataset.go].camera);}
      if(remove){await app.op('bookmark',{name:s.bookmarks[+remove.dataset.action.split(':')[1]].name,remove:true});this.bookmarks();}
    };
  }
}
