// Shared by the Web player and Studio. Keep DelayNetwork self-contained
// so the audio thread and the offline convolution fallback use the same DSP.
(() => {
  class DelayNetwork {
    constructor(rate) {
      this.rate=rate;
      this.lengths=[277,397,631,839,743,1153,1361,1759,1973,2273,2531,2777]
        .map(x=>new Float32Array(Math.round(x*rate/48000)));
      this.heads=new Int32Array(12);
      this.pre=new Float32Array(Math.round(.12*rate)+1);
      this.head=0;
      this.diffusion=[.62,.61,-.62,.66];
      this.pole=Math.exp(-2*Math.PI*3200/rate);
      this.feedback=new Float32Array(8);
      this.low=new Float32Array(8);
      this.high=new Float32Array(8);
      this.filtered=new Float32Array(8);
    }
    configure(settings,seconds=0) {
      const {decay,hfRatio,preDelay}=settings;
      for(let i=0;i<8;++i){
        const power=-3*this.lengths[i+4].length/(this.rate*decay);
        this.low[i]=10**power;
        this.high[i]=10**(power/hfRatio);
      }
      const delay=Math.round(preDelay*this.rate);
      this.old=this.delay??delay;
      this.delay=delay;
      this.span=this.old===delay?0:Math.round(seconds*this.rate);
      this.step=0;
    }
    run(input,left,right) {
      const data=this.lengths,head=this.heads,pre=this.pre,f=this.feedback,y=this.filtered;
      for(let k=0;k<left.length;++k){
        pre[this.head]=input?.[k]*.5||0;
        let v=pre[(this.head+pre.length-this.delay)%pre.length];
        if(this.step<this.span){
          const a=pre[(this.head+pre.length-this.old)%pre.length];
          v=a+(v-a)*this.step++/this.span;
        }
        if(++this.head===pre.length)this.head=0;
        for(let i=0;i<4;++i){
          const d=data[i],p=head[i],tap=d[p],a=this.diffusion[i],next=v+a*tap;
          d[p]=Math.abs(next)<1e-20?0:next;
          v=tap-a*next;
          head[i]=p+1===d.length?0:p+1;
        }
        let sum=0,l=0,r=0;
        for(let j=0;j<8;++j){
          const i=j+4,tap=data[i][head[i]];
          l+=j&4?tap:-tap;
          r+=j&2?tap:-tap;
          y[j]=tap+(y[j]-tap)*this.pole;
          f[j]=this.high[j]*tap+(this.low[j]-this.high[j])*y[j];
          sum+=f[j];
        }
        const common=v-.25*sum;
        for(let j=0;j<8;++j){
          const i=j+4,d=data[i],p=head[i],next=common+f[j];
          d[p]=Math.abs(next)<1e-20?0:next;
          head[i]=p+1===d.length?0:p+1;
        }
        left[k]=l*.204;
        right[k]=r*.204;
      }
    }
  }

  function register(){
    class Room extends AudioWorkletProcessor {
      constructor(options) {
        super();
        this.dsp=new DelayNetwork(sampleRate);
        this.dsp.configure(options.processorOptions);
        this.port.onmessage=({data})=>{
          if(!data){this.dsp=null;return;}
          this.dsp.configure(data,data.fade);
        };
      }
      process(inputs,outputs){
        if(!this.dsp)return false;
        this.dsp.run(inputs[0][0],outputs[0][0],outputs[0][1]);
        return true;
      }
    }
    registerProcessor('ifscape-room',Room);
  }

  // Two Studio iframes may use one monitor context. Register the processor
  // at most once per context even if their JavaScript realms are different.
  const registration=Symbol.for('ifscape.room.registration');
  const prepared=Symbol.for('ifscape.room.prepared');
  const names=['effects','music','dialogue','ui'];
  const matches=(a,b)=>a&&a.decay===b.decay&&a.hfRatio===b.hfRatio&&a.preDelay===b.preDelay;
  function convolver(ctx,s) {
    const frames=Math.ceil((s.decay*1.1+s.preDelay+.1)*ctx.sampleRate);
    const ir=ctx.createBuffer(2,frames,ctx.sampleRate);
    const dsp=new DelayNetwork(ctx.sampleRate);
    dsp.configure(s);
    dsp.run([1],ir.getChannelData(0),ir.getChannelData(1));
    const node=ctx.createConvolver();
    node.normalize=false;
    node.buffer=ir;
    return node;
  }
  function ramp(p,to,seconds,now,initial=-1) {
    const start=initial>=0?initial:p.value;
    p.cancelScheduledValues(now);
    p.setValueAtTime(seconds?start:to,now);
    if(seconds)p.linearRampToValueAtTime(to,now+seconds);
  }
  function gain(ctx,value=1) {
    const g=ctx.createGain();
    g.gain.value=value;
    return g;
  }

  // A loop can move behind a wall without replacing its playing source.
  // Allocate the filter and the send only when the game first needs them.
  class Route {
    constructor(graph,node,bus,send,occlusion,dry){
      this.graph=graph;
      this.node=node;
      this.update(bus,send,occlusion,0,dry);
    }
    update(bus,send=0,occlusion=0,fade=0,dry=1,from=null) {
      const g=this.graph,ctx=g.ctx,now=ctx.currentTime,layer=g.lane(bus);
      const trim=dry!==1||(from&&from.dry!==1);
      if(!this.direct&&(send||occlusion||trim||from?.send||from?.occlusion)){
        if(this.lane)this.node.disconnect(this.lane.dry);
        this.lane=null;
        this.direct=this.node.connect(gain(ctx));
      }
      if(!this.trim&&trim){
        // Trim the sum of the open and filtered paths. A changing dry gain
        // must not alter the room send or an independent occlusion ramp.
        if(this.lane){
          this.direct.disconnect(this.lane.dry);
          this.low?.disconnect(this.lane.dry);
        }
        this.trim=this.direct.connect(gain(ctx));
        this.low?.connect(this.trim);
        if(this.lane)this.trim.connect(this.lane.dry);
      }
      if((occlusion||from?.occlusion)&&!this.low){
        const a=Math.exp(-2*Math.PI*1100/ctx.sampleRate);
        this.filter=ctx.createIIRFilter([1-a],[1,-a]);
        this.low=this.node.connect(this.filter).connect(gain(ctx,0));
        if(this.trim)this.low.connect(this.trim);
        else if(this.lane)this.low.connect(this.lane.dry);
      }
      if((send||from?.send)&&!this.send){
        this.send=this.node.connect(gain(ctx,0));
        if(this.lane)this.send.connect(this.lane.send);
      }
      if(layer!==this.lane){
        if(this.lane){
          (this.trim||this.direct||this.node).disconnect(this.lane.dry);
          this.send?.disconnect(this.lane.send);
          if(!this.trim)this.low?.disconnect(this.lane.dry);
        }
        (this.trim||this.direct||this.node).connect(layer.dry);
        this.send?.connect(layer.send);
        if(!this.trim)this.low?.connect(layer.dry);
        this.lane=layer;
      }
      // AudioParam.value can still contain the node's default in the first
      // quantum. Seeking supplies the exact starting mix for each ramp.
      if(this.direct)ramp(this.direct.gain,1-occlusion,fade,now,from?1-from.occlusion:-1);
      if(this.low)ramp(this.low.gain,.38*occlusion,fade,now,from ? .38*from.occlusion : -1);
      if(this.trim)ramp(this.trim.gain,dry,fade,now,from?.dry);
      if(this.send)ramp(this.send.gain,send,fade,now,from?.send);
    }
    close(){
      this.node.disconnect();
      this.direct?.disconnect();
      this.trim?.disconnect();
      this.send?.disconnect();
      this.filter?.disconnect();
      this.low?.disconnect();
    }
  }

  class Acoustics {
    static prime(ctx) {
      if(!ctx?.audioWorklet||typeof AudioWorkletNode==='undefined')return Promise.resolve(false);
      if(!ctx[registration]){
        const promise=(async()=>{
          let url;
          try{
            const code=DelayNetwork.toString()+'\n('+register.toString()+')()';
            url=URL.createObjectURL(new Blob([code],{type:'text/javascript'}));
            await ctx.audioWorklet.addModule(url);
            return true;
          }catch{return false;}
          finally{if(url)URL.revokeObjectURL(url);}
        })();
        ctx[registration]=promise;
        promise.then(ready=>{promise.installed=ready;});
      }
      return ctx[registration];
    }
    static prepare(ctx,settings,owner){
      // A suspended context can register a worklet and also build a detached
      // convolver. Keep at most the most recent requested room until unlock.
      if(!ctx)return;
      const current=ctx[prepared];
      if(!settings.gain){Acoustics.forget(ctx,owner);return;}
      if(current?.owner===owner&&matches(current.settings,settings))return;
      const pending=ctx[prepared]={settings,owner};
      Acoustics.prime(ctx).then(worklet=>{
        if(ctx[prepared]!==pending)return;
        if(worklet||ctx.state==='closed'){ctx[prepared]=null;return;}
        try{pending.node=convolver(ctx,settings);}
        catch{ctx[prepared]=null;}
      });
    }
    static forget(ctx,owner){
      if(ctx?.[prepared]?.owner===owner)ctx[prepared]=null;
    }
    constructor(ctx,output,monitor=false){
      this.ctx=ctx;
      this.output=output;
      this.monitor=!!monitor;
      this.backend='off';
      this.lanes=[];
      this.meters=[];
      this.peaks=new Float32Array(5);
    }
    meter(index,node){
      if(!this.monitor)return;
      const split=this.ctx.createChannelSplitter(2);
      node.connect(split);
      const pair=[this.ctx.createAnalyser(),this.ctx.createAnalyser()];
      for(let i=0;i<2;++i)split.connect(pair[i],i);
      this.meters[index]=pair;
      this.pcm??=new Float32Array(pair[0].fftSize);
    }
    sample(){
      this.meters.forEach((pair,i)=>{
        for(const analyser of pair){
          analyser.getFloatTimeDomainData(this.pcm);
          let high=this.peaks[i];
          for(const x of this.pcm)high=Math.max(high,Math.abs(x));
          this.peaks[i]=high;
        }
      });
    }
    lane(bus){
      const i=typeof bus==='string'?names.indexOf(bus):bus;
      if(!this.lanes[i]){
        const dry=gain(this.ctx),send=gain(this.ctx);
        dry.connect(this.output);
        this.meter(i,dry);
        if(this.input)send.connect(this.input);
        this.lanes[i]={dry,send};
      }
      return this.lanes[i];
    }
    route(node,bus=0,send=0,occlusion=0,dry=1){
      return new Route(this,node,bus,send,occlusion,dry);
    }
    bus(bus,level,seconds=0,initial=-1){
      const lane=this.lane(bus),now=this.ctx.currentTime;
      for(const g of [lane.dry,lane.send])ramp(g.gain,level,seconds,now,initial);
    }
    createRoom(){
      const ctx=this.ctx;
      this.input=gain(ctx);
      this.input.channelCount=1;
      this.input.channelCountMode='explicit';
      this.wet=gain(ctx,0);
      this.wet.connect(this.output);
      this.meter(4,this.wet);
      for(const lane of this.lanes)if(lane)lane.send.connect(this.input);
    }
    // Insecure origins and restrictive script policies can block worklets.
    // Render the same response once for the browser's convolution engine.
    convolve(){
      const s=this.settings,ctx=this.ctx;
      const cache=ctx[prepared];
      ctx[prepared]=null;
      // Crossing a doorway repeatedly must not rebuild the response or the
      // browser's FFT plan. Keep one outgoing room with its input removed.
      // Its return fades to zero while the old tail drains on the audio clock.
      const back=s.fade&&matches(this.spare?.settings,s)?this.spare:null;
      if(back)this.spare=null;
      else this.dropSpare();
      const node=back?.node||(matches(cache?.settings,s)&&cache.node)||convolver(ctx,s);
      const now=ctx.currentTime;
      if(this.processor&&s.fade&&this.processor.buffer.length*8<=3*1024*1024){
        this.input.disconnect(this.processor);
        ramp(this.path.gain,0,s.fade,now);
        this.spare={node:this.processor,path:this.path,settings:this.shape};
      }else this.detach();
      this.input.connect(node);
      this.path=back?.path||node.connect(gain(ctx,this.spare?0:1));
      if(!back)this.path.connect(this.wet);
      ramp(this.path.gain,1,this.spare?s.fade:0,now);
      this.processor=node;
      this.shape=s;
      this.backend='convolution';
    }
    async start(){
      this.backend='loading';
      const ready=this.ctx[prepared]?.node ? {installed:false} : Acoustics.prime(this.ctx);
      const worklet=ready.installed??await ready;
      if(this.closed||this.backend!=='loading')return;
      if(worklet){
        try{
          const node=new AudioWorkletNode(this.ctx,'ifscape-room',{
            numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[2],processorOptions:this.settings
          });
          this.input.connect(node).connect(this.wet);
          this.processor=node;
          this.shape=this.settings;
          this.backend='worklet';
          return;
        }catch{ /* use convolution below */ }
      }
      try{this.convolve();}
      catch(error){
        this.detach();
        console.warn('Web Audio reverb unavailable',error);
      }
    }
    cancelFade(){
      if(!this.timer)return;
      this.timer.onended=null;
      this.timer.disconnect();
      this.timer=null;
    }
    room(s,initial=-1){
      this.settings=s;
      if(!this.input){
        if(!s.gain)return;
        this.createRoom();
      }
      ramp(this.wet.gain,s.gain,s.fade||0,this.ctx.currentTime,initial);
      this.cancelFade();
      if(!s.gain){
        if(!s.fade)this.detach();
        else{
          // Follow the audio clock through tab suspension, not wall time.
          const timer=this.timer=this.ctx.createConstantSource();
          timer.offset.value=0;
          timer.connect(this.wet);
          timer.onended=()=>{
            if(this.timer!==timer)return;
            this.cancelFade();
            this.detach();
          };
          timer.start();
          timer.stop(this.ctx.currentTime+s.fade);
        }
        return;
      }
      if(this.backend==='off')this.ready=this.start();
      else if(!matches(this.shape,s)){
        if(this.backend==='worklet'){
          this.processor.port.postMessage(s);
          this.shape=s;
        }
        if(this.backend==='convolution'){
          try{this.convolve();}
          catch(error){console.warn('Web Audio reverb unchanged',error);}
        }
      }
    }
    dropSpare(){
      this.spare?.node.disconnect();
      this.spare?.path.disconnect();
      this.spare=null;
    }
    detach(){
      this.dropSpare();
      if(this.processor){
        this.path?.disconnect();
        this.path=null;
        this.processor.port?.postMessage(null);
        this.processor.port?.close();
        this.input.disconnect(this.processor);
        this.processor.disconnect();
        this.processor=null;
        this.shape=null;
      }
      this.backend='off';
    }
    close(){
      this.closed=true;
      this.cancelFade();
      this.detach();
      this.wet?.disconnect();
      for(const lane of this.lanes)if(lane){
        lane.dry.disconnect();
        lane.send.disconnect();
      }
    }
  }
  globalThis.IfscapeAcoustics=Acoustics;
})();
