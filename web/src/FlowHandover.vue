<script setup lang="ts">
import {ref,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,flow:any,endpoint?:string}>();
const emit=defineEmits(['changed']);
const expanded=ref(false),busy=ref(false),error=ref(''),data=ref<any>(null),target=ref(''),reason=ref(''),requestKey=ref('');
let active=true,generation=0,controller:AbortController|null=null;
function reset(){generation++;controller?.abort();expanded.value=false;busy.value=false;data.value=null;target.value='';reason.value='';requestKey.value='';error.value=''}
watch(()=>[props.flow.kind,props.flow.id,props.flow.status,props.flow.snapshot_hash,props.flow.assignment_version],reset);
onBeforeUnmount(()=>{active=false;reset()});
function changedDraft(){requestKey.value=crypto.randomUUID()}
async function load(){
 reset();expanded.value=true;busy.value=true;const ticket=generation;controller=new AbortController();
 const query=new URLSearchParams({kind:props.flow.kind,id:props.flow.id});
 try{const reply=await props.api((props.endpoint||'flows/handovers')+'?'+query,undefined,undefined,controller.signal);if(!active||ticket!==generation)return;
  data.value=reply;changedDraft();
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function submit(){
 if(busy.value||!data.value?.can_transfer||!target.value||!reason.value.trim())return;
 busy.value=true;error.value='';const ticket=generation;
 const row=data.value,payload={kind:row.kind,id:row.id,stage:row.stage,snapshot_hash:row.snapshot_hash,assignment_version:row.assignment_version,
  to_user_id:Number(target.value),reason:reason.value,key:requestKey.value};
 try{await props.api(props.endpoint||'flows/handovers',payload);if(!active||ticket!==generation)return;reset();emit('changed')}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
</script>
<template>
<div class="handover"><button v-if="!expanded" @click="load">{{flow.can_transfer?'转办当前节点 / 记录':'查看转办记录'}}</button>
<section v-else class="handover-panel"><div class="panel-heading"><strong>审批转办</strong><button type="button" :disabled="busy" @click="reset">收起</button></div>
<p v-if="error" class="error">{{error}}</p><p v-if="busy&&!data" class="muted">正在核对当前节点和整套资料权限…</p>
<template v-if="data"><p><strong>当前节点：{{({REVIEW:'待审核',APPROVAL:'待批准',APPROVED:'待发布',RELEASED:'已发布',REJECTED:'已驳回',CANCELLED:'已撤回',COMPLETED:'已完成'} as Record<string,string>)[data.stage]||data.stage}}</strong> · 已转办 {{data.assignment_version}} 次</p><p class="muted">原始审核人：{{data.original_reviewer}} · 原始批准人：{{data.original_approver}}</p>
<p>转办保留本次送审内容及已完成的审批意见。接收人会在“待我处理”中看到任务。</p>
<ol v-if="data.history.length" class="handover-history"><li v-for="entry in data.history" :key="entry.id"><strong>{{entry.stage==='REVIEW'?'审核':'批准'}}：{{entry.from}} → {{entry.to}}</strong><div>{{entry.actor}} · {{date(entry.at)}}</div><p>{{entry.reason}}</p></li></ol>
<p v-else class="muted">本流程还没有转办记录。</p>
<form v-if="data.can_transfer&&data.candidates.length" class="extension-form" @submit.prevent="submit"><label>接收人<select v-model="target" required :disabled="busy" @change="changedDraft"><option value="" disabled>请选择当前节点的新处理人</option><option v-for="person in data.candidates" :key="person.id" :value="String(person.id)">{{person.name}}</option></select></label><label>转办原因<textarea v-model="reason" required maxlength="500" :disabled="busy" placeholder="例如：原审核人离岗，由同岗位人员接续处理" @input="changedDraft"></textarea></label><small>只列出已有岗位和整套资料权限的人员。确认后原处理人不再处理本节点，已完成节点不变。</small><button class="primary" :disabled="busy||!target||!reason.trim()">确认转办{{data.stage==='REVIEW'?'审核':'批准'}}节点</button></form>
<p v-else-if="data.can_transfer" class="notice">暂无符合岗位分离及整套资料权限要求的接收人，请先维护账号和授权。</p>
<p v-else class="muted">当前状态或身份仅可查看记录，不能转办。</p>
</template><button type="button" :disabled="busy" @click="load">重新核对</button></section></div>
</template>
<style scoped>
.handover{margin-top:12px}.handover-panel{padding:18px;background:var(--surface-alt,#f8fafc);border:1px solid var(--border,#e2e8f0);border-radius:8px}.handover-history{padding-left:22px}.handover-history li{margin:12px 0}.handover-history p{white-space:pre-wrap;overflow-wrap:anywhere}.handover-panel p{line-height:1.6}.handover-panel .extension-form{margin:14px 0}
</style>
