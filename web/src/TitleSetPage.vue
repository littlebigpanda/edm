<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
import TitleSheet from './TitleSheet.vue';
import TitlePanelPicker from './TitlePanelPicker.vue';
import {labels,tips,sourceNames} from './title_fields';

const props=defineProps<{api:any;batch:any;row:any;focus:string;issues:any[]}>();
const emit=defineEmits(['close','saved']);
const endpoint='title-blocks/sets/'+props.batch.id;
const job=ref<any>(),catalog=ref<any>(),values=ref<Record<string,string>>({}),selected=ref(props.focus||'code');
const ready=ref(false),busy=ref(false),different=ref(false),hidden=ref(false),error=ref(''),reason=ref('');
const reread=ref<any>(),retryTemplate=ref('auto'),question=ref(false),running=ref(false);
const frozen=props.batch.status==='SEALED',panelIndex=ref(0);
const unresolved=computed(()=>!!job.value?.result?.panels?.length||job.value?.result?.notes?.includes('panel_limit'));
const locked=computed(()=>busy.value||running.value);
const pending=computed(()=>job.value&&['PENDING','RUNNING'].includes(job.value.status));
const modified=computed(()=>!!job.value&&JSON.stringify(values.value)!==JSON.stringify(job.value.values));
const required=computed(()=>new Set([...props.batch.rules.required,...(job.value?.result?.standard?.required||[])]));
const keys=computed(()=>Object.keys(labels).sort((a,b)=>Number(required.value.has(b))-Number(required.value.has(a))));
const options=computed(()=>(catalog.value?.items||[]).filter((s:any)=>s.scope===props.batch.scope&&s.can_use));
const dirty=computed(()=>!!(different.value||modified.value||reason.value.trim()));
let seq=0,alive=true,requestId='',signature='',timer:ReturnType<typeof setInterval>|undefined;
function discard(){job.value=catalog.value=reread.value=undefined;ready.value=false;different.value=false;values.value={};reason.value=''}
async function load(quiet=false){
 if(!alive||locked.value||hidden.value)return;
 const n=++seq;busy.value=true;error.value='';
 try{
  const [data,templates]=await Promise.all([props.api(endpoint+'/pages/'+props.row.id),frozen?null:props.api('title-blocks/standards')]);
  if(!alive||n!==seq)return;
  if(data.id!==props.row.id||data.generation!==props.row.generation||data.batch_version!==props.batch.version)
   throw Error('图面或批次已有变化，请返回整套记录重新选择。');
  if(!quiet||job.value?.status!==data.status){discard();values.value={...data.values}}
  job.value=data;catalog.value=templates
 }catch(e:any){if(alive&&n===seq){discard();error.value=e.message}}
 finally{if(alive&&n===seq)busy.value=false}
}
function leave(){if(locked.value)return;if(dirty.value&&!frozen)question.value=true;else emit('close')}
function read(config:any,_page?:number,template?:any){
 if(locked.value||frozen)return;
 reread.value=template?{template}:{config};
 question.value=false
}
function retry(){
 const standard=options.value.find((x:any)=>x.id===retryTemplate.value);
 if(!standard&&retryTemplate.value!=='auto'){error.value='模板已变化，请重新选择重读方式。';return}
 reread.value={template:standard?{kind:'standard',id:standard.id,version:standard.version}:{kind:'auto'}}
}
async function saveLayout(data:any,after:(id:string)=>void){
 if(locked.value||!catalog.value)return;
 const n=++seq;running.value=true;error.value='';
 try{
  const result=await props.api('title-blocks/layouts',data);
  if(alive&&seq===n){catalog.value.personal=result.layouts;after(result.saved)}
 }catch(e:any){if(alive&&seq===n){error.value=e.message;if([401,403,404].includes(e.status))discard()}}
 finally{if(alive&&seq===n)running.value=false}
}
async function save(){
 if(locked.value||frozen||!job.value||(!reread.value&&(unresolved.value||!ready.value||different.value||!reason.value.trim())))return;
 const data:any={version:props.batch.version,page:props.row.id,generation:props.row.generation,
   reason:reason.value.trim()||'重新读取本页标题栏',...(reread.value?{operation:'RETRY',...reread.value}:{operation:'EDIT',values:{...values.value}})};
 const current=JSON.stringify(data);
 if(current!==signature){requestId=crypto.randomUUID();signature=current}
 const n=++seq;running.value=true;error.value='';
 try{
  const reply=await props.api(endpoint+'/change',{...data,key:requestId});
  if(!alive||seq!==n)return;
  if(reply.id!==props.batch.id)throw Error('批次回执不匹配，请刷新');
  emit('saved',reread.value?'已重新排队，原核对历史保留。':'本页核对已记录，整套检查已更新。')
 }catch(e:any){
  if(alive&&seq===n){error.value=e.message;if([401,403,404,409].includes(e.status))discard()}
 }finally{if(alive&&seq===n)running.value=false}
}
function fail(){discard();error.value='核对图暂不可用，请刷新整套记录并核对权限。'}
function visibility(){
 hidden.value=document.hidden;
 if(!hidden.value&&!running.value){ready.value=false;void load(true)}
 else if(hidden.value&&!running.value){seq++;busy.value=false}
}
function warn(e:BeforeUnloadEvent){if(dirty.value){e.preventDefault();e.returnValue=true}}
onMounted(()=>{
 void load();timer=setInterval(()=>{if(!hidden.value&&!running.value)void load(true)},30000);
 document.addEventListener('visibilitychange',visibility);window.addEventListener('beforeunload',warn)
});
onBeforeUnmount(()=>{alive=false;seq++;discard();if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',visibility);window.removeEventListener('beforeunload',warn)});
</script>
<template>
 <section class="set-page">
  <header class="page-title">
   <div><h1>逐页核对</h1><p v-if="job&&!hidden">{{batch.name}} · {{job.filename}} · 原文件第 {{job.page}} 页</p></div>
   <button :disabled="locked" @click="leave">返回整套检查</button>
  </header>
  <div v-if="question" class="ask"><strong>还有未提交的修改，确定离开本页？</strong>
   <button @click="question=false">继续核对</button><button @click="emit('close')">放弃本次修改</button>
  </div>
  <p v-if="error" class="notice error" role="alert">{{error}}</p>
  <p v-if="busy&&!job" role="status">正在载入原件对应的图面…</p>
  <template v-if="job&&!hidden">
   <p v-if="pending" class="notice">正在处理本页，请稍后查看。</p>
   <div v-else-if="job.status==='FAILED'" class="panel failed">
    <h2>本页识别失败</h2><p>{{job.failure}}</p>
    <label>重读方式<select v-model="retryTemplate"><option value="auto">自动定位</option>
     <option v-for="t in options" :key="t.id" :value="t.id">{{t.name}} · v{{t.version}}</option>
    </select></label>
    <button :disabled="locked" @click="retry">重新识别本页</button>
   </div>
   <div class="work" v-else>
    <div class="paper">
     <TitleSheet @overview="panelIndex=0" :job="job" :panel-index="panelIndex" :key="job.generation" :api="api" :busy="locked" :focus-key="selected" :read-only="frozen"
      :layouts="catalog?.personal||[]" @loaded="ready=true" @image-error="fail" @focus="selected=$event" @read="read" @layout="saveLayout" @dirty="different=$event"/>
     <div class="panel history" v-if="job.history.length">
      <h3>本页核对记录</h3>
      <div v-for="entry in job.history" :key="entry.number">
       <strong>#{{entry.number}} · {{entry.current?'本次读图':'此前读图'}} · {{new Date(entry.at).toLocaleString('zh-CN')}}</strong>
       <p>{{entry.reason}}</p>
       <small v-for="v in entry.changes" :key="v.key">{{labels[v.key]}}　{{v.before||'空'}} → {{v.after||'空'}}</small>
      </div>
     </div>
    </div>
    <TitlePanelPicker v-if="job.result.panels?.length" :active="panelIndex" :job="job" :locked="locked||!!reread||frozen" :ready="ready" :changed="different"
     @inspect="panelIndex=$event" @pick="read({},row.page,{kind:'panel',index:$event})"/>
    <section v-else class="panel values">
     <header><h2>{{frozen?'已确认的字段':'核对读数'}}</h2><span>{{row.confirmed?'已人工核实':'原始读数'}} · * 必填</span></header>
     <div class="problems" v-if="issues.length">
      <button v-for="issue in issues" :key="issue.id" @click="selected=issue.field||'code'">{{issue.message}}</button>
     </div>
     <small v-for="n in job.result.notes" :key="n">{{tips[n]}}</small>
     <div class="page-fields">
      <div class="page-field" v-for="k in keys" :key="k" :class="{active:selected===k}">
       <div class="field-top">
        <button @click="selected=k">{{labels[k]}}{{required.has(k)?' *':''}}</button>
        <span>{{job.original[k]?sourceNames[job.result.fields[k]?.source]:'未读到'}}</span>
       </div>
       <input v-model="values[k]" :aria-label="'核对'+labels[k]" :disabled="frozen||locked||!!reread"
          :placeholder="k==='sheet'?'如 2/4':required.has(k)?'请核对补录':'选填'" @focus="selected=k">
       <small v-if="(values[k]||'')!==(job.original[k]||'')">原读数 {{job.original[k]||'空'}}</small>
       <div v-if="!frozen&&job.result.fields[k]?.alternatives?.length" class="choices">
        <button v-for="choice in [job.result.fields[k],...job.result.fields[k].alternatives]" :key="choice.value" @click="values[k]=choice.value;selected=k">{{choice.value}}</button>
       </div>
      </div>
     </div>
     <template v-if="!frozen&&!reread">
      <label>核对依据<input v-model="reason" maxlength="500" :disabled="locked" placeholder="例如 已与原图第 2 页对照"></label>
      <small v-if="different">选区或模板已调整，请先重读本页，或撤销设置。</small>
      <button class="primary" :disabled="locked||!ready||different||unresolved||!reason.trim()" @click="save">保存本页并重新检查</button>
     </template>
    </section>
   </div>
   <div v-if="reread" class="ask sticky">
    <div><strong>确认重新读取原图第 {{job.page}} 页{{reread.template?.kind==='panel'?'的第 '+reread.template.index+' 栏':''}}？</strong><small>仅重读本页。已保存的修正保留在历史中，未提交的输入会丢失。</small></div>
    <button :disabled="locked" @click="reread=null">取消</button>
    <button class="primary" :disabled="locked" @click="save">确认重读</button>
   </div>
  </template>
 </section>
</template>
<style scoped>
.set-page{overflow-wrap:anywhere}.set-page .page-title h1{font-size:22px}
.work{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(390px,1fr);gap:14px;align-items:start}
.paper{position:sticky;top:67px;min-width:0}
.values,.failed,.history{padding:16px;margin:0;min-width:0}
.history{margin-top:12px;max-height:240px;overflow:auto;font-size:13px;line-height:1.6}
.history>div{padding:8px 0;border-top:1px solid #dae4e7}
.values header,.field-top,.ask,.choices{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px}
.set-page :is(h2,h3){font-size:16px;margin:0 0 8px}
.set-page small,.set-page span{display:block;color:#506d76;font-size:12px;line-height:1.6}
.problems{background:#fff5e9;padding:8px 12px;border-radius:7px;margin:7px 0}
.problems button,.field-top button{border:none;padding:3px 0;background:none;font-size:13px;color:#8b4016;text-align:left;display:block;line-height:1.6}
.page-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 6px;margin:11px 0}
.page-field{padding:4px 6px;border-radius:6px}.page-field.active{background:#e6f5f2}
.field-top button{font-weight:600;color:#13505c}
.page-field input,.set-page label input,.failed select{display:block;min-width:0;width:100%;min-height:37px;margin:0;padding:6px 8px;font-size:14px}
.page-field small{margin:3px 0}
.choices{justify-content:start}.choices button{padding:4px;font-size:12px;white-space:normal}
.values>label{margin:10px 0;font-size:13px}
.values>.primary{min-height:40px;width:100%}
.ask{padding:13px 16px;border:1px solid #f0c69a;background:#fff8ed;margin:10px 0;border-radius:8px}
.ask.sticky{position:sticky;bottom:8px;z-index:2}
.ask>div{flex:1 1 240px}
@media(max-width:1050px){.work{grid-template-columns:minmax(0,1fr)}.paper{position:static}}
@media(max-width:570px){.values{padding:11px}.page-fields{gap:3px}.page-field{padding:3px}.page-field input{font-size:14px}}
</style>
