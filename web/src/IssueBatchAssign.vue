<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,items:any[]}>();
const emit=defineEmits(['close','changed']);
const options=ref<any>(null),review=ref<any>(null),busy=ref(false),error=ref(''),result=ref<any>(null);
const assignee=ref(''),dueMode=ref('keep'),due=ref(''),reason=ref('');
const refs=computed(()=>props.items.map(row=>({id:row.id,sequence:row.sequence})));
const change=computed(()=>({assignee_id:assignee.value?Number(assignee.value):null,due_mode:dueMode.value,due_date:dueMode.value==='set'?due.value:null,text:reason.value.trim()}));
const signature=computed(()=>JSON.stringify({items:refs.value,changes:change.value}));
const reviewedSignature=ref('');
const canCommit=computed(()=>!!review.value&&!busy.value&&!result.value&&signature.value===reviewedSignature.value);
let active=true,generation=0;
function invalidate(){review.value=null;reviewedSignature.value='';result.value=null;error.value=''}
async function load(){const ticket=++generation;options.value=null;invalidate();busy.value=true;
 try{const value=await props.api('drawing-issues/batch/options',{items:refs.value});if(!active||ticket!==generation)return;
  if(value.items.length!==refs.value.length||refs.value.some(ref=>!value.items.some((row:any)=>row.id===ref.id&&row.sequence===ref.sequence)))throw Error('所选问题已变化，请关闭并刷新列表');options.value=value;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)busy.value=false}
}
async function preview(){if(busy.value||!options.value||!reason.value.trim()||(!assignee.value&&dueMode.value==='keep')||(dueMode.value==='set'&&!due.value))return;
 const ticket=++generation,sent=signature.value;invalidate();busy.value=true;
 try{const value=await props.api('drawing-issues/batch/preview',JSON.parse(sent));if(!active||ticket!==generation||signature.value!==sent)return;
  if(!value.token||!value.batch_id||value.items.length!==refs.value.length||refs.value.some(ref=>!value.items.some((row:any)=>row.id===ref.id&&row.sequence===ref.sequence)))throw Error('预览与所选问题不一致，请重新核对');
  review.value=value;reviewedSignature.value=sent;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)busy.value=false}
}
async function commit(){if(!canCommit.value)return;const ticket=++generation,token=review.value.token;busy.value=true;error.value='';
 try{const value=await props.api('drawing-issues/batch/commit',{token});if(!active||ticket!==generation)return;
  const expected=review.value.items.filter((row:any)=>row.changed);
  if(value.batch_id!==review.value.batch_id||value.updated!==review.value.changed_count||value.unchanged!==review.value.unchanged_count||!Array.isArray(value.items)||value.items.length!==expected.length||expected.some((row:any)=>!value.items.some((entry:any)=>entry.id===row.id&&entry.sequence===row.sequence+1)))throw Error('提交回执需要重新核对，请重试本批或刷新台账');
  result.value=value;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)busy.value=false}
}
watch(signature,invalidate);watch(()=>JSON.stringify(refs.value),load);onMounted(load);
onBeforeUnmount(()=>{active=false;generation++;options.value=null;review.value=null});
</script>
<template><section class="panel issue-batch"><div class="panel-heading"><h2>批量调整负责人 / 期限</h2><button :disabled="busy" @click="result?emit('changed'):emit('close')">{{result?'完成并刷新台账':'取消本批'}}</button></div><p>仅处理本次明确选择的 {{items.length}} 条问题。提交前逐条核对；其中一条状态或权限变化时整批停止。</p><p v-if="error" class="error" role="alert">{{error}}</p><p v-if="busy">正在核对或提交，请稍候…</p><p v-if="result" class="notice">{{result.replayed?'已确认本批此前提交成功':'本批已提交'}}：更新 {{result.updated}} 条，未变化 {{result.unchanged}} 条。原问题内容与图纸版本保留。</p><template v-else-if="options"><fieldset :disabled="busy"><div class="issue-form-row"><label>负责人<select v-model="assignee"><option value="">保留各自负责人</option><option v-for="person in options.assignees" :key="person.id" :value="String(person.id)">{{person.name}}</option></select></label><label>期限<select v-model="dueMode"><option value="keep">保留各自期限</option><option value="set">统一设置日期</option><option value="clear">明确清除期限</option></select></label><label v-if="dueMode==='set'">新期限<input type="date" v-model="due" min="2000-01-01" max="2100-12-31"></label></div><p v-if="!options.assignees.length" class="muted">没有同时具备全部所选图纸处理权限的接收人；可分组调整，或保留各自负责人仅调整期限。</p><label>调整依据<textarea v-model="reason" maxlength="4000" placeholder="说明本批转派或调整期限的原因。"></textarea></label><button :disabled="!reason.trim()||(!assignee&&dueMode==='keep')||(dueMode==='set'&&!due)" @click="preview">核对变更预览</button></fieldset><section v-if="review&&signature===reviewedSignature" class="issue-batch-review"><h3>即将更新 {{review.changed_count}} 条 · 未变化 {{review.unchanged_count}} 条</h3><table><thead><tr><th>问题 / 图纸</th><th>负责人：原 → 新</th><th>期限：原 → 新</th><th>处理</th></tr></thead><tbody><tr v-for="row in review.items" :key="row.id"><td>{{row.title}}<small>{{row.document_code}} · 反馈修订 {{row.revision}}</small></td><td>{{row.assignee.name}} → {{row.after_assignee.name}}</td><td>{{row.due_date||'未指定'}} → {{row.after_due_date||'未指定'}}</td><td>{{row.changed?'追加调整记录':'保持，不重复登记'}}</td></tr></tbody></table><p class="muted">预览 15 分钟内有效。若提交响应中断，可重试同一批次；不会重复追加记录或站内动态。</p><button class="primary" :disabled="!canCommit" @click="commit">{{error?'重试本批提交':'确认提交本批调整'}}</button></section></template></section></template>
