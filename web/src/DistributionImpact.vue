<script setup lang="ts">
import {ref, onBeforeUnmount, onMounted} from 'vue';
const props=defineProps<{api:any; documentId:string; releaseId:string; busy:boolean}>();
const emit=defineEmits<{open:[value:{document_id:string;release_id:string;task:string;create:boolean}]}>();
const data=ref<any>(null),error=ref(''),loading=ref(false);
let active=true,generation=0,timer:ReturnType<typeof setInterval>|undefined;
let controller:AbortController|undefined;
async function read(background=false){
 if(!active||loading.value||document.visibilityState==='hidden')return;
 const ticket=++generation, id=props.documentId, release=props.releaseId;
 const current=()=>active&&ticket===generation&&id===props.documentId&&release===props.releaseId;
 if(!background)data.value=null;
 loading.value=true;error.value='';
 controller=new AbortController();
 const deadline=setTimeout(()=>{if(current())controller?.abort()},10000);
 try{
  const result=await props.api('engineering/distributions/impact/'+id+'?release_id='+release,undefined,undefined,controller.signal);
  if(!current())return;
  if(result.document_id!==id||result.release_id!==release)throw Error('正式版已变化，请刷新图纸');
  data.value=result;
 }catch(e:any){if(current()){data.value=null;error.value=e.name==='AbortError'?'核对超时，请刷新':e.message}}
 finally{clearTimeout(deadline);if(current())loading.value=false}
}
function go(task='',create=false){
 if(!data.value||props.busy||loading.value||create&&!data.value.current)return;
 emit('open',{document_id:props.documentId,release_id:props.releaseId,task,create})
}
function reset(){
 generation++;controller?.abort();data.value=null;loading.value=false;
 if(document.visibilityState!=='hidden')void read()
}
onMounted(()=>{void read();timer=setInterval(()=>void read(true),30000);document.addEventListener('visibilitychange',reset)});
onBeforeUnmount(()=>{active=false;generation++;controller?.abort();clearInterval(timer);document.removeEventListener('visibilitychange',reset)});
</script>
<template>
 <section class="distribution-impact" aria-label="图纸分发影响">
  <div class="line">
   <strong>分发影响 <span v-if="data">· {{data.version}} {{data.released?'当前正式版':'已作废'}}</span></strong>
   <button :disabled="loading||busy" @click="read()">刷新影响</button>
  </div>
  <p v-if="error" class="error" role="alert">{{error}} 暂时无法确认分发范围。</p>
  <p v-else-if="!data" role="status">正在核对本图有效分发和纸本…</p>
  <template v-else>
   <div v-if="data.released" class="facts">
    <span><b>{{data.active}}</b> 有效分发单</span>
    <span><b>{{data.recipients}}</b> 名接收人</span>
    <span><b>{{data.received}} / {{data.deliveries}}</b> 已签收人次</span>
    <span><b>{{data.copies}}</b> 份受控 PDF</span>
    <span><b>{{data.paper_out}}</b> 份在外纸本</span>
   </div>
   <p v-if="data.active">换版或作废后，本版有效分发将停止获取和签收。文控仍需发起回收，核实离线副本。</p>
   <p v-if="data.stopped||data.outstanding_all" class="alert-line">本图历次分发中，{{data.stopped}} 单已停用或到期、待发起回收，{{data.outstanding_all}} 份已发放纸本尚未收回。</p>
   <div class="links">
    <button v-if="data.stopped" :disabled="busy||loading" @click="go('stop')">处理停用单</button>
    <button v-if="data.all_issues" :disabled="busy||loading" @click="go()">查看本图分发 · {{data.all_issues}}</button>
    <button v-if="data.current" :disabled="busy||loading" @click="go('',true)">分发正式版 {{data.version}}</button>
   </div>
   <small>仅统计本图独立分发，工程配套按固定基线另行核对。生成打印 PDF 不代表实际出纸。</small>
  </template>
 </section>
</template>
<style scoped>
.distribution-impact{background:#f3f8f9;border:1px solid #d6e5e8;border-radius:8px;padding:12px 15px;margin:14px 0;font-size:13px;line-height:1.6}
.line,.facts,.links{display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap}.line{justify-content:space-between}
.line strong{color:#1b4854;font-size:15px}.line strong span{font-size:13px;font-weight:500}
.facts{margin:9px 0;color:#455e6d;column-gap:20px}.facts b{color:#144753;font-size:17px;font-variant-numeric:tabular-nums}
.distribution-impact p,.links{margin:9px 0}.distribution-impact .alert-line{color:#943c15}
.distribution-impact button{padding:6px 10px;font-size:13px;min-height:34px}
.distribution-impact small{color:#506775}
</style>
