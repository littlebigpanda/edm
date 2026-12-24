<script setup lang="ts">
import {ref,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any;approval:any}>();
const emit=defineEmits(['changed']);
const editing=ref(false),busy=ref(false),day=ref(''),reason=ref(''),error=ref('');
let generation=0;
function reset(){generation++;editing.value=false;busy.value=false;day.value='';reason.value='';error.value=''}
watch(()=>[props.approval.id,props.approval.status,props.approval.deadlines?.version,
 props.approval.deadlines?.assignment_version,props.approval.deadlines?.can_manage],reset,{flush:'sync'});
onBeforeUnmount(reset);
function edit(){
 reset();day.value=(props.approval.status==='REVIEW'?props.approval.deadlines.review_due_on:props.approval.deadlines.approval_due_on)||'';
 editing.value=true;
}
async function save(){
 if(busy.value||!props.approval.deadlines?.can_manage||!reason.value.trim())return;
 const ticket=++generation,a=props.approval;
 busy.value=true;error.value='';
 try{
  await props.api('approvals/'+a.id+'/deadline',{stage:a.status,version:a.deadlines.version,
   assignment_version:a.deadlines.assignment_version,snapshot_hash:a.hash,due_on:day.value||null,reason:reason.value.trim()});
  if(ticket===generation){reset();emit('changed')}
 }catch(e:any){if(ticket===generation)error.value=e.message}
 finally{if(ticket===generation)busy.value=false}
}
</script>
<template><div v-if="approval.deadlines">
<p>审核期限 {{approval.deadlines.review_due_on||'未指定'}} · 批准期限 {{approval.deadlines.approval_due_on||'未指定'}}</p>
<button v-if="approval.deadlines.can_manage&&!editing" @click="edit">调整当前环节期限</button>
<form v-if="editing&&approval.deadlines.can_manage" class="extension-form" @submit.prevent="save">
<label>{{approval.status==='REVIEW'?'审核':'批准'}}期限<input type="date" v-model="day" :disabled="busy"></label>
<label>调整原因<input v-model="reason" required maxlength="500" :disabled="busy"></label>
<button :disabled="busy||!reason.trim()">{{day?'保存期限':'确认清除期限'}}</button>
<button type="button" :disabled="busy" @click="reset">取消</button>
<p v-if="error" role="alert" class="error">{{error}}</p></form></div></template>

