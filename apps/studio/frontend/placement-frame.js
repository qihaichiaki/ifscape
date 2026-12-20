// Estimate framing from the same world-axis envelope used to seat the model.
// Its foot stays exactly at the chosen anchor while its dimensions change.
import {add,sub,mul,lens,boxCorners} from './geometry.js';

const measurable=row=>!row.omittedNodes&&!row.box.approximate&&row.box.size.some(n=>n>0);

function project(points,l,w,h){
  let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
  for(const p of points){
    const pixel=l.project(p);
    if(!pixel)return {visible:false};
    const [x,y]=pixel;
    left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
  }
  const width=(right-left)/w,height=(bottom-top)/h;
  return {visible:left>=0&&top>=0&&right<=w&&bottom<=h,
    bounds:[left,top,right-left,bottom-top],width,height};
}

export function framing(row,camera,canvas){
  if(!measurable(row))return;
  const {width:w,height:h}=canvas;
  const points=boxCorners([row.box.lo,row.box.hi]).map(p=>add(p,row.ghost.position));
  return project(points,lens(camera,w,h),w,h);
}

export function fitRatio(row,ratio,camera,canvas,fraction){
  if(row.omittedNodes)throw Error('预制件超过 64 个预览节点，无法自动适配。请用 Shift + 滚轮调整。');
  if(!measurable(row))throw Error('该模型缺少有效尺寸，请用 Shift + 滚轮调整。');
  const {width:w,height:h}=canvas,l=lens(camera,w,h),{box}=row;
  const foot=[box.center[0],box.lo[1],box.center[2]],target=add(row.ghost.position,foot);
  const offsets=boxCorners([box.lo,box.hi]).map(p=>sub(p,foot));
  // Within the near/far interval, each projected corner moves monotonically
  // away from the foot. Search in scale space only, without new player draws.
  const fits=n=>{
    const p=project(offsets.map(d=>add(target,mul(d,n/ratio))),l,w,h);
    return p.visible&&Math.max(p.width,p.height)<=fraction;
  };
  let lo=.01,hi=1000;
  if(!fits(lo))throw Error('落点太靠边或模型过大，无法适配。请移向画面中心，或检查模型单位。');
  if(fits(hi))return hi;
  for(let i=0;i<26;i++){
    const mid=Math.sqrt(lo*hi);
    if(fits(mid))lo=mid;else hi=mid;
  }
  return Math.floor(lo*1e6)/1e6;
}
