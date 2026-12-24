<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
import IssueEvidence from './IssueEvidence.vue';
import IssueBatchAssign from './IssueBatchAssign.vue';
import IssueSavedFilters from './IssueSavedFilters.vue';
import IssueListView from './IssueListView.vue';
import IssueChangeLinks from './IssueChangeLinks.vue';
import IssueChangeDrafts from './IssueChangeDrafts.vue';
const batchRows=ref<any[]>([]),batchOpen=ref(false);
function resetBatch(){batchRows.value=[];batchOpen.value=false}
function toggleBatch(row:any){if(busy.value||loading.value||exporting.value||batchOpen.value||filtersDirty.value||!row.actions?.assign)return;batchRows.value=batchRows.value.some(value=>value.id===row.id)?batchRows.value.filter(value=>value.id!==row.id):[...batchRows.value,row]}
function selectBatchPage(){if(busy.value||loading.value||exporting.value||batchOpen.value||filtersDirty.value)return;batchRows.value=rows.value.filter(row=>row.actions?.assign)}
function openBatch(){if(!batchRows.value.length||filtersDirty.value||busy.value||loading.value||exporting.value)return;close();batchOpen.value=true}
async function batchChanged(){resetBatch();await load()}
import IssuePlacementView from './IssuePlacementView.vue';
const placementOpen=ref(false);
const emit=defineEmits(['document','change']);
const props=defineProps<{api:any,user:any,initialId?:string,initialSequence?:number,download?:any}>();
const rows=ref<any[]>([]),total=ref(0),page=ref(1),selected=ref<any>(null),busy=ref(false),loading=ref(false),error=ref('');
const box=ref(props.user.role==='production'?'created':'assigned'),state=ref('active'),priority=ref(''),overdue=ref(false);
const sort=ref('newest'),dueWindow=ref('');
 const advanced=ref(false);
const sortLabels:any={newest:'最新反馈优先',oldest:'最早反馈优先',due_asc:'期限由近到远',due_desc:'期限由远到近',priority:'优先处理在前',updated_desc:'最近处理优先',updated_asc:'最久未处理在前'};
const summary=ref<any>(null),q=ref(''),assigneeFilter=ref(''),createdFrom=ref(''),createdTo=ref(''),appliedFilters=ref(''),exporting=ref(false);
const additionalFilters=computed(()=>[priority.value,overdue.value,dueWindow.value,sort.value!=='newest',createdFrom.value,createdTo.value,assigneeFilter.value].filter(Boolean).length);
 function parameters(){return new URLSearchParams({box:box.value,state:state.value,priority:priority.value,overdue:overdue.value?'1':'',q:q.value,assignee_id:assigneeFilter.value,created_from:createdFrom.value,created_to:createdTo.value,sort:sort.value,due_window:dueWindow.value})}
const filtersDirty=computed(()=>parameters().toString()!==appliedFilters.value);
const text=ref(''),assignee=ref(''),due=ref('');let active=true,listGeneration=0,detailGeneration=0;
let pendingMutation:any=null;
let pendingWatch:any=null;const watchRetry=ref(false);
async function toggleWatch(){
 if(busy.value||exporting.value||batchOpen.value||!selected.value?.watch)return;
 const target=selected.value.id,ticket=detailGeneration,current=selected.value.watch;
 if(!pendingWatch||pendingWatch.target!==target)pendingWatch={target,payload:current.watching?{enabled:false,watch_id:current.watch_id}:{enabled:true,key:crypto.randomUUID(),last_watch_id:current.last_watch_id??null}};
 busy.value=true;error.value='';
 try{const result=await props.api('drawing-issues/'+target+'/watch',pendingWatch.payload);
  if(!active||ticket!==detailGeneration)return;
  if(result.issue_id!==target||typeof result.watching!=='boolean'||(result.watching&&!result.watch_id))throw Error('关注回执与当前问题不一致');
  selected.value={...selected.value,watch:result};pendingWatch=null;watchRetry.value=false;await load();
 }catch(e:any){if(active&&ticket===detailGeneration){watchRetry.value=true;error.value='关注操作尚未确认，可重试此次操作或刷新详情核对。'+e.message}}
 finally{if(active)busy.value=false}
}
const basis=ref<any>(null),basisRequested=ref(false),basisLoading=ref(false),basisError=ref('');let basisGeneration=0;
function resetBasis(){placementOpen.value=false;basisGeneration++;basis.value=null;basisRequested.value=false;basisLoading.value=false;basisError.value=''}
async function loadBasis(){
 if(!selected.value?.actions.resolve||busy.value||exporting.value||basisLoading.value)return;const target=selected.value.id,sequence=selected.value.sequence,ticket=++basisGeneration;basisRequested.value=true;basisLoading.value=true;basis.value=null;basisError.value='';
 try{const value=await props.api('drawing-issues/'+target+'/resolution-option');if(!active||ticket!==basisGeneration)return;
  if(value.issue_id!==target||value.sequence!==sequence||!value.release?.release_id||!value.release?.snapshot_sha256)throw Error('问题或正式版已变化，请刷新详情重新核对');basis.value=value.release;
 }catch(e:any){if(active&&ticket===basisGeneration)basisError.value=e.message}finally{if(active&&ticket===basisGeneration)basisLoading.value=false}
}
function openBasis(entry:any){if(busy.value||exporting.value||!entry.resolution?.can_open)return;emit('document',{document_id:entry.resolution.document_id,iteration_id:entry.resolution.iteration_id})}
function changeBasis(value:any){if(!selected.value||value.issue_id!==selected.value.id||value.sequence!==selected.value.sequence||!selected.value.actions.resolve)return;resetBasis();basisRequested.value=true;basis.value=value.release}
function changeFailed(message:string){close();error.value=message}
const targetSequence=computed(()=>selected.value?.id===props.initialId?props.initialSequence:undefined);
const states:any={OPEN:'待处理',IN_PROGRESS:'处理中',RESOLVED:'待确认',CLOSED:'已关闭'};
const actions:any={COMMENT:'补充说明',ASSIGN:'调整负责人 / 期限',START:'开始处理',RESOLVE:'提交处理结果',CLOSE:'确认关闭',REOPEN:'重新打开'};
async function load(){resetBatch();const ticket=++listGeneration,params=parameters(),signature=params.toString();params.set('page',String(page.value));loading.value=true;error.value='';rows.value=[];summary.value=null;total.value=0;
 try{const data=await props.api('drawing-issues?'+params);
  if(active&&ticket===listGeneration){rows.value=data.items;total.value=data.total;summary.value=data.summary||null;appliedFilters.value=signature}
 }catch(e:any){if(active&&ticket===listGeneration){total.value=0;detailGeneration++;selected.value=null;resetBasis();error.value=e.message}}finally{if(active&&ticket===listGeneration)loading.value=false}
}
async function open(id:string){resetBasis();pendingWatch=null;watchRetry.value=false;const ticket=++detailGeneration;selected.value=null;text.value='';assignee.value='';due.value='';pendingMutation=null;error.value='';
 try{const data=await props.api('drawing-issues/'+id);if(!active||ticket!==detailGeneration)return;
  if(data.id!==id)throw Error('问题定位已变化，请重新打开');selected.value=data;assignee.value=String(data.assignee.id);due.value=data.due_date||'';
 }catch(e:any){if(active&&ticket===detailGeneration)error.value=e.message}
}
async function command(action:string){if(busy.value||!selected.value)return;
 if(action==='RESOLVE'&&basisRequested.value&&(!basis.value||basisLoading.value))return;
 if(action==='CLOSE'&&selected.value.resolution_needs_update)return;
 const target=selected.value.id,ticket=detailGeneration;
 const payload:any={action,sequence:selected.value.sequence,text:text.value};if(action==='ASSIGN'){payload.assignee_id=Number(assignee.value);payload.due_date=due.value||null}
 if(action==='RESOLVE'&&basisRequested.value)payload.resolution={release_id:basis.value.release_id,snapshot_sha256:basis.value.snapshot_sha256};
 const signature=target+JSON.stringify(payload);
 if(!pendingMutation||pendingMutation.signature!==signature)pendingMutation={signature,key:crypto.randomUUID()};
 busy.value=true;error.value='';
 try{const value=await props.api('drawing-issues/'+target+'/events',{...payload,key:pendingMutation.key});
  if(!active||ticket!==detailGeneration)return;if(value.id!==target)throw Error('处理结果与当前问题不一致，请重新核对');selected.value=value;resetBasis();pendingWatch=null;watchRetry.value=false;text.value='';pendingMutation=null;assignee.value=String(value.assignee.id);due.value=value.due_date||'';await load();
 }catch(e:any){if(active&&ticket===detailGeneration){selected.value=null;resetBasis();pendingMutation=null;error.value=e.message}}finally{if(active)busy.value=false}
}
async function evidenceChanged(value:any){if(!selected.value||value.id!==selected.value.id)return;selected.value=value;resetBasis();pendingWatch=null;watchRetry.value=false;text.value='';pendingMutation=null;assignee.value=String(value.assignee.id);due.value=value.due_date||'';await load()}
async function filter(){page.value=1;await load()}
async function deadlineFilter(){if(busy.value||exporting.value||batchOpen.value)return;overdue.value=false;await filter()}
async function overdueFilter(){if(busy.value||exporting.value||batchOpen.value)return;dueWindow.value='';await filter()}
async function deadlineQuick(value:string){if(busy.value||exporting.value||batchOpen.value)return;state.value='active';overdue.value=value==='overdue';dueWindow.value=value==='overdue'?'':value;sort.value='due_asc';await filter()}
async function applySavedFilter(value:any){
 if(busy.value||loading.value||exporting.value||batchOpen.value)return;
 sort.value=value.sort??'newest';dueWindow.value=value.due_window??'';
 box.value=value.box??'all';state.value=value.state??'active';priority.value=value.priority??'';overdue.value=value.overdue==='1';
 q.value=value.q??'';assigneeFilter.value=value.assignee_id??'';createdFrom.value=value.created_from??'';createdTo.value=value.created_to??'';
 await filter();
}
async function quickFilter(kind:string){
 const choices:any={assigned:{box:'assigned',state:'active'},confirm:{box:'created',state:'RESOLVED'},watched:{box:'watched',state:'active',overdue:'1'}};
 if(choices[kind])await applySavedFilter(choices[kind]);
}
async function selectAssignee(id:string){if(busy.value||exporting.value)return;assigneeFilter.value=id;await filter()}
async function exportReport(){if(!props.download||busy.value||loading.value||exporting.value||filtersDirty.value)return;
 exporting.value=true;error.value='';const params=parameters().toString();
 try{await props.download('drawing-issues/export?'+params,'drawing-issues.csv')}
 catch(e:any){if(active)error.value=e.message}finally{if(active)exporting.value=false}
}
async function exportDetail(){
 if(!props.download||busy.value||loading.value||exporting.value||batchOpen.value||!selected.value?.can_export_report)return;
 const target={id:selected.value.id,sequence:selected.value.sequence},ticket=detailGeneration;
 exporting.value=true;error.value='';
 try{await props.download('drawing-issues/'+target.id+'/report?sequence='+target.sequence,'issue-'+target.id+'.pdf')}
 catch(e:any){if(active&&ticket===detailGeneration)error.value=e.message}
 finally{if(active)exporting.value=false}
}
function close(){resetBasis();detailGeneration++;selected.value=null;pendingMutation=null;pendingWatch=null;watchRetry.value=false;text.value=''}
watch(()=>props.initialId,id=>{if(id)open(id)});onMounted(()=>{load();if(props.initialId)open(props.initialId)});
watch(()=>parameters().toString(),resetBatch);
onBeforeUnmount(()=>{resetBatch();resetBasis();active=false;listGeneration++;detailGeneration++;selected.value=null;rows.value=[];summary.value=null});
</script>
<template><section class="issue-center"><div class="page-title"><div><h1>图纸问题反馈</h1></div><button :disabled="loading||busy||exporting||batchOpen" @click="load();selected&&open(selected.id)">刷新</button></div><p v-if="error" class="error notice" role="alert">{{error}}</p><section class="panel issue-toolbar">
  <form @submit.prevent="filter">
   <fieldset :disabled="busy||exporting||batchOpen">
    <div class="issue-query"><label>查看范围<select v-model="box" :disabled="busy||exporting||batchOpen" @change="filter"><option value="assigned">我负责的</option><option value="created">我反馈的</option><option value="watched">我关注的</option><option value="all">授权范围内</option></select></label><label>状态<select v-model="state" :disabled="busy||exporting||batchOpen" @change="filter"><option value="active">未关闭</option><option value="">全部状态</option><option v-for="(label,key) in states" :value="key">{{label}}</option></select></label><label>关键词<input v-model="q" maxlength="160" placeholder="问题标题、描述或图号"></label>
     <button class="primary" :disabled="loading">应用筛选</button>
     <button type="button" :aria-expanded="advanced" @click="advanced=!advanced">{{advanced?'收起筛选':'更多筛选'}}{{additionalFilters?' · '+additionalFilters:''}}</button>
    </div>
    <div v-show="advanced" class="issue-more"><label>优先级<select v-model="priority" :disabled="busy||exporting||batchOpen" @change="filter"><option value="">全部</option><option value="HIGH">优先处理</option><option value="NORMAL">一般</option></select></label><label class="checkbox"><input v-model="overdue" type="checkbox" :disabled="busy||exporting||batchOpen" @change="overdueFilter">仅看逾期</label><label>期限范围<select v-model="dueWindow" :disabled="busy||exporting||batchOpen" @change="deadlineFilter"><option value="">全部期限</option><option value="today">今天到期</option><option value="next7">未来 7 天到期（不含今天）</option><option value="no_due">未指定期限</option></select></label><label>排列顺序<select v-model="sort" :disabled="busy||exporting||batchOpen" @change="filter"><option v-for="(label,key) in sortLabels" :key="key" :value="key">{{label}}</option></select></label><label>反馈日期从<input v-model="createdFrom" type="date"></label><label>至<input v-model="createdTo" type="date"></label><button v-if="download" type="button" :disabled="loading||filtersDirty||!total||total>1000" @click="exportReport">{{exporting?'正在导出…':'导出筛选台账（全部页）'}}</button>
     <small>导出全部匹配记录，最多 1000 条。导出前再次核对图纸下载权限。最近处理包括回复和图片说明。</small>
    </div>
    <button v-if="assigneeFilter" type="button" @click="selectAssignee('')">清除负责人筛选</button>
   </fieldset>
   <p v-if="filtersDirty" class="notice">筛选条件已变化，应用筛选后可查看汇总或导出。</p>
  </form>
  <div class="issue-saved">
   <details class="issue-presets"><summary>快捷筛选</summary><div class="actions"><button :disabled="loading||busy||exporting||batchOpen" @click="quickFilter('assigned')">我负责的未关闭问题</button><button :disabled="loading||busy||exporting||batchOpen" @click="quickFilter('confirm')">我反馈的待确认问题</button><button :disabled="loading||busy||exporting||batchOpen" @click="quickFilter('watched')">我关注的逾期问题</button></div></details>
   <details class="issue-personal"><summary>个人常用筛选与保存</summary><IssueSavedFilters :api="api" :parameters="parameters().toString()" :disabled="loading||busy||exporting||batchOpen" @busy="busy=$event" @apply="applySavedFilter"/></details>
  </div>
 </section>
 <details v-if="summary&&!filtersDirty" class="panel issue-overview">
  <summary>问题概览 · {{total}} 条 <span>逾期 {{summary.overdue}}　今天到期 {{summary.due_today}}</span></summary>
  <div class="panel-heading"><h2>当前筛选概览 · 全部页</h2><small>更新于 {{new Date(summary.as_of).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}</small></div><div class="issue-metrics"><button v-for="(label,key) in states" :key="key" :disabled="busy||exporting||batchOpen" @click="state=String(key);filter()"><span>{{label}}</span><strong>{{summary[key]||0}}</strong></button><button :disabled="busy||exporting||batchOpen" @click="deadlineQuick('overdue')"><span>已逾期</span><strong>{{summary.overdue}}</strong></button><button :disabled="busy||exporting||batchOpen" @click="deadlineQuick('today')"><span>今天到期</span><strong>{{summary.due_today}}</strong></button><button :disabled="busy||exporting||batchOpen" @click="deadlineQuick('next7')"><span>未来 7 天到期</span><strong>{{summary.due_soon}}</strong></button><button :disabled="busy||exporting||batchOpen" @click="deadlineQuick('no_due')"><span>未指定期限</span><strong>{{summary.no_due}}</strong></button><div><span>优先且未关闭</span><strong>{{summary.high_active}}</strong></div></div><p class="muted">期限范围按北京时间计算，仅包括未关闭问题。未来 7 天不含今天；期限排序时，未指定期限的记录始终在末尾。</p><details v-if="summary.assignees?.length"><summary>负责人汇总（最多 10 人，按未关闭数量排序）</summary><div class="issue-table-region" tabindex="0" role="region" aria-label="负责人汇总，可左右滚动"><table><thead><tr><th>负责人</th><th>当前筛选总数</th><th>未关闭</th><th>逾期</th><th></th></tr></thead><tbody><tr v-for="person in summary.assignees" :key="person.id"><td>{{person.name}}<small v-if="!person.active_account" class="error">账号已停用</small></td><td>{{person.total}}</td><td>{{person.active}}</td><td>{{person.overdue}}</td><td><button :disabled="busy||exporting||batchOpen" @click="selectAssignee(String(person.id))">查看此人问题</button></td></tr></tbody></table></div></details></details>
<IssueBatchAssign v-if="batchOpen" :api="api" :items="batchRows" @close="resetBatch" @changed="batchChanged"/><section class="panel issue-list-panel"><div class="actions" v-if="rows.some(row=>row.actions?.assign)"><button :disabled="loading||busy||exporting||batchOpen||filtersDirty" @click="selectBatchPage">选择本页可调整问题</button><template v-if="batchRows.length"><button :disabled="!batchRows.length||batchOpen" @click="resetBatch">清除选择</button><button :disabled="!batchRows.length||loading||busy||exporting||batchOpen||filtersDirty" @click="openBatch">批量调整负责人 / 期限（{{batchRows.length}}）</button><small>仅本页所选，换页或重新筛选后清空。</small></template></div><IssueListView :user-id="user.id" :rows="rows" :selected-ids="batchRows.map(row=>row.id)" :loading="loading" :disabled="busy||exporting||batchOpen" :selection-disabled="filtersDirty" @select="toggleBatch" @open="open"/><div class="actions"><button :disabled="loading||busy||exporting||batchOpen||page<=1" @click="page--;load()">上一页</button><span>第 {{page}} 页</span><button :disabled="loading||busy||exporting||batchOpen||page*25>=total" @click="page++;load()">下一页</button></div></section><section v-if="selected" class="panel issue-detail"><div class="panel-heading"><h2>{{selected.title}}</h2><button v-if="download&&selected.can_export_report" :disabled="busy||loading||exporting||batchOpen" @click="exportDetail">{{exporting?'正在导出…':'导出处理报告 PDF'}}</button><button :disabled="busy||exporting||batchOpen" @click="close">关闭详情</button></div><div v-if="selected.watch" class="actions"><button :disabled="busy||exporting||batchOpen" @click="toggleWatch">{{watchRetry?'重试此次关注操作':selected.watch.watching?'取消关注':'关注问题'}}</button><small>主动关注后接收后续站内动态；取消不清除已有消息，反馈人和负责人仍接收职责动态。</small></div><p v-if="targetSequence!==undefined" class="notice">由{{targetSequence===0?'初次反馈':'第 '+targetSequence+' 次处理'}}动态打开；下方操作依据当前问题状态。{{selected.sequence>targetSequence?'已有后续处理，请核对完整记录。':''}}</p><p>{{selected.document_code}} · 反馈修订 {{selected.revision}} · {{states[selected.state]}}</p><p class="notice" v-if="!selected.source_current">反馈依据的正式版已被替代或作废。问题记录保留，生产查图仍受当前正式版规则约束。</p><p class="issue-text">{{selected.description}}</p><p>{{selected.creator.name}} 发起 · {{selected.created_at}}<br>当前负责人：{{selected.assignee.name}} · 期限：{{selected.due_date||'未指定'}}</p><a :href="selected.current_drawing_url" target="_blank" rel="noopener">打开当前正式图纸</a><p class="muted">问题关闭只确认反馈处理结果；图纸修改仍须走原审批发布流程。</p><section v-if="selected.placement" class="issue-placement-card"><strong>反馈图面位置</strong><p>{{selected.placement.path}} · 第 {{selected.placement.page}} 页<small>源文件 SHA-256：{{selected.placement.sha256}}</small></p><button v-if="selected.placement.can_open" :disabled="busy||exporting||batchOpen" @click="placementOpen=!placementOpen">{{placementOpen?'收起定位图纸':'查看反馈位置'}}</button><p v-else class="muted">当前账号不能读取该版图纸；定位记录保留，不自动套用到新版。</p><IssuePlacementView v-if="placementOpen&&selected.placement.can_open" :key="selected.id" :api="api" :issue-id="selected.id"/></section><IssueChangeDrafts :key="selected.id" :api="api" :issue="selected" :user-id="user.id" :disabled="busy||exporting||batchOpen" @busy="busy=$event" @changed="evidenceChanged" @invalid="changeFailed" @open="emit('change',$event)" /><IssueChangeLinks :key="selected.id" :api="api" :issue="selected" :user-id="user.id" :disabled="busy||exporting||batchOpen" @busy="busy=$event" @changed="evidenceChanged" @invalid="changeFailed" @open="emit('change',$event)" @basis="changeBasis"/><IssueEvidence :key="selected.id" :api="api" :issue="selected" :disabled="busy||exporting||batchOpen" @busy="busy=$event" @changed="evidenceChanged"/><ol class="issue-timeline"><li v-for="entry in selected.events" :key="entry.id" :class="{'notice':entry.sequence===targetSequence}"><small v-if="entry.sequence===targetSequence">本条动态对应的处理记录</small><strong>{{actions[entry.action]}} · {{entry.actor.name}}</strong><small>{{entry.created_at}} · {{states[entry.state]}} · 负责人 {{entry.assignee.name}} · {{entry.due_date||'未指定期限'}}</small><p class="issue-text">{{entry.text}}</p><div v-if="entry.resolution" class="notice issue-resolution-card"><strong>处理依据：正式修订 {{entry.resolution.revision}}</strong><small>发布 {{entry.resolution.release_id}}<br>快照摘要 {{entry.resolution.snapshot_sha256}}</small><p>{{entry.resolution.current?'仍为当前正式版':'该依据现已被替代或作废，原关联保留'}}</p><button v-if="entry.resolution.can_open" :disabled="busy||exporting||batchOpen" @click="openBasis(entry)">打开所关联的具体版本</button><p v-else class="muted">当前账号不能读取该版图纸，关联记录不增加文件访问权限。</p></div><small v-else-if="entry.action==='RESOLVE'">此处理结果未关联正式版本，以原文字说明为依据。</small></li></ol><p v-if="selected.resolution_needs_update" class="error notice">待确认结果所关联的正式版已被替代或作废，不能沿用该依据关闭。请重新打开问题，核对并提交新的处理依据。</p><fieldset :disabled="busy||exporting||batchOpen" v-if="Object.values(selected.actions).some(Boolean)"><label>补充或处理说明<textarea v-model="text" maxlength="4000" placeholder="填写处理依据、结果，或说明为何重新打开。"></textarea></label><div v-if="selected.actions.assign" class="issue-form-row"><label>负责人<select v-model="assignee"><option v-for="person in selected.assignees" :key="person.id" :value="String(person.id)">{{person.name}}</option></select></label><label>期限<input v-model="due" type="date"></label></div><div v-if="selected.actions.resolve" class="issue-resolution-form"><p>提交结果时可关联本图当前正式版，记录固定版次和快照摘要。</p><button type="button" :disabled="basisLoading" @click="loadBasis">{{basisLoading?'正在核对正式版…':'关联当前正式版作为处理依据'}}</button><button v-if="basisRequested" type="button" @click="resetBasis">仅使用文字说明</button><p v-if="basisError" class="error">{{basisError}}</p><p v-if="basis">已选择 {{basis.document_code}} · 正式修订 {{basis.revision}}<small>{{basis.snapshot_sha256}}</small>提交后该关联固定保存，仍须由反馈人或文控确认关闭。</p></div><div class="actions"><button v-for="action in ['COMMENT','ASSIGN','START','RESOLVE','CLOSE','REOPEN'].filter(value=>selected.actions[value.toLowerCase()])" :key="action" :disabled="!text.trim()||(action==='ASSIGN'&&!assignee)||(action==='RESOLVE'&&basisRequested&&(!basis||basisLoading))||(action==='CLOSE'&&selected.resolution_needs_update)" @click="command(action)">{{actions[action]}}</button></div></fieldset></section></section></template>
 <style scoped>
 .issue-center .issue-toolbar,.issue-center>.issue-overview{padding:12px 16px;margin-bottom:12px}
 .issue-toolbar fieldset{border:0;padding:0;margin:0;min-inline-size:0}
 .issue-query,.issue-more{display:grid;align-items:end;gap:10px;grid-template-columns:minmax(105px,1fr) minmax(100px,1fr) minmax(170px,2fr) auto auto}
 .issue-query label,.issue-more label{min-width:0;font-size:13px;display:grid;gap:5px;margin:0}
 .issue-toolbar input:not([type=checkbox]),.issue-toolbar select,.issue-toolbar button{width:100%;min-width:0;min-height:39px;font-size:13px;padding:6px 9px;margin:0}
 .issue-toolbar .actions button,.issue-toolbar fieldset>button{width:auto}
 .issue-toolbar fieldset>button{margin-top:10px}
 .issue-more{margin-top:10px;grid-template-columns:repeat(auto-fit,minmax(160px,1fr))}
 .issue-more small{grid-column:1/-1}
 .issue-more .checkbox{display:flex;align-items:center;min-height:39px}
 .issue-saved{display:flex;flex-wrap:wrap;column-gap:20px;margin-top:8px}
 .issue-saved details[open]{flex-basis:100%}
 .issue-saved .actions,.issue-personal[open]>summary{margin:8px 0}
 .issue-toolbar summary,.issue-center>.issue-overview>summary{cursor:pointer;color:#235591;line-height:1.7;font-weight:600}
 .issue-toolbar summary{font-size:13px;line-height:2.2}
 .issue-center>.issue-overview>summary span{float:right;color:#566980;font-size:13px;font-weight:400}
 .issue-center>.issue-overview[open]>summary{margin-bottom:14px}
 @media(max-width:800px){
  .issue-query{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .issue-query label:nth-child(3){grid-column:1/-1}
  .issue-more{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .issue-center .issue-toolbar,.issue-center>.issue-overview{padding:10px 12px}
  .issue-toolbar input:not([type=checkbox]),.issue-toolbar select,.issue-toolbar button{padding:6px}
  .issue-toolbar button{line-height:1.35}
  .issue-saved{column-gap:14px}
 }
 @media(max-width:370px){.issue-center>.issue-overview>summary span{float:none;display:block}}
 </style>
 