<script setup lang="ts">
import {ref,computed,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any,entries:any[],busy?:boolean}>();
const emit=defineEmits(['submitted','track']);
const opened=ref(false),pending=ref(false),error=ref(''),context=ref<any>(null),ready=ref<any>(null),receipt=ref<any>(null);
const reviewer=ref(''),approver=ref(''),reason=ref(''),reviewedSignature=ref('');
const signature=computed(()=>JSON.stringify(props.entries.map(row=>({document_id:row.document_id,iteration_id:row.iteration_id}))));
const editSignature=computed(()=>JSON.stringify({reviewer:reviewer.value,approver:approver.value,reason:reason.value}));
const formSignature=computed(()=>signature.value+'|'+editSignature.value);
const canPreview=computed(()=>!!context.value&&!pending.value&&!props.busy&&!!reason.value.trim()&&!!reviewer.value&&!!approver.value&&reviewer.value!==approver.value);
const canCommit=computed(()=>!!ready.value&&!pending.value&&!props.busy&&reviewedSignature.value===formSignature.value);
function matches(rows:any){const refs=JSON.parse(signature.value);return Array.isArray(rows)&&rows.length===refs.length&&new Set(rows.map((row:any)=>row.document_id)).size===rows.length&&refs.every((ref:any)=>rows.some((row:any)=>row.document_id===ref.document_id&&row.iteration_id===ref.iteration_id))}
let active=true,generation=0;
function reset(){generation++;opened.value=false;pending.value=false;context.value=null;ready.value=null;receipt.value=null;reviewedSignature.value='';error.value='';reviewer.value='';approver.value='';reason.value=''}
async function open(){if(pending.value||props.busy)return;const ticket=++generation;opened.value=true;pending.value=true;context.value=null;ready.value=null;receipt.value=null;error.value='';
 try{const value=await props.api('document-submissions/options',{items:JSON.parse(signature.value)});if(!active||ticket!==generation)return;
  if(!matches(value.items)||!Array.isArray(value.reviewers)||!Array.isArray(value.approvers))throw Error('送审清单不一致，请重新核对');
  context.value=value;reviewer.value='';approver.value='';reason.value='';
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}
}
async function preview(){if(!canPreview.value)return;const ticket=++generation,edit=formSignature.value;pending.value=true;ready.value=null;error.value='';
 try{const value=await props.api('document-submissions/preview',{items:JSON.parse(signature.value),reviewer_id:Number(reviewer.value),approver_id:Number(approver.value),reason:reason.value});
  if(!active||ticket!==generation||edit!==formSignature.value)return;
  if(!matches(value.items)||!value.token||!value.batch_id||String(value.reviewer?.id)!==reviewer.value||String(value.approver?.id)!==approver.value)throw Error('预览与送审人员或清单不一致，请重新核对');
  ready.value=value;reviewedSignature.value=edit;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}
}
async function commit(){if(!canCommit.value)return;const ticket=++generation,review=ready.value;pending.value=true;error.value='';
 try{const value=await props.api('document-submissions/commit',{token:review.token});if(!active||ticket!==generation)return;
  if(value.batch_id!==review.batch_id||value.submitted!==review.items.length||!matches(value.items)||value.items.some((row:any)=>!row.approval_id||!row.snapshot_id||row.snapshot_sha256!==review.items.find((item:any)=>item.document_id===row.document_id)?.snapshot_sha256))throw Error('送审回执不一致，请重试同一批次或刷新审批跟踪');
  receipt.value=value;ready.value=null;emit('submitted',value);
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}
}
watch(signature,reset);watch(editSignature,()=>{ready.value=null});onBeforeUnmount(()=>{active=false;reset()});
</script>
<template><section class="panel batch-submit"><div class="panel-heading"><h3>批量送审</h3><button v-if="!opened" :disabled="busy||pending||!entries.length||entries.length>25" @click="open">送审已选 {{entries.length}} 份图纸</button><button v-else :disabled="pending" @click="reset">关闭</button></div><div class="batch-submit-body"><p>每批 1—25 份已检入且未检出的当前草稿，附件合计不超过 200 个 / 250 MiB。逐份冻结快照、创建独立审批；配套物料 / BOM 或装配请从工程变更送审。</p><p v-if="error" class="error" role="alert">{{error}}</p><p v-if="opened&&pending&&!context">正在核对全部草稿及共同审批人…</p><form v-if="opened&&context&&!ready&&!receipt" @submit.prevent="preview"><fieldset :disabled="pending||busy"><div class="batch-submit-people"><label>统一审核人<select v-model="reviewer" required><option value="">请选择</option><option v-for="person in context.reviewers" :key="person.id" :value="String(person.id)">{{person.name}}</option></select></label><label>统一批准人<select v-model="approver" required><option value="">请选择</option><option v-for="person in context.approvers" :key="person.id" :value="String(person.id)" :disabled="String(person.id)===reviewer">{{person.name}}</option></select></label></div><p v-if="!context.reviewers.length||!context.approvers.length" class="error">没有能处理整批资料的共同审批人，请按授权范围拆分清单。</p><label>送审说明<textarea v-model="reason" maxlength="500" required></textarea></label><button class="primary" :disabled="!canPreview">核对逐份送审快照</button></fieldset></form><section v-if="ready"><p>{{ready.items.length}} 份图纸 · 审核：{{ready.reviewer.name}} · 批准：{{ready.approver.name}}</p><div class="batch-submit-table"><table><thead><tr><th>图号 / 名称</th><th>草稿 / 流程</th><th>冻结内容</th></tr></thead><tbody><tr v-for="row in ready.items" :key="row.document_id"><td>{{row.namespace}} / {{row.code}}<small>{{row.title}}</small></td><td>{{row.revision}}.{{row.iteration}}<small>{{row.workflow.version}}</small></td><td><details><summary>{{row.file_count}} 个附件</summary><p v-for="file in row.files" :key="file.path">{{file.path}}<small>{{file.sha256}}</small></p></details><small>快照 {{row.snapshot_sha256}}</small></td></tr></tbody></table></div><p>送审说明：{{ready.reason}}</p><p>任一份资料或授权发生变化时整批停止；审批通过后仍须由文控正式发布。</p><div class="actions"><button :disabled="pending||busy" @click="ready=null">返回修改</button><button class="primary" :disabled="!canCommit" @click="commit">{{pending?'正在提交…':'确认整批送审'}}</button></div></section><p v-if="receipt" class="notice">已送审 {{receipt.submitted}} 份图纸。<button @click="emit('track')">查看我发起的审批</button></p></div></section></template>
<style scoped>
.batch-submit{margin:16px 0}.batch-submit-body{padding:16px 22px 22px}.batch-submit-body>p:first-child{margin-top:0}.batch-submit fieldset{border:0;padding:0;margin:0}.batch-submit-people{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-bottom:14px}.batch-submit label{display:flex;flex-direction:column;gap:7px}.batch-submit select,.batch-submit button{min-height:40px}.batch-submit textarea{margin-bottom:14px}.batch-submit-table{max-width:100%;overflow:auto}.batch-submit table{min-width:680px}.batch-submit td{vertical-align:top}.batch-submit td small{display:block;overflow-wrap:anywhere;max-width:390px}.batch-submit .actions{display:flex;flex-wrap:wrap;gap:10px}@media(max-width:650px){.batch-submit-body{padding:14px}.batch-submit-people{grid-template-columns:1fr}}
</style>
