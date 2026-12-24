<script setup lang="ts">
import {ref, computed, onMounted, onBeforeUnmount, nextTick} from 'vue';
import EdmIcon from './EdmIcon.vue';

interface Person {id:number;username:string;received:boolean;blocked:string;copies:number}
interface Drawing {id:string;code:string;namespace:string;title:string;version:string;pdf_names:string[]}
interface Row {
 source_id:string;title:string;source:Drawing|null;target:Drawing|null;recipients:Person[];
 basis_label:string;status:string;blocked:string;expires:string|null;paper_out:number;paper_registered:number;
 recipient_ids?:number[]
}
interface Summary {items:Row[];reason:string;receive_due_on:string|null;return_due_on:string|null;token:string}
const props=defineProps<{api:any;ids:string[]}>();
const emit=defineEmits<{close:[],open:[id:string]}>();
const stage=ref<'select'|'check'|'done'|'error'>('select');
const error=ref(''), busy=ref(false), plan=ref<Summary|null>(null), saved=ref<any>(null);
const rows=ref<Row[]>([]), stamp=ref(''), reason=ref(''), receiveDue=ref(''), returnDue=ref('');
const choices=ref<Record<string,number[]>>({});
const header=ref<HTMLElement>();
let live=true, generation=0;
let checking=false, timer:ReturnType<typeof setInterval>|undefined;
async function refresh(){
 if(!live||checking||busy.value||!stamp.value||!['select','check'].includes(stage.value)||document.visibilityState==='hidden')return;
 checking=true;
 const ticket=generation;
 const request=new AbortController(), timeout=setTimeout(()=>request.abort(),10000);
 try{
  const data=await props.api('engineering/distributions/exchange/assess',{source_ids:[...props.ids]},undefined,request.signal);
  if(!live||ticket!==generation)return;
  if(!matches(data.items)||stamp.value!==data.state_sha256)throw Error('版本、接收范围或交接记录有变化')
 }catch{
  if(live&&ticket===generation&&!busy.value){
   plan.value=null;choices.value={};rows.value=[];stamp.value='';stage.value='error';
   error.value='无法确认原来的分发范围或权限，请重新核对原单'
  }
 }finally{clearTimeout(timeout);checking=false}
}
const identity=()=>JSON.stringify([...props.ids].sort());
const selected= (r:Row) => r.recipient_ids || choices.value[r.source_id] || [];
const selectable= (r:Row) => r.recipients.filter(person=>!person.blocked);
const recap=computed(()=>plan.value?.items || rows.value);
const amount=computed(()=>recap.value.reduce((total,r)=>total+selected(r).length,0));
const recipients=computed(()=>recap.value.reduce((total,r)=>total+r.recipients.length,0));
const papers=computed(()=>recap.value.reduce((total,r)=>total+r.paper_out,0));
const date=(iso:string)=>new Date(iso).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
function matches(items:Row[]){
 return Array.isArray(items)&&identity()===JSON.stringify(items.map(item=>item.source_id).sort())
}
function focusStep(){void nextTick(()=>{if(live)header.value?.focus()})}
async function request(operation:string,payload:any,success:(data:any)=>void){
 if(!live||busy.value)return;
 busy.value=true;error.value='';
 const ticket=++generation, ids=identity();
 const current=()=>live&&ticket===generation&&ids===identity();
 try{
  const data=await props.api('engineering/distributions/exchange/'+operation,payload);
  if(!current())return;
  if(!matches(data.items))throw Object.assign(Error('返回单据与本次选择不一致，请重新查询'),{status:409});
  success(data);focusStep()
 }catch(e:any){
  if(!current())return;
  error.value=e.message;
  if(operation==='commit'&&(!e.status||e.status>=500)){
   error.value='未收到明确回执，请用本次预览重试，或返回分发台账核实结果。'
  }else if(operation==='assess'||e.status!==400){
   stage.value='error';rows.value=[];plan.value=null;choices.value={};stamp.value='';
  }
  focusStep()
 }finally{if(live&&ticket===generation)busy.value=false}
}
async function start(){
 if(!props.ids.length||busy.value)return;
 plan.value=null;rows.value=[];stamp.value='';choices.value={};stage.value='select';
 await request('assess',{source_ids:[...props.ids]},data=>{
  rows.value=data.items;stamp.value=data.state_sha256;
  choices.value=Object.fromEntries(rows.value.map(row=>[row.source_id,[]]));
 })
}
function selectAll(row:Row){
 if(stage.value!=='select'||busy.value)return;
 const ids=selectable(row).map(person=>person.id);
 choices.value[row.source_id]=selected(row).length===ids.length?[]:ids;
}
function edit(){
 if(busy.value)return;
 plan.value=null;stage.value='select';error.value='';focusStep()
}
function inputs(){
 return {items:rows.value.map(row=>({source_id:row.source_id,recipient_ids:[...selected(row)].sort((a,b)=>a-b)})),
   reason:reason.value.trim(),state_sha256:stamp.value,return_due_on:returnDue.value||null,receive_due_on:amount.value?receiveDue.value||null:null};
}
async function preview(){
 if(busy.value||stage.value!=='select'||!stamp.value||!reason.value.trim())return;
 const payload=inputs();
 await request('preview',payload,data=>{
  if(JSON.stringify(payload)!==JSON.stringify(inputs())||!data.token||
     data.items.some((r:Row)=>JSON.stringify(r.recipient_ids)!==JSON.stringify(payload.items.find(i=>i.source_id===r.source_id)?.recipient_ids))){
    throw Object.assign(Error('换发选择已变更，请重新核对'),{status:409});
  }
  plan.value=data;stage.value='check'
 })
}
async function confirm(){
 if(stage.value!=='check'||busy.value||!plan.value?.token)return;
 await request('commit',{token:plan.value.token},data=>{
  saved.value={...data,items:data.items.map((entry:any)=>{ 
   const row=plan.value!.items.find(item=>item.source_id===entry.source_id)!;
   return {...entry,title:row.title,source:row.source?.version||row.basis_label,
     target:entry.replacement_id?row.target?.version:null,people:row.recipients.filter(p=>selected(row).includes(p.id)).map(p=>p.username)}
  })};stage.value='done';plan.value=null;rows.value=[];choices.value={}
 })
}
onMounted(()=>{
 timer=setInterval(refresh,30000);document.addEventListener('visibilitychange',refresh);
 return start();
});
onBeforeUnmount(()=>{
 live=false;generation++;clearInterval(timer);document.removeEventListener('visibilitychange',refresh);
 rows.value=[];choices.value={};plan.value=null;saved.value=null
});
</script>
<template>
 <section class="exchange" :aria-busy="busy">
  <div class="page-title">
   <div><h1 ref="header" tabindex="-1">旧图回收与换发</h1>
    <p v-if="stage!=='done'">回收整份原单。需要换发时，勾选可接收当前正式版的原收件人。</p>
   </div>
   <button :disabled="busy" @click="emit('close')"><EdmIcon name="left"/>返回分发台账</button>
  </div>
  <ol class="steps" aria-label="办理步骤">
   <li v-for="([key,label],index) in [['select','选择接收人'],['check','确认办理范围'],['done','办理回执']]" :key="key"
       :aria-current="stage===key?'step':undefined"><span>{{index+1}}</span>{{label}}</li>
  </ol>
  <div v-if="error" class="error notice" role="alert">{{error}}</div>
  <p v-if="busy" role="status">{{stage==='check'?'正在确认整批办理结果…':'正在核对分发依据和接收权限…'}}</p>
  <button v-if="stage==='error'" @click="start">重新核对原单</button>
  <article v-if="saved" class="panel receipt" role="status">
   <h2>已发起 {{saved.recalled}} 单回收，换发 {{saved.issued}} 单</h2>
   <p>共换发 {{saved.deliveries}} 人次。原单回收、新单签收与纸本交接分别办理。</p>
   <div class="pair" v-for="entry in saved.items" :key="entry.source_id">
    <div class="receipt-title"><strong>{{entry.title}}</strong>
     <span>{{entry.source}}{{entry.target?' → '+entry.target+' · '+entry.people.join('、'):''}}</span></div>
    <button @click="emit('open',entry.source_id)">原单 · {{entry.source_id.slice(0,8)}}</button>
    <button v-if="entry.replacement_id" @click="emit('open',entry.replacement_id)">打开换发新单 · {{entry.replacement_id.slice(0,8)}}</button>
    <span v-else>仅回收</span>
   </div>
  </article>
  <form v-else-if="recap.length" @submit.prevent="preview">
   <fieldset :disabled="busy">
    <div class="exchange-total">
     <span>回收 <strong>{{recap.length}}</strong> 单 · {{recipients}} 人次</span>
     <span>换发 <strong>{{amount}}</strong> 人次</span>
     <span :class="{warning:papers}">未收回纸本 <strong>{{papers}}</strong> 份</span>
    </div>
    <article v-for="row in recap" :key="row.source_id" class="panel exchange-item">
     <header><strong>{{row.title}}</strong><span class="badge" :class="selected(row).length?'released':'review'">{{selected(row).length?'回收并换发 '+selected(row).length+' 人':'仅回收'}}</span></header>
     <small>原单 {{row.source_id}} · {{row.expires?'到期 '+date(row.expires):'未设文件到期时间'}}</small>
     <div class="versions">
      <div><small>原分发 · {{row.basis_label}}{{row.status==='EXPIRED'?' · 已到期':''}}</small>
       <template v-if="row.source"><b>{{row.source.namespace}} / {{row.source.code}}　{{row.source.version}}</b>
        <span>{{row.source.title}}</span></template>
       <span v-else>原图明细当前不可见</span>
      </div>
      <EdmIcon name="right"/>
      <div><small>可换发的正式版</small>
       <template v-if="row.target"><b>{{row.target.namespace}} / {{row.target.code}}　{{row.target.version}}</b>
        <span>{{row.target.title}}</span><small v-for="name in row.target.pdf_names" :key="name">{{name}}</small>
       </template><span v-else>{{row.blocked}}</span>
      </div>
     </div>
     <p v-if="row.paper_out||row.paper_registered" class="warning">已发放未收回 {{row.paper_out}} 份，登记未发放 {{row.paper_registered}} 份。请在原单纸本台账逐份收回或取消编号。</p>
     <div class="people-heading"><strong>{{plan?'逐人核对':row.blocked?'原接收人':'换发给'}}</strong>
      <button v-if="!plan&&selectable(row).length" type="button" @click="selectAll(row)">{{selected(row).length===selectable(row).length?'取消全选':'全选可换发人员'}}</button>
     </div>
     <div class="people">
      <label v-for="p in row.recipients" :key="p.id" :class="{selected:selected(row).includes(p.id)}">
       <input v-if="!plan&&!row.blocked" type="checkbox" v-model="choices[row.source_id]" :value="p.id" :disabled="!!p.blocked" :aria-label="'换发给 '+p.username">
       <span><b>{{p.username}}</b> · 原单{{p.received?'已签收':'未签收'}}
        <small v-if="p.copies">已生成受控 PDF {{p.copies}} 份</small>
        <small v-if="plan||p.blocked">{{selected(row).includes(p.id)?'回收旧单并换发':'仅回收'}}{{p.blocked&&!row.blocked?' · '+p.blocked:''}}</small>
       </span>
      </label>
     </div>
    </article>
    <section class="panel exchange-footer">
     <template v-if="!plan">
      <div class="dates">
       <label>旧单回收确认期限（选填）<input type="date" v-model="returnDue"></label>
       <label v-if="amount">新单签收期限（选填）<input type="date" v-model="receiveDue"></label>
      </div>
      <label>办理依据<textarea required maxlength="500" v-model="reason" rows="2" placeholder="请填写停用原因和回收要求，接收人可见"></textarea></label>
      <p>新单沿用原单的文件到期时间。未勾选的人员仅收到回收要求。</p>
      <button class="primary" :disabled="!reason.trim()||busy">预览办理范围</button>
     </template>
     <template v-else>
      <h3>确认办理</h3>
      <p class="reason">{{plan.reason}}</p>
      <p>回收期限 {{plan.return_due_on||'未设置'}}<span v-if="amount"> · 新单签收期限 {{plan.receive_due_on||'未设置'}}</span></p>
      <p>确认后原单停止发放。{{amount?'换发新单沿用原到期时间，需要重新签收。':'本次不发出新单。'}}请另行收回离线文件和纸本。</p>
      <div class="pair">
       <button type="button" @click="edit">返回修改</button>
       <button type="button" class="primary" @click="confirm">{{amount?'确认回收并换发':'确认仅回收'}} · {{recap.length}} 单</button>
      </div>
     </template>
    </section>
   </fieldset>
  </form>
 </section>
</template>
<style scoped>
.exchange{max-width:1000px;margin:auto;font-size:14px;line-height:1.6;overflow-wrap:anywhere;--soft:#f0f6f8}
.exchange .page-title button,.pair,.people-heading,.exchange-item header,.steps,.steps li,.exchange-total,.versions,.people label{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.exchange .page-title button svg{width:16px;height:16px}
.steps{padding:0;margin:0 0 16px;gap:20px;list-style:none;color:#546e7a;font-size:13px}
.steps li{gap:6px}.steps li[aria-current]{color:#075e59;font-weight:600}
.steps span{width:23px;height:23px;background:#e0e8ed;border-radius:50%;display:grid;place-items:center;font-size:12px}
.steps [aria-current] span{background:var(--teal);color:white}
.exchange fieldset{border:0;padding:0;margin:0;min-width:0}
.exchange .panel{padding:18px 20px;margin:0 0 14px}
.exchange-total{gap:12px 26px;margin:0 0 14px;color:#345561}
.exchange-total strong{font-size:18px;font-variant-numeric:tabular-nums}
.people-heading,.exchange-item header{justify-content:space-between}
.exchange-item header strong{font-size:17px}.exchange small{display:block;color:#536f7d;font-size:12px;margin-top:4px}
.versions{display:grid;grid-template-columns:1fr 24px 1fr;align-items:stretch;margin:14px 0;gap:12px}
.versions>div{border:1px solid #e0e7eb;background:#f8fafb;padding:11px 14px;border-radius:7px;min-width:0}
.versions>div:last-child{background:var(--soft)}
.versions svg{width:20px;color:#5d7985;align-self:center}
.versions small{margin-top:0}.versions b{font-size:15px;padding-block:3px;display:block}
.warning{color:#8a380e}.exchange-item .warning{padding:9px 12px;border-radius:6px;background:#fff4ea}
.people-heading{margin-bottom:9px}.people-heading button{padding:5px 10px;font-size:13px}
.people{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(225px,100%),1fr));gap:8px}
.people label{flex-direction:row;min-height:42px;flex-wrap:nowrap;border:1px solid #d9e3e7;padding:8px 10px;border-radius:6px;font-size:13px;font-weight:400;margin:0}
.people .selected{background:#f0faf7;border-color:#85c5b9}.people input{width:17px;height:17px;flex:none;margin:0}
.dates{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.exchange-footer label{display:grid;gap:6px;margin:0}
.exchange-footer input,.exchange-footer textarea{margin:0;width:100%}
.exchange-footer p,.receipt p{margin:8px 0 15px;color:#506c77}.exchange-footer .reason{white-space:pre-wrap;color:#143843}
.receipt-title{display:grid;gap:3px;flex:1 1 250px}.receipt-title span{color:#506c77;font-size:13px}
.receipt h2{font-size:19px;color:#09624c}.receipt .pair{padding:10px 0;border-top:1px solid var(--edge)}
@media(max-width:640px){.versions{grid-template-columns:1fr;gap:6px}.versions svg{display:none}.exchange .panel{padding:13px}.steps{gap:8px;font-size:12px}.steps span{width:19px;height:19px}.steps li{gap:3px}.exchange-total{gap:5px 14px}.dates label{width:100%;min-width:0}}
</style>
