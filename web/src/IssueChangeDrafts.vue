<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;issue:any;userId:number;disabled?:boolean}>();
const emit=defineEmits(['busy','changed','invalid','open']);
const options=ref<any>(null),title=ref(''),reason=ref(''),testOnly=ref(true),pending=ref(false),error=ref('');
const states:any={DRAFT:'草稿',REVIEW:'审核中',APPROVAL:'待批准',APPROVED:'已批准待发布',RELEASED:'已发布',REJECTED:'已驳回',CANCELLED:'已撤回'};
let active=true,generation=0,mutation:any=null,preparedIdentity='';
const identity=()=>props.userId+':'+props.issue.id+':'+props.issue.sequence;
function reset(){generation++;options.value=null;title.value='';reason.value='';testOnly.value=true;error.value='';mutation=null;preparedIdentity=''}
watch(identity,reset);
onBeforeUnmount(()=>{active=false;reset();emit('busy',false)});
async function prepare(){
 if(pending.value||props.disabled||!props.issue.can_create_change_draft)return;
 const source=identity(),ticket=++generation;pending.value=true;options.value=null;error.value='';emit('busy',true);
 try{const result=await props.api('drawing-issues/'+props.issue.id+'/change-drafts');
  if(!active||ticket!==generation||source!==identity())return;
  if(result.issue_id!==props.issue.id||result.sequence!==props.issue.sequence)throw Error('问题已变化，请重新打开详情');
  options.value=result;title.value=result.title;reason.value=result.reason;testOnly.value=true;mutation=null;preparedIdentity=source;
 }catch(e:any){if(active&&ticket===generation)emit('invalid',e.message)}
 finally{if(active){pending.value=false;emit('busy',false)}}
}
async function create(){
 if(pending.value||props.disabled||!props.issue.can_create_change_draft||preparedIdentity!==identity()||!options.value?.candidate||options.value.issue_id!==props.issue.id||options.value.sequence!==props.issue.sequence||!title.value.trim()||!reason.value.trim())return;
 const source=identity(),ticket=++generation,target=props.issue.id,candidate=options.value.candidate;
 const data={sequence:props.issue.sequence,text:'已从本问题明确发起工程变更草稿，后续修改、送审与发布仍按原流程处理。',
  draft:{revision_id:candidate.revision_id,iteration_id:candidate.iteration_id,document_version:candidate.document_version,title:title.value,reason:reason.value,test_only:testOnly.value}};
 const signature=source+JSON.stringify(data);if(!mutation||mutation.signature!==signature)mutation={signature,key:crypto.randomUUID()};
 pending.value=true;error.value='';emit('busy',true);
 try{const result=await props.api('drawing-issues/'+target+'/change-drafts',{...data,key:mutation.key});
  if(!active||ticket!==generation||source!==identity())return;
  if(result.id!==target||!Number.isInteger(result.sequence)||result.sequence<data.sequence+1)throw Object.assign(Error('草稿回执不匹配，请重新打开问题核对'),{status:409});
  options.value=null;mutation=null;title.value='';reason.value='';emit('changed',result);
 }catch(e:any){if(active&&ticket===generation){
   // Retain the same key and fixed input for response-loss retries. A fresh candidate is an explicit reset.
   error.value='尚未确认创建结果，可按原内容重试；也可重新打开详情核对。'+e.message;
   if(e.status>=400){reset();emit('invalid',e.message)}
 }}finally{if(active){pending.value=false;emit('busy',false)}}
}
function open(row:any){if(!pending.value&&!props.disabled)emit('open',{kind:'changes',id:row.change_id})}
</script>
<template><section class="issue-draft-panel" v-if="issue.can_create_change_draft||issue.change_drafts?.length">
 <div class="draft-heading"><h3>从问题发起变更</h3><button v-if="issue.can_create_change_draft" :disabled="pending||disabled" @click="prepare">核对本图草稿并填写变更</button></div>
 <p>使用本图已检入的当前草稿创建工程变更，固定保留问题来源。创建不会修改图纸、自动送审或解决问题。</p>
 <div class="draft-origin" v-for="row in issue.change_drafts||[]" :key="row.id"><strong>{{row.title}}</strong><p>{{states[row.status]||row.status}} · 创建前问题序号 {{row.source_sequence}} · {{row.actor.name}}</p>
  <p>创建时图纸：{{row.revision}}.{{row.iteration}}。后续以实际送审快照为准。</p><button :disabled="pending||disabled" @click="open(row)">打开来源变更</button></div>
 <div class="draft-form" v-if="options"><p v-if="options.unavailable">{{options.unavailable}}</p><template v-if="options.candidate">
  <p class="draft-target">已核对 {{options.candidate.document_code}} · 草稿 {{options.candidate.revision}}.{{options.candidate.iteration}} · 文档版本 {{options.candidate.document_version}}</p>
  <label>变更标题<input v-model="title" :disabled="pending||disabled" maxlength="200"></label>
  <label>变更原因<textarea v-model="reason" :disabled="pending||disabled" maxlength="1000"></textarea></label>
  <label class="draft-test"><input type="checkbox" v-model="testOnly" :disabled="pending||disabled">测试变更</label>
  <p>创建来源单独保留；送审后可在上方“关联工程变更”中明确关联固定快照，发布后再选择正式处理依据。</p>
  <button class="primary" :disabled="pending||disabled||!title.trim()||!reason.trim()" @click="create">确认创建变更草稿</button>
 </template></div><p v-if="error" class="error">{{error}}</p>
</section></template>
<style scoped>
.issue-draft-panel{padding:18px;border:1px solid #dce5ef;border-radius:10px;margin:20px 0;background:#f8fbff}.draft-heading{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}.draft-heading h3{margin:0}.draft-origin{padding:14px;border:1px solid #dce5ef;border-radius:8px;background:#fff;margin:12px 0}.draft-origin p,.draft-target{overflow-wrap:anywhere}.draft-form{display:grid;gap:14px;margin-top:16px}.draft-form label{display:flex;flex-direction:column;gap:7px}.draft-form input,.draft-form textarea{width:100%;min-width:0;box-sizing:border-box}.draft-form textarea{min-height:95px}.draft-form .draft-test{flex-direction:row;align-items:center}.draft-test input{width:auto}.draft-form>button{justify-self:start}@media(max-width:700px){.issue-draft-panel{padding:14px}}
</style>
