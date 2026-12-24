<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue';
import ProductionDrawingGuard from './ProductionDrawingGuard.vue';
import OfficeTextPreview from './OfficeTextPreview.vue';
import DrawingView from './DrawingView.vue';
import ModelView from './ModelView.vue';
import PdfView from './PdfView.vue';
import EdmIcon from './EdmIcon.vue';

const props=defineProps<{items:any[];initial:string;user:any;api:any;states:Record<string,string>}>();
const emit=defineEmits(['open','close','refresh']);
const panel=ref<HTMLDialogElement>(),index=ref(props.items.findIndex(d=>d.id===props.initial));
const row=computed(()=>props.items[index.value]);
const data=ref<any>(null),selected=ref(''),error=ref(''),loading=ref(false);
const file=computed(()=>data.value?.files.find((f:any)=>f.id===selected.value));
const extension=computed(()=>file.value?.name.split('.').pop().toLowerCase()||'');
const attributes=computed(()=>Object.entries(data.value?.metadata.attributes||{}).map(([key,value])=>
 ({label:data.value.metadata.attribute_template?.fields?.find((field:any)=>field.key===key)?.label||key,value})));
const candidates=(step:number)=>{
 for(let n=index.value+step;n>=0&&n<props.items.length;n+=step){
  if(props.items[n].selected_iteration_id)return n
 }
 return -1
};
let epoch=0,abort:AbortController|undefined;
function reset(){
 epoch++;abort?.abort();data.value=null;selected.value='';error.value='';loading.value=false
}
function close(){reset();panel.value?.close();emit('close')}
function move(step:number){
 const next=candidates(step);
 if(next<0)return;
 index.value=next;
 if(panel.value)panel.value.scrollTop=0
}
async function load(){
 reset();
 if(!row.value?.selected_iteration_id)return;
 const current=row.value,ticket=epoch;
 loading.value=true;abort=new AbortController();
 try{
  const path='documents/'+encodeURIComponent(current.id)+'?window=focus&iteration='+encodeURIComponent(current.selected_iteration_id);
  const result=await props.api(path,undefined,undefined,abort.signal);
  if(ticket!==epoch)return;
  const it=result.revisions.flatMap((r:any)=>r.iterations).find((i:any)=>i.id===current.selected_iteration_id);
  if(result.id!==current.id||!it||!Array.isArray(it.files)||
    !(current.query_basis==='released'?it.is_current_release:it.is_work_head)){
   throw Error('查询版本已有变化，请重新查询后核对。')
  }
  data.value={...it,canPreview:result.actions.includes('preview')};
  selected.value=(it.files.find((item:any)=>/\.pdf$/i.test(item.name))||
    it.files.find((item:any)=>/\.(docx|xlsx|pptx|txt|csv|png|jpe?g|webp)$/i.test(item.name)||item.preview?.status==='SUCCESS')||it.files[0])?.id||''
 }catch(e:any){if(ticket===epoch){data.value=null;error.value=e.message||'当前资料不可访问，请重新查询。'}}
 finally{if(ticket===epoch)loading.value=false}
}
function keydown(event:KeyboardEvent){
 if(event.ctrlKey||event.altKey||event.metaKey||event.shiftKey||!['ArrowLeft','ArrowRight'].includes(event.key))return;
 if((event.target as HTMLElement)?.closest?.('input,textarea,select,canvas,[contenteditable],.pdf-paper,.model-view'))return;
 event.preventDefault();move(event.key==='ArrowLeft'?-1:1)
}
watch(()=>[row.value?.id,row.value?.selected_iteration_id,props.user.id,props.user.role,props.user.role_generation],load,{flush:'sync'});
onMounted(()=>{panel.value?.showModal();void load()});
onBeforeUnmount(()=>{reset();panel.value?.close()});
</script>

<template>
 <dialog ref="panel" class="peek" aria-label="文档速览" @cancel.prevent="close" @click.self="close" @keydown="keydown">
  <div class="peek-body">
   <header class="peek-header">
    <div><strong>文档速览</strong><small>本页 {{index+1}} / {{items.length}}</small></div>
    <div>
     <button title="上一份已检入文档（←）" aria-label="上一份" :disabled="candidates(-1)<0" @click="move(-1)"><EdmIcon name="left"/></button>
     <button title="下一份已检入文档（→）" aria-label="下一份" :disabled="candidates(1)<0" @click="move(1)"><EdmIcon name="right"/></button>
     <button class="close-peek" aria-label="关闭速览" @click="close"><EdmIcon name="close"/></button>
    </div>
   </header>
   <div v-if="loading" class="empty" role="status">正在核对版本和访问权限…</div>
   <div v-else-if="error" class="empty"><p class="error" role="alert">{{error}}</p><button @click="emit('refresh')">刷新查询结果</button></div>
   <ProductionDrawingGuard v-else-if="data" :key="row.id" :production="user.role==='production'" :api="api"
     :document-id="row.id" :iteration-id="row.selected_iteration_id" @refresh="emit('refresh')">
    <div class="peek-title">
     <div><small>{{row.namespace}} / {{row.code}} · {{row.revision}}.{{row.iteration}} · {{states[row.approval_stage||row.status]}}</small>
      <h2>{{data.metadata.title||row.title}}</h2></div>
     <button class="primary" @click="emit('open',row,selected)">打开详情<EdmIcon name="right"/></button>
    </div>
    <div class="peek-info">
     <span>{{row.scope}}</span><span>{{row.category}}</span><span>检入人 {{data.author}}</span>
     <span v-if="row.current_revision">当前正式版 {{row.current_revision}}</span>
    </div>
    <details class="peek-attributes">
     <summary>检入说明与技术属性</summary>
     <p>{{data.reason||'无检入说明'}}</p>
     <dl v-if="attributes.length"><template v-for="a in attributes" :key="a.label">
      <dt>{{a.label}}</dt><dd>{{a.value}}</dd>
     </template></dl>
    </details>
    <label class="peek-file">附件
     <select v-model="selected" aria-label="速览附件">
      <option v-for="a in data.files" :key="a.id" :value="a.id">{{a.path||a.name}}</option>
     </select>
    </label>
    <template v-if="file&&data.canPreview">
     <PdfView :api="api" v-if="extension==='pdf'" :key="file.id" :id="file.id"/>
     <OfficeTextPreview v-else-if="['docx','xlsx','pptx','txt','csv'].includes(extension)" :key="file.id" :id="file.id" :api="api"/>
     <DrawingView v-else-if="extension==='dxf'" :key="file.id" :id="file.id" :api="api" :editable="false"/>
     <ModelView v-else-if="file.preview?.status==='SUCCESS'" :key="file.id" :id="file.id" :tree="file.preview.tree"/>
     <div v-else-if="['jpeg','jpg','png','webp'].includes(extension)" class="image-preview">
      <img :key="file.id" :src="'/api/files/'+file.id+'/preview'" :alt="file.name">
     </div>
     <div v-else class="empty">请在详情检查原件与配套预览，或选择另一份附件。</div>
    </template>
    <p class="empty" v-else>{{file?'当前只有资料查看权限。':'当前迭代没有附件。'}}</p>
   </ProductionDrawingGuard>
  </div>
 </dialog>
</template>
<style scoped>
.peek{border:0;position:fixed;inset:0 0 0 auto;width:min(780px,94vw);max-width:100%;margin:0;padding:0;min-height:100dvh;height:100dvh;max-height:100dvh;overscroll-behavior:contain;overflow:auto;background:#fff;color:#243e48;box-shadow:-12px 0 48px #173c4c1c}
.peek::backdrop{background:#132e4161}
.peek-body{min-height:100%;overflow-wrap:anywhere}
.peek-header,.peek-header>div,.peek-title,.peek-info,.peek-file{display:flex;align-items:center;justify-content:space-between;gap:10px}
.peek-header{position:sticky;top:0;z-index:4;background:#fff;border-bottom:1px solid #dce7ea;padding:12px 20px}
.peek-header button{padding:6px 9px}
.peek-header .close-peek{border:none}
.peek-title{padding:20px 22px 4px;flex-wrap:wrap}
.peek-title h2{margin:4px 0;font-size:21px}
.peek-title small,.peek-header small{font-size:13px;color:#546c78}
.peek-title button{flex:none}
.peek-info{padding:0 22px;justify-content:flex-start;flex-wrap:wrap;font-size:13px;color:#506b76}
.peek-attributes{padding:12px 22px;color:#315d6a;font-size:13px}
.peek-attributes p{margin:8px 0;white-space:pre-wrap}
.peek-attributes dl{display:grid;grid-template-columns:auto 1fr;gap:6px 16px}
.peek-attributes dd{margin:0}
.peek-file{padding:0 22px 14px;flex-direction:row;margin:0}
.peek-file select{flex:1;min-width:0}
.peek :deep(.pdf-paper){min-height:180px;max-height:none}
@media(max-width:650px){.peek{width:100vw}.peek-header{padding:10px}.peek-header>div{gap:6px}.peek-title,.peek-info,.peek-attributes,.peek-file{padding-inline:14px}.peek-title h2{font-size:18px}}
</style>
