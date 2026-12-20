  const testing=new URLSearchParams(location.search).get('test')==='1';
  const recording=!testing && new URLSearchParams(location.search).get('record')==='1';
  function mount(folder,files) {
    for (const [name,data] of files) {
      const path=folder+'/'+name;
      Module.FS.mkdirTree(path.slice(0,path.lastIndexOf('/')));
      Module.FS.writeFile(path,data,{canOwn:true});
    }
  }
  function unmount(folder) {
    const fs=Module.FS;
    for (const name of fs.readdir(folder)) if (name!=='.' && name!=='..') {
      const path=folder+'/'+name;
      if (fs.isDir(fs.stat(path).mode)) unmount(path); else fs.unlink(path);
    }
    fs.rmdir(folder);
  }
  let changeSequence=0, activeRead;
  function supersede() {
    activeRead?.abort();
    activeRead=undefined;
    return ++changeSequence;
  }
  async function refresh(op='reloadData') {
    if (op!=='reloadData' && op!=='reload') throw Error('Unknown reload mode');
    const sequence=supersede(), job=activeRead=new AbortController();
    const {files,photo}=await readBundle({signal:job.signal}).finally(()=>{
      if (activeRead===job) activeRead=undefined;
    });
    const fs=Module.FS;
    if (sequence!==changeSequence) throw Error('A newer resource change superseded this request');
    // Mount and swap synchronously. A failed candidate keeps every old file,
    // including files renamed, deleted or moved to different directories.
    const pending='/ifscape-pending', backup='/ifscape-previous';
    fs.mkdir(pending);
    try { mount(pending,files); } catch (error) { unmount(pending); throw error; }
    fs.rename('/data',backup);
    let accepted=false;
    try {
      fs.rename(pending,'/data');
      const report=window.ifscape.control({op});
      accepted=report.reload?.accepted===true;
      if (accepted) photoName=photo;
      return report;
    } finally {
      if (accepted) unmount(backup);
      else {
        if (fs.analyzePath('/data').exists) unmount('/data');
        else unmount(pending);
        fs.rename(backup,'/data');
      }
    }
  }
  function patchFiles(changes,op='reload') {
    if (op!=='reloadData' && op!=='reload') throw Error('Unknown reload mode');
    supersede();
    const fs=Module.FS, saved=[];
    let accepted=false;
    try {
      for (const [name,data] of Object.entries(changes)) {
        if (!mountedPath(name) || (name.startsWith('engine/') && !name.startsWith('engine/shaders/')))
          throw Error('Invalid mounted file');
        const path='/data/'+name;
        saved.push([path,fs.readFile(path)]);
        fs.writeFile(path,typeof data==='string'||data instanceof Uint8Array?data:JSON.stringify(data));
      }
      const report=window.ifscape.control({op});
      accepted=report.reload?.accepted===true;
      return report;
    } finally {
      if (!accepted) for (const [path,previous] of saved) fs.writeFile(path,previous);
    }
  }
  function bindPlayer() {
    const json=(name,args=[],values=[])=>JSON.parse(Module.ccall(name,'string',args,values));
    // Large human input traces can exceed the temporary C stack space of ccall.
    const send=(name,data)=>{
      const text=JSON.stringify(data);
      if(text.length<65536) return json(name,['string'],[text]);
      const path='/tmp/ifscape-command.json';
      Module.FS.writeFile(path,text);
      try { return json(name,['number'],[0]); }
      finally { Module.FS.unlink(path); }
    };
    window.ifscape={
      inspect:()=>json('ifscape_inspect'),
      run:script=>send('ifscape_run',script),
      recording:()=>json('ifscape_recording'),
      stop:()=>json('ifscape_stop'),
      control:step=>send('ifscape_control',step),
      refresh, patchFiles,
      patch:(name,data,op)=>patchFiles({[name]:data},op)
    };
    // Studio owns input and records every edge, including window blur.
    // Focusing an invisible mount here used to inject a second, unrecorded
    // clear when focus returned to the editor, changing the first tick.
    if (testing && new URLSearchParams(location.search).get('studio')==='1') {
      Module['clearInput']=()=>{};
      loader.hidden=true;
      return;
    }
    const input=(kind,key='',a=0,b=0,c=0)=>Module.ccall('player_input',null,['number','string','number','number','number'],[kind,key,a,b,c]);
    // Field focus in the development player must also release the pointer
    // tracked by the HTML shell, not just held keys in the simulation.
    Module['clearInput']=listen(input,e=>{
      if (recording && e.code==='F9') {
        e.preventDefault();
        if (e.type==='keydown' && !e.repeat) {
          const link=document.createElement('a');
          const replay=JSON.stringify(window.ifscape.recording(),null,2);
          link.href=URL.createObjectURL(new Blob([replay],{type:'application/json'}));
          link.download='ifscape-replay.json'; link.click();
          setTimeout(()=>URL.revokeObjectURL(link.href),10000);
        }
        return true;
      }
      return false;
    });
  }
  var Module={
    canvas, testing, recording, bindPlayer, fail, onAbort:fail,
    preRun:[()=>{
      Module.addRunDependency('ifscape-resources');
      readBundle({boot:true}).then(({files,photo})=>{
        mount('/data',files);
        photoName=photo;
        Module.removeRunDependency('ifscape-resources');
      }).catch(fail);
    }],
    setStatus(text) {
      const found=/\((\d+(?:\.\d+)?)\/(\d+)\)/.exec(text);
      if (found && +found[2]) {
        const percent=Math.floor(100*(+found[1])/(+found[2]));
        progressBar.value=percent; statusLine.textContent='正在载入场景  '+percent+'%';
      }
    }
  };
  resize();
