<script setup lang="ts">
import {ref,computed,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any,entries:any[],busy?:boolean}>();
const emit=defineEmits(['saved']);
const opened=ref(false),pending=ref(false),error=ref(''),context=ref<any>(null),ready=ref<any>(null),modes=ref<Record<string,string>>({}),values=ref<Record<string,any>>({}),reason=ref('');
const signature=computed(()=>JSON.stringify(props.entries.map(row=>({document_id:row.document_id,iteration_id:row.iteration_id}))));
const changes=computed(()=>(context.value?.template.fields||[]).filter((field:any)=>modes.value[field.key]!=='keep').map((field:any)=>({key:field.key,mode:modes.value[field.key],value:modes.value[field.key]==='clear'?null:values.value[field.key]})));
const editSignature=computed(()=>JSON.stringify({changes:changes.value,reason:reason.value}));
const reviewedSignature=ref('');
const formSignature=computed(()=>signature.value+'|'+editSignature.value);
const canPreview=computed(()=>!!context.value&&!pending.value&&!props.busy&&!!reason.value.trim()&&changes.value.length>0&&changes.value.every((row:any)=>row.mode==='clear'||(row.value!==undefined&&row.value!==null&&String(row.value).trim()!=='')));
const canCommit=computed(()=>!!ready.value&&!pending.value&&!props.busy&&reviewedSignature.value===formSignature.value);
function matches(rows:any){const refs=JSON.parse(signature.value);return Array.isArray(rows)&&rows.length===refs.length&&refs.every((ref:any)=>rows.some((row:any)=>row.document_id===ref.document_id&&row.iteration_id===ref.iteration_id))}
let active=true,generation=0;
function reset(){generation++;opened.value=false;pending.value=false;context.value=null;ready.value=null;reviewedSignature.value='';error.value='';reason.value='';modes.value={};values.value={}}
async function open(){if(pending.value||props.busy)return;const ticket=++generation;opened.value=true;pending.value=true;context.value=null;ready.value=null;error.value='';
 try{const result=await props.api('document-attributes/options',{items:JSON.parse(signature.value)});if(!active||ticket!==generation)return;
  if(!matches(result.items)||!Array.isArray(result.template?.fields))throw Error('返回的草稿清单不一致，请重新核对');
  context.value=result;modes.value=Object.fromEntries(result.template.fields.map((field:any)=>[field.key,'keep']));values.value={};reason.value='';
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}
}
async function preview(){if(!canPreview.value)return;const ticket=++generation,edit=formSignature.value;pending.value=true;ready.value=null;error.value='';
 try{const result=await props.api('document-attributes/preview',{items:JSON.parse(signature.value),changes:changes.value,reason:reason.value});if(!active||ticket!==generation||edit!==formSignature.value)return;
  if(!matches(result.items)||!result.token||!result.batch_id)throw Error('预览与草稿选择不一致，请重新核对');
  ready.value=result;reviewedSignature.value=edit}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}
}
async function commit(){if(!canCommit.value)return;const ticket=++generation,review=ready.value,token=review.token;pending.value=true;error.value='';
 try{const result=await props.api('document-attributes/commit',{token});if(!active||ticket!==generation)return;
  const expected=review.items.filter((row:any)=>row.changed);
  if(result.batch_id!==review.batch_id||result.updated!==review.changed_count||result.unchanged!==review.unchanged_count||!Array.isArray(result.items)||result.items.length!==expected.length||expected.some((row:any)=>!result.items.some((next:any)=>next.document_id===row.document_id&&next.iteration===row.iteration+1&&next.revision===row.revision&&next.iteration_id&&next.iteration_id!==row.iteration_id)))throw Error('提交回执不一致，请重试同一批次或刷新核对');
  ready.value=null;emit('saved',result)}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}
}
const display=(value:any)=>value===null||value===undefined?'未填写':value===true?'是':value===false?'否':String(value);
watch(signature,reset);watch(editSignature,()=>{ready.value=null});onBeforeUnmount(()=>{active=false;reset()});
</script>
<template><section class="panel batch-attributes"><div class="panel-heading"><h3>批量维护草稿属性</h3><button v-if="!opened" :disabled="busy||pending||!entries.length||entries.length>25" @click="open">维护已选 {{entries.length}} 份图纸</button><button v-else :disabled="pending" @click="reset">关闭</button></div><p>使用上方清单的具体版本，每批 1—25 份同分类、同模板的已检入且未检出草稿，附件合计不超过 200 个 / 250 MiB。提交时统一检出、保存新迭代并结束检出；原文件保持不变。</p><p v-if="error" class="error" role="alert">{{error}}</p><p v-if="opened&&pending&&!context">正在核对整批草稿…</p><form v-if="opened&&context&&!ready" @submit.prevent="preview"><fieldset :disabled="pending||busy"><p>分类：{{context.template.category}} · 属性模板版本 {{context.template.version}}</p><div v-for="field in context.template.fields" :key="field.key" class="batch-attribute-row"><label>{{field.label}}<select v-model="modes[field.key]"><option value="keep">保留各自原值</option><option value="set">统一设置</option><option value="clear">清除原值</option></select></label><label v-if="modes[field.key]==='set'">新值<select v-if="field.type==='choice'" v-model="values[field.key]" required><option v-for="choice in field.choices" :value="choice">{{choice}}</option></select><select v-else-if="field.type==='boolean'" v-model="values[field.key]" required><option :value="true">是</option><option :value="false">否</option></select><input v-else v-model="values[field.key]" :type="field.type==='decimal'?'number':field.type==='date'?'date':'text'" :step="field.type==='decimal'?'any':undefined" :min="field.min" :max="field.max" :maxlength="field.max_length" required></label><p v-if="modes[field.key]==='clear'" class="muted">将清除每份草稿的该属性；必填项不能清除。</p></div><label>维护原因<textarea v-model="reason" maxlength="500" required></textarea></label><button class="primary" :disabled="!canPreview">预览逐份修改</button></fieldset></form><section v-if="ready"><p>将修改 {{ready.changed_count}} 份，跳过 {{ready.unchanged_count}} 份未变化草稿。确认后整批保存新迭代，当前清单同步到新草稿。</p><div class="table-scroll"><table><thead><tr><th>图号 / 草稿</th><th>属性</th><th>修改前</th><th>修改后</th></tr></thead><tbody><template v-for="row in ready.items" :key="row.document_id"><tr v-if="!row.changed"><td>{{row.code}} · {{row.revision}}.{{row.iteration}}</td><td colspan="3">未变化，跳过</td></tr><tr v-for="diff in row.differences" :key="diff.key"><td>{{row.code}} · {{row.revision}}.{{row.iteration}}<small>{{row.title}}</small></td><td>{{diff.label}}</td><td>{{display(diff.before)}}</td><td>{{display(diff.after)}}</td></tr></template></tbody></table></div><p>依据：{{ready.reason}}</p><div class="actions"><button :disabled="pending||busy" @click="ready=null">返回修改</button><button class="primary" :disabled="!canCommit" @click="commit">{{pending?'正在保存…':'确认整批保存'}}</button></div></section></section></template>
