<script setup lang="ts">
import {ref,watch,onMounted,onBeforeUnmount} from 'vue';

const props=defineProps<{api:any;userId:number;userRole?:string}>();
const emit=defineEmits(['open','read']);
const rows=ref<any[]>([]),total=ref(0),page=ref(1),upper=ref<number|null>(null),box=ref('unread');
const busy=ref(false),error=ref('');
const states:Record<string,string>={OPEN:'待处理',IN_PROGRESS:'处理中',RESOLVED:'待确认'};
let active=true,generation=0,rowsOwner:string|null=null,needsLoad=true;
const identity=()=>String(props.userId)+':'+(props.userRole||'');
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});

function clearRows(){rows.value=[];total.value=0;rowsOwner=null}
function reset(){generation++;clearRows();page.value=1;upper.value=null;box.value='unread';error.value='';needsLoad=true}
function current(source:string,ticket:number){return active&&source===identity()&&ticket===generation}
async function finish(source:string){
 if(!active)return;
 busy.value=false;
 if(source!==identity())needsLoad=true;
 if(needsLoad)await load();
}
watch(identity,()=>{reset();if(!busy.value)void load()},{flush:'sync'});

function validRow(row:any){
 return row&&Number.isSafeInteger(row.id)&&row.id>0&&typeof row.issue_id==='string'&&row.issue_id.length>0
  &&Number.isInteger(row.sequence)&&row.sequence>=0&&row.sequence<=200&&Object.hasOwn(states,row.state)
  &&typeof row.title==='string'&&typeof row.document_code==='string'&&typeof row.revision==='string'
  &&typeof row.text==='string'&&typeof row.assignee?.name==='string'&&Number.isInteger(row.assignee?.id)
  &&/^\d{4}-\d{2}-\d{2}$/.test(row.due_date)&&/^\d{4}-\d{2}-\d{2}$/.test(row.reminder_on)
  &&row.due_date<=row.reminder_on&&Number.isFinite(Date.parse(row.created_at))
  &&(row.read_at===null||typeof row.read_at==='string'&&Number.isFinite(Date.parse(row.read_at)))
  &&row.target_action===(row.state==='RESOLVED'?'CONFIRM':'HANDLE');
}
async function load(resetPage=false){
 if(!active||busy.value)return;
 needsLoad=false;
 if(resetPage){page.value=1;upper.value=null}
 const source=identity(),ticket=++generation,expectedBox=box.value,expectedPage=page.value;
 busy.value=true;error.value='';clearRows();
 const params=new URLSearchParams({box:expectedBox,page:String(expectedPage)});
 if(upper.value!==null)params.set('upper',String(upper.value));
 try{
  const data=await props.api('issue-due-notices?'+params);
  if(!current(source,ticket))return;
  if(!Array.isArray(data.items)||data.items.length>25||!data.items.every(validRow)
    ||new Set(data.items.map((row:any)=>row.id)).size!==data.items.length||data.box!==expectedBox||data.page!==expectedPage
    ||data.page_size!==25||!Number.isSafeInteger(data.total)||data.total<0||!Number.isSafeInteger(data.upper)||data.upper<0)
   throw Error('问题办理提醒响应不匹配，请刷新');
  rows.value=data.items;total.value=data.total;upper.value=data.upper;rowsOwner=source;
 }catch(e:any){if(current(source,ticket)){clearRows();error.value=e.message}}
 finally{await finish(source)}
}
async function readPage(){
 if(busy.value||rowsOwner!==identity())return;
 const ids=rows.value.filter(row=>!row.read_at).map(row=>row.id);
 if(!ids.length)return;
 const source=identity(),ticket=++generation;busy.value=true;error.value='';
 try{
  await props.api('issue-due-notices/read',{ids});
  if(!current(source,ticket))return;
  emit('read');needsLoad=true;page.value=1;upper.value=null;
 }catch(e:any){if(current(source,ticket)){clearRows();error.value=e.message}}
 finally{await finish(source)}
}
async function open(row:any){
 if(busy.value||rowsOwner!==identity()||!rows.value.includes(row))return;
 const source=identity(),ticket=++generation;busy.value=true;error.value='';
 try{
  const detail=await props.api('drawing-issues/'+row.issue_id);
  if(!current(source,ticket))return;
  if(detail.id!==row.issue_id||!Number.isInteger(detail.sequence)||detail.sequence<row.sequence
    ||detail.state!==row.state||detail.due_date!==row.due_date||detail.assignee?.id!==row.assignee.id)
   throw Error('问题的办理阶段、负责人或期限已变化，请刷新提醒');
  // Even an already read reminder must pass the server's current phase check.
  await props.api('issue-due-notices/read',{ids:[row.id]});
  if(!current(source,ticket))return;
  emit('read');emit('open',{issue_id:row.issue_id,sequence:row.sequence});
 }catch(e:any){if(current(source,ticket)){clearRows();error.value=e.message}}
 finally{await finish(source)}
}
onMounted(()=>load());
onBeforeUnmount(()=>{active=false;reset()});
</script>

<template>
 <section class="issue-due-notices">
  <div class="page-title"><div><h1>问题办理提醒</h1><p>按北京时间，在期限当天及逾期后每日提醒当前办理人。已阅表示查看，处理和确认仍须在问题中办理。</p></div><button :disabled="busy" @click="load(true)">刷新</button></div>
  <p v-if="error" class="error notice" role="alert">{{error}}</p>
  <section class="panel issue-due-panel">
   <div class="panel-heading"><label>查看<select v-model="box" :disabled="busy" @change="load(true)"><option value="unread">未阅提醒</option><option value="all">全部有效提醒</option></select></label><button :disabled="busy||!rows.some(row=>!row.read_at)" @click="readPage">本页标为已阅</button></div>
   <p v-if="busy" role="status">正在核对问题提醒与当前权限…</p><p v-else-if="!rows.length" class="muted">当前没有可访问的问题办理提醒。</p>
   <article v-for="row in rows" :key="row.id" class="issue-due-card">
    <div class="panel-heading"><h3>{{row.due_date===row.reminder_on?'到期提醒':'逾期提醒'}} <small>{{row.read_at?'已阅':'未阅'}}</small></h3><button :disabled="busy" @click="open(row)">{{row.target_action==='CONFIRM'?'核对处理结果':'打开问题办理'}}</button></div>
    <strong>{{row.title}}</strong><p>{{row.document_code}} · 反馈修订 {{row.revision}} · {{row.sequence===0?'初次反馈':'第 '+row.sequence+' 次处理'}}</p>
    <p class="issue-due-text">{{row.text}}</p>
    <dl class="issue-due-facts"><div><dt>当前阶段</dt><dd>{{states[row.state]}}</dd></div><div><dt>问题负责人</dt><dd>{{row.assignee.name}}</dd></div><div><dt>办理期限</dt><dd>{{row.due_date}}</dd></div><div><dt>提醒日期</dt><dd>{{row.reminder_on}}</dd></div></dl>
    <small>发送时间 {{date(row.created_at)}}（北京时间）</small>
   </article>
   <div class="actions"><button :disabled="busy||page<=1" @click="page--;load()">上一页</button><span>第 {{page}} 页 · {{total}} 条</span><button :disabled="busy||page*25>=total" @click="page++;load()">下一页</button></div>
  </section>
  <p class="muted">待处理和处理中的问题提醒当前负责人，待确认问题提醒原反馈人。同一问题每天最多一条；期限、负责人或阶段变化后，旧提醒停止显示。</p>
 </section>
</template>

<style scoped>
.issue-due-panel{padding:20px;min-width:0}.issue-due-panel label{display:flex;align-items:center;gap:10px}.issue-due-panel select{min-height:40px}.issue-due-panel .panel-heading,.issue-due-panel .actions{gap:12px;flex-wrap:wrap}.issue-due-card{padding:18px 0;border-top:1px solid #dce5ef;overflow-wrap:anywhere}.issue-due-card h3{margin:0}.issue-due-card small{color:#607286}.issue-due-text{white-space:pre-wrap}.issue-due-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:16px 0}.issue-due-facts dt{font-size:13px;color:#607286}.issue-due-facts dd{margin:5px 0 0}@media(max-width:700px){.issue-due-panel{padding:14px}.issue-due-card{padding:15px 0}}
</style>
