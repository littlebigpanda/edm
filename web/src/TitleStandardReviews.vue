<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount,onMounted,nextTick} from 'vue';
import {labels,timeText} from './title_fields';
import TitleLayoutMap from './TitleLayoutMap.vue';

const props=defineProps<{catalog:any;api:any;section:string;disabled:boolean}>();
const emit=defineEmits(['switch','saved','refresh']);
const endpoint='title-blocks/standard-reviews';
const modes:Record<string,string>={library:'模板库',waiting:'待我复核',mine:'我的申请',done:'办理记录',policy:'复核要求'};
const operations:Record<string,string>={create:'新增',update:'更新',restore:'恢复',enable:'启用'};
const verbs:Record<string,string>={APPROVE:'通过复核',RETURN:'退回申请',WITHDRAW:'撤回申请',POLICY:'变更复核要求'};
const list=ref<any>(),error=ref(''),pending=ref(false),saving=ref(false),scope=ref(''),reason=ref(''),intent=ref<any>();
const dialog=ref<HTMLDialogElement>(),agreed=ref(false),page=ref(1);
const reviewing=computed(()=>props.catalog.scopes.some((s:any)=>s.can_review));
const sections=computed(()=>Object.keys(modes).filter(m=>m!=='waiting'||reviewing.value));
const currentRooms=computed(()=>props.catalog.scopes.filter((s:any)=>!scope.value||String(s.id)===scope.value));
const locked=computed(()=>pending.value||saving.value||props.disabled);
const here=computed(()=>props.section==='library'?(reviewing.value?'waiting':'mine'):props.section);
const ready=computed(()=>intent.value&&!locked.value&&reason.value.trim()&&(intent.value.action!=='APPROVE'||agreed.value));
const readable=(keys:string[])=>keys.map(k=>labels[k]).join('、');
const methods:Record<string,string>={auto:'自动读取',text:'图内文字',ocr:'扫描识别'};
const variants=(r:any)=>[...(r.base?[{tag:'原版 v'+r.base_version,data:r.base}]:[]),
   {tag:'申请版 v'+(r.base_version+1),data:r.template}];
let active=true,seq=0,timer:ReturnType<typeof setInterval>|undefined,last='',uuid='';
async function load(target=1,quiet=false){
 if(!active||saving.value||intent.value||typeof document!=='undefined'&&document.hidden)return;
 const q=new URLSearchParams({mode:here.value,page:String(target)});
 if(scope.value)q.set('scope',scope.value);
 const ticket=++seq;pending.value=true;
 if(!quiet){error.value='';list.value=null}
 try{
  const value=await props.api(endpoint+'?'+q);
  if(!active||ticket!==seq)return;
  if(value.mode!==here.value||String(value.scope??'')!==scope.value)throw Error('返回的资料区或复核范围不一致');
  list.value=value;page.value=value.page;error.value=''
 }catch(e:any){
  if(active&&ticket===seq){list.value=null;error.value=e.message}
 }finally{if(active&&ticket===seq)pending.value=false}
}
function select(name:string){
 if(locked.value||intent.value||props.section===name)return;
 list.value=null;scope.value='';page.value=1;emit('switch',name)
}
watch(()=>props.section,()=>{void load()});
watch(()=>props.catalog,()=>{
 if(scope.value&&!currentRooms.value.length)scope.value='';
 if(intent.value&&!saving.value){
  const before=intent.value.room,current=props.catalog.scopes.find((r:any)=>r.id===before.id);
  if(!current||current.policy_version!==before.policy_version||current.can_review!==before.can_review||current.can_configure!==before.can_configure){
   close();error.value='资料区权限或复核要求已变化，请重新选择';list.value=null
  }
 }
});
async function ask(action:string,item:any){
 if(locked.value||intent.value)return;
 const room=props.catalog.scopes.find((s:any)=>s.id===(action==='POLICY'?item.id:item.scope));
 if(!room||action==='POLICY'&&!room.can_configure||action==='WITHDRAW'&&!item.own||
   ['APPROVE','RETURN'].includes(action)&&(!room.can_review||item.own)||action==='APPROVE'&&item.stale)return;
 seq++;error.value=reason.value='';agreed.value=false;
 intent.value={action,item,room};last=uuid='';
 await nextTick();if(active)dialog.value?.showModal()
}
function close(){
 if(saving.value)return;
 dialog.value?.close();intent.value=null;reason.value='';agreed.value=false;error.value=''
}
async function submit(){
 if(!ready.value)return;
 const {action,item,room}=intent.value;
 const body={scope:room.id,action,reason:reason.value.trim(),...(action==='POLICY'?
  {version:room.policy_version,required:!room.review_required}:{proposal:item.id,proof:item.proof})};
 const key=JSON.stringify(body);
 if(last!==key){uuid=crypto.randomUUID();last=key}
 const ticket=++seq;saving.value=true;error.value='';
 try{
  const answer=await props.api(endpoint,{...body,key:uuid});
  if(!active||ticket!==seq)return;
  if(answer.scope!==room.id||answer.action!==action||!answer.proof||
   (action==='POLICY'?answer.review_required===room.review_required:answer.proposal!==item.id)||
   action==='APPROVE'&&answer.version!==item.base_version+1)throw Error('复核回执不一致，请刷新后核实');
  saving.value=false;close();
  emit('saved',action==='APPROVE'?'已通过复核并保存 '+item.template.name+' v'+answer.version+'，已登记的旧任务不变。':
   action==='POLICY'?'复核要求已更新，已提交的申请继续按原流程办理。':verbs[action]+'已记录，当前模板版本不变。')
 }catch(e:any){
  if(!active||ticket!==seq)return;
  saving.value=false;
  if([401,403,404].includes(e.status)){close();list.value=null;emit('refresh');return}
  if(e.status===409){close();list.value=null}
  error.value=e.message
 }finally{if(active&&ticket===seq)saving.value=false}
}
onMounted(()=>{void load();timer=setInterval(()=>{if(!locked.value&&!intent.value&&list.value)void load(page.value,true)},45000)});
onBeforeUnmount(()=>{active=false;seq++;if(timer)clearInterval(timer);dialog.value?.close();intent.value=list.value=null});
</script>

<template>
 <section class="review-desk">
  <nav aria-label="模板与复核">
   <button v-for="name in sections" :key="name" :aria-pressed="section===name" :disabled="locked" @click="select(name)">
    {{modes[name]}} <b v-if="list&&['waiting','mine'].includes(name)">{{list.counts[name]}}</b>
   </button>
  </nav>
  <p v-if="!intent&&error" class="notice error" role="alert">{{error}} <button @click="load()">刷新复核清单</button></p>
  <template v-if="section!=='library'">
   <div class="line tools">
    <strong>{{modes[section]}} <span v-if="list&&section!=='policy'">· {{list.counts[section]}} 项</span></strong>
    <select v-model="scope" aria-label="复核资料区" :disabled="locked" @change="load()">
     <option value="">全部可见资料区</option><option v-for="r in catalog.scopes" :key="r.id" :value="String(r.id)">{{r.name}}</option>
    </select>
   </div>
   <p v-if="pending&&!list" role="status">正在核对复核范围…</p>
   <div v-if="section==='policy'" class="panel policy">
    <p>要求复核后，新增、更新、恢复和重新启用须由另一位文控通过。授权人员仍可紧急停用。已提交的申请不会因规则变更自动生效。</p>
    <div class="line area" v-for="r in currentRooms" :key="r.id">
     <div><strong>{{r.name}}</strong>
      <small>{{r.review_required?'须文控独立复核':'允许直接保存，也可主动提交复核'}}{{r.policy_version?' · 第 '+r.policy_version+' 次设置':''}}</small>
     </div>
     <button v-if="r.can_configure" :disabled="locked" @click="ask('POLICY',r)">{{r.review_required?'允许直接保存':'要求文控复核'}}</button>
    </div>
   </div>
   <template v-if="list">
    <h3 v-if="section==='policy'">设置记录</h3>
    <p v-if="!list.items.length" class="panel empty">当前范围没有{{section==='policy'?'设置记录':section==='waiting'?'待复核的申请':section==='mine'?'待办的本人申请':'已办理的申请'}}。</p>
    <article class="panel proposal" v-for="r in list.items" :key="r.id">
     <template v-if="section==='policy'">
      <strong>{{r.scope_name}} · 第 {{r.version}} 次设置 · {{r.required?'要求复核':'允许直接保存'}}</strong>
      <p>{{r.actor}} · {{timeText(r.at)}} · {{r.reason}}</p>
     </template>
     <template v-else>
      <div class="line">
       <h3>{{r.template.name}} <span>{{operations[r.operation]}} · {{r.scope_name}}</span></h3>
       <span class="badge" :class="r.decision?.action==='APPROVE'?'released':'review'">{{r.decision?verbs[r.decision.action]:r.stale?'依据已变化':'待文控复核'}}</span>
      </div>
      <p>{{r.actor}} · {{timeText(r.at)}} · {{r.reason}}</p>
      <div class="variants">
       <div class="variant" v-for="x in variants(r)" :key="x.tag">
        <div class="map"><TitleLayoutMap :config="x.data.config"/></div>
        <div><strong>{{x.tag}} · {{x.data.name}}</strong>
         <small v-if="x.data.block||x.data.tags?.length">块名 {{x.data.block||'不限'}} · 标记 {{x.data.tags.join('、')||'不限'}}</small>
         <small>{{x.data.vendor||'通用'}} · {{x.data.paper||'不限图幅'}} · {{x.data.config.aspect>=1?'横向':'纵向'}} · {{x.data.config.rotation}}° · {{methods[x.data.config.method]}}</small>
         <small>必填 · {{readable(x.data.required)}}</small>
         <small v-if="x.data.description">{{x.data.description}}</small>
         <small v-if="!x.data.active">停用状态</small>
        </div>
       </div>
      </div>
      <p v-if="r.stale" class="attention">原版已变化，请退回或撤回后重新提交。</p>
      <p v-if="r.decision" class="decision">{{r.decision.actor}} · {{timeText(r.decision.at)}} · {{r.decision.reason}}</p>
      <div v-else class="actions">
       <button v-if="r.own" :disabled="locked" @click="ask('WITHDRAW',r)">撤回申请</button>
       <template v-else>
        <button :disabled="locked" @click="ask('RETURN',r)">退回申请</button>
        <button class="primary" :disabled="locked||r.stale" @click="ask('APPROVE',r)">复核并通过</button>
       </template>
      </div>
     </template>
    </article>
    <div v-if="list.pages>1" class="actions"><button :disabled="locked||page===1" @click="load(page-1)">上一页</button>{{page}} / {{list.pages}}<button :disabled="locked||page===list.pages" @click="load(page+1)">下一页</button></div>
   </template>
  </template>
  <dialog v-if="intent" ref="dialog" aria-labelledby="review-title" @cancel.prevent="close">
   <form @submit.prevent="submit">
    <h2 id="review-title">{{verbs[intent.action]}}</h2>
    <strong>{{intent.room.name}}</strong>
    <p v-if="intent.action==='POLICY'">{{intent.room.review_required?'允许有权限的人员直接保存企业模板。':'新增、修改、恢复和重新启用模板均须由另一位文控复核。'}}已提交的申请保持原状。</p>
    <template v-else>
     <p>{{intent.item.template.name}} · v{{intent.item.base_version+1}} · {{intent.item.actor}} 提交</p>
     <p v-if="intent.action==='APPROVE'">通过后写入申请时的固定版式。{{intent.item.template.active?'新任务可使用该版本。':'模板仍保持停用。'}}</p>
     <p v-else>本次申请将结束，当前版式不变。需要修改时请另行提交。</p>
    </template>
    <label>办理依据<textarea v-model="reason" rows="3" required maxlength="500" :disabled="saving" placeholder="说明核对结果、退回原因或变更依据"></textarea></label>
    <label class="ack" v-if="intent.action==='APPROVE'"><input type="checkbox" v-model="agreed" :disabled="saving">我已核实版式、适用范围和必填字段。</label>
    <p class="error" role="alert" v-if="error">{{error}}</p>
    <div class="actions"><button type="button" :disabled="saving" @click="close">取消</button>
     <button class="primary" :disabled="!ready">{{saving?'办理中…':'确认'+verbs[intent.action]}}</button></div>
   </form>
  </dialog>
 </section>
</template>
<style scoped>
.review-desk{color:#1c3e4b;font-size:14px;overflow-wrap:anywhere;min-width:0}
.review-desk nav,.line,.actions,.ack{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.review-desk nav{border-bottom:1px solid #dbe6e8;padding-bottom:10px;margin-bottom:13px}
.review-desk button,.tools select{min-height:36px;font-size:13px;margin:0;padding:7px 12px}
.review-desk nav button{border-color:transparent;color:#385966;background:transparent}
.review-desk nav button[aria-pressed=true]{color:#07584f;background:#dff1ee;border-color:#b3dcd4;font-weight:600}
.review-desk nav b{margin-left:5px;font-variant-numeric:tabular-nums}
.line{justify-content:space-between}
.line h3{margin:0;font-size:16px}.line h3 span,.line strong span{font-size:13px;color:#53707a;font-weight:400}
.actions{justify-content:flex-end;margin-top:12px}
.review-desk .panel{margin:0 0 12px;padding:16px 20px}
.review-desk p,.review-desk small{display:block;line-height:1.7;color:#46636f;margin:4px 0 7px}
.review-desk small{margin:3px 0;font-size:12px}
.area{margin-top:10px;border-top:1px solid var(--edge);padding-top:11px}
.tools{margin:12px 0}.tools select{max-width:100%;width:auto}
.variants{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,350px),1fr));gap:10px}
.variant{display:flex;align-items:center;background:#f3f7f8;padding:13px;gap:14px;border-radius:7px;min-width:0}
.variant:last-child{background:#eaf4f2}
.map{flex:0 0 27%;height:83px;max-width:160px}
.variant>div{min-width:0}
.review-desk .attention{color:#93420c}.review-desk .decision{margin-top:10px;color:#185849}
.review-desk dialog{width:min(95vw,490px);border:0;border-radius:11px;color:#173949;padding:23px}
dialog::backdrop{background:#0f2b3a73}
dialog h2{margin:0 0 15px;font-size:18px}dialog label{display:grid;gap:6px;margin-top:14px;font-size:14px}
dialog textarea{margin:0;width:100%;font-size:14px}
dialog .ack{flex-direction:row;flex-wrap:nowrap;margin-bottom:16px}
dialog .ack input{width:17px;height:17px;flex:none;margin:0}
.review-desk .error{color:#a42a1d}
@media(max-width:600px){.review-desk .panel{padding:13px}.review-desk nav{gap:5px}.review-desk nav button{padding:5px 9px}.variant{padding:10px;flex-wrap:wrap}.map{flex-basis:100%;height:80px}}
</style>
