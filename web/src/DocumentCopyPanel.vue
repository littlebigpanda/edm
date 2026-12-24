<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;user:any;boot:any;document:any;iterationId:string;enabled:boolean}>();
const emit=defineEmits(['created','source']);
const expanded=ref(false),pending=ref(false),error=ref(''),review=ref<any>(null),origin=ref<any>(null),originLoaded=ref(false);
const title=ref(''),code=ref(''),namespace=ref('RT'),scope=ref(''),reason=ref('');
let generation=0,active=true,key='';
function clear(){generation++;review.value=null;origin.value=null;originLoaded.value=false;error.value='';pending.value=false;expanded.value=false;title.value='';code.value='';namespace.value='RT';scope.value='';reason.value='';key=''}
watch(()=>[props.user.id,props.user.role,props.document.id,props.iterationId],clear,{flush:'sync'});
watch(()=>[title.value,code.value,namespace.value,scope.value,reason.value],()=>{generation++;review.value=null;pending.value=false;error.value='';key=''},{flush:'sync'});
async function loadOrigin(){const ticket=++generation;origin.value=null;originLoaded.value=false;error.value='';pending.value=true;try{const data=await props.api('documents/'+props.document.id+'/copy-origin');if(active&&ticket===generation){origin.value=data;originLoaded.value=true}}catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}}
async function preview(){const ticket=++generation;review.value=null;error.value='';pending.value=true;
 try{const data=await props.api('documents/copy/preview',{source_id:props.iterationId,scope_id:Number(scope.value),namespace:namespace.value,code:code.value,title:title.value,reason:reason.value});if(active&&ticket===generation){review.value=data;key=crypto.randomUUID()}}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}}
async function commit(){if(!review.value||pending.value)return;const ticket=++generation,payload={token:review.value.token,key};pending.value=true;error.value='';try{const data=await props.api('documents/copy/commit',payload);if(active&&ticket===generation){review.value=null;emit('created',data.document_id)}}catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)pending.value=false}}
onBeforeUnmount(()=>{active=false;clear()});
</script>
<template><section class="panel copy-panel"><div class="panel-heading"><div><h3>文档复制与来源</h3><p class="muted">复制为新图号草稿，保留附件原名和源版本；新资料须核验并重新审批。</p></div><div class="actions"><button :disabled="pending" @click="loadOrigin">查询复制来源</button><button v-if="enabled&&iterationId" :disabled="pending" @click="expanded=!expanded;review=null">{{expanded?'收起复制':'复制此版本为新文档'}}</button></div></div>
 <p v-if="originLoaded">{{origin?.source?'源图号 '+origin.source.code+' · '+origin.source.revision+'.'+origin.source.iteration:origin?.restricted?'来源资料按当前权限不可访问':'没有复制来源记录'}} <button v-if="origin?.source" @click="emit('source',{document_id:origin.source.document_id,iteration_id:origin.source.iteration_id})">打开来源版本</button></p>
 <form v-if="expanded" @submit.prevent="preview"><div class="copy-grid"><label>新名称<input v-model="title" required maxlength="200" :disabled="pending"></label><label>编号命名空间<input v-model="namespace" required maxlength="40" :disabled="pending"></label><label>新图号<input v-model="code" required maxlength="100" :disabled="pending"></label><label>目标资料区<select v-model="scope" required :disabled="pending"><option value="">请选择</option><option v-for="s in boot.scopes.filter((s:any)=>s.create)" :value="s.id">{{s.name}}</option></select></label></div><label>复制原因<textarea v-model="reason" required maxlength="500" :disabled="pending"></textarea></label><button :disabled="pending">核对新图号与完整附件</button></form>
 <p v-if="error" role="alert" class="error notice">{{error}}</p><div v-if="review" class="copy-review"><h4>确认 {{review.source.code}} → {{review.target.code}}</h4><p>{{review.source.revision}}.{{review.source.iteration}} → 新草稿 A.1 · {{review.target.scope_name}}</p><p v-for="f in review.files" :key="f.id">{{f.path}} · {{f.size}} 字节</p><p class="notice">仅复制独立文档附件和技术属性。物料、BOM、装配引用、审批和 CAD 核验结果需分别建立；来源资料保持原样。</p><button class="primary" :disabled="pending" @click="commit">{{pending?'正在创建…':'确认创建新文档草稿'}}</button></div></section></template>
<style scoped>
.copy-panel{padding:18px;margin:16px 0;min-width:0}.copy-panel p{overflow-wrap:anywhere}.copy-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:16px 0}.copy-panel .panel-heading,.copy-panel .actions{gap:12px;flex-wrap:wrap}.copy-review{border-top:1px solid #dce5ef;margin-top:18px;padding-top:14px}
</style>
