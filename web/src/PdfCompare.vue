<script setup lang="ts">
import {ref,computed,watch,onMounted,onBeforeUnmount,nextTick} from 'vue';
import * as pdfjs from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import {comparePixels,equalGeometry,MAX_DIFF_PIXELS} from './pdf_difference.ts';
pdfjs.GlobalWorkerOptions.workerSrc=workerUrl;
const props=defineProps<{files:{id:string;label:string}[];initial:string;initialLeft?:string}>();
const emit=defineEmits(['close']);
const left=ref(props.initialLeft||props.files.find(f=>f.id!==props.initial)?.id||props.initial),right=ref(props.initial);
const mode=ref('side'),page=ref(1),pageInput=ref(1),zoom=ref(1),opacity=ref(.5),threshold=ref(24);
const error=ref(''),loading=ref(false),rendering=ref(false),counts=ref([0,0]),sameSize=ref(false);
const leftCanvas=ref<HTMLCanvasElement>(),rightCanvas=ref<HTMLCanvasElement>(),differenceCanvas=ref<HTMLCanvasElement>();
const viewport=ref<HTMLElement>(),pixelInfo=ref<ReturnType<typeof comparePixels>|null>(null);
const currentRegion=ref(0),regionBox=ref<HTMLElement>(),region= computed(()=>pixelInfo.value?.regions[currentRegion.value]);
const maxPage=computed(()=>Math.max(...counts.value));
const cues=computed(()=>region.value?{
 left:(region.value.x*100)+'%',top:(region.value.y*100)+'%',width:(region.value.w*100)+'%',height:(region.value.h*100)+'%'
}:{});
const report=ref<{page:number;reason:string}[]>([]),scanned=ref(0),scanning=ref(false),scanError=ref('');
let generation=0,drawingGeneration=0,scanGeneration=0,disposed=false;
let tasks:any[]=[],documents:any[]=[],renders:any[]=[],scanRenders:any[]=[];
let observer:ResizeObserver|undefined;
const batchSize=30;

function stopScan(reset=false){
 scanGeneration++;scanning.value=false;
 scanRenders.forEach(r=>r.cancel());scanRenders=[];
 if(reset){report.value=[];scanned.value=0;scanError.value=''}
}
async function release(){
 stopScan(true);renders.forEach(r=>r.cancel());renders=[];
 const old=tasks;tasks=[];documents=[];
 await Promise.allSettled(old.map(t=>t.destroy()))
}
function clear(){
 pixelInfo.value=null;currentRegion.value=0;
 for(const canvas of [leftCanvas.value,rightCanvas.value,differenceCanvas.value]){
  if(canvas){canvas.width=0;canvas.height=0;canvas.style.width='';canvas.style.height=''}
 }
}
function jump(){
 page.value=Math.max(1,Math.min(maxPage.value,Math.trunc(pageInput.value)||1));pageInput.value=page.value
}
function swap(){const id=left.value;left.value=right.value;right.value=id}
async function locate(step:number){
 const n=pixelInfo.value?.regions.length||0;
 if(!n)return;
 currentRegion.value=(currentRegion.value+step+n)%n;
 await nextTick();
 regionBox.value?.scrollIntoView?.({block:'center',inline:'center'})
}
function showChanged(n:number){page.value=n;pageInput.value=n}
function drawChanges(){
 const a=leftCanvas.value!,b=rightCanvas.value!,c=differenceCanvas.value!;
 const w=a.width,h=a.height;
 if(w!==b.width||h!==b.height||!w||!h)throw Error('两页渲染尺寸不一致，请使用并排查看');
 c.width=w;c.height=h;c.style.width=a.style.width;c.style.height=a.style.height;
 const ctx=c.getContext('2d')!,output=ctx.createImageData(w,h);
 const p=a.getContext('2d')!.getImageData(0,0,w,h),q=b.getContext('2d')!.getImageData(0,0,w,h);
 pixelInfo.value=comparePixels(p.data,q.data,w,h,threshold.value,output.data);
 ctx.putImageData(output,0,0)
}
async function draw(){
 if(disposed||documents.length!==2||!Number.isInteger(page.value)||page.value<1||page.value>maxPage.value)return;
 error.value='';rendering.value=true;
 const token=++drawingGeneration,current=documents,previous=renders,n=page.value;
 previous.forEach(r=>r.cancel());renders=[];
 await Promise.allSettled(previous.map(r=>r.promise));await nextTick();
 if(disposed||token!==drawingGeneration)return;
 clear();
 try{
  const pages=await Promise.all(current.map(d=>n<=d.numPages?d.getPage(n):null));
  if(disposed||token!==drawingGeneration)return;
  const natural=pages.map(p=>p?.getViewport({scale:1}));
  sameSize.value=equalGeometry(natural[0],natural[1]);
  if(mode.value!=='side'&&!sameSize.value){mode.value='side';return}
  const area=viewport.value?.clientWidth||leftCanvas.value?.parentElement?.clientWidth||600;
  const split=mode.value==='side'&&area>=640;
  const width=Math.min(1550,Math.max(190,split?(area-36)/2:area-24));
  const commonScale=width/Math.max(...natural.filter(Boolean).map(v=>v.width))*zoom.value;
  for(let i=0;i<2;i++){
   const canvas=[leftCanvas.value,rightCanvas.value][i];if(!canvas||!pages[i])continue;
   const view=pages[i].getViewport({scale:commonScale});
   const ratio=Math.min(Math.max(1,devicePixelRatio),Math.sqrt(MAX_DIFF_PIXELS/(view.width*view.height)),
                        8192/Math.max(view.width,view.height));
   if(!Number.isFinite(ratio)||ratio<=0||Math.min(view.width,view.height)*ratio<1)throw Error('页面尺寸超出对照范围');
   canvas.width=Math.floor(view.width*ratio);canvas.height=Math.floor(view.height*ratio);
   canvas.style.width=view.width+'px';canvas.style.height=view.height+'px';
   const render=pages[i].render({canvasContext:canvas.getContext('2d',{willReadFrequently:true}),viewport:view,
    background:'#fff',transform:[ratio,0,0,ratio,0,0]});
   renders.push(render);await render.promise;
   if(disposed||token!==drawingGeneration)return
  }
  if(mode.value==='diff')drawChanges()
 }catch(e:any){
  if(!disposed&&token===drawingGeneration&&e.name!=='RenderingCancelledException'){
   clear();error.value='比对显示失败，请重试或改用并排查看。'+e.message
  }
 }finally{if(token===drawingGeneration)rendering.value=false}
}
async function load(){
 const token=++generation;
 drawingGeneration++;loading.value=true;rendering.value=false;error.value='';counts.value=[0,0];sameSize.value=false;
 clear();await release();
 if(disposed||token!==generation)return;
 try{
  if(left.value===right.value)throw Error('请选择两份不同的 PDF。');
  const local=[left.value,right.value].map(id=>pdfjs.getDocument({
   url:'/api/files/'+encodeURIComponent(id)+'/preview',withCredentials:true,cMapUrl:'/assets/cmaps/',
   cMapPacked:true,standardFontDataUrl:'/assets/standard_fonts/',wasmUrl:'/assets/wasm/'
  }));
  tasks=local;
  const loaded=await Promise.all(local.map(t=>t.promise));
  if(disposed||token!==generation){await Promise.allSettled(local.map(t=>t.destroy()));return}
  documents=loaded;counts.value=loaded.map(d=>d.numPages);page.value=pageInput.value=1;
  await draw()
 }catch(e:any){
  if(!disposed&&token===generation){clear();error.value='无法载入所选版本，请确认权限和文件状态。'+e.message;await release()}
 }finally{if(token===generation)loading.value=false}
}
async function scan(){
 if(scanning.value||loading.value||documents.length!==2||scanned.value>=maxPage.value)return;
 const token=++scanGeneration,active=()=>!disposed&&scanGeneration===token;
 const source=documents,limit=Math.min(maxPage.value,scanned.value+batchSize);
 const canvases=[document.createElement('canvas'),document.createElement('canvas')];
 scanning.value=true;scanError.value='';
 try{
  for(let n=scanned.value+1;n<=limit;n++){
   if(!active())return;
   let reason='';
   if(n>source[0].numPages)reason='仅右侧有此页';
   else if(n>source[1].numPages)reason='仅左侧有此页';
   else{
    const pages=await Promise.all(source.map(d=>d.getPage(n)));
    if(!active())return;
    const sizes=pages.map(p=>p.getViewport({scale:1}));
    if(!equalGeometry(sizes[0],sizes[1]))reason='页面尺寸不一致';
    else{
     const scale=1200/Math.max(sizes[0].width,sizes[0].height);
     const w=Math.floor(sizes[0].width*scale),h=Math.floor(sizes[0].height*scale);
     if(!w||!h||w*h>MAX_DIFF_PIXELS)throw Error('页面比例异常');
     scanRenders=[];
     for(let i=0;i<2;i++){
      const c=canvases[i];c.width=w;c.height=h;
      const view=pages[i].getViewport({scale});
      const r=pages[i].render({canvasContext:c.getContext('2d',{willReadFrequently:true}),viewport:view,background:'#fff'});
      scanRenders.push(r);await r.promise;
      if(!active())return
     }
     const [l,r]=canvases.map(c=>c.getContext('2d')!.getImageData(0,0,w,h).data);
     if(comparePixels(l,r,w,h,threshold.value).changed)reason='图面变化'
    }
    if(n!==page.value)pages.forEach(p=>p.cleanup?.())
   }
   if(!active())return;
   if(reason)report.value.push({page:n,reason});
   scanned.value=n;
   await new Promise<void>(resolve=>setTimeout(resolve,0))
  }
 }catch{
  if(active())scanError.value='第 '+(scanned.value+1)+' 页预检失败，后续页面尚未核对。请继续预检或逐页查看。'
 }finally{
  canvases.forEach(c=>{c.width=0;c.height=0});
  if(active()){scanning.value=false;scanRenders=[]}
 }
}
watch([left,right],load);
watch([page,zoom,mode],draw);
watch(page,()=>{pageInput.value=page.value});
watch(threshold,()=>{stopScan(true);if(mode.value==='diff')void draw()});
onMounted(()=>{
 if(viewport.value&&typeof ResizeObserver!=='undefined'){
  // Drawing a tall sheet toggles internal scrollbars. Observe the outer panel, not the sheet.
  const container=viewport.value.parentElement!;
  let width=container.clientWidth;
  observer=new ResizeObserver(()=>{
   const now=container.clientWidth;
   if(now>0&&now!==width){width=now;void draw()}
  });observer.observe(container)
 }
 void load()
});
onBeforeUnmount(()=>{disposed=true;observer?.disconnect();generation++;drawingGeneration++;clear();void release()});
</script>
<template>
 <section class="pdf-comparison" aria-label="PDF 版本图面对照">
  <div class="compare-title"><h2>PDF 版本图面对照</h2><button @click="emit('close')">关闭对照</button></div>
  <div class="choose-sides">
   <label>左侧版本<select v-model="left"><option v-for="f in files" :key="f.id" :value="f.id">{{f.label}}</option></select></label>
   <button @click="swap" aria-label="交换左右版本" title="交换左右版本">⇄</button>
   <label>右侧版本<select v-model="right"><option v-for="f in files" :key="f.id" :value="f.id">{{f.label}}</option></select></label>
  </div>
  <div class="viewer-tools">
   <button :disabled="loading||page<=1" @click="page--">上一页</button>
   <form class="inline-form" @submit.prevent="jump">
    <label>同步页码<input v-model.number="pageInput" type="number" min="1" :max="maxPage" :disabled="loading||!maxPage" @change="jump"></label>
    <span>/ {{maxPage}}</span>
   </form>
   <button :disabled="loading||page>=maxPage" @click="page++">下一页</button>
   <button aria-label="缩小对照" :disabled="zoom<=.5" @click="zoom=Math.max(.5,zoom-.25)">−</button>
   <span>{{Math.round(zoom*100)}}%</span><button aria-label="放大对照" :disabled="zoom>=3" @click="zoom+=.25">＋</button>
   <select v-model="mode" :disabled="loading" aria-label="对照方式">
    <option value="side">并排对照</option><option value="overlay" :disabled="!sameSize">同尺寸叠加</option>
    <option value="diff" :disabled="!sameSize">差异标记</option>
   </select>
   <label v-if="mode==='overlay'">右版透明度<input v-model.number="opacity" type="range" min="0" max="1" step=".05"></label>
   <label v-if="mode==='diff'||scanned||scanning">灵敏度<select v-model.number="threshold">
    <option :value="5">高</option><option :value="24">标准</option><option :value="60">低</option>
   </select></label>
  </div>
  <div class="inspection">
   <button v-if="scanning" @click="stopScan()">暂停预检</button>
   <button v-else-if="!scanned||scanned<maxPage" :disabled="loading||!maxPage" @click="scan">
    {{scanned?'继续预检':'逐页预检'}}{{maxPage-scanned>batchSize?'（'+batchSize+' 页）':''}}
   </button>
   <button v-else @click="stopScan(true)">清除预检</button>
   <span v-if="scanned||scanning" role="status">已预检 {{scanned}} / {{maxPage}} 页 · {{report.length}} 页需核对</span>
   <span v-else>按页码比较，预检按长边 1200 像素渲染，可能遗漏细节。请对照原件核实。</span>
  </div>
  <p v-if="scanError" role="alert" class="error">{{scanError}}</p>
  <div v-if="report.length" class="change-pages">
   <button v-for="entry in report" :key="entry.page" :aria-pressed="entry.page===page" @click="showChanged(entry.page)">
    第 {{entry.page}} 页 · {{entry.reason}}
   </button>
  </div>
  <p v-if="!sameSize&&maxPage&&!loading&&!rendering&&!error" class="notice">当前页尺寸不同或一侧没有此页，仅提供并排查看。</p>
  <p v-if="error" class="error" role="alert">{{error}}</p>
  <p v-if="loading||rendering" class="render-status" role="status">{{loading?'正在载入固定版本…':'正在绘制两侧页面…'}}</p>
  <div v-if="mode==='diff'&&pixelInfo" class="pixel-key">
   <span class="left-change">左侧较深</span><span class="right-change">右侧较深</span><span class="color-change">颜色变化</span>
   <template v-if="pixelInfo.changed">
    <strong>区域 {{currentRegion+1}} / {{pixelInfo.regions.length}}</strong>
    <button :disabled="pixelInfo.regions.length<2" @click="locate(-1)">上一区域</button>
    <button :disabled="pixelInfo.regions.length<2" @click="locate(1)">下一区域</button>
   </template>
   <span v-else>当前显示比例和灵敏度下未见像素差异。</span>
  </div>
  <div ref="viewport" class="compare-stage" :aria-busy="loading||rendering">
   <div class="compare-sheets" :class="[mode,{pending:loading||rendering||!!error}]">
    <div class="sheet" v-show="mode!=='diff'">
     <span v-if="page>counts[0]">左侧版本没有此页</span>
     <canvas ref="leftCanvas" aria-label="左侧版本页面"></canvas>
    </div>
    <div class="sheet" v-show="mode!=='diff'" :style="mode==='overlay'?{opacity}:{}">
     <span v-if="page>counts[1]">右侧版本没有此页</span>
     <canvas ref="rightCanvas" aria-label="右侧版本页面"></canvas>
    </div>
    <div v-show="mode==='diff'" class="sheet difference">
     <canvas ref="differenceCanvas" aria-label="PDF 像素差异"></canvas>
     <div v-if="region" ref="regionBox" class="region" :style="cues" aria-hidden="true"/>
    </div>
   </div>
  </div>
  <p class="compare-note">叠加与差异标记要求页面尺寸一致。彩色区域用于定位像素变化，不能据此认定尺寸、文字或工艺已经变更。</p>
 </section>
</template>
<style scoped>
.pdf-comparison{padding:14px;margin:0;min-width:0;overflow-wrap:anywhere;container-type:inline-size}
.compare-title,.inspection,.pixel-key,.change-pages{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px}
.compare-title{justify-content:space-between;margin-bottom:12px}
.compare-title h2{font-size:17px;margin:0}
.pdf-comparison button,.pdf-comparison select{font-size:13px;padding:6px 10px}
.choose-sides{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:end;gap:12px;margin-bottom:12px}
.choose-sides label{margin:0;min-width:0;gap:4px}
.choose-sides select{max-width:100%;height:35px}
.choose-sides button{font-size:18px;padding:3px 12px;height:35px}
.inspection,.pixel-key,.compare-note,.render-status,.change-pages{font-size:13px;color:#506975;margin:10px 0}
.change-pages{max-height:130px;overflow:auto}
.change-pages button[aria-pressed=true]{background:#def4f0;border-color:#33887e;color:#09584d}
.pixel-key span:before{display:inline-block;width:10px;height:10px;background:currentColor;content:'';border-radius:2px;margin-right:5px}
.left-change{color:#b62717}.right-change{color:#0058b0}.color-change{color:#8826a6}
.pixel-key strong{color:#243c46}
.compare-stage{overflow:auto;scrollbar-gutter:stable;background:#e1e9ed;padding:12px;max-height:78dvh;min-height:80px;width:100%;container-type:inline-size}
.compare-sheets{display:grid;position:relative;width:max-content;max-width:none;gap:12px;margin-inline:auto}
.compare-sheets.pending{visibility:hidden}
.compare-sheets.side{grid-template-columns:auto auto}
.sheet{position:relative;min-width:0;overflow:visible;color:#475e6d}
.sheet canvas{display:block}
.sheet>span{display:block;min-width:120px;padding:15px}
.overlay .sheet:nth-child(2){position:absolute;left:0;top:0;pointer-events:none}
.region{position:absolute;pointer-events:none;outline:2px dashed #a46305;outline-offset:3px;background:#ffc21c0d}
.compare-note{margin-bottom:0}
@container (max-width:615px){.compare-sheets.side{grid-template-columns:auto}.choose-sides{grid-template-columns:minmax(0,1fr) auto;gap:8px}.choose-sides label:last-child{grid-column:1/-1}}
@media(max-width:560px){.pdf-comparison{padding:9px}.compare-title h2{font-size:15px}.pdf-comparison button{padding:6px 8px}.pixel-key,.inspection,.change-pages{gap:6px 9px;font-size:12px}}
</style>
