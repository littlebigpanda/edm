<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref,watch} from 'vue';
import EdmIcon from './EdmIcon.vue';
const props=defineProps<{api:any;id:string;iterationId:string;job:any;edit:boolean;busy:boolean}>();
const emit=defineEmits(['ready','denied','queue']);
const current=ref<any>(props.job),pending=ref(false),error=ref(''),note=ref('');
let generation=0,mounted=false,deferredRead=false,timer:ReturnType<typeof setTimeout>|undefined;
function date(value:string){
 return new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
}
function schedule(){
 clearTimeout(timer);
 if(mounted&&['PENDING','RUNNING'].includes(current.value?.status))
  timer=setTimeout(()=>{if(!document.hidden&&!props.busy)void refresh();else schedule()},5000)
}
async function refresh(retry=false){
 if(pending.value||!mounted)return;
 if(props.busy){if(!retry)deferredRead=true;return}
 deferredRead=false;
 const ticket=++generation,id=props.id,source=props.job.source_hash;
 pending.value=true;error.value='';note.value='';
 try{
  if(retry){
   if(!props.edit||!current.value?.can_retry)return;
   await props.api('previews/'+props.job.id+'/retry',{});
   if(!mounted||ticket!==generation)return;
   note.value='已重新排队，处理完成后将自动打开模型。'
  }
  const path='files/'+id+'/preview-progress';
  let row;
  try{row=await props.api(path)}
  catch(e:any){
   // It is normal for a worker to finish between the two authorized reads.
   if(!mounted||ticket!==generation||e.status!==409)throw e;
   row=await props.api(path);
  }
  if(!mounted||ticket!==generation)return;
  if(row.attachment_id!==id||row.iteration_id!==props.iterationId||row.source_hash!==source||row.id!==props.job.id)
   throw Error('来源已变化，请重新打开此图纸。');
  current.value=row;
  if(row.status==='SUCCESS')emit('ready')
 }catch(e:any){
  if(!mounted||ticket!==generation)return;
  current.value=null;error.value=e.message||'无法读取此版本的处理进度。';
  if([401,403,404].includes(e.status))emit('denied')
 }finally{if(ticket===generation){pending.value=false;schedule()}}
}
watch(()=>[props.id,props.job.id,props.iterationId,props.job.source_hash],()=>{
 ++generation;clearTimeout(timer);pending.value=false;error.value='';note.value='';current.value=props.job;void refresh()
});
watch(()=>props.busy,busy=>{if(!busy&&deferredRead&&mounted&&!pending.value)void refresh()});
onMounted(()=>{mounted=true;void refresh()});
onBeforeUnmount(()=>{mounted=false;++generation;clearTimeout(timer)});
</script>
<template>
<div class="step-state" :aria-busy="pending">
 <EdmIcon name="processing"/>
 <h3 role="status">{{!current?'进度待核对':current.retry_at?'等待自动重试':current.status==='RUNNING'?'正在生成三维预览':current.status==='PENDING'?'已排队，等待转换':current.status==='SUCCESS'?'三维预览已就绪':'未能生成三维预览'}}</h3>
 <p v-if="error" class="error" role="alert">{{error}}</p>
 <template v-if="current">
  <p v-if="current.error">{{current.error}}</p>
  <p v-if="current.attempts">尝试 {{current.attempts}} / {{current.attempt_limit}} 次
   <template v-if="current.retry_at"> · 下次重试 {{date(current.retry_at)}}</template>
   <template v-else-if="current.started_at"> · 开始于 {{date(current.started_at)}}</template>
  </p>
  <p v-if="current.status==='RUNNING'||current.status==='PENDING'">可以继续处理其他图纸。留在本页时，完成后自动显示该版本模型。</p>
  <p v-else-if="current.status!=='SUCCESS'">原件已保留。可切换到本版本的配套 PDF 查看。</p>
 </template>
 <p v-if="note" role="status">{{note}}</p>
 <div class="task-links">
  <button v-if="current?.can_retry&&edit" class="primary" :disabled="pending||busy" @click="refresh(true)">重试转换</button>
  <button :disabled="pending||busy" @click="refresh()">刷新进度</button>
  <button :disabled="pending||busy" @click="emit('queue')">查看图纸处理</button>
 </div>
</div>
</template>
<style scoped>
.step-state{padding:44px 18px;text-align:center;background:#f6fafa;color:#42606b;line-height:1.65;overflow-wrap:anywhere}
.step-state>svg{color:#15766b;width:36px;height:36px}
.step-state h3{margin:10px auto 6px;color:#1c404b;font-size:17px}
.step-state p{margin:5px auto;max-width:460px}
.task-links{display:flex;justify-content:center;flex-wrap:wrap;gap:8px;margin:18px auto 0}
</style>
