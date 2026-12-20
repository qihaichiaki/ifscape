// The rail always spans the original source. The graph beneath the player
// spans only the current cut. A gesture previews numbers, then commits once.
import {$,clamp} from './ui.js';

export class TrimRail{
  constructor(desk){
    this.desk=desk;
    this.rail=$('#inputRail');
    this.lo=$('#inputStart');
    this.hi=$('#inputEnd');
    this.handles={start:$('#inputLeft'),end:$('#inputRight'),slide:$('#inputSpan')};
    this.undo=[];this.redo=[];
    this.rail.onpointerdown=e=>this.down(e);
    this.rail.onpointermove=e=>this.move(e);
    this.rail.onpointerup=e=>this.finish(e);
    this.rail.onlostpointercapture=e=>{if(this.drag?.id===e.pointerId)this.cancel();};
    this.rail.onkeydown=e=>this.key(e);
    $('#inputUndo').onclick=()=>this.restore(false);
    $('#inputRedo').onclick=()=>this.restore(true);
  }
  render(start,end){
    const {min,max}=this.desk.source;
    const range=max-min;
    this.rail.style.setProperty('--cut-start',(start-min)/range*100+'%');
    this.rail.style.setProperty('--cut-end',(end-min)/range*100+'%');
    const set=(handle,lo,hi,n)=>{
      handle.setAttribute('aria-valuemin',lo);handle.setAttribute('aria-valuemax',hi);
      handle.setAttribute('aria-valuenow',n);
    };
    set(this.handles.start,min,end-1,start);
    set(this.handles.end,start+1,max,end);
    set(this.handles.slide,min,max-(end-start),start);
    this.handles.slide.setAttribute('aria-valuetext',start+' – '+end+' 步');
    Object.assign(this.lo,{min,max:end-1,value:start});
    Object.assign(this.hi,{min:start+1,max,value:end});
  }
  refresh(){
    const {source,start,end}=this.desk;
    if(source!==this.source){
      this.source=source;
      this.undo.length=this.redo.length=0;
    }
    this.render(start,end);
  }
  enable(enabled){
    this.rail.inert=!enabled;
    $('#inputUndo').disabled=!enabled||!this.undo.length;
    $('#inputRedo').disabled=!enabled||!this.redo.length;
  }
  snapshot(){
    const {start,end,tick}=this.desk;
    return {start,end,tick};
  }
  async commit(start,end){
    const previous=this.snapshot();
    if(previous.start===start&&previous.end===end)return;
    if(!await this.desk.trim(start,end))return;
    this.undo.push(previous);
    if(this.undo.length>100)this.undo.shift();
    this.redo.length=0;
    this.desk.availability();
  }
  async restore(forward){
    if(this.drag)return;
    const [from,to]=forward?[this.redo,this.undo]:[this.undo,this.redo];
    if(!from.length)return;
    const {start,end,tick}=from.at(-1),previous=this.snapshot();
    if(!await this.desk.trim(start,end,tick))return;
    from.pop();to.push(previous);
    this.desk.availability();
  }
  range(edge,delta,{start,end}){
    const {min,max}=this.desk.source;
    if(edge==='start')return [clamp(start+delta,min,end-1),end];
    if(edge==='end')return [start,clamp(end+delta,start+1,max)];
    const step=clamp(delta,min-start,max-end);
    return [start+step,end+step];
  }
  key(e){
    const edge=e.target.dataset.edge;
    if(!edge||this.drag)return;
    const amount=e.shiftKey?10:1;
    const step={ArrowLeft:-amount,ArrowRight:amount,Home:-Infinity,End:Infinity}[e.key];
    if(step===undefined)return;
    e.preventDefault();e.stopPropagation();
    this.commit(...this.range(edge,step,this.snapshot()));
  }
  down(e){
    if(e.button!==0||!e.isPrimary||this.drag||this.desk.guard())return;
    this.desk.pause();
    const current=this.snapshot(),{min,max}=this.desk.source;
    const {width,left}=this.rail.getBoundingClientRect();
    const scale=(max-min)/width;
    let edge=e.target.dataset.edge,offset=0;
    if(!edge){
      const at=min+Math.round((e.clientX-left)*scale);
      edge=at<current.start?'start':'end';
      offset=at-current[edge];
    }
    this.handles[edge].focus({preventScroll:true});
    this.drag={id:e.pointerId,edge,x:e.clientX,scale,current,offset};
    this.rail.setPointerCapture(e.pointerId);
    this.move(e);
  }
  move(e){
    if(this.drag?.id!==e.pointerId)return;
    const {edge,x,scale,offset,current}=this.drag;
    this.drag.bounds=this.range(edge,Math.round((e.clientX-x)*scale)+offset,current);
    this.render(...this.drag.bounds);
  }
  finish(e){
    if(this.drag?.id!==e.pointerId)return;
    this.move(e);
    const {bounds}=this.drag;
    this.drag=null;
    this.commit(...bounds);
  }
  cancel(){
    if(!this.drag)return;
    this.drag=null;
    this.refresh();
  }
}
