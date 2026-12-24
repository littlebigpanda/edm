<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
const props=defineProps<{api:any;job:any;disabled:boolean;ranges?:number[][]}>();
const emit=defineEmits(['change']);
const page=ref<any>(),error=ref(''),active=ref(0),zoom=ref(1),root=ref<SVGSVGElement>();
const panels=computed<any[]>(()=>page.value?.result.panels||[]);
const initial=computed(()=>panels.value.map(p=>p.frame||p.area));
const boxes=computed<number[][]>(()=>props.ranges||initial.value);
const fields=['左边','上边','右边','下边'];
let live=true,drag:any;
function adjust(i:number,box:number[]){
 if(props.disabled||box.some(n=>!Number.isFinite(n)))return;
 const next=boxes.value.map(b=>[...b]);
 const [x,y,r,b]=box.map(n=>Math.max(0,Math.min(10000,Math.round(n))));
 if(r-x<100||b-y<100)return;
 next[i]=[x,y,r,b];emit('change',next)
}
function setEdge(k:number,event:Event){
 const input=event.target as HTMLInputElement,i=active.value;
 const n=input.valueAsNumber;input.value=String(boxes.value[i][k]/100);
 const box=[...boxes.value[i]];box[k]=100*n;adjust(i,box)
}
function start(e:PointerEvent,i:number,corner=-1){
 if(props.disabled||!root.value||drag)return;
 active.value=i;root.value.setPointerCapture(e.pointerId);
 const bounds=root.value.getBoundingClientRect();
 drag={i,corner,x:e.clientX,y:e.clientY,w:bounds.width,h:bounds.height,box:[...boxes.value[i]],id:e.pointerId}
}
function move(e:PointerEvent){
 if(!drag||e.pointerId!==drag.id)return;
 const {i,corner,x,y,w,h,box}=drag;
 const dx=(e.clientX-x)*10000/w,dy=(e.clientY-y)*10000/h;
 const next=[...box];
 if(corner===-1){
  const a=Math.max(-box[0],Math.min(10000-box[2],dx)),b=Math.max(-box[1],Math.min(10000-box[3],dy));
  next[0]+=a;next[2]+=a;next[1]+=b;next[3]+=b
 }else{next[corner%2?2:0]+=dx;next[corner>1?3:1]+=dy}
 adjust(i,next)
}
function stop(){drag=null}
onMounted(async()=>{
 try{
  const job=await props.api('title-blocks/'+props.job.id);
  if(!live)return;
  if(job.generation!==props.job.generation||!job.result.panels?.length)throw Error('请先重新识别整页 DWG，再选择此任务');
  page.value=job
 }catch(e:any){if(live)error.value=e.message}
});
onBeforeUnmount(()=>{live=false;stop()});
</script>
<template>
 <section class="extent">
  <strong>拆图范围</strong>
  <p v-if="error" role="alert">{{error}}</p>
  <template v-else-if="page">
   <div class="tools"><select aria-label="调整图框" v-model="active"><option v-for="(p,i) in panels" :key="i" :value="i">第 {{i+1}} 框 · {{p.values.code}}</option></select>
    <button type="button" @click="zoom=Math.max(1,zoom-1)">−</button>{{zoom*100}}%<button type="button" @click="zoom=Math.min(5,zoom+1)">＋</button>
    <button type="button" @click="emit('change',undefined)">恢复自动范围</button>
   </div>
   <div class="paper">
    <svg ref="root" viewBox="0 0 10000 10000" preserveAspectRatio="none" :style="{width:(100*zoom)+'%',aspectRatio:String(page.result.aspect)}"
     @pointermove="move" @pointerup="stop" @pointercancel="stop" @lostpointercapture="stop">
     <image :href="'/api/title-blocks/'+job.id+'/sheet?generation='+job.generation" width="10000" height="10000" preserveAspectRatio="none" @error="error='图面加载失败，请刷新核对'"/>
     <g v-for="(b,i) in boxes" :key="i" :class="{chosen:i===active}">
      <rect :x="b[0]" :y="b[1]" :width="b[2]-b[0]" :height="b[3]-b[1]" @pointerdown="start($event,i)"/>
      <text :x="b[0]+115" :y="b[1]+350">{{i+1}}</text>
      <template v-if="i===active">
       <circle v-for="k in [0,1,2,3]" :key="k" :cx="b[k%2?2:0]" :cy="b[k>1?3:1]" :r="110/zoom" @pointerdown.stop="start($event,i,k)"/>
      </template>
     </g>
    </svg>
   </div>
   <div class="coords"><label v-for="(f,k) in fields" :key="f">{{f}} %<input type="number" min="0" max="100" step="0.01" :value="boxes[active][k]/100" @change="setEdge(k,$event)"></label></div>
   <small>拖动框内移动，拖动橙点调整边界。坐标以左上角为原点。{{ranges?'范围已修改，须重新预览。':'未识别外框时请从标题栏向外拉至完整图框。'}} 仍需完整包含本栏，实体不可跨框。</small>
  </template><small v-else>正在读取原图…</small>
 </section>
</template>
<style scoped>
.extent{padding:12px;background:#f3f8f9;border:1px solid #d3e3e6;border-radius:8px;margin-bottom:12px;min-width:0}
.paper{max-height:45vh;overflow:auto;background:#fff}.paper svg{display:block;max-width:none;touch-action:none}
rect{stroke:#047970;stroke-width:2;fill:#1988780a;vector-effect:non-scaling-stroke;cursor:move}.chosen rect{stroke:#c65c15;fill:#ef8b1814}
circle{fill:#ca5710;cursor:crosshair}text{font-size:260px;pointer-events:none;fill:#955017;font-weight:bold}
.tools{display:flex;align-items:center;flex-wrap:wrap;gap:7px;margin:9px 0}.tools select{width:auto;max-width:100%}
.coords{display:grid;grid-template-columns:repeat(auto-fit,minmax(95px,1fr));gap:7px;margin:8px 0}
.coords input,.tools button,.tools select{font-size:13px;min-height:34px;padding:6px 8px;margin:0}small{display:block;color:#4e6772;line-height:1.6}
</style>
