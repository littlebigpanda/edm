<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch,nextTick} from 'vue';
import LegacyManifest from './LegacyManifest.vue';
import DirectoryView from './DirectoryView.vue';
import WorkspaceNav from './WorkspaceNav.vue';
import CadVector from './CadVector.vue';
import TitleBlocks from './TitleBlocks.vue';
import TitleSets from './TitleSets.vue';
import TitleStandards from './TitleStandards.vue';
import TitleAttachment from './TitleAttachment.vue';
import DrawingProcessing from './DrawingProcessing.vue';
import StepStatus from './StepStatus.vue';
import LibraryResults from './LibraryResults.vue';
import EdmIcon from './EdmIcon.vue';
import VersionComparison from './VersionComparison.vue';
import CheckinFiles from './CheckinFiles.vue';
import FileMatches from './FileMatches.vue';
import PdfView from './PdfView.vue';
import ProductionDrawingGuard from './ProductionDrawingGuard.vue';
import CurrentDrawingView from './CurrentDrawingView.vue';
import CopyVerification from './CopyVerification.vue';
import DistributionAttention from './DistributionAttention.vue';
import DistributionImpact from './DistributionImpact.vue';
import DrawingLinkCard from './DrawingLinkCard.vue';
import DrawingIssueReport from './DrawingIssueReport.vue';
import DrawingIssues from './DrawingIssues.vue';
import IssueNotices from './IssueNotices.vue';
import IssueDueNotices from './IssueDueNotices.vue';
import IssueDueNoticeIndicator from './IssueDueNoticeIndicator.vue';
const issueDueNoticeRevision=ref(0);
const issueNoticeRevision=ref(0),issueNoticeSequence=ref<number|undefined>(undefined);
function openIssueNotice(target:any){issueNoticeSequence.value=target.sequence;issueTarget.value=target.issue_id;issueOpen.value=false;nav.value='issues'}
const issueTarget=ref(''),issueOpen=ref(false);
function openIssue(id:string){issueNoticeSequence.value=undefined;issueOpen.value=false;issueTarget.value=id;nav.value='issues'}
const drawingTarget=ref(''),drawingLinkOpen=ref(false);
import PdfReview from './PdfReview.vue';
import PdfCompare from './PdfCompare.vue';import ModelView from './ModelView.vue';
import BackupView from './BackupView.vue';
import BackupNotice from './BackupNotice.vue';
import WorkbenchView from './WorkbenchView.vue';import OperationsView from './OperationsView.vue';import SnapshotView from './SnapshotView.vue';
import EngineeringView from './EngineeringView.vue';
import ExecutionNotices from './ExecutionNotices.vue';
import ExecutionNoticeIndicator from './ExecutionNoticeIndicator.vue';
const executionNoticeRevision=ref(0),executionTarget=ref('');
function openExecutionNotice(target:any){if(busy.value)return;executionTarget.value=target.task_id;engineeringTarget.value='';engineeringEntry.value=null;doc.value=null;modal.value='';snapshot.value=null;nav.value='engineering'}
import DrawingView from './DrawingView.vue';
import CollaborationView from './CollaborationView.vue';
import ApprovalDeadlinePanel from './ApprovalDeadlinePanel.vue';
import ApprovalDueInbox from './ApprovalDueInbox.vue';
import DistributionReminders from './DistributionReminders.vue';
const distributionReminderRevision=ref(0),distributionTarget=ref('');
const distributionTask=ref(''),verificationTarget=ref(''),distributionDrawing=ref<any>(null);
function openDrawingDistributions(target:any){
 if(busy.value||doc.value?.id!==target.document_id||doc.value?.current_release!==target.release_id)return;
 distributionDrawing.value=target;distributionTask.value=target.task;
 distributionTarget.value='';cadTarget.value=null;clearDocument();nav.value='collaboration';
}
function openDistributionTask(task:string){
 if(busy.value)return;
 distributionDrawing.value=null;distributionTask.value=task;distributionTarget.value='';cadTarget.value=null;
 doc.value=null;modal.value='';snapshot.value=null;nav.value='collaboration'
}
function openDistributionReminder(target:any){distributionDrawing.value=null;distributionTask.value='';distributionTarget.value=target.distribution_id;cadTarget.value=null;doc.value=null;modal.value='';nav.value='collaboration'}
import ManufacturingView from './ManufacturingView.vue';
import NativeCadPreview from './NativeCadPreview.vue';
import AdministrationView from './AdministrationView.vue';
import OfficeTextPreview from './OfficeTextPreview.vue';
import EnterpriseApprovalPolicy from './EnterpriseApprovalPolicy.vue';
import RolePilotPanel from './RolePilotPanel.vue';
import DraftBin from './DraftBin.vue';
import TransfersView from './TransfersView.vue';
import AttributeFields from './AttributeFields.vue';
import DocumentSearchFilters from './DocumentSearchFilters.vue';
import AuditView from './AuditView.vue';
import DocumentUsageView from './DocumentUsageView.vue';
import ObjectPermissions from './ObjectPermissions.vue';
import ContentSearchView from './ContentSearchView.vue';
import DocumentCopyPanel from './DocumentCopyPanel.vue';
function permissionInvalid(message:string){clearDocument();error.value=message}
import PasswordView from './PasswordView.vue';
import DocumentMetadataView from './DocumentMetadataView.vue';
import DocumentAttributeBatch from './DocumentAttributeBatch.vue';
import DocumentSubmitBatch from './DocumentSubmitBatch.vue';
import PersonalLibrary from './PersonalLibrary.vue';
import DownloadBasket from './DownloadBasket.vue';
import LibraryPresets from './LibraryPresets.vue';
const basket=ref<any[]>([]);
import FlowCenter from './FlowCenter.vue';
import VoidReview from './VoidReview.vue';
const voidTarget=ref<any>(null);
import ReminderIndicator from './ReminderIndicator.vue';
import DocumentUpdates from './DocumentUpdates.vue';
import DocumentNoticeIndicator from './DocumentNoticeIndicator.vue';
const noticeRevision=ref(0);
const user=ref<any>(null),boot=ref<any>({scopes:[],companies:[],actions:[]}),csrf=ref(''),busy=ref(false),message=ref(''),error=ref('');
const inbox=ref<Record<string,{value:number,failed:boolean}>>({});
const backupRevision=ref(0),backupHeadline=ref('')
function backupCount(summary:{value:number;failed:boolean;title:string}){
 if(!boot.value.manage)return
 inbox.value.backup=summary
 backupHeadline.value=summary.value?summary.title:''
}
async function openBackupAlerts(){
 if(busy.value)return
 await navigate('backups')
 await nextTick()
 const element=document.getElementById('backup-alerts')
 if(element)element.scrollIntoView({block:'center'})
 else window.scrollTo(0,0)
}
watch(()=>[user.value?.id,boot.value.manage],()=>{delete inbox.value.backup;backupHeadline.value=''},{flush:'sync'})
const unread=computed(()=>Object.values(inbox.value).reduce((total,row)=>total+(Number.isSafeInteger(row.value)&&row.value>0?row.value:0),0));
const noticesIncomplete=computed(()=>Object.values(inbox.value).some(row=>row.failed));
const directoryCompany=ref<number>(),directorySection=ref('department');
function goDirectory(key:string,companyId?:number){
 if(busy.value)return;
 directoryCompany.value=companyId;
 directorySection.value=key==='configuration'&&nav.value==='users'?'group':'department';
 void navigate(key)
}
async function directoryChanged(){
 await run(async()=>{boot.value=await api('bootstrap');user.value=boot.value.user})
}
function routeTo(key:string){
 if(['companies','users','configuration'].includes(key)){goDirectory(key);return}
 if(busy.value)return;
 processingOrigin.value='';
 titleOrigin.value='';
 if(key==='titles')titleEntry.value={};
 if(key==='title-sets')setEntry.value={};
 setOrigin.value='';
 if(key==='processing')processingQuery.value={};
 if(key==='issues'){issueTarget.value='';issueNoticeSequence.value=undefined}
 if(key==='tracking')trackingView.value='assigned';
 if(key==='content-search')textFilters.value='';
 if(key==='transfers')transferDocumentId.value='';
 void navigate(key)
}
const loginForm=ref({username:'',password:'',remember:false});
const demoMode=ref(false),accountOpen=ref(false),metadataOpen=ref(false),compareOpen=ref(false);
const trackingView=ref('assigned'),reminderRevision=ref(0);
const processingQuery=ref<any>({}),processingOrigin=ref('');
const titleEntry=ref<any>({}),titleOrigin=ref('');
const setEntry=ref<any>({}),setOrigin=ref('');
function enterSets(value:any={}){
 if(busy.value)return;
 setEntry.value=value;setOrigin.value='';titleOrigin.value='';processingOrigin.value='';
 void navigate('title-sets')
}
async function openSetDocument(item:any,id:string){
 if(busy.value)return;
 await run(async()=>{
  await openDoc(item.id,false,'focus',item.iteration);
  setEntry.value={id};setOrigin.value=item.id;nav.value='library'
 })
}
function enterTitles(attachment=''){
 if(busy.value)return;
 processingOrigin.value='';titleOrigin.value='';
 titleEntry.value=attachment?{attachment}:{intake:true};
 void navigate('titles')
}
async function openTitleDocument(item:any,filter:any){
 await run(async()=>{
  await openListedDocument({id:item.document,selected_iteration_id:item.iteration,query_basis:'active'},item.attachment);
  titleEntry.value={filter};titleOrigin.value=item.document;nav.value='library'
 })
}
async function openProcessedFile(row:any,id:string){
 await run(async()=>{
  await openListedDocument(row,id);
  processingOrigin.value=row.id;nav.value='library';
 })
}
function openProcessing(){
 if(busy.value||!doc.value)return;
 processingQuery.value={q:doc.value.code,kind:'step',basis:viewingCurrent.value?'released':'active'};
 void navigate('processing')
}
function stopPreview(){
 clearDocument();items.value=[];total.value=0;appliedSearch.value='';
 error.value='此版本已不可访问，请重新查询。'
}
const extraPdfOptions=ref<any[]>([]),pdfOptionsPage=ref(0),pdfOptionsMore=ref(false);
const comparisonFiles=computed(()=>(doc.value?.revisions||[]).flatMap((r:any)=>r.iterations.flatMap((i:any)=>i.files.filter((f:any)=>f.name.toLowerCase().endsWith('.pdf')).map((f:any)=>({id:f.id,label:r.label+'.'+i.number+' · '+f.path})))));
const nav=ref('library'),items=ref<any[]>([]),total=ref(0),q=ref(''),scope=ref(''),filterStatus=ref(''),page=ref(1);
const engineeringTarget=ref(''),cadTarget=ref<any>(null),engineeringEntry=ref<any>(null);
const manufacturingTarget=ref<any>(null);
const emptySearch=()=>({basis:'active',match:'',personal:'',subtree:'',author:'',checked_from:'',checked_to:'',released_from:'',released_to:'',owner:'',namespace:'',category:'',format:'',verification:'',created_from:'',created_to:'',lock:'',sort:'newest',attributes:[] as any[]});
const advanced=ref<any>(emptySearch()),appliedSearch=ref('');
const doc=ref<any>(null),selectedIteration=ref(''),selectedFile=ref(''),tab=ref('files');
const modal=ref(''),createForm=ref<any>({title:'',code:'',namespace:'RT',legacy_code:'',category:'机械零件',scope_id:''});
const reason=ref(''),packet=ref<any[]>([]),pairConfirmed=ref(false),reviewer=ref(''),approver=ref(''),comment=ref(''),snapshot=ref<any>(null);
const kept=ref<string[]>([]),omissionsConfirmed=ref(false),uploadProgress=ref(''),discardPending=ref(false);
let uploadSerial=0;
const comparison=ref<any>(null),comparisonError=ref(''),restoreSource=ref<any>(null);
let documentGeneration=0,workspaceGeneration=0;
const reviewDueOn=ref(''),approvalDueOn=ref(''),approvalDueRevision=ref(0);
watch(()=>[user.value?.id,user.value?.role,doc.value?.id,doc.value?.version,selectedIteration.value],()=>{
 reviewDueOn.value='';approvalDueOn.value='';
},{flush:'sync'});
const documentLoading=ref(false);
const pdfChoices=computed(()=>Array.from(new Map([...comparisonFiles.value,...extraPdfOptions.value].map((p:any)=>[p.id,p])).values()));
async function pdfOptions(more=false){if(busy.value||!doc.value)return;if(!more&&compareOpen.value){compareOpen.value=false;return}
 await run(async()=>{const id=doc.value.id,ticket=documentGeneration,n=more?pdfOptionsPage.value+1:1;
 try{const r=await api('documents/'+id+'/comparison-options?page='+n);if(ticket!==documentGeneration||doc.value?.id!==id)return;
 extraPdfOptions.value=more?[...extraPdfOptions.value,...r.items]:r.items;pdfOptionsPage.value=n;pdfOptionsMore.value=r.more;
 if(pdfChoices.value.length<2)throw Error('当前权限下没有第二份可对照的 PDF');compareOpen.value=true
 }catch(e){extraPdfOptions.value=[];pdfOptionsMore.value=false;compareOpen.value=false;throw e}
 })}
const documentIdentity=()=>[user.value?.id||'',user.value?.role||'',!!user.value?.must_change_password,user.value?.role_generation||''].join(':');
function clearDocument(){
 documentGeneration++;documentLoading.value=false;versionCompare.value=false;moreTools.value=false;doc.value=null;selectedIteration.value='';selectedFile.value='';modal.value='';
 snapshot.value=null;comparison.value=null;comparisonError.value='';restoreSource.value=null;packet.value=[];attributeDraft.value={};
 kept.value=[];omissionsConfirmed.value=false;uploadProgress.value='';discardPending.value=false;
 metadataOpen.value=false;compareOpen.value=false;extraPdfOptions.value=[];pdfOptionsPage.value=0;pdfOptionsMore.value=false;drawingLinkOpen.value=false;issueOpen.value=false;
 reviewer.value='';approver.value='';reason.value='';comment.value='';
}
watch(documentIdentity,clearDocument,{flush:'sync'});
watch(nav,()=>{if(documentLoading.value)clearDocument()},{flush:'sync'});
onBeforeUnmount(clearDocument);

const admin=ref<any>({items:[],groups:[],scopes:[],users:[],departments:[],projects:[]}),events=ref<any[]>([]);
const grantActions:Record<string,string>={
  view:'查看资料',preview:'在线预览',download:'下载原件',download_pdf:'下载 PDF',history:'查看历史',
  create:'建档',edit:'编辑与检入',submit:'送审',review:'审核',approve:'批准',publish:'正式发布',void:'作废',
  manufacturing_use:'制造使用',manufacturing_export:'制造导出',manage:'管理',unlock:'解锁',audit:'查看审计'
 };
 const grantLabel=(name:string)=>name==='*'?'全部角色允许的动作':grantActions[name]||name;
 const grantTarget=ref('scope');
 const grant=ref<any>({group_id:'',scope_id:'',document_id:'',actions:[],deny:false,reason:'',expires:''});
const membershipForm=ref<any>({user_id:'',group_id:'',remove:false});
watch(grantTarget,()=>{grant.value.scope_id='';grant.value.document_id=''}, {flush:'sync'});
 const grantReady=computed(()=>!!grant.value.group_id&&!!grant.value.reason.trim()&&grant.value.actions.length>0&&
  (grantTarget.value==='scope'?!!grant.value.scope_id:/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(grant.value.document_id.trim())));
 const importKey=ref('SYNTHETIC-BATCH-001'),importText=ref(''),importResult=ref<any>(null),unlockForm=ref({id:'',reason:''});
const transferDocumentId=ref('');const unlockReview=ref<any>(null);watch(()=>unlockForm.value.id,()=>unlockReview.value=null,{flush:'sync'});
watch(()=>[importKey.value,importText.value],()=>importResult.value=null,{flush:'sync'});
const workbenchQuery=ref('');
const workbenchData=ref<any>({items:[],counts:{},labels:{},kind:'',page:1,total:0,page_size:50}),workbenchKind=ref(''),workbenchPage=ref(1),operationsData=ref<any>({}),attributeDraft=ref<any>({});
const operationsPending=ref(false),operationsError=ref('');
let operationsGeneration=0,operationsController:AbortController|null=null;
const operationsIdentity=()=>[user.value?.id||'',user.value?.role||'',(user.value?.actions||[]).join(','),!!user.value?.must_change_password,!!boot.value.manage,nav.value==='operations'].join(':');
function clearOperations(){operationsGeneration++;operationsController?.abort();operationsController=null;operationsData.value={};operationsPending.value=false;operationsError.value=''}
watch(operationsIdentity,clearOperations,{flush:'sync'});
onBeforeUnmount(clearOperations);
async function loadOperations(){
 if(!user.value||user.value.must_change_password||!boot.value.manage||nav.value!=='operations'){clearOperations();return}
 if(operationsPending.value)return;
 const identity=operationsIdentity(),ticket=++operationsGeneration;operationsController=new AbortController();operationsPending.value=true;operationsError.value='';operationsData.value={};
 const current=()=>ticket===operationsGeneration&&identity===operationsIdentity();
 try{
  const response=await fetch('/api/operations',{credentials:'same-origin',cache:'no-store',signal:operationsController.signal});if(!current())return;
  if(response.status===401){user.value=null;resetWorkspace();error.value='登录已失效，请重新登录';return}
  let data:any;try{data=await response.json()}catch{throw Object.assign(Error(),{status:response.status})}if(!current())return;
  if(data?.code==='password_change_required'){resetWorkspace();if(user.value)user.value={...user.value,must_change_password:true};return}
  if(!response.ok)throw Object.assign(Error(),{status:response.status,maintenance:response.status===503&&data?.error==='正在备份维护，请稍后重试'});
  if(!data?.disk||!data.backup||!Array.isArray(data.warnings)||!data.preview_jobs||!Array.isArray(data.limits))throw Error();
  operationsData.value=data;
 }catch(failure:any){if(current()){operationsData.value={};operationsError.value=failure.maintenance?'正在备份维护，请稍后重试。':[403,404].includes(failure.status)?'当前账号无法查看运行状态，请核对管理员权限。':'暂时无法读取运行状态，请稍后刷新或联系维护人员。'}}
 finally{if(current()){operationsPending.value=false;operationsController=null}}
}
const roles:any={engineer:'研发设计',reviewer:'校对 / 审核',approver:'技术批准',controller:'文控发布',production:'生产查阅',admin:'系统管理',auditor:'审计'};
const states:any={PENDING_REVIEW:'待审核',HISTORICAL:'历史迭代',DRAFT:'草稿',REVIEW:'审核中',APPROVAL:'待批准',APPROVED:'已批准待发布',RELEASED:'已发布',SUPERSEDED:'已替代',VOID:'已作废',REJECTED:'已驳回',CANCELLED:'已撤回',PENDING:'等待转换',RUNNING:'正在转换',SUCCESS:'预览就绪',FAILED:'转换失败'};
const head=computed(()=>doc.value?.revisions[0]);
const versionState=(record:any,revision:any)=>record.is_revision_head===false?'HISTORICAL':record.approval_stage||revision.status;
const iteration=computed(()=>doc.value?.revisions.flatMap((r:any)=>r.iterations.map((i:any)=>({...i,label:r.label,status:versionState(i,r)}))).find((i:any)=>i.id===selectedIteration.value));
const onWorkHead=computed(()=>user.value?.role!=='production'&&doc.value?.history_window?.mode!=='history'&&
 (!selectedIteration.value||!!iteration.value&&iteration.value.is_work_head!==false));
const viewingCurrent=computed(()=>iteration.value?.is_current_release===true);
const viewingTitle=computed(()=>iteration.value?.metadata?.title||doc.value?.title);
const viewingCategory=computed(()=>iteration.value?.metadata?.category||doc.value?.category);
const moreTools=ref(false),versionCompare=ref(false);
watch([selectedIteration,selectedFile],()=>{compareOpen.value=false;extraPdfOptions.value=[];pdfOptionsMore.value=false;pdfOptionsPage.value=0},{flush:'sync'});
watch(selectedIteration,()=>{metadataOpen.value=false;drawingLinkOpen.value=false;issueOpen.value=false;moreTools.value=false},{flush:'sync'});
async function switchVersion(kind:'work'|'formal'){
 if(busy.value||!doc.value)return;
 await run(async()=>{
  await openDoc(doc.value.id,false,'focus');
  const all=doc.value.revisions.flatMap((r:any)=>r.iterations);
  const target=all.find((i:any)=>kind==='work'?i.is_work_head:i.is_current_release);
  if(!target&&kind==='formal'){clearDocument();throw Error('当前正式版已变化，请重新查询')}
  chooseIteration(target?.id||'');
  if(typeof window!=='undefined')window.scrollTo?.(0,0)
 })
}
const file=computed(()=>iteration.value?.files.find((f:any)=>f.id===selectedFile.value));
const latestApproval=computed(()=>doc.value?.approvals[0]);
const needsResubmission=computed(()=>iteration.value&&head.value?.status==='DRAFT'&&
 doc.value?.approvals?.some((a:any)=>a.iteration_id===iteration.value.id&&['REJECTED','CANCELLED'].includes(a.status)));
const pendingLabel=(a:any)=>a.published?.current?'当前正式版':states[a.display_status||a.status]||a.status;
const attributeTemplate=computed(()=>(boot.value.attribute_templates||[]).find((t:any)=>t.category===doc.value?.category)||(boot.value.attribute_templates||[]).find((t:any)=>t.id==='general-v1'));
const attributeSummary=computed(()=>Object.entries(iteration.value?.metadata?.attributes||{}).map(([key,value])=>({key,value,label:iteration.value.metadata.attribute_template?.fields?.find((f:any)=>f.key===key)?.label||key})));
const allow=(a:string)=>doc.value?.actions.includes(a);
const canCheckOut=computed(()=>allow('edit') && head.value?.status==='DRAFT' && (!doc.value.lock||doc.value.lock.expired));
const canCheckIn=computed(()=>allow('edit') && head.value?.status==='DRAFT' && doc.value.lock?.mine && !doc.value.lock.expired);
const canRestore=computed(()=>['edit','history','download'].every(allow) && (['RELEASED','VOID'].includes(head.value?.status)||canCheckIn.value));
const date=(v:string)=>new Date(v).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
const bytes=(v:number)=>v<1024*1024?(v/1024).toFixed(1)+' KB':(v/1024/1024).toFixed(1)+' MB';
function treeLines(nodes:any[],depth=0):any[]{return (nodes||[]).flatMap(n=>[{name:n.name,depth},...treeLines(n.children,depth+1)])}
function resetWorkspace(){
  directoryCompany.value=undefined;directorySection.value='department';
  workspaceGeneration++;clearDocument();clearOperations();inbox.value={};backupHeadline.value='';textFilters.value='';
  executionNoticeRevision.value=0;executionTarget.value='';
  distributionReminderRevision.value=0;distributionTarget.value='';distributionTask.value='';distributionDrawing.value=null;verificationTarget.value='';
  issueNoticeRevision.value=0;issueNoticeSequence.value=undefined;
  issueDueNoticeRevision.value=0;
  drawingTarget.value='';drawingLinkOpen.value=false;issueTarget.value='';issueOpen.value=false;
  manufacturingTarget.value=null;voidTarget.value=null;
  noticeRevision.value=0;basket.value=[];trackingView.value='assigned';reminderRevision.value=0;
  accountOpen.value=false;metadataOpen.value=false;compareOpen.value=false;extraPdfOptions.value=[];pdfOptionsPage.value=0;pdfOptionsMore.value=false;
  processingOrigin.value='';processingQuery.value={};titleEntry.value={};titleOrigin.value='';setEntry.value={};setOrigin.value='';
  engineeringTarget.value='';cadTarget.value=null;engineeringEntry.value=null;advanced.value=emptySearch();appliedSearch.value='';
  boot.value={scopes:[],companies:[],actions:[]};nav.value='library';doc.value=null;items.value=[];total.value=0;
  selectedIteration.value='';selectedFile.value='';tab.value='files';q.value='';scope.value='';filterStatus.value='';page.value=1;
  modal.value='';snapshot.value=null;comparison.value=null;comparisonError.value='';restoreSource.value=null;packet.value=[];pairConfirmed.value=false;reason.value='';comment.value='';reviewer.value='';approver.value='';message.value='';
  admin.value={items:[],groups:[],scopes:[],users:[],departments:[],projects:[]};events.value=[];
  importText.value='';importResult.value=null;importKey.value='SYNTHETIC-BATCH-001';unlockForm.value={id:'',reason:''};transferDocumentId.value='';unlockReview.value=null;
  createForm.value={title:'',code:'',namespace:'RT',legacy_code:'',category:'机械零件',scope_id:''};
  grantTarget.value='scope';grant.value={group_id:'',scope_id:'',document_id:'',actions:[],deny:false,reason:'',expires:''};
  membershipForm.value={user_id:'',group_id:'',remove:false};
  workbenchData.value={items:[],counts:{},labels:{},kind:'',page:1,total:0,page_size:50};workbenchKind.value='';workbenchQuery.value='';workbenchPage.value=1;operationsData.value={};attributeDraft.value={};
}
async function api(path:string,data?:any,headers?:Record<string,string>,signal?:AbortSignal){
  const actor=documentIdentity(),epoch=workspaceGeneration;
  const current=()=>actor===documentIdentity()&&epoch===workspaceGeneration;
  const options:any={credentials:'same-origin',cache:'no-store',signal};
  if(data!==undefined){options.method='POST';options.headers={...headers,'X-CSRFToken':csrf.value};if(data instanceof FormData)options.body=data;else if(data instanceof Blob){options.headers['Content-Type']='application/octet-stream';options.body=data}else{options.headers['Content-Type']='application/json';options.body=JSON.stringify(data)}}
  if(user.value?.role_generation)options.headers={...options.headers,'X-EDM-Role-Generation':String(user.value.role_generation)};
  const response=await fetch('/api/'+path,options);
  if(!current())throw Error('页面或账号已变化，请重新操作');
  if(response.status===401){user.value=null;resetWorkspace();throw Error('登录已失效或账号密码不正确，请重新登录')}
  let result:any;
  try{result=await response.json()}catch{throw Object.assign(Error(response.status===403?'请求校验失败，请刷新页面后重试':'服务暂时无法响应，请稍后重试'),{status:response.status})}
  if(!current())throw Error('页面或账号已变化，请重新操作');
  if(result.code==='role_context_stale'){roleSwitched();throw Error('岗位已切换，请重新登录')}
  if(result.code==='password_change_required'&&user.value){resetWorkspace();user.value={...user.value,must_change_password:true}}
  if(!response.ok)throw Object.assign(Error(result.error||'服务暂时无法响应，请稍后重试'),{status:response.status});
  return result;
}
async function run(fn:()=>Promise<any>,success=''){if(busy.value)return;busy.value=true;error.value='';message.value='';try{await fn();if(success)message.value=success}catch(e:any){error.value=e.message}finally{busy.value=false}}
function searchParameters(){const params=new URLSearchParams({q:q.value,scope:String(scope.value),status:filterStatus.value});for(const [key,value] of Object.entries(advanced.value))if(key==='attributes'){if((value as any[]).length)params.set(key,JSON.stringify(value))}else if(value!==''&&value!==null)params.set(key,String(value));return params}
const personalViews=computed(()=>[
 ['all','全部资料'],['favorites','我的收藏'],['watching','我关注的'],['recent','最近查看'],
 ...(boot.value.actions.includes('edit')?[['mine','我的检出'],['authored','我检入的'],['created','我创建的']]:[])
]);
const quickView=computed(()=>advanced.value.lock==='mine'?'mine':advanced.value.personal||'all');
const panel=ref(''),textFilters=ref('');
async function searchWithin(){
 if(busy.value||searchDirty.value||!appliedSearch.value)return;
 textFilters.value=appliedSearch.value;
 await navigate('content-search')
}
const appliedTotal=computed(()=>Math.max(1,Math.ceil(total.value/50)));
const hasFilters=computed(()=>!!(q.value||scope.value||filterStatus.value||Object.entries(advanced.value).some(([key,v])=>
 key==='attributes'?(v as any[]).length:!['basis','sort'].includes(key)&&v)));
const canBatch=computed(()=>boot.value.actions?.some((a:string)=>['download','download_pdf','submit','edit'].includes(a)));
function togglePanel(key:string){panel.value=panel.value===key?'':key}
watch(()=>basket.value.length,n=>{if(!n&&panel.value==='basket')panel.value=''});
watch([nav,documentIdentity],()=>{panel.value='';if(typeof window!=='undefined')window.scrollTo?.(0,0)});
function viewScope(id:string){
 if(busy.value)return;
 if(id==='recent')advanced.value.sort='recent';
 else if(advanced.value.personal==='recent'&&advanced.value.sort==='recent')advanced.value.sort='newest';
 advanced.value.personal=['all','mine'].includes(id)?'':id;
 advanced.value.lock=id==='mine'?'mine':'';
 if(id==='mine'){advanced.value.basis='active';advanced.value.released_from='';advanced.value.released_to=''}
 void queryLibrary()
}
function changeBasis(value:string){
 if(busy.value||user.value?.role==='production')return;
 advanced.value.basis=value;
 if(value==='released'){filterStatus.value='';advanced.value.lock=''}
 else{advanced.value.released_from='';advanced.value.released_to=''}
 void queryLibrary()
}
function resetSearch(){
 if(busy.value)return;
 q.value='';scope.value='';filterStatus.value='';
 advanced.value={...emptySearch(),basis:user.value?.role==='production'?'released':advanced.value.basis};
 void queryLibrary()
}
function orderLibrary(sort:string){if(!busy.value){advanced.value.sort=sort;void queryLibrary()}}
const folderOptions=computed(()=>{
 const scopes:any[]=boot.value.scopes||[],all=new Set(scopes.map(s=>s.id)),seen=new Set(),out:any[]=[];
 function append(row:any,depth:number){
  if(seen.has(row.id))return;
  seen.add(row.id);
  out.push({...row,indent:'　'.repeat(Math.min(depth,6))+(depth?'└ ':'')});
  for(const child of scopes.filter(s=>s.parent_id===row.id))append(child,depth+1)
 }
 for(const row of scopes.filter(s=>!all.has(s.parent_id)))append(row,0);
 for(const row of scopes)append(row,0);
 return out
});
const searchDirty=computed(()=>searchParameters().toString()!==appliedSearch.value);
async function queryLibrary(){if(!busy.value)await run(()=>loadList(1))}
async function changeLibraryPage(next:number){if(!busy.value)await run(()=>loadList(searchDirty.value?1:next))}
async function loadList(requested=page.value){
 const params=searchParameters(),signature=params.toString();
 try{
  if(signature.length>7000)throw Error('查询条件过长，请缩短关键词或属性值');
  params.set('page',String(requested));let data=await api('documents?'+params);
  const last=Math.max(1,Math.ceil(data.total/50));if(requested>last){requested=last;params.set('page',String(last));data=await api('documents?'+params)}
  if(signature!==searchParameters().toString()){items.value=[];total.value=0;appliedSearch.value='';return}
  page.value=requested;items.value=data.items;total.value=data.total;appliedSearch.value=signature
 }catch(e){items.value=[];total.value=0;appliedSearch.value='';throw e}
}
async function openListedDocument(row:any,attachmentId=''){
 if(typeof window!=='undefined')listScroll=window.scrollY||0;
 panel.value='';
 await openDoc(row.id,false,'focus',row.selected_iteration_id||'');
 if(row.selected_iteration_id){
  const target=doc.value.revisions.flatMap((r:any)=>r.iterations).find((i:any)=>i.id===row.selected_iteration_id);
  if(!target||(attachmentId&&!target.files.some((f:any)=>f.id===attachmentId))||
     (row.query_basis==='released'&&target.is_current_release===false)||
     (row.query_basis==='active'&&target.is_work_head===false)){
   clearDocument();throw Error('查询所指版本已不可访问，请刷新查询结果')
  }
  chooseIteration(row.selected_iteration_id);
  if(attachmentId)selectedFile.value=attachmentId
 }else if(row.version!==undefined&&doc.value.version!==row.version){
  clearDocument();throw Error('图纸已有变化，请刷新查询结果')
 }
 if(typeof window!=='undefined')window.scrollTo?.(0,0)
}
async function download(path:string,filename:string,data?:any,current?:()=>boolean){
 const actor=documentIdentity(),options:any={credentials:'same-origin',cache:'no-store'};
 if(data!==undefined){options.method='POST';options.headers={'Content-Type':'application/json','X-CSRFToken':csrf.value};options.body=JSON.stringify(data)}
 if(user.value?.role_generation)options.headers={...options.headers,'X-EDM-Role-Generation':String(user.value.role_generation)};
 const response=await fetch('/api/'+path,options);if(documentIdentity()!==actor)throw Error('账号已变化，已停止下载');
 if(current&&!current())throw Error('页面或筛选已变化，已停止下载');
 if(response.status===401){user.value=null;resetWorkspace();throw Error('登录已失效，请重新登录')}
 if(!response.ok){let detail:any={};try{detail=await response.json()}catch{}if(response.status===403&&detail.code==='password_change_required'){resetWorkspace();if(user.value)user.value.must_change_password=true}throw Error(detail.error||'导出失败，请刷新后重试')}
 const content=await response.blob();if(documentIdentity()!==actor)throw Error('账号已变化，已停止下载');
 if(current&&!current())throw Error('页面或筛选已变化，已停止下载');
 const url=URL.createObjectURL(content),anchor=document.createElement('a');anchor.href=url;anchor.download=filename;anchor.style.display='none';document.body.appendChild(anchor);try{anchor.click()}finally{anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)}
}
function replaceBasket(rows:any[]){if(busy.value)return;panel.value='basket';basket.value=rows.map(row=>({...row}));message.value='已载入固定版本资料集，请核对下载清单';}
function inBasket(id:string){return basket.value.some(row=>row.iteration_id===id)}
function removeBasket(id:string){basket.value=basket.value.filter(row=>row.iteration_id!==id)}
function addBasket(row:any){
 const id=row.selected_iteration_id;if(!id)throw Error('请先检入文件，再加入下载清单');if(inBasket(id))return;
 if(basket.value.length>=50)throw Error('一次最多选择 50 个版本，请先下载或移除部分资料');
 basket.value=[...basket.value,{document_id:row.id,iteration_id:id,namespace:row.namespace,code:row.code,title:row.title,version:row.revision+'.'+row.iteration}];
}
function toggleBasket(row:any){if(inBasket(row.selected_iteration_id))removeBasket(row.selected_iteration_id);else addBasket(row)}
function removePage(){
 if(busy.value||searchDirty.value)return;
 const ids=new Set(items.value.map(row=>row.selected_iteration_id));
 basket.value=basket.value.filter(row=>!ids.has(row.iteration_id))
}
function showBasket(){panel.value='basket';if(typeof window!=='undefined')window.scrollTo?.(0,0)}
async function favoriteFromList(row:any){
 if(busy.value||searchDirty.value||!items.value.includes(row))return;
 await run(async()=>{
  await api('personal/favorites',{document_id:row.id,enabled:!row.favorite});
  if(panel.value==='personal')panel.value='';
  await loadList()
 })
}
function addPage(){const rows=items.value.filter(row=>row.selected_iteration_id&&!inBasket(row.selected_iteration_id));if(rows.length+basket.value.length>50)throw Error('本页加入后超过 50 个版本，请分批选择');rows.forEach(addBasket)}
function addCurrent(){if(!doc.value||!iteration.value)return;addBasket({...doc.value,title:iteration.value.metadata?.title||doc.value.title,selected_iteration_id:iteration.value.id,revision:iteration.value.label,iteration:iteration.value.number})}

function openUsageTarget(row:any){if(busy.value||!['items','boms','changes'].includes(row.kind))return;executionTarget.value='';engineeringTarget.value='';engineeringEntry.value={section:row.kind,id:row.id,iteration_id:row.iteration_id||''};doc.value=null;modal.value='';snapshot.value=null;nav.value='engineering'}
async function init(){
 boot.value=await api('bootstrap');user.value=boot.value.user;
 if(user.value.role==='production')advanced.value.basis='released';
 if(typeof window!=='undefined'&&new URLSearchParams(window.location?.search||'').has('verify')){
  applyDrawingEntry();return
 }
 if(boot.value.manage&&!boot.value.actions.includes('view')&&nav.value==='library'){
  applyDrawingEntry();
  if(nav.value==='library'){nav.value='users'}
  return
 }
 await loadList();applyDrawingEntry()
}
function applyDrawingEntry(){
 const query=new URLSearchParams(typeof window==='undefined'?'':window.location?.search||'');
 if(query.has('verify')){
  const value=query.get('verify')||'';
  if(query.getAll('verify').length!==1||query.has('drawing')||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value))
    throw Error('副本核验链接无效，请扫描本件二维码或手动输入核验编号');
  verificationTarget.value=value.toLowerCase();nav.value='verify';return
 }
 if(!query.has('drawing'))return;
 const id=query.get('drawing')||'';
 if(query.getAll('drawing').length!==1||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id))throw Error('查图链接无效，请重新获取正式图纸链接');
 drawingTarget.value=id.toLowerCase();nav.value='drawing';
}
function updateVerificationAddress(id:string){
 verificationTarget.value=id;
 if(typeof window==='undefined'||!window.history)return;
 const url=new URL(window.location.href);
 if(id){url.searchParams.delete('drawing');url.searchParams.set('verify',id)}
 else url.searchParams.delete('verify');
 window.history.replaceState(null,'',url.pathname+url.search+url.hash)
}
watch(nav,(value,previous)=>{
 if(previous==='verify'&&value!=='verify'){
  verificationTarget.value='';updateVerificationAddress('')
 }
});
function closeDrawingEntry(){drawingTarget.value='';nav.value='library';if(typeof window!=='undefined'&&window.history){const url=new URL(window.location.href);url.searchParams.delete('drawing');window.history.replaceState(null,'',url.pathname+url.search+url.hash)}}
async function signIn(){
 await run(async()=>{
  const credentials={...loginForm.value};
  const fresh=await api('session');
  if(fresh.user){
   loginForm.value.password='';
   loginForm.value.remember=false;
   throw Error('本浏览器已有登录会话，请刷新页面核实当前账号。')
  }
  if(!fresh.csrf)throw Error('无法获取登录校验信息，请检查站点连接后重试。');
  if(credentials.username!==loginForm.value.username||credentials.password!==loginForm.value.password||credentials.remember!==loginForm.value.remember)
   throw Error('登录信息已更改，请重新点击登录。');
  csrf.value=fresh.csrf;
  const result=await api('login',credentials);
  loginForm.value.password='';
  loginForm.value.remember=false;
  resetWorkspace();user.value=result.user;csrf.value=result.csrf;
  if(!user.value.must_change_password)await init()
 })
}
async function passwordSaved(value:any){user.value=value.user;csrf.value=value.csrf;accountOpen.value=false;await run(init,'密码已更新')}
async function submissionsSaved(result:any){await run(async()=>{await loadList()},'已送审 '+result.submitted+' 份图纸，可在“审批跟踪 / 我发起的”查看进度')}
function openSubmittedFlows(){trackingView.value='started';navigate('tracking')}
async function attributesBatchSaved(result:any){await run(async()=>{const changed=new Map(result.items.map((row:any)=>[row.document_id,row]));basket.value=basket.value.map((row:any)=>{const next:any=changed.get(row.document_id);return next?{...row,iteration_id:next.iteration_id,version:next.revision+'.'+next.iteration}:row});await loadList()},'已保存 '+result.updated+' 份新草稿，跳过 '+result.unchanged+' 份未变化资料；清单已同步到新版本')}
async function metadataSaved(){metadataOpen.value=false;await run(async()=>{
 if(doc.value)await openDoc(doc.value.id,false,'focus');await loadList()
},'已保存新的草稿信息')}
async function watchBasket(){await run(async()=>{const ids=[...new Set(basket.value.map(row=>row.document_id))];await api('document-watches/batch',{document_ids:ids});noticeRevision.value++;if(doc.value&&ids.includes(doc.value.id))await refreshDoc();else if(advanced.value.personal==='watching')await loadList()},'已关注清单中的图纸，后续正式发布和作废将显示在图纸动态中')}
async function toggleWatch(){await run(async()=>{const target={document_id:doc.value.id,enabled:!doc.value.watching};await api('document-watches',target);noticeRevision.value++;await refreshDoc()},'图纸关注已更新')}
async function openDocumentNotice(target:any){await run(async()=>{await openDoc(target.document_id);if(!doc.value.revisions.some((r:any)=>r.iterations.some((it:any)=>it.id===target.iteration_id))){doc.value=null;throw Error('该版本已不可访问，请刷新动态')}chooseIteration(target.iteration_id);nav.value='library'})}
async function toggleFavorite(){await run(async()=>{await api('personal/favorites',{document_id:doc.value.id,enabled:!doc.value.favorite});await refreshDoc()})}
async function applySavedSearch(params:any){
 if(busy.value)return;
 if(user.value?.role==='production'&&(params.lock||(params.status&&params.status!=='RELEASED'))){
  error.value='这条查询包含工作稿条件，生产账号只能查阅当前正式版。';return
 }
 const next=emptySearch();
 for(const key of Object.keys(next)){
  if(params[key]!==undefined)(next as any)[key]=key==='attributes'?JSON.parse(params[key]):params[key]
 }
 if(user.value?.role==='production')next.basis='released';
 panel.value='';clearDocument();q.value=params.q||'';scope.value=params.scope||'';
 filterStatus.value=next.basis==='released'&&params.status==='RELEASED'?'':params.status||'';
 advanced.value=next;page.value=1;await run(loadList)
}
async function signOut(){await run(async()=>{await api('logout',{});user.value=null;resetWorkspace();const s=await api('session');csrf.value=s.csrf})}
async function openDoc(id:string,preserve=false,window='',pin='',historyPage=1){
 const previous=preserve&&doc.value?.id===id?{iteration:selectedIteration.value,file:selectedFile.value,tab:tab.value,reviewer:reviewer.value,approver:approver.value}:null;
 clearDocument();const ticket=documentGeneration,identity=documentIdentity();documentLoading.value=true;
 const current=()=>ticket===documentGeneration&&identity===documentIdentity();
 try{
  const params=new URLSearchParams();if(window){params.set('window',window);if(pin)params.set('iteration',pin);if(window==='history')params.set('history_page',String(historyPage))}const d=await api('documents/'+id+(params.size?'?'+params:''));if(!current())throw Error('图纸目标已变化，请重新打开');
  doc.value=d;const all=d.revisions.flatMap((r:any)=>r.iterations);
  const selected=pin||previous?.iteration;
  const blank=window!=='history'&&d.status==='DRAFT'&&!d.iteration&&all.some((i:any)=>i.is_work_head===false)&&!all.some((i:any)=>i.is_work_head);
  const chosen=all.find((i:any)=>i.id===selected)||(blank?undefined:all[0]);selectedIteration.value=chosen?.id||'';
  selectedFile.value=chosen?.files.find((f:any)=>f.id===previous?.file)?.id||chosen?.files.find((f:any)=>f.role==='pdf')?.id||chosen?.files[0]?.id||'';
  tab.value=previous?.tab||'files';
  reviewer.value=String(d.reviewers.find((u:any)=>String(u.id)===previous?.reviewer)?.id||d.reviewers.find((u:any)=>u.id===d.workflow_template?.definition?.reviewer_id)?.id||d.reviewers[0]?.id||'');
  approver.value=String(d.approvers.find((u:any)=>String(u.id)===previous?.approver)?.id||d.approvers.find((u:any)=>u.id===d.workflow_template?.definition?.approver_id)?.id||d.approvers[0]?.id||'');
 }catch(e){if(current())clearDocument();throw e}finally{if(current())documentLoading.value=false}
}
async function refreshDoc(){if(doc.value){const w=doc.value.history_window;await openDoc(doc.value.id,true,w?.mode==='all'?'':w?.mode||'',w?.mode==='focus'&&user.value?.role!=='production'?selectedIteration.value:'',w?.page||1)}await loadList()}
async function detailTab(next:string,n=1){if(busy.value||!doc.value)return;const d=doc.value;if(d.history_window?.mode&&d.history_window.mode!=='all'){
 const mode=next==='versions'?'history':next==='approval'?'approval':'focus',pin=mode==='history'?'':selectedIteration.value;
 await run(async()=>{await openDoc(d.id,true,mode,pin,n);tab.value=next});return
}tab.value=next}
async function openEngineeringDocument(target:any){await run(async()=>{await openDoc(target.document_id);chooseIteration(target.iteration_id);if(target.attachment_id)selectedFile.value=target.attachment_id;nav.value='library'})}
function openEngineeringChange(id:string){if(busy.value)return;executionTarget.value='';engineeringEntry.value=null;engineeringTarget.value=id;doc.value=null;modal.value='';snapshot.value=null;nav.value='engineering'}
async function viewHistorical(id:string){
 if(busy.value||!doc.value)return;
 if(doc.value.history_window?.mode==='history'){
  await run(async()=>{await openDoc(doc.value.id,false,'focus',id);chooseIteration(id)})
 }else{chooseIteration(id);tab.value='files'}
 if(typeof window!=='undefined')window.scrollTo?.(0,0)
}
function chooseIteration(id:string){selectedIteration.value=id;selectedFile.value=iteration.value?.files.find((f:any)=>f.role==='pdf')?.id||iteration.value?.files[0]?.id||''}
let listScroll=0;
async function backToList(){
 if(busy.value)return;
 const offset=listScroll;
 const toSet=!!setOrigin.value&&setOrigin.value===doc.value?.id;
 setOrigin.value='';
 const toTitles=!!titleOrigin.value&&titleOrigin.value===doc.value?.id;
 titleOrigin.value='';
 const toTasks=!!processingOrigin.value&&processingOrigin.value===doc.value?.id;
 processingOrigin.value='';
 clearDocument();
 if(toSet){nav.value='title-sets';return}
 if(toTitles){nav.value='titles';return}
 if(toTasks){nav.value='processing';return}
 // A visit can change the recent order. Grants and the production release can
 // also change while reading. Never unhide the cached grid on a failed refresh.
 items.value=[];total.value=0;appliedSearch.value='';
 await run(loadList);
 if(typeof window!=='undefined'&&nav.value==='library'&&!doc.value)void nextTick(()=>window.scrollTo?.(0,offset))
}
function closeModal(){
 if(busy.value)return;
 if(modal.value==='upload'&&(packet.value.length||kept.value.length||reason.value.trim())){
  discardPending.value=true;
  void nextTick(()=>discardAlert.value?.focus());
  return
 }
 cancelDialog()
}
function cancelDialog(){
 if(busy.value)return;
 modal.value='';packet.value=[];kept.value=[];pairConfirmed.value=false;uploadProgress.value='';
 discardPending.value=false;omissionsConfirmed.value=false;error.value=''
}
const discardAlert=ref<HTMLElement>(),modalElement=ref<HTMLElement>();
let previousFocus:HTMLElement|null=null;
watch(modal,async next=>{
 if(typeof document==='undefined'||!document.activeElement)return;
 if(next){
  if(!previousFocus)previousFocus=document.activeElement as HTMLElement;
  await nextTick();modalElement.value?.focus()
 }else{
  const previous=previousFocus;previousFocus=null;await nextTick();
  if(previous?.isConnected)previous.focus({preventScroll:true})
 }
});
function roleSwitched(){user.value=null;resetWorkspace();window.location.reload()}
async function goTransfer(){if(busy.value||!doc.value||!onWorkHead.value)return;transferDocumentId.value=doc.value.id;await navigate('transfers')}
function openUpload(){if(busy.value||!onWorkHead.value)return;reason.value='';error.value='';packet.value=[];kept.value=[];
 pairConfirmed.value=false;omissionsConfirmed.value=false;uploadProgress.value='';discardPending.value=false;
 attributeDraft.value={...(doc.value?.revisions.flatMap((r:any)=>r.iterations).find((i:any)=>i.metadata?.attributes)?.metadata.attributes||{})};modal.value='upload'}
function openReasonModal(name:string){if(busy.value)return;reason.value='';modal.value=name}
function newDoc(){if(busy.value)return;createForm.value={title:'',code:'',namespace:'RT',legacy_code:'',category:'机械零件',scope_id:boot.value.scopes.find((s:any)=>s.create&&String(s.id)===String(scope.value))?.id||String(boot.value.scopes.find((s:any)=>s.create)?.id||'')};modal.value='create'}
async function create(){await run(async()=>{const r=await api('documents',createForm.value);modal.value='';await loadList();await openDoc(r.id)},'图纸建档成功，下一步检出并上传原件')}
async function command(action:string,data:any={}){await run(async()=>{await api(`documents/${doc.value.id}/${action}`,{version:doc.value.version,...data});modal.value='';
 if(action==='new-revision'){await openDoc(doc.value.id,false,'focus');await loadList()}
 else await refreshDoc()
 },'操作已完成')}
const uploadSource=computed(()=>{
 const visible=doc.value?.revisions?.flatMap((r:any)=>r.iterations.map((i:any)=>({...i,label:r.label})))||[];
 return visible.find((i:any)=>i.is_work_head)||visible.find((i:any)=>i.is_current_release)||null
});
const retentionAllowed=computed(()=>!!uploadSource.value&&allow('download')&&allow('edit')&&
 !uploadSource.value.metadata?.cad_sources?.length&&!uploadSource.value.files.some((f:any)=>/\.(sldasm|zip)$/i.test(f.name)));
const keptFiles=computed(()=>uploadSource.value?.files.filter((f:any)=>kept.value.includes(f.id))||[]);
const omitted=computed(()=>uploadSource.value?.files.filter((f:any)=>!kept.value.includes(f.id)&&!packet.value.some(item=>item.path===f.path))||[]);
const fileLimit=computed(()=>boot.value.max_file_bytes||100*1024**2);
const packetLimit=computed(()=>boot.value.max_packet_bytes||250*1024**2);
const combinedSize=computed(()=>packet.value.reduce((sum,r)=>sum+r.file.size,0)+keptFiles.value.reduce((sum:number,r:any)=>sum+r.size,0));
const packetSummary=computed(()=>'完整清单 '+(packet.value.length+keptFiles.value.length)+' 份 · '+bytes(combinedSize.value)+
 '　上传 '+packet.value.length+' 份 · 沿用 '+keptFiles.value.length+' 份 · 不带入 '+omitted.value.length+' 份');
const attributesOnly=computed(()=>!packet.value.length&&retentionAllowed.value&&!!uploadSource.value?.is_work_head&&
 !!keptFiles.value.length&&!omitted.value.length&&uploadSource.value.id===selectedIteration.value);
const changedAttributes=computed(()=>{
 const original=uploadSource.value?.metadata?.attributes||{},next=attributeDraft.value;
 const clean=(value:any)=>typeof value==='string'?value.trim():value??'';
 return [...new Set([...Object.keys(original),...Object.keys(next)])].filter(k=>clean(original[k])!==clean(next[k]));
});
const packetIssue=computed(()=>{
 if(keptFiles.value.length!==kept.value.length||(kept.value.length&&!retentionAllowed.value))return '来源附件已变化，请重新选择。';
 if(attributesOnly.value)return changedAttributes.value.length?'':'已沿用全部文件。请修改技术属性或添加要替换的文件。';
 if(keptFiles.value.length+packet.value.length>20||combinedSize.value>packetLimit.value)return '完整清单超出普通检入限额，请减少文件或使用断点续传。';
 if(!packet.value.length)return retentionAllowed.value&&uploadSource.value?.is_work_head?'请添加新文件，或沿用全部附件后更新技术属性。':'请至少上传一份新文件。仅修改属性请使用“维护草稿信息”。';
 const paths=keptFiles.value.map((f:any)=>f.path.toLowerCase());
 for(const entry of packet.value){
  const {path,file,role,pairing_note}=entry;
  if(!path||path.split('/').pop()!==file.name||path.split('/').some((p:string)=>!p||p==='.'||p==='..')||/[\\:<>|"?*]/.test(path))return '请保留原文件名，并核对相对路径：'+file.name;
  const k=path.toLowerCase();
  if(paths.some((name:string)=>k===name||k.startsWith(name+'/')||name.startsWith(k+'/')))return '路径重复或冲突：'+path+'。请选择不同目录，或取消勾选同路径原件。';
  paths.push(k);
  if(['pdf','step'].includes(role)&&!pairing_note?.trim())return '请填写配套核验说明：'+file.name;
 }
 return ''
});
watch([packet,kept,attributeDraft],()=>{
 if(modal.value==='upload'&&!busy.value){pairConfirmed.value=false;omissionsConfirmed.value=false;discardPending.value=false;error.value=''}
},{deep:true,flush:'sync'});
function appendUploads(files:File[]){
 if(!files.length||busy.value)return;
 if(files.length+packet.value.length>20){error.value='新选择超过 20 份，已保留原有清单。';return}
 const invalid=files.find(f=>!f.size||f.size>fileLimit.value||f.name.length>240||
  (boot.value.archival_formats?.length&&!boot.value.archival_formats.includes('.'+f.name.split('.').pop()?.toLowerCase())));
 if(invalid){error.value=invalid.name+'：文件为空、格式或文件名不受支持，或超出普通上传限额。已保留此前的清单，大文件请使用断点续传。';return}
 if(files.reduce((s,f)=>s+f.size,packet.value.reduce((s,f)=>s+f.file.size,0))>packetLimit.value){
  error.value='新选择超过普通上传总量上限，已保留此前清单，请使用断点续传。';return
 }
 const added=files.map(file=>({file,uid:++uploadSerial,path:file.name,role:/\.pdf$/i.test(file.name)?'pdf':/\.(step|stp)$/i.test(file.name)?'step':'native',pairing_note:''}));
 packet.value=[...packet.value,...added]
}
function retentionPlan(){
 if(!keptFiles.value.length)return null;
 return {confirmed:true,source:uploadSource.value.id,
  keep:keptFiles.value.map((f:any)=>({id:f.id,sha256:f.sha256})),
  omit:uploadSource.value.files.filter((f:any)=>!kept.value.includes(f.id)).map((f:any)=>f.id)}
}
async function upload(){await run(async()=>{
  if(!pairConfirmed.value)throw Error('请先核对原件、配套文件及配置');
  if(packetIssue.value)throw Error(packetIssue.value);
  if(!reason.value.trim()||reason.value.length>500)throw Error('请填写 1—500 字的检入原因');
  if(omitted.value.length&&!omissionsConfirmed.value)throw Error('请核对不带入本次迭代的旧附件');
  if(!onWorkHead.value)throw Error('请先切回工作版本再检入');
  const target={id:doc.value.id,version:doc.value.version,token:doc.value.lock.token,reason:reason.value};
  if(attributesOnly.value){
   const current=doc.value;
   if(!canCheckIn.value||!current?.title||!current.category)throw Error('当前检出信息已变化，请先刷新。');
   uploadProgress.value='正在核对沿用文件与技术属性…';
   await api('documents/'+target.id+'/metadata',{version:target.version,token:target.token,reason:target.reason,
    title:current.title,category:current.category,attributes:{...attributeDraft.value}});
   modal.value='';kept.value=[];uploadProgress.value='';await openDoc(target.id);await loadList();return;
  }
  const files=packet.value.map(f=>({...f}));
  const form=new FormData();form.append('version',String(target.version));form.append('token',target.token);form.append('reason',target.reason);
  form.append('attributes',JSON.stringify(attributeDraft.value));
  const plan=retentionPlan();if(plan)form.append('attachment_plan',JSON.stringify(plan));
  const manifest=[];
  for(const f of files){
   uploadProgress.value='校验文件 '+(manifest.length+1)+' / '+files.length+' · '+f.file.name;
   const buffer=await f.file.arrayBuffer();const hash=Array.from(await (await import('./file_fingerprint')).sha256Bytes(buffer)).map(x=>x.toString(16).padStart(2,'0')).join('');form.append('files',f.file);manifest.push({path:f.path,role:f.role,pairing_note:f.pairing_note,sha256:hash,size:f.file.size})}
  uploadProgress.value='正在提交完整清单…';form.append('manifest',JSON.stringify(manifest));await api(`documents/${target.id}/checkin`,form);
  modal.value='';packet.value=[];kept.value=[];uploadProgress.value='';await openDoc(target.id);await loadList();
},'检入成功，原件与历史版本已保留')}
async function approvalAction(a:any,action:string,result?:string){await run(async()=>{await api(`approvals/${a.id}/${action}`,{result,comment:comment.value,reason:reason.value||comment.value});await refreshDoc()},action==='publish'?'正式版已发布':action==='withdraw'?'流程已撤回；修改后请重新检入送审':'审批决定已记录')}
async function loadSnapshot(a:any){
 if(a.iteration_id && doc.value?.history_window?.mode && doc.value.history_window.mode!=='all' && !doc.value.revisions.some((r:any)=>r.iterations.some((i:any)=>i.id===a.iteration_id))){
   await openDoc(doc.value.id,true,'approval',a.iteration_id);
 }
 const ticket=documentGeneration,id=doc.value?.id;const current=()=>ticket===documentGeneration&&id===doc.value?.id;
 snapshot.value=null;comparison.value=null;comparisonError.value='';
 const result=await api(`approvals/${a.id}/snapshot`);if(!current())return;
 snapshot.value=result;chooseIteration(a.iteration_id||result.manifest.items[0].id);modal.value='snapshot';
 try{const value=await api(`approvals/${a.id}/comparison`);if(current()&&snapshot.value?.id===result.id)comparison.value=value}
 catch(e:any){if(current()&&snapshot.value?.id===result.id)comparisonError.value=e.message;else if(!user.value)throw e}
}
function inspectSnapshotFile(iterationId:string,fileId:string){
 if(busy.value||modal.value!=='snapshot'||!doc.value||!snapshot.value)return;
 const manifest=snapshot.value.manifest;
 const pinned=manifest?.items?.find((item:any)=>item.id===iterationId)?.files?.find((file:any)=>file.id===fileId);
 const current=doc.value.revisions.flatMap((revision:any)=>revision.iterations).find((item:any)=>item.id===iterationId);
 const file=current?.files.find((f:any)=>f.id===fileId);
 if(manifest?.document?.id!==doc.value.id||!allow('preview')||!file||!pinned||file.sha256!==pinned.sha256||file.path!==pinned.path||
   (pinned.preview&&(file.preview?.source_hash!==pinned.preview.source_hash||file.preview?.status!=='SUCCESS'||
     file.preview?.converter!==pinned.preview.converter||file.preview?.id!==pinned.preview.job_id))){
  modal.value='';snapshot.value=null;error.value='快照文件与当前可查阅的版本不一致，请重新打开快照。';return;
 }
 chooseIteration(iterationId);selectedFile.value=fileId;tab.value='files';modal.value='';
 void nextTick(()=>{if(typeof window!=='undefined')window.scrollTo?.(0,0)});
}
async function showSnapshot(a:any){await run(()=>loadSnapshot(a))}
function openRestore(source:any,label:string){if(busy.value)return;reason.value='';restoreSource.value={id:source.id,label,number:source.number,files:source.files.length};modal.value='restore'}
async function restoreHistory(){await run(async()=>{
  if(!canRestore.value)throw Error('当前草稿须先由您检出，且需要历史与原件下载权限');
  if(!reason.value.trim())throw Error('请填写恢复依据与变更原因');
  const target={id:doc.value.id,version:doc.value.version,token:doc.value.lock?.token,source_iteration_id:restoreSource.value.id,reason:reason.value};
  const result=await api(`documents/${target.id}/restore`,target);modal.value='';await openDoc(target.id);chooseIteration(result.iteration_id);await loadList();
},'已从历史内容建立新草稿迭代；请核对后重新送审')}

async function loadWorkbench(){
 const requested={kind:workbenchKind.value,page:String(workbenchPage.value),q:workbenchQuery.value};
 workbenchData.value={items:[],counts:{},labels:{},available:[],kind:'',q:requested.q,page:1,total:0,page_size:50};
 const data=await api('workbench?'+new URLSearchParams(requested));
 workbenchData.value=data;workbenchKind.value=data.kind;workbenchPage.value=data.page
}
async function changeWorkbench(kind:string,page=1,q=workbenchQuery.value){
 if(busy.value)return;
 workbenchQuery.value=q;workbenchKind.value=kind;workbenchPage.value=page;
 await run(loadWorkbench)
}
async function recentlyReleased(){
 if(busy.value)return;
 nav.value='library';
 await applySavedSearch({basis:'released',sort:'released_desc'})
}
async function openTask(task:any){if(task.void_request_id){openVoid({kind:'document_void',id:task.void_request_id,snapshot_hash:task.snapshot_hash});return}await run(async()=>{
  const returned=task.kind==='returned';
  await openDoc(task.document_id,false,task.approval_id&&!returned?'approval':'focus',task.iteration_id||'');
  if(returned&&(doc.value.returned?.id!==task.approval_id||doc.value.returned?.iteration_id!==task.iteration_id)){
   clearDocument();await loadWorkbench();throw Error('退回图纸已变化，请核对最新待办')
  }
  if(task.iteration_id&&!doc.value.revisions.some((r:any)=>r.iterations.some((i:any)=>i.id===task.iteration_id))){
   clearDocument();throw Error('待办版本已不可用，请刷新待办')
  }
  nav.value='library';
  if(task.iteration_id)chooseIteration(task.iteration_id);
  if(task.attachment_id)selectedFile.value=task.attachment_id;
  if(task.approval_id&&!returned){await loadSnapshot({id:task.approval_id,iteration_id:task.iteration_id});tab.value='approval'}
  else if(task.void_request_id)tab.value='approval';
})}
function openVoid(row:any){if(busy.value)return;voidTarget.value={kind:row.kind,id:String(row.id),snapshot_hash:row.snapshot_hash};nav.value='void-review';doc.value=null;modal.value='';snapshot.value=null}
async function openVoidTarget(target:any){if(target.section==='documents'){await run(async()=>{await openDoc(target.id);if(!doc.value?.revisions.some((r:any)=>r.iterations.some((i:any)=>i.id===target.iteration_id))){doc.value=null;throw Error('本申请的固定图纸版本不存在或已无访问权限')}chooseIteration(target.iteration_id);nav.value='library'})}else openUsageTarget({kind:target.section,id:target.id,iteration_id:target.iteration_id})}
async function openTrackedFlow(row:any){
 if(busy.value)return;
 if(['document_void','engineering_void'].includes(row.kind)){openVoid(row);return}
 if(['manufacturing','rework','manufacturing_stop'].includes(row.kind)){
  manufacturingTarget.value={...row.manufacturing_target};nav.value='manufacturing';doc.value=null;modal.value='';snapshot.value=null;return;
 }
 if(row.kind==='change'){openEngineeringChange(row.change_id);return}
 await openTask(row);
}
async function openReminders(){if(busy.value)return;trackingView.value='received';await navigate('tracking')}
function createCadTask(){if(busy.value||!file.value)return;cadTarget.value={id:file.value.id,label:doc.value.code+' · '+file.value.name};nav.value='collaboration';doc.value=null;modal.value='';snapshot.value=null}
async function navigate(to:string){if(busy.value)return;if(to==='engineering'){executionTarget.value='';engineeringTarget.value='';engineeringEntry.value=null;}if(to==='collaboration'){cadTarget.value=null;distributionTarget.value='';distributionTask.value='';distributionDrawing.value=null;}if(to==='manufacturing')manufacturingTarget.value=null;voidTarget.value=null;nav.value=to;doc.value=null;modal.value='';snapshot.value=null;if(to==='operations'){await loadOperations();return}await run(async()=>{if(to==='workbench')await loadWorkbench();else if(to==='admin')admin.value=await api('grants');else if(to==='import'){if(!importText.value){importText.value='[]';if(!demoMode.value)importKey.value=''}}else if(to==='library')await loadList()})}
async function importRows(commit=false){await run(async()=>{const key=importKey.value,raw=importText.value,receipt=importResult.value?.receipt;importResult.value=null;if(commit&&!receipt)throw Error('请重新预演清单');let rows;
  try{rows=JSON.parse(raw)}catch{throw Error('清单格式有误，请检查 JSON 后重新预演')}
  if(!Array.isArray(rows)||!rows.length||rows.length>100)throw Error('清单须包含 1 至 100 行');
  const outcome=await api('import',{operation:commit?'commit':'preview',key,rows,receipt});if(key!==importKey.value||raw!==importText.value)throw Error('清单已更改，请重新预演');importResult.value=outcome;if(importResult.value.errors.length)throw Error('清单有错误，请按行修正后重新预演');message.value=outcome.existing?'已找到相同批次，沿用原记录':commit?'主档已建档，历史来源待核验':'预演完成，请检查下方结果'})}
async function saveGrant(){
  if(!grantReady.value)return;
  await run(async()=>{
   const g=grant.value;
   await api('grants',{...g,document_id:g.document_id.trim(),actions:[...g.actions],expires:g.expires?new Date(g.expires).toISOString():null});
   grant.value={group_id:'',scope_id:'',document_id:'',actions:[],deny:false,reason:'',expires:''};
   admin.value=await api('grants')
  },'授权已保存，新请求立即按新权限检查')
 }
 async function revoke(id:number){await run(async()=>{await api('grants',{operation:'revoke',id});admin.value=await api('grants')},'授权已撤回')}
async function changeMembership(){await run(async()=>{const member=admin.value.users.find((u:any)=>String(u.id)===String(membershipForm.value.user_id));await api('membership',{...membershipForm.value,expected_state:member?.expected_state});admin.value=await api('grants')},'成员关系已更新')}
async function setActive(u:any){await run(async()=>{await api('membership',{operation:'active',user_id:u.id,active:!u.is_active,expected_state:u.expected_state});admin.value=await api('grants')},'账号状态已更新')}
onMounted(()=>run(async()=>{
 const s=await api('session');
 if(location.protocol==='http:'&&s.login_origin?.startsWith('https://')){
  location.replace(s.login_origin+'/'+location.search+location.hash);
  return;
 }
 csrf.value=s.csrf;demoMode.value=!!s.demo_mode;user.value=s.user;
 if(s.user&&!s.user.must_change_password)await init()
}));
</script>

<template>
<div v-if="!user" class="login-page"><div class="login-story"><div class="brand"><span class="brand-mark">ED</span><span>EDM</span></div><div><div class="eyebrow">ENGINEERING DOCUMENT MANAGEMENT</div><h1>每一份设计，<br>都有可靠的版本。</h1><p>工程图纸与研发资料库<br>让图纸、审批与正式发布始终对应。</p></div><div class="login-foot">{{demoMode?'本地演示环境':'企业工程资料管理'}}</div></div><form class="login-card" @submit.prevent="signIn"><div class="eyebrow">欢迎回来</div><h2>登录研发资料库</h2><p class="muted">使用账号登录，查看您有权访问的资料。</p><label>账号<input v-model="loginForm.username" autocomplete="username" required maxlength="150" placeholder="请输入登录账号"></label><label>密码<input v-model="loginForm.password" type="password" autocomplete="current-password" required></label>
 <div class="login-remember">
  <label><input v-model="loginForm.remember" name="remember" type="checkbox" autocomplete="off" :disabled="busy" aria-describedby="remember-note">记住登录状态（30天）</label>
  <small id="remember-note">请勿在公用设备上勾选。</small>
 </div>
 <p v-if="error" class="error" role="alert">{{error}}</p><button class="primary full" :disabled="busy">{{busy?'正在核对登录信息…':'登录EDM →'}}</button><div class="login-note">资料以授权范围开放，审批与发布职责分离。初始密码由管理员交付，首次登录须修改。</div></form></div>
<PasswordView v-else-if="user.must_change_password||accountOpen" :api="api" :required="!!user.must_change_password" @saved="passwordSaved" @cancel="accountOpen=false" @logout="signOut"/><div v-else class="shell" :inert="!!modal">
 <main>
 <WorkspaceNav :key="user.id+':'+user.role" :boot="boot" :nav="nav" :busy="busy" :user="user" :demo="demoMode"
               :role-name="roles[user.role]" :unread="unread" :incomplete="noticesIncomplete"
               @go="routeTo" @account="accountOpen=true" @logout="signOut">
   <BackupNotice v-if="boot.manage" :key="'backup-'+user.id" :api="api" :revision="backupRevision" @summary="backupCount" @open="openBackupAlerts"/>
   <ExecutionNoticeIndicator v-if="user.role!=='production'" :key="'execution-'+user.id" :api="api" :user-id="user.id" :revision="executionNoticeRevision" @summary="inbox.execution=$event" @open="navigate('execution-notices')"/>
   <DocumentNoticeIndicator v-if="boot.actions.includes('review')||boot.actions.includes('approve')" :key="'approval-due-'+user.id+':'+user.role" :api="api" :revision="approvalDueRevision" endpoint="approval-due-notices/unread" label="审批期限" hint="查看我负责的审核与批准期限提醒" @summary="inbox.approvalDue=$event" @open="navigate('approval-due-notices')"/>
   <DocumentNoticeIndicator :key="'distribution-due-'+user.id+':'+user.role" :api="api" :revision="distributionReminderRevision" endpoint="engineering/distribution-due-notices/unread" label="分发期限" hint="查看图纸签收到期和回收逾期提醒" @summary="inbox.distributionDue=$event" @open="navigate('distribution-due-notices')"/>
   <DocumentNoticeIndicator :key="'distribution-'+user.id" :api="api" :revision="distributionReminderRevision" endpoint="engineering/distribution-reminders/unread" label="分发催办" hint="查看待签收与回收催办" @summary="inbox.distribution=$event" @open="navigate('distribution-reminders')"/>
   <IssueDueNoticeIndicator :key="'issue-due-'+user.id+':'+user.role" :api="api" :user-id="user.id" :user-role="user.role" :revision="issueDueNoticeRevision" @summary="inbox.issueDue=$event" @open="navigate('issue-due-notices')"/>
   <DocumentNoticeIndicator :key="'issue-'+user.id" :api="api" :revision="issueNoticeRevision" endpoint="issue-notices/unread" label="问题动态" hint="查看与我有关的问题更新" @summary="inbox.issue=$event" @open="navigate('issue-notices')"/>
   <DocumentNoticeIndicator :key="user.id" :api="api" :revision="noticeRevision" @summary="inbox.document=$event" @open="navigate('updates')"/>
   <ReminderIndicator :key="user.id" :api="api" :revision="reminderRevision" @summary="inbox.reminder=$event" @open="openReminders"/>
 </WorkspaceNav>
 <div class="content"><div v-if="message" class="notice" role="status">✓ {{message}}<button aria-label="关闭提示" @click="message=''">×</button></div><div v-if="error" class="error notice" role="alert">{{error}}<button aria-label="关闭错误" @click="error=''">×</button></div>
 <div v-if="boot.manage&&backupHeadline&&nav!=='backups'" class="backup-banner" role="alert">
  <span>备份提醒 · {{backupHeadline}}<template v-if="inbox.backup?.value>1"> 等 {{inbox.backup.value}} 项未读</template></span>
  <button :disabled="busy" @click="openBackupAlerts">查看备份提醒</button>
 </div>
 <DraftBin v-if="nav==='draft-bin'" :key="user.id" :api="api" @opened="(id:string)=>run(async()=>{await openDoc(id);nav='library'})"/>
 <RolePilotPanel :key="user.id+':'+user.role_generation" v-if="boot.role_pilot" :api="api" :user="user" @switched="roleSwitched"/>
 <ApprovalDueInbox v-if="nav==='approval-due-notices'" :key="user.id+':'+user.role" :api="api" @open="openTask" @read="approvalDueRevision++"/>
 <DistributionReminders v-if="nav==='distribution-reminders'||nav==='distribution-due-notices'" :key="nav+':'+user.id+':'+user.role" :automatic="nav==='distribution-due-notices'" :api="api" @open="openDistributionReminder" @read="distributionReminderRevision++"/>
 <ExecutionNotices v-if="nav==='execution-notices'" :key="user.id" :api="api" :user-id="user.id" @open="openExecutionNotice" @read="executionNoticeRevision++"/>
 <IssueDueNotices v-if="nav==='issue-due-notices'" :key="user.id+':'+user.role" :api="api" :user-id="user.id" :user-role="user.role" @open="openIssueNotice" @read="issueDueNoticeRevision++"/>
 <IssueNotices v-if="nav==='issue-notices'" :key="user.id" :api="api" @open="openIssueNotice" @read="issueNoticeRevision++"/>
 <TitleBlocks :download="download" v-if="nav==='titles'" :key="user.id+':'+user.role_generation" :user="user" :api="api" :busy="busy"
    :initial="titleEntry" @remember="titleEntry=$event" @open="openTitleDocument" @sets="enterSets" @standards="routeTo('standards')"/>
 <TitleSets v-if="nav==='title-sets'" :key="user.id+':'+user.role_generation" :api="api" :user="user" :busy="busy"
    :download="download" :initial="setEntry" @remember="setEntry=$event" @open="openSetDocument" @titles="routeTo('titles')" @standards="routeTo('standards')"/>
 <TitleStandards v-if="nav==='standards'" :key="user.id+':'+user.role_generation" :api="api" :user="user" :busy="busy"
    @titles="routeTo('titles')" @sets="enterSets()"/>
 <DrawingProcessing v-if="nav==='processing'" :key="user.id+':'+user.role_generation" :user="user" :api="api" :busy="busy"
     :initial="processingQuery" @remember="processingQuery=$event" @open="openProcessedFile"/>
 <ContentSearchView v-if="nav==='content-search'" :key="user.id+':'+textFilters" :api="api" :user="user" :boot="boot" :library-query="textFilters" @library="navigate('library')"/>
 <DrawingIssues v-if="nav==='issues'" :key="user.id" :api="api" :user="user" :initial-id="issueTarget" :initial-sequence="issueNoticeSequence" :download="download" @document="openDocumentNotice" @change="openUsageTarget"/>
 <CopyVerification v-if="nav==='verify'" :key="user.id+':'+user.role_generation" :api="api" :initial-id="verificationTarget" @open="openDistributionReminder" @target="updateVerificationAddress"/>
 <CurrentDrawingView v-if="nav==='drawing'&&drawingTarget" :key="user.id+':'+drawingTarget" :api="api" :id="drawingTarget" :can-report="user.role!=='auditor'" @close="closeDrawingEntry" @issue="openIssue"/>
 <DocumentUpdates v-if="nav==='updates'" :key="user.id" :api="api" @open="openDocumentNotice" @changed="noticeRevision++"/>
 <VoidReview v-if="nav==='void-review'&&voidTarget" :key="user.id+JSON.stringify(voidTarget)" :api="api" :target="voidTarget" @back="navigate('tracking')" @open="openVoidTarget"/><FlowCenter :enterprise-enabled="boot.enterprise_approvals_enabled||boot.enterprise_approvals_pending" v-if="nav==='tracking'" :key="user.id+':'+user.role" :api="api" :user="user" :download="download" :initial-view="trackingView" @open="openTrackedFlow" @read="reminderRevision++"/><DirectoryView v-if="boot.manage&&(nav==='users'||nav==='companies')" :key="nav+':'+user.id+':'+user.role_generation+':'+directoryCompany" :api="api" :user="user" :busy="busy" :companies="nav==='companies'" :initial-company="directoryCompany" @go="goDirectory" @changed="directoryChanged"/>
 <AdministrationView v-if="nav==='configuration'" :key="user.id" :api="api" :user="user" :section="directorySection" @changed="directoryChanged"/><TransfersView :initial-document-id="transferDocumentId" v-if="nav==='transfers'" :key="user.id" :api="api" :user="user" :boot="boot"/><ManufacturingView v-if="nav==='manufacturing'" :key="user.id+JSON.stringify(manufacturingTarget)" :api="api" :user="user" :initial-target="manufacturingTarget"/><CollaborationView v-if="nav==='collaboration'" :key="user.id+':'+distributionTarget+':'+distributionTask" :initial-task="distributionTask" :initial-drawing="distributionDrawing" :initial-distribution="distributionTarget" :api="api" :user="user" :initial-attachment="cadTarget" :download="download" @void="openVoid"/><EngineeringView v-if="nav==='engineering'" :key="user.id+':'+executionTarget" :api="api" :user="user" :boot="boot" :initial-execution-task="executionTarget" :initial-change="engineeringTarget" :initial-target="engineeringEntry" @document="openEngineeringDocument" @issue="openIssue"/><WorkbenchView v-if="nav==='workbench'" :data="workbenchData" :busy="busy" :can-read="boot.actions.includes('view')"
  @refresh="run(loadWorkbench)" @filter="changeWorkbench($event)" @page="changeWorkbench(workbenchKind,$event)"
  @search="changeWorkbench('',1,$event)" @releases="recentlyReleased" @open="openTask">
  <DistributionAttention v-if="boot.actions.includes('preview')" :api="api" :busy="busy" :manager="boot.actions.includes('publish')" @open="openDistributionTask"/>
  <EnterpriseApprovalPolicy v-if="boot.enterprise_approvals_enabled||boot.enterprise_approvals_pending" :api="api" :user="user" @open="openTask"/>
 </WorkbenchView><BackupView @alerts-read="backupRevision++" v-if="nav==='backups'&&boot.manage" :key="user.id" :api="api" :csrf="csrf" :generation="user.role_generation"/><OperationsView v-if="nav==='operations'&&boot.manage" :api="api" :data="operationsData" :busy="operationsPending" :error="operationsError" @refresh="loadOperations"/><p v-if="nav==='library'&&documentLoading&&!doc" role="status">正在读取图纸与当前权限…</p><template v-if="nav==='library' && !doc && !documentLoading">
 <div class="library-home">
  <div class="library-title">
   <h1>{{user.role==='production'?'生产正式图纸':'图纸文档库'}}<small v-if="appliedSearch">{{total}} 份</small></h1>
   <div class="library-actions">
    <button :aria-expanded="panel==='personal'" @click="togglePanel('personal')"><EdmIcon name="star"/>我的常用</button>
    <button :aria-expanded="panel==='team'" @click="togglePanel('team')"><EdmIcon name="folder"/>资料集与团队</button>
    <button v-if="basket.length" class="basket-action" :aria-expanded="panel==='basket'" @click="togglePanel('basket')"><EdmIcon name="download"/>清单 {{basket.length}}</button>
    <button v-if="boot.scopes.some((s:any)=>s.create)&&['view','preview','edit'].every(x=>boot.actions.includes(x))" :disabled="busy" @click="enterTitles()"><EdmIcon name="title-block"/>从图纸建档</button>
    <button v-if="boot.scopes.some((s:any)=>s.create)" class="primary" :disabled="busy" @click="newDoc"><EdmIcon name="plus"/>新建图纸</button>
   </div>
  </div>
  <div v-if="panel" class="library-extras">
   <PersonalLibrary v-if="panel==='personal'" :key="user.id" :api="api" :parameters="searchParameters().toString()" @open="run(()=>openDoc($event,false,'focus'))" @apply="applySavedSearch" @cleared="advanced.personal==='recent'&&queryLibrary()"/>
   <LibraryPresets v-if="panel==='team'" :key="user.id" :api="api" :basket="basket" :parameters="searchParameters().toString()" :busy="busy" @basket="replaceBasket" @apply="applySavedSearch"/>
   <template v-if="panel==='basket'&&basket.length">
    <DownloadBasket :key="user.id" :entries="basket" :api="api" :download="download" :pdf-only="!boot.actions.includes('download')" @clear="basket=[]" @remove="removeBasket" @watch="watchBasket"/>
    <DocumentSubmitBatch v-if="boot.actions.includes('submit')" :key="user.id" :api="api" :entries="basket" :busy="busy" @submitted="submissionsSaved" @track="openSubmittedFlows"/>
    <DocumentAttributeBatch v-if="boot.actions.includes('edit')" :key="user.id" :api="api" :entries="basket" :busy="busy" @saved="attributesBatchSaved"/>
   </template>
  </div>
  <DistributionAttention v-if="boot.actions.includes('preview')" :api="api" :busy="busy" :manager="boot.actions.includes('publish')" @open="openDistributionTask"/>
  <div v-if="user.role==='production'" class="formal-hint"><EdmIcon name="admin"/>仅显示当前正式发布版。换版或作废后，旧图停止查阅。</div>
  <section class="panel library-query" aria-label="文档查询">
   <div class="library-views">
    <select class="personal-select" :value="quickView" aria-label="个人范围" :disabled="busy" @change="viewScope(($event.target as HTMLSelectElement).value)">
      <option v-for="[key,title] in personalViews" :key="key" :value="key">{{title}}</option>
    </select>
    <div class="personal-tabs" role="group" aria-label="个人范围">
     <button v-for="[key,title] in personalViews"
      :key="key" :aria-pressed="quickView===key" :disabled="busy" @click="viewScope(key)">{{title}}</button>
    </div>
    <div class="basis-switch" role="group" aria-label="版本依据" v-if="user.role!=='production'">
      <button :disabled="busy" :aria-pressed="advanced.basis==='active'" @click="changeBasis('active')">工作版本</button>
      <button :disabled="busy" :aria-pressed="advanced.basis==='released'" @click="changeBasis('released')">当前正式版</button>
    </div>
   </div>
   <div class="library-inputs">
    <div class="library-word">
     <select v-model="advanced.match" aria-label="检索方式" :disabled="busy">
      <option value="">综合检索</option><option value="all">多关键词</option><option value="exact">精确图号</option>
      <option value="title">文档名称</option><option value="file">文件名</option><option value="reason">检入说明</option>
     </select>
     <input v-model="q" type="search" maxlength="200" aria-label="文档关键词" :disabled="busy"
      :placeholder="({all:'空格分隔，最多 6 个词',exact:'完整图号或旧图号',title:'输入文档名称',file:'所选版本的附件名',reason:'所选版本的检入说明'} as any)[advanced.match]||'图号、旧号、名称或文件名'"
      @keydown.enter.prevent="!$event.isComposing&&queryLibrary()">
    </div>
    <select v-model="scope" aria-label="资料区" :disabled="busy" @change="queryLibrary()">
     <option value="">全部授权资料区</option><option v-for="s in folderOptions" :key="s.id" :value="s.id">{{s.indent}}{{s.name}}</option>
    </select>
    <select v-if="advanced.basis!=='released'" v-model="filterStatus" aria-label="文档状态" :disabled="busy" @change="queryLibrary()">
     <option value="">全部状态</option><option v-for="s in ['DRAFT','REVIEW','PENDING_REVIEW','APPROVAL','APPROVED','RELEASED','VOID']" :key="s" :value="s">{{s==='REVIEW'?'审批中（全部）':states[s]}}</option>
    </select>
    <button class="primary" :disabled="busy" @click="queryLibrary()"><EdmIcon name="search"/>查询</button>
    <button v-if="hasFilters" class="clear-query" :disabled="busy" @click="resetSearch()">重置</button>
   </div>
   <div class="library-extra-filter" v-if="scope||advanced.match">
    <label v-if="scope" class="checkbox"><input type="checkbox" v-model="advanced.subtree" true-value="1" false-value="" :disabled="busy" @change="queryLibrary()">包含有权访问的下级资料区</label>
    <span v-if="advanced.match==='all'">每个词都需匹配图号、旧号、名称或所选版本的文件名。</span>
    <span v-else-if="advanced.match==='exact'">按完整图号或完整旧图号匹配。</span>
   </div>
   <DocumentSearchFilters :filters="advanced" :boot="boot" :user="user" :busy="busy" :applied-query="appliedSearch" :dirty="searchDirty" :download="download" @query="queryLibrary()" @content="searchWithin"/>
  </section>
  <LibraryResults :key="user.id+':'+user.role" :items="items" :user="user" :api="api" :states="states"
       :page="page" :pages="appliedTotal" :total="total" :basket="basket" :sort="advanced.sort" :busy="busy"
       :dirty="searchDirty" :ready="!!appliedSearch" :can-batch="canBatch" :query-key="appliedSearch"
       @page="changeLibraryPage" @sort="orderLibrary" @query="queryLibrary"
       @open="(d:any,id?:string)=>run(()=>openListedDocument(d,id))" @toggle="(d:any)=>run(async()=>toggleBasket(d))"
       @all="run(async()=>addPage())" @remove-page="removePage" @basket="showBasket"
       @favorite="favoriteFromList"/>
 </div>
 </template>
  <template v-if="nav==='library' && doc">
  <div class="detail-nav">
   <button class="back" @click="backToList" :disabled="busy"><EdmIcon name="left"/>{{setOrigin===doc.id?'返回成套检查':titleOrigin===doc.id?'返回图框与标题栏':processingOrigin===doc.id?'返回图纸处理':'返回文档库'}}</button>
   <button v-if="basket.length" :disabled="busy" @click="clearDocument();showBasket()">下载清单 · {{basket.length}}</button>
  </div>
  <ProductionDrawingGuard :api="api" :production="user.role==='production'" :document-id="doc.id" :iteration-id="selectedIteration" @refresh="run(refreshDoc)" @invalid="modal='';snapshot=null;comparison=null;drawingLinkOpen=false;issueOpen=false">
   <div class="page-title detail-title">
    <div class="drawing-info">
     <div class="eyebrow">{{doc.namespace}} / {{doc.code}} <span v-if="doc.legacy_code"> · 旧号 {{doc.legacy_code}}</span></div>
     <h1>{{viewingTitle}}</h1>
     <p>{{doc.scope}} · {{doc.owner}} · {{viewingCategory}}</p>
    </div>
    <div class="action-row detail-actions">
     <button :disabled="busy" @click="toggleFavorite"><EdmIcon name="star"/>{{doc.favorite?'已收藏':'收藏'}}</button>
     <button v-if="user.role!=='auditor'&&viewingCurrent&&allow('preview')" @click="issueOpen=!issueOpen">反馈图纸问题</button>
     <button :disabled="busy" @click="run(refreshDoc)">刷新</button>
     <button :aria-expanded="moreTools" @click="moreTools=!moreTools">更多操作<EdmIcon name="down"/></button>
     <template v-if="onWorkHead">
      <button v-if="canCheckOut" class="primary" :disabled="busy" @click="command('checkout')">{{doc.lock?.expired?'重新检出':'检出编辑'}}</button>
      <button v-if="allow('edit') && ['RELEASED','VOID'].includes(head.status)" class="primary" @click="openReasonModal('new-revision')" :disabled="busy">发起新修订</button>
      <button v-if="canCheckIn" :disabled="busy" @click="goTransfer()">大文件 / 断点续传</button>
      <button v-if="canCheckIn" class="primary" @click="openUpload" :disabled="busy">上传并检入</button>
     </template>
    </div>
   </div>
   <div v-if="tab!=='versions'" class="version-banner" :class="{'is-formal':viewingCurrent,'is-history':!onWorkHead&&!viewingCurrent}">
    <span class="badge" :class="(iteration?.status||head.status).toLowerCase()">{{states[iteration?.status||head.status]}}</span>
    <span v-if="iteration">正在查看 <strong>{{iteration.label}}.{{iteration.number}}</strong> · {{viewingCurrent?'当前正式版':onWorkHead?'工作版本':'历史版本'}}</span>
    <span v-else>工作修订 <strong>{{head.label}}</strong> · 尚未检入</span>
    <span class="spacer"></span>
    <button v-if="!viewingCurrent&&doc.current_revision" :disabled="busy" @click="switchVersion('formal')">查看正式版 {{doc.current_revision}}</button>
    <button v-if="!onWorkHead&&user.role!=='production'&&(!viewingCurrent||head.status!=='RELEASED')" :disabled="busy" @click="switchVersion('work')">切回工作修订 {{head.label}} · {{states[head.status]}}</button>
   </div>
   <div v-if="onWorkHead&&doc.returned&&doc.returned.iteration_id===selectedIteration" class="returned-note">
    <strong>{{({sign:'会签',review:'审核',approve:'批准'} as any)[doc.returned.returned_stage]||'审批'}}退回 · {{doc.returned.returned_by}} · {{date(doc.returned.returned_at)}}</strong>
    <p>{{doc.returned.reason}}</p><small>检出修改后请重新检入，再送审新的迭代。</small>
   </div>
   <div v-if="moreTools" class="detail-extras">
    <div class="action-row">
     <button :disabled="busy" @click="toggleWatch">{{doc.watching?'取消关注版本动态':'关注版本动态'}}</button>
     <button v-if="doc.current_release&&allow('preview')" @click="drawingLinkOpen=!drawingLinkOpen">查图链接 / 二维码</button>
     <button v-if="canCheckIn&&onWorkHead" :disabled="busy" @click="metadataOpen=!metadataOpen">维护草稿信息</button>
     <button v-if="doc.withdrawable_draft&&onWorkHead" class="danger" :disabled="busy" @click="openReasonModal('withdraw-draft')">撤销草稿</button>
    </div>
    <DocumentCopyPanel :key="user.id+':'+doc.id+':'+selectedIteration" :api="api" :user="user" :boot="boot" :document="doc" :iteration-id="selectedIteration" :enabled="boot.actions.includes('create')&&allow('download')" @created="run(()=>openDoc($event))" @source="openDocumentNotice"/>
 <ObjectPermissions :key="doc.id+':'+doc.version" :api="api" :user="user" kind="document" :object-id="doc.id" :disabled="busy" @invalid="permissionInvalid"/>
 </div>
 <DrawingIssueReport v-if="issueOpen&&iteration" :key="doc.id+iteration.id" :api="api" :id="doc.id" :iteration-id="iteration.id" @created="openIssue" @cancel="issueOpen=false"/><DrawingLinkCard v-if="drawingLinkOpen" :key="doc.id" :api="api" :id="doc.id"/><DocumentMetadataView v-if="metadataOpen&&canCheckIn" :key="doc.id+doc.version" :doc="doc" :boot="boot" :api="api" @saved="metadataSaved" @cancel="metadataOpen=false"/>
 <div v-if="doc.verification==='UNVERIFIED'" class="lock-banner">历史导入 · 待来源核验，不能直接送审。<span>{{doc.origin.source_path}}</span><button v-if="allow('review')" @click="openReasonModal('verify-origin')" :disabled="busy">核验历史来源</button></div><div v-if="doc.lock&&onWorkHead" class="lock-banner">{{doc.lock.owner}} 已检出 · 到期 {{doc.lock.until?date(doc.lock.until):'已失效'}}<strong v-if="doc.lock.expired"> · 凭据已过期，请重新检出；本地文件请保留</strong><button v-if="doc.lock.mine" @click="reason='取消本次编辑';command('unlock',{reason,token:doc.lock.token})">取消检出</button></div>
 <div class="tabs"><button v-for="t in (user.role==='production'?[['files','当前正式图纸']]:[['files','文件与预览'],['versions','历史版本'],['approval','审批与发布'],['usage','关联与使用位置']])" :disabled="busy||documentLoading" :class="{active:tab===t[0]}" @click="detailTab(t[0])">{{t[1]}}</button></div>
 <template v-if="tab==='usage'"><DocumentUsageView v-if="iteration" :key="iteration.id" :api="api" :document-id="doc.id" :iteration-id="iteration.id" @open="openUsageTarget"/><section v-else class="panel empty">请先检入并选择具体图纸版本。</section></template><template v-if="tab==='files'"><div v-if="!iteration" class="panel empty"><span>↑</span><h3>尚未检入文件</h3><p>先检出，再一次上传原件与对应 PDF / STEP。文件名会保留。</p></div><div v-else class="detail-grid" :class="{comparing:compareOpen}"><section class="panel attachment-panel"><div class="panel-heading"><h3>附件 · {{iteration.files.length}}</h3><button v-if="allow('download')||allow('download_pdf')" :disabled="inBasket(selectedIteration)" @click="run(async()=>addCurrent())">{{inBasket(selectedIteration)?'已加入清单':'加入下载清单'}}</button><select aria-label="查阅版本" :disabled="busy" :value="selectedIteration" @change="chooseIteration(($event.target as HTMLSelectElement).value)"><template v-for="r in doc.revisions"><option v-for="i in r.iterations" :key="i.id" :value="i.id">{{r.label}}.{{i.number}} · {{states[versionState(i,r)]}}</option></template></select></div><label class="mobile-file-picker">当前附件<select v-model="selectedFile" :disabled="busy"><option v-for="f in iteration.files" :key="f.id" :value="f.id">{{f.path||f.name}}</option></select></label>
 <button v-for="f in iteration.files" :key="f.id" class="attachment-item"  :aria-pressed="f.id===selectedFile" :class="{selected:f.id===selectedFile}" @click="selectedFile=f.id"><div class="file-icon" :class="f.role">{{f.role==='step'?'3D':f.name.split('.').pop().toUpperCase().slice(0,6)}}</div><div><strong>{{f.name}}</strong><small>{{bytes(f.size)}} · {{f.role==='pdf'?'配套 PDF':f.role==='step'?'三维浏览源':f.role==='reference'?'参考附件':'原件'}}</small><small v-if="f.preview" :class="{error:f.preview.status==='FAILED'}">{{states[f.preview.status]}}</small></div></button><div v-if="file" class="file-meta"><details class="file-properties"><summary>原路径、校验值与配套说明</summary><span>文件校验值 SHA-256</span><code>{{file.sha256}}</code><span>原相对路径</span><p>{{file.path}}</p><span v-if="file.pairing_note">配套核验</span><p>{{file.pairing_note}}</p></details><a v-if="allow('download') || (allow('download_pdf') && file.name.toLowerCase().endsWith('.pdf'))" class="button full" :href="`/api/files/${file.id}/download`">↓ {{user.role==='production'?'下载当前正式 PDF':'下载此版本原件'}}</a>
 <CadVector v-if="user.role!=='production'&&allow('preview')&&/\.(dwg|dxf)$/i.test(file.name)" :key="'cad-'+file.id" :api="api" :busy="busy||documentLoading" :job="{library:true,id:file.id,generation:file.sha256,filename:file.name}"/>
 <TitleAttachment v-if="user.role!=='production'&&allow('preview')&&/\.(pdf|dwg|dxf|jpe?g|png|tiff?|webp)$/i.test(file.name)" :key="doc.id+':'+iteration.id+':'+file.id"
   :api="api" :file="file" :iteration="iteration.id" :edit="allow('edit')&&onWorkHead&&head?.status==='DRAFT'" :disabled="busy||documentLoading" @start="enterTitles"/>
 <FileMatches v-if="allow('download')&&user.role!=='production'" :user="user" :doc-id="doc.id" :iteration-id="selectedIteration" :file="file" :states="states" :api="api" :disabled="busy" @open="(d:any,id:string)=>run(()=>openListedDocument(d,id))"/>
 </div><details v-if="attributeSummary.length" class="file-meta attribute-summary"><summary>此版本技术属性 · {{attributeSummary.length}}</summary><p v-for="item in attributeSummary" :key="item.key"><strong>{{item.label}}</strong><br>{{item.value}}</p><small>模板 {{iteration.metadata.attribute_template.id}} · 版本 {{iteration.metadata.attribute_template.version}}</small></details></section><section class="panel preview-panel"><div class="panel-heading"><h3>{{file?.name||'选择附件'}}</h3><span class="muted">{{iteration.label}}.{{iteration.number}} · {{states[iteration.status]}}</span></div><div v-if="file?.name.toLowerCase().endsWith('.pdf') && allow('preview')"><button class="compare-button" v-if="!compareOpen&&(comparisonFiles.length>1||doc.history_window?.total>1)" :disabled="busy" @click="pdfOptions()">两版图面对照</button><button v-if="compareOpen&&pdfOptionsMore" :disabled="busy" @click="pdfOptions(true)">载入更早的 PDF 选项</button><PdfCompare v-if="compareOpen" :key="doc.id+file.id" :files="pdfChoices" :initial="file.id" @close="compareOpen=false"/><PdfReview v-else :key="file.id" :id="file.id" :api="api"/></div><OfficeTextPreview v-else-if="file&&/\.(docx|xlsx|pptx|txt|csv)$/i.test(file.name)&&allow('preview')" :key="file.id" :id="file.id" :api="api"/><div v-else-if="file&&/\.(png|jpe?g|webp)$/i.test(file.name)&&allow('preview')" class="image-preview"><img :key="file.id" :src="'/api/files/'+file.id+'/preview'" :alt="file.name"><p>当前所选版本图片 · {{file.name}}</p></div><DrawingView v-else-if="file?.name.toLowerCase().endsWith('.dxf') && allow('preview')" :key="file.id" :id="file.id" :api="api" :editable="allow('edit')"/><NativeCadPreview v-else-if="file&&/\.(dwg|sldprt|sldasm|slddrw)$/i.test(file.name)&&allow('preview')" :key="file.id" :id="file.id" :api="api" :editable="allow('edit')" :production="user.role==='production'" :document-id="doc.id" :iteration-id="selectedIteration" @create="createCadTask"/><template v-else-if="file?.preview && allow('preview')"><ModelView v-if="file.preview.status==='SUCCESS'" :key="file.id" :id="file.id" :tree="file.preview.tree"/><StepStatus v-else :key="file.id" :api="api" :id="file.id" :iteration-id="selectedIteration" :job="file.preview" :edit="allow('edit')" :busy="busy" @ready="run(refreshDoc)" @denied="stopPreview" @queue="openProcessing"/><div v-if="file.preview.status==='SUCCESS'" class="assembly-tree"><p v-if="file.preview.reused" class="muted">已核对源文件与转换版本，沿用本图相同内容的预览。</p><details><summary>源模型结构与转换信息</summary><div v-for="(n,index) in treeLines(file.preview.tree.roots)" :style="{paddingLeft:(n.depth*18)+'px'}">{{n.depth?'└ ':''}}{{n.name}}</div><small>源文件 {{file.preview.source_hash.slice(0,16)}}… · {{file.preview.converter}}</small></details></div></template><div v-else class="empty"><span>◇</span><h3>此附件通过配套文件浏览</h3><p>请选择对应 PDF 或已转换的 STEP；原生 CAD 可下载到桌面软件编辑。</p></div></section></div></template>
 <section v-if="tab==='versions'" class="panel version-list"><div class="panel-heading"><h3>版本与发布记录</h3><span v-if="doc.history_window?.mode==='history'&&doc.history_window.total>10"><button :disabled="busy||doc.history_window.page<=1" @click="detailTab('versions',doc.history_window.page-1)">上一页</button> 第 {{doc.history_window.page}} 页，共 {{doc.history_window.total}} 个迭代 <button :disabled="busy||doc.history_window.page*10>=doc.history_window.total" @click="detailTab('versions',doc.history_window.page+1)">下一页</button></span><button v-if="!versionCompare&&allow('preview')&&(doc.history_window?.total??doc.revisions.flatMap((r:any)=>r.iterations).length)>1" :aria-expanded="versionCompare" @click="versionCompare=!versionCompare">对比任意两版</button></div>
 <VersionComparison v-if="versionCompare" :key="doc.id" :document-id="doc.id" :user="user" :api="api" @close="versionCompare=false"/>
 <div v-for="r in doc.revisions" class="revision-block"><h3>修订 {{r.label}} <span class="badge" :class="r.status.toLowerCase()">{{states[r.status]}}</span></h3><div v-for="i in r.iterations" class="iteration-row"><div class="timeline-dot"></div><div><strong>{{r.label}}.{{i.number}} · {{i.reason}}</strong> <span v-if="i.is_current_release" class="badge released">当前正式版</span><span v-else-if="!i.is_revision_head" class="badge">历史迭代</span><span v-else-if="i.is_work_head" class="badge">工作版本</span><small>{{i.author}} · {{date(i.created_at)}} · {{i.files.length}} 个附件</small></div><div class="action-row"><button :disabled="busy" @click="viewHistorical(i.id)">查看此版本</button><button v-if="['edit','history','download'].every(allow)" :disabled="busy||!canRestore" @click="openRestore(i,r.label)">以此版本恢复</button></div></div></div><div class="release-row" v-for="r in doc.releases"><div><strong>正式发布 {{r.revision}}</strong><small>{{date(r.created_at)}} · 基线 {{r.id}}</small><code>{{r.hash}}</code></div><a v-if="allow('download')" class="button" :href="`/api/releases/${r.id}/package`">下载固定版本包</a></div></section>
 <section v-if="tab==='approval'" class="panel approval-panel"><div class="panel-heading"><h3>审批与正式发布</h3><span class="muted">编制 → 校对审核 → 技术批准 → 文控发布</span></div>
 <DistributionImpact v-if="allow('publish')&&allow('preview')&&doc.current_release" :api="api" :busy="busy" :key="doc.id+':'+doc.current_release+':'+doc.version" :document-id="doc.id" :release-id="doc.current_release" @open="openDrawingDistributions"/>
 <div class="approval-intro"><div v-if="allow('void') && doc.current_release && doc.revisions.some((r:any)=>r.label===doc.current_revision&&r.status==='RELEASED')" class="action-row"><select v-model="approver"><option v-for="u in doc.approvers" :value="String(u.id)">{{u.name}}</option></select><input v-model="reason" placeholder="当前正式版的作废原因"><button class="danger" :disabled="busy||!approver||!reason.trim()" @click="command('request-void',{approver_id:Number(approver),reason,release_id:doc.current_release})">申请作废正式版</button></div><div v-for="v in doc.void_requests" class="decision-row"><span>作废申请 #{{v.id}} · {{v.reason}} · {{({PENDING:'待批准',APPROVED:'已作废',REJECTED:'已驳回'} as Record<string,string>)[v.status]||v.status}}</span><button @click="openVoid(v)">核对固定版本 / 处理与转办记录</button></div><p>审批针对一次具体的文件快照。退回或撤回后，修改须重新检入和送审。</p><p v-if="allow('submit')&&head.status==='DRAFT'&&(!onWorkHead||!iteration)" class="muted">请在文件页打开工作修订并检入资料，再核对送审版本。</p><p v-if="needsResubmission&&onWorkHead" class="notice">本次迭代曾被驳回或撤回。请在工作版本检出、修改并重新检入后再送审。</p>
 <p v-if="allow('submit')&&head.status==='DRAFT'&&onWorkHead&&doc.lock" class="muted">当前工作稿仍在检出中。完成检入后才可送审。</p>
 <div v-if="allow('submit') && head.status==='DRAFT' && !doc.lock && onWorkHead && iteration && !needsResubmission && doc.verification!=='UNVERIFIED'" class="submit-form"><label>校对审核<select v-model="reviewer"><option v-for="u in doc.reviewers" :value="String(u.id)">{{u.name}}</option></select></label><label>最终批准<select v-model="approver"><option v-for="u in doc.approvers" :value="String(u.id)">{{u.name}}</option></select></label><label>审核期限（可选）<input type="date" v-model="reviewDueOn"></label><label>批准期限（可选）<input type="date" v-model="approvalDueOn"></label><button class="primary" :disabled="busy||!reviewer||!approver||reviewer===approver" @click="command('submit',{reviewer_id:Number(reviewer),approver_id:Number(approver),review_due_on:reviewDueOn||null,approval_due_on:approvalDueOn||null})">送审当前迭代</button></div></div><div v-if="!doc.approvals.length" class="empty"><h3>尚无审批记录</h3><p>检入原件与配套浏览文件后，由编制人送审。</p></div><article class="approval-card" v-for="a in doc.approvals" :key="a.id"><EnterpriseApprovalPolicy v-if="(boot.enterprise_approvals_enabled||a.enterprise_policy_active)&&!a.change_id" :api="api" :user="user" :approval-id="a.id" @changed="run(refreshDoc)"/><div class="panel-heading">
  <strong>审批 #{{a.id}} · {{a.revision}}.{{a.iteration}} <span class="badge" :class="(a.display_status||a.status).toLowerCase()">{{pendingLabel(a)}}</span></strong>
  <button :disabled="busy" @click="showSnapshot(a)">查看送审快照</button>
 </div>
 <p class="muted">送审于 {{date(a.submitted_at)}} · 流程 {{a.template}}</p>
 <ApprovalDeadlinePanel v-if="a.deadlines&&(a.deadlines.can_manage||a.deadlines.review_due_on||a.deadlines.approval_due_on)" :key="user.id+':'+a.id" :approval="a" :api="api" @changed="run(refreshDoc)"/>
 <div v-for="d in a.decisions" :key="d.stage" class="decision-row">
  <strong>{{d.stage==='review'?'校对审核':'最终批准'}} · {{d.result==='APPROVE'?'通过':'驳回'}}</strong>
  <span>{{d.actor}}</span><span>{{d.comment||'未填写意见'}}</span><small>{{date(d.created_at)}}</small>
 </div>
 <div v-if="a.published" class="decision-row decision-published">
  <strong>文控发布 · {{a.revision}}.{{a.iteration}}</strong><span>{{a.published.actor}}</span>
  <span>{{a.published.current?'当前生效':'历史发布 · '+states[a.display_status]}}</span><small>{{date(a.published.at)}}</small>
 </div>
 <details class="snapshot-evidence"><summary>快照编号与校验值</summary><p class="hash-line">快照 {{a.snapshot_id}}<br>SHA-256 {{a.hash}}</p></details>
 <p v-if="a.change_id" class="notice">此图纸已绑定配套变更，须整体审核与发布。<button @click="openEngineeringChange(a.change_id)">打开固定配套变更</button></p><template v-if="!a.change_id && allow('preview') && ((a.status==='REVIEW' && a.reviewer===user.id && allow('review')) || (a.status==='APPROVAL' && a.approver===user.id && allow('approve')))"><label>审批意见 / 驳回原因<textarea v-model="comment" maxlength="500" placeholder="请先查看此审批的快照和对应预览"></textarea></label><div class="action-row"><button class="primary" :disabled="busy" @click="approvalAction(a,'decide','APPROVE')">{{a.status==='REVIEW'?'审核通过':'批准此快照'}}</button><button class="danger" :disabled="busy||!comment.trim()" @click="approvalAction(a,'decide','REJECT')">驳回</button></div></template><div class="action-row"><button v-if="!a.change_id && a.status==='APPROVED' && a.can_publish" class="primary" :disabled="busy" @click="approvalAction(a,'publish')">正式发布此快照</button><template v-if="a.can_withdraw"><input v-model="reason" maxlength="500" placeholder="撤回 / 取消原因"><button :disabled="busy||!reason.trim()" @click="approvalAction(a,'withdraw')">撤回 / 取消</button></template></div></article></section>
 </ProductionDrawingGuard></template>
 <template v-if="nav==='import'">
   <div class="page-title"><div><h1>图纸清单迁移</h1><p>仅导入已获授权的脱敏清单。先预演，再建档，核验来源后才能送审。</p></div></div>
   <section class="panel form-panel legacy-workspace">
    <label>稳定批次号<input v-model="importKey" :disabled="busy" placeholder="同一批次重试时请保留原批次号"></label>
    <LegacyManifest :key="user.id" v-model="importText" :scopes="boot.scopes" :categories="boot.attribute_templates" :busy="busy" :demo="demoMode" :result="importResult" @open="(id:string)=>run(async()=>{await openDoc(id);nav='library'})"/>
    <div class="action-row"><button :disabled="busy||!importKey.trim()" @click="importRows(false)">预演与检查</button>
     <button class="primary" :disabled="busy||!importResult?.receipt||importResult.errors.length>0" @click="importRows(true)">按此批次建档（待核验）</button>
    </div>
   </section>
  </template><AuditView v-if="nav==='audit'" :key="user.id" :api="api" :download="download"/>
 <template v-if="nav==='admin'"><div class="page-title"><div><div class="eyebrow">ORGANIZATION & ACCESS</div><h1>资料授权</h1><p>角色决定可执行动作，资料区或对象授权决定范围。明确拒绝优先。</p></div></div><div class="admin-grid"><section class="panel form-panel"><h3>新增范围 / 对象授权</h3><label>接收用户组<select v-model="grant.group_id" :disabled="busy"><option value="">请选择</option><option v-for="g in admin.groups" :value="g.id">{{g.name}}</option></select></label><label>授权对象类型<select v-model="grantTarget" :disabled="busy"><option value="scope">资料区</option><option value="document">指定图纸</option></select></label>
 <label v-if="grantTarget==='scope'">资料区<select v-model="grant.scope_id" :disabled="busy"><option value="">请选择一个资料区</option><option v-for="s in admin.scopes" :value="s.id">{{s.name}}</option></select></label>
 <label v-else>指定图纸 ID<input v-model="grant.document_id" :disabled="busy" placeholder="由有权人员提供完整图纸 UUID"></label>
 <fieldset class="grant-actions" :disabled="busy">
  <legend>选择动作 · 已选 {{grant.actions.length}} 项</legend>
  <div class="actions"><button type="button" @click="grant.actions=['view','preview']">仅查看和预览</button><button type="button" @click="grant.actions=[]">清空选择</button></div>
  <label class="checkbox"><input type="checkbox" :checked="grant.actions.includes('*')" @change="grant.actions=($event.target as HTMLInputElement).checked?['*']:[]">全部适用动作</label>
 <label v-for="(label,action) in grantActions" :key="action" class="checkbox"><input v-model="grant.actions" :disabled="grant.actions.includes('*')" type="checkbox" :value="action">{{label}}</label>
 </fieldset>
 <small class="muted">动作仍受岗位和具体对象限制。拒绝优先于允许。</small><label class="checkbox"><input type="checkbox" v-model="grant.deny">明确拒绝这些动作</label><label>到期时间（留空长期有效）<input type="datetime-local" v-model="grant.expires"></label><label>授权原因<textarea v-model="grant.reason" maxlength="300" :disabled="busy" placeholder="请写明授权或拒绝依据"></textarea></label><button class="primary" :disabled="busy||!grantReady" @click="saveGrant">保存授权</button></section><section class="panel form-panel"><h3>公司、部门与项目成员</h3><button class="primary" :disabled="busy" @click="goDirectory('users')">用户管理</button><button :disabled="busy" @click="run(async()=>{admin=await api('grants')})">刷新成员与授权</button><details><summary>管理员强制解锁</summary><label>文档 ID<input v-model="unlockForm.id"></label><label>强制解锁原因<input v-model="unlockForm.reason"></label><button :disabled="busy||!unlockForm.id" @click="run(async()=>{unlockReview=null;const id=unlockForm.id;const r=await api(`documents/${id}/unlock-preview`,{});if(id===unlockForm.id)unlockReview=r})">核对当前检出</button><span v-if="unlockReview">检出人 #{{unlockReview.owner_id}} · 第 {{unlockReview.version}} 版</span><button :disabled="busy||!unlockReview||!unlockForm.reason.trim()" @click="run(async()=>{await api(`documents/${unlockForm.id}/unlock`,{force:true,version:unlockReview.version,reason:unlockForm.reason});unlockReview=null},'已解锁，旧检出凭据已失效')">强制解锁</button></details><div class="org-card" v-for="c in boot.companies"><strong>{{c.name}}</strong><p v-for="d in admin.departments.filter((x:any)=>x.company_id===c.id)">{{d.name}} · 用户组 #{{d.group_id}}</p></div><p v-for="p in admin.projects">项目：{{p.name}} · 成员组 #{{p.group_id}}</p><label>账号<select v-model="membershipForm.user_id"><option v-for="u in admin.users" :value="u.id">{{u.first_name}} · {{u.username}}</option></select></label><label>用户组<select v-model="membershipForm.group_id"><option v-for="g in admin.groups" :value="g.id">{{g.name}}</option></select></label><label class="checkbox"><input type="checkbox" v-model="membershipForm.remove">从此组移除</label><button :disabled="busy||!membershipForm.user_id||!membershipForm.group_id" @click="changeMembership">更新成员关系</button><hr><div v-for="u in admin.users" class="account-row"><span>{{u.first_name}}<small>{{roles[u.profile__role]||u.profile__role}} · {{u.username}}</small><small>当前组：{{u.groups?.map((g:any)=>g.name).join('、')||'尚未加入用户组'}}</small></span><button :disabled="u.id===user.id" @click="setActive(u)">{{u.is_active?'禁用账号':'启用账号'}}</button></div></section></div><section class="panel grants-table grants-scroll"><div class="panel-heading"><h3>现有授权</h3><span>专用区切断上级宽泛允许；范围授权不增加角色动作。</span></div><table><thead><tr><th>用户组</th><th>范围 / 对象</th><th>动作</th><th>策略</th><th>状态</th><th></th></tr></thead><tbody><tr v-for="g in admin.items"><td>{{g.group__name}}</td><td>{{g.scope__name||g.document_id}}</td><td><small>{{g.actions.map(grantLabel).join('、')}}</small></td><td>{{g.deny?'明确拒绝':'允许'}}</td><td>{{g.active?'有效':'已撤回'}}<small v-if="g.expires">{{date(g.expires)}}</small></td><td><button v-if="g.active" @click="revoke(g.id)">撤回</button></td></tr></tbody></table></section></template>
 <footer>EDM · 工程资料管理 · v__EDM_BUILD_VERSION__ <span v-if="demoMode">演示环境</span></footer>
 </div></main>
</div>
<div @keydown.esc="closeModal" v-if="modal&&user?.role!=='production'" class="modal-backdrop" @click.self="closeModal"><section role="dialog" aria-modal="true" class="modal" ref="modalElement" tabindex="-1" :class="{wide:['upload','snapshot'].includes(modal)}"><button class="modal-close" aria-label="关闭对话框" :disabled="busy" @click="closeModal">×</button><template v-if="modal==='create'"><div class="eyebrow">NEW DOCUMENT</div><h2>图纸建档与编码</h2><p class="muted">图号与原文件名独立，保留历史编号。</p><form @submit.prevent="create"><label>名称<input v-model="createForm.title" required maxlength="200" placeholder="例如：壳体零件图"></label><div class="form-row"><label>编号命名空间<input v-model="createForm.namespace" required></label><label>图号<input v-model="createForm.code" placeholder="留空自动分配"></label></div><label>旧图号<input v-model="createForm.legacy_code" aria-description="最多 100 个字符，超长请核对；不会截断保存" placeholder="保留原值，不自动改号"></label><label>资料区<select v-model="createForm.scope_id" required><option v-for="s in boot.scopes.filter((s:any)=>s.create)" :value="s.id">{{s.name}}</option></select></label><label>分类<select v-model="createForm.category"><option v-for="template in boot.attribute_templates" :value="template.category">{{template.category}}</option></select></label><p v-if="error" class="error">{{error}}</p><button class="primary full" :disabled="busy">创建图纸主档</button></form></template>
<template v-if="modal==='upload'">
 <div class="eyebrow">{{doc.code}} · 工作修订 {{head.label}}</div><h2>上传原件并检入新迭代</h2>
 <CheckinFiles :source="uploadSource" :can-retain="retentionAllowed" :packet="packet" :kept="kept" :busy="busy"
  :max-file="fileLimit" :max-packet="packetLimit" :summary="packetSummary" :warning="packetIssue"
  @add="appendUploads" @retain="kept=$event" @remove="packet.splice($event,1)" @reset="packet=[]"/>
 <AttributeFields v-if="attributeTemplate" :template="attributeTemplate" :values="attributeDraft" :disabled="busy"/>
 <p class="notice" role="status" v-if="attributesOnly&&changedAttributes.length">
  将更新 {{changedAttributes.length}} 项技术属性，保留全部 {{keptFiles.length}} 份附件并检入新迭代。图号及原文件不变。
 </p>
 <label>检入 / 变更原因<textarea v-model="reason" maxlength="500" :disabled="busy" placeholder="说明本次修改内容"></textarea></label>
 <label v-if="omitted.length" class="checkbox omission">
  <input v-model="omissionsConfirmed" type="checkbox" :disabled="busy">
  确认不带入 {{omitted.length}} 份旧附件，其历史版本仍然保留
 </label>
 <label class="checkbox"><input v-model="pairConfirmed" type="checkbox" :disabled="busy||!!packetIssue">已核对本次原件、配套文件与配置的对应关系</label>
 <p v-if="busy&&uploadProgress" role="status">{{uploadProgress}}</p>
 <p v-if="error" class="error" role="alert">{{error}}</p>
 <p v-if="packet.length&&packetIssue" class="packet-alert">{{packetIssue}}</p>
 <section v-if="discardPending" class="cancel-question" tabindex="-1" ref="discardAlert" role="alert">
  <p>关闭后会清空这次尚未提交的选择和说明。检出状态与已保存版本不受影响。</p>
  <div class="action-row"><button type="button" @click="discardPending=false">继续编辑</button>
   <button type="button" class="danger" @click="cancelDialog">放弃本次选择并关闭</button></div>
 </section>
 <button v-else class="primary full" :disabled="busy||!!packetIssue||!pairConfirmed||!reason.trim()||!!omitted.length&&!omissionsConfirmed"
  @click="upload">{{busy?'正在校验与检入…':attributesOnly?'更新属性并检入新迭代':'校验并保存新迭代'}}</button>
</template>
<template v-if="modal==='new-revision'"><h2>发起后续正式修订</h2><p><template v-if="doc.current_revision">当前 {{doc.current_revision}} 版继续供授权用户使用。</template>新修订需重新检入、审批和发布。</p><label>变更原因<textarea v-model="reason"></textarea></label><p v-if="error" class="error">{{error}}</p><button class="primary" @click="command('new-revision',{reason})">创建新修订草稿</button></template>
<template v-if="modal==='verify-origin'"><h2>核验历史资料来源</h2><p>{{doc.origin.source_path}}</p><label>核验依据<textarea v-model="reason"></textarea></label><button class="primary" @click="command('verify-origin',{reason})">记录核验，后续仍须正常审批</button></template><template v-if="modal==='snapshot' && snapshot"><SnapshotView :snapshot="snapshot" :comparison="comparison" :comparison-error="comparisonError" :busy="busy" :viewable="allow('preview')" @inspect="inspectSnapshotFile"/><button class="primary" :disabled="busy" @click="modal='';tab='files'">查看此快照对应的文件与预览</button></template>
<template v-if="modal==='withdraw-draft'"><h2>撤销当前草稿</h2><p>撤销后从文档库隐藏，编号和历史保留，可在草稿回收站恢复。</p><label>撤销原因<textarea v-model="reason"></textarea></label><button :disabled="busy||!reason.trim()" @click="run(async()=>{await api('drafts/withdraw',{id:doc.id,version:doc.version,reason});clearDocument();await loadList()},'草稿已撤销')">确认撤销</button></template><template v-if="modal==='restore' && restoreSource"><h2>从历史版本恢复为新草稿</h2><p>来源 {{restoreSource.label}}.{{restoreSource.number}} · {{restoreSource.files}} 个附件。保留原名、路径、原件和当时技术属性。</p><p v-if="['RELEASED','VOID'].includes(head.status)" class="muted">将自动建立下一修订的草稿；当前正式基线保持原状态，直至重新审批发布。</p><p v-else class="muted">将检入当前草稿的新迭代，并结束此次检出。已有迭代和正式资料均保留。</p><p class="snapshot-note">恢复内容须重新核对并送审；不会继承来源版本的审批决定。</p><label>恢复依据与变更原因<textarea v-model="reason" :disabled="busy" placeholder="说明恢复原因及后续核对要求"></textarea></label><p v-if="error" class="error">{{error}}</p><button class="primary full" :disabled="busy||!canRestore||!reason.trim()" @click="restoreHistory">{{busy?'正在校验与恢复…':'校验历史内容并建立新草稿'}}</button></template>
</section></div>
 </template>
 <style scoped>
 .backup-banner{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding:10px 14px;background:#fff4e4;color:#843c12;border:1px solid #ebc79b;border-radius:8px;margin-bottom:14px;font-size:14px;font-weight:600}
 .backup-banner button{color:#863e15;border-color:#e7c197;background:#fffbf6}
 .login-remember{display:flex;align-items:center;flex-wrap:wrap;gap:2px 10px;margin:-4px 0 16px}
 .login-remember label{flex-direction:row;align-items:center;gap:8px;min-height:32px;margin:0;color:#2e4650;font-size:14px;cursor:pointer}
 .login-remember input[type=checkbox]{width:17px;height:17px;margin:0;padding:0;accent-color:#117d76;cursor:pointer}
 .login-remember input:focus-visible{outline:2px solid #117d76;outline-offset:3px}
 .login-remember small{color:#536b76;font-size:12px;line-height:1.5}
 .grant-actions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(117px,100%),1fr));gap:5px;padding:12px;min-inline-size:0;border:1px solid #dce4ed;border-radius:8px;margin:12px 0}
 .grant-actions legend{font-size:13px;color:#415b73}
 .grant-actions .actions{grid-column:1/-1;margin-bottom:5px}
 .grant-actions label.checkbox{display:flex;align-items:center;gap:6px;font-size:13px;margin:0;min-height:30px}
 .grant-actions input[type=checkbox]{width:16px;height:16px;margin:0}
 .grants-scroll{overflow-x:auto}
.assembly-tree details summary{font-size:13px;color:#2c5b75;line-height:2.2}
.assembly-tree details{overflow-wrap:anywhere}
 .grants-scroll table td{overflow-wrap:anywhere}
 .legacy-workspace{max-width:none}
 .legacy-workspace .action-row{display:flex;flex-wrap:wrap;gap:10px}
 </style>
