import {$,icon,num} from './ui.js';
import {dist,add} from './geometry.js';
import {GroundMap} from './partition-map.js';
import {bounds} from './staging.js';
import {moveRoots,offsetXZ} from './move-in-view.js';
import {footprint,inLayer,section} from './overhead-data.js';

const mint='#7ef2d8',gold='#ffd28b',blue='#86c9ff';
const xz=p=>[p[0],p[2]];

export function updateOverhead(scene){
  const {app,player}=scene,s=app.state;
  const toggle=$('#topToggle'),panel=$('#topMap');
  toggle.hidden=s.dimension!=='3d'||app.review.active||app.scenes.foreign;
  toggle.classList.toggle('on',s.view.topMap);
  toggle.setAttribute('aria-expanded',String(s.view.topMap));
  panel.hidden=toggle.hidden||!s.view.topMap||s.view.mode==='game'||!player.last||player.playing;
  if(panel.hidden){scene.overhead?.hide();return;}
  if(!scene.overhead)scene.overhead=new Overhead(scene,panel);
  scene.overhead.update();
}

function polygon(g,points,X,Z,edge,fill,width=1){
  if(!points.length)return;
  g.beginPath();
  if(points.length<3)g.arc(X(points[0][0]),Z(points[0][1]),2,0,Math.PI*2);
  else{
    for(const [x,z] of points)g.lineTo(X(x),Z(z));
    g.closePath();
  }
  g.fillStyle=fill;g.fill();
  g.strokeStyle=edge;g.lineWidth=width;g.stroke();
}

class Overhead extends GroundMap{
  constructor(scene,panel){
    panel.innerHTML=`<div class="top-bar">
        <label title="截面高度，单位米">Y <input type="number" id="topY" step="0.5" aria-label="截面世界高度"></label>
        <button id="topAuto" title="跟随所选物体底面或镜头目标的高度">自动</button>
        <button id="topFloor" title="仅显示从截面以下 0.1 米到以上 1 米内的物体">同层</button>
        <button id="topFit" title="对准所选对象或观察中心">${icon('focus',14)}</button>
        <button id="topFlip" title="移到另一侧">${icon('split',14)}</button>
        <button data-action="topMap" title="收起俯视图">${icon('close',14)}</button>
      </div><canvas tabindex="0" id="topCanvas" aria-label="俯视布景，拖动青色手柄等高移动"
        title="滚轮缩放 · 拖动平移 · 拖青色圆点移动所选对象 · Shift 锁轴 · Ctrl 吸附 · Esc 取消"></canvas>
      <footer><span id="topKey">玩家</span><span id="topObserver">观察</span><span class="push clip" id="topInfo"></span></footer>`;
    super($('#topCanvas'));
    this.scene=scene;this.panel=panel;
    for(const name of ['pointerdown','pointermove','pointerup','wheel','dblclick'])
      panel.addEventListener(name,e=>e.stopPropagation());
    this.canvas.onpointercancel=()=>this.cancel();
    this.canvas.onblur=()=>this.cancel();
    this.canvas.addEventListener('pointermove',e=>{
      this.pointer=this.drag?null:{offsetX:e.offsetX,offsetY:e.offsetY};
      if(this.pointer&&this.nearest(this.pointer)!==this.hover)this.draw();
    });
    this.canvas.onpointerleave=()=>{this.pointer=null;this.draw();};
    this.canvas.onpointerup=e=>{
      const d=this.drag;
      if(!d||d.id!==e.pointerId||d.box||e.button!==0||Math.hypot(e.clientX-d.x,e.clientY-d.y)>2)return;
      const row=this.nearest(e);
      if(row)this.scene.app.select(row.id,e.shiftKey);
    };
    this.canvas.onkeydown=e=>{
      if(e.code==='Escape'&&this.drag){e.stopPropagation();this.cancel();}
    };
    $('#topY').onchange=e=>{
      const value=e.target.valueAsNumber;
      this.y=Number.isFinite(value)?value:null;
      e.target.blur();this.update();
    };
    $('#topAuto').onclick=()=>{this.y=null;this.update();};
    $('#topFloor').onclick=()=>{this.same=!this.same;this.update();};
    $('#topFit').onclick=()=>{this.fitted=false;this.update();};
    $('#topFlip').onclick=()=>panel.classList.toggle('right');
  }
  hide(){
    this.cancel();
    this.base=this.frame=this.ids=this.pointer=this.hover=this.stable=this.hidden=this.view=null;
    this.fitted=false;
  }
  update(refresh=false){
    const {scene}=this,s=scene.app.state,next=scene.player.last.entities;
    if(this.view!==s.view){
      this.view=s.view;
      this.mask=JSON.stringify([s.view.hidden,s.view.hiddenLayers,s.view.solo]);
    }
    if(this.drag?.box&&this.drag.box.revision!==s.revision)this.cancel();
    if(refresh||this.frame!==next||this.ids!==s.selectedIds||this.visibility!==this.mask){
      if(this.frame!==next||this.visibility!==this.mask){
        this.stable=null;
        this.hidden=new Set(scene.hidden());this.visibility=this.mask;
      }
      this.ids=s.selectedIds;this.frame=next;
      const primary=s.selection;
      this.selection=primary&&Object.hasOwn(next,primary)?bounds(scene,next,this.ids):null;
      this.canMove=this.selection&&this.ids.every(id=>!this.hidden.has(id)&&Object.hasOwn(s.document.values.entities,id));
      this.auto=primary&&this.selection?footprint(scene,next,primary,null,true).low:null;
      if(this.path!==s.editorScene||this.copy!==s.copy){
        this.path=s.editorScene;this.copy=s.copy;this.y=null;this.fitted=false;
      }
    }
    const cam=scene.camera();
    this.level=this.y??this.auto??cam.target[1];
    if(document.activeElement!==$('#topY'))$('#topY').value=num(this.level);
    $('#topAuto').classList.toggle('on',this.y==null);
    $('#topFloor').classList.toggle('on',!!this.same);
    if(!this.fitted&&this.canvas.clientWidth){
      const [x,,z]=this.selection?.center||cam.target;
      this.x=x;this.z=z;
      const span=Math.max(6,dist(cam.eye,cam.target)*1.24,...(this.selection?.size||[]));
      this.scale=Math.min(this.canvas.clientWidth,this.canvas.clientHeight)/span;
      this.fitted=true;
    }
    this.draw();
  }
  cancel(){
    const d=this.drag;
    if(!d)return;
    this.drag=null;this.canvas.style.cursor='';
    if(this.canvas.hasPointerCapture(d.id))this.canvas.releasePointerCapture(d.id);
    if(d.box&&d.moved){
      this.scene.guides.clearTarget();
      this.scene.preview=null;this.scene.render();
      $('#statusInfo').textContent='';
    }
    this.draw();
  }
  grab(e){
    this.hover=this.pointer=null;
    this.canvas.focus({preventScroll:true});
    const {scene}=this,s=scene.app.state;
    if(scene.drag||scene.pendingPick||scene.preview||scene.draft||scene.finishing)return false;
    if(e.button!==0||!this.canMove||dist(this.world(e),xz(this.selection.center))*this.scale>12)return;
    try{
      return {anchor:this.selection.center,foot:this.selection.lo[1],entries:moveRoots(scene,s.selectedIds),
        id:s.selection,ids:s.selectedIds,revision:s.revision};
    }catch(error){scene.app.error(error);return false;}
  }
  nearest(e){
    // One representative per four-pixel bin keeps hover costs independent
    // of world size. The 3D viewport still owns surface-accurate picking.
    if(!this.base)return;
    const x=e.offsetX,z=e.offsetY;
    let best=9,pick;
    for(let i=-2;i<=2;i++)for(let j=-2;j<=2;j++){
      const row=this.base.bins.get((Math.floor(z/4)+i)*1024+Math.floor(x/4)+j);
      if(!row)continue;
      const d=Math.hypot(x-row.x,z-row.z);
      if(d<best){best=d;pick=row.shape;}
    }
    return pick;
  }
  move(e,d,dx,dz){
    const {scene}=this;
    if(scene.app.state.revision!==d.box.revision){this.cancel();return;}
    if(e.offsetX<0||e.offsetY<0||e.offsetX>=this.canvas.clientWidth||e.offsetY>=this.canvas.clientHeight){
      this.cancel();scene.app.toast('已离开俯视图，移动已取消。');return;
    }
    try{
      const axis=e.shiftKey?Math.abs(dx)>Math.abs(dz)?'x':'z':'';
      const {items,delta}=offsetXZ(d.box.entries,dx,dz,e.ctrlKey||scene.app.state.view.snap,axis);
      d.box.delta=delta;
      scene.preview=items;
      $('#statusInfo').textContent='俯视布景　ΔX '+num(delta[0])+' m　ΔZ '+num(delta[2])+' m　Shift 锁轴　Ctrl 吸附　Esc 取消';
      this.draw();scene.render();
    }catch(error){this.cancel();scene.app.error(error);}
  }
  async finishMove(){
    const {box}=this.drag,scene=this.scene,rows=scene.preview;
    $('#statusInfo').textContent='';
    try{await scene.commitPreview(rows,'俯视布景 · '+box.entries.length+' 项',box.revision);}
    finally{this.draw();}
  }
  // Cache the raster, not a second copy of the world. Consume large scenes
  // progressively and reuse the result while the camera or a grip moves.
  background(g,X,Z,w,h){
    const {scene,canvas,frame,level,same,mask,scale}=this;
    const key=[this.x,this.z,this.scale,w,h,level,same].join('/');
    let layer=this.base;
    if(!layer||layer.frame!==frame||layer.key!==key||layer.mask!==mask){
      const image=document.createElement('canvas');
      image.width=canvas.width;image.height=canvas.height;
      const ctx=image.getContext('2d');
      ctx.setTransform(g.getTransform());
      const keys=layer?.frame===frame?layer.keys:Object.keys(frame);
      this.hover=null;
      layer=this.base={key,frame,mask,image,ctx,keys,at:0,bins:new Map(),hidden:this.hidden};
    }
    const {ctx,keys}=layer,deadline=performance.now()+3;
    while(layer.at<keys.length){
      if((layer.at&31)===0&&performance.now()>deadline)break;
      const id=keys[layer.at++],e=frame[id];
      if(!e.visible||layer.hidden.has(id)||!(e.mesh||e.light||e.probe||e.body3d))continue;
      // Most props lie outside a close-up. Reject distant roots using a
      // conservative sphere before projecting corners or sorting a hull.
      if(e.mesh&&!e.parent&&!e.mesh.instances){
        const box=scene.box(e);
        if(box){
          const [lo,hi]=box,o=e.worldPosition||e.position,s=e.scale;
          const dx=s[0]*Math.max(Math.abs(lo[0]),Math.abs(hi[0]));
          const dy=s[1]*Math.max(Math.abs(lo[1]),Math.abs(hi[1]));
          const dz=s[2]*Math.max(Math.abs(lo[2]),Math.abs(hi[2]));
          const r=Math.sqrt(dx*dx+dy*dy+dz*dz)*scale+2;
          if(Math.abs(X(o[0])-w/2)>w/2+r||Math.abs(Z(o[2])-h/2)>h/2+r)continue;
        }
      }
      const shape=footprint(scene,frame,id),on=inLayer(shape,level);
      if(!on&&same)continue;
      const p=shape.polygon;
      if(p.every(([x])=>X(x)<-2)||p.every(([x])=>X(x)>w+2)||
         p.every(([,z])=>Z(z)<-2)||p.every(([,z])=>Z(z)>h+2))continue;
      const ink=e.light?gold:e.probe?blue:on?'#b3cbd9':shape.low>level?'#87a9ec':'#7e8994';
      const x=X(shape.origin[0]),z=Z(shape.origin[2]);
      if(p.length>2&&p.every(([a,b])=>Math.abs(X(a)-x)<1&&Math.abs(Z(b)-z)<1)){
        ctx.fillStyle=ink+(on?'aa':'47');ctx.fillRect(Math.floor(x),Math.floor(z),1,1);
      }else polygon(ctx,p,X,Z,ink+(on?'be':'5f'),ink+(on?'29':'09'));
      if(x>=0&&x<w&&z>=0&&z<h){
        const index=Math.floor(z/4)*1024+Math.floor(x/4);
        if(on||!layer.bins.has(index))layer.bins.set(index,{x,z,shape});
      }
    }
    const busy=layer.at<keys.length,prior=this.stable;
    if(busy&&prior&&prior.level===level&&prior.same===same){
      // Reproject the last completed layer while panning. A partially
      // redrawn map would make unmoved objects blink out under the cursor.
      g.drawImage(prior.image,X(prior.left),Z(prior.top),prior.width*scale,prior.height*scale);
    }else g.drawImage(layer.image,0,0,w,h);
    if(busy)this.draw();
    else this.stable={image:layer.image,left:this.x-w/(2*scale),top:this.z-h/(2*scale),width:w/scale,height:h/scale,level,same};
    return busy;
  }
  overlay(g,X,Z,w,h){
    if(!this.frame||this.panel.hidden)return;
    const {scene,level,frame}=this;
    const busy=this.background(g,X,Z,w,h);
    // A pointer can enter just before an async height/layer rebuild.
    // Re-evaluate the stationary cursor against the visible bins too.
    this.hover=this.pointer&&!this.drag&&!busy?this.nearest(this.pointer):undefined;
    const camera=(info,ink)=>{
      polygon(g,info.polygon,X,Z,ink+'b6',ink+'12',1.4);
      const eye=[X(info.eye[0]),Z(info.eye[1])],target=[X(info.target[0]),Z(info.target[1])];
      g.strokeStyle=ink+'c9';g.fillStyle=ink;
      g.setLineDash([3,4]);g.beginPath();g.moveTo(...eye);g.lineTo(...target);g.stroke();g.setLineDash([]);
      g.beginPath();g.arc(...eye,3.2,0,Math.PI*2);g.fill();
    };
    const game=section(scene.player.last.camera3d,scene.canvas,level);
    const observer=section(scene.camera(),scene.canvas,level);
    const different=['eye','target'].some(k=>dist(game[k],observer[k])>.0001)||
      game.polygon.length!==observer.polygon.length||game.polygon.some((p,i)=>dist(p,observer.polygon[i])>.001);
    camera(game,gold);
    if(different)camera(observer,blue);
    $('#topObserver').hidden=!different;
    if(this.hover)polygon(g,this.hover.polygon,X,Z,'#fff','#ffffff36',1.6);
    const drag=this.drag?.box||(scene.drag?.kind==='moveXZ'?scene.drag:null);
    const ids=drag?.ids||this.ids;
    const selected=drag||this.selection;
    if(selected){
      for(const id of ids){
        if(!Object.hasOwn(frame,id)||this.base.hidden.has(id))continue;
        const shape=footprint(scene,frame,id,scene.preview,true);
        polygon(g,shape.polygon,X,Z,mint,mint+'5d',1.6);
      }
      const start=drag?.anchor||this.selection.center;
      const end=drag?.delta?add(start,drag.delta):start;
      const grip=p=>[X(p[0]),Z(p[2])];
      if(drag?.delta){
        g.strokeStyle=gold;g.lineWidth=1.5;
        g.beginPath();g.arc(...grip(start),4,0,Math.PI*2);g.stroke();
        g.beginPath();g.moveTo(...grip(start));g.lineTo(...grip(end));g.stroke();
      }
      if(drag||this.canMove){
        g.beginPath();g.arc(...grip(end),5.5,0,Math.PI*2);
        g.fillStyle=mint;g.fill();g.lineWidth=1.6;g.strokeStyle='#12262e';g.stroke();
      }
    }
    const text=drag?.delta?'X '+num(drag.delta[0])+'  Z '+num(drag.delta[2]):
      this.canMove?'拖青点移动 · Shift 锁轴':'滚轮缩放 · 拖动平移';
    const info=this.hover?this.hover.id+' · Y '+num(this.hover.low)+'–'+num(this.hover.high)+' m':text;
    $('#topInfo').textContent=busy?'载入范围…':info;
    $('#topInfo').title=info;
    this.canvas.setAttribute('aria-busy',String(busy));
  }
}
