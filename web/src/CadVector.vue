<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
const props=defineProps<{api:any;job:any;busy:boolean}>();
const dialog=ref<HTMLDialogElement>(),stage=ref<HTMLElement>(),view=ref<any>(),theme=ref('color'),error=ref('');
const page=ref(1),original=ref(false);
const pending=ref(false),showLayers=ref(false),hidden=ref<string[]>([]),scale=ref(1),x=ref(0),y=ref(0);
const style=computed(()=>({transform:'translate('+x.value+'px,'+y.value+'px) scale('+scale.value+')'}));
let seq=0,drag:any;
function stopDrag(){drag=null}
function fit(){scale.value=1;x.value=y.value=0}
function zoom(ratio:number,ev?:WheelEvent){
 if(!stage.value)return;
 const bounds=stage.value.getBoundingClientRect(),old=scale.value;
 scale.value=Math.max(1,Math.min(32,old*ratio));
 if(scale.value===1){fit();return}
 const dx=ev?ev.clientX-bounds.left-bounds.width/2:0,dy=ev?ev.clientY-bounds.top-bounds.height/2:0;
 x.value=dx+(x.value-dx)*scale.value/old;
 y.value=dy+(y.value-dy)*scale.value/old
}
function start(e:PointerEvent){
 if(!stage.value||scale.value<=1)return;
 stage.value.setPointerCapture(e.pointerId);drag=[e.pointerId,e.clientX-x.value,e.clientY-y.value]
}
function move(e:PointerEvent){if(drag&&drag[0]===e.pointerId){x.value=e.clientX-drag[1];y.value=e.clientY-drag[2]}}
function close(){seq++;pending.value=false;dialog.value?.close();view.value=null;hidden.value=[];showLayers.value=false;error.value='';fit()}
async function render(){
 const n=++seq;pending.value=true;error.value='';
 const generation=props.job.generation;
 try{
  const r=await props.api('title-blocks/'+(props.job.library?'cad/files/':'')+props.job.id+'/vector',
    {generation,theme:theme.value,original_style:original.value,hidden:[...hidden.value],...(props.job.library?{page:page.value}:{batch:props.job.batch_id||null})});
  if(n!==seq)return;
  if(r.generation!==props.job.generation||!r.image?.startsWith('data:image/svg+xml;base64,'))throw Error('图纸已变化，请重新打开');
  view.value=r;fit()
 }catch(e:any){if(n===seq){view.value=null;hidden.value=[];error.value=e.message}}
 finally{if(n===seq)pending.value=false}
}
function open(){if(props.busy||pending.value)return;page.value=1;dialog.value?.showModal();void render()}
function visibility(){if(document.hidden)close()}
onMounted(()=>document.addEventListener('visibilitychange',visibility));
onBeforeUnmount(()=>{close();document.removeEventListener('visibilitychange',visibility)})
</script>
<template>
 <button type="button" :disabled="busy" @click="open">矢量预览</button>
 <dialog ref="dialog" aria-label="CAD 矢量预览" @cancel.prevent="close">
  <div class="viewer">
   <header><div><strong>{{job.filename}}</strong><small>{{view?.name||'二维图面'}} · {{view?.paths||0}} 条绘制路径</small></div>
    <div class="controls">
     <select v-if="job.library&&view?.layouts>1" aria-label="模型与布局序号" v-model="page" :disabled="pending" @change="hidden=[];render()">
      <option v-for="i in view.layouts" :key="i" :value="i">空间 {{i}} / {{view.layouts}}</option>
     </select>
     <button type="button" :disabled="pending" @click="original=!original;render()">{{original?'恢复企业设置':view?.style_version?'企业设置 v'+view.style_version+' · 看默认':'使用默认样式'}}</button>
     <select aria-label="预览配色" v-model="theme" :disabled="pending" @change="render"><option value="color">白底彩色</option><option value="dark">黑底彩色</option><option value="mono">黑白</option></select>
     <button type="button" @click="showLayers=!showLayers" :disabled="!view||pending">图层 {{hidden.length?'· 隐藏 '+hidden.length:''}}</button>
     <button type="button" aria-label="缩小" @click="zoom(.67)">−</button>
     <button type="button" @click="fit">{{Math.round(scale*100)}}% · 适配</button>
     <button type="button" aria-label="放大" @click="zoom(1.5)">＋</button>
     <button type="button" @click="close">关闭</button>
    </div>
   </header>
   <div class="viewport">
    <div ref="stage" class="surface" :class="{dark:theme==='dark'}" @wheel.prevent="zoom($event.deltaY<0?1.2:1/1.2,$event)"
      @pointerdown="start" @pointermove="move" @lostpointercapture="stopDrag" @pointerup="stopDrag" @dblclick="fit">
     <img v-if="view&&!pending" :src="view.image" draggable="false" :style="style" alt="CAD 矢量图面">
     <span v-if="pending">正在生成矢量图…</span>
     <span v-if="error" role="alert">{{error}} <button type="button" @click="render">重新加载</button></span>
    </div>
    <aside v-if="showLayers&&view">
     <small>文字样式 · {{view.styles?.join('、')}}</small>
     <b>隐藏图层</b><small>按所在空间的实体统计</small>
     <label v-for="(count,name) in view.layers" :key="name"><input type="checkbox" :value="name" v-model="hidden" :disabled="pending"> {{name}} · {{count}}</label>
     <button type="button" :disabled="pending||hidden.length===Object.keys(view.layers).length" @click="render">应用</button>
     <button type="button" :disabled="pending" @click="hidden=[];render()">全部显示</button>
    </aside>
   </div>
   <footer>滚轮定点缩放 · 放大后拖动画面 · 双击适配。字体使用内置中文字体，视口、尺寸及打印效果请在原生 CAD 核实。</footer>
  </div>
 </dialog>
</template>
<style scoped>
dialog{width:96vw;height:93dvh;max-width:96vw;max-height:93dvh;border:0;padding:0;border-radius:10px;background:#f1f6f7;color:#193f50}
dialog::backdrop{background:#071d2b9c}.viewer{height:100%;display:grid;grid-template-rows:auto minmax(0,1fr) auto}
header,footer{padding:12px 16px}header,.controls{display:flex;align-items:center;justify-content:space-between;gap:7px;flex-wrap:wrap}
header>div{min-width:0;overflow-wrap:anywhere}small,footer{display:block;font-size:12px;color:#486372}
.controls select,.controls button,aside button{margin:0;padding:7px 10px;font-size:13px;min-height:35px;width:auto}
.viewport{display:flex;position:relative;min-height:0}.surface{flex:1;min-width:0;overflow:hidden;background:white;touch-action:none;display:grid;place-items:center;cursor:grab;position:relative}
.surface.dark{background:#000;color:white}.surface img{position:absolute;width:100%;height:100%;object-fit:contain;pointer-events:none;user-select:none}
aside{width:220px;background:white;overflow:auto;padding:15px;overflow-wrap:anywhere;border-left:1px solid #d3e3e5}
aside label{display:block;margin:10px 0}aside input{width:auto}aside button{margin-right:5px}
@media(max-width:700px){aside{position:absolute;inset:0 0 0 auto}.controls{justify-content:start}header,footer{padding:8px}}
</style>
