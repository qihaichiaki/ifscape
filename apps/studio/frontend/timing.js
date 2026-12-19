// Bounded local samples, available to the active user via the Performance
// panel and to an explicitly connected CLI through state --full.
const series=new Map();
const names={ready:'工作区就绪',select:'选择到属性更新',edit:'修改到预览提交',compose:'布景到预览提交',seek:'区间定位',
  'single.step':'单画面步进','double.step':'双画面步进',
  'single.loop':'单画面循环回起点','double.loop':'双画面循环回起点',
  attach:'提案载入与对照核验',release:'关闭玩家'};
export function clearTiming(){series.clear();}
export function sample(key,start,detail={}){
  const end=performance.now(),ms=end-start;
  const item=series.get(key)||{count:0,values:[]};
  item.count++;
  item.values.push(ms);
  if(item.values.length>120)item.values.shift();
  item.last=detail;
  series.set(key,item);
  const name='ifscape.'+key;
  performance.clearMeasures(name);
  performance.measure(name,{start,end,detail});
}
const round=ms=>Math.round(ms*100)/100;
export function timings(){
  const result={};
  for(const [key,row] of series){
    const sorted=row.values.slice().sort((a,b)=>a-b),n=sorted.length;
    result[key]={name:names[key],count:row.count,samples:n,
      medianMs:round((sorted[(n-1)>>1]+sorted[n>>1])/2),slowMs:round(sorted[n-1]),
      lastMs:round(row.values.at(-1)),last:row.last};
  }
  return result;
}
