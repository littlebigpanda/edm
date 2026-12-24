<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch,nextTick} from 'vue';
import * as pdfjs from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
pdfjs.GlobalWorkerOptions.workerSrc=workerUrl;
const props=defineProps<{id:string,api?:any,url?:string,markers?:any[],marking?:boolean,initialPage?:number}>();
const emit=defineEmits(['point','marker']);
const canvas=ref<HTMLCanvasElement>();const page=ref(1),pages=ref(0),zoom=ref(1),rotation=ref(0),error=ref('');
type Match={page:number;text:string;ocr?:boolean;highlight?:string[]};
const query=ref(''),searching=ref(false),matches=ref<Match[]>([]),searchMessage=ref(''),pageInput=ref(1);
const thumbnails=ref<{page:number,url:string}[]>([]),showThumbnails=ref(false),thumbnailBusy=ref(false);
let searchGeneration=0,thumbnailGeneration=0;
function markerPosition(marker:any){const x=marker.x,y=marker.y;return rotation.value===90?{left:(1-y)*100+'%',top:x*100+'%'}:rotation.value===180?{left:(1-x)*100+'%',top:(1-y)*100+'%'}:rotation.value===270?{left:y*100+'%',top:(1-x)*100+'%'}:{left:x*100+'%',top:y*100+'%'}}
function point(event:MouseEvent){if(!pages.value||!props.marking||rotation.value!==0||!canvas.value)return;const bounds=canvas.value.getBoundingClientRect();emit('point',{page:page.value,x:Math.max(0,Math.min(1,(event.clientX-bounds.left)/bounds.width)),y:Math.max(0,Math.min(1,(event.clientY-bounds.top)/bounds.height))})}
function jump(){page.value=Math.min(pages.value,Math.max(1,Math.trunc(Number(pageInput.value)||1)))}
const textOpen=ref(false),textData=ref<any>(null),textLoading=ref(false),textError=ref('');
const textSources:Record<string,string>={ocr:'扫描识别',native:'PDF 原生文字',waiting:'等待识别',failed:'识别未完成',blank:'本页未识别到文字',none:'未提取到文字'};
let textGeneration=0;
function goToPage(value:number){
 if(!Number.isInteger(value)||value<1||value>pages.value)return;
 page.value=value;pageInput.value=value;
 void nextTick(()=>canvas.value?.parentElement?.parentElement?.scrollIntoView?.({block:'nearest'}))
}
defineExpose({goToPage});
async function readText(chunk=1){
 if(!props.api||props.url||!textOpen.value||disposed)return;
 const current=++textGeneration,n=page.value,id=props.id;
 if(n>300){textData.value=null;textError.value='当前页超出后台文字提取范围，可用图内原生文字查找。';textLoading.value=false;return}
 textData.value=null;textLoading.value=true;textError.value='';
 try{
  const data=await props.api('files/'+id+'/page-text?page='+n+'&chunk='+chunk);
  if(disposed||current!==textGeneration||!textOpen.value||n!==page.value)return;
  if(data.attachment_id!==id||data.page!==n||data.chunk!==chunk)throw Error('已切换图纸或页码，请重新读取。');
  textData.value=data;
 }catch(e:any){
  if(!disposed&&current===textGeneration){
   textData.value=null;textError.value=e.message||'无法读取本页文字。';
   if([401,403,404].includes(e.status))withdrawPreview()
  }
 }finally{if(current===textGeneration)textLoading.value=false}
}
function toggleText(){
 textOpen.value=!textOpen.value;
 ++textGeneration;textData.value=null;textError.value='';textLoading.value=false;
 if(textOpen.value)void readText()
}
watch(query,()=>{++searchGeneration;searching.value=false;matches.value=[];searchMessage.value=''}, {flush:'sync'});
async function search(){
 const original=query.value.trim(),term=original.toLocaleLowerCase(),current=document,g=++searchGeneration;
 matches.value=[];searchMessage.value='';
 if(!term||!current)return;
 searching.value=true;
 try{
  let partial=false,scanDisabled=false,indexComplete=false;
  const results=new Map<number,Match>();
  // Use the protected page index for scanned text. Paired/controlled URLs
  // continue to search only the PDF supplied for that context.
  if(props.api&&!props.url&&term.length>=2&&term.length<=100){
   const id=props.id;
   const data=await props.api('files/'+id+'/page-text?'+new URLSearchParams({page:String(page.value>300?1:page.value),q:original}));
   if(disposed||g!==searchGeneration)return;
   if(data.attachment_id!==id||!Array.isArray(data.matches))throw Error('文件或正文已变化，请重新查询。');
   partial=data.incomplete;
   scanDisabled=!data.ocr_enabled;
   indexComplete=data.status==='READY'&&data.page_count===current.numPages&&!partial;
   for(const hit of data.matches){
    if(Number.isInteger(hit.page)&&hit.page>=1&&hit.page<=current.numPages&&Array.isArray(hit.highlight)&&hit.highlight.length===3)
     results.set(hit.page,{page:hit.page,text:hit.highlight.join(''),highlight:hit.highlight,ocr:!!hit.ocr})
   }
  }
  // Native extraction still covers unindexed files and single-character queries.
  for(let n=1;!indexComplete&&n<=Math.min(current.numPages,500)&&results.size<100;n++){
   if(results.has(n))continue;
   const p=await current.getPage(n);
   if(disposed||g!==searchGeneration)return;
   const content=await p.getTextContent();
   if(disposed||g!==searchGeneration)return;
   const text=content.items.map((v:any)=>v.str||'').join(' '),at=text.toLocaleLowerCase().indexOf(term);
   if(at>=0){
     const highlight=[text.slice(Math.max(0,at-40),at),text.slice(at,at+term.length),text.slice(at+term.length,at+term.length+80)];
     results.set(n,{page:n,text:highlight.join(''),highlight})
    }
  }
  if(g!==searchGeneration||disposed)return;
  matches.value=[...results.values()].sort((a,b)=>a.page-b.page).slice(0,100);
  let label=matches.value.length?'找到 '+matches.value.length+' 个匹配页面':'未找到匹配文字。';
  if(results.size>=100)label+=' 仅显示前 100 个匹配页。';
  if(current.numPages>500)label+=' 本地搜索仅检查前 500 页。';
  if(partial)label+=' 部分页面未完成识别，结果可能不完整。';
  if(scanDisabled)label+=' 扫描识别未开启。';
  if(props.api&&!props.url&&(term.length<2||term.length>100))label+=' 扫描文字查找需要 2—100 个字符。';
  searchMessage.value=label;
 }catch(e:any){
  if(g===searchGeneration&&!disposed){
   matches.value=[];searchMessage.value='未能完成查询。'+(e.message||'请重新打开图纸。');
   if([401,403,404].includes(e.status))withdrawPreview()
  }
 }finally{if(g===searchGeneration)searching.value=false}
}
async function thumbnailPages(){
 showThumbnails.value=!showThumbnails.value;if(!showThumbnails.value||thumbnails.value.length||!document)return;
 const current=document,g=++thumbnailGeneration;thumbnailBusy.value=true;
 try{for(let n=1;n<=Math.min(current.numPages,100);n++){const p=await current.getPage(n);if(disposed||g!==thumbnailGeneration)return;const viewport=p.getViewport({scale:120/p.getViewport({scale:1}).width});const target=globalThis.document.createElement('canvas');target.width=viewport.width;target.height=viewport.height;await p.render({canvasContext:target.getContext('2d'),viewport}).promise;if(disposed||g!==thumbnailGeneration)return;thumbnails.value.push({page:n,url:target.toDataURL('image/png')});target.width=0;target.height=0}}
 catch{if(g===thumbnailGeneration)searchMessage.value='缩略页加载失败，请使用页码跳转'}finally{if(g===thumbnailGeneration)thumbnailBusy.value=false}
}
let document:any=null,task:any=null,render:any=null,generation=0,loadGeneration=0,disposed=false,observer:ResizeObserver;
async function destroyTask(value:any){try{await value?.destroy()}catch{}}
function clearCanvas(){
  if(canvas.value){canvas.value.width=0;canvas.value.height=0;canvas.value.style.width='';canvas.value.style.height=''}
}
async function draw(){
  if(disposed||!document||!canvas.value)return;
  const g=++generation,current=document,target=canvas.value,previous=render;
  error.value='';
  if(previous){previous.cancel();try{await previous.promise}catch{}}
  try{
    if(disposed||g!==generation)return;
    const p=await current.getPage(page.value);if(disposed||g!==generation)return;
    const parent=target.parentElement?.parentElement||target.parentElement!;
    if(parent.clientWidth<=24)return;
    const natural=p.getViewport({scale:1,rotation:rotation.value});
    const viewport=p.getViewport({scale:Math.min((parent.clientWidth-24)/natural.width,1.4)*zoom.value,rotation:rotation.value});
    const ratio=Math.min(devicePixelRatio,Math.sqrt(16000000/(viewport.width*viewport.height)));
    target.width=viewport.width*ratio;target.height=viewport.height*ratio;
    target.style.width=viewport.width+'px';target.style.height=viewport.height+'px';
    const drawing=p.render({canvasContext:target.getContext('2d'),viewport,transform:[ratio,0,0,ratio,0,0]});
    render=drawing;await drawing.promise;
  }catch(e:any){if(!disposed&&g===generation&&e.name!=='RenderingCancelledException'){clearCanvas();error.value='PDF 页面显示失败：'+e.message}}
}
function resetPreview(){
  const previous=task;
  ++textGeneration;textData.value=null;textOpen.value=false;textLoading.value=false;textError.value='';
  generation++;render?.cancel();render=null;task=null;document=null;clearCanvas();
  searchGeneration++;thumbnailGeneration++;matches.value=[];thumbnails.value=[];searchMessage.value='';query.value='';searching.value=false;thumbnailBusy.value=false;showThumbnails.value=false;
  error.value='';page.value=1;pages.value=0;zoom.value=1;rotation.value=0;
  pageInput.value=1;
   return destroyTask(previous);
 }
 function withdrawPreview(){
   ++loadGeneration;void resetPreview();
   error.value='当前文件已无法访问，已清除预览和文字结果。请确认权限后重新打开。';
 }
 async function load(){
   if(disposed)return;
   const current=++loadGeneration,id=props.id;
   await resetPreview();
  if(disposed||current!==loadGeneration)return;
  try{
    const loading=pdfjs.getDocument({url:props.url||`/api/files/${id}/preview`,withCredentials:true,cMapUrl:'/assets/cmaps/',cMapPacked:true,standardFontDataUrl:'/assets/standard_fonts/',wasmUrl:'/assets/wasm/'});
    task=loading;const loaded=await loading.promise;
    if(disposed||current!==loadGeneration){await destroyTask(loading);return}
    document=loaded;pages.value=loaded.numPages;
    page.value=Number.isInteger(props.initialPage)&&props.initialPage!>=1&&props.initialPage!<=loaded.numPages?props.initialPage!:1;
    pageInput.value=page.value;await nextTick();await draw();
  }catch(e:any){if(!disposed&&current===loadGeneration)error.value='PDF 加载失败：'+e.message}
}
watch(()=>[props.id,props.url,props.initialPage],load);watch([page,zoom,rotation],draw);
watch(page,()=>{pageInput.value=page.value;if(textOpen.value)void readText()}, {flush:'sync'});watch(()=>props.marking,value=>{if(value)rotation.value=0});
onMounted(()=>{
  let width=0;
  // Observe the scroll viewport. The inner annotation wrapper follows the canvas itself.
  const viewport=canvas.value?.parentElement?.parentElement||canvas.value?.parentElement;
  observer=new ResizeObserver(()=>{const next=viewport?.clientWidth||0;if(next>24&&next!==width){width=next;draw()}});
  if(viewport)observer.observe(viewport);
  load();
});
onBeforeUnmount(()=>{disposed=true;++loadGeneration;observer?.disconnect();void resetPreview()});
</script>
<template><div class="pdf-view">
 <div class="viewer-tools"><button @click="page=Math.max(1,page-1)" :disabled="!pages||page<=1">上一页</button><span data-testid="pdf-page">{{pages?`${page} / ${pages} 页`:error?'PDF 预览不可用':'正在加载 PDF'}}</span><button @click="page=Math.min(pages,page+1)" :disabled="!pages||page>=pages">下一页</button><span class="spacer"></span><button :disabled="!pages" @click="zoom=Math.max(.5,zoom-.2)">−</button><span>{{Math.round(zoom*100)}}%</span><button :disabled="!pages" @click="zoom=Math.min(3,zoom+.2)">＋</button><button :disabled="!pages||marking" @click="rotation=(rotation+90)%360">旋转</button></div>
 <div class="viewer-tools"><form class="inline-form" @submit.prevent="jump"><label>跳转页<input v-model.number="pageInput" type="number" min="1" :max="pages" :disabled="!pages"></label><button :disabled="!pages">跳转</button></form><button :disabled="!pages" @click="thumbnailPages">{{showThumbnails?'收起缩略页':'缩略页'}}</button><form class="inline-form" @submit.prevent="search"><input v-model="query" maxlength="200" aria-label="搜索 PDF 文字" placeholder="搜索 PDF 文字"><button :disabled="!pages||searching">{{searching?'搜索中…':'查找文字'}}</button></form><button v-if="api&&!url" :disabled="!pages" :aria-expanded="textOpen" @click="toggleText">{{textOpen?'收起本页文字':'本页文字'}}</button></div>
 <section v-if="textOpen" class="page-words" aria-label="本页文字">
  <header><strong>第 {{page}} 页 · {{textLoading?'正在读取':textSources[textData?.source]||'本页文字'}}</strong>
   <button @click="readText()" :disabled="textLoading">重新读取</button></header>
  <p v-if="textError" class="error" role="alert">{{textError}}</p>
  <template v-else-if="textData">
   <p v-if="textData.source==='ocr'" class="page-hint">文字由本地识别生成，尺寸和公差请核对原图。<span v-if="textData.reduced">本页经降采样重试。</span></p>
   <p v-if="textData.note" class="page-hint">{{textData.note}}</p>
   <p v-if="textData.text" class="page-copy" tabindex="0">{{textData.text}}</p>
   <p v-else-if="!textData.note">{{textData.status==='ENCRYPTED'?'文件已加密。':textData.status==='LIMIT'?'超过本地文字处理限额。':textData.status==='PROCESSING'||textData.status==='PENDING'?'正在后台建立文字索引，请稍后重新读取。':textData.ocr_enabled?'本页没有可用的文字。':'没有可读取的文本层。本地扫描识别未启用。'}}</p>
   <div v-if="textData.chunks>1" class="word-pager">
    <button :disabled="textData.chunk===1" @click="readText(textData.chunk-1)">上一段</button>
    <span>{{textData.chunk}} / {{textData.chunks}}</span>
    <button :disabled="textData.chunk>=textData.chunks" @click="readText(textData.chunk+1)">下一段</button>
   </div>
  </template>
 </section>
 <p v-if="searchMessage" class="muted" role="status">{{searchMessage}}</p><div v-if="matches.length" class="pdf-search-results" aria-label="匹配页">
  <button v-for="match in matches" :key="match.page" @click="goToPage(match.page)" :aria-current="match.page===page?'page':undefined">
   <strong>第 {{match.page}} 页 <span v-if="match.ocr">· 扫描识别</span></strong>
   <span v-if="match.highlight">{{match.highlight[0]}}<mark>{{match.highlight[1]}}</mark>{{match.highlight[2]}}</span>
   <span v-else>{{match.text}}</span>
  </button>
 </div>
 <div v-if="showThumbnails" class="pdf-thumbnails"><p v-if="thumbnailBusy">正在加载缩略页…</p><button v-for="thumbnail in thumbnails" @click="page=thumbnail.page"><img :src="thumbnail.url" :alt="'第 '+thumbnail.page+' 页缩略图'"><span>{{thumbnail.page}}</span></button><p v-if="pages>100">仅显示前 100 页缩略图，其他页面可按页码跳转。</p></div>
 <p v-if="error" role="alert" class="error">{{error}} <button @click="load">重新加载 PDF</button></p><div class="pdf-paper"><div class="pdf-canvas-wrap"><canvas ref="canvas" aria-label="PDF 页面" :class="{'marking-canvas':marking}" @click="point"></canvas><template v-for="marker in (pages?markers||[]:[]).filter((m:any)=>m.page===page)"><button class="drawing-pin" :class="{resolved:marker.state==='RESOLVED'}" :style="markerPosition(marker)" :aria-label="'批注：'+marker.text" @click="emit('marker',marker.id)">{{marker.number}}</button></template></div></div>
</div></template>

<style scoped>
.page-words{border-block:1px solid #d5e3e6;padding:10px 14px;background:#f3faf8;overflow-wrap:anywhere;color:#204251;font-size:13px}
.page-words header,.word-pager{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px}
.page-words p{margin:6px 0 2px;line-height:1.65}
.page-copy{white-space:pre-wrap;max-height:200px;overflow:auto;user-select:text;padding:10px 12px;background:white;border-radius:5px}
.page-hint{color:#586f76;font-size:12px}
.word-pager{margin-top:6px}
.pdf-view .pdf-search-results{margin:8px 12px;gap:6px;max-height:158px}
.pdf-view .pdf-search-results button{display:flex;align-items:baseline;justify-content:start;flex-wrap:wrap;white-space:normal;overflow-wrap:anywhere;text-align:left;max-width:100%;min-width:0;gap:4px 10px;padding:7px 10px;font-size:13px;line-height:1.55}
.pdf-search-results button[aria-current=page]{border-color:#6fafa8;background:#f2f9f8}
.pdf-search-results button strong{white-space:nowrap;color:#096861}
.pdf-search-results button>span{flex:1 1 195px;min-width:0}
.pdf-search-results mark{background:#ffe3a2;color:#4a3718;font-weight:700}
.pdf-search-results button:hover{color:#14565e}
.pdf-view>p.muted{margin:10px 14px}
@media(max-width:600px){.pdf-view .pdf-search-results{max-height:148px}}
</style>
