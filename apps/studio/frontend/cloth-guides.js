// Diagnostic layers follow the camera of the *completed* draw. A click
// near a capsule picks its projected axis or rim, independent of occlusion.
import {add,sub,mul,dist,distanceToLine,cameraBasis,lens,deg,rad} from './geometry.js';
import {Guides,capsuleLoops} from './guides.js';

export const mint='#74ffdd',amber='#ffd477',red='#ff9490';

export function frameRegion(camera,target,radius){
  const {front}=cameraBasis(camera),span=Math.max(2.7*radius,.16);
  // Zoom before dollying in. A close third-person camera can switch
  // subject meshes into their near-fade or clip the very spot of interest.
  const original=Math.min(dist(camera.eye,camera.target),span*.5/Math.tan(rad(6)));
  const distance=Math.max(original,span*.5/Math.tan(rad(camera.fov)*.5),radius+camera.near*1.5);
  const fov=deg(2*Math.atan(span*.5/distance));
  return {...camera,target,eye:sub(target,mul(front,distance)),...(camera.ortho?{height:span}:{fov})};
}

export function fitCapsules(camera,items){
  if(!items.length)return null;
  const ends=items.flatMap(c=>[c.a,c.b]),center=mul(ends.reduce(add),1/ends.length);
  const radius=Math.max(...items.map(c=>c.radius+Math.max(dist(center,c.a),dist(center,c.b))));
  return frameRegion(camera,center,radius);
}

export function drawCapsules(g,volumes,active=-1,touched=[]){
  const hits=[],project=g.lens.project;
  const paint=c=>{
    const hot=c.index===active,warning=touched.includes(c.index);
    const color=warning?red:hot?mint:active>=0?'#b6ecff69':'#b6ecffb8';
    const loops=capsuleLoops(c.a,c.b,c.radius).map(ring=>ring.map(project));
    for(const loop of loops)g.path(loop,color,hot?1.6:.92,true);
    const a=project(c.a),b=project(c.b);
    g.path([a,b],'#101720aa',hot?4:2.6);g.path([a,b],color,hot?2:1.2);
    for(const p of [a,b])g.dot(p,hot?3.2:2.1,color);
    if(hot){
      if(a)g.text(add(a,[12*g.u,-10*g.u]),'A',color);
      if(b&&(!a||dist(a,b)>5*g.u))g.text(add(b,[-12*g.u,10*g.u]),'B',color);
    }
    hits.push({index:c.index,lines:[[a,b],...loops.map(l=>[...l,l[0]])]});
  };
  for(const c of volumes)if(c.index!==active)paint(c);
  if(volumes[active])paint(volumes[active]);
  return hits;
}

// A perspective projection of a convex body stays convex on the image
// plane. Trace its silhouette instead of showing every internal edge.
export function drawHulls(g,hulls,selected,touched){
  const turn=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  const chain=points=>{
    const out=[];
    for(const p of points){
      while(out.length>1&&turn(out.at(-2),out.at(-1),p)<=0)out.pop();
      out.push(p);
    }
    out.pop();
    return out;
  };
  hulls.forEach((cloud,index)=>{
    const points=cloud.map(g.lens.project);
    if(points.length<3||points.some(p=>!p))return;
    points.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
    const line=chain(points).concat(chain(points.reverse()));
    const active=index===selected,ink=touched.includes(index)?red:mint;
    g.path(line,ink+(active?'ff':selected>=0?'55':'db'),active?2.4:1.2,true,ink+(active?'48':'15'));
  });
}

export function pickCapsule(g,hits,event){
  const r=g.canvas.getBoundingClientRect();
  const p=[(event.clientX-r.left)*g.canvas.width/r.width,(event.clientY-r.top)*g.canvas.height/r.height];
  let score=g.u*10,chosen=-1;
  for(const {index,lines} of hits){
    for(const line of lines)for(let i=1;i<line.length;i++){
      const a=line[i-1],b=line[i];
      if(!a||!b)continue;
      const d=distanceToLine(p,a,b);
      if(d<score){score=d;chosen=index;}
    }
  }
  return chosen;
}

export class ClothOverlay{
  constructor(trial){
    this.t=trial;
    const canvas=document.createElement('canvas');
    canvas.id='clothOverlay';
    canvas.width=trial.after.width;canvas.height=trial.after.height;
    trial.after.after(canvas);
    this.g=new Guides(trial.player.observer,canvas);
    this.watch=new ResizeObserver(()=>this.draw());
    this.watch.observe(trial.frame);
  }
  close(){this.watch.disconnect();}
  draw(){
    const t=this.t,g=this.g,{width,height}=g.canvas;
    const camera=t.drawnCamera;
    if(!camera)return;
    g.u=width/Math.max(240,t.frame.clientWidth);
    g.camera=camera;g.lens=lens(camera,width,height);
    g.ctx.clearRect(0,0,width,height);g.ctx.lineJoin=g.ctx.lineCap='round';
    const {stats,markers}=t.data;
    if(t.showHulls)drawHulls(g,t.data.hulls,t.selectedHull,[stats.overlap?.hull,stats.pinOverlap?.hull]);
    const overlaps=[stats.overlap,stats.pinOverlap].map(m=>m?.capsule);
    this.hits=t.showCapsules?drawCapsules(g,t.volumes,t.active,t.edit?.dirty?[]:overlaps):[];
    if(t.showCapsules)t.edit?.draw(g);
    if(!t.showMarkers)return;
    const edge=stats.edgePoints;
    if(edge&&stats.stretch>0){
      g.line(...edge,'#3a2023ce',5);g.line(...edge,amber,2.2);
      for(const p of edge)g.dot(g.lens.project(p),2.8,amber);
    }
    for(const mark of markers){
      const p=g.lens.project(mark.position),stretch=mark.kind==='edgeCenter';
      if(!p||stretch&&!(stats.stretch>0))continue;
      const color=stretch?amber:red;
      const text=stretch?'伸长 '+(100*stats.stretch).toFixed(2)+'%':
        (mark.kind==='pinOverlap'?'固定点':'自由点')+' · '+(stats[mark.kind].depth*1000).toFixed(1)+' mm';
      const x=p[0]+(p[0]>width*.62?-1:1)*76*g.u,y=p[1]+(mark.kind==='overlap'?34:-34)*g.u;
      g.path([p,[x,y+10*g.u]],color,1);
      g.dot(p,3.4,color);g.text([x,y],text,color);
    }
  }
}
