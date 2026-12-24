<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';

const props=defineProps<{api:any,approvalId:number}>();
type Entry={id:number,at:string,stage:'REVIEW'|'APPROVAL',operation:'set'|'adjust'|'clear',old_due_on:string|null,
 due_on:string|null,actor:string,actor_username:string,reason:string,batch:boolean};
const operations={set:'补设',adjust:'调整',clear:'清除'};
const expanded=ref(false),busy=ref(false),error=ref('');
const items=ref<Entry[]>([]),nextBefore=ref<number|null>(null);
let request:AbortController|null=null;

function close(){
 request?.abort();request=null;
 expanded.value=false;busy.value=false;error.value='';items.value=[];nextBefore.value=null;
}
watch(()=>props.approvalId,close,{flush:'sync'});
onBeforeUnmount(close);

async function load(){
 if(busy.value)return;
 const cursor=nextBefore.value;
 const pending=new AbortController();
 request=pending;expanded.value=true;busy.value=true;error.value='';
 try{
  const path='approvals/'+props.approvalId+'/deadline/history'+(cursor?'?before='+cursor:'');
  const page=await props.api(path,undefined,undefined,pending.signal);
  if(request!==pending)return;
  if(page.approval_id!==props.approvalId)throw Error('审批记录已变化，请重新查询');
  items.value=cursor?[...items.value,...page.items]:page.items;
  nextBefore.value=page.next_before;
 }catch(e:any){
  if(request!==pending)return;
  items.value=[];nextBefore.value=null;error.value=e.message;
 }finally{
  if(request===pending){busy.value=false;request=null}
 }
}
const time=(at:string)=>new Date(at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
</script>
<template>
<div class="deadline-history">
 <button type="button" :aria-expanded="expanded" @click="expanded?close():load()">{{expanded?'收起办理期限变更记录':'查看办理期限变更记录'}}</button>
 <section v-if="expanded" aria-label="办理期限变更记录" :aria-busy="busy">
  <div v-if="items.length" class="history-scroll"><table>
   <thead><tr><th scope="col">操作时间（北京时间）</th><th scope="col">环节</th><th scope="col">操作</th>
    <th scope="col">原期限</th><th scope="col">变更后期限</th><th scope="col">操作人</th><th scope="col">原因</th></tr></thead>
   <tbody><tr v-for="item in items" :key="item.id">
    <td>{{time(item.at)}}</td><td>{{item.stage==='REVIEW'?'审核':'批准'}}</td><td>{{item.batch?'批量':'单条'}}{{operations[item.operation]}}</td>
    <td>{{item.old_due_on||'未设期限'}}</td><td>{{item.due_on||'未设期限'}}</td>
    <td>{{item.actor}}<small v-if="item.actor!==item.actor_username">（{{item.actor_username}}）</small></td><td class="history-reason">{{item.reason}}</td>
   </tr></tbody>
  </table></div>
  <p v-if="error" role="alert" class="error">{{error}}</p>
  <p v-else-if="busy" role="status" class="muted">正在读取期限记录…</p>
  <p v-else-if="!items.length" class="muted">本次审批暂无办理期限变更记录。</p>
  <button v-if="error||nextBefore" type="button" :disabled="busy" @click="load">{{error?'重新查询':'查看更早记录'}}</button>
 </section>
</div>
</template>
<style scoped>
.deadline-history{margin-top:12px;min-width:0}.history-scroll{overflow-x:auto;margin:12px 0}
.history-scroll table{width:100%}.history-scroll th,.history-scroll td{white-space:nowrap;text-align:left;vertical-align:top}
.history-scroll .history-reason{min-width:10em;white-space:pre-wrap;overflow-wrap:anywhere}
</style>
