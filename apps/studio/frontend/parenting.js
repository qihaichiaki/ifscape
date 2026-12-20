// Track pointer capture on the list itself. A virtualized row can leave the
// DOM halfway through a drag, particularly when scrolling to the scene root.
import {$} from './ui.js';

export function bindParenting(tree){
  const {app,list}=tree;
  list.addEventListener('pointerdown',down=>{
    const start=down.target.closest('[data-node]'),s=app.state;
    if(!start||!s||s.dimension!=='3d'||tree.scope==='live'||app.scenes.foreign||app.review.active||
       down.button!==0||!down.isPrimary||down.shiftKey||down.pointerType==='touch'||down.target.closest('button'))return;
    const id=start.dataset.node,ids=s.selectedIds.includes(id)?s.selectedIds:[id];
    const doc=list.ownerDocument,win=doc.defaultView,footer=$('.treefoot',tree.root);
    const abort=new AbortController(),watch={signal:abort.signal,capture:true};
    let active=false,parent,row,cursor,scroll=0;
    const invalid=key=>{
      if(key&&s.document.instances?.[key]?.path)return '请选择预制件根对象';
      for(let k=key;k;k=s.document.values.entities[k]?.parent)
        if(ids.includes(k))return '不能挂到自己或子对象上';
      return '';
    };
    const clear=()=>{
      row?.classList.remove('drop-parent','drop-refused');
      row=null;
      parent=undefined;
    };
    const point=()=>{
      const next=doc.elementFromPoint(cursor.clientX,cursor.clientY)?.closest('[data-node],.root-node');
      if(next===row)return;
      clear();
      if(!next||!list.contains(next)){
        footer.textContent='松开取消 · 拖到场景名可移至根';
        return;
      }
      row=next;
      const key=row.dataset.node||'',reason=invalid(key);
      row.classList.add(reason?'drop-refused':'drop-parent');
      if(!reason)parent=key;
      footer.textContent=reason||(key?'挂到 '+key:'移至场景根')+' · 保持世界姿态';
    };
    const auto=()=>{
      const {top,bottom,left,right}=list.getBoundingClientRect(),x=cursor.clientX,y=cursor.clientY;
      const step=y<top+22?-10:y>bottom-22?10:0;
      if(step&&x>=left&&x<=right&&row!==tree.header){
        list.scrollTop+=step;
        tree.paint();
        point();
      }
      scroll=win.requestAnimationFrame(auto);
    };
    const cancel=()=>{
      abort.abort();
      if(!active)return;
      win.cancelAnimationFrame(scroll);
      clear();
      if(list.hasPointerCapture(down.pointerId))list.releasePointerCapture(down.pointerId);
      list.classList.remove('parenting');
      tree.footer();
    };
    doc.addEventListener('pointermove',e=>{
      if(e.pointerId!==down.pointerId)return;
      cursor=e;
      if(!active){
        if(Math.hypot(e.clientX-down.clientX,e.clientY-down.clientY)<5)return;
        if(!e.buttons||s.revision!==app.state.revision){cancel();return;}
        active=true;
        list.setPointerCapture(down.pointerId);
        list.classList.add('parenting');
        scroll=win.requestAnimationFrame(auto);
      }
      e.preventDefault();
      point();
    },watch);
    doc.addEventListener('pointerup',e=>{
      if(e.pointerId!==down.pointerId)return;
      if(!active){cancel();return;}
      cursor=e;point();
      const target=parent;
      cancel();
      if(target!==undefined)app.action('reparent',{ids,parent:target,revision:s.revision,copy:s.copy});
    },watch);
    doc.addEventListener('keydown',e=>{
      if(e.key==='Escape'&&active){e.preventDefault();e.stopImmediatePropagation();cancel();}
    },watch);
    doc.addEventListener('pointercancel',cancel,watch);
    list.addEventListener('lostpointercapture',cancel,watch);
    win.addEventListener('blur',cancel,{signal:abort.signal});
  });
}
