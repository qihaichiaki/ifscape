// Store physical key codes so that changing the input language keeps the same controls.
const camera='场景导航', flight='自由飞行', tools='编辑工具';
export const actions=[
  ['fly','切换自由飞行',camera,'key','KeyV','仅 3D 场景，Esc 也可退出'],
  ['orbit','环绕观察',camera,'mouse','Alt+Mouse0','围绕观察中心旋转'],
  ['pan','平移视图',camera,'mouse','Mouse1','拖动平移 2D / 3D 视图'],
  ['panKey','按住平移',camera,'direction','Space','按住此键并拖动左键'],
  ['holdFly','按住飞行',camera,'mouse','','可选，按住鼠标键转向和飞行，松开退出'],
  ['focus','聚焦选择',camera,'key','KeyF','也可双击对象'],
  ['projection','正交 / 透视',camera,'key','KeyY'],
  ['look','转动视角',flight,'mouse','Mouse0','飞行时拖动，可用鼠标键或 Shift 组合'],
  ['fly.forward','前进',flight,'direction','KeyW'],
  ['fly.back','后退',flight,'direction','KeyS'],
  ['fly.left','向左',flight,'direction','KeyA'],
  ['fly.right','向右',flight,'direction','KeyD'],
  ['fly.up','上升',flight,'direction','KeyE'],
  ['fly.down','下降',flight,'direction','KeyQ'],
  ['fly.boost','加速',flight,'modifier','Shift','按住 Shift 或自定义单键，速度提高至 3 倍'],
  ['tool:hand','手形平移',tools,'key','KeyQ'],
  ['tool:move','移动对象',tools,'key','KeyW'],
  ['tool:rotate','旋转对象',tools,'key','KeyE'],
  ['tool:scale','缩放对象',tools,'key','KeyR'],
  ['tool:moveXZ','等高拖动',tools,'key','KeyT','仅 3D 场景，拖动物体并保持世界高度'],
  ['grid','显示网格',tools,'key','KeyG']
].map(([id,label,group,type,defaultKey,hint])=>({id,label,group,type,defaultKey,hint}));

export function resolveBindings(overrides={}){
  const resolved=Object.fromEntries(actions.map(a=>[a.id,overrides[a.id]??a.defaultKey]));
  // Keep existing custom shortcuts when opening a workspace from before T was assigned.
  if(!Object.hasOwn(overrides,'tool:moveXZ')&&actions.some(a=>a.group!==flight&&overrides[a.id]==='KeyT'))
    resolved['tool:moveXZ']='';
  return resolved;
}
export const legacyBindings=()=>resolveBindings({holdFly:'Mouse2'});
const names={Mouse0:'左键',Mouse1:'中键',Mouse2:'右键',Space:'空格',ArrowUp:'↑',ArrowDown:'↓',
  ArrowLeft:'←',ArrowRight:'→',BracketLeft:'[',BracketRight:']',Minus:'-',Equal:'=',Comma:',',
  Period:'.',Backquote:'`',Slash:'/',Backslash:'\\',Semicolon:';',Quote:"'"};
export function formatKey(value){
  if(!value)return '未绑定';
  return value.split('+').map(k=>Object.hasOwn(names,k)?names[k]:k.replace(/^(Key|Digit)/,'')).join(' + ');
}
export function captureKey(e,action){
  const mouse=e.type==='pointerdown'||e.type==='mousedown';
  const code=mouse?'Mouse'+e.button:e.code;
  if(!code||e.isComposing)return null;
  if(/^(Shift|Control|Meta|Alt)(Left|Right)$/.test(code))
    return action?.type==='modifier'&&code.startsWith('Shift')?'Shift':null;
  return [e.metaKey&&'Meta',e.ctrlKey&&'Ctrl',e.altKey&&'Alt',e.shiftKey&&'Shift',code].filter(Boolean).join('+');
}

// Navigation and the scene tools never process the same press during flight.
// Keep playback, timeline, browser and desktop shortcuts out of the editable set.
const reserved=new Set(['KeyI','KeyO','KeyK','KeyM','Shift+Slash','Shift+Space',
  'Ctrl+KeyS','Ctrl+KeyY','Ctrl+KeyZ','Ctrl+Shift+KeyZ','Ctrl+KeyO']);
const single=/^(Key[A-Z]|Digit\d|Numpad\d|Arrow(Left|Right|Up|Down)|Minus|Equal|Comma|Period|Bracket(Left|Right)|Backquote|Backslash|Slash|Quote|Semicolon|Space)$/;
function invalid(action,key){
  if(!key)return '';
  if(action.type==='mouse'){
    if(!/^(Ctrl\+)?(Alt\+)?(Shift\+)?Mouse[012]$/.test(key))return '请使用鼠标左、中或右键，可加修饰键';
    if(key==='Mouse0'&&action.id!=='look')return '左键已用于选择和拖动物体，请加修饰键';
    if((action.id==='look'||action.id==='holdFly')&&/Ctrl|Alt/.test(key))
      return '转向时需要同时按移动键，请用鼠标键或 Shift 组合';
    return '';
  }
  if(action.type==='modifier'&&key==='Shift')return '';
  const code=key.split('+').at(-1);
  if(!single.test(code))return '请使用字母、数字、方向键或常用符号';
  if(action.type!=='key'&&key!==code)return '请使用单键';
  if(action.type==='key'&&key!==code&&key!=='Shift+'+code)
    return '请使用单键或 Shift 组合，避免浏览器快捷键';
  if(action.group!==flight&&((reserved.has(key)||code.startsWith('Arrow')||code==='Space')&&
    !(action.id==='panKey'&&key==='Space')))return '已用于工作台或时间轴操作';
  return '';
}
export function validateBindings(bindings){
  const errors={},seen=new Map();
  for(const a of actions){
    const key=bindings[a.id],error=invalid(a,key);
    if(error){errors[a.id]=error;continue;}
    if(!key)continue;
    const scopes=a.id==='fly'?['edit','fly']:[a.group===flight?'fly':'edit'];
    for(const scope of scopes){
      const id=scope+':'+(scope==='fly'?key.replace(/^Shift\+/,''):key),prev=seen.get(id);
      if(prev){
        errors[a.id]='与「'+prev.label+'」冲突';
        errors[prev.id]='与「'+a.label+'」冲突';
      }else seen.set(id,a);
    }
  }
  return errors;
}
export function editAction(bindings,e){
  const key=captureKey(e);
  return key&&actions.find(a=>a.type==='key'&&bindings[a.id]===key)?.id;
}
export function flightHint(b){
  const show=id=>formatKey(b[id]);
  return (b.look?show('look')+'拖动转向　':'')+['forward','left','back','right'].map(k=>show('fly.'+k)).join(' ')+
    ' 移动　'+show('fly.down')+' 降 / '+show('fly.up')+' 升　'+(b['fly.boost']?show('fly.boost')+' 加速　':'')+'Esc 退出';
}
