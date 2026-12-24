<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,computed} from 'vue';
import DistributionDeadlineEditor from './DistributionDeadlineEditor.vue';
import PaperCopies from './PaperCopies.vue';
import ControlledCopies from './ControlledCopies.vue';
import DistributionExchange from './DistributionExchange.vue';
import CADCandidateActions from './CADCandidateActions.vue';
const props=defineProps<{api:(path:string,data?:any,headers?:Record<string,string>,signal?:AbortSignal)=>Promise<any>,user:any,initialAttachment?:any,initialDistribution?:string,initialTask?:string,initialDrawing?:{document_id:string;release_id:string;create:boolean},download?:(path:string,filename:string,data?:any,current?:()=>boolean)=>Promise<any>}>();
const emit=defineEmits(['void']);
const focusedDistribution=ref(props.initialDistribution||'');
const paperEpoch=ref(0);
let reminderRequest:any=null;
const tab=ref('distributions'),items=ref<any[]>([]),busy=ref(false),error=ref(''),notice=ref(''),editor=ref(false),form=ref<any>({}),copyLink=ref('');
 const comments=ref<Record<string,string>>({});
const copyFor=ref(''),copyPurpose=ref(''),verifyLink=ref(''),copyEpoch=ref(0);
const exchangeSelection=ref<string[]>([]),exchangeSources=ref<string[]>([]);
const exchangeCandidates=computed(()=>items.value.filter(row=>row.can_exchange));
const taskNames:Record<string,string>={stop:'已停用或到期',return:'待我确认回收',receive:'待我签收',paper:'停用后纸本未收回'};
function beginExchange(ids:string[]){
 if(busy.value||editor.value||!ids.length||tab.value!=='distributions'||(!focusedDistribution.value&&distributionDirty.value))return;
 const eligible=new Set(exchangeCandidates.value.map(row=>row.id));
 if(ids.some(id=>!eligible.has(id)))return;
 exchangeSources.value=[...ids];items.value=[];clearComments();clearCopy();error.value='';notice.value='';
 if(typeof window!=='undefined')window.scrollTo(0,0);
}
async function linked(id:string){
 if(busy.value)return;
 exchangeSources.value=[];editor.value=false;focusedDistribution.value=id;
 await run(load);
 if(typeof window!=='undefined')window.scrollTo(0,0)
}
async function finishExchange(){
 exchangeSources.value=[];paperEpoch.value++;
 await run(load)
}
function togglePage(){
 exchangeSelection.value=exchangeSelection.value.length===exchangeCandidates.value.length?[]:exchangeCandidates.value.map(row=>row.id);
}
function clearCopy(){copyLink.value='';copyFor.value='';copyPurpose.value='';verifyLink.value=''}
 const confirmRecall=ref('');
 const extra=ref(false);
 const commentKey=(row:any)=>JSON.stringify([props.user.id,row.id,row.effective_status,row.deadline_stage,row.deadline_version]);
 const commentFor=(row:any)=>comments.value[commentKey(row)]?.trim()||'';
 const actionable=(row:any)=>row.can_receive||row.can_return||row.can_remind||(row.issuer&&row.status==='ACTIVE');
 function distributionNote(row:any,required:string){
  if(tab.value!=='distributions'||!items.value.some(item=>item.id===row.id&&commentKey(item)===commentKey(row)))throw Error('这份分发单已变化，请刷新后重新填写依据');
  const note=commentFor(row);if(!note)throw Error(required);
  return note;
 }
 function clearComments(){comments.value={};confirmRecall.value='';reminderRequest=null}
 
const cadInputs=ref<any[]>([]),erpEnabled=ref(false);
const pinnedRelease=ref('');
const distributionFilters=ref({q:'',relation:'all',state:'',pending:'',due:'',task:props.initialTask||'',
 ...(props.initialDrawing?{document_id:props.initialDrawing.document_id}:{})}),distributionPage=ref(1);
const extraCount=computed(()=>[distributionFilters.value.pending,distributionFilters.value.state,distributionFilters.value.due,distributionFilters.value.task].filter(Boolean).length);
 const distributionCounts=ref<any>({total:0,ACTIVE:0,EXPIRED:0,RECALLED:0,STOPPED:0,pending_receive:0,pending_return:0,overdue:0,today:0,unset:0});
const distributionTotal=ref(0),distributionPages=ref(1);
const appliedDistributionQuery=ref('');
const distributionQuery=()=>new URLSearchParams(distributionFilters.value).toString();
const distributionDirty=computed(()=>distributionQuery()!==appliedDistributionQuery.value);
const distributionStates:any={ACTIVE:'有效分发',EXPIRED:'已到期',STOPPED:'停用待回收',RECALLED:'已发起回收'};
const releaseTerm=ref(''),includePast=ref(false),releaseApplied=ref(''),recipientTerm=ref('');
const releaseQuery=()=>new URLSearchParams({drawing_q:releaseTerm.value.trim(),current:includePast.value?'0':'1'}).toString();
const roleLabels:Record<string,string>={engineer:'研发设计',reviewer:'校对审核',approver:'技术批准',controller:'文控发布',production:'生产查阅',admin:'系统管理',auditor:'审计'};
const users=ref<any[]>([]),releases=ref<any>({documents:[],engineering:[]}),references=ref<any>({attachments:[]}),nodes=ref<any[]>([]),groups=ref<any[]>([]),nodeKey=ref(''),mapping=ref<any>({});
const pickedDrawing=computed(()=>form.value.target==='document'?releases.value.documents?.find((r:any)=>r.id===form.value.release_id)?.drawing:null);
const drawingQueryDirty=computed(()=>!!releaseApplied.value&&releaseApplied.value!==releaseQuery());
const recipientCandidates=computed(()=>{
 const term=recipientTerm.value.trim().toLowerCase();
 return users.value.filter(u=>!Array.isArray(u.actions)||u.actions.includes('download')||u.actions.includes('download_pdf'))
  .filter(u=>[u.username,roleLabels[u.profile__role]].join(' ').toLowerCase().includes(term));
});
function changedRelease(){
 form.value.release_id='';
 form.value.recipient_ids=[];
}
async function searchReleases(){
 if(busy.value||tab.value!=='distributions'||!editor.value||props.user.role!=='controller')return;
 const params=releaseQuery();
 changedRelease();releases.value={...releases.value,documents:[],more_documents:false};releaseApplied.value='';
 await run(async()=>{
  const options=await call('release-options?'+params);
  if(releaseQuery()!==params||!editor.value||tab.value!=='distributions')return;
  releases.value={...releases.value,documents:options.documents,more_documents:options.more_documents};
  releaseApplied.value=params
 })
}
let active=true,loadGeneration=0;
let checking=false, poll:ReturnType<typeof setInterval>|undefined, background:AbortController|undefined;
function discardDistributions(){
 loadGeneration++;clearComments();clearCopy();items.value=[];exchangeSelection.value=[];
 appliedDistributionQuery.value='';distributionTotal.value=0;distributionPages.value=1;
 distributionCounts.value={total:0,ACTIVE:0,EXPIRED:0,RECALLED:0,STOPPED:0,pending_receive:0,pending_return:0,overdue:0,today:0,unset:0}
}
function canRefresh(){
 return active&&!busy.value&&tab.value==='distributions'&&!editor.value&&!exchangeSources.value.length&&
    (focusedDistribution.value||appliedDistributionQuery.value)
}
async function checkVisible(){
 if(checking||!canRefresh()||document.visibilityState==='hidden')return;
 checking=true;
 const version=loadGeneration,focus=focusedDistribution.value,query=appliedDistributionQuery.value,page=distributionPage.value;
 const current=()=>canRefresh()&&version===loadGeneration&&focus===focusedDistribution.value&&query===appliedDistributionQuery.value&&page===distributionPage.value;
 const suffix=focus?'/'+focus:'?'+query+'&page='+page;
 const request=new AbortController();background=request;
 const timeout=setTimeout(()=>request.abort(),10000);
 try{
  const data=await props.api('engineering/distributions'+suffix,undefined,undefined,request.signal);
  if(!current())return;
  if(focus&&data.id!==focus)throw Error('分发单已不可访问');
  const latest=focus?[data]:data.items;
  if(JSON.stringify(latest)!==JSON.stringify(items.value)){
   const keys=new Set(latest.map(commentKey));
   if(copyFor.value&&!latest.some((r:any)=>commentKey(r)===copyFor.value&&r.available&&r.recipient))clearCopy();
   comments.value=Object.fromEntries(Object.entries(comments.value).filter(([key])=>keys.has(key)));
   confirmRecall.value='';exchangeSelection.value=[];reminderRequest=null;
   items.value=latest;notice.value='分发记录有变化，已更新，请核对后再办理'
  }
  if(!focus){distributionTotal.value=data.total;distributionPages.value=data.pages;distributionCounts.value=data.counts;distributionPage.value=data.page}
 }catch{
  if(current()){discardDistributions();notice.value='';error.value='暂时无法核对分发状态或当前权限，请刷新后重试'}
 }finally{clearTimeout(timeout);checking=false}
}
function whenVisible(){if(document.visibilityState!=='hidden')void checkVisible()}
onBeforeUnmount(()=>{
 active=false;loadGeneration++;clearComments();nodeKey.value='';clearCopy();items.value=[];users.value=[];form.value={};
 background?.abort();
 if(poll!==undefined){clearInterval(poll);document.removeEventListener('visibilitychange',whenVisible)}
});
const tabs=computed(()=>props.user.role==='admin'?[['grants','工程对象授权'],['nodes','CAD 节点']]:[['distributions','分发与签收'],['cad-tasks','原生 CAD 任务'],...(props.user.role==='controller'?[['erp','标准数据导出']]:[]),...(['controller','approver'].includes(props.user.role)?[['voids','工程作废处理']]:[])]);
async function call(path:string,data?:any){const result=await props.api('engineering/'+path,data);if(!active)throw Error('工作空间已关闭');return result}
async function run(work:()=>Promise<any>,message=''){if(busy.value)return;busy.value=true;error.value='';notice.value='';try{await work();if(active)notice.value=message}catch(e:any){if(active)error.value=e.message}finally{if(active)busy.value=false}}
async function load(){const target=tab.value,ticket=++loadGeneration;clearComments()
 items.value=[];clearCopy();exchangeSelection.value=[];
 if(target==='distributions'){appliedDistributionQuery.value='';distributionCounts.value={total:0,ACTIVE:0,EXPIRED:0,RECALLED:0,STOPPED:0,pending_receive:0,pending_return:0,overdue:0,today:0,unset:0};distributionTotal.value=0;distributionPages.value=1}
 const requestedQuery=distributionQuery();
 if(target==='distributions'&&focusedDistribution.value){
  const row=await call('distributions/'+focusedDistribution.value);if(!active||ticket!==loadGeneration||tab.value!==target)return;
  if(row.id!==focusedDistribution.value)throw Error('指定分发记录已不可访问，请刷新');items.value=[row];distributionTotal.value=1;distributionPages.value=1;distributionPage.value=1;return;
 }
 const suffix=target==='distributions'?'?'+new URLSearchParams({...distributionFilters.value,page:String(distributionPage.value)}):'';
 const result=await call(target+suffix);if(!active||ticket!==loadGeneration||target!==tab.value)return;
 items.value=result.items||[];
 if(target==='distributions'){appliedDistributionQuery.value=requestedQuery;distributionCounts.value=result.counts;distributionTotal.value=result.total;distributionPage.value=result.page;distributionPages.value=result.pages}
 if(result.nodes)nodes.value=result.nodes;if(result.groups)groups.value=result.groups;if(result.default_mapping){mapping.value={...result.default_mapping};erpEnabled.value=result.integration_enabled===true}
}
async function filterDistributions(){if(busy.value)return;focusedDistribution.value='';distributionPage.value=1;await run(load)}
async function distributionQuick(key:string){if(busy.value)return;distributionFilters.value.state=['ACTIVE','EXPIRED','RECALLED','STOPPED'].includes(key)?key:'';distributionFilters.value.pending=key.startsWith('pending_')?key.slice(8):'';distributionFilters.value.due=['overdue','today','unset'].includes(key)?key:'';await filterDistributions()}
async function taskFilter(task:string){
 if(busy.value)return;
 distributionFilters.value={q:'',relation:'all',state:'',pending:'',due:'',task};
 await filterDistributions()
}
async function distributionPaging(delta:number){if(busy.value)return;distributionPage.value=Math.min(distributionPages.value,Math.max(1,distributionPage.value+delta));await run(load)}
async function exportDistributions(mode:string){
 if(busy.value||focusedDistribution.value||tab.value!=='distributions'||distributionDirty.value||!props.download||!['summary','recipients'].includes(mode)||!distributionTotal.value)return;
 const query=appliedDistributionQuery.value,ticket=loadGeneration,identity=props.user.id;
 const current=()=>active&&ticket===loadGeneration&&tab.value==='distributions'&&props.user.id===identity&&distributionQuery()===query;
 await run(async()=>{await props.download!('engineering/distributions/export?'+query+'&mode='+mode,'distribution-'+mode+'.csv',undefined,current);
  if(!current())throw Error('页面或筛选已变化，请重新查询后导出')},mode==='summary'?'已导出当前筛选的全部分发汇总':'已导出当前筛选的签收与回收明细');
}
async function navigate(value:string){await run(async()=>{tab.value=value;editor.value=false;items.value=[];nodeKey.value='';clearCopy();await load()})}
function start(){recipientTerm.value='';cadInputs.value=[];editor.value=true;clearCopy();nodeKey.value='';form.value=tab.value==='distributions'?{title:'',reason:'',target:'document',release_id:'',recipient_ids:[],expires:'',receive_due_on:''}:tab.value==='cad-tasks'?{attachment_id:'',node_id:'',operation:'EXTRACT_REFERENCES',configuration:'Default',dependency_id:''}:tab.value==='erp'?{release_id:'',key:'LOCAL-'+Date.now(),destination:'FILE_EXPORT'}:tab.value==='nodes'?{name:'',capabilities:['EXTRACT_REFERENCES']}: {group_id:'',kind:'item',target_id:'',actions:'view,preview,download,history',deny:false,reason:'',expires:''}}
async function save(){await run(async()=>{let data={...form.value};if(tab.value==='distributions'){
 if(!data.recipient_ids.length)throw Error('请指定接收账号');
 if(pinnedRelease.value&&(data.release_id!==pinnedRelease.value||data.target!=='document'))throw Error('图纸已变化，请重新选择分发依据');
 if(data.target==='document'&&(drawingQueryDirty.value||!pickedDrawing.value))throw Error('请查询并选定固定发布基线');
 if(pickedDrawing.value&&!pickedDrawing.value.current&&users.value.some(u=>u.profile__role==='production'&&data.recipient_ids.includes(u.id)))throw Error('生产人员只能接收当前正式图纸');
 if(data.target==='document')data.reference_only=pickedDrawing.value?.current===false;
 data={...data,[data.target==='document'?'document_release_id':'engineering_release_id']:data.release_id,expires:data.expires?new Date(data.expires).toISOString():null}}if(tab.value==='erp')data.mapping=mapping.value;if(tab.value==='grants')data={...data,[data.kind==='item'?'item_id':'bom_id']:data.target_id,actions:data.actions.split(',').map((a:string)=>a.trim()).filter(Boolean),expires:data.expires?new Date(data.expires).toISOString():null};const result=await call(tab.value,data);if(tab.value==='nodes')nodeKey.value=result.key;editor.value=false;await load()},'操作已保存')}
async function revoke(row:any){await run(async()=>{if(tab.value==='distributions'){if(confirmRecall.value!==commentKey(row))throw Error('请复核要回收的分发单');const reason=distributionNote(row,'请填写回收依据');await call(`distributions/${row.id}/recall`,{reason})}else await call(tab.value,{operation:'revoke',id:row.id});await load()},'已撤销后续访问；离线副本需按制度回收')}
async function receipt(row:any,stage:string){await run(async()=>{const comment=distributionNote(row,'请填写签收或回收依据');await call(`distributions/${row.id}/receipt`,{stage,comment});await load()},stage==='RETURNED'?'回收处理已记录，编号纸本请另行交接':'签收记录已保存')}
async function remind(row:any){await run(async()=>{
 const comment=distributionNote(row,'请填写催办说明');
 const target={id:row.id,comment,stage:row.deadline_stage,expected_version:row.deadline_version};
 const signature=JSON.stringify(target);if(!reminderRequest||reminderRequest.signature!==signature)reminderRequest={signature,key:crypto.randomUUID()};
 await call(`distributions/${row.id}/remind`,{comment:target.comment,stage:target.stage,expected_version:target.expected_version,key:reminderRequest.key});
 await load();reminderRequest=null;
},'催办已发送至未办理接收人的站内收件箱；已阅不等于签收')}

async function copy(row:any,purpose:string){
 if(!['READ','PRINT'].includes(purpose)||busy.value)return;
 await run(async()=>{
  clearCopy();
  const ticket=loadGeneration,key=commentKey(row);
  const current=()=>active&&ticket===loadGeneration&&tab.value==='distributions'&&items.value.some(item=>
    item.id===row.id&&item.recipient&&item.available&&commentKey(item)===key);
  if(!current())throw Error('分发状态已变化，请刷新后重新准备');
  const result=await call('distributions/'+row.id+'/copy',{purpose});
  if(!current())return;
  copyFor.value=key;copyPurpose.value=purpose;
  copyLink.value='/api/engineering/copies/'+result.id+'/file';
  if(result.verification?.id===result.id){
   verifyLink.value='/?verify='+result.id;
   row.copy_count=(row.copy_count||0)+1;copyEpoch.value++;
  }
 })
}
async function retry(row:any){await run(async()=>{await call(`erp/${row.id}/retry`,{});await load()},'本地模拟任务已重新排队')}
async function retryCAD(row:any){await run(async()=>{await call(`cad-tasks/${row.id}/retry`,{});await load()},'原生 CAD 任务已重新排队；若原发起人权限失效请新建任务')}

async function loadInputs(){cadInputs.value=[];form.value.dependency_id='';if(!form.value.attachment_id)return;const response=await call('cad-task-inputs?attachment_id='+encodeURIComponent(form.value.attachment_id));if(active)cadInputs.value=response.items}
function chooseDependency(){const selected=cadInputs.value.find(row=>row.id===form.value.dependency_id);if(selected)form.value.configuration=selected.configuration}
async function directIssue(){
 const initial=props.initialDrawing;
 if(!initial||props.user.role!=='controller'||!distributionFilters.value.document_id)return;
 const [people,check]=await Promise.all([call('options'),call('distributions/impact/'+initial.document_id+'?release_id='+initial.release_id)]);
 if(!active||tab.value!=='distributions'||initial!==props.initialDrawing)return;
 if(check.document_id!==initial.document_id||check.release_id!==initial.release_id||!check.current?.current)
  throw Error('原选定的正式版已变化或当前无法分发，请重新核对图纸');
 const drawing=check.current;
 users.value=people.users;
 releaseTerm.value=drawing.code;includePast.value=false;releaseApplied.value=releaseQuery();
 releases.value={documents:[{id:check.release_id,drawing,label:drawing.code+' · '+drawing.version+' · '+drawing.title}],engineering:[]};
 start();pinnedRelease.value=check.release_id;form.value.release_id=check.release_id;
 form.value.title=drawing.code+' · '+drawing.version+' 正式分发';
}
async function beginEditor(){
 if(busy.value||editor.value)return;
 if(tab.value==='distributions'&&distributionFilters.value.document_id){await run(directIssue);return}
 pinnedRelease.value='';
 await run(async()=>{
  const target=tab.value;
  if(target==='distributions'){
   if(props.user.role!=='controller')return;
   releaseTerm.value='';includePast.value=false;releaseApplied.value='';
   const [accounts,choices]=await Promise.all([call('options'),call('release-options?current=1')]);
   if(!active||target!==tab.value)return;
   users.value=accounts.users;releases.value=choices;releaseApplied.value=releaseQuery();
  }else if(target==='erp'&&props.user.role==='controller'){
   releases.value=await call('release-options?current=1')
  }else if(target==='cad-tasks'&&(props.user.actions||[]).includes('edit')){
   references.value=await call('references')
  }
  if(active&&target===tab.value)start()
 })
}
async function initialLoad(){
 tab.value=tabs.value[0][0];
 if(props.initialAttachment){
  tab.value='cad-tasks';
  if((props.user.actions||[]).includes('edit'))references.value=await call('references');
  start();form.value.attachment_id=props.initialAttachment.id;
  if(!references.value.attachments.some((row:any)=>row.id===props.initialAttachment.id))
   references.value.attachments.unshift({...props.initialAttachment,sha256:''});
  await loadInputs()
 }
 await load()
 if(props.initialDrawing?.create&&tab.value==='distributions')await directIssue()
}
onMounted(()=>{
 if(typeof document!=='undefined'){poll=setInterval(checkVisible,30000);document.addEventListener('visibilitychange',whenVisible)}
 return run(initialLoad)
});
</script>
<template><DistributionExchange v-if="exchangeSources.length" :api="api" :ids="exchangeSources" @close="finishExchange" @open="linked"/>
<div v-else class="collaboration-workspace"><div class="page-title"><div><h1>{{user.role==='admin'?'工程授权与 CAD 节点':'受控协同与接口'}}</h1></div><button :disabled="busy" @click="run(load)">刷新状态</button></div><div class="tabs"><button v-for="value in tabs" :class="{active:tab===value[0]}" :disabled="busy" @click="navigate(value[0])">{{value[1]}}</button></div><p v-if="error" class="error notice" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p><div v-if="nodeKey" class="panel"><h3>节点密钥仅本次显示</h3><textarea :value="nodeKey" readonly rows="3" aria-label="一次性 CAD 节点密钥"></textarea><p>保存到受控节点的私有密钥文件中。不要放进图纸、日志或回传内容。丢失后撤销此节点并重新登记。</p></div>
<section class="panel collaboration-main"><div class="collaboration-new" v-if="!editor&&((tab==='distributions'&&user.role==='controller')||(tab==='cad-tasks'&&user.role==='engineer')||tab==='erp'||tab==='nodes'||tab==='grants')"><button class="primary" :disabled="busy" @click="beginEditor">＋ {{tab==='distributions'?(distributionFilters.document_id?'分发本图正式版':'创建分发'):tab==='cad-tasks'?'创建原生 CAD 任务':tab==='erp'?'准备工程接口批次':tab==='nodes'?'登记 CAD 节点':'新增对象授权'}}</button></div>
<form v-if="editor" @submit.prevent="save"><fieldset :disabled="busy" :class="{'issue-copy-form':tab==='distributions'}"><template v-if="tab==='distributions'"><p v-if="focusedDistribution" class="notice">正在查看催办指向的具体分发单。<button type="button" :disabled="busy" @click="taskFilter('')">返回全部分发</button></p><div class="distribution-creation">
 <h3>创建受控分发</h3>
 <div class="issue-copy-grid">
  <label>分发标题<input v-model="form.title" required maxlength="200" placeholder="填写本次用途及接收范围"></label>
  <label v-if="!pinnedRelease">发布基线类型<select v-model="form.target" @change="changedRelease">
   <option value="document">正式图纸 PDF</option><option value="engineering">配套工程基线 PDF</option>
  </select></label>
 </div>
 <div v-if="form.target==='document'&&!pinnedRelease" class="drawing-lookup">
  <label>查找已发布图纸<input v-model="releaseTerm" maxlength="120" placeholder="图号、名称、版本或 PDF 文件名" @keydown.enter.prevent="searchReleases"></label>
  <button type="button" @click="searchReleases">查找图纸</button>
  <label class="checkbox"><input type="checkbox" v-model="includePast" @change="searchReleases">含有权查阅的历史版</label>
 </div>
 <label v-if="!pinnedRelease">固定发布基线
  <select v-model="form.release_id" required :disabled="form.target==='document'&&drawingQueryDirty" @change="form.recipient_ids=[]">
   <option value="">请选择</option>
   <option v-for="release in releases[form.target==='document'?'documents':'engineering']" :key="release.id" :value="release.id">{{release.drawing&&!release.drawing.current?'[历史] ':''}}{{release.label}}</option>
  </select>
 </label>
 <template v-if="form.target==='document'">
  <p v-if="drawingQueryDirty" class="notice">查询条件已修改，请重新查找并选定基线。</p>
  <small v-else-if="releases.more_documents">当前仅列出前 200 份，请缩小查询范围。</small>
  <p v-else-if="!releases.documents?.length" class="muted">没有匹配的可分发图纸。</p>
  <div v-if="pickedDrawing&&!drawingQueryDirty" class="distribution-source">
   <strong>{{pickedDrawing.namespace}} / {{pickedDrawing.code}} · {{pickedDrawing.version}}</strong>
   <span>{{pickedDrawing.title}}</span>
   <small v-for="name in pickedDrawing.pdf_names" :key="name">{{name}}</small>
   <span v-if="!pickedDrawing.current" class="error">历史发布版，不能发给生产人员。</span>
  </div>
 </template>
 <div class="issue-copy-grid">
  <label>文件到期停用时间（可空）<input v-model="form.expires" type="datetime-local"></label>
  <label>签收办理期限（可空）<input v-model="form.receive_due_on" type="date"></label>
 </div>
 <label>分发依据<textarea v-model="form.reason" required maxlength="1000" rows="2"></textarea></label>
 <div class="recipient-search"><h3>指定接收账号 · {{form.recipient_ids.length}} / 100</h3>
  <input v-model="recipientTerm" aria-label="筛选接收账号" placeholder="筛选账号或岗位" type="search" @keydown.enter.prevent>
 </div>
 <div class="issue-copy-recipients">
  <label v-for="u in recipientCandidates" :key="u.id" class="checkbox">
   <input type="checkbox" v-model="form.recipient_ids" :value="u.id"
    :disabled="(u.profile__role==='production'&&pickedDrawing&&!pickedDrawing.current)||(!form.recipient_ids.includes(u.id)&&form.recipient_ids.length>=100)">
   <span>{{u.username}}<small>{{roleLabels[u.profile__role]||u.profile__role}}</small></span>
  </label>
 </div>
 <p v-if="form.recipient_ids.length" class="selected-recipients">已选 {{users.filter(u=>form.recipient_ids.includes(u.id)).map(u=>u.username).join('、')}}</p>
 <p v-if="!recipientCandidates.length" class="muted">没有匹配的可选账号。</p>
 <p class="muted">分发不会自动赋权。保存时逐人核对基线和 PDF 下载权限，变更基线后请重新选择接收人。</p>
</div></template>
<template v-if="tab==='cad-tasks'"><label>固定源文件<select v-model="form.attachment_id" required @change="run(loadInputs)"><option value="">请选择</option><option v-for="file in references.attachments" :value="file.id">{{file.label}} · {{file.sha256.slice(0,12)}}</option></select></label><label>固定输入包<select v-model="form.dependency_id" @change="chooseDependency"><option value="">此源迭代完整附件集</option><option v-for="input in cadInputs" :value="input.id">{{input.label}}</option></select></label><label>受控节点<select v-model="form.node_id" required><option value="">请选择</option><option v-for="node in nodes" :value="node.id">{{node.name}} · {{node.capabilities.join(', ')}}</option></select></label><label>操作<select v-model="form.operation"><option value="EXTRACT_REFERENCES">提取引用候选</option><option value="EXTRACT_PROPERTIES">提取技术属性候选</option><option value="EXPORT_STEP">生成 STEP 候选</option><option value="EXPORT_PDF">生成 PDF 候选</option></select></label><label>配置<input v-model="form.configuration" required maxlength="100"></label><p>需在合法 CAD 软件上安装相应适配器。节点接收固定源及依赖包（最多 2000 项 / 500 MB）；可选 Windows 适配器尚未实测。回传后先独立核验，再明确追加到新草稿，不能替代正式版。AutoCAD 配置填写准确布局名；SolidWorks 填写模型配置名。</p></template>
<template v-if="tab==='erp'"><label>工程发布基线<select v-model="form.release_id" required><option value="">请选择</option><option v-for="release in releases.engineering" :value="release.id">{{release.label}} · {{release.id.slice(0,8)}}</option></select></label><label>稳定幂等批次号<input v-model="form.key" required maxlength="100"></label><label>目标<select v-model="form.destination"><option value="FILE_EXPORT">标准 JSON 文件导出</option><option v-if="erpEnabled" value="LOCAL_SIMULATOR">隔离本地模拟器</option></select></label><div class="form-grid"><label v-for="(_,field) in mapping">{{field}} → 目标字段<input v-model="mapping[field]" required maxlength="40"></label></div><p>当前暂停 ERP 对接，仅保留标准文件导出。工程库保持物料主号、修订和固定基线。</p></template>
<template v-if="tab==='nodes'"><label>节点名称<input v-model="form.name" required maxlength="100"></label><label v-for="operation in ['EXTRACT_REFERENCES','EXTRACT_PROPERTIES','EXPORT_STEP','EXPORT_PDF']" class="check"><input type="checkbox" v-model="form.capabilities" :value="operation">{{operation}}</label><p>节点凭据只可领取分配给该节点的任务；取源与回传均校验任务租约、源哈希、配置和发起人当前权限。</p></template>
<template v-if="tab==='grants'"><label>接收用户组<select v-model="form.group_id" required><option value="">请选择</option><option v-for="group in groups" :value="group.id">{{group.name}}</option></select></label><label>目标类型<select v-model="form.kind"><option value="item">物料主档</option><option value="bom">BOM 主档</option></select></label><label>目标内部 ID<input v-model="form.target_id" required placeholder="由有权业务人员提供完整 UUID"></label><label>动作（逗号分隔）<input v-model="form.actions" required></label><label class="check"><input type="checkbox" v-model="form.deny">明确拒绝（优先于允许）</label><label>到期时间（可空）<input v-model="form.expires" type="datetime-local"></label><label>授权依据<input v-model="form.reason" required maxlength="300"></label><p>角色动作与范围/对象授权共同生效；管理员没有默认图纸或物料读取权限。</p></template><button class="primary" :disabled="tab==='distributions'&&(!form.title.trim()||!form.reason.trim()||!form.recipient_ids.length||!form.release_id||(form.target==='document'&&(drawingQueryDirty||!pickedDrawing)))">保存</button><button type="button" @click="editor=false">取消</button></fieldset></form>
<template v-if="tab==='distributions'&&!editor">
<div v-if="focusedDistribution" class="actions">
  <strong>指定分发单</strong>
  <button :disabled="busy" @click="taskFilter('')">查看全部分发</button>
 </div>
 <template v-else>
  <div v-if="distributionFilters.task||distributionFilters.document_id" class="task-scope">
    <strong>{{distributionFilters.document_id?'仅此图纸的独立分发':'图纸分发'}}{{distributionFilters.task?' · '+taskNames[distributionFilters.task]:''}}</strong>
    <button :disabled="busy" @click="taskFilter('')">查看全部分发</button>
  </div>
  <form class="distribution-query" @submit.prevent="filterDistributions">
   <div class="distribution-main"><label>关键词<input v-model="distributionFilters.q" :disabled="busy" maxlength="120" placeholder="图号、名称、PDF 文件名、分发标题或编号"></label><label>与我相关<select v-model="distributionFilters.relation" :disabled="busy"><option value="all">当前有权查看的全部</option><option value="issued">我发出的</option><option value="received">我接收的</option></select></label>
    <button class="primary" :disabled="busy">查询</button>
    <button type="button" :aria-expanded="extra" :disabled="busy" @click="extra=!extra">{{extra?'收起筛选':'筛选与导出'}}{{extraCount?' · '+extraCount:''}}</button>
   </div>
   <div v-show="extra" class="distribution-extra">
    <label>图纸待办<select v-model="distributionFilters.task" :disabled="busy"><option value="">不限待办</option><option v-for="(label,key) in taskNames" :value="key">{{label}}</option></select></label>
    <label>状态<select v-model="distributionFilters.state" :disabled="busy"><option value="">全部状态</option><option v-for="(label,key) in distributionStates" :value="key">{{label}}</option></select></label><label>处理进度<select v-model="distributionFilters.pending" :disabled="busy"><option value="">全部进度</option><option value="receive">待签收</option><option value="return">待确认回收</option></select></label><label>办理期限<select v-model="distributionFilters.due" :disabled="busy"><option value="">全部期限</option><option value="overdue">已逾期</option><option value="today">今天到期</option><option value="unset">待办未设期限</option></select></label><button :disabled="busy">应用筛选</button></div>
  </form>
  <div v-show="extra" class="distribution-register"><div v-if="download" class="actions"><button :disabled="busy||distributionDirty||!distributionTotal" @click="exportDistributions('summary')">导出分发汇总 CSV</button><button :disabled="busy||distributionDirty||!distributionTotal" @click="exportDistributions('recipients')">导出签收 / 回收明细 CSV</button></div><p v-if="distributionDirty" class="notice">筛选已修改，请先查询再导出。</p><p v-else class="muted">导出全部筛选结果，最多 1000 份分发 / 5000 条接收人明细；普通接收人仅导出自己的进度。含已生成副本数、下载请求次数和在外纸本数，不附图纸。</p>
<p class="muted">概览按图纸范围、待办类别、关键词和与我相关条件统计单数。接收人仅见本人进度。到期或停用仍需跟进回收。</p>
</div>
  <p v-if="busy&&!appliedDistributionQuery" role="status">正在核对分发进度…</p>
  <div v-else-if="appliedDistributionQuery" class="distribution-summary"><button :disabled="busy" @click="distributionQuick('')">全部 {{distributionCounts.total}}</button><button class="stop-filter" :aria-pressed="distributionFilters.state==='STOPPED'" :disabled="busy" @click="distributionQuick('STOPPED')">停用待回收 {{distributionCounts.STOPPED||0}}</button><button :disabled="busy" @click="distributionQuick('pending_receive')">待签收 {{distributionCounts.pending_receive}}</button><button :disabled="busy" @click="distributionQuick('pending_return')">待确认回收 {{distributionCounts.pending_return}}</button><button :disabled="busy" @click="distributionQuick('overdue')">办理逾期 {{distributionCounts.overdue||0}}</button><button :disabled="busy" @click="distributionQuick('today')">今天到期 {{distributionCounts.today||0}}</button><button :disabled="busy" @click="distributionQuick('EXPIRED')">已到期 {{distributionCounts.EXPIRED}}</button></div>
  <small v-if="appliedDistributionQuery&&distributionDirty&&!extra&&!busy">条件已修改，请重新查询。</small>
  <PaperCopies :api="api" :download="download" :user="user" :epoch="paperEpoch" @changed="paperEpoch++"/>

 </template>
 <div v-if="exchangeCandidates.length&&!editor&&!focusedDistribution" class="exchange-bar">
  <label><input type="checkbox" :checked="exchangeSelection.length===exchangeCandidates.length" :indeterminate="!!exchangeSelection.length&&exchangeSelection.length!==exchangeCandidates.length" :disabled="busy||distributionDirty" @change="togglePage">本页可办理 {{exchangeCandidates.length}} 单</label>
  <button class="primary" :disabled="busy||distributionDirty||!exchangeSelection.length" @click="beginExchange(exchangeSelection)">批量回收与换发 · {{exchangeSelection.length}}</button>
 </div>
 <article v-for="row in items" :key="row.id" class="collaboration-card" :class="{'stopped-issue':row.effective_status==='STOPPED'}">
 <div class="issue-heading">
  <h3><input v-if="row.can_exchange&&!editor&&!focusedDistribution" type="checkbox" v-model="exchangeSelection" :disabled="busy||distributionDirty" :value="row.id" :aria-label="'选择 '+row.title">
  {{row.title}} <span class="badge" :class="{void:row.effective_status==='STOPPED',review:row.effective_status==='EXPIRED',released:row.effective_status==='ACTIVE'&&row.basis_status!=='REFERENCE'}">{{distributionStates[row.effective_status]}}</span></h3>
  <button v-if="row.can_exchange&&!editor" :disabled="busy||(!focusedDistribution&&distributionDirty)" @click="beginExchange([row.id])">回收与换发</button>
 </div>
 <div v-if="row.effective_status==='STOPPED'" class="stop-text"><b>{{row.basis_label}} · 请停止使用本单副本</b>
  <span>{{row.issuer?'请核对接收人，发起回收或换发。':'请保管好需要交回的副本，等候文控回收。'}}</span>
 </div>
 <div v-if="row.basis_status==='REFERENCE'" class="stop-text"><b>历史参考件 · 禁止用于生产</b></div>
 <div v-if="row.recall" class="recall-record">
  <strong>{{row.recall.actor}} 已发起回收</strong> · {{new Date(row.recall.created_at).toLocaleString('zh-CN')}}
  <p>{{row.recall.reason}}</p>
 </div>
 <div v-if="row.replacement_id||row.replaces_id" class="linked-issues">
  <button v-if="row.replaces_id" :disabled="busy||editor" @click="linked(row.replaces_id)">查看回收原单 · {{row.replaces_id.slice(0,8)}}</button>
  <button v-if="row.replacement_id" :disabled="busy||editor" @click="linked(row.replacement_id)">查看换发新单 · {{row.replacement_id.slice(0,8)}}</button>
 </div>
 <div v-if="row.drawing" class="distribution-source">
 <strong>{{row.drawing.namespace}} / {{row.drawing.code}} · {{row.drawing.version}}</strong>
 <span>{{row.drawing.title}} · {{row.basis_label||(row.drawing.current?'当前正式版':'历史正式版')}}</span>
 <small v-for="name in row.drawing.pdf_names" :key="name">PDF · {{name}}</small>
</div>
<p v-else-if="row.document_release_id" class="muted">固定图纸基线当前不可查阅，已保留分发与处理记录。</p>
<p>{{row.reason}}</p><p class="muted">发出人 {{row.sender}} · {{new Date(row.created_at).toLocaleString('zh-CN')}}<br>分发编号 {{row.id}}<br>到期时间 {{row.expires?new Date(row.expires).toLocaleString('zh-CN'):'未设置'}}</p><p>{{row.issuer?'全部接收人':'我的进度'}}：已签收 {{row.received_count}} / {{row.recipient_count}}<span v-if="row.effective_status==='RECALLED'"> · 已确认回收 {{row.returned_count}} / {{row.recipient_count}}</span></p>
<ControlledCopies v-if="row.document_release_id&&row.copy_count" :api="api" :row="row" :version="copyFor===commentKey(row)?copyEpoch:0"/>
<PaperCopies v-if="row.document_release_id" :api="api" :download="download" :user="user" :row="row" :epoch="paperEpoch" @changed="paperEpoch++"/><DistributionDeadlineEditor :api="api" :row="row" @changed="run(load,'办理期限已记录')"/><p v-if="!row.available" class="muted">当前不可获取内容（已回收、到期或权限/版本失效）；待处理记录不会因此自动完成。</p>
 <label v-if="actionable(row)" class="distribution-note">本单签收 / 回收 / 催办依据
  <textarea v-model="comments[commentKey(row)]" :disabled="busy" rows="2" maxlength="1000" placeholder="填写本次办理依据，仅用于这份分发单" @input="confirmRecall=''"></textarea>
 </label>
 <div class="actions"><button v-if="row.recipient&&row.available" :disabled="busy" @click="copy(row,'READ')">准备受控 PDF</button><button v-if="row.recipient&&row.available" :disabled="busy" @click="copy(row,'PRINT')">准备批量打印 PDF</button><button v-if="row.can_receive" :disabled="busy||!commentFor(row)" @click="receipt(row,'RECEIVED')">确认签收</button><button v-if="row.can_return" :disabled="busy||!commentFor(row)" @click="receipt(row,'RETURNED')">记录回收处理</button><button v-if="row.can_remind" :disabled="busy||!commentFor(row)" @click="remind(row)">站内催办未处理接收人</button><button v-if="row.issuer&&row.status==='ACTIVE'" :disabled="busy||!commentFor(row)" @click="confirmRecall=commentKey(row)">回收并停止后续获取</button></div>
 <div v-if="copyLink&&copyFor===commentKey(row)&&row.recipient&&row.available" class="notice copy-ready" role="status">
 <a :href="copyLink" download>{{copyPurpose==='PRINT'?'下载本单打印用 PDF':'下载本单受控 PDF'}}</a>
 <a v-if="verifyLink" :href="verifyLink" target="_blank" rel="noopener">核验这份副本</a>
 <small>{{copyPurpose==='PRINT'?'已登记打印文件，尚未提交至打印机。':'接收人专属副本。'}}每次获取都会核对接收账号、图纸权限与分发状态。</small>
</div>
<div v-if="confirmRecall===commentKey(row)" class="recall-check" role="group" aria-label="复核回收">
  <p>确认回收「{{row.title}}」并停止 {{row.recipient_count}} 位接收人后续获取？接收人可以看到回收依据。已下载的副本仍需线下回收。</p>
  <div class="actions"><button :disabled="busy" @click="confirmRecall=''">取消</button><button class="danger" :disabled="busy||!commentFor(row)" @click="revoke(row)">确认回收本单</button></div>
 </div>
<details v-if="row.issuer"><summary>逐人签收与回收进度</summary><div class="distribution-progress"><table><thead><tr><th>接收账号</th><th>签收时间</th><th>回收确认时间</th></tr></thead><tbody><tr v-for="person in row.recipients" :key="person.user_id"><td>{{person.user__username}}<small v-if="!person.active">账号已禁用，需文控处理</small></td><td>{{person.received_at?new Date(person.received_at).toLocaleString('zh-CN'):'未签收'}}</td><td>{{person.returned_at?new Date(person.returned_at).toLocaleString('zh-CN'):row.effective_status==='RECALLED'?'待确认':'尚未回收'}}</td></tr></tbody></table></div></details>
<p v-for="reminder in row.reminders" class="notice">站内催办 {{reminder.detail.stage==='RETURNED'?'回收确认':'签收'}}：{{reminder.detail.comment}}<small v-if="reminder.deliveries"> · 已阅 {{reminder.deliveries.filter((entry:any)=>entry.read_at).length}} / {{reminder.deliveries.length}}<span v-if="row.issuer" v-for="entry in reminder.deliveries"> · {{entry.username}} {{entry.read_at?'已阅':'未阅'}}</span></small><small v-else> · 历史催办记录，无已阅台账</small></p><p v-for="receipt in row.receipts">{{receipt.actor__username}} · {{receipt.stage==='RETURNED'?'确认回收':'确认签收'}} · {{receipt.comment}}</p></article>
<div v-if="!focusedDistribution&&distributionTotal" class="actions"><button :disabled="busy||distributionPage<=1" @click="distributionPaging(-1)">上一页</button><span>共 {{distributionTotal}} 条 · 第 {{distributionPage}} / {{distributionPages}} 页</span><button :disabled="busy||distributionPage>=distributionPages" @click="distributionPaging(1)">下一页</button></div>
<details class="distribution-help"><summary>打印与离线回收说明</summary><p class="muted">副本在原图外增设接收者及哈希边栏，原图内容保持 1:1；打印需选择适合纸张与实际大小。下载/回收记录不能证明打印机出纸或离线副本已销毁。</p></details></template>
<template v-else-if="tab==='cad-tasks'"><article v-for="row in items" :key="row.id" class="collaboration-card"><h3>{{row.filename}} · {{row.operation}} <span class="badge">{{row.status}}</span></h3><p>{{row.node}} · {{row.configuration}} · 固定输入 {{row.input_files}} 项 · 尝试 {{row.attempts}} 次</p><code>{{row.source_hash}}</code><p v-if="row.error" class="error">{{row.error}}</p><button v-if="user.role==='engineer'&&['FAILED','CANCELLED'].includes(row.status)" :disabled="busy" @click="retryCAD(row)">重试原生任务</button><a v-if="row.has_output" :href="'/api/engineering/cad-tasks/'+row.id+'/output'" download>下载待核验候选结果</a><CADCandidateActions :key="row.id" :api="api" :user="user" :task="row" @changed="run(load)"/><details v-if="row.has_output"><summary>节点处理证据</summary><pre>{{JSON.stringify(row.result,null,2)}}</pre></details></article></template>
<template v-else-if="tab==='erp'"><article v-for="row in items" :key="row.id" class="collaboration-card"><h3>{{row.key}} <span class="badge">{{row.status}}</span></h3><p v-if="!erpEnabled&&row.destination!=='FILE_EXPORT'" class="notice">对接暂停：历史接口任务保留，当前不执行或重试。</p><p>{{row.title}} · {{row.destination}} · 尝试 {{row.attempts}} 次 · {{row.external_id||'尚无模拟器回执'}}</p><code>{{row.sha256}}</code><p v-if="row.error" class="error">{{row.error}}</p><div class="actions"><a :href="'/api/engineering/erp/'+row.id+'/payload'" download>下载固定接口 JSON</a><button v-if="erpEnabled&&row.status==='FAILED'" :disabled="busy" @click="retry(row)">按原批次重试本地模拟</button></div></article></template>
<template v-else-if="tab==='nodes'"><article v-for="row in items" :key="row.id" class="collaboration-card"><h3>{{row.name}} · {{row.active?'启用':'已撤销'}}</h3><p>{{row.id}} · {{row.capabilities.join(', ')}}</p><button v-if="row.active" :disabled="busy" @click="revoke(row)">撤销节点凭据</button></article></template>
<template v-else-if="tab==='grants'"><article v-for="row in items" :key="row.id" class="collaboration-card"><h3>{{row.group__name}} · {{row.deny?'明确拒绝':'允许'}} · {{row.active?'生效':'已撤销'}}</h3><p>{{row.item_id?'物料':'BOM'}} {{row.item_id||row.bom_id}}</p><p>{{row.actions.join(', ')}} · {{row.reason}}</p><button v-if="row.active" :disabled="busy" @click="revoke(row)">撤销授权</button></article></template>
<template v-else-if="tab==='voids'"><article v-for="row in items" :key="row.id" class="collaboration-card"><h3>{{row.code}} · {{row.title}} · {{row.status_label}}</h3><p>固定修订 {{row.revision}} · {{row.reason}}</p><p v-if="row.last_decision">{{row.last_decision.actor}}：{{row.last_decision.comment}}</p><button :disabled="busy" @click="emit('void',row)">核对固定版本 / 处理与转办记录</button></article></template><p v-if="!items.length&&!editor&&!error" class="empty">{{busy?'正在读取…':tab==='distributions'?'当前条件暂无分发单。':'当前账号暂无此类记录。'}}</p>
</section></div></template>
 <style scoped>
.task-scope,.exchange-bar,.issue-heading,.linked-issues,.exchange-bar label,.issue-heading h3{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px}
.task-scope,.exchange-bar,.issue-heading{justify-content:space-between}
.task-scope,.exchange-bar{border-radius:7px;background:#eff7f8;padding:10px 14px;margin:10px 0 14px;font-size:14px}
.exchange-bar label,.issue-heading h3{flex-direction:row;margin:0;min-width:0;overflow-wrap:anywhere;gap:9px}
.exchange-bar input,.issue-heading input{margin:0;width:17px;height:17px;flex:none}
.issue-heading,.linked-issues{margin:0 0 10px}
.collaboration-main .stopped-issue{border-left:3px solid #c56c2b;padding-left:14px;margin-block:14px}
.stop-text,.recall-record{background:#fff4e8;border-radius:6px;color:#863909;padding:10px 12px;line-height:1.7;margin:0 0 10px;font-size:14px}
.stop-text span{display:block;font-size:13px}.recall-record{background:#f2f6f8;color:#304c59}
.recall-record p{white-space:pre-wrap;margin:4px 0}
.collaboration-main .distribution-summary .stop-filter{color:#8e3c11;background:#fff5ed;border-color:#ecd2bc}
.collaboration-main .distribution-summary .stop-filter[aria-pressed=true]{border-color:#984514;box-shadow:inset 0 0 0 1px #984514}
 .collaboration-workspace>.collaboration-main{padding:16px 18px}
 .collaboration-new{margin-bottom:12px}
.recall-check{padding:12px 14px;border-radius:8px;border:1px solid #f2c59f;background:#fff7ef;color:#743e1a;margin-block:10px}
.recall-check p{font-size:14px;line-height:1.65;margin:0 0 10px}
.recall-check .actions{display:flex;gap:10px;flex-wrap:wrap}
.recall-check button{min-height:38px}
.recall-check .danger{background:#a33321;color:white;border-color:#a33321}
.collaboration-card>details summary{font-size:13px;color:#305775;line-height:2.4;margin:8px 0}
 .distribution-main,.distribution-extra{display:flex;gap:10px;align-items:end;flex-wrap:wrap}
 .distribution-main label,.distribution-extra label{display:grid;gap:5px;min-width:0;margin:0;flex:1 1 135px;font-size:13px}
 .distribution-main label:first-child{flex:2 1 220px}
 .distribution-query input,.distribution-query select,.distribution-query button{min-width:0;min-height:39px;font-size:13px;padding:6px 10px;margin:0}
 .distribution-query input,.distribution-query select{width:100%}
 .distribution-extra,.distribution-register,.distribution-note{margin:10px 0}
 .collaboration-main .distribution-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:8px;margin:12px 0}
 .collaboration-main .distribution-summary button{min-height:39px;padding:6px;background:#f5f8fb}
 .collaboration-main .distribution-summary button:hover{color:#12478d;border-color:#699ee7}
 .distribution-help{margin:12px 0 0;font-size:13px;color:#52687c}
.distribution-note{display:grid;gap:6px}
 .distribution-note textarea{min-height:60px;margin:0}
 .collaboration-main .collaboration-card{overflow-wrap:anywhere}
 @media(max-width:680px){
  .collaboration-workspace>.collaboration-main{padding:12px}
  .distribution-main,.distribution-extra{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .distribution-main label,.distribution-main label:first-child{grid-column:1/-1}
  .collaboration-main .distribution-summary{grid-template-columns:repeat(2,minmax(0,1fr))}
  .distribution-query select,.distribution-query input,.distribution-query button,.collaboration-main .distribution-summary button{padding:6px;font-size:13px}
 }
 .collaboration-main .issue-copy-form{min-width:0;border:none;padding:0 0 16px;margin:0 0 14px;border-bottom:1px solid #dae4eb}
.issue-copy-form>button{margin-right:10px}
.distribution-creation{min-width:0;display:grid;gap:12px;grid-template-columns:minmax(0,1fr)}
.copy-ready{display:flex;align-items:center;flex-wrap:wrap;gap:8px 15px}
.copy-ready a{color:#085b51;font-weight:600;text-decoration:underline}
.distribution-creation h3,.distribution-creation p{margin:0}
.distribution-creation label:not(.checkbox){display:grid;gap:5px;min-width:0;margin:0}
.issue-copy-grid,.drawing-lookup,.recipient-search{display:grid;align-items:end;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.drawing-lookup{grid-template-columns:minmax(0,1fr) auto auto}
.distribution-creation input:not([type=checkbox]),.distribution-creation select,.distribution-creation textarea{margin:0;min-width:0;width:100%;max-width:100%;padding:7px 9px;min-height:39px}
.distribution-creation textarea{min-height:65px}
.issue-copy-form .checkbox{display:flex;align-items:center;flex-direction:row;gap:8px;margin:0;min-height:39px}
.issue-copy-form input[type=checkbox]{width:16px;height:16px;flex:none;margin:0}
.issue-copy-recipients{display:grid;gap:7px;grid-template-columns:repeat(auto-fit,minmax(min(158px,100%),1fr));max-height:235px;overflow:auto}
.issue-copy-recipients label{border:1px solid #dce6eb;padding:8px 10px;border-radius:7px;overflow-wrap:anywhere;cursor:pointer}
.issue-copy-recipients label:has(:checked){background:#ebf8f3;border-color:#589e93}
.issue-copy-recipients label small{display:block;line-height:1.6;font-weight:400}
.issue-copy-recipients label:has(:disabled){opacity:.6}
.recipient-search{align-items:center}
.distribution-creation>.muted{font-size:13px;line-height:1.6}
.distribution-creation>.muted:last-child{margin-bottom:12px}
.selected-recipients{overflow-wrap:anywhere;color:#185e5c}
.distribution-source{display:grid;gap:4px;line-height:1.6;padding:10px 12px;border-radius:7px;overflow-wrap:anywhere;background:#eff7f6;color:#1b5959}
.collaboration-card .distribution-source{margin:8px 0}
.distribution-source small{font-size:13px;color:#425e6a}
.distribution-help summary{font-size:13px;line-height:2.3}
@media(max-width:740px){
 .issue-copy-grid,.recipient-search{grid-template-columns:minmax(0,1fr);gap:10px}
 .drawing-lookup{grid-template-columns:minmax(0,1fr) auto;gap:6px}
 .drawing-lookup .checkbox{grid-column:1/-1;min-height:32px}
 .issue-copy-recipients{grid-template-columns:repeat(2,minmax(0,1fr))}
 .issue-copy-recipients label{font-size:12px;padding:6px;gap:5px}
}
</style>
 