import {esc,num} from './ui.js';
import {len} from './geometry.js';
import {axial,types} from './joint-guides.js';

const numeric=(field,v,label)=>`<input type="number" step="any" data-joint="${field}"
  value="${esc(v)}" aria-label="${label}" required>`;
const setting=(label,input)=>`<label class="body-setting"><span>${label}</span>${input}</label>`;
const field=(name,label,v)=>setting(label,numeric(name,v,label));
const flag=(name,label,on)=>`<label class="body-flag"><input type="checkbox" data-joint="${name}" ${on?'checked':''}>${label}</label>`;
const action=(key,label)=>`<button data-joint-action="${key}">${label}</button>`;
const options=(labels,v)=>Object.entries(labels).map(([key,label])=>
  `<option value="${key}" ${key===v?'selected':''}>${label}</option>`).join('');
function vector(name,label,value){
  return `<div class="body-vector"><span>${label}</span><div>${value.map((v,i)=>
    `<label>${'XYZ'[i]}${numeric(name+'.'+i,v,label+' '+'XYZ'[i])}</label>`).join('')}</div></div>`;
}

export function stats(j){
  if(!j)return '当前现场没有这个关节';
  const parts=[j.broken?'已断开':j.active?'已连接':j.enabled===false?'已停用':'等待求解'];
  if(j.type==='hinge'&&Number.isFinite(j.angle))parts.push(num(j.angle)+'°');
  if(j.type==='slider'&&Number.isFinite(j.translation))parts.push(num(j.translation)+' m');
  if(j.force)parts.push(num(len(j.force))+' N');
  if(j.torque)parts.push(num(len(j.torque))+' N·m');
  return parts.join('　');
}

export function fields(desk){
  const {tab,original,liveJoint,unlock}=desk;
  const row=desk.follow?{id:original.id,...liveJoint}:desk.row;
  const hinge=row.type==='hinge',axis=axial(row.type);
  if(desk.removing)return `<p class="warning">将移除关节「${esc(original.id)}」。两端刚体保留。原有脚本引用需要另行核对。</p>
      <div class="body-options">${action('restore','保留关节')}</div>`;
  if(tab==='drive'&&axis){
    const unit=hinge?'°':' m';
    return `<h3>${hinge?'铰链行程':'滑轨行程'}</h3>
      ${flag('limits','限制行程',!!row.limits)}
      ${row.limits?field('limits.0','下限'+unit,row.limits[0])+field('limits.1','上限'+unit,row.limits[1]):''}
      <p class="hint">以连接时的姿态为零位。范围须包含零。${hinge?'铰链最多转动 ±180°。':''}</p>
      <h3>驱动</h3>${flag('motor','启用电机',!!row.motor)}
      ${row.motor?field('motor.speed','速度 '+unit+'/s',row.motor.speed)+
        field('motor.maxForce',hinge?'力矩上限 N·m':'力上限 N',row.motor.maxForce):''}
      <p class="hint">速度可为负。电机速度设为零会制动。关闭电机允许沿轴自由运动。</p>`;
  }
  if(tab==='force'){
    return `<h3>断开阈值</h3>
      ${field('breakForce','反力 N',row.breakForce??0)}
      ${field('breakTorque','反力矩 N·m',row.breakTorque??0)}
      <p class="hint">任一数值超过对应阈值就会断开。填 0 忽略该项。</p>
      <h3>暂停现场 · 第 ${desk.player.ticks} 步</h3>
      <div class="joint-stats">${esc(stats(liveJoint))}</div>
      ${liveJoint?['force','torque','worldAnchor','worldAnchorB'].map((name,i)=>{
        const label=['反力 N','反力矩 N·m','A 锚点 m','B 锚点 m'][i];
        return liveJoint[name]?`<p class="hint">${label}　${liveJoint[name].map(num).join(' , ')}</p>`:'';
      }).join(''):''}
      <p class="hint">反力与反力矩作用在 B 端，按世界轴显示。断开时保留触发样本。新设置在应用到草稿后生效。</p>`;
  }
  const endpoint=(key,label)=>setting(label,`<input type="text" data-joint="${key}" list="jointBodies"
    autocomplete="off" value="${esc(row[key])}" aria-label="${label}">`);
  return `${setting('关节 ID',`<input type="text" data-joint="id" value="${esc(row.id)}" aria-label="关节 ID">`)}
    ${original?'<p class="hint" id="jointRename">修改 ID 后请核对脚本引用。</p>':''}
    ${setting('类型',`<select data-joint="type" aria-label="关节类型">${options(types,row.type)}</select>`)}
    ${endpoint('a','A 端刚体')}${endpoint('b','B 端刚体')}
    <div class="body-options">${action('swap','交换两端')}</div>
    ${flag('unlock','同时解锁动态端旋转',unlock)}
    <p class="hint">选择不同的根刚体，至少一端为动态。不能连接触发区。</p>
    ${vector('anchor','锚点 · 世界坐标 m',row.anchor)}
    <div class="body-options">${action('anchorA','A 原点')}${action('mid','中心连线中点')}${action('anchorB','B 原点')}</div>
    ${axis?vector('axis','世界轴',row.axis||[0,1,0])+`<div class="body-options">${action('x','X')}${action('y','Y')}${action('z','Z')}${action('flip','反向')}</div>`:''}
    <div class="body-flags">${flag('enabled','启用关节',row.enabled!==false)}${flag('collide','两端碰撞',row.collide)}</div>
    ${original?`<div class="body-foot">${action('remove','移除关节')}</div>`:''}`;
}

export function issue(row){
  if(!row.id?.trim())return '请填写关节 ID。';
  if(!row.a||!row.b||row.a===row.b)return '请选择两个不同的刚体。';
  if(row.axis&&len(row.axis)<=1e-6)return '请设置长度大于 0.000001 的世界轴。';
  if(row.limits){
    const [lo,hi]=row.limits;
    if(!(lo<=0&&hi>=0&&lo<hi))return '行程下限应小于上限，范围须包含零。';
    if(row.type==='hinge'&&(lo< -180||hi>180))return '铰链行程应在 ±180° 以内。';
  }
  if(row.motor&&!(row.motor.maxForce>0))return '电机最大力或力矩应大于零。';
  if(row.breakForce<0||row.breakTorque<0)return '断开阈值不能为负。';
  return '';
}
