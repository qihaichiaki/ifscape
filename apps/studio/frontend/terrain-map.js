// The diagnostic image uses raster proportions. Draw at the world aspect
// ratio so a pick is also a valid point for a scene edit or brush recipe.
import {GroundMap} from './partition-map.js';

export class TerrainMap extends GroundMap{
  constructor(canvas,pick){
    super(canvas);
    this.grid=true;
    canvas.onpointerup=e=>{
      const d=this.drag;
      if(!this.report||!d||d.id!==e.pointerId||e.button!==0||Math.hypot(d.x-e.clientX,d.y-e.clientY)>3)return;
      const [x,z]=this.world(e),{origin:o,size:s}=this.report;
      if(x>=o[0]&&x<=o[0]+s[0]&&z>=o[2]&&z<=o[2]+s[2])pick(x,z);
    };
    canvas.ondblclick=()=>this.fit();
  }
  set(report,image){
    const prior=this.report;
    this.image=image;
    this.report=report;
    const {origin:o,size:s}=report;
    if(!prior||[0,2].some(i=>o[i]!==prior.origin[i]||s[i]!==prior.size[i])){
      this.marker=[o[0]+s[0]*.5,o[2]+s[2]*.5];
      this.fit();
    }
    this.draw();
  }
  fit(){
    if(!this.report)return;
    const {origin:o,size:s}=this.report;
    this.x=o[0]+s[0]*.5;
    this.z=o[2]+s[2]*.5;
    this.scale=Math.min(Math.max(24,this.canvas.clientWidth-42)/s[0],Math.max(24,this.canvas.clientHeight-60)/s[2]);
    this.draw();
  }
  overlay(g,X,Z){
    if(!this.report)return;
    const {origin:o,size:s,tiles:[cols,rows]}=this.report;
    const x=X(o[0]),z=Z(o[2]),w=this.scale*s[0],h=this.scale*s[2];
    g.drawImage(this.image,x,z,w,h);
    g.strokeStyle='#b3d0c868';g.lineWidth=1;
    g.strokeRect(x,z,w,h);
    if(this.grid){
      g.beginPath();
      if(w/cols>=6)for(let i=1;i<cols;i++){
        const u=x+w*i/cols;
        g.moveTo(u,z);g.lineTo(u,z+h);
      }
      if(h/rows>=6)for(let i=1;i<rows;i++){
        const v=z+h*i/rows;
        g.moveTo(x,v);g.lineTo(x+w,v);
      }
      g.strokeStyle='#14253190';g.lineWidth=2.5;g.stroke();
      g.strokeStyle='#edf8ecac';g.lineWidth=.8;g.stroke();
    }
    const [a,b]=this.marker;
    g.translate(X(a),Z(b));
    g.beginPath();g.arc(0,0,5,0,Math.PI*2);
    for(let i=0;i<4;i++){
      g.rotate(Math.PI*.5);g.moveTo(0,7);g.lineTo(0,13);
    }
    g.strokeStyle='#08171e';g.lineWidth=4;g.stroke();
    g.strokeStyle='#fff5c9';g.lineWidth=2;g.stroke();
  }
}
