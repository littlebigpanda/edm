<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import EdmIcon from './EdmIcon.vue';
import TitleSheet from './TitleSheet.vue';
import TitlePanelPicker from './TitlePanelPicker.vue';
import TitleRecord from './TitleRecord.vue';
import {labels,mainFields,operation,sourceNames,submittedValues,templateFields,timeText,tips} from './title_fields';
import type {Box,Layout,Trace} from './title_fields';

const props=defineProps<{user:any;api:any;id:string;busy:boolean}>();
const emit=defineEmits(['back','select','open']);
const root=ref<HTMLElement>(),job=ref<any>(null),loading=ref(false),working=ref(false),error=ref(''),note=ref('');
const panelIndex=ref(0);
const page=ref(1),ready=ref(false),focusKey=ref('code'),highlight=ref<Box>(),hidden=ref(false),different=ref(false);
const values=ref<Record<string,string>>({}),apply=ref<string[]>([]),reason=ref(''),namespace=ref('RT'),category=ref('机械零件');
const base=ref(''),more=ref(false),form=ref<HTMLDialogElement>(),plan=ref<any>(null),ack=ref(false),feedback=ref('');
const rechecking=ref(false),receipt=ref<any>(),decision=ref<HTMLDialogElement>(),question=ref('');
const busy=computed(()=>props.busy||loading.value||working.value);
const selected=computed(()=>job.value?.document);
const pending=computed(()=>['PENDING','RUNNING'].includes(job.value?.status));
const frozen=computed(()=>!!job.value?.reviewed);
const rows=computed<any[]>(()=>job.value?.fields||[]);
const permitted=computed(()=>templateFields(job.value?.attributes||[],category.value)
  .filter(k=>selected.value||k!=='title'));
const allValues=computed(()=>submittedValues(values.value,apply.value,permitted.value));
const body=computed(()=>({...allValues.value,reason:reason.value.trim(),
 ...(selected.value?{}:{namespace:namespace.value.trim(),category:category.value})}));
const dirty=computed(()=>different.value||!!(base.value&&!frozen.value&&JSON.stringify(body.value)!==base.value));
const history=computed(()=>job.value?.history||[]);
const details=computed(()=>rows.value.filter(f=>!mainFields.includes(f.key)));
const extras=computed(()=>details.value.filter(f=>!!values.value[f.key]).length);
const msg=computed(()=>{
 if(!job.value||pending.value||frozen.value)return '';
 if(job.value.result?.panels?.length||job.value.notes?.includes('panel_limit'))return '请先选择一处标题栏或框选实际区域后重读。';
 if(job.value.status!=='READY')return job.value.failure;
 if(selected.value?.locked)return '草稿已检出，须先完成或取消检出，再回来提交核对。';
 if(!ready.value)return '请等待图面加载完成。';
 if(different.value)return '选区或读图设置尚未应用，请重读或撤销设置后提交。';
 if(!selected.value&&(!values.value.code?.trim()||!values.value.title?.trim()||!namespace.value.trim()))return '建档须填写图号、名称和编号空间。';
 if(!Object.keys(allValues.value.values).length)return '请至少核对或补录一项。';
 if(!reason.value.trim())return '请填写核对说明。';
 return ''
});
const endpoint='title-blocks/'+props.id;
let seq=0,alive=true,timer:ReturnType<typeof setTimeout>,beforeHide=false,lastSignature='',key='',accept:()=>void;
function valid(n:number){return alive&&seq===n}
function scrollTop(){void nextTick(()=>root.value?.scrollIntoView({block:'start'}))}
function old(k:string){
 const d=selected.value;
 return d?String(({title:d.title,code:d.code,revision:d.revision} as Record<string,string>)[k]??d.attributes?.[k]??''):''
}
function readFrom(k:string):Trace|undefined{return job.value?.result?.fields?.[k]}
function focus(k:string,box?:Box){focusKey.value=k;highlight.value=box}
function fragmentBounds(k:string){
 const candidate=readFrom(k);
 const b=(k===focusKey.value&&highlight.value)||candidate?.cell||candidate?.box;
 if(!b)return null;
 const x=Math.max(0,b[0]-48),y=Math.max(0,b[1]-48),a=job.value.result.aspect;
 return {x,y:y/a,width:Math.min(10000,b[2]+48)-x,height:(Math.min(10000,b[3]+48)-y)/a}
}
function fragment(k:string){
 const box=fragmentBounds(k);
 return box?Object.values(box).join(' '):''
}
function clipId(k:string){return 'fragment-'+job.value.generation+'-'+k}
function edited(k:string){return (values.value[k]||'').trim()!==(readFrom(k)?.value||'')}
function use(k:string,item?:Trace){values.value[k]=item?.value||'';focus(k,item?.cell)}
function toggle(k:string){apply.value=apply.value.includes(k)?apply.value.filter(x=>x!==k):[...apply.value,k]}
function preset(data:any){
 panelIndex.value=0;
 values.value={...(data.reviewed?.values||data.values)};ready.value=false;different.value=false;
 category.value=data.document?.category||'机械零件';namespace.value='RT';reason.value='';
 apply.value=data.document?[]:permitted.value.filter(k=>!!values.value[k]);
 page.value=data.page;more.value=false;highlight.value=undefined;focusKey.value='code';
 base.value=JSON.stringify(body.value);lastSignature=key=''
}
function stop(){
 clearTimeout(timer);job.value=null;ready.value=false;values.value={};apply.value=[];base.value='';different.value=false;
 plan.value=null;form.value?.close();decision.value?.close();question.value='';reason.value=''
}
function schedule(){
 clearTimeout(timer);
 if(!alive||hidden.value||!job.value||receipt.value)return;
 timer=setTimeout(()=>{if(!working.value&&!loading.value&&!props.busy)void load(true);else schedule()},pending.value?2000:40000)
}
async function load(quiet=false){
 if(working.value||loading.value||hidden.value||!alive)return;
 clearTimeout(timer);
 const n=++seq;loading.value=!quiet;error.value='';
 try{
  let data;
  for(let i=0;;i++){
   try{data=await props.api(endpoint);break}
   catch(e:any){if(i>0||e.status!==409||!valid(n))throw e}
  }
  if(!valid(n)||hidden.value)return;
  if(data.id!==props.id)throw Error('返回图面不匹配，请从列表重新打开。');
  const prior=job.value;
  const same=prior?.generation===data.generation&&prior.status===data.status&&prior.reviewed?.id===data.reviewed?.id&&
    prior.document?.version===data.document?.version&&prior.document?.locked===data.document?.locked;
  if(!same){
   if(prior&&!pending.value)note.value='图面或档案已更新，请按当前结果重新核对。';
   stop();job.value=data;preset(data)
  }else job.value=data;
  if(beforeHide){beforeHide=false;ready.value=false}
 }catch(e:any){
  if(valid(n)){stop();error.value=e.message}
 }finally{if(valid(n)){loading.value=false;rechecking.value=false;schedule()}}
}
function imageError(){stop();error.value='图面暂时不可访问。请刷新任务，核对原件和预览权限。'}
function guard(message:string,fn:()=>void){
 if(busy.value)return;
 if(!message){fn();return}
 question.value=message;accept=fn;decision.value?.showModal()
}
function proceed(){decision.value?.close();question.value='';accept?.()}
function leave(){guard(dirty.value?'本次修改尚未提交，返回列表后将丢失。确定返回？':'',()=>emit('back'))}
function open(){
 const row=receipt.value||{document:selected.value.id,iteration:selected.value.iteration,attachment:job.value.attachment};
 guard(dirty.value?'打开档案将放弃当前未提交的修改。确定继续？':'',()=>emit('open',row))
}
async function execute(task:(n:number)=>Promise<void>){
 if(working.value||props.busy||!alive)return;
 clearTimeout(timer);working.value=true;error.value=feedback.value=note.value='';
 const current=++seq;
 try{await task(current)}
 catch(e:any){
  if(valid(current)){
   if([401,403,404].includes(e.status)){stop();error.value=e.message}
   else if(plan.value){feedback.value=e.message}
   else {error.value=e.message;scrollTop()}
  }
 }finally{if(valid(current)){working.value=false;loading.value=false;schedule()}}
}
function reprocess(config:Layout={method:'auto',rotation:0},target=job.value.page,template?:any){
 const message=frozen.value?'将重新读取原件。已确认的记录保留在核对历史中。确定重读？':
   (base.value&&base.value!==JSON.stringify(body.value))?'本次人工修改尚未提交，重读将重新填入识别结果。确定重读？':'';
 guard(message,()=>void execute(async n=>{
  const reply=await props.api(endpoint+'/reread',{generation:job.value.generation,...(template?{template}:{config}),page:target});
  if(!valid(n))return;
  stop();job.value={...reply,filename:'正在读取第 '+target+' 页',status:'PENDING',attempts:0};scrollTop()
 }))
}
function goPage(){
 const n=Number(page.value);
 if(!Number.isInteger(n)||n<1||n>job.value.result.pages||n===job.value.page)return;
 if(!selected.value){reprocess({method:'auto',rotation:0},n);return}
 guard(dirty.value?'切换图面将放弃本页未提交的修改。确定继续？':'',()=>void execute(async ticket=>{
  const other=await props.api('title-blocks/queue',{attachment:job.value.attachment,page:n});
  if(valid(ticket))emit('select',other.id)
 }))
}
function dismiss(){
 guard('放弃这份待建档任务？原件与审计留存，任务将从列表移除。',()=>void execute(async n=>{
  await props.api(endpoint+'/reread',{generation:job.value.generation,dismiss:true});
  if(valid(n))emit('back','已放弃待建档任务，未新建图号。')
 }))
}
function saveLayout(data:any,after:(id:string)=>void){
 void execute(async n=>{
  const reply=await props.api('title-blocks/layouts',data);
  if(valid(n)){job.value.layouts=reply.layouts;after(reply.saved)}
 })
}
function prepare(){
 if(busy.value||msg.value||frozen.value||!ready.value)return;
 void execute(async n=>{
  const signature=JSON.stringify([job.value.generation,body.value]);
  if(signature!==lastSignature){key=crypto.randomUUID();lastSignature=signature}
  const data={...body.value,generation:job.value.generation,key};
  const res=await props.api(endpoint+'/preview',data);
  if(!valid(n)||hidden.value)return;
  plan.value={...res.plan,data,token:res.token};ack.value=false;
  await nextTick();if(valid(n))form.value?.showModal()
 })
}
function closePreview(){if(!working.value){form.value?.close();plan.value=null;feedback.value=''}}
function commit(){
 if(!plan.value||busy.value||!!plan.value.warnings.length&&!ack.value)return;
 void execute(async n=>{
  const result=await props.api(endpoint+'/commit',{...plan.value.data,token:plan.value.token,acknowledged:ack.value});
  if(!valid(n))return;
  stop();receipt.value=result;scrollTop()
 })
}
function visibility(){
 hidden.value=document.hidden;
 if(hidden.value){
  clearTimeout(timer);ready.value=false;beforeHide=true;form.value?.close();plan.value=null;decision.value?.close();
  if(!working.value){++seq;loading.value=false}
 }else if(!receipt.value&&!working.value){rechecking.value=true;void load()}
}
function warn(e:BeforeUnloadEvent){if(dirty.value){e.preventDefault();e.returnValue=true}}
watch(()=>props.busy,b=>{if(!b&&!job.value&&!loading.value&&!receipt.value&&!error.value)void load()});
onMounted(()=>{
 void load();document.addEventListener('visibilitychange',visibility);window.addEventListener('beforeunload',warn)
});
onBeforeUnmount(()=>{
 alive=false;++seq;stop();receipt.value=null;document.removeEventListener('visibilitychange',visibility);window.removeEventListener('beforeunload',warn)
});
</script>
<template>
<section class="title-review" ref="root">
 <div class="rv-head">
  <button :disabled="busy" @click="leave"><EdmIcon name="left"/>返回任务</button>
  <div class="rv-title" v-if="!hidden">
   <h1>{{receipt?'核对完成':job?.filename||'图面核对'}}</h1>
   <small v-if="job?.scope">{{selected?selected.code+' · '+selected.label+' · ':'待建档 · '}}{{job.scope}}</small>
  </div>
  <button v-if="!hidden&&selected" :disabled="busy" @click="open">查看档案</button>
  <button v-if="!hidden&&job&&!selected&&job.scope&&job.status!=='RUNNING'" :disabled="busy" @click="dismiss">放弃建档</button>
 </div>
 <template v-if="!hidden&&!rechecking">
  <div class="rv-notice error" v-if="error" role="alert">{{error}} <button v-if="!job" :disabled="busy" @click="load()">重新读取</button></div>
  <p v-if="note" class="rv-notice" role="status">{{note}}</p>
  <article v-if="receipt" class="panel rv-success">
   <span class="rv-check"><EdmIcon name="check"/></span>
   <h2>{{receipt.code}} · {{receipt.label}}</h2>
   <p>{{({create:'已建档并检入草稿。',amend:'已检入草稿的新迭代，沿用原件和配套附件。',record:'核对结果已记录，档案和迭代保持不变。'} as any)[receipt.review.action]}}未改变正式发布状态。</p>
   <div class="rv-actions"><button class="primary" :disabled="busy" @click="open">查看本次档案</button><button :disabled="busy" @click="emit('back','核对记录已保存。')">继续核对其他图纸</button></div>
   <TitleRecord :record="receipt.review"/>
  </article>
  <article v-else-if="pending||(!job&&loading)" class="panel rv-state" aria-live="polite">
   <div class="rv-spinner"></div>
   <h2>{{!job?'正在读取图面':job.status==='RUNNING'?'正在定位图框与标题栏':job.retry_at?'等待自动重试':'已加入识别队列'}}</h2>
   <p v-if="job">{{job.failure||'原件已保存，可以离开本页，稍后回到任务列表查看。'}}</p>
   <p v-if="job?.retry_at">已尝试 {{job.attempts}} 次 · 下次处理 {{timeText(job.retry_at)}}</p>
   <button v-if="job" :disabled="busy" @click="load()">刷新进度</button>
  </article>
  <article v-else-if="job?.status==='FAILED'" class="panel rv-state">
   <h2>第 {{job.page}} 页未能识别</h2>
   <p>{{job.failure}} 原件保留，未自动修改档案。</p>
   <p v-if="job.attempts">本轮已尝试 {{job.attempts}} 次</p>
   <div class="rv-actions"><button class="primary" :disabled="busy" @click="reprocess()">自动定位重试</button>
    <button v-if="job.page!==1&&!selected" :disabled="busy" @click="reprocess({method:'auto',rotation:0},1)">返回第 1 页</button></div>
  </article>
  <template v-else-if="job?.status==='READY'">
   <div class="rv-summary">
    <div class="rv-actions">
     <span class="rv-tag" :class="{done:frozen}">{{frozen?'已核对':selected?'核对草稿':'核对后建档'}}</span>
     <strong>读到 {{Object.keys(job.values).length}} 项</strong>
     <span v-if="job.missing.length&&!frozen">缺 {{job.missing.map((k:string)=>labels[k]).join('、')}}</span>
     <span v-if="job.result.ocr_engine">本地 OCR</span>
    </div>
    <form v-if="job.result.pages>1" class="rv-pages" @submit.prevent="goPage">
     <label>第 <input type="number" aria-label="识别页码" v-model.number="page" min="1" :max="job.result.pages" :disabled="busy"> / {{job.result.pages}} 页</label>
     <button :disabled="busy||page===job.page||page<1||page>job.result.pages">{{selected?'打开该页':'改读该页'}}</button>
    </form>
   </div>
   <p v-if="job.notes.length" class="rv-notice">{{job.notes.map((k:string)=>tips[k]).filter(Boolean).join(' ')}}</p>
   <div class="rv-work">
    <TitleSheet @overview="panelIndex=0" :panel-index="panelIndex" :key="job.generation" :api="api" :job="job" :focus-key="focusKey" :busy="busy" :highlight="highlight" :layouts="job.layouts"
      @loaded="ready=true" @image-error="imageError" @read="reprocess" @layout="saveLayout" @focus="focus" @dirty="different=$event"/>
    <TitlePanelPicker v-if="job.result.panels?.length&&!frozen" :active="panelIndex" :job="job" :locked="busy" :ready="ready" :changed="different"
     @inspect="panelIndex=$event" @pick="reprocess({method:'auto',rotation:0},job.page,{kind:'panel',index:$event})"/>
    <div v-else class="panel rv-fields">
     <div class="rv-heading"><h2>{{frozen?'本次核对记录':'逐项核对'}}</h2>
      <span v-if="!frozen">{{selected?'仅写入勾选项':'图号与名称必填'}}</span>
     </div>
     <template v-if="frozen">
      <TitleRecord :record="job.reviewed"/>
      <p class="rv-hint">需要更正时，重新识别后再提交。原有记录会保留。</p>
     </template>
     <template v-else>
      <div v-if="!selected" class="rv-kind">
       <label>编号空间<input v-model="namespace" maxlength="40" :disabled="busy"></label>
       <label>资料分类<select v-model="category" :disabled="busy"><option v-for="t in job.attributes" :key="t.id" :value="t.category">{{t.category}}</option></select></label>
      </div>
      <div class="rv-grid rv-column"><span>图面字段</span><span>人工核对值</span><span>写入</span></div>
      <template v-for="(f,i) in rows" :key="f.key">
       <button v-if="i===4" class="rv-more" :aria-expanded="more" @click="more=!more">
        <span>{{more?'收起其他字段':'其他字段'}} · {{extras}} / {{details.length}}</span><span>{{more?'−':'+'}}</span>
       </button>
       <div v-if="i<4||more" class="rv-row" :class="{focused:focusKey===f.key,alert:readFrom(f.key)?.quality==='conflict'}">
        <div class="rv-grid">
         <button class="rv-label" :aria-label="'定位'+f.label" :title="readFrom(f.key)?'在图面定位':'未识别，可补录'" @click="focus(f.key,readFrom(f.key)?.cell)">
          <b>{{f.label}}</b>
          <small v-if="readFrom(f.key)?.quality==='conflict'" class="warn">有分歧</small>
          <small v-else-if="readFrom(f.key)">{{sourceNames[readFrom(f.key)!.source]}}</small>
          <small v-else class="warn">未读到</small>
         </button>
         <div class="rv-value">
          <svg v-if="ready&&fragment(f.key)" class="rv-source" :aria-label="f.label+'原图局部'" role="img"
               :viewBox="fragment(f.key)" preserveAspectRatio="xMinYMid meet">
           <defs><clipPath :id="clipId(f.key)"><rect v-bind="fragmentBounds(f.key)"/></clipPath></defs>
           <g :clip-path="'url(#'+clipId(f.key)+')'"><use :href="'#trace-sheet-'+job.generation"/></g>
          </svg>
          <input type="text" :aria-label="'核对'+f.label" v-model="values[f.key]" :placeholder="'补录'+f.label" autocomplete="off"
             :maxlength="f.limit" :disabled="busy" @focus="focus(f.key)" :class="{'rv-changed':edited(f.key)}">
          <small v-if="selected&&(old(f.key)||permitted.includes(f.key))" :class="{warn:!!old(f.key)&&old(f.key)!==values[f.key]}">档案{{f.key==='revision'?'修订':''}}　{{old(f.key)||'未填写'}}</small>
          <small v-else-if="!selected&&f.key==='revision'">图面版本单独留档，系统从 A.1 起步</small>
          <small v-if="edited(f.key)" class="rv-edited">已修改 <button @click="use(f.key,readFrom(f.key))">{{readFrom(f.key)?'还原 '+readFrom(f.key)!.value:'清空补录'}}</button></small>
         </div>
         <div class="rv-apply">
          <input v-if="permitted.includes(f.key)" type="checkbox" :aria-label="'写入'+f.label" :checked="apply.includes(f.key)&&!!values[f.key]?.trim()" :disabled="busy||!values[f.key]?.trim()" @change="toggle(f.key)">
          <span v-else-if="!selected&&['code','title'].includes(f.key)">必填</span>
          <span v-else title="保留在核对记录里">留档</span>
         </div>
        </div>
        <div v-if="readFrom(f.key)?.alternatives?.length" class="rv-options">
         <button v-for="alt in [readFrom(f.key)!,...readFrom(f.key)!.alternatives]" :key="alt.value"
            :aria-pressed="values[f.key]===alt.value" :disabled="busy" @click="use(f.key,alt)">{{alt.value}}</button>
        </div>
       </div>
      </template>
      <div class="rv-foot">
       <p class="rv-hint">{{selected?'图号、旧号和系统修订保持不变。未勾选的内容只留在核对记录里。':'核对后将原件检入新草稿，保留原文件名。'}}</p>
       <label>核对说明<input :disabled="busy" maxlength="500" v-model="reason" placeholder="记录核对依据或修正原因"></label>
       <p v-if="msg" class="rv-muted" role="status">{{msg}}</p>
       <button class="primary full" :disabled="busy||!!msg" @click="prepare">{{selected?'预览核对结果':'预览建档'}}</button>
      </div>
     </template>
     <details v-if="history.length>(frozen?1:0)" class="rv-history">
      <summary>此前的核对记录</summary>
      <TitleRecord v-for="entry in history.filter((x:any)=>x.id!==job.reviewed?.id)" :key="entry.id" :record="entry"/>
     </details>
    </div>
   </div>
  </template>
 </template>
 <dialog class="rv-dialog" ref="decision" aria-label="操作确认">
  <h2>请确认</h2><p>{{question}}</p><div class="rv-actions"><button @click="decision?.close()">取消</button><button class="primary" @click="proceed">确定继续</button></div>
 </dialog>
 <dialog class="rv-dialog" ref="form" aria-label="核对提交预览" @cancel.prevent="closePreview">
  <template v-if="plan&&!hidden">
   <h2>{{operation[plan.action]}}</h2>
   <p class="rv-ident"><strong>{{plan.namespace}} / {{plan.code}}　{{plan.title}}</strong><br>{{plan.scope}} · {{plan.category}} · {{plan.file}} 第 {{plan.page}} 页</p>
   <template v-if="plan.changes.length">
    <div class="rv-diff header"><span>写入项</span><span>当前值</span><span>提交后</span></div>
    <div v-for="item in plan.changes" :key="item.key" class="rv-diff">
     <b>{{labels[item.key]}}</b><span>{{item.before||'—'}}</span><strong>{{item.after}}</strong>
    </div>
   </template>
   <p v-else class="rv-notice">没有修改档案。只追加本次核对记录，版本保持不变。</p>
   <details class="rv-history"><summary>本次核对值与人工改动 · 修正 {{plan.edits.length}} 项</summary>
    <div class="rv-diff header"><span>字段</span><span>识别值</span><span>核对后</span></div>
    <div class="rv-diff" v-for="(v,k) in plan.values" :key="k">
     <span>{{labels[k]}}</span><span>{{job?.values[k]||'未读到'}}</span><b>{{v}}</b>
    </div>
    <p v-for="rm in plan.edits.filter((e:any)=>!e.after)" :key="rm.key">{{labels[rm.key]}}　已排除 {{rm.before}}</p>
   </details>
   <p>说明　{{plan.reason}}</p>
   <div class="rv-warn" v-if="plan.warnings.length">
    <p v-for="item in plan.warnings" :key="item">{{item}}</p>
    <label><input type="checkbox" v-model="ack" :disabled="working">已核对以上差异和缺项，确认保留</label>
   </div>
   <p class="rv-hint">{{plan.action==='amend'?'系统会检出当前草稿、沿用全部附件并检入新迭代。':''}}不会自动送审或发布。</p>
   <p v-if="feedback" role="alert" class="rv-notice error">{{feedback}}</p>
   <div class="rv-actions"><button :disabled="working" @click="closePreview">返回修改</button>
    <button class="primary" :disabled="working||!!plan.warnings.length&&!ack" @click="commit">{{working?'正在提交…':'确认'+operation[plan.action]}}</button>
   </div>
  </template>
 </dialog>
</section>
</template>
<style scoped>
.title-review{min-width:0;color:var(--ink);overflow-wrap:anywhere}
.rv-head,.rv-actions,.rv-summary,.rv-pages,.rv-heading,.rv-warn label,.rv-options{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.rv-head{gap:10px 16px;margin-bottom:15px}
.rv-head>button{min-height:38px}
.rv-title{flex:1 1 260px;min-width:0}
.rv-title h1{margin:0;line-height:1.45;font-size:21px;letter-spacing:0}
.rv-title small{font-size:13px;color:var(--muted)}
.rv-summary{justify-content:space-between;margin-bottom:13px;font-size:13px}
.rv-actions{color:#46626e;gap:10px 14px}
.rv-notice{padding:10px 14px;margin:0 0 14px;border-radius:6px;background:#fff4dc;color:#805019;font-size:13px}
.rv-tag{color:#275b8a;background:#e2effa;border:1px solid #cddfed;border-radius:6px;padding:4px 9px;font-weight:550}
.rv-tag.done{background:#e5f5ed;border-color:#c5e5d7;color:#186b50}
.rv-pages label{display:flex;flex-direction:row;align-items:center;margin:0;gap:6px;font-size:13px}
.rv-pages input{width:67px}
.rv-pages input,.rv-pages button{padding:5px 10px;font-size:13px;min-height:35px}
.rv-work{display:grid;grid-template-columns:minmax(0,1.28fr) minmax(390px,1fr);gap:16px;align-items:start}
.rv-work>:first-child{position:sticky;top:78px;align-self:start}
.rv-work>:first-child:has(details[open]){position:static}
.rv-fields{min-width:0;padding:0 18px}
.rv-heading{justify-content:space-between;padding:16px 0 12px}
.rv-heading h2,.rv-state h2,.rv-success h2{margin:0;line-height:1.45;font-size:18px}
.rv-heading span,.rv-hint,.rv-muted{font-size:12px;color:var(--muted)}
.rv-kind{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.45fr);gap:10px;margin-bottom:12px}
.rv-kind label,.rv-foot label{font-size:13px;font-weight:500;color:#365260;margin:0;min-width:0;display:grid;gap:5px}
.rv-kind input,.rv-kind select,.rv-value input,.rv-foot input{width:100%;min-width:0;max-width:100%;height:38px;font-size:14px;padding:7px 9px;line-height:1.5}
.rv-grid{display:grid;grid-template-columns:77px minmax(0,1fr) 41px;gap:10px;align-items:start}
.rv-grid>*{min-width:0}
.rv-column{padding:8px 18px;margin-inline:-18px;background:#f4f8fa;font-size:12px;color:#506674}
.rv-column span:last-child{text-align:center}
.rv-row{padding:11px 18px;margin:0 -18px;border-top:1px solid #e6edef;border-left:3px solid transparent;padding-left:15px}
.rv-row.focused{background:#f2faf9;border-left-color:#1c9287}
.rv-label{display:grid;align-content:start;justify-items:start;justify-content:start;gap:3px;background:none;border:0;color:#234552;padding:0;text-align:left;font-size:14px}
.rv-label:hover{color:#0a7169}
.rv-label b{font-weight:550}
.rv-source{display:none}
.rv-value small,.rv-label small{display:block;font-size:12px;color:#627984;line-height:1.5}
.rv-value small{margin-top:4px}
.rv-value small.warn,.rv-label small.warn{color:#995914}
.rv-value input.rv-changed{background:#f8fcff;border-color:#639fc3}
.rv-value .rv-edited,.rv-edited button{color:#136a82}
.rv-edited button{display:inline;padding:0;border:0;background:transparent;min-height:0;text-decoration:underline;text-underline-offset:3px;font-size:12px;text-align:left;word-break:break-all}
.rv-apply{display:grid;justify-items:center;align-content:center;min-height:38px;font-size:12px;color:#48616c}
.rv-apply input,.rv-warn input{height:17px;width:17px;margin:0;flex:0 0 17px}
.rv-options{margin:7px 0 0 86px;gap:6px}
.rv-options button{font-size:12px;padding:4px 8px;min-height:28px;word-break:break-all}
.rv-options button[aria-pressed=true]{color:#0e6b63;border-color:#57a39b;background:#e8f6f3}
.rv-more{display:flex;width:100%;justify-content:space-between;align-items:center;padding:12px 0;font-size:13px;font-weight:550;border:0;border-block:1px solid var(--edge);color:#186b68;border-radius:0}
.rv-more span:last-child{font-size:20px;line-height:1}
.rv-foot{padding:13px 0 17px}
.rv-foot p{margin:0 0 10px}
.rv-foot label{margin-bottom:9px}
.rv-foot .primary{min-height:40px}
.rv-history{border-top:1px solid #e0e9ed;padding-block:10px;font-size:13px}
.rv-history summary{font-size:13px;line-height:1.6;padding:5px 0;color:#1d6164;font-weight:550}
.rv-dialog{padding:22px 25px;width:min(560px,calc(100vw - 26px));background:#fff;max-height:90dvh;border:1px solid #cddfe3;border-radius:12px;color:#244250;overflow:auto;overflow-wrap:anywhere;box-shadow:0 20px 64px #102f4538}
.rv-dialog::backdrop{background:#132d41a3}
.rv-dialog h2{font-size:20px;margin-bottom:13px}
.rv-dialog p{line-height:1.7;margin-bottom:12px}
.rv-dialog .rv-actions{position:sticky;bottom:-22px;background:#fff;justify-content:flex-end;padding:12px 0 0;border-top:1px solid var(--edge);gap:10px}
.rv-ident{background:#eff6f8;border-radius:8px;padding:12px}
.rv-warn{background:#fff4df;color:#7e4e15;font-size:13px;padding:12px 14px;border-radius:7px;margin-bottom:12px}
.rv-warn p{margin:0 0 4px}
.rv-warn label{flex-direction:row;margin:10px 0 0;color:#684319;font-weight:600;font-size:13px;flex-wrap:nowrap;cursor:pointer}
.rv-diff{display:grid;grid-template-columns:84px minmax(0,1fr) minmax(0,1fr);gap:8px;border-top:1px solid #e3ecef;font-size:13px;padding:9px 0}
.rv-diff span{color:#526c79}
.rv-diff.header{font-size:12px;border:0}
.rv-diff strong{color:#116f61}
.rv-state,.rv-success{max-width:740px;margin:24px auto;padding:32px}
.rv-state{text-align:center}
.rv-state p,.rv-success>p{margin:13px 0;color:#44636e}
.rv-success .rv-actions{margin:14px 0 20px}
.rv-state .rv-actions{justify-content:center}
.rv-check{display:inline-grid;place-items:center;background:#e5f5ef;color:#067565;height:38px;width:38px;border-radius:50%;margin-bottom:12px}
.rv-spinner{margin:4px auto 16px;height:30px;width:30px;border:3px solid #d5e6eb;border-radius:50%;border-top-color:#17756f;animation:rvSpin 1.2s linear infinite}
@keyframes rvSpin{to{transform:rotate(1turn)}}
@media(prefers-reduced-motion:reduce){.rv-spinner{animation:none}}
@container desk (max-width:845px){
 .rv-source{box-sizing:border-box;display:block;width:100%;height:46px;max-width:310px;margin:0 0 6px;border:1px solid #dbe6e8;border-radius:4px;background:white;overflow:hidden}
 .rv-label{padding-top:4px}
 .rv-apply{align-self:center}
 .rv-work{grid-template-columns:minmax(0,1fr);gap:14px}
 .rv-work>:first-child{position:relative;top:0}
 .rv-title h1{font-size:19px}
 .rv-head{gap:8px 12px}
}
@container desk (max-width:530px){
 .rv-head .rv-title{order:3;flex-basis:100%}
 .rv-head button:last-child{margin-left:auto}
 .rv-fields{padding:0 13px}
 .rv-grid{grid-template-columns:65px minmax(0,1fr) 30px;gap:7px}
 .rv-column,.rv-row{margin-inline:-13px;padding-inline:13px}
 .rv-row{padding-left:10px}
 .rv-kind{grid-template-columns:minmax(0,1fr) minmax(0,1.34fr)}
 .rv-options{margin-left:72px}
 .rv-state,.rv-success,.rv-dialog{padding:17px}
 .rv-dialog .rv-actions{bottom:-17px}
 .rv-diff{grid-template-columns:62px minmax(0,1fr) minmax(0,1fr)}
 .rv-label{font-size:13px}
 .rv-title h1{font-size:18px}
}
</style>
