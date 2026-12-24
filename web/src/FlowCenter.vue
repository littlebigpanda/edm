<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
import FlowHandover from './FlowHandover.vue';
import ApprovalDeadlineHistory from './ApprovalDeadlineHistory.vue';
import EnterpriseApprovalPolicy from './EnterpriseApprovalPolicy.vue';
const props=defineProps<{api:any,user:any,initialView?:string,enterpriseEnabled?:boolean,download?:(path:string,filename:string,data?:any,current?:()=>boolean)=>Promise<void>}>();
const emit=defineEmits(['open','read']);
const view=ref(props.initialView||'assigned'),status=ref('active'),query=ref(''),page=ref(1),unreadOnly=ref(false);
const waitingHours=ref('0');
 const moreFilters=ref(false);
 const filterCount=computed(()=>[flowKind.value,due.value,sort.value!=='stage',waitingHours.value!=='0'].filter(Boolean).length);
const reminderKind=ref('');
const flowKind=ref(''),appliedQuery=ref('');
const due=ref('');
const sort=ref('stage');
const deadlineChoices=[
 {key:'today',label:'今天到期'}, {key:'next7',label:'未来7天到期'},
 {key:'overdue',label:'已逾期'}, {key:'no_due',label:'未设办理期限'},
] as const;
const data=ref<any>({items:[],labels:{},total:0,page_size:30,unread:0}),busy=ref(false),error=ref(''),notice=ref('');
const selected=ref<any>(null),recipient=ref(''),comment=ref(''),requestKey=ref('');
let active=true,generation=0,controller:AbortController|null=null;
const mailbox=computed(()=>['received','sent'].includes(view.value));
function flowQuery(){
 const params=new URLSearchParams({view:view.value,status:status.value,q:query.value,waiting_hours:waitingHours.value});
 if(flowKind.value)params.set('kind',flowKind.value);
 if(due.value)params.set('due',due.value);
 if(sort.value!=='stage')params.set('sort',sort.value);
 return params.toString();
}
const queryDirty=computed(()=>!mailbox.value&&flowQuery()!==appliedQuery.value);
const canExport=computed(()=>!busy.value&&!mailbox.value&&!queryDirty.value&&!!props.download&&data.value.total>0);
const pageUnread=computed(()=>view.value==='received'?data.value.items.filter((row:any)=>row.can_mark_read&&!row.read_at).map((row:any)=>row.id):[]);
const statusChoices=computed(()=>Object.fromEntries(Object.entries(data.value.labels||{}).filter(([key])=>view.value==='started'||['REVIEW','APPROVAL','APPROVED'].includes(key))));
const batchAvailable=computed(()=>view.value==='started'&&(!flowKind.value||flowKind.value==='document')&&!queryDirty.value);
const scheduledAction=ref<'adjust'|'clear'>('adjust');
const batchMode=computed(()=>due.value==='no_due'?'fill':scheduledAction.value);
const batchVerb=computed(()=>({fill:'补设',adjust:'调整',clear:'清除'})[batchMode.value]);
const checkedApprovals=ref<number[]>([]);
const batchDay=ref('');
const batchReason=ref('');
type DeadlinePreview={token:string,reason?:string,changed_count?:number,items:{id:number,code:string,stage_label:string,old_due_on?:string,due_on:string|null}[]};
const batchPreview=ref<DeadlinePreview|null>(null);
const changedCount=computed(()=>batchPreview.value?.changed_count??batchPreview.value?.items.length??0);
const batchReady=computed(()=>checkedApprovals.value.length>0&&(batchMode.value==='clear'||!!batchDay.value)
 &&(batchMode.value==='fill'||!!batchReason.value.trim()));
let batchRevision=0;
watch([checkedApprovals,batchDay,batchReason,scheduledAction],()=>{
 batchRevision++;batchPreview.value=null;
},{flush:'sync'});
watch(scheduledAction,()=>{batchReason.value='';batchDay.value=''},{flush:'sync'});
function clearBatch(){
 checkedApprovals.value=[];batchDay.value='';batchReason.value='';scheduledAction.value='adjust';batchPreview.value=null;
}
watch(flowQuery,clearBatch,{flush:'sync'});
function selectableDeadline(row:any){
 return row.kind==='document'&&row.deadline_version!=null&&Boolean(row.current_due_on)===(batchMode.value!=='fill');
}
function selectedDeadlineRefs(){
 return data.value.items.filter((row:any)=>selectableDeadline(row)&&checkedApprovals.value.includes(row.approval_id))
  .map((row:any)=>({id:row.approval_id,stage:row.status,snapshot_hash:row.snapshot_hash,
   version:row.deadline_version,assignment_version:row.assignment_version}));
}
async function handleDeadlineBatch(confirm:boolean){
 if(!batchAvailable.value||busy.value||!batchReady.value)return;
 const refs=selectedDeadlineRefs();
 if(refs.length!==checkedApprovals.value.length)return;
 const token=batchPreview.value?.token;
 if(confirm&&(!token||!changedCount.value))return;
 const ticket=generation,signature=flowQuery();
 const revision=batchRevision;
 const current=()=>active&&ticket===generation&&flowQuery()===signature;
 busy.value=true;error.value='';notice.value='';
 try{
  if(!confirm){
   batchPreview.value=null;
   const payload:{items:typeof refs,due_on?:string,mode?:'adjust'|'clear',reason?:string}={items:refs};
   if(batchMode.value!=='clear')payload.due_on=batchDay.value;
   if(batchMode.value!=='fill'){
    payload.mode=batchMode.value;payload.reason=batchReason.value.trim();
   }
   const preview=await props.api('approvals/deadlines/batch/preview',payload);
   if(current()&&revision===batchRevision)batchPreview.value=preview;
  }else{
   const result=await props.api('approvals/deadlines/batch/commit',{token});
   if(!current())return;
   notice.value='已'+batchVerb.value+' '+result.updated+' 条审批的当前环节办理期限';
   page.value=1;await load();
  }
 }catch(e:any){
  if(!current())return;
  await load();
  if(active&&generation===ticket+1&&!error.value)error.value=e.message;
 }finally{if(current())busy.value=false}
}
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
const duration=(seconds:number)=>seconds<3600?Math.max(1,Math.floor(seconds/60))+' 分钟':seconds<86400?Math.floor(seconds/3600)+' 小时':Math.floor(seconds/86400)+' 天 '+Math.floor(seconds%86400/3600)+' 小时';
onBeforeUnmount(()=>{active=false;generation++;controller?.abort();data.value={items:[]};selected.value=null;comment.value=''});
async function load(){
 clearBatch();
 const ticket=++generation,signature=flowQuery();
 if(!mailbox.value&&appliedQuery.value&&signature!==appliedQuery.value){
  data.value={...data.value,items:[],total:0};selected.value=null;comment.value='';
 }
 controller?.abort();controller=new AbortController();busy.value=true;error.value='';appliedQuery.value='';
 const params=new URLSearchParams(mailbox.value?'':signature);
 params.set('page',String(page.value));
 let path='flows';
 if(mailbox.value){path+='/reminders';params.set('box',view.value);params.set('unread',unreadOnly.value?'1':'0');if(reminderKind.value)params.set('kind',reminderKind.value)}
 try{const response=await props.api(path+'?'+params,undefined,undefined,controller.signal);if(active&&ticket===generation){
  if(selected.value&&!response.items.some((row:any)=>row.kind===selected.value.kind&&row.id===selected.value.id&&row.status===selected.value.status&&row.snapshot_hash===selected.value.snapshot_hash&&row.assignment_version===selected.value.assignment_version)){selected.value=null;comment.value='';notice.value='流程已变化，已收起原催办表单，请重新核对当前节点'}
  data.value=response;if(!mailbox.value)appliedQuery.value=signature;
 }}
 catch(e:any){if(active&&ticket===generation){data.value={items:[],labels:{},total:0,page_size:30};selected.value=null;comment.value='';error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function exportRegister(){
 if(!canExport.value)return;
 const signature=appliedQuery.value,ticket=generation,identity=props.user.id;busy.value=true;error.value='';notice.value='';
 const current=()=>active&&ticket===generation&&props.user.id===identity&&!mailbox.value&&flowQuery()===signature;
 try{await props.download!('flows/export?'+signature,'approval-register.csv',undefined,current);if(current())notice.value='已导出当前筛选范围的全部审批台账'}
 catch(e:any){if(current()){error.value=e.message;data.value={items:[],labels:{},total:0,page_size:30};appliedQuery.value='';selected.value=null;comment.value=''}}
 finally{if(active&&ticket===generation)busy.value=false}
}
function switchView(next:string){view.value=next;if(next==='assigned')status.value='active';page.value=1;selected.value=null;comment.value='';notice.value='';data.value={items:[],labels:{},total:0,page_size:30};void load()}
watch(()=>props.initialView,value=>{if(value&&value!==view.value)switchView(value)});
async function filter(){page.value=1;await load()}
async function changeKind(){
 if(flowKind.value!=='document'){due.value='';sort.value='stage'}
 await filter();
}
async function changeDrawingOptions(){
 if(due.value||sort.value!=='stage')flowKind.value='document';
 await filter();
}
async function selectDeadline(key:typeof deadlineChoices[number]['key']){
 if(busy.value||mailbox.value||queryDirty.value||!data.value.deadline_overview)return;
 due.value=key;
 await changeDrawingOptions();
}
async function transferred(){selected.value=null;comment.value='';notice.value='转办已记录，新处理人可在“待我处理”中接续处理。';await load()}
function prepare(row:any){selected.value=row;recipient.value=String(row.recipients?.[0]?.id||'');comment.value='';requestKey.value=crypto.randomUUID();notice.value='';error.value=''}
function changedDraft(){requestKey.value=crypto.randomUUID()}
async function send(){
 if(busy.value||!selected.value)return;busy.value=true;error.value='';notice.value='';
 const ticket=generation,row=selected.value;const payload={kind:row.kind,id:row.id,stage:row.status,snapshot_hash:row.snapshot_hash,assignment_version:row.assignment_version||0,recipient_id:Number(recipient.value),comment:comment.value,key:requestKey.value};
 try{await props.api('flows/reminders',payload);if(!active||ticket!==generation)return;selected.value=null;comment.value='';notice.value='站内催办已记录；接收人可在“收到的催办”中查看并标记已阅';await load()}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function markRead(row:any){
 await acknowledge('flows/reminders/'+row.id+'/read',{});
}
async function markPageRead(){
 if(!pageUnread.value.length||view.value!=='received')return;
 await acknowledge('flows/reminders/read',{ids:[...pageUnread.value]});
}
async function acknowledge(path:string,payload:any){
 if(busy.value)return;busy.value=true;error.value='';
 const ticket=generation;
 try{await props.api(path,payload);if(!active||ticket!==generation)return;emit('read');notice.value='已标记为已阅；审批结果仍须在固定快照上作出';await load()}
 catch(e:any){if(active&&ticket===generation){error.value=e.message;data.value={items:[],labels:{},total:0,page_size:30};notice.value='未完成标记，请刷新后核对当前权限'}}
 finally{if(active&&ticket===generation)busy.value=false}
}
onMounted(load);
</script>
<template>
 <EnterpriseApprovalPolicy v-if="enterpriseEnabled" :api="api" :user="user" @open="row=>emit('open',row)"/>
<div class="page-title"><div><h1>审批跟踪与催办</h1></div><button :disabled="busy" @click="load">刷新进度</button></div>
<section class="panel flow-center"><div class="tabs"><button v-for="(label,key) in {assigned:'待我处理',started:'我发起的',received:'收到的催办',sent:'我发出的催办'}" :class="{active:view===key}" :disabled="busy" @click="switchView(key)">{{label}}</button></div>
<p v-if="error" class="error">{{error}}</p><p v-if="notice" class="notice">{{notice}}</p>
<form v-if="!mailbox" class="flow-query" @submit.prevent="filter">
  <div class="flow-search"><input v-model="query" :disabled="busy" aria-label="搜索审批" maxlength="100" placeholder="图号、图纸名称或变更标题"><select aria-label="流程状态" v-model="status" :disabled="busy"><option value="active">进行中</option><option v-if="view==='started'" value="all">全部状态</option><option v-for="(label,key) in statusChoices" :value="key">{{label}}</option></select>
   <button class="primary" :disabled="busy">查询</button>
   <button type="button" :disabled="busy" :aria-expanded="moreFilters" @click="moreFilters=!moreFilters">{{moreFilters?'收起筛选':'更多筛选'}}{{filterCount?' · '+filterCount:''}}</button>
   <button type="button" :disabled="!canExport" @click="exportRegister" title="导出当前筛选的全部结果，最多 1000 条。导出时复核权限和流程状态。">导出审批台账 CSV</button>
  </div>
  <div v-show="moreFilters" class="flow-extra"><select v-model="flowKind" :disabled="busy" aria-label="审批流程类型" @change="changeKind"><option value="">全部流程类型</option><option v-for="(label,key) in data.kinds||{}" :value="key">{{label}}</option></select><select v-if="!flowKind||flowKind==='document'" v-model="due" :disabled="busy" aria-label="单图审批办理期限" @change="changeDrawingOptions"><option value="">全部办理期限</option><option v-for="choice in deadlineChoices" :key="choice.key" :value="choice.key">{{choice.label}}</option></select><select v-if="!flowKind||flowKind==='document'" v-model="sort" :disabled="busy" aria-label="单图审批排序" @change="changeDrawingOptions"><option value="stage">环节开始时间顺序</option><option value="due_asc">办理期限从早到晚</option><option value="due_desc">办理期限从晚到早</option></select><select v-model="waitingHours" :disabled="busy" aria-label="本节点等待时间"><option value="0">全部等待时间</option><option value="24">等待至少 1 天</option><option value="72">等待至少 3 天</option><option value="168">等待至少 7 天</option></select>
   <small>选择期限或排序会切换到单图审批。导出全部匹配结果，最多 1000 条，导出时会再次核对权限。</small>
  </div>
  <p v-if="queryDirty" class="notice" role="status">筛选条件已变化，请先查询。</p>
 </form>
 <div v-else class="filters"><select v-model="reminderKind" :disabled="busy" aria-label="催办流程类型" @change="filter"><option value="">全部流程类型</option><option v-for="(label,key) in data.kinds||{}" :value="key">{{label}}</option></select><label class="check"><input v-model="unreadOnly" type="checkbox" :disabled="busy" @change="filter">仅未阅</label><span>当前筛选未阅 {{data.unread||0}} 条</span><button v-if="view==='received'" :disabled="busy||!pageUnread.length" @click="markPageRead">本页标记已阅（{{pageUnread.length}}）</button></div>
<section v-if="!mailbox&&!queryDirty&&data.deadline_overview" class="deadline-overview" aria-label="单图审批期限概览">
 <div class="panel-heading"><h3>单图审批期限概览</h3><small>截至 {{data.statistics_on}}（北京时间）</small></div>
 <div class="deadline-options"><button v-for="choice in deadlineChoices" :key="choice.key" type="button"
  :aria-pressed="due===choice.key" :disabled="busy" @click="selectDeadline(choice.key)">
  <span>{{choice.label}}</span><strong>{{data.deadline_overview[choice.key]}}</strong>
 </button></div>
</section>
<section v-if="batchAvailable&&data.items.some(selectableDeadline)" class="deadline-batch" :aria-label="'批量'+batchVerb+'办理期限'">
 <small v-if="!checkedApprovals.length&&!batchPreview">勾选下方记录可批量{{batchMode==='fill'?'补设':'调整或清除'}}办理期限</small>
  <template v-else>
  <h3>批量{{batchVerb}}办理期限</h3>
 <form class="action-row" @submit.prevent="handleDeadlineBatch(false)">
  <span>本页已勾选 {{checkedApprovals.length}} 条</span>
  <label v-if="batchMode!=='fill'">期限操作 <select v-model="scheduledAction" :disabled="busy">
   <option value="adjust">调整办理期限</option><option value="clear">清除办理期限</option>
  </select></label>
  <label v-if="batchMode!=='clear'">新办理期限 <input v-model="batchDay" type="date" required :min="data.statistics_on" :disabled="busy"></label>
  <label v-if="batchMode!=='fill'">{{batchVerb}}原因 <textarea v-model="batchReason" required maxlength="500" rows="2" :disabled="busy"></textarea></label>
  <button :disabled="busy||!batchReady">预览{{batchVerb}}期限</button>
 </form>
 <template v-if="batchPreview">
  <p v-if="batchMode!=='fill'">{{batchVerb}}原因：{{batchPreview.reason}}</p>
  <div class="deadline-table"><table><caption>{{batchVerb}}期限预览</caption>
   <thead><tr><th scope="col">图号</th><th scope="col">当前环节</th><th v-if="batchMode!=='fill'" scope="col">{{batchMode==='clear'?'将要清除的期限':'原办理期限'}}</th><th v-if="batchMode!=='clear'" scope="col">新办理期限</th></tr></thead>
   <tbody><tr v-for="item in batchPreview.items" :key="item.id">
    <td>{{item.code}}</td><td>{{item.stage_label}}</td><td v-if="batchMode!=='fill'">{{item.old_due_on}}</td>
    <td v-if="batchMode!=='clear'">{{item.due_on}}<small v-if="batchMode==='adjust'&&item.old_due_on===item.due_on">（无需调整）</small></td>
   </tr></tbody>
  </table></div>
  <button type="button" class="primary" :disabled="busy||!checkedApprovals.length||!changedCount" @click="handleDeadlineBatch(true)">确认{{batchVerb}} {{changedCount}} 条</button>
  <button type="button" :disabled="busy" @click="batchPreview=null">取消预览</button>
 </template>
 </template>
</section>
<div v-if="busy&&!data.items.length" class="empty">正在获取有权访问的流程…</div>
<div v-else-if="!data.items.length" class="empty"><h3>当前没有匹配的记录</h3><p>已撤销访问权限的内容不会出现在列表或计数中。</p></div>
<template v-if="!mailbox"><article v-for="row in data.items" :key="row.kind+row.id" class="flow-card"><label v-if="batchAvailable&&selectableDeadline(row)" class="check"><input v-model="checkedApprovals" type="checkbox" :value="row.approval_id" :disabled="busy">勾选 {{row.code}}</label><div class="panel-heading"><strong>{{row.title}}</strong><span class="badge">{{row.status_label}}</span></div><p class="muted">{{row.kind_label||(row.kind==='document'?'图纸审批':'工程配套审批')}}<span v-if="row.code"> · {{row.code}} · {{row.revision}}</span> · 发起于 {{date(row.submitted_at)}}</p><p v-if="['REVIEW','APPROVAL','APPROVED'].includes(row.status)">当前处理人：{{row.assignees.map((person:any)=>person.name+(person.active?'':'（停用）')).join('、')||'暂无可处理人员'}} · 本节点已等待 {{duration(row.waiting_seconds)}}<span v-if="row.current_due_on"> · 办理期限 {{row.current_due_on}}<strong v-if="row.overdue_days>0"> · 已逾期 {{row.overdue_days}} 天</strong></span><span v-else-if="row.due_bucket==='no_due'"> · 未设办理期限</span></p><p v-for="blocker in row.blockers" class="error">{{blocker}}</p><p v-if="row.last_decision">最近意见：{{row.last_decision.actor}} · {{row.last_decision.result==='APPROVE'?'通过':'驳回'}} · {{row.last_decision.comment||'未填写意见'}}</p><div class="action-row"><button :disabled="busy" @click="emit('open',row)">打开本次固定审批</button><button v-if="row.can_remind" :disabled="busy" @click="prepare(row)">站内催办</button></div><form v-if="selected?.kind===row.kind&&selected?.id===row.id" class="extension-form" @submit.prevent="send"><label>当前节点接收人<select v-model="recipient" :disabled="busy" @change="changedDraft"><option v-for="person in row.recipients" :value="String(person.id)">{{person.name}}</option></select></label><label>催办说明<textarea v-model="comment" :disabled="busy" required maxlength="500" @input="changedDraft"></textarea></label><small>同一节点、同一接收人 10 分钟内限一次。催办与已阅均不代表批准。</small><div class="action-row"><button class="primary" :disabled="busy||!recipient||!comment.trim()">发送站内催办</button><button type="button" :disabled="busy" @click="selected=null">取消</button></div></form><ApprovalDeadlineHistory v-if="view==='started'&&row.kind==='document'&&!queryDirty" :key="generation" :api="api" :approval-id="row.approval_id"/>
<FlowHandover v-if="row.can_transfer||row.handover_count" :api="api" :flow="row" :endpoint="row.handover_endpoint" @changed="transferred"/></article></template>
<template v-else><article v-for="row in data.items" :key="row.id" class="flow-card"><div class="panel-heading"><strong>{{row.flow.title}}</strong><span class="badge">{{row.read_at?'已阅':'未阅'}}</span></div><p>{{row.flow.kind_label}} · {{row.sender}} → {{row.recipient}} · {{row.stage_label}} · {{date(row.created_at)}}</p><p class="flow-comment">{{row.comment}}</p><p v-if="!row.current" class="notice">原节点已结束、指派已变更或处理权限已失效；当前状态为“{{row.flow.status_label}}”。</p><p v-if="row.read_at" class="muted">已阅时间 {{date(row.read_at)}}</p><div class="action-row"><button :disabled="busy" @click="emit('open',row.flow)">打开对应固定审批</button><button v-if="row.can_mark_read" :disabled="busy" @click="markRead(row)">标记已阅</button></div></article></template>
<div class="table-foot"><span>共 {{data.total||0}} 项 · 每页 {{data.page_size||30}} 项</span><div><button :disabled="busy||page<=1" @click="page--;load()">上一页</button>{{page}}<button :disabled="busy||page*(data.page_size||30)>=(data.total||0)" @click="page++;load()">下一页</button></div></div>
</section>
</template>
<style scoped>
.flow-center{padding:22px}.flow-card{padding:18px 0;border-bottom:1px solid var(--border,#e2e8f0)}.flow-card:last-of-type{border-bottom:0}.flow-card p{margin:10px 0;overflow-wrap:anywhere}.flow-comment{white-space:pre-wrap}.flow-card .extension-form{margin-top:14px;padding:16px;background:var(--surface-alt,#f8fafc)}.flow-card .panel-heading{gap:16px}.flow-card .panel-heading strong{overflow-wrap:anywhere}.flow-center .tabs{flex-wrap:wrap}.flow-center .filters{flex-wrap:wrap}
.deadline-overview{margin:18px 0}
.deadline-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px}
.deadline-options button{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 14px}
.deadline-options button[aria-pressed="true"]{border-color:currentColor;font-weight:600}
.deadline-batch{margin:18px 0}.deadline-batch .action-row{align-items:center;flex-wrap:wrap}.deadline-table{overflow-x:auto;margin:12px 0}.deadline-table caption{text-align:left;font-weight:600}
 .flow-query{padding-bottom:12px;border-bottom:1px solid #e1e8f0}
 .flow-search,.flow-extra{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
 .flow-query input,.flow-query select{margin:0;min-width:0;width:auto;height:39px;font-size:13px;padding:6px 9px}
 .flow-query input{flex:2 1 185px}
 .flow-extra{margin-top:10px}
 .flow-extra select{flex:1 1 130px}
 .flow-extra small{flex-basis:100%}
 .flow-query button{font-size:13px;min-height:39px;padding:6px 11px}
 .flow-center .deadline-overview,.flow-center .deadline-batch{margin:12px 0 0}
 .deadline-overview h3,.deadline-overview .panel-heading{margin:0}
 .deadline-overview .panel-heading{margin-bottom:8px;gap:6px;align-items:center;flex-wrap:wrap}
 .deadline-overview .deadline-options button{background:#f5f8fb;padding:8px 12px;border-color:#dce4ee}
 .deadline-overview .deadline-options button[aria-pressed=true]{color:#12478d;background:#eaf3ff;border-color:#699ee7}
 @media(max-width:690px){
  .flow-search,.flow-extra{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
  .flow-search input,.flow-extra small{grid-column:1/-1}
  .flow-query button{padding:6px 4px;line-height:1.3}
  .flow-extra select,.flow-search select,.flow-search input{width:100%}
  .deadline-options{grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
  .deadline-overview .deadline-options button{font-size:13px;padding:6px 9px;gap:4px;min-height:38px}
 }
 </style>
