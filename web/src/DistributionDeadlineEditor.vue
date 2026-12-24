<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any,row:any}>();
const emit=defineEmits(['changed']);
const editing=ref(false),due=ref(''),reason=ref(''),busy=ref(false),error=ref('');
let active=true,generation=0,lastSignature='',requestKey='';
function reset(){generation++;editing.value=false;due.value=props.row.current_due_on||'';reason.value='';error.value='';lastSignature='';requestKey=''}
function start(){if(busy.value||!props.row.can_set_deadline)return;reset();editing.value=true}
async function save(){
 if(busy.value||!editing.value||!props.row.can_set_deadline)return;
 if(!reason.value.trim()){error.value='请填写调整期限依据';return}
 const payload={stage:props.row.deadline_stage,due_on:due.value||null,reason:reason.value.trim(),expected_version:props.row.deadline_version};
 const signature=JSON.stringify({id:props.row.id,...payload});if(signature!==lastSignature){requestKey=crypto.randomUUID();lastSignature=signature}
 const ticket=++generation;busy.value=true;error.value='';
 try{await props.api('engineering/distributions/'+props.row.id+'/deadline',{...payload,key:requestKey});if(active&&ticket===generation){editing.value=false;emit('changed')}}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
watch(()=>[props.row.id,props.row.deadline_version,props.row.deadline_stage,props.row.can_set_deadline],()=>{reset();busy.value=false});
onBeforeUnmount(()=>{active=false;generation++});
</script>
<template><div class="distribution-deadline"><p>签收期限：<strong>{{row.receive_due_on||'未设置'}}</strong> · 回收确认期限：<strong>{{row.return_due_on||'未设置'}}</strong><span v-if="row.due_state==='overdue'" class="error"> · 当前办理已逾期</span><span v-else-if="row.due_state==='today'"> · 今天到期</span></p><button v-if="row.can_set_deadline&&!editing" :disabled="busy" @click="start">{{row.deadline_stage==='RETURNED'?'设置 / 调整回收期限':'设置 / 调整签收期限'}}</button><form v-if="editing" @submit.prevent="save"><fieldset :disabled="busy"><label>办理期限（自然日，留空表示清除）<input type="date" v-model="due"></label><label>调整依据<textarea v-model="reason" required maxlength="500"></textarea></label><p class="muted">按北京时间判断逾期；调整期限不会改变签收事实、文件到期时间或访问权限。</p><p v-if="error" class="error">{{error}}</p><button class="primary">保存期限</button><button type="button" @click="reset">取消</button></fieldset></form><details v-if="row.deadline_history?.length"><summary>最近 20 次期限调整记录</summary><p v-for="event in row.deadline_history" :key="event.number">#{{event.number}} · {{event.stage==='RETURNED'?'回收确认':'签收'}} · {{event.due_on||'清除期限'}} · {{event.actor}} · {{new Date(event.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}<br>{{event.reason}}</p></details></div></template>
