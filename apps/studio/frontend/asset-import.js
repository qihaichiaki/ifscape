// Obtain bytes only from files deliberately selected or dropped here.
// Never send an absolute source path, or let a late read confirm a new dialog.
import {$,$$,icon,esc} from './ui.js';

const types='.glb,.png,.jpg,.jpeg,.wav,.ogg';
const ext=name=>name.slice(name.lastIndexOf('.')).toLowerCase();
export const bytes=n=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KiB':(n/1048576).toFixed(1)+' MiB';

export function bindImport(desk){
  const button=$('#assetImport');
  const input=$('#assetImportFiles');
  input.accept=types;
  button.onclick=()=>{input.value='';input.click();};
  input.onchange=()=>{if(input.files.length)review(desk,Array.from(input.files),desk.path);};
  fileDrop(desk.root,files=>review(desk,files,desk.path));
}

export function fileDrop(root,choose){
  root.addEventListener('dragover',e=>{
    if(!e.dataTransfer.types.includes('Files'))return;
    e.preventDefault();
    e.dataTransfer.dropEffect='copy';
    root.classList.add('asset-drag');
  });
  root.addEventListener('dragleave',e=>{if(!root.contains(e.relatedTarget))root.classList.remove('asset-drag');});
  root.addEventListener('drop',e=>{
    root.classList.remove('asset-drag');
    if(!e.dataTransfer.types.includes('Files'))return;
    e.preventDefault();
    if(e.dataTransfer.files.length)choose(Array.from(e.dataTransfer.files),e);
  });
}

export function review(desk,files,folder,names=files.map(f=>f.name),drop,selectedModel){
  const total=files.reduce((n,f)=>n+f.size,0),formats=types.split(',');
  const models=drop?files.slice(0,64).flatMap((f,i)=>ext(f.name)==='.glb'?[i]:[]):[];
  const tool=desk.paint(`<h2>导入副本<small>${files.length} 项 · ${bytes(total)}</small></h2>
    <p>选择工程内的目标目录。可直接修改副本名称。原件保持不变，同名文件不会覆盖。</p>
    <label class="asset-rename">目标目录<input id="assetImportFolder" value="${esc(folder)}" spellcheck="false"></label>
    ${models.length?`<label class="asset-rename">原落点预览<select id="importPlace">
      ${models.map(i=>`<option value="${i}">${esc(names[i])}</option>`).join('')}<option value="">仅导入</option>
      </select></label><p>导入后可按 F 适配画面，Enter 放置，Esc 取消放置。已导入的副本会保留。</p>`:''}
    <div class="asset-sources scroll">${files.slice(0,64).map((file,i)=>`<label>
      <span class="clip" title="${esc(file.name)}">${esc(file.name)}</span><small>${bytes(file.size)}</small>
      <input data-import-name aria-label="${esc(file.name)} 的副本名称" spellcheck="false" value="${esc(names[i])}"></label>`).join('')}</div>
    <p class="hint">支持自包含 GLB、PNG、JPEG、WAV 和 Ogg Vorbis。每批最多 64 个文件、512 MiB。校验并试载成功后写入，场景草稿保留。</p>
    <div id="assetTransfer"><p role="status"></p><progress hidden max="${total}" value="0"></progress></div>
    <div class="asset-approve"><button id="assetCancelImport">取消</button>
      <button class="primary" id="assetApplyImport">${icon('plus',14)}校验并导入</button></div>`);
  const inputs=$$('[data-import-name]',tool),place=$('#importPlace',tool);
  if(place&&selectedModel!==undefined)place.value=selectedModel;
  const status=$('#assetTransfer p'),bar=$('#assetTransfer progress');
  const dest=$('#assetImportFolder'),apply=$('#assetApplyImport');
  const list=()=>inputs.map(({value},i)=>({file:dest.value.replace(/\/$/,'')+'/'+value,bytes:files[i].size}));
  const refresh=()=>{
    if(place)models.forEach((id,i)=>{place.options[i].textContent=inputs[id].value;});
    const paths=list().map(v=>v.file.toLowerCase());
    const problem=files.length>64||total>512*1024**2?'请拆分成较小的批次。':
      files.some(f=>ext(f.name)==='.fbx')?'请把 FBX 和贴图放入工程 art/，再用 Windows 工作台的「FBX 导入与更新」。':
      files.some(f=>!f.size||!formats.includes(ext(f.name)))?'有空文件或不支持的格式。请重新选择。':
      !/^assets(?:\/|$)/.test(dest.value)?'目录应从 assets 开始。':
      inputs.some(({value},i)=>/[\\/]/.test(value)||ext(value)!==ext(files[i].name))?'请保留原扩展名，在目录栏设置路径。':
      paths.length!==new Set(paths).size?'请为同名文件选择不同的副本名。':'';
    apply.disabled=!!problem;
    status.classList.toggle('warning',!!problem);
    status.textContent=problem;
  };
  for(const field of [dest,...inputs])field.oninput=refresh;
  refresh();
  $('#assetCancelImport').onclick=()=>drop?desk.dialog.close():desk.folder(desk.path);
  apply.onclick=async()=>{
    if(!desk.valid()||apply.disabled)return;
    const current=()=>desk.valid()&&bar.isConnected;
    const selected=list(),names=inputs.map(i=>i.value),folder=dest.value;
    const source=place?.value?selected[+place.value].file:'';
    if(place)place.disabled=true;
    for(const field of [apply,dest,...inputs])field.disabled=true;
    bar.hidden=false;
    status.textContent='正在核对工程和目标文件名…';
    const {app}=desk,{revision,stamp}=app.state;
    let issue,token,transferred=0;
    const send=async args=>{
      const reply=await app.op('resources.upload',args,revision,e=>issue=e);
      if(!reply)throw issue||Error('传输中断。');
      return reply;
    };
    const again=target=>()=>review(target,files,folder,names,drop,place?.value);
    try{
      const start=await send({action:'begin',stamp,files:selected});
      token=start.token;
      for(const [index,file] of files.entries()){
        for(let offset=0;offset<file.size;offset+=start.chunk){
          if(!current())return;
          const piece=file.slice(offset,offset+start.chunk);
          const data=await chunk(piece);
          if(!current())return;
          await send({action:'write',token,index,offset,data});
          transferred+=piece.size;
          bar.value=transferred;
          status.textContent=`${index+1} / ${files.length}　${file.name}　${Math.floor(transferred*100/total)}%`;
        }
      }
      if(!current())return;
      desk.dialog.close();
      app.busy('正在校验素材并试载临时副本…');
      let reply;
      try{reply=await app.op('resources.import',{token},revision,e=>issue=e);}
      finally{app.busy('');}
      if(app.closed||app.state.copy!==desk.copy||desk.dialog.open)return;
      const result=reply?.result?.asset;
      if(!result){
        const next=desk.reopen();
        next.problem(issue||Error('未收到导入结果。请检查资源更新。'),again(next));
        return;
      }
      token=null;
      if(drop)app.panels.imported(result.files);
      if(source&&result.files.includes(source)){
        app.toast('已导入 '+result.count+' 项。请确认落点。');
        try{await app.panels.catalog.fromDrop(source,drop);}catch(error){app.error(error);}
        return;
      }
      desk.reopen(result.files[0]);
      app.toast('已导入 '+result.count+' 项。');
    }catch(error){
      if(current())desk.problem(error,again(desk));
    }finally{
      if(token&&!app.closed&&app.state.copy===desk.copy)
        await app.op('resources.upload',{action:'cancel',token},undefined,()=>{});
    }
  };
}

function chunk(blob){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.slice(reader.result.indexOf(',')+1));
    reader.onerror=()=>reject(Error('无法读取所选文件，请重新选择。'));
    reader.readAsDataURL(blob);
  });
}
