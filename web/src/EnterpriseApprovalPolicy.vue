<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any,user:any,approvalId?:number}>();
const emit=defineEmits(['changed','open']);
const opened=ref(false),busy=ref(false),error=ref(''),notice=ref(''),data=ref<any>(null);
const signers=ref<number[]>([]),delegate=ref<number|null>(null),start=ref(''),end=ref(''),comment=ref('');
let epoch=0,alive=true;
function reset(){epoch++;data.value=null;error.value='';notice.value='';busy.value=false;comment.value='';signers.value=[];delegate.value=null;start.value='';end.value=''}
watch(()=>[props.user.id,props.user.role,props.approvalId],()=>{reset();opened.value=false},{flush:'sync'});
onBeforeUnmount(()=>{alive=false;reset()});
function endpoint(){return 'enterprise-approvals/'+(props.approvalId||'inbox')}
async function load(before?:number){
 if(busy.value)return;reset();const t=epoch;busy.value=true;
 try{const value=await props.api(endpoint()+(typeof before==='number'&&!props.approvalId?'?before='+before:''));if(alive&&epoch===t)data.value=value}
 catch(e:any){if(alive&&epoch===t)error.value=e.message}
 finally{if(alive&&epoch===t)busy.value=false}
}
function toggle(){opened.value=!opened.value;if(opened.value)void load();else reset()}
async function send(op:string,result=''){
 if(!data.value||busy.value)return;const d=data.value,t=epoch;error.value='';notice.value='';busy.value=true;
 try{
  const payload:any={operation:op,snapshot_hash:d.snapshot_hash,version:d.version,stage:d.stage,comment:comment.value.trim()};
  if(!payload.comment)throw Error('请填写办理依据');
  if(op==='assign')payload.signers=[...signers.value];
  if(op==='sign'||op==='decide')payload.result=result;
  if(op==='decide')payload.mandate_id=d.mandate_id;
  if(op==='grant'){payload.delegate_id=delegate.value;if(!start.value||!end.value)throw Error('请填写委托起止时间');payload.start=new Date(start.value).toISOString();payload.end=new Date(end.value).toISOString()}
  await props.api(endpoint(),payload);if(!alive||t!==epoch)return;
  busy.value=false;await load();if(alive&&opened.value){notice.value='已提交办理操作';emit('changed')}
 }catch(e:any){if(alive&&t===epoch){error.value=e.message;if([401,403,404,409].includes(e.status))data.value=null}}
 finally{if(alive&&t===epoch)busy.value=false}
}
</script>
<template><section class="policy-panel">
 <button type="button" @click="toggle">{{opened?'收起':approvalId?'会签与限时代办':'待我会签或代办'}}</button>
 <template v-if="opened"><button type="button" :disabled="busy" @click="load()">刷新办理状态</button><p v-if="error" role="alert" class="error">{{error}}</p><p v-if="notice">{{notice}}</p>
  <template v-if="data&&approvalId">
   <p>本次固定快照 {{data.snapshot_hash.slice(0,16)}} · {{data.stage}}。会签须全员同意；委托期间原办理人仍可处理，节点只记录一次决定。转办后原委托失效。</p>
   <p v-if="!data.enabled">已停止新设会签和委托；已登记的事项继续按其依据办理。</p>
   <fieldset :disabled="busy">
    <label v-if="data.can_assign">具名会签人（可多选）<select multiple v-model="signers"><option v-for="u in data.candidates.filter((x:any)=>x.sign)" :value="u.id" :key="u.id">{{u.name}}</option></select></label>
    <template v-if="data.can_grant"><label>代办人<select v-model="delegate"><option :value="null">请选择</option><option v-for="u in data.candidates.filter((x:any)=>x.delegate)" :value="u.id" :key="u.id">{{u.name}}</option></select></label>
     <label>开始时间（本机时区）<input type="datetime-local" v-model="start"></label><label>结束时间（本机时区）<input type="datetime-local" v-model="end"></label></template>
    <label v-if="data.can_assign||data.can_grant||data.can_cancel||data.can_sign||data.can_act">办理意见或依据<input v-model="comment" maxlength="500"></label>
    <button v-if="data.can_assign" :disabled="!signers.length||!comment.trim()" @click="send('assign')">确认并固定会签名单</button>
    <button v-if="data.can_grant" :disabled="!delegate||!start||!end||!comment.trim()" @click="send('grant')">登记本节点委托</button>
    <button v-if="data.can_cancel" :disabled="!comment.trim()" @click="send('cancel')">撤销当前委托</button>
    <template v-if="data.can_sign"><button :disabled="!comment.trim()" @click="send('sign','APPROVE')">会签同意</button><button :disabled="!comment.trim()" @click="send('sign','REJECT')">会签驳回本次送审</button></template>
    <template v-if="data.can_act"><button :disabled="!comment.trim()" @click="send('decide','APPROVE')">以代办身份同意</button><button :disabled="!comment.trim()" @click="send('decide','REJECT')">以代办身份驳回</button></template>
   </fieldset>
   <p v-for="s in data.signs" :key="s.id">会签人 {{s.name}} · {{s.result==='APPROVE'?'同意':s.result==='REJECT'?'驳回':'待签'}} · {{s.assigned_by}} 登记 · {{s.reason}} · {{s.comment}} {{s.signed_at?new Date(s.signed_at).toLocaleString():''}}</p>
   <p v-for="m in data.delegations" :key="m.id">{{m.stage}} · {{m.principal}} · {{m.delegate?'委托 '+m.delegate:'撤销委托'}} · {{m.starts_at?new Date(m.starts_at).toLocaleString():''}} {{m.ends_at?'至 '+new Date(m.ends_at).toLocaleString():''}} · {{m.reason}}</p>
   <p v-for="d in data.delegated_decisions" :key="d.mandate">实际代办 {{d.actor}} · 委托 #{{d.mandate}} · {{d.result==='APPROVE'?'同意':'驳回'}} · {{d.comment}} · {{new Date(d.at).toLocaleString()}}</p>
  </template>
  <template v-else-if="data"><p v-if="!data.items.length">当前没有待会签或有效代办。</p><p v-for="r in data.items" :key="r.id">{{r.code}} · {{r.kind==='sign'?'待会签':'限时代办'}} <button @click="emit('open',{kind:'document',document_id:r.document_id,iteration_id:r.iteration_id,approval_id:r.id})">核对固定快照并办理</button></p><button v-if="data.more" :disabled="busy" @click="load(data.before)">查看更早待办</button></template>
 </template>
</section></template>
<style scoped>.policy-panel{padding:10px;margin:8px 0;border:1px solid #d9e1eb;border-radius:8px}.policy-panel fieldset{padding:0;border:0;display:flex;align-items:end;gap:8px;flex-wrap:wrap}.policy-panel label{display:grid;gap:4px}.policy-panel p{overflow-wrap:anywhere}</style>
