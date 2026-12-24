<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue';
import FlowHandover from './FlowHandover.vue';
const props=defineProps<{api:any,target:any}>();
const emit=defineEmits(['back','open']);
const data=ref<any>(null),busy=ref(false),error=ref(''),notice=ref(''),comment=ref(''),confirmed=ref(false);
let active=true,generation=0,controller:AbortController|null=null;
function clear(){generation++;controller?.abort();data.value=null;comment.value='';confirmed.value=false;error.value='';notice.value='';busy.value=false}
onBeforeUnmount(()=>{active=false;clear()});
watch(()=>[props.target.kind,props.target.id,props.target.snapshot_hash],()=>{clear();void load()});
async function load(){
 const ticket=++generation;controller?.abort();controller=new AbortController();busy.value=true;data.value=null;error.value='';confirmed.value=false;comment.value='';
 try{const result=await props.api('void-flows?'+new URLSearchParams({kind:props.target.kind,id:String(props.target.id)}),undefined,undefined,controller.signal);
  if(!active||ticket!==generation)return;
  if(result.kind!==props.target.kind||String(result.id)!==String(props.target.id)||(props.target.snapshot_hash&&result.snapshot_hash!==props.target.snapshot_hash))throw Error('作废申请与打开的固定任务不一致，请返回审批跟踪重新核对');
  data.value=result;
 }catch(e:any){if(active&&ticket===generation){data.value=null;error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function decide(approve:boolean){
 if(busy.value||!data.value?.can_decide||!comment.value.trim()||(approve&&(!data.value.can_approve||!confirmed.value)))return;
 const row=data.value,ticket=generation;busy.value=true;error.value='';notice.value='';
 try{await props.api('void-flows/decide',{kind:row.kind,id:row.id,snapshot_hash:row.snapshot_hash,assignment_version:row.assignment_version,approve,comment:comment.value});
  if(!active||ticket!==generation)return;
  notice.value=approve?'作废决定已记录，固定正式版已停止使用。':'已驳回本次作废申请。';await load();
 }catch(e:any){if(active&&ticket===generation){data.value=null;confirmed.value=false;comment.value='';error.value=e.message+'；请刷新核对最新处理人和状态'}}
 finally{if(active&&ticket===generation)busy.value=false}
}
function openTarget(){if(!busy.value&&data.value)emit('open',data.value.fixed_target)}
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
onMounted(load);
</script>
<template>
<div class="page-title"><div><h1>作废申请核对</h1><p>处理本次申请所指的固定正式版本，保留原因、批准意见和转办记录。</p></div><div class="actions"><button :disabled="busy" @click="emit('back')">返回审批跟踪</button><button :disabled="busy" @click="load">刷新核对</button></div></div>
<p v-if="error" class="error">{{error}}</p><p v-if="notice" class="notice">{{notice}}</p><p v-if="busy&&!data" class="panel">正在核对申请和访问权限…</p>
<section v-if="data" class="panel void-review"><div class="panel-heading"><h2>{{data.title}}</h2><span class="badge">{{data.status_label}}</span></div>
<p>{{data.kind_label}} · {{data.code}} · 固定修订 {{data.revision}}</p><p>申请人：{{data.requester}} · {{date(data.submitted_at)}}</p>
<h3>作废原因</h3><p class="reason">{{data.reason}}</p><p v-for="blocker in data.blockers" class="error">{{blocker}}</p>
<button :disabled="busy" @click="openTarget">查看本申请的固定版本</button>
<details v-if="data.impact"><summary>申请时固定的影响范围（{{data.impact.affected.length}} 项）</summary><p v-if="!data.impact.affected.length">申请时未发现使用位置。</p><ul><li v-for="entry in data.impact.affected">{{entry.code}} · {{entry.relationship==='manufacturing'?'制造方案':entry.relationship==='parent_item'?'所属 BOM':'BOM 使用位置'}}<span v-if="entry.revision"> · 修订 {{entry.revision}}</span><span v-if="entry.position"> · 行 {{entry.position}}</span><small v-if="entry.bom_iteration_id||entry.manufacturing_iteration_id"> · 固定内容 {{entry.bom_iteration_id||entry.manufacturing_iteration_id}}</small></li></ul><p class="muted">提交决定时还会重新核对当前影响范围；未授权的影响资料会阻止处理。</p></details>
<details><summary>固定申请标识</summary><p class="hash-line">申请 {{data.id}}<br>SHA-256 {{data.snapshot_hash}}</p></details>
<div v-if="data.last_decision" class="notice"><strong>{{data.last_decision.result==='APPROVE'?'批准作废':'驳回作废'}} · {{data.last_decision.actor}}</strong><p class="reason">{{data.last_decision.comment}}</p><small>{{date(data.last_decision.at)}}</small></div>
<p v-else-if="data.legacy_decision" class="notice">此记录在独立作废决定记录启用前已处理。历史处理意见请查审计日志，系统不会补写推测的意见。</p>
<form v-if="data.can_decide" @submit.prevent="decide(true)"><label>处理意见<textarea v-model="comment" :disabled="busy" required maxlength="500" placeholder="请记录对停用原因与影响范围的判断"></textarea></label><label v-if="data.can_approve" class="check"><input v-model="confirmed" type="checkbox" :disabled="busy">已核对固定版本、作废原因及影响范围，确认停止使用此正式版</label><div class="actions"><button v-if="data.can_approve" class="danger" :disabled="busy||!comment.trim()||!confirmed">批准作废固定版本</button><button type="button" :disabled="busy||!comment.trim()" @click="decide(false)">驳回本次申请</button></div></form>
<FlowHandover v-if="!busy" :api="api" :flow="data" endpoint="void-flows/handovers" @changed="load"/>
</section>
</template>
<style scoped>.void-review{max-width:1100px}.reason{white-space:pre-wrap;overflow-wrap:anywhere}.void-review details{margin:20px 0}.void-review li{margin:10px 0;overflow-wrap:anywhere}.void-review form{margin:20px 0}.void-review textarea{min-height:90px}</style>
