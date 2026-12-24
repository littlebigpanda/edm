<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
import ProductionDrawingGuard from './ProductionDrawingGuard.vue';
import DrawingLinkCard from './DrawingLinkCard.vue';
import DrawingIssueReport from './DrawingIssueReport.vue';
import PdfView from './PdfView.vue';
import OfficeTextPreview from './OfficeTextPreview.vue';
import ModelView from './ModelView.vue';
import DrawingView from './DrawingView.vue';
import NativeCadPreview from './NativeCadPreview.vue';
const props=defineProps<{api:any,id:string,canReport?:boolean}>();
const emit=defineEmits(['close','issue']);
const drawing=ref<any>(null),selected=ref(''),busy=ref(false),error=ref(''),showLink=ref(false),showIssue=ref(false);
const file=computed(()=>drawing.value?.files.find((row:any)=>row.id===selected.value));
let active=true,generation=0;
async function load(){const ticket=++generation;drawing.value=null;selected.value='';error.value='';showLink.value=false;showIssue.value=false;busy.value=true;
 try{const value=await props.api('documents/'+props.id+'/current-formal');if(!active||ticket!==generation)return;
  if(value.id!==props.id||!value.iteration_id||!Array.isArray(value.files))throw Error('未能确认此图纸的正式版，请重新核对');
  drawing.value=value;selected.value=value.files.find((row:any)=>row.name.toLowerCase().endsWith('.pdf'))?.id||value.files[0]?.id||'';
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
watch(()=>props.id,load);onMounted(load);onBeforeUnmount(()=>{active=false;generation++;drawing.value=null});
</script>
<template><section class="current-drawing"><div class="actions"><button @click="emit('close')">← 返回文档库</button><button :disabled="busy" @click="load">重新查阅正式版</button></div><section v-if="busy||error" class="panel"><h2>{{busy?'正在查阅正式图纸':'当前无法查阅图纸'}}</h2><p v-if="error" class="error" role="alert">{{error}}</p><p v-if="!busy">请确认登录账号、访问权限及正式发布状态；此入口不会改为显示草稿或旧版。</p></section><ProductionDrawingGuard v-if="drawing" :api="api" production :document-id="drawing.id" :iteration-id="drawing.iteration_id" @refresh="load" @invalid="showLink=false;showIssue=false"><div class="page-title"><div><div class="eyebrow">{{drawing.namespace}} / {{drawing.code}}</div><h1>{{drawing.title}}</h1><p>正式修订 {{drawing.revision}} · 发布于 {{new Date(drawing.released_at).toLocaleString('zh-CN')}}</p></div><button v-if="canReport!==false" @click="showIssue=!showIssue">反馈图纸问题</button><button @click="showLink=!showLink">查图链接 / 二维码</button></div><DrawingIssueReport v-if="showIssue" :key="drawing.iteration_id" :api="api" :id="drawing.id" :iteration-id="drawing.iteration_id" @created="showIssue=false;emit('issue',$event)" @cancel="showIssue=false"/><DrawingLinkCard v-if="showLink" :key="drawing.id" :api="api" :id="drawing.id"/><div class="panel"><label>正式附件<select v-model="selected"><option v-for="row in drawing.files" :key="row.id" :value="row.id">{{row.path}}</option></select></label><template v-if="file"><p>{{file.path}}<small>{{file.sha256}}</small></p><a v-if="file.download_allowed" class="button" :href="'/api/files/'+file.id+'/download'">下载当前所选文件</a><PdfView :api="api" v-if="/\.pdf$/i.test(file.name)" :key="file.id" :id="file.id"/><OfficeTextPreview v-else-if="/\.(docx|xlsx|pptx|txt|csv)$/i.test(file.name)" :key="file.id" :id="file.id" :iteration-id="drawing.iteration_id" :api="api"/><div v-else-if="/\.(png|jpe?g|webp)$/i.test(file.name)" class="image-preview"><img :src="'/api/files/'+file.id+'/preview'" :alt="file.name"></div><DrawingView v-else-if="/\.dxf$/i.test(file.name)" :key="file.id" :id="file.id" :api="api" :editable="false"/><NativeCadPreview v-else-if="/\.(dwg|sldprt|sldasm|slddrw)$/i.test(file.name)" :key="file.id" :id="file.id" :api="api" production :document-id="drawing.id" :iteration-id="drawing.iteration_id"/><ModelView v-else-if="file.preview?.status==='SUCCESS'" :key="file.id" :id="file.id" :tree="file.preview.tree"/><p v-else class="muted">此附件暂无可用网页预览，请选择配套 PDF 或按权限下载。</p></template><p v-else>此正式版没有可显示的附件。</p></div><p class="muted">该页面始终查阅当前正式版；固定批次或返工配套请从制造记录进入。</p></ProductionDrawingGuard></section></template>
