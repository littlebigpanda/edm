<script setup lang="ts">
import {onMounted,onBeforeUnmount,ref} from 'vue';
const props=defineProps<{api:any}>();
const emit=defineEmits(['open','read']);
const rows=ref<any[]>([]),total=ref(0),box=ref('unread'),page=ref(1),upper=ref<number|null>(null);
const busy=ref(false),error=ref('');
let generation=0,active=true,timer:ReturnType<typeof setInterval>|undefined;
function clear(){rows.value=[];total.value=0;error.value=''}
async function load(reset=false){
 if(!active||busy.value)return;
 if(reset){page.value=1;upper.value=null}
 const ticket=++generation;clear();busy.value=true;
 const params=new URLSearchParams({page:String(page.value),box:box.value});
 if(upper.value!==null)params.set('upper',String(upper.value));
 try{
  const data=await props.api('approval-due-notices?'+params);
  if(!active||ticket!==generation)return;
  if(!Array.isArray(data.items)||!Number.isSafeInteger(data.total)||data.total<0||!Number.isSafeInteger(data.upper))throw Error('审批提醒响应无效，请刷新');
  rows.value=data.items;total.value=data.total;upper.value=data.upper
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function handle(row?:any){
 if(busy.value)return;
 const ids=rows.value.filter(item=>!item.read_at).map(item=>item.id);
 if(!row&&!ids.length)return;
 const ticket=++generation;busy.value=true;error.value='';
 try{
  if(row){
   const {target}=await props.api('approval-due-notices/'+row.id+'/open',{});
   if(!active||ticket!==generation)return;
   if(target.id!==row.id||target.snapshot_hash!==row.snapshot_hash||target.approval_id!==row.approval_id)throw Error('提醒目标已变化，请刷新');
   emit('read');emit('open',target);
  }else{
   await props.api('approval-due-notices/read',{ids});
   if(!active||ticket!==generation)return;
   emit('read');busy.value=false;await load(true);
  }
 }catch(e:any){if(active&&ticket===generation){clear();error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
onMounted(()=>{void load();timer=setInterval(()=>{if(document.visibilityState==='visible')void load(page.value===1)},60000)});
onBeforeUnmount(()=>{active=false;generation++;if(timer)clearInterval(timer);clear()});
</script>
<template><section class="panel form-panel"><div class="panel-heading"><h2>图纸审批期限提醒</h2><button :disabled="busy" @click="load(true)">刷新</button></div>
<div class="actions"><label>显示<select v-model="box" :disabled="busy" @change="load(true)"><option value="unread">未阅</option><option value="all">全部</option></select></label>
<button :disabled="busy||!rows.some(r=>!r.read_at)" @click="handle()">本页标为已阅</button></div>
<p v-if="error" class="error" role="alert">{{error}}</p><p v-else-if="busy">正在核对当前审批任务…</p><p v-else-if="!rows.length">当前没有符合条件的审批期限提醒。</p>
<article class="approval-card" v-for="row in rows" :key="row.id"><strong>{{row.code}} · {{row.title}}</strong>
<p>{{row.revision}}.{{row.iteration}} · {{row.stage==='REVIEW'?'审核':'批准'}}{{row.overdue?'逾期':'到期'}} · {{row.read_at?'已阅':'未阅'}}</p>
<p>办理期限 {{row.due_on}} · 提醒日期 {{row.reminder_on}}</p><button :disabled="busy" @click="handle(row)">打开本次送审快照</button></article>
<div class="actions"><button :disabled="busy||page<=1" @click="page--;load()">上一页</button><span>第 {{page}} 页 · {{total}} 条</span><button :disabled="busy||page*25>=total" @click="page++;load()">下一页</button></div></section></template>

