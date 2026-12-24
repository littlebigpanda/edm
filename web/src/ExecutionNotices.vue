<script setup lang="ts">
import {ref,watch,onMounted,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;userId:number}>();
const emit=defineEmits(['open','read']);
const rows=ref<any[]>([]),total=ref(0),page=ref(1),upper=ref<number|null>(null),box=ref('unread'),busy=ref(false),error=ref('');
const actions:any={CREATED:'收到新的落实任务',COMMENT:'新增落实说明',ASSIGN:'负责人 / 期限已调整',COMPLETE:'落实结果待确认',ACCEPT:'落实已确认',REOPEN:'任务已退回重办',CANCEL:'任务已取消',DUE:'办理期限提醒'};
const states:any={OPEN:'待落实',READY:'待确认',ACCEPTED:'已确认',CANCELLED:'已取消'};
let active=true,generation=0,rowsOwner:number|null=null,needsLoad=true;
function clear(){generation++;rows.value=[];total.value=0;page.value=1;upper.value=null;box.value='unread';error.value='';rowsOwner=null;needsLoad=true}
function current(source:number,ticket:number){return active&&source===props.userId&&ticket===generation}
async function finish(source:number){if(!active)return;busy.value=false;if(source!==props.userId)needsLoad=true;if(needsLoad)await load()}
watch(()=>props.userId,()=>{clear();if(!busy.value)void load()},{flush:'sync'});
async function load(reset=false){
 if(!active||busy.value)return;needsLoad=false;if(reset){page.value=1;upper.value=null}
 const source=props.userId,ticket=++generation,expectedBox=box.value;busy.value=true;error.value='';rows.value=[];total.value=0;rowsOwner=null;
 const params=new URLSearchParams({box:expectedBox,page:String(page.value)});if(upper.value!==null)params.set('upper',String(upper.value));
 try{const data=await props.api('engineering/execution-notices?'+params);if(!current(source,ticket))return;
  if(!Array.isArray(data.items)||data.box!==expectedBox||data.page!==page.value||!Number.isInteger(data.total)||!Number.isInteger(data.upper))throw Error('落实动态响应不匹配，请刷新');
  rows.value=data.items;total.value=data.total;upper.value=data.upper;rowsOwner=source;
 }catch(e:any){if(current(source,ticket)){rows.value=[];total.value=0;error.value=e.message}}
 finally{await finish(source)}
}
async function readPage(){
 if(busy.value||rowsOwner!==props.userId)return;
 const ids=rows.value.filter(row=>!row.read_at).map(row=>row.id);if(!ids.length)return;
 const source=props.userId,ticket=++generation;busy.value=true;error.value='';
 try{await props.api('engineering/execution-notices/read',{ids});if(!current(source,ticket))return;emit('read');needsLoad=true;page.value=1;upper.value=null}
 catch(e:any){if(current(source,ticket)){rows.value=[];total.value=0;rowsOwner=null;error.value=e.message}}
 finally{await finish(source)}
}
async function open(row:any){
 if(busy.value||rowsOwner!==props.userId||!rows.value.includes(row))return;
 const source=props.userId,ticket=++generation;busy.value=true;error.value='';
 try{const detail=await props.api('engineering/execution-tasks/'+row.task_id);if(!current(source,ticket))return;
  if(detail.id!==row.task_id||detail.change_id!==row.change_id||!Number.isInteger(detail.sequence)||detail.sequence<row.sequence)throw Error('落实动态与当前任务不一致，请刷新');
  if(!row.read_at){await props.api('engineering/execution-notices/read',{ids:[row.id]});if(!current(source,ticket))return;emit('read')}
  emit('open',{task_id:row.task_id,change_id:row.change_id});
 }catch(e:any){if(current(source,ticket)){rows.value=[];total.value=0;rowsOwner=null;error.value=e.message}}
 finally{await finish(source)}
}
onMounted(()=>load());onBeforeUnmount(()=>{active=false;clear()});
</script>
<template><section class="execution-notices"><div class="page-title"><div><h1>落实动态</h1><p>任务指派、办理结果与到期提醒。已阅表示查看，完成和确认仍须在任务中办理。</p></div><button :disabled="busy" @click="load(true)">刷新</button></div>
 <p v-if="error" class="error notice" role="alert">{{error}}</p>
 <section class="panel execution-notice-panel"><div class="panel-heading"><label>查看<select v-model="box" :disabled="busy" @change="load(true)"><option value="unread">未阅动态</option><option value="all">全部动态</option></select></label><button :disabled="busy||!rows.some(row=>!row.read_at)" @click="readPage">本页标为已阅</button></div>
  <p v-if="busy">正在核对落实动态与权限…</p><p v-else-if="!rows.length" class="muted">当前没有可访问的落实动态。</p>
  <article v-for="row in rows" :key="row.id" class="execution-notice-card"><div class="panel-heading"><h3>{{actions[row.action]}} <small>{{row.read_at?'已阅':'未阅'}}</small></h3><button :disabled="busy" @click="open(row)">打开对应落实任务</button></div><strong>{{row.title}}</strong><p>{{row.change_title}} · {{row.sequence===0?'初次指派':'第 '+row.sequence+' 次记录'}}</p><p class="execution-notice-text">{{row.text}}</p><p>{{row.actor?.name||'系统期限提醒'}} · {{new Date(row.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}</p><small>当时状态：{{states[row.state]}} · 当时期限：{{row.due_on||'未指定'}} · 当前状态：{{states[row.current_state]}}</small><p v-if="!row.source_current" class="notice">固定依据已被替代或作废，请打开任务核对后续处置。</p></article>
  <div class="actions"><button :disabled="busy||page<=1" @click="page--;load()">上一页</button><span>第 {{page}} 页 · {{total}} 条</span><button :disabled="busy||page*25>=total" @click="page++;load()">下一页</button></div>
 </section><p class="muted">动态按当时职责发送并保留接收记录，当前权限决定能否查看。期限或办理阶段已变化的到期提醒自动隐藏。</p>
</section></template>
<style scoped>
.execution-notice-panel{padding:20px}.execution-notice-panel label{display:flex;align-items:center;gap:10px}.execution-notice-panel select{min-height:40px}.execution-notice-card{padding:18px 0;border-top:1px solid #dce5ef;overflow-wrap:anywhere}.execution-notice-card h3{margin:0}.execution-notice-card small{color:#607286}.execution-notice-text{white-space:pre-wrap}.execution-notice-panel .panel-heading{gap:14px;flex-wrap:wrap}.execution-notice-panel .actions{gap:10px;flex-wrap:wrap}@media(max-width:700px){.execution-notice-panel{padding:14px}.execution-notice-card{padding:15px 0}}
</style>
