import {$,clamp} from './ui.js';
import {mapPoint} from './player.js';
import {dist,sub,unit,mul,add} from './geometry.js';

export function target(mark){
  if(mark.kind==='rect'){
    if(mark.choice)return {id:mark.choice,by:'manual'};
    if(mark.regions?.length)return {id:mark.regions[0].id,by:'region'};
    if(mark.candidates[0])return {id:mark.candidates[0].id,by:'coverage'};
  }else if(mark.hit?.id)return {id:mark.hit.id,by:mark.kind==='point'?'explicit':'arrow'};
  return {id:'',by:'screen'};
}
export function viewMapping(canvas){
  const box=canvas.getBoundingClientRect(),panel=canvas.parentElement.getBoundingClientRect();
  const design=[canvas.width,canvas.height];
  const visible=box.width>0&&box.height>0;
  return {design,viewport:visible?[panel.width,panel.height]:design,unit:'css-pixel',dpr:devicePixelRatio,
    fit:visible?[box.left-panel.left,box.top-panel.top,box.width,box.height]:[0,0,...design],offscreen:!visible};
}
function draw(c,m,index,u){
  const a=m.from,b=m.to,color=m.kind==='point'?'#62ffdc':'#ffcd66';
  const line=(points,closed,fill)=>{
    c.beginPath();c.moveTo(...points[0]);
    for(const p of points.slice(1))c.lineTo(...p);
    if(closed)c.closePath();
    if(fill){c.fillStyle=fill;c.fill();}
    c.lineWidth=4.5*u;c.strokeStyle='#08141dbd';c.stroke();
    c.lineWidth=2.35*u;c.strokeStyle=color;c.stroke();
  };
  c.lineJoin=c.lineCap='round';
  if(m.kind==='point'){
    if(m.hit?.bounds){
      const [x,y,w,h]=m.hit.bounds;
      c.setLineDash([6*u,5*u]);line([[x,y],[x+w,y],[x+w,y+h],[x,y+h]],true);c.setLineDash([]);
    }
    c.beginPath();c.arc(...a,9*u,0,Math.PI*2);c.lineWidth=2*u;c.strokeStyle=color;c.stroke();
    line([[a[0]-5*u,a[1]],[a[0]+5*u,a[1]]]);line([[a[0],a[1]-5*u],[a[0],a[1]+5*u]]);
  }else if(m.kind==='arrow'){
    const v=unit(sub(a,b)),o=add(b,mul(v,14*u)),side=mul([v[1],-v[0]],7*u);
    line([a,b]);line([sub(o,side),b,add(o,side)]);
  }else line([a,[a[0],b[1]],b,[b[0],a[1]]],true,'#ffda811a');
  if(!index)return;
  const point=add(a,[12*u,-13*u]);
  c.beginPath();c.arc(...point,9.5*u,0,Math.PI*2);c.fillStyle=color;c.fill();
  c.textAlign='center';c.textBaseline='middle';c.font=`bold ${11*u}px "Segoe UI"`;
  c.fillStyle='#142127';c.fillText(index,...point);
}

export class Annotations{
  layers={};
  constructor(review){
    this.r=review;
    for(const origin of ['game','scene']){
      const el=this.layers[origin]=document.createElement('canvas');
      el.className='mark-layer';el.id=origin+'Marks';el.dataset.origin=origin;
      $('#'+origin).append(el);
      const point=e=>mapPoint(el,e).map((v,i)=>clamp(v,0,(i?el.height:el.width)-.001));
      el.addEventListener('contextmenu',e=>{e.preventDefault();review.setTool('');});
      el.addEventListener('pointerdown',e=>{
        if(e.button!==0||!review.marking||!review.active)return;
        e.preventDefault();e.stopPropagation();review.pause();
        el.setPointerCapture(e.pointerId);
        const p=point(e);
        this.drag={origin,kind:review.marking,from:p,to:p};
        this.render();
      });
      el.addEventListener('pointermove',e=>{
        if(!this.drag)return;
        this.drag.to=point(e);this.render();
      });
      el.addEventListener('pointerup',e=>{
        if(!this.drag)return;
        const mark=this.drag;
        this.drag=null;
        mark.to=mark.kind==='point'?mark.from:point(e);
        review.mark(mark).catch(error=>review.app.error(error));
        this.render();
      });
      el.addEventListener('pointercancel',()=>{this.drag=null;this.render();});
    }
  }
  resize(){
    for(const [origin,el] of Object.entries(this.layers)){
      const source=this.r.p[origin];
      if(el.width!==source.width)el.width=source.width;
      if(el.height!==source.height)el.height=source.height;
      el.style.width=source.style.width;el.style.height=source.style.height;
    }
    this.render();
  }
  render(){
    const r=this.r;
    for(const [origin,el] of Object.entries(this.layers)){
      const c=el.getContext('2d'),u=el.width/(el.clientWidth||el.width);
      c.clearRect(0,0,el.width,el.height);
      el.classList.toggle('drawing',!!r.marking&&r.active);
      if(!r.active)continue;
      r.iv.markers.forEach((m,i)=>{
        if(m.tick!==r.p.ticks)return;
        const view=r.views[m.view];
        if(view?.origin!==origin)return;
        if(origin==='scene'&&(!same(view['camera'+r.app.state.dimension],r.p.observer.camera())||
            !same(view.hidden,r.p.observer.hidden())))return;
        draw(c,m,i+1,u);
      });
      if(this.drag?.origin===origin)draw(c,this.drag,0,u);
    }
  }
  capture(origin){
    const {p,app}=this.r;
    if(origin==='scene'&&!p.native)p.observer.render(true);
    const s=p.last,canvas=p[origin];
    const data={origin,scene:s.scene,frame:s.frame,generation:s.generation,tick:p.ticks,seed:s.seed,
      camera2d:s.camera2d,camera3d:s.camera3d,hidden:[],mapping:viewMapping(canvas)};
    if(origin==='scene'){
      data['camera'+app.state.dimension]=p.observer.camera();
      data.hidden=p.observer.hidden();
    }
    return {...data,screenshot:canvas.toDataURL('image/png')};
  }
  async make({origin='game',kind,from,to}){
    const {p,views}=this.r;
    const design=[p.game.width,p.game.height];
    const point=v=>Array.isArray(v)&&v.length===2&&v.every((x,i)=>Number.isFinite(x)&&x>=0&&x<design[i]);
    if(!['point','arrow','rect'].includes(kind)||!['scene','game'].includes(origin)||!point(from)||
        kind!=='point'&&!point(to))throw Error('请在游戏画面内选择标注坐标。');
    if(origin==='scene'&&p.observer.preview)throw Error('请先确认变换。');
    if(kind==='point')to=from;
    const rect=[Math.min(from[0],to[0]),Math.min(from[1],to[1]),Math.abs(from[0]-to[0]),Math.abs(from[1]-to[1])];
    if(kind==='rect'&&Math.min(rect[2],rect[3])<1||kind==='arrow'&&dist(from,to)<2)throw Error('请拖动鼠标标注。');
    if(origin==='scene'&&p.native)await p.observer.render(true);
    const view=this.capture(origin);
    const index=views.findIndex(x=>same(x,view));
    const mark={kind,from,to,tick:p.ticks,view:index<0?views.length:index,hit:null,candidates:[],choice:null};
    try{
      const hit=await p.observer.pick(to,kind==='rect'?rect:null,origin);
      if(kind==='rect'){
        mark.candidates=hit.coverage;
        if(hit.regions?.length)mark.regions=hit.regions;
        else if(!hit.coverage.length)mark.uncertain='no-visible-object';
      }else if(hit.id){
        mark.hit={id:hit.id,bounds:hit.bounds,surface:hit.surface};
        if(hit.region)mark.hit.region=hit.region;
        else if(!hit.surface)mark.uncertain='surface-unavailable';
      }else mark.uncertain='no-visible-object';
    }catch(err){
      mark.uncertain='pick-unavailable';
      this.r.app.log('拾取不可用，已保留屏幕标记。'+err.message,true);
    }
    if(index<0){
      const bytes=views.reduce((n,v)=>n+v.screenshot.length,view.screenshot.length);
      if(bytes>34*1024*1024)throw Error('已保留的视图过多。请移除部分标记，或分成两条反馈再保存。');
      views.push(view);
    }
    return mark;
  }
}

export function same(a,b){
  if(a===b)return true;
  if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
  const keys=Object.keys(a);
  return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&same(a[k],b[k]));
}
