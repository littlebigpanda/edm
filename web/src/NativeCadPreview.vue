<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
import PdfView from './PdfView.vue';
import ProductionDrawingGuard from './ProductionDrawingGuard.vue';
const props=defineProps<{id:string,api:any,editable?:boolean,baseline?:string,rework?:string,production?:boolean,documentId?:string,iterationId?:string}>();
const emit=defineEmits(['create']);
const items=ref<any[]>([]),selected=ref(''),error=ref(''),pending=ref(false);let active=true,generation=0;
const current=computed(()=>items.value.find(row=>row.id===selected.value));
const previewContext=computed(()=>({attachment:props.id,...props.baseline?{baseline:props.baseline}:{},...props.rework?{rework:props.rework}:{},cad_task:selected.value}));
const query=computed(()=>new URLSearchParams({...props.baseline?{baseline:props.baseline}:{},...props.rework?{rework:props.rework}:{}}).toString());
const url=computed(()=>current.value?'/api/engineering/cad-tasks/'+current.value.id+'/preview'+(query.value?'?'+query.value:''):'');
async function load(){const stamp=++generation;items.value=[];selected.value='';error.value='';pending.value=true;try{const response=await props.api('engineering/cad-candidates?'+new URLSearchParams({attachment_id:props.id,...props.baseline?{baseline:props.baseline}:{},...props.rework?{rework:props.rework}:{}}));if(!active||stamp!==generation)return;items.value=response.items;selected.value=response.items[0]?.id||''}catch(e:any){if(active&&stamp===generation)error.value=e.message}finally{if(active&&stamp===generation)pending.value=false}}
watch(()=>[props.id,props.baseline,props.rework],load);onMounted(load);onBeforeUnmount(()=>{active=false;generation++;items.value=[]});
</script>
<template><div class="native-cad-preview"><div class="viewer-tools"><strong>原生 CAD 的已核验 PDF 预览</strong><select v-if="items.length" v-model="selected" :disabled="pending"><option v-for="row in items" :value="row.id">{{row.configuration}} · {{row.verification.created_at}}</option></select><button :disabled="pending" @click="load">刷新核验状态</button></div><p v-if="error" class="error">{{error}}</p><ProductionDrawingGuard v-if="current" :key="url" :api="api" :production="!!production" :document-id="documentId||''" :iteration-id="iterationId||''" :context="previewContext" :fixed="!!baseline" @refresh="load"><PdfView :key="url" :id="current.id" :url="url"/><div class="viewer-caption">固定配置 {{current.configuration}} · {{current.verification.evidence}}<small>源 {{current.source_hash}} · 预览 {{current.output_hash}}</small></div></ProductionDrawingGuard><div v-else class="empty"><h3>{{pending?'正在核对源版本与核验记录':'此文件版本尚无已核验的原生 CAD 预览'}}</h3><p>可查阅本迭代已发布的配套 PDF / STEP。原生转换需由安装合法 CAD 的 Windows 节点处理，再由独立审核人对照确认。</p><button v-if="editable&&!baseline" :disabled="pending" @click="emit('create')">为此文件创建 CAD 候选任务</button></div></div></template>
