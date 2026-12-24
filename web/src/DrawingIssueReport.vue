<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
import PdfView from './PdfView.vue';
import ProductionDrawingGuard from './ProductionDrawingGuard.vue';
const props=defineProps<{api:any,id:string,iterationId:string}>();
const emit=defineEmits(['created','cancel']);
const context=ref<any>(null),busy=ref(false),error=ref('');
const title=ref(''),description=ref(''),priority=ref('NORMAL'),assignee=ref(''),due=ref(''),key=ref(crypto.randomUUID());
const templateId=ref(''),templatePreview=ref<any>(null),appliedTemplate=ref<any>(null),templateNotice=ref('');
function resetTemplate(){templateId.value='';templatePreview.value=null;appliedTemplate.value=null;templateNotice.value=''}
async function previewTemplate(){
 if(busy.value||!context.value||!templateId.value)return;
 const chosen=context.value.templates?.find((row:any)=>String(row.id)===templateId.value);if(!chosen)return;
 const ticket=generation;busy.value=true;error.value='';templatePreview.value=null;
 try{const value=await props.api('documents/'+props.id+'/issue-templates/'+chosen.id+'?version='+chosen.version);
  if(!active||ticket!==generation)return;
  if(value.document_id!==props.id||value.iteration_id!==props.iterationId||value.release_id!==context.value?.release_id||value.template?.id!==chosen.id||value.template?.version!==chosen.version)throw Error('图纸或模板已变化，请重新核对');
  templatePreview.value=value;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)busy.value=false}
}
function applyTemplate(){
 if(busy.value||!templatePreview.value||!context.value)return;
 const value=templatePreview.value,fields=value.fields;
 if(value.document_id!==props.id||value.iteration_id!==props.iterationId||value.release_id!==context.value.release_id||String(value.template.id)!==templateId.value){templatePreview.value=null;return}
 title.value=fields.title;description.value=fields.description;priority.value=fields.priority;due.value=fields.due_date||'';
 const eligible=context.value.assignees.some((row:any)=>row.id===fields.assignee_id);
 assignee.value=eligible?String(fields.assignee_id):'';
 templateNotice.value=value.assignee_unavailable?'模板默认负责人已无权处理此图纸，请重新选择。':!fields.assignee_id?'请按本次情况选择负责人。':'';
 appliedTemplate.value=value.template;templatePreview.value=null;key.value=crypto.randomUUID();
}
const locating=ref(false),pdfId=ref(''),point=ref<any>(null);
const pdf=computed(()=>context.value?.pdf_files?.find((file:any)=>file.id===pdfId.value));
const markers=computed(()=>point.value?[{...point.value,id:'new-issue',number:1,text:'本次问题位置'}]:[]);
function resetLocation(){locating.value=false;pdfId.value='';point.value=null}
function choosePdf(id:string){pdfId.value=id;point.value=null}
function locate(value:any){if(!busy.value&&locating.value&&pdf.value)point.value={page:value.page,x:value.x,y:value.y}}
let active=true,generation=0;
async function load(){const ticket=++generation;context.value=null;error.value='';busy.value=true;title.value='';description.value='';key.value=crypto.randomUUID();assignee.value='';due.value='';priority.value='NORMAL';
 resetLocation();
 resetTemplate();
 try{const data=await props.api('documents/'+props.id+'/issue-options');if(!active||ticket!==generation)return;
  if(data.document_id!==props.id||data.iteration_id!==props.iterationId)throw Error('正式图纸已变化，请重新打开当前正式版后反馈');
  context.value=data;assignee.value=data.default_assignee_id?String(data.default_assignee_id):'';
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)busy.value=false}
}
async function submit(){if(busy.value||!context.value)return;const ticket=generation;busy.value=true;error.value='';
 try{if(locating.value&&(!pdf.value||!point.value))throw Error('请先在 PDF 上标记问题位置，或明确取消图面定位');
  const placement=locating.value?{attachment_id:pdf.value.id,sha256:pdf.value.sha256,...point.value}:undefined;
  const result=await props.api('drawing-issues',{key:key.value,release_id:context.value.release_id,title:title.value,description:description.value,priority:priority.value,assignee_id:Number(assignee.value),due_date:due.value||null,...placement?{placement}:{}});
  if(active&&ticket===generation){context.value=null;emit('created',result.id)}
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)busy.value=false}
}
watch(()=>[props.id,props.iterationId],load);onMounted(load);onBeforeUnmount(()=>{active=false;generation++;context.value=null;resetTemplate()});
</script>
<template><section class="panel issue-report"><div class="panel-heading"><h3>反馈图纸问题</h3><button :disabled="busy" @click="load">重新核对</button><button :disabled="busy" @click="emit('cancel')">取消</button></div><p v-if="error" class="error">{{error}}</p><p v-if="busy&&!context">正在核对正式版本…</p><form v-if="context" @submit.prevent="submit"><p>反馈依据：{{context.code}} · 正式修订 {{context.revision}}</p><fieldset :disabled="busy"><section v-if="context.templates?.length" class="issue-template-picker"><h4>使用反馈模板</h4><div class="issue-form-row"><label>本资料区模板<select v-model="templateId" @change="templatePreview=null"><option value="">手动填写</option><option v-for="row in context.templates" :key="row.id" :value="String(row.id)">{{row.name}} · v{{row.version}}</option></select></label><button type="button" :disabled="!templateId" @click="previewTemplate">核对模板预填</button></div><div v-if="templatePreview" class="notice"><strong>{{templatePreview.template.name}} · v{{templatePreview.template.version}}</strong><p>标题：{{templatePreview.fields.title||'留空填写'}}</p><p class="issue-text">{{templatePreview.fields.description||'描述留空填写'}}</p><p>优先级：{{templatePreview.fields.priority==='HIGH'?'优先处理':'一般'}} · 期限：{{templatePreview.fields.due_date||'不指定'}}<br>负责人：{{context.assignees.find((row:any)=>row.id===templatePreview.fields.assignee_id)?.name||'本次重新选择'}}</p><p>应用后替换标题、描述、优先级、负责人和期限；图面位置保持当前选择。</p><button type="button" @click="applyTemplate">应用以上预填</button><button type="button" @click="templatePreview=null">保留当前填写</button></div><p v-if="appliedTemplate" class="muted">已采用 {{appliedTemplate.name}} v{{appliedTemplate.version}} 的预填，可继续修改；提交以本表单内容为准。</p><p v-if="templateNotice" class="notice">{{templateNotice}}</p></section><label>问题标题<input v-model="title" maxlength="160" required placeholder="例如：安装孔尺寸标注需要确认"></label><label>问题描述<textarea v-model="description" maxlength="4000" required placeholder="说明位置、现象及需要确认的内容；可写页码、工序或批次号。"></textarea></label><div class="issue-placement-form"><button type="button" v-if="!locating&&(context.pdf_files||[]).length" @click="locating=true;choosePdf(context.pdf_files[0].id)">在 PDF 上定位问题</button><template v-if="locating"><button type="button" @click="resetLocation">取消图面定位，仅提交文字</button><label>反馈 PDF<select :value="pdfId" @change="choosePdf(($event.target as HTMLSelectElement).value)"><option v-for="file in context.pdf_files" :key="file.id" :value="file.id">{{file.path}}</option></select></label><p class="notice">点击图面中的问题位置。标记固定于本次附件和页码，不随新版本移动。</p><p v-if="point">已标记第 {{point.page}} 页，可再次点击调整。</p><ProductionDrawingGuard v-if="pdf" :api="api" production :document-id="id" :iteration-id="iterationId" :context="{attachment:pdf.id}" @invalid="point=null"><PdfView :key="pdf.id" :id="pdf.id" :marking="!busy" :markers="markers" @point="locate"/></ProductionDrawingGuard></template></div><div class="issue-form-row"><label>负责人<select v-model="assignee" required><option value="">请选择已有权限的处理人</option><option v-for="person in context.assignees" :key="person.id" :value="String(person.id)">{{person.name}}</option></select></label><label>处理期限<input v-model="due" type="date"></label><label>优先级<select v-model="priority"><option value="NORMAL">一般</option><option value="HIGH">优先处理</option></select></label></div><p v-if="!context.assignees.length" class="error">暂无有权处理此图纸的人员，请联系文控维护权限。</p><p class="muted">问题单固定本次正式版本，后续处理可追溯。提交问题不会自动停用、修改或重新发布图纸。</p><button class="primary" :disabled="!assignee||(locating&&(!pdf||!point))">{{busy?'正在提交…':'提交问题'}}</button></fieldset></form><button v-else-if="!busy" @click="load">重新核对</button></section></template>
