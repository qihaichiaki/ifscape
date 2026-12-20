// Column vectors, right handed, Rz * Ry * Rx. Pixels start at the top left.
export const units=[[1,0,0],[0,1,0],[0,0,1]];
export const add=(a,b)=>a.map((x,i)=>x+b[i]);
export const sub=(a,b)=>a.map((x,i)=>x-b[i]);
export const mul=(a,s)=>a.map(x=>x*s);
export const dot=(a,b)=>a.reduce((v,x,i)=>v+x*b[i],0);
export const cross=([x,y,z],[u,v,w])=>[y*w-z*v,z*u-x*w,x*v-y*u];
export const len=v=>Math.hypot(...v);
export const unit=v=>mul(v,1/(len(v)||1));
export const dist=(a,b)=>len(sub(a,b));
export const combine=(m,v)=>add(mul(m[0],v[0]),add(mul(m[1],v[1]),mul(m[2],v[2])));
export const mm=(a,b)=>b.map(v=>combine(a,v));
export const transpose=m=>units.map((_,i)=>m.map(v=>v[i]));
export const rad=a=>a*Math.PI/180;
export const deg=a=>a*180/Math.PI;
export const round=v=>v.map(n=>+n.toFixed(6));
export function inverseVec(axes,v){
  const c=cross(axes[1],axes[2]),det=dot(axes[0],c);
  const volume=len(axes[0])*len(axes[1])*len(axes[2]);
  if(!Number.isFinite(det)||Math.abs(det)<=1e-10*volume)throw Error('父级变换不可逆，无法转换世界坐标。');
  return mul([dot(c,v),dot(cross(axes[2],axes[0]),v),dot(cross(axes[0],axes[1]),v)],1/det);
}
export function rotate(v,axis,a){
  const c=Math.cos(a),s=Math.sin(a);
  return add(add(mul(v,c),mul(cross(axis,v),s)),mul(axis,dot(axis,v)*(1-c)));
}
export function rotation(euler){
  const [i,j,k]=euler.map(v=>Math.sin(rad(v))),[a,b,c]=euler.map(v=>Math.cos(rad(v)));
  return [[c*b,k*b,-j],[c*j*i-k*a,k*j*i+c*a,b*i],[c*j*a+k*i,k*j*a-c*i,b*a]];
}
export function angles([x,y,z]){
  const d=Math.hypot(x[0],x[1]),t=Math.atan2;
  return round([d<1e-8?t(-z[1],y[1]):t(y[2],z[2]),t(-x[2],d),d<1e-8?0:t(x[1],x[0])].map(deg));
}
export function parentPose(entities,row,preview){
  const parent=pose(entities,row.parent,preview);
  if(!row.parentNode)return parent;
  const columns=row.parentNodeFrame;
  if(!columns)throw Error('请在已载入本场景的 Windows 工作台中采样骨骼姿态。');
  const x=unit(columns[0]),z=unit(cross(x,columns[1]));
  return {origin:world(parent,columns[3]),axes:mm(parent.axes,columns.slice(0,3)),
    orientation:mm(parent.orientation,[x,cross(z,x),z])};
}
export function pose(entities,key,preview){
  if(!key||!entities[key])return {origin:[0,0,0],axes:units,orientation:units};
  const row=Array.isArray(preview)?preview.find(item=>item.id===key):preview;
  const e=key===row?.id?{...entities[key],...row}:entities[key];
  const parent=parentPose(entities,e,preview),turn=rotation(e.rotation);
  return {
    origin:add(parent.origin,combine(parent.axes,e.position)),
    axes:mm(parent.axes,turn).map((v,i)=>mul(v,e.scale[i])),
    orientation:mm(parent.orientation,turn)
  };
}
export const world=(pose,p)=>add(pose.origin,combine(pose.axes,p));
export const midpoint=(a,b)=>mul(add(a,b),.5);

// A Body3D is a root, in metres. Its offsets and primitive dimensions
// never inherit visual scale. Only mesh vertices receive signed scale.
export function bodyFrame(e,tr){
  const b=e.body3d,axes=tr?.orientation||rotation(e.rotation);
  const base=add(tr?.origin||e.position,b.offset||[0,0,0]);
  return {origin:b.localOffset?add(base,combine(axes,b.localOffset)):base,axes};
}
export function bodyExtent(b,axes){
  const size=b.size||[1,1,1],r=size[0]/2;
  if(b.shape==='sphere')return [r,r,r];
  if(b.shape==='capsule')return axes[1].map(n=>r+Math.abs(n)*(size[1]/2-r));
  return transpose(axes).map(row=>dot(row.map(Math.abs),size)/2);
}

export function cameraBasis(camera){
  const front=unit(sub(camera.target,camera.eye));
  const right=unit(cross(front,camera.up));
  return {front,right,up:unit(cross(right,front))};
}
export function navigateCamera(cam,kind,dx,dy,width,height,u){
  if(kind==='pan'){
    const l=lens(cam,width,height),delta=mul(sub(mul(l.up,dy),mul(l.right,dx)),l.pixel(cam.target));
    return cam.center?{...cam,center:add(cam.center,delta)}:
      {...cam,eye:add(cam.eye,delta),target:add(cam.target,delta)};
  }
  const dir=sub(cam.target,cam.eye),axis=unit(cam.up);
  let v=rotate(dir,axis,-dx*.004/u);
  const right=cameraBasis({...cam,target:add(cam.eye,v)}).right;
  const raised=rotate(v,right,-dy*.004/u);
  if(Math.abs(dot(unit(raised),axis))<.998)v=raised;
  return {...cam,...(kind==='orbit'?{eye:sub(cam.target,v)}:{target:add(cam.eye,v)})};
}
export function lens(camera,w,h){
  if(camera.center){
    const {zoom,center}=camera;
    return {
      flat:true,
      project:p=>[(p[0]-center[0])*zoom+w/2,(p[1]-center[1])*zoom+h/2],
      unproject:p=>[(p[0]-w/2)/zoom+center[0],(p[1]-h/2)/zoom+center[1],0],
      pixel:()=>1/zoom,right:units[0],up:[0,-1,0],front:[0,0,-1]
    };
  }
  const {front,right,up}=cameraBasis(camera),eye=camera.eye;
  const slope=2*Math.tan(rad(camera.fov)/2)/h;
  const span=d=>camera.ortho?camera.height/h:d*slope;
  const depth=p=>dot(sub(p,eye),front);
  function project(p){
    const d=sub(p,eye),z=dot(d,front);
    if(z<camera.near-.00001||z>camera.far+.00001)return null;
    return [w/2+dot(d,right)/span(z),h/2-dot(d,up)/span(z)];
  }
  const unproject=(p,z)=>add(add(eye,mul(front,z)),mul(add(mul(right,p[0]-w/2),mul(up,h/2-p[1])),span(z)));
  return {front,right,up,depth,project,unproject,pixel:p=>span(Math.max(camera.near,depth(p)))};
}
export function distanceToLine(p,a,b){
  const v=sub(b,a);
  const t=Math.max(0,Math.min(1,dot(sub(p,a),v)/(dot(v,v)||1)));
  return dist(p,add(a,mul(v,t)));
}
export function boxCorners([lo,hi]){
  return Array.from({length:8},(_,n)=>lo.map((v,i)=>n&(1<<i)?hi[i]:v));
}
export function spriteCorners(s){
  const [w,h]=s.size,[x,y]=s.anchor;
  return [[0,0],[1,0],[1,1],[0,1]].map(([a,b])=>[(a-x)*w,(b-y)*h,0]);
}
