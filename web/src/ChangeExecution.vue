<script setup lang="ts">
import {ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue';
const props=defineProps<{api:any;userId:number;changeId?:string;initialTask?:string;disabled?:boolean}>();
const emit=defineEmits(['busy','invalid','openChange']);
const context=ref<any>(null),rows=ref<any[]>([]),selected=ref<any>(null),pending=ref(false),error=ref(''),notice=ref('');
const box=ref('assigned'),filterState=ref('active'),overdue=ref(false),page=ref(1),total=ref(0);
const title=ref(''),instructions=ref(''),assignee=ref(''),due=ref(''),text=ref(''),nextAssignee=ref(''),nextDue=ref('');
const states:any={OPEN:'待落实',READY:'待确认',ACCEPTED:'已确认',CANCELLED:'已取消'};
const actions:any={COMMENT:'追加说明',COMPLETE:'提交完成',ACCEPT:'确认落实',REOPEN:'退回重办',CANCEL:'取消任务',ASSIGN:'调整负责人/期限'};
let active=true,generation=0,mutation:any=null,contextIdentity='',selectedIdentity='',needsLoad=true;
const identity=()=>props.userId+':'+(props.changeId||'personal')+':'+(props.initialTask||'');
function reset(){generation++;context.value=null;rows.value=[];selected.value=null;title.value='';instructions.value='';assignee.value='';due.value='';text.value='';nextAssignee.value='';nextDue.value='';error.value='';notice.value='';mutation=null;contextIdentity='';selectedIdentity='';needsLoad=true;page.value=1;total.value=0;box.value='assigned';filterState.value='active';overdue.value=false}
watch(identity,()=>{reset();if(!pending.value)load()},{flush:'sync'});
watch(()=>props.disabled,value=>{if(!value&&needsLoad&&!pending.value)load()});
onBeforeUnmount(()=>{active=false;reset();emit('busy',false)});
async function finish(source:string){
 if(!active)return;pending.value=false;emit('busy',false);
 if(source!==identity())needsLoad=true;
 await nextTick();
 if(active&&needsLoad&&!pending.value&&!props.disabled)await load();
}
async function fetchRows(source:string,ticket:number){
 const path=props.changeId?'engineering/changes/'+props.changeId+'/execution-tasks':'engineering/execution-tasks?'+new URLSearchParams({box:box.value,state:filterState.value,overdue:overdue.value?'1':'',page:String(page.value)});
 const data=await props.api(path);if(!active||ticket!==generation||source!==identity())return;
 if(props.changeId){if(data.change_id!==props.changeId||!data.snapshot_sha256)throw Error('落实依据不匹配，请重新打开变更');context.value=data;contextIdentity=source}
 rows.value=data.items;total.value=data.total??data.items.length;
}
async function load(){
 if(pending.value||props.disabled)return;needsLoad=false;const source=identity(),ticket=++generation;pending.value=true;error.value='';rows.value=[];context.value=null;selected.value=null;contextIdentity='';selectedIdentity='';mutation=null;emit('busy',true);
 try{await fetchRows(source,ticket);if(active&&ticket===generation&&source===identity()&&props.initialTask)await fetchDetail(props.initialTask,source,ticket)}catch(e:any){if(active&&ticket===generation){reset();needsLoad=false;error.value=e.message;emit('invalid',e.message)}}
 finally{await finish(source)}
}
async function filter(){page.value=1;await load()}
async function fetchDetail(target:string,source:string,ticket:number){
 const result=await props.api('engineering/execution-tasks/'+target);if(!active||ticket!==generation||source!==identity())return;
 if(result.id!==target||props.changeId&&result.change_id!==props.changeId)throw Error('落实任务不匹配，请刷新');
 selected.value=result;selectedIdentity=source;nextAssignee.value=String(result.assignee.id);nextDue.value=result.due_on||'';
}
async function open(row:any){
 if(pending.value||props.disabled)return;needsLoad=false;const source=identity(),ticket=++generation,target=row.id;pending.value=true;selected.value=null;text.value='';mutation=null;emit('busy',true);
 try{await fetchDetail(target,source,ticket)}catch(e:any){if(active&&ticket===generation){reset();needsLoad=false;error.value=e.message;emit('invalid',e.message)}}
 finally{await finish(source)}
}
async function commit(path:string,data:any,target?:any){
 if(pending.value||props.disabled)return;
 const source=identity(),ticket=++generation,signature=source+path+JSON.stringify(data);
 if(!mutation||mutation.signature!==signature)mutation={signature,key:crypto.randomUUID()};pending.value=true;error.value='';notice.value='';emit('busy',true);
 try{const result=await props.api(path,{...data,key:mutation.key});if(!active||ticket!==generation||source!==identity())return;
  const expected=target||context.value;
  if(!result.id||!Number.isInteger(result.sequence)||result.snapshot_id!==expected?.snapshot_id||result.snapshot_sha256!==expected?.snapshot_sha256||props.changeId&&result.change_id!==props.changeId||target&&(result.id!==target.id||result.sequence<target.sequence+1))throw Object.assign(Error('落实回执不匹配，请刷新核对'),{status:409});
  selected.value=result;selectedIdentity=source;nextAssignee.value=String(result.assignee.id);nextDue.value=result.due_on||'';mutation=null;text.value='';title.value='';instructions.value='';assignee.value='';due.value='';notice.value='落实记录已保存；图纸与问题状态由原流程处理。';
  await fetchRows(source,ticket);
 }catch(e:any){if(active&&ticket===generation){error.value='尚未确认结果，可按原内容重试或刷新核对。'+e.message;if(e.status>=400){reset();needsLoad=false;error.value=e.message;emit('invalid',e.message)}}}
 finally{await finish(source)}
}
async function create(){
 if(!context.value?.can_create||contextIdentity!==identity()||!props.changeId||!title.value.trim()||!instructions.value.trim()||!assignee.value)return;
 if(!context.value.assignees.some((row:any)=>row.id===Number(assignee.value)))return;
 await commit('engineering/changes/'+props.changeId+'/execution-tasks',{snapshot_id:context.value.snapshot_id,snapshot_sha256:context.value.snapshot_sha256,title:title.value,instructions:instructions.value,assignee_id:Number(assignee.value),due_on:due.value||null});
}
async function act(action:string){
 const target=selected.value;if(!target||selectedIdentity!==identity()||!target.actions?.[action.toLowerCase()]||!text.value.trim())return;
 const data:any={sequence:target.sequence,action,text:text.value};
 if(action==='ASSIGN'){
  if(!target.assignees.some((row:any)=>row.id===Number(nextAssignee.value)))return;
  data.assignee_id=Number(nextAssignee.value);data.due_on=nextDue.value||null;
 }
 await commit('engineering/execution-tasks/'+target.id,data,{id:target.id,sequence:target.sequence,snapshot_id:target.snapshot_id,snapshot_sha256:target.snapshot_sha256});
}
function openChange(row:any){if(!pending.value&&!props.disabled)emit('openChange',row.change_id)}
async function exportCSV(){
 if(pending.value||props.disabled)return;needsLoad=false;
 const source=identity(),ticket=++generation;
 const query=props.changeId?new URLSearchParams({change_id:props.changeId}):new URLSearchParams({box:box.value,state:filterState.value,overdue:overdue.value?'1':''});
 const signature=query.toString();pending.value=true;error.value='';emit('busy',true);
 try{const response=await fetch('/api/engineering/execution-tasks/export?'+signature,{credentials:'same-origin',cache:'no-store'});
  if(!response.ok){let detail:any={};try{detail=await response.json()}catch{}throw Object.assign(Error(detail.error||'台账导出失败，请刷新后重试'),{status:response.status})}
  if(!response.headers.get('content-type')?.startsWith('text/csv'))throw Object.assign(Error('台账响应格式无效'),{status:409});
  const blob=await response.blob();if(!active||ticket!==generation||source!==identity())return;
  const current=props.changeId?new URLSearchParams({change_id:props.changeId}):new URLSearchParams({box:box.value,state:filterState.value,overdue:overdue.value?'1':''});
  if(current.toString()!==signature)return;
  const url=URL.createObjectURL(blob),anchor=document.createElement('a');
  try{anchor.href=url;anchor.download='change-execution-register.csv';document.body.appendChild(anchor);anchor.click()}finally{anchor.remove();URL.revokeObjectURL(url)}
  notice.value='已导出当前条件的完整落实台账。';
 }catch(e:any){if(active&&ticket===generation){reset();needsLoad=false;error.value=e.message;emit('invalid',e.message)}}
 finally{await finish(source)}
}
onMounted(load);
</script>
<template><section class="change-execution-panel panel">
 <div class="execution-heading"><div><h3>{{changeId?'变更落实任务':'我的落实任务'}}</h3><p>负责人提交完成后，由有权文控独立确认。任务不替代发布、问题关闭或生产放行。</p></div><div class="execution-actions"><button :disabled="pending||disabled" @click="load">刷新落实任务</button><button :disabled="pending||disabled" @click="exportCSV">导出当前条件 CSV</button></div></div>
 <div v-if="!changeId" class="execution-filters"><label>范围<select v-model="box" :disabled="pending||disabled" @change="filter"><option value="assigned">我负责的</option><option value="created">我发起的</option><option value="all">有权查看的</option></select></label><label>状态<select v-model="filterState" :disabled="pending||disabled" @change="filter"><option value="active">未结束</option><option value="">全部</option><option v-for="(label,key) in states" :key="key" :value="key">{{label}}</option></select></label><label class="execution-check"><input type="checkbox" v-model="overdue" :disabled="pending||disabled" @change="filter">仅逾期</label></div>
 <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice">{{notice}}</p>
 <p v-if="context&&!context.source_current" class="notice">固定依据已被替代或作废，不能新建、提交完成或确认；原任务和说明仍保留，请核对后取消或另行处理。</p>
 <div class="execution-list"><div class="execution-row" v-for="row in rows" :key="row.id"><div><strong>{{row.title}}</strong><p>{{states[row.state]}} · {{row.assignee.name}} · {{row.due_on||'未设期限'}} <strong v-if="row.overdue">已逾期</strong></p><small>{{row.change_title}} · {{row.source_current?'依据仍为当前正式内容':'依据已替代/作废'}}</small></div><button :disabled="pending||disabled" @click="open(row)">办理 / 查看记录</button></div><p v-if="!rows.length&&!pending">当前条件下没有可查看的落实任务。</p></div>
 <div v-if="!changeId" class="execution-pagination"><span>共 {{total}} 条</span><button :disabled="pending||disabled||page<=1" @click="page--;load()">上一页</button><span>{{page}}</span><button :disabled="pending||disabled||page*25>=total" @click="page++;load()">下一页</button></div>
 <details v-if="context?.can_create" class="execution-create"><summary>新建落实任务</summary><p>固定绑定本次发布快照，每个快照累计最多 {{context.limit}} 个任务；按已有整套权限选择其他技术人员。</p><label>任务标题<input v-model="title" maxlength="160" :disabled="pending||disabled"></label><label>落实要求<textarea v-model="instructions" maxlength="2000" :disabled="pending||disabled"></textarea></label><div class="execution-filters"><label>负责人<select v-model="assignee" :disabled="pending||disabled"><option value="">请选择</option><option v-for="row in context.assignees" :key="row.id" :value="String(row.id)">{{row.name}}</option></select></label><label>办理期限<input type="date" v-model="due" :disabled="pending||disabled"></label></div><button class="primary" :disabled="pending||disabled||!title.trim()||!instructions.trim()||!assignee" @click="create">确认创建落实任务</button></details>
 <section v-if="selected" class="execution-detail"><div class="execution-heading"><h3>{{selected.title}}</h3><button :disabled="pending||disabled" @click="selected=null;text=''">收起办理</button></div><p class="execution-text">{{selected.instructions}}</p><p>{{states[selected.state]}} · {{selected.assignee.name}} · {{selected.due_on||'未设期限'}} · 第 {{selected.sequence}} 次记录</p><p v-if="!selected.source_current" class="notice">依据已被替代或作废，提交完成和确认已停止。</p><button :disabled="pending||disabled" @click="openChange(selected)">打开固定来源变更</button><details><summary>固定快照标识</summary><p>{{selected.snapshot_id}}</p><p>{{selected.snapshot_sha256}}</p></details>
  <ol class="execution-history"><li v-for="event in selected.events" :key="event.id"><strong>{{actions[event.action]}} · {{states[event.state]}}</strong><small>{{event.actor.name}} · {{event.created_at}} · 负责人 {{event.assignee.name}} · {{event.due_on||'未设期限'}}</small><p class="execution-text">{{event.text}}</p></li></ol>
  <template v-if="Object.values(selected.actions).some(Boolean)"><label>办理说明<textarea v-model="text" maxlength="2000" :disabled="pending||disabled" placeholder="说明实际落实情况、依据或退回/取消原因。"></textarea></label>
   <div class="execution-filters" v-if="selected.actions.assign"><label>调整负责人<select v-model="nextAssignee" :disabled="pending||disabled"><option v-for="row in selected.assignees" :key="row.id" :value="String(row.id)">{{row.name}}</option></select></label><label>调整期限<input type="date" v-model="nextDue" :disabled="pending||disabled"></label></div>
   <div class="execution-actions"><button v-for="(label,action) in actions" v-show="selected.actions[String(action).toLowerCase()]" :key="action" :disabled="pending||disabled||!text.trim()" @click="act(String(action))">{{label}}</button></div>
  </template>
 </section>
</section></template>
<style scoped>
.change-execution-panel{padding:20px;margin:18px 0;min-width:0}.execution-heading,.execution-row{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}.execution-heading h3{margin:0}.execution-filters{display:flex;align-items:end;flex-wrap:wrap;gap:14px;margin:16px 0}.execution-filters label,.execution-detail>label,.execution-create>label{display:flex;flex-direction:column;gap:7px}.execution-filters .execution-check{flex-direction:row;align-items:center;min-height:40px}.execution-list{margin:16px 0}.execution-row{padding:15px 0;border-top:1px solid #dce5ef}.execution-row p{margin:6px 0}.execution-row small,.execution-history small{display:block;color:#607286}.execution-create,.execution-detail{padding:16px;border:1px solid #dce5ef;border-radius:9px;margin-top:18px}.execution-create>label{margin:14px 0}.execution-detail>label{margin-top:16px}.execution-detail p,.execution-row div{overflow-wrap:anywhere}.execution-text{white-space:pre-wrap}.execution-actions,.execution-pagination{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:16px}.execution-history{padding-left:22px}.execution-history li{padding:13px 0;border-bottom:1px solid #e5ebf2}.change-execution-panel textarea{width:100%;min-height:90px;box-sizing:border-box}.execution-create input,.execution-create select{max-width:100%;box-sizing:border-box}.execution-filters input,.execution-filters select{min-height:40px}.execution-check input{min-height:initial}@media(max-width:700px){.change-execution-panel{padding:14px}.execution-filters{align-items:stretch}.execution-filters label{flex:1 1 180px}.execution-filters select,.execution-filters input{width:100%}.execution-check input{width:auto}.execution-detail,.execution-create{padding:13px}}
</style>
