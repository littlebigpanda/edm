<script setup lang="ts">
import CadVector from './CadVector.vue';
import {computed,ref,watch,onMounted,onBeforeUnmount} from 'vue';
import TitleStandardForm from './TitleStandardForm.vue';
import EdmIcon from './EdmIcon.vue';
import {asBox,centered,expanded,labels,layoutPreset,pageBox,relayout} from './title_fields';
import type {Box,Layout,Sheet} from './title_fields';
const props=defineProps<{job:any;busy:boolean;focusKey:string;highlight?:Box;panelIndex?:number;layouts:any[];api?:any;readOnly?:boolean}>();
const emit=defineEmits(['read','layout','imageError','loaded','focus','dirty','overview']);
const r=computed<Sheet>(()=>props.job.result);
const source=computed(()=>props.job.image_url||'/api/title-blocks/'+props.job.id+'/sheet?generation='+props.job.generation);
const initial=()=>{
 const {standard,personal,match,vendor,panel_origin,smart,...cfg}=JSON.parse(JSON.stringify(props.job.config));
 return {...cfg,rotation:r.value.rotation}
};
const shared=ref<any>(null),enterpriseId=ref(''),pendingLayout=ref<any>(null),offer=ref<any>(null),sharedError=ref('');
const choices=computed(()=>(shared.value?.items||[]).filter((entry:any)=>entry.scope===props.job.scope_id&&entry.can_use));
const canShare=computed(()=>shared.value?.scopes.some((s:any)=>s.use&&s.id===props.job.scope_id));
let alive=true,loadId=0;
async function loadStandards(){
 if(!props.api||!props.job.scope_id||props.readOnly)return;
 const n=++loadId;sharedError.value='';
 try{
  const next=await props.api('title-blocks/standards');
  if(!alive||n!==loadId)return;
  shared.value=next;
  if(!choices.value.some((o:any)=>o.id===enterpriseId.value))enterpriseId.value='';
 }catch(e:any){if(alive&&n===loadId){shared.value=null;sharedError.value=e.message}}
}
function useStandard(){
 const item=choices.value.find((o:any)=>o.id===enterpriseId.value);
 if(!item||props.busy)return;
 const expected=item.config.rotation%180===r.value.rotation%180?r.value.aspect:1/r.value.aspect;
 if(Math.abs(item.config.aspect/expected-1)>.05){warning.value='模板与本页宽高比相差超过 5%，未套用。';return}
 if(item.paper&&r.value.paper_mm&&item.paper!==r.value.paper){warning.value='本页实际图幅与模板不符，未套用。';return}
 config.value=JSON.parse(JSON.stringify(item.config));
 pendingLayout.value={id:item.id,version:item.version,original:JSON.stringify(config.value)};
 drag.value=false;warning.value='';info.value='已载入 '+item.name+' v'+item.version+'。核对位置后请按模板重读。';
 see(area.value&&!angleChange.value?'block':'page')
}
function share(){
 if(!templateOK.value||!canShare.value||props.busy)return;
 offer.value={config:layoutPreset(config.value,r.value),paper:r.value.paper||''}
}
async function sharedSaved(value:any){
 offer.value=null;await loadStandards();
 if(!alive)return;
 if(value.submitted){info.value='模板已提交文控复核，可在「企业图框模板」的「我的申请」中查看。';return}
 enterpriseId.value=value.id;info.value='企业模板 v'+value.version+' 已发布，可在本资料区使用。'
}
onMounted(()=>{void loadStandards()});
onBeforeUnmount(()=>{alive=false;loadId++;shared.value=offer.value=null});
const config=ref<Layout>(initial());
const angleChange=computed(()=>config.value.rotation!==r.value.rotation);
const useNamed=computed(()=>pendingLayout.value&&JSON.stringify(config.value)===pendingLayout.value.original);
const changed=computed(()=>!!useNamed.value||JSON.stringify(config.value)!==JSON.stringify(initial()));
const mode=ref(r.value.block?'block':'page'),scale=ref(1),show=ref(true),ready=ref(false);
const area=computed(()=>config.value.area||r.value.block);
const highlight=computed(()=>props.highlight||config.value.zones?.[props.focusKey]||r.value.fields[props.focusKey]?.cell);
const root=ref<SVGSVGElement>(),tool=ref('area'),drag=ref(false),drawn=ref<Box|null>(null),info=ref(''),warning=ref('');
const selected=ref(''),name=ref(''),removeConfirm=ref(false);
const layout=computed(()=>props.layouts.find(l=>l.id===selected.value));
const templateOK=computed(()=>!!(area.value||Object.keys(config.value.zones||{}).length)&&!angleChange.value);

const position=ref<Box|null>(null);
const bounds=computed<Box>(()=>{
 if(position.value)return position.value;
 if(mode.value==='value'&&highlight.value)return expanded(highlight.value,550);
 return mode.value==='block'&&area.value?expanded(area.value,255):pageBox
});
const windowBox=computed(()=>centered(bounds.value,scale.value));
const ratio=computed(()=>r.value.aspect||1);
function rect(b:Box){return {x:b[0],y:b[1]/ratio.value,width:b[2]-b[0],height:(b[3]-b[1])/ratio.value}}
const view=computed(()=>Object.values(rect(windowBox.value)).join(' '));
const aspect=computed(()=>{const b=rect(windowBox.value);return b.width/b.height});
const currentZone=computed(()=>tool.value==='area'?config.value.area:config.value.zones?.[tool.value]);
const zones=computed(()=>Object.entries(config.value.zones||{}).map(([key,box])=>({key,box})));
function see(which:string){mode.value=which;position.value=null;scale.value=1;show.value=true;if(which==='page'&&props.panelIndex)emit('overview')}
function zoom(by:number){scale.value=Math.min(5,Math.max(1,scale.value*by))}
function focus(){
 if(!highlight.value)return;
 const [x,y,a,b]=highlight.value,view=windowBox.value;
 if(mode.value==='value'||x<view[0]||a>view[2]||y<view[1]||b>view[3])see('value');
 show.value=true
}
watch(()=>[props.focusKey,props.highlight],focus);
watch(changed,v=>emit('dirty',v));
watch(()=>props.panelIndex,index=>{
 const choice=r.value.panels?.find(p=>p.index===index);
 if(choice){locate(choice.area);show.value=true}
 else if(r.value.panels)see('page')
});
watch(()=>props.layouts,()=>{
 if(selected.value&&!layout.value){selected.value='';name.value=''}
});
function loaded(){ready.value=true;emit('loaded')}
function chooseTool(){
 drag.value=true;warning.value=info.value='';
 if(tool.value!=='area')emit('focus',tool.value)
}
let start:number[]|null=null,pointer=-1;
function point(e:PointerEvent){
 const svg=root.value,ctm=svg?.getScreenCTM();
 if(!svg||!ctm)return null;
 const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(ctm.inverse());
 return [p.x,p.y*ratio.value]
}
function begin(e:PointerEvent){
 if(!drag.value||props.busy||!ready.value||e.button!==0||start)return;
 start=point(e);if(!start)return;
 pointer=e.pointerId;root.value?.setPointerCapture(pointer);e.preventDefault()
}
function move(e:PointerEvent){
 if(e.pointerId!==pointer||!start)return;
 const p=point(e);if(p)drawn.value=asBox(start,p)
}
function cancel(){start=null;pointer=-1;drawn.value=null}
function finish(e:PointerEvent){
 if(e.pointerId!==pointer||!start)return;
 move(e);const box=drawn.value;cancel();
 if(!box){warning.value='选区太小，请在图面上拖动框选。';return}
 config.value=relayout(config.value,tool.value,box);
 info.value='已框选'+(tool.value==='area'?'标题栏':labels[tool.value])+'，点击“按选区重读”后生效。';
 warning.value='';drag.value=false;show.value=true
}
function clear(key:string){config.value=relayout(config.value,key);info.value=warning.value='';drag.value=false;cancel()}
function reset(){
 config.value=initial();pendingLayout.value=null;enterpriseId.value='';selected.value=name.value=info.value=warning.value='';drag.value=false;cancel();
 see(area.value?'block':'page')
}
function orientation(){
 const {method,rotation}=config.value;
 config.value={method,rotation,auto_rotate:false};drag.value=false;cancel();selected.value='';warning.value='';
 info.value='旋转时将清除原方向的选区，请重读后再定位。'
}
function locate(box:Box){position.value=expanded(box,220);scale.value=1;mode.value='custom'}
function useLayout(){
 if(!layout.value)return;
 pendingLayout.value=null;
 const cfg=layout.value.config;
 const expected=cfg.rotation%180===r.value.rotation%180?r.value.aspect:1/r.value.aspect;
 if(Math.abs(cfg.aspect/expected-1)>.05){warning.value='模板与本页宽高比相差超过 5%，未套用。';return}
 config.value=JSON.parse(JSON.stringify(cfg));info.value='已载入个人模板，请核对位置并重读。';warning.value='';drag.value=false;
 see(area.value&&!angleChange.value?'block':'page')
}
function chooseTemplate(){removeConfirm.value=false;name.value=layout.value?.name||'';warning.value=info.value=''}
function save(action:string){
 const value:any={name:name.value.trim(),config:layoutPreset(config.value,r.value)};
 if(action!=='create'){
  if(!layout.value)return;
  Object.assign(value,{id:layout.value.id,version:layout.value.version})
 }
 if(action==='delete'){value.delete=true;removeConfirm.value=false}
 emit('layout',value,(id:string)=>{selected.value=id;if(!id)name.value='';info.value=id?'已保存个人模板。':'已删除个人模板。'})
}
function read(auto=false){
 drag.value=false;cancel();
 if(!auto&&useNamed.value){
  emit('read',config.value,props.job.page,{kind:'standard',id:pendingLayout.value.id,version:pendingLayout.value.version});
  return
 }
 emit('read',auto?{rotation:0,method:'auto',auto_rotate:true}:config.value)
}
</script>
<template>
<section class="panel title-sheet">
 <div class="ts-tools">
  <div class="ts-switch">
   <button :aria-pressed="mode==='page'" @click="see('page')">整张图</button>
   <button :aria-pressed="mode==='block'" :disabled="!area" @click="see('block')">标题栏</button>
   <button :aria-pressed="mode==='value'" :disabled="!highlight" @click="see('value')">当前字段</button>
  </div>
  <CadVector v-if="api&&['dwg','dxf'].includes(r.medium)" :api="api" :job="job" :busy="busy"/>
  <div class="ts-zoom">
   <button aria-label="缩小图面" :disabled="scale<=1" @click="zoom(.8)">−</button>
   <button aria-label="重置图面缩放" @click="scale=1">{{Math.round(100*scale)}}%</button>
   <button aria-label="放大图面" :disabled="scale>=5" @click="zoom(1.25)">+</button>
  </div>
 </div>
 <div v-if="job.cad_origin" class="ts-shared-note">拆图来源 · 原第 {{job.cad_origin.frame}} 框 · 原件摘要 {{job.cad_origin.original_sha256.slice(0,16)}}…</div>
 <div v-if="r.match_reason" class="ts-shared-note">智能匹配 · {{r.standard?r.standard.name+' v'+r.standard.version:'请核实'}} · {{r.match_reason}}</div>
 <details v-if="r.cad_tags?.length||r.cad_blocks?.length" class="cad-tags">
  <summary>图块属性 · {{r.cad_tags?.length||0}} 项 · {{r.dictionary?'企业字典 v'+r.dictionary.version:'内置识别'}}</summary>
  <p v-if="r.cad_blocks?.length">可见块名 · {{r.cad_blocks.join('、')}}</p>
  <p v-for="(a,i) in r.cad_tags" :key="i">{{a.block}} · {{a.tag}} → {{labels[a.field]||'未映射'}}</p>
 </details>
 <div class="ts-paper" :class="{drag}">
  <svg ref="root" xmlns="http://www.w3.org/2000/svg" :viewBox="view" :style="{aspectRatio:String(aspect)}"
    role="img" :aria-label="job.filename+' 第 '+r.page+' 页核对图'" preserveAspectRatio="xMidYMid meet"
    @pointerdown="begin" @pointermove="move" @pointerup="finish" @pointercancel="cancel" @lostpointercapture="cancel">
   <image :id="'trace-sheet-'+job.generation" :href="source" :height="10000/ratio" width="10000" x="0" y="0" preserveAspectRatio="none" @load="loaded" @error="emit('imageError')"/>
   <g v-if="ready&&show" class="ts-marks">
    <rect v-if="r.frame&&!r.frames?.length" v-bind="rect(r.frame)" class="ts-frame"/>
    <rect v-for="(outline,i) in r.frames||[]" :key="'outline'+i" v-bind="rect(outline)" class="ts-frame"/>
    <g v-for="entry in r.panels||[]" :key="entry.index" class="panel-marker" :class="{chosen:panelIndex===entry.index}">
     <rect v-bind="rect(entry.area)" />
     <g v-if="!position">
      <circle :cx="entry.area[0]>300?entry.area[0]-145:entry.area[0]+145" :cy="Math.max(135,entry.area[1]/ratio-144)" r="132"/>
      <text :x="entry.area[0]>300?entry.area[0]-145:entry.area[0]+145" :y="Math.max(135,entry.area[1]/ratio-144)+57" text-anchor="middle" font-size="165" fill="white" font-weight="bold">{{entry.index}}</text>
     </g>
    </g>
    <rect v-if="area" v-bind="rect(area)" class="ts-block" :class="{custom:config.area}"/>
    <rect v-for="z in zones" :key="z.key" v-bind="rect(z.box)" class="ts-zone"/>
    <rect v-if="highlight&&!drag" v-bind="rect(highlight)" class="ts-active"/>
   </g>
   <rect v-if="drawn" v-bind="rect(drawn)" class="ts-selection"/>
  </svg>
  <div v-if="!ready" class="ts-loading">正在核验原件并加载图面…</div>
 </div>
 <div class="ts-legend">
  <span class="ts-frame-note">{{r.frames?.length?'已定位 '+r.frames.length+' 个图框':r.frame?'已定位图框':'图框待核'}}</span>
  <span>{{r.panels?.length?(panelIndex&&position?'第 '+panelIndex+' 栏 · 共 '+r.panels.length+' 栏':r.panels.length+' 个候选栏'):config.area?'指定标题栏':r.block?'已定位标题栏':'标题栏待核'}}</span>
  <span v-if="highlight" class="ts-focus-note">{{labels[focusKey]}}</span>
  <label><input type="checkbox" v-model="show">标记</label>
 </div>
 <div class="ts-shared-note" v-if="r.standard||r.paper_mm||r.cad||r.panel_origin">
  <span v-if="r.cad">DWG · {{r.cad.signature}} · {{r.cad.model?'模型空间':'布局 '+r.cad.name}} · {{r.page}} / {{r.pages}}</span>
  <span v-if="r.panel_origin">采用原第 {{r.panel_origin.index}} 栏 · 共 {{r.panel_origin.count}} 栏</span>
  <button v-if="r.panel_origin&&!readOnly" :disabled="busy" @click="read(true)">重读整页并重新选栏</button>
  <span v-if="r.standard">企业模板 · {{r.standard.name}} v{{r.standard.version}}</span>
  <span v-if="r.paper_mm">{{r.paper||'自定图幅'}} · {{r.paper_mm.join(' × ')}} mm</span>
 </div>
 <div class="ts-retry" v-if="!readOnly">
  <div v-if="canShare||choices.length" class="ts-row enterprise-tools">
   <select aria-label="企业图框模板" v-model="enterpriseId" :disabled="busy">
    <option value="">选择企业模板</option>
    <option v-for="o in choices" :key="o.id" :value="o.id">{{o.name}} · v{{o.version}} · {{o.paper||'不限图幅'}}</option>
   </select>
   <button v-if="choices.length&&!job.batch_id" :disabled="busy||!ready" @click="emit('read',{},job.page,{kind:'smart'})">智能匹配图框</button>
   <button :disabled="busy||!enterpriseId" @click="useStandard">套用企业模板</button>
   <button v-if="canShare" :disabled="busy||!templateOK||!ready" @click="share">共享当前版式</button>
  </div>
  <small v-if="sharedError" class="error">企业模板未载入 · {{sharedError}} <button :disabled="busy" @click="loadStandards">重试</button></small>
  <TitleStandardForm v-if="offer&&shared" :api="api" :catalog="shared" :scope="job.scope_id" :source="offer"
    operation="create" @close="(reload?:boolean)=>{offer=null;if(reload)loadStandards()}" @saved="sharedSaved"/>
  <div class="ts-row">
   <select aria-label="框选对象" v-model="tool" :disabled="busy||angleChange" @change="chooseTool">
    <option value="area">标题栏范围</option><option v-for="(label,key) in labels" :key="key" :value="key">{{label}}的值</option>
   </select>
   <button :disabled="busy||!ready||angleChange" :aria-pressed="drag" @click="drag?(drag=false,cancel()):chooseTool()"><EdmIcon name="title-block"/>{{drag?'取消框选':'框选'}}</button>
   <button v-if="currentZone" :disabled="busy" @click="clear(tool)">清除选区</button>
   <button class="ts-read" :disabled="busy||!ready||drag" @click="read()">{{useNamed?'按模板重读':changed?'按选区重读':'重新识别'}}</button>
  </div>
  <p v-if="drag">在图面上拖动，框住{{tool==='area'?'整个标题栏':'“'+labels[tool]+'”的值，不含标签'}}。</p>
  <p v-if="warning" role="alert" class="ts-warning">{{warning}}</p>
  <p v-if="info" role="status">{{info}}</p>
  <p v-if="changed"><button class="ts-link" @click="reset">撤销未应用的识别设置</button></p>
  <div v-if="zones.length" class="ts-row ts-zones">
   <button v-for="z in zones" :key="z.key" :aria-label="'清除'+labels[z.key]+'框选'" @click="clear(z.key)">{{labels[z.key]}} ×</button>
  </div>
  <details>
   <summary>方向、读图方式与个人模板</summary>
   <div class="ts-row">
    <select v-model="config.rotation" aria-label="顺时针旋转" :disabled="busy" @change="orientation">
     <option v-for="a in [0,90,180,270]" :key="a" :value="a">{{a?'顺时针 '+a+'°':'原图方向'}}</option>
    </select>
    <select v-model="config.method" aria-label="读图方式" :disabled="busy">
     <option value="auto">自动读图</option><option value="text">只读图内文字</option>
     <option v-if="job.ocr&&!['dxf','dwg'].includes(r.medium)" value="ocr">强制 OCR</option>
    </select>
    <button :disabled="busy" @click="read(true)">恢复自动识别</button>
   </div>
   <div v-if="r.regions?.length>1" class="ts-row ts-zones">查看其他表格
    <button v-for="(b,i) in r.regions" :key="i" @click="locate(b)">区域 {{i+1}}</button>
   </div>
   <div class="ts-row" v-if="layouts.length">
    <select aria-label="个人模板" v-model="selected" @change="chooseTemplate">
     <option value="">选择个人模板</option><option v-for="x in layouts" :key="x.id" :value="x.id">{{x.name}}</option>
    </select>
    <button :disabled="!layout||busy" @click="useLayout">套用位置</button>
    <button v-if="layout" :disabled="busy" @click="removeConfirm=!removeConfirm">{{removeConfirm?'取消删除':'删除'}}</button>
    <button v-if="layout&&removeConfirm" class="danger" :disabled="busy" @click="save('delete')">确认删除模板</button>
   </div>
   <div class="ts-row">
    <input aria-label="模板名称" placeholder="输入模板名称" v-model="name" maxlength="60">
    <button :disabled="busy||!name.trim()||!templateOK" @click="save('create')">另存模板</button>
    <button v-if="layout" :disabled="busy||!name.trim()||!templateOK" @click="save('update')">更新模板</button>
   </div>
   <p>模板只保存标题栏、指定字段的位置及读图设置，不保存原件和文字。</p>
  </details>
  <details><summary>原件与识别依据</summary>
   <p>{{job.path}} · 第 {{r.page}} / {{r.pages}} 页 · 旋转 {{r.rotation}}° · {{r.width}} × {{r.height}} px</p>
   <p>{{r.ocr_engine?'本地 OCR · '+r.ocr_engine:['dxf','dwg'].includes(r.medium)?'二维图块与文字':'图内文字'}} · {{job.engine}}</p>
   <p>SHA-256 <code>{{job.sha256}}</code></p>
  </details>
 </div>
</section>
</template>
<style scoped>
.ts-shared-note{display:flex;flex-wrap:wrap;justify-content:space-between;gap:7px;padding:9px 13px;color:#126b62;font-size:12px;background:#eef8f6}
.ts-retry .ts-row.enterprise-tools{margin-bottom:11px;padding-bottom:10px;border-bottom:1px solid var(--edge)}
.ts-retry .enterprise-tools select{max-width:min(100%,320px);flex:1 1 160px;min-width:0}
.title-sheet{overflow:clip;min-width:0;container:sheet / inline-size}
.ts-tools,.ts-switch,.ts-zoom,.ts-legend,.ts-row,.ts-legend span,.ts-legend label{display:flex;align-items:center}
.ts-tools,.ts-legend,.ts-row{flex-wrap:wrap;gap:8px}
.ts-tools{justify-content:space-between;padding:12px 14px}
.ts-switch{background:#edf3f5;border-radius:7px;padding:3px;gap:1px}
.ts-tools button,.ts-row button,.ts-row select,.ts-row input{font-size:13px;line-height:1.45;min-height:34px;padding:6px 10px}
.ts-switch button{background:transparent;color:#496371;border-color:transparent;padding:5px 11px;min-height:31px;border-radius:5px}
.ts-switch button[aria-pressed="true"]{background:#fff;color:#096f69;box-shadow:0 1px 4px #1c47551c;font-weight:600}
.ts-zoom button{border:0;color:#355661;font-weight:600;min-width:32px}
.ts-zoom button:first-child,.ts-zoom button:last-child{font-size:18px;line-height:1}
.ts-paper{position:relative;min-height:196px;display:grid;align-items:center;background-color:#dfe9ed;background-image:radial-gradient(#aec1cb 0.65px,transparent 0.8px);background-size:12px 12px;padding:18px 14px;border-block:1px solid #d7e2e6;isolation:isolate}
.ts-paper svg{display:block;width:100%;height:auto;max-height:min(52vh,640px);min-height:0;user-select:none;overflow:hidden}
.ts-loading{position:absolute;inset:0;display:grid;place-content:center;font-size:13px;color:#546979;background:#eaf0f2}
.ts-paper.drag svg{cursor:crosshair;touch-action:none}
.ts-paper :is(image,rect){pointer-events:none}
.ts-paper rect{fill:none;stroke-width:2;vector-effect:non-scaling-stroke}
.ts-paper .ts-frame{stroke:#3183bb;stroke-dasharray:6 3}
.ts-paper .ts-block{stroke:#008676}
.ts-paper .ts-block.custom,.ts-paper .ts-zone{stroke:#008373;stroke-dasharray:5 3;fill:#07a98b12}
.ts-paper .ts-active{fill:#f3ad1826;stroke:#ce7203;stroke-width:2.5}
.ts-paper .ts-selection{stroke-width:2;stroke:#0468ab;fill:#0175bd27}
.ts-legend{background:#f8fbfc;padding:10px 15px;gap:8px 16px;color:#4b6571;font-size:12px;border-bottom:1px solid #e1eaed}
.ts-legend span,.ts-legend label{flex-direction:row;gap:5px;min-width:0;margin:0}
.ts-legend span:before{content:"";height:8px;width:12px;border:2px solid #008676;border-radius:1px}
.ts-legend .ts-frame-note:before{border-color:#3183bb;border-style:dashed}
.ts-legend .ts-focus-note:before{border-color:#ce7203;background:#fff0be}
.ts-legend label{margin-left:auto;font-size:12px}
.ts-legend input{width:15px;height:15px;margin:0}
.ts-retry{padding:14px 16px 6px}
.ts-row select,.ts-row input{width:auto;flex:1;min-width:106px;max-width:100%}
.ts-row input{flex-basis:45%}
.ts-row button[aria-pressed="true"]{color:#fff;background:#08776f;border-color:#08776f}
.ts-row .ts-read,.ts-zones button{color:#086b64;border-color:#abd3cf;background:#f2faf8}
.ts-row{margin-bottom:12px}
.ts-zones,.ts-retry p{font-size:12px;color:var(--muted);line-height:1.65;overflow-wrap:anywhere}
.ts-retry .ts-warning{color:#9b4e18}
.ts-retry details{border-top:1px solid #e3ebee}
.ts-retry summary{font-size:13px;padding:12px 0;color:#345967;font-weight:550}
.ts-retry .ts-link,.ts-zones button{min-height:26px;padding:4px 7px;font-size:12px}
.ts-retry .ts-link{color:#0b736c;padding:0;border:0}
.ts-retry code{display:block;overflow-wrap:anywhere}
@container sheet (max-width:430px){
 .ts-tools,.ts-retry{padding:9px 11px}
 .ts-tools{justify-content:center;gap:5px}
 .ts-legend{padding:9px 11px;gap:7px 9px}
 .ts-paper{min-height:140px;padding:10px}
 .ts-legend span,.ts-legend label{flex-direction:row;gap:4px}
 .ts-legend span:before{width:9px;height:7px}
 .ts-row{gap:6px}
 .ts-row button,.ts-row select{padding:6px 8px}
}
.cad-tags{font-size:13px;line-height:1.6;overflow-wrap:anywhere;padding:9px 15px;background:#f1f7f7;max-height:190px;overflow:auto}
.cad-tags summary{color:#08685d;cursor:pointer}.cad-tags p{margin:3px 0}
.ts-marks .panel-marker rect{fill:#00746910;stroke:#067669;stroke-width:2.4;stroke-dasharray:6 3;vector-effect:non-scaling-stroke}
.ts-marks .panel-marker circle{fill:#076a60;stroke:white;stroke-width:10}
.ts-marks .panel-marker text{stroke:none;fill:white}
.ts-marks .panel-marker.chosen rect{stroke:#c35d0a;fill:#ec871a12}
.ts-marks .panel-marker.chosen circle{fill:#ad4f09}
.ts-shared-note button{padding:5px 10px;min-height:32px;font-size:12px}
</style>
