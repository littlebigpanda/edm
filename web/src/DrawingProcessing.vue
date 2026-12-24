<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import EdmIcon from './EdmIcon.vue';

type State='WAITING'|'RUNNING'|'RETRY'|'ATTENTION'|'READY';
type Query={q:string;kind:string;state:string;basis:string;mine:boolean;page:number};
type FileJob={
 id:string;document_id:string;iteration_id:string;code:string;namespace:string;title:string;name:string;
 revision:string;iteration:number;scope:string;format:string;kind:string;state:State;
 attempts:number;retry_at:string|null;checked_at:string;author:string;started_at:string|null;finished_at:string|null;
 note:string;can_retry:boolean;reused:boolean;progress:{page_count?:number;completed?:number;recognized?:number;scan_count?:number};
 error_pages:number[];reduced_pages:number[];units:number;
};
type Result={items:FileJob[];page:number;page_size:number;total:number;counts:Record<string,number>;basis:string;attempt_limit:number;ocr_enabled:boolean};
const props=defineProps<{user:any;api:any;busy:boolean;initial?:Partial<Query>}>();
const emit=defineEmits(['open','remember']);
const labels:Record<string,string>={all:'全部',ATTENTION:'需处理',RETRY:'待重试',RUNNING:'处理中',WAITING:'排队中',READY:'已完成'};
const kinds:Record<string,string>={all:'全部类型',step:'三维预览',pdf:'PDF 正文',ocr:'扫描识别',office:'办公文档与文本'};
const production=computed(()=>props.user.role==='production');
const empty=():Query=>({q:'',kind:'all',state:'all',mine:false,basis:production.value?'released':'active',page:1});
const query=ref<Query>({...empty(),...props.initial});
const request=ref<Query>({...query.value});
const report=ref<Result|null>(null),pending=ref(false),error=ref(''),message=ref(''),refreshed=ref('');
const modal=ref<HTMLDialogElement>(),reason=ref(''),selected=ref<string[]>([]),plan=ref<{items:FileJob[];token:string}|null>(null);
const confirming=ref(false),retryError=ref(''),auto=ref(true),root=ref<HTMLElement>();
const locked=computed(()=>props.busy||pending.value||confirming.value);
const dirty=computed(()=>query.value.q.trim()!==request.value.q||query.value.kind!==request.value.kind||query.value.mine!==request.value.mine);
const selectable=computed(()=>report.value?.items.filter(r=>r.can_retry).map(r=>r.id)||[]);
const allChecked=computed(()=>!!selectable.value.length&&selectable.value.every(k=>selected.value.includes(k)));
const busyTasks=computed(()=>report.value&&['WAITING','RUNNING','RETRY'].some(key=>report.value!.counts[key]>0));
const retryRows=computed(()=>plan.value?.items||report.value?.items.filter(r=>selected.value.includes(r.id))||[]);
const pages=computed(()=>Math.max(1,Math.ceil((report.value?.total||0)/(report.value?.page_size||25))));
const time=(value:string|null)=>value?new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'—';
const pageNames=(names:number[])=>names.slice(0,6).join('、')+(names.length>6?' 等 '+names.length+' 页':' 页');
let epoch=0,alive=true,timer:ReturnType<typeof setInterval>|undefined;
function clearSelection(){
 selected.value=[];reason.value='';retryError.value='';plan.value=null;modal.value?.close();
}
async function load(page=1,background=false){
 if(locked.value)return;
 const p={...query.value,q:query.value.q.trim(),page,basis:production.value?'released':query.value.basis};
 const token=++epoch;
 pending.value=true;error.value='';
 if(!background){clearSelection();report.value=null;refreshed.value='';message.value=''}
 try{
  const params=new URLSearchParams({state:p.state,kind:p.kind,basis:p.basis,q:p.q,page:String(page)});
  if(p.mine)params.set('mine','1');
  // A worker may finish while the server is checking the visible result a second time.
  // Only repeat the read. Retry submissions still need an explicit confirmation.
  async function read():Promise<Result>{
   const path='drawings/processing?'+params;
   for(let attempt=0;;attempt++){
    try{return await props.api(path)}
    catch(e:any){if(!alive||token!==epoch||e.status!==409||attempt>=2)throw e}
   }
  }
  let data=await read();
  if(!alive||epoch!==token)return;
  const last=Math.max(1,Math.ceil(data.total/data.page_size));
  if(page>last){
   p.page=last;params.set('page',String(last));
   data=await read();
  }
  if(!alive||epoch!==token)return;
  if(data.basis!==p.basis||!Array.isArray(data.items)||data.page!==p.page||!data.counts)throw Error('返回结果与当前范围不一致。');
  query.value={...p};request.value={...p};report.value=data;
  refreshed.value=new Date().toLocaleTimeString('zh-CN',{hour12:false});
  emit('remember',{...p});
 }catch(e:any){
  if(epoch===token&&alive){
   clearSelection();report.value=null;refreshed.value='';error.value=e.message||'无法读取处理进度，请重试。';
  }
 }finally{if(epoch===token)pending.value=false}
}
function choose(name:string){
 if(locked.value)return;
 query.value.state=name;void load();
}
function basis(mode:string){
 if(locked.value)return;
 query.value.basis=mode;void load();
}
function clear(){
 if(locked.value)return;
 query.value=empty();void load();
}
function selectAll(){selected.value=allChecked.value?[]:[...selectable.value]}
function cancel(){
 if(confirming.value)return;
 plan.value=null;reason.value='';retryError.value='';modal.value?.close();
}
async function retry(confirm=false){
 if(locked.value||dirty.value||!selected.value.length||!reason.value.trim()||production.value||
    selected.value.some(id=>!selectable.value.includes(id))||(confirm&&!plan.value?.token))return;
 const token=++epoch;
 confirming.value=true;retryError.value='';
 try{
  const data=await props.api('drawings/processing/retry',{operation:confirm?'confirm':'preview',
    reason:reason.value.trim(),ids:[...selected.value],basis:request.value.basis,...(confirm?{token:plan.value?.token}:{})});
  if(!alive||token!==epoch)return;
  if(!confirm){
   const reviewed=new Set<string>();
   if(!data.token||!Array.isArray(data.items)||data.items.length!==selected.value.length)throw Error('核对清单已变化。');
   for(const item of data.items){
    const original=report.value?.items.find(r=>r.id===item.id);
    if(!original||!selected.value.includes(item.id)||reviewed.has(item.id)||original.iteration_id!==item.iteration_id||
        original.document_id!==item.document_id||original.kind!==item.kind)throw Error('核对清单已变化。');
    reviewed.add(item.id);
   }
   plan.value=data;
  }else{
   confirming.value=false;
   const total=data.queued;
   clearSelection();
   await load(request.value.page);
   if(alive)message.value='已将 '+total+' 项重新排队。'+(report.value?'处理结果以刷新后的记录为准。':'请重新读取进度，无需重复提交。');
  }
 }catch(e:any){
  if(alive&&token===epoch){
   const note=e.message||'处理状态已变化，请刷新后核对。';
   plan.value=null;
   if([401,403,404,409].includes(e.status)){clearSelection();report.value=null;error.value=note}
   else retryError.value=note;
  }
 }finally{if(token===epoch)confirming.value=false}
}
function begin(row?:FileJob){
 if(locked.value||dirty.value)return;
 if(production.value||row&&!row.can_retry)return;
 if(row)selected.value=[row.id];
 if(!selected.value.length||selected.value.some(k=>!selectable.value.includes(k)))return;
 plan.value=null;reason.value='';retryError.value='';modal.value?.showModal();
}
function open(row:FileJob){
 if(!locked.value&&!dirty.value&&report.value?.items.some(r=>r.id===row.id&&r.iteration_id===row.iteration_id&&r.document_id===row.document_id))emit('open',{id:row.document_id,selected_iteration_id:row.iteration_id,query_basis:request.value.basis},row.id)
}
function focusUpdate(){
 if(document.hidden){
  ++epoch;pending.value=false;confirming.value=false;report.value=null;refreshed.value='';clearSelection();
 }else if(!locked.value)void load(request.value.page);
}
function refresh(){
 if(!document.hidden&&busyTasks.value&&auto.value&&!dirty.value&&!selected.value.length&&!modal.value?.open&&!locked.value)
  void load(request.value.page,true)
}
watch(()=>props.busy,busy=>{
 if(!busy&&alive&&!document.hidden&&!pending.value&&!confirming.value&&!report.value&&!error.value)void load(request.value.page);
});
watch(()=>[props.user.id,props.user.role,props.user.role_generation],()=>{
 ++epoch;clearSelection();query.value=empty();request.value={...query.value};report.value=null;pending.value=false;confirming.value=false;refreshed.value='';message.value='';error.value='';void load()
});
onMounted(()=>{
 void load(query.value.page);timer=setInterval(refresh,10000);document.addEventListener('visibilitychange',focusUpdate)
});
onBeforeUnmount(()=>{alive=false;++epoch;clearInterval(timer);document.removeEventListener('visibilitychange',focusUpdate);clearSelection();report.value=null});
async function move(page:number){
 await load(page);await nextTick();root.value?.scrollIntoView({block:'start'})
}
</script>
<template>
<section class="processing" ref="root">
 <header class="processing-heading">
  <h1>图纸处理 <small v-if="report">{{report.counts.all}} 个附件</small></h1>
  <div class="processing-updates">
   <span v-if="refreshed">更新于 {{refreshed}}</span>
   <label class="inline"><input type="checkbox" v-model="auto">自动刷新</label>
   <button :disabled="locked" @click="load(dirty?1:request.page)"><EdmIcon name="updates"/>刷新</button>
  </div>
 </header>
 <div class="panel task-toolbar">
  <div class="processing-filter-line">
   <div v-if="!production" class="processing-source" role="group" aria-label="处理版本范围">
    <button :disabled="locked" :aria-pressed="query.basis==='active'" @click="basis('active')">工作版本</button>
    <button :disabled="locked" :aria-pressed="query.basis==='released'" @click="basis('released')">当前正式版</button>
   </div>
   <span v-else class="production-note">仅显示当前正式版</span>
   <label v-if="!production" class="inline"><input type="checkbox" :disabled="locked" v-model="query.mine" @change="load()">我检入的</label>
   <small v-if="report&&!report.ocr_enabled">扫描识别未启用</small>
  </div>
  <form class="processing-form" @submit.prevent="load()">
   <input v-model="query.q" aria-label="图纸处理关键词" placeholder="图号、旧号、名称或文件名" type="search" maxlength="100" :disabled="locked">
   <select v-model="query.kind" aria-label="处理类型" :disabled="locked" @change="load()">
    <option v-for="(label,value) of kinds" :key="value" :value="value">{{label}}</option>
   </select>
   <button class="primary" :disabled="locked"><EdmIcon name="search"/>查询</button>
   <button type="button" @click="clear" :disabled="locked">重置</button>
  </form>
  <div class="processing-bands" role="group" aria-label="按处理状态查看">
   <button v-for="(label,k) in labels" :key="k" :aria-pressed="query.state===k" :class="k" :disabled="locked" @click="choose(k)">
    <span>{{label}}</span><b>{{report?report.counts[k]:'—'}}</b>
   </button>
  </div>
 </div>
 <p v-if="message" class="notice" role="status">{{message}}</p>
 <p v-if="error" class="notice error" role="alert">{{error}} <button @click="load(request.page)" :disabled="locked">重新读取</button></p>
 <p v-else-if="(pending||busy)&&!report" class="panel empty" role="status">正在核对处理状态…</p>
 <div v-else-if="report" class="panel task-panel" :aria-busy="pending">
  <header class="task-result-heading">
   <span role="status">{{labels[request.state]}} · {{report.total}} 项</span>
   <div v-if="selectable.length&&!production" class="processing-buttons">
    <label class="inline"><input type="checkbox" :checked="allChecked" :disabled="locked||dirty" @change="selectAll">本页可重试</label>
    <button :disabled="locked||dirty||!selected.length" @click="begin()">重试所选（{{selected.length}}）</button>
   </div>
   <small v-else>按检入时间从新到旧</small>
  </header>
  <p v-if="dirty" class="notice">关键词已变化，查询后可打开或处理结果。</p>
  <p v-if="selected.length" class="task-tip">选择期间暂停自动刷新，确认前会重新核对任务与权限。</p>
  <div v-if="!report.items.length" class="empty"><h3>没有符合条件的处理记录</h3><p>可切换版本、类型或处理状态查看其他资料。</p></div>
  <template v-else>
   <div class="task-row task-head"><span>图纸与附件</span><span>类型</span><span>进度与说明</span><span>检入信息</span><span>操作</span></div>
   <article v-for="row in report.items" :key="row.id" class="task-row">
    <div class="task-file">
     <input v-if="row.can_retry" type="checkbox" :aria-label="'勾选 '+row.code+' '+row.name" v-model="selected" :value="row.id" :disabled="locked||dirty">
     <div><button class="task-link" @click="open(row)" :disabled="locked||dirty">{{row.title}}</button>
      <small>{{row.code}} · {{row.revision}}.{{row.iteration}}</small><small>{{row.name}}</small></div>
    </div>
    <div class="task-kind">{{kinds[row.kind]}}<small>{{row.format}}</small></div>
    <div class="task-status">
     <strong :class="row.state">{{labels[row.state]}}</strong>
     <small v-if="row.progress.page_count">{{row.progress.completed}} / {{row.progress.page_count}} 页
        <template v-if="row.progress.scan_count"> · 识别 {{row.progress.recognized}} 页</template></small>
     <progress v-if="row.progress.page_count&&row.progress.completed!==row.progress.page_count" :value="row.progress.completed" :max="row.progress.page_count" aria-label="扫描处理进度"/>
     <small v-if="row.error_pages.length">未完成第 {{pageNames(row.error_pages)}}</small>
     <small v-if="row.reduced_pages.length">已降采样重试第 {{pageNames(row.reduced_pages)}}</small>
     <small v-if="row.note">{{row.note}}</small>
     <small v-if="row.retry_at">计划重试 {{time(row.retry_at)}}</small>
     <small v-if="row.started_at&&row.state==='RUNNING'">开始于 {{time(row.started_at)}}</small>
     <small v-if="row.attempts&&['RETRY','ATTENTION'].includes(row.state)">尝试 {{row.attempts}} / {{report.attempt_limit}} 次</small>
    </div>
    <div class="task-time">{{row.author}}<small>{{time(row.checked_at)}}</small></div>
    <div class="task-actions">
     <button @click="open(row)" :aria-label="'打开 '+row.code+' '+row.name" :disabled="locked||dirty">打开</button>
     <button v-if="row.can_retry" class="text-button" @click="begin(row)" :disabled="locked||dirty">重试</button>
    </div>
   </article>
  </template>
  <footer v-if="pages>1" class="task-pagination"><button :disabled="locked||dirty||request.page===1" @click="move(request.page-1)">上一页</button>
   <span>{{request.page}} / {{pages}}</span><button :disabled="locked||dirty||request.page>=pages" @click="move(request.page+1)">下一页</button>
  </footer>
 </div>
 <p class="task-foot">这里显示有权查阅的三维模型和可检索正文附件。处理结果不改变原件、送审快照或发布状态。</p>
 <dialog ref="modal" aria-label="核对重试任务" @cancel.prevent="cancel()" class="task-modal">
  <form @submit.prevent="retry(!!plan)">
   <h2>核对重试任务</h2>
   <p>共 {{selected.length}} 项。<template v-if="retryRows.some(row=>row.kind==='step')">将从原件重新生成三维预览。</template><template v-if="retryRows.some(row=>row.kind!=='step')">保留已完成的页面，仅重试未完成的正文。</template></p>
   <div class="retry-entries">
    <div v-for="row in retryRows" :key="row.id">
     <b>{{row.code}} · {{row.revision}}.{{row.iteration}}</b> {{row.name}}
     <small>{{row.note}}</small>
    </div>
   </div>
   <label>重试原因<textarea required maxlength="300" :disabled="confirming||!!plan" v-model="reason" placeholder="如已核对原件，转换服务已恢复"></textarea></label>
   <p v-if="retryError" role="alert" class="error">{{retryError}}</p>
   <p v-if="plan" class="notice">已核对版本与处理状态，请确认重新排队。</p>
   <div class="processing-buttons"><button type="button" :disabled="confirming" @click="cancel()">取消</button>
    <button class="primary" :disabled="confirming||!reason.trim()">{{confirming?'正在核对…':plan?'确认重新排队':'预览重试清单'}}</button>
   </div>
  </form>
 </dialog>
</section>
</template>
<style scoped>
.processing{min-width:0;scroll-margin-top:74px}
.processing :where(h1,h2,h3,p){margin:0}
.processing-heading,.processing-updates,.processing-filter-line,.processing-buttons,.task-result-heading,.task-actions,.task-pagination{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.processing-heading,.task-result-heading{justify-content:space-between}
.processing-heading{margin-bottom:14px}
.processing h1{display:flex;align-items:center;gap:12px;font-size:24px;color:#143745}
.processing h1 small,.processing small,.task-foot{font-size:12px;font-weight:400;color:#5c737e}
.processing button{display:inline-flex;gap:6px;align-items:center;justify-content:center;min-height:35px}
.processing button:focus-visible{outline:2px solid #04756c;outline-offset:2px}
.processing .inline{display:inline-flex;align-items:center;gap:7px;margin:0;flex-direction:row;font-weight:400;font-size:13px;white-space:nowrap}
.processing .inline input,.task-file>input{width:16px;height:16px;min-height:0;flex:none;margin:0;accent-color:#0c7c72}
.processing-updates{color:#5d7780;font-size:12px}
.processing .task-toolbar{margin:0 0 14px;padding:14px 18px;display:grid;gap:12px}
.processing-source{display:flex;border-radius:7px;background:#eef3f4;padding:3px}
.processing-source button{border:none;background:transparent;border-radius:5px;min-height:30px;padding:5px 12px}
.processing-source button[aria-pressed=true]{background:white;color:#086e64;font-weight:650;box-shadow:0 1px 4px #173b431a}
.processing-filter-line small{margin-left:auto}
.processing-form{display:grid;gap:8px;grid-template-columns:minmax(0,1fr) minmax(154px,.38fr) auto auto}
.processing-form input,.processing-form select{width:100%;min-width:0;height:38px}
.processing-bands{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
.processing-bands button{padding:10px 12px;display:flex;justify-content:space-between;color:#46616b;gap:4px;border:1px solid #dfe8ea}
.processing-bands b{font-size:17px;line-height:1.1}
.processing-bands button[aria-pressed=true]{background:#e6f7f3;border-color:#91c9c0;color:#09695e}
.processing-bands button.ATTENTION b{color:#b0452b}
.processing .task-panel{padding:0;overflow:hidden}
.task-result-heading,.task-pagination{padding:11px 18px}
.task-pagination{justify-content:flex-end}
.task-result-heading span{font-weight:600}
.processing .task-tip,.processing .task-foot{padding:10px 2px;line-height:1.7}
.processing .task-tip{padding-inline:18px;background:#fef9ed;color:#845415}
.task-row{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(80px,.55fr) minmax(0,1.4fr) minmax(95px,.6fr) minmax(80px,.43fr);gap:14px;align-items:center;padding:15px 18px;border-top:1px solid #e4eaec;overflow-wrap:anywhere}
.task-row>*,.task-file>div{min-width:0}
.task-row small,.retry-entries small{display:block;line-height:1.55;margin-top:3px}
.task-row:hover{background:#fafdfc}
.task-row.task-head{background:#f4f8fa;color:#4b6670;font-weight:600;font-size:12px;padding-block:10px}
.task-file{display:flex;align-items:center;gap:10px}
.processing .task-link{background:transparent;padding:0;min-height:0;border:0;font-weight:650;text-align:left;justify-content:flex-start;color:#173845;line-height:1.5;white-space:normal;overflow-wrap:anywhere;max-width:100%}
.processing .task-link:hover{color:#07746b;text-decoration:underline}
.task-status strong{display:inline-block;font-size:12px;line-height:1.5;padding:2px 7px;border-radius:4px;background:#edf2f5;color:#405f70}
.task-status .READY{background:#def3ec;color:#0b655a}
.task-status .RUNNING{background:#e2f0fc;color:#155d94}
.task-status .RETRY{background:#fff3d9;color:#8a5303}
.task-status .ATTENTION{background:#fff0ee;color:#a93821}
.task-status progress{display:block;height:7px;width:100%;max-width:180px;margin:6px 0;accent-color:#0e7d73}
.task-actions{gap:3px}
.task-actions button{min-height:31px;padding:5px 8px}
.task-modal{width:min(510px,94vw);border:0;border-radius:12px;padding:0;max-height:92dvh;overflow:auto;color:#143642}
.task-modal::backdrop{background:#10293675}
.task-modal form{padding:22px;display:grid;gap:13px}
.task-modal h2{font-size:20px}
.task-modal label,.task-modal textarea{display:block;width:100%}
.task-modal textarea{margin-top:6px;min-height:70px}
.task-modal .processing-buttons{justify-content:flex-end}
.retry-entries{display:grid;gap:6px;background:#f5f8f9;padding:12px;max-height:32dvh;overflow:auto;overflow-wrap:anywhere}
.retry-entries div+div{border-top:1px solid #dfe8eb;padding-top:8px}
@media(max-width:1110px){
 .task-row{grid-template-columns:minmax(0,1.45fr) 92px minmax(0,1.15fr) 100px 66px;gap:9px}
 .processing-bands button{padding:10px 8px}
 .task-actions{flex-direction:column;align-items:flex-start}
}
@media(max-width:760px){
 .processing h1{font-size:21px}
 .processing-updates span{display:none}
 .task-row.task-head{display:none}
 .task-row{grid-template-columns:minmax(0,1fr) auto;align-items:start;gap:9px 12px;padding:13px}
 .task-kind{text-align:right;font-size:12px}
 .task-time{grid-row:3;grid-column:1;font-size:12px;align-self:center}
 .task-time small{display:inline;margin-left:6px}
 .task-status{grid-column:1/-1}
 .task-actions{flex-direction:row;justify-content:flex-end;grid-column:2;grid-row:3}
 .processing-bands{grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
 .processing-form{grid-template-columns:minmax(0,1fr) auto auto}
 .processing-form input{grid-column:1/-1}
 .processing-form select{min-width:0}
 .processing .task-toolbar{padding:11px;gap:10px}
 .task-result-heading{padding:10px 12px}
 .processing-buttons{gap:6px}
 .processing-bands button{min-height:34px;padding:7px;font-size:12px}
 .processing-bands b{font-size:14px}
}
@media(max-width:460px){
 .processing-heading{gap:6px}
 .processing-heading h1{gap:6px}
 .processing-heading h1 small{display:none}
 .processing-source button{padding-inline:8px;font-size:12px}
 .processing button{font-size:12px}
 .processing-updates{gap:6px}
 .processing .inline{font-size:12px}
 .processing-bands button{overflow-wrap:anywhere}
 .processing-filter-line{gap:5px}
 .task-actions button{padding:4px 6px}
}
</style>
