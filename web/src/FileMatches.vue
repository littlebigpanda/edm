<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
import EdmIcon from './EdmIcon.vue';

const props=defineProps<{user:any;docId:string;iterationId:string;file:any;states:Record<string,string>;api:any;disabled:boolean}>();
const emit=defineEmits(['open']);
const dialog=ref<HTMLDialogElement>(),data=ref<any>(null),busy=ref(false),error=ref('');
const kind=ref('content'),basis=ref('active'),page=ref(1);
const total=computed(()=>data.value?.counts[kind.value]||0);
const identity=computed(()=>[props.user.id,props.user.role,props.user.role_generation,props.docId,props.iterationId,props.file?.id].join('/'));
let ticket=0,active=true,controller:AbortController|undefined;
function clear(){ticket++;controller?.abort();busy.value=false;data.value=null;error.value=''}
function close(){
 clear();dialog.value?.close();page.value=1;kind.value='content';basis.value='active'
}
async function load(nextKind=kind.value,nextBasis=basis.value,n=1){
 if(props.disabled||busy.value||!props.file)return;
 clear();
 const id=props.file.id,stamp=ticket;
 busy.value=true;controller=new AbortController();
 kind.value=nextKind;basis.value=nextBasis;page.value=n;
 try{
  const params=new URLSearchParams({page:String(n),basis:nextBasis,kind:nextKind});
  const result=await props.api('files/'+id+'/matches?'+params,undefined,undefined,controller.signal);
  if(!active||ticket!==stamp)return;
  if(result.source!==id||result.document_id!==props.docId||result.iteration_id!==props.iterationId||
     result.page!==n||result.kind!==nextKind||result.basis!==nextBasis||!Array.isArray(result.items)||
     !result.counts||!['content','name'].every(k=>Number.isSafeInteger(result.counts[k])&&result.counts[k]>=0)){
   throw Error('文件对应关系已变化，请重新查询。')
  }
  data.value=result
 }catch(e:any){if(active&&ticket===stamp)error.value=e.message}
 finally{if(active&&ticket===stamp)busy.value=false}
}
function show(){if(props.disabled)return;dialog.value?.showModal();void load()}
function open(row:any){
 if(props.disabled||busy.value||!data.value?.items.includes(row))return;
 close();emit('open',row,row.attachment_id)
}
watch(identity,close,{flush:'sync'});
onBeforeUnmount(()=>{active=false;close()});
</script>

<template>
 <button class="check-duplicates" :disabled="disabled" @click="show"><EdmIcon name="search"/>查找重复文件</button>
 <dialog ref="dialog" aria-label="跨图号文件核对" @cancel.prevent="close" @click.self="close">
  <section class="match-window">
   <header><h2>跨图号文件核对</h2><button @click="close">关闭查重</button></header>
   <p class="source">{{file.path}}<small>SHA-256 {{file.sha256}}</small></p>
   <p class="muted">只查其他图号中可查看、可下载原件的所选版本。按登记的校验值与字节数核对，不判断图形相似度，也不自动合并资料。</p>
   <div class="action-row choices">
    <select aria-label="查重版本范围" :value="basis" :disabled="busy" @change="load(kind,($event.target as HTMLSelectElement).value)">
     <option value="active">工作版本</option><option value="released">当前正式版</option>
    </select>
    <button :aria-pressed="kind==='content'" :disabled="busy" @click="load('content')">内容相同 {{data?.counts.content??'—'}}</button>
    <button :aria-pressed="kind==='name'" :disabled="busy" @click="load('name')">同名不同内容 {{data?.counts.name??'—'}}</button>
   </div>
   <p v-if="busy" role="status">正在核对可访问的文件…</p>
   <p v-else-if="error" class="error" role="alert">{{error}}</p>
   <template v-else-if="data">
    <p v-if="!total" class="muted">该范围内没有此类匹配附件。</p>
    <article v-for="item in data.items" :key="item.attachment_id">
     <div>
      <strong>{{item.namespace}} / {{item.code}} · {{item.title}}</strong>
      <div>{{item.revision}}.{{item.iteration}} · {{states[item.status]}} · {{item.scope}}</div>
      <div>{{item.path}} · {{item.size}} 字节</div>
      <small v-if="kind==='name'">SHA-256 {{item.sha256}}</small>
     </div>
     <button :disabled="disabled" @click="open(item)">打开对应附件</button>
    </article>
    <div class="pagination" v-if="total>data.page_size||page>1">
     <button :disabled="page<=1" @click="load(kind,basis,page-1)">上一页</button>
     第 {{page}} 页 · {{total}} 份附件
     <button :disabled="page*data.page_size>=total" @click="load(kind,basis,page+1)">下一页</button>
    </div>
   </template>
  </section>
 </dialog>
</template>
<style scoped>
.check-duplicates{margin-top:8px;width:100%;font-size:13px;padding:6px}
dialog{padding:0;border:0;max-width:96vw;width:760px;max-height:90dvh;color:var(--ink);border-radius:10px;overflow:auto;overscroll-behavior:contain}
dialog::backdrop{background:#112d405c}
.match-window{padding:18px;overflow-wrap:anywhere;text-align:left}
.match-window header,.match-window article{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.match-window header{position:sticky;top:0;background:white;padding:5px 0}
.match-window h2{font-size:19px;margin:0}
.match-window .source{background:#f3f7f8;padding:10px;margin:10px 0}
.match-window small{display:block;font-size:12px;margin-top:4px;color:#4c6774}
.match-window .choices{padding-bottom:12px}
.match-window button,.match-window select{font-size:13px;min-height:35px;padding:6px 10px}
.match-window button[aria-pressed=true]{color:#106359;border-color:#89b9b3;background:#e6f5f1}
.match-window article{font-size:13px;padding:12px 0;border-top:1px solid #e1eaef;color:#526979}
.match-window article strong{color:var(--ink)}
.match-window article>div{flex:1 1 255px;min-width:0}
@media(max-width:540px){.check-duplicates{margin:0;width:auto}.match-window{padding:12px}.match-window .choices select{width:100%}}
</style>
