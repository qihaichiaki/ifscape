  // Read one file at a time. Each Uint8Array becomes that file's MEMFS
  // backing storage so a later patch can release it independently.
  async function readBundle({boot=false,signal}={}) {
    const response=await fetch('game.data',{cache:'no-store',signal});
    if (!response.ok || !response.body) throw Error('game.data HTTP '+response.status);
    const reader=response.body.getReader(), decode=new TextDecoder('utf-8',{fatal:true});
    const MiB=1024*1024;
    let chunk=new Uint8Array(0), cursor=0, consumed=0, total=0, percent=-1;
    function progress() {
      if (!boot || !total || progressBar.hidden) return;
      const next=Math.min(99,Math.floor(consumed*100/total));
      if (next===percent) return;
      percent=next;
      progressBar.value=next;
      statusLine.textContent='正在载入资源  '+next+'%  ·  '+(total/MiB).toFixed(1)+' MiB';
    }
    async function more() {
      while (cursor===chunk.length) {
        const {done,value}=await reader.read();
        if (done) return false;
        chunk=value;
        cursor=0;
      }
      return true;
    }
    async function take(size) {
      const bytes=new Uint8Array(size);
      for (let offset=0;offset<size;) {
        if (cursor===chunk.length && !await more()) throw Error('Incomplete game.data');
        const count=Math.min(chunk.length-cursor,size-offset);
        bytes.set(chunk.subarray(cursor,cursor+count),offset);
        cursor+=count;
        offset+=count;
        consumed+=count;
        progress();
      }
      return bytes;
    }
    try {
      const prefix=await take(12);
      if (decode.decode(prefix.subarray(0,8))!=='IFSRES1\n') throw Error('Invalid game.data');
      const indexSize=new DataView(prefix.buffer).getUint32(8,true);
      if (!indexSize || indexSize>64*MiB) throw Error('Invalid game.data index size');
      const entries=JSON.parse(decode.decode(await take(indexSize)));
      if (!Array.isArray(entries)) throw Error('Invalid game.data index');
      const files=new Map();
      total=consumed;
      for (const item of entries) {
        if (!Array.isArray(item) || item.length!==3) throw Error('Invalid game.data entry');
        const [name,size,sha]=item;
        if (!mountedPath(name) || files.has(name) || !Number.isSafeInteger(size) || size<0 || size>512*MiB ||
            typeof sha!=='string' || !/^[0-9a-f]{64}$/.test(sha)) throw Error('Invalid game.data entry');
        total+=size;
        files.set(name,null);
      }
      if (!files.has('game.json') || !Number.isSafeInteger(total)) throw Error('Incomplete game.data');
      // Content-Length can describe the compressed transport. The decoded
      // stream, not the header, is authoritative in that case.
      const length=response.headers.get('Content-Length');
      if (length && !response.headers.has('Content-Encoding') && Number(length)!==total)
        throw Error('Invalid game.data length');
      progress();
      // Web Crypto takes a copy. Limit each wave to eight files or 16 MiB,
      // allowing one oversized file to be verified on its own.
      const batch=[];
      let queued=0;
      async function verify() {
        await Promise.all(batch.map(async ([name,sha])=>{
          const hash=await crypto.subtle.digest('SHA-256',files.get(name));
          const actual=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
          if (sha!==actual) throw Error('Invalid asset digest: '+name);
        }));
        queued=batch.length=0;
      }
      for (const [name,size,sha] of entries) {
        if (batch.length && (batch.length===8 || queued+size>16*MiB)) await verify();
        files.set(name,await take(size));
        if (window.crypto?.subtle) {batch.push([name,sha]);queued+=size;}
      }
      if (batch.length) await verify();
      if (await more()) throw Error('Unexpected data after game.data');
      const game=JSON.parse(decode.decode(files.get('game.json')));
      const photo=game.player?.screenshots===true && /^[a-z][a-z0-9_]{0,47}$/.test(game.id)?game.id:'';
      if (boot && !progressBar.hidden) {
        progressBar.value=100;
        statusLine.textContent='正在准备场景…';
      }
      return {files,photo};
    } catch (error) {
      await reader.cancel().catch(()=>{});
      throw error;
    } finally {
      reader.releaseLock();
    }
  }
