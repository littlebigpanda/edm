<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount,onMounted} from 'vue';
const props=defineProps<{comparison:any;documentId:string;api:any}>();
const versions=[props.comparison.before,props.comparison.after];
const files=ref(versions.map(v=>v.cad[0].id)),pages=ref([1,1]);
const result=ref<any>(),error=ref(''),pending=ref(false),selected=ref(-1),filter=ref('all'),page=ref(1);
const labels:Record<string,string>={all:'全部变化',added:'新增',removed:'移除',changed:'修改'};
const names:Record<string,string>={LINE:'线段',ARC:'圆弧',CIRCLE:'圆',LWPOLYLINE:'多段线',POLYLINE:'多段线',ATTRIB:'块属性',TEXT:'文字',MTEXT:'多行文字',ELLIPSE:'椭圆',SPLINE:'样条'};
let seq=0,alive=true;
function clear(){seq++;pending.value=false;result.value=null;error.value='';select('all')}
function select(s:string){filter.value=s;page.value=1;selected.value=-1}
function hide(){if(document.hidden)clear()}
watch([files,pages],clear,{deep:true,flush:'sync'});
onMounted(()=>document.addEventListener('visibilitychange',hide));
onBeforeUnmount(()=>{alive=false;clear();document.removeEventListener('visibilitychange',hide)});
async function compare(){
 if(pending.value)return;
 clear();const n=seq;pending.value=true;
 try{
  const inputs=versions.map((v,i)=>({iteration:v.id,file:files.value[i],page:pages.value[i],sha256:v.cad.find((x:any)=>x.id===files.value[i]).sha256}));
  const next=await props.api('title-blocks/cad/documents/'+props.documentId+'/compare',{before:inputs[0],after:inputs[1]});
  if(!alive||n!==seq)return;
  if(!inputs.every((v,i)=>Object.entries(v).every(([k,x])=>next.files?.[i]?.[k]===x)))throw Error('对比依据已变化');
  result.value=next
 }catch(e:any){if(alive&&n===seq)error.value=e.message}
 finally{if(alive&&n===seq)pending.value=false}
}
const changes=computed<any[]>(()=>result.value?.changes.map((r:any,i:number)=>({...r,id:i})).filter((r:any)=>filter.value==='all'||r.state===filter.value)||[]);
const shown=computed(()=>changes.value.slice((page.value-1)*15,page.value*15));
const focus=computed(()=>result.value?.changes[selected.value]);
const path=(points:number[][])=>'M'+points.map(p=>p[0]+','+(-p[1])).join('L');
const outline=computed(()=>result.value?.same.map(path).join('')||'');
function bounds(items:any[]){
 let x=Infinity,y=Infinity,r=-Infinity,b=-Infinity;
 for(const pts of items)for(const [u,v] of pts){x=Math.min(x,u);r=Math.max(r,u);y=Math.min(y,-v);b=Math.max(b,-v)}
 if(!Number.isFinite(x))return '0 0 1 1';
 const margin=Math.max(.001,Math.max(r-x,b-y)*(focus.value?0.24:0.04));
 return [x-margin,y-margin,r-x+2*margin,b-y+2*margin].join(' ')
}
const view=computed(()=>{
 const diff=focus.value?[focus.value]:result.value.changes;
 const pts=diff.flatMap((r:any)=>[r.before?.points,r.after?.points].filter(Boolean));
 return bounds(focus.value?pts:[...result.value.same,...pts])
});
const desc=(r:any,delta:string[])=>{
 if(!r)return '无';
 const parts=[r.layer,r.text];
 if(delta.includes('线型或颜色'))parts.push('颜色 '+(r.style[1]??(r.style[0]===256?r.style[4]:r.style[0])),
   '线型 '+(r.style[2]==='BYLAYER'?r.style[5]:r.style[2]),'线宽 '+(r.style[3]===-1?r.style[6]:r.style[3]));
 if(delta.includes('参数')&&r.params.length>1)parts.push(r.params.join(' / '));
 return parts.filter(Boolean).join(' · ')
};
</script>
<template>
 <section class="geometry">
  <h4>CAD 图面智能对比</h4>
  <div class="inputs">
   <div v-for="(v,i) in versions" :key="v.id">
    <label>{{i?'对比':'基准'}} · {{v.label}}<select v-model="files[i]" :disabled="pending" @change="pages[i]=1">
     <option v-for="f in v.cad" :key="f.id" :value="f.id">{{f.name}}</option>
    </select></label>
    <label>空间序号<input type="number" v-model.number="pages[i]" min="1" max="100" :disabled="pending"></label>
   </div>
   <button class="primary" @click="compare" :disabled="pending">{{pending?'正在比较…':'分析图面变化'}}</button>
  </div>
  <small>按原图坐标比较，DXF 请选择 1。文字以边界框标位。整图移动或配对不唯一时会列为移除和新增。仅作核对参考。</small>
  <p class="error" v-if="error" role="alert">{{error}}</p>
  <template v-if="result">
   <p>{{result.spaces.map((v:any)=>v.name).join(' → ')}} · 相同 {{result.same.length}} 项 · {{result.units?'按原文件单位':'文件未指定单位，请核对比例'}}</p>
   <p v-for="(s,i) in result.spaces" :key="i"><span class="warn" v-if="Object.keys(s.skipped).length">{{versions[i].label}} 未比较 {{Object.entries(s.skipped).map(([k,v])=>k+' × '+v).join('、')}}</span></p>
   <div class="tabs">
    <button v-for="(label,key) in labels" :key="key" :class="key" :aria-pressed="filter===key" @click="select(String(key))">{{label}} {{key==='all'?result.changes.length:result.counts[key]}}</button>
    <button :disabled="selected===-1" @click="selected=-1">查看全图</button>
   </div>
   <div class="pair">
    <svg :viewBox="view" aria-label="图面变化叠加图" @dblclick="selected=-1">
     <path :d="outline" class="base"/>
     <g v-for="r in changes" :key="r.id" :opacity="selected<0||r.id===selected?1:0.17">
      <path v-if="r.before" :d="path(r.before.points)" class="old"/>
      <path v-if="r.after" :d="path(r.after.points)" :class="r.state==='added'?'new':'edit'"/>
     </g>
    </svg>
    <div class="lines">
     <p v-if="!shown.length">当前范围未检出对应变化。</p>
     <button v-for="r in shown" :key="r.id" :class="r.state" :aria-pressed="selected===r.id" @click="selected=selected===r.id?-1:r.id">
      <strong>{{labels[r.state]}} · {{names[r.kind]||r.kind}} {{r.delta.join('、')}}</strong>
      <span>{{desc(r.before,r.delta)}} → {{desc(r.after,r.delta)}}</span><small>定位 {{r.anchor.join(', ')}}</small>
     </button>
     <div class="tabs" v-if="changes.length>15"><button :disabled="page===1" @click="page--;selected=-1">上一页</button>{{page}} / {{Math.ceil(changes.length/15)}}<button :disabled="page*15>=changes.length" @click="page++;selected=-1">下一页</button></div>
    </div>
   </div>
   <small>灰色为相同轮廓，红色虚线为原位置，绿色为新增，橙色为修改后。点击明细定位，双击图面还原。</small>
  </template>
 </section>
</template>
<style scoped>
.geometry{margin:14px 0;padding:15px;border-radius:8px;border:1px solid #c9dfe1;background:#f6fafa;overflow-wrap:anywhere}
.geometry h4,.geometry p{margin:4px 0 9px}.geometry small{display:block;color:#486470;line-height:1.6}
.inputs,.inputs>div,.tabs{display:flex;gap:9px;align-items:end;flex-wrap:wrap;margin:7px 0}
.inputs>div{flex:1 1 245px;min-width:0}.inputs label{min-width:0;flex:1;margin:0}.inputs label+label{flex:0 0 85px}
.inputs select,.inputs input{width:100%;margin:4px 0 0}.inputs>button{margin-bottom:7px}
.pair{display:grid;grid-template-columns:minmax(0,1fr) minmax(230px,32%);gap:10px;margin:12px 0}
.pair svg,.lines{height:400px;width:100%;background:white}.lines{overflow:auto}.lines button{display:block;text-align:left;white-space:normal;overflow-wrap:anywhere;width:100%;font-size:13px;line-height:1.65;margin-bottom:5px}
.lines span{display:block;color:#264c5b}.geometry button[aria-pressed=true]{background:#e1f0ef;border-color:#087169}
path{fill:none;vector-effect:non-scaling-stroke;stroke-width:1.9}.base{stroke:#b2c1c7;stroke-width:1}.old{stroke:#bf4238;stroke-dasharray:5 3}.new{stroke:#008263}.edit{stroke:#ce7007}
.geometry .added{color:#007258}.geometry .removed{color:#b12f28}.geometry .changed,.warn{color:#a45708}
@media(max-width:780px){.pair{grid-template-columns:1fr}.pair svg{height:280px}.lines{height:auto;max-height:280px}}
</style>
