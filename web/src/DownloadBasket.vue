<script setup lang="ts">
import {ref,computed,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{entries:any[],api:(path:string,data?:any)=>Promise<any>,download:(path:string,name:string,data?:any)=>Promise<any>,pdfOnly?:boolean}>();
const emit=defineEmits(['remove','clear','watch']);
const mode=ref(props.pdfOnly?'pdf':'all'),review=ref<any>(null),error=ref(''),notice=ref(''),pending=ref(false),downloading=ref(false),confirmed=ref(false);
const signature=computed(()=>JSON.stringify({mode:mode.value,items:props.entries.map(row=>({document_id:row.document_id,iteration_id:row.iteration_id}))}));
let generation=0,active=true;
function invalidate(){generation++;review.value=null;confirmed.value=false;pending.value=false;error.value='';notice.value=''}
watch(signature,invalidate,{flush:'sync'});
async function inspect(){
 if(pending.value||downloading.value||!props.entries.length)return;
 invalidate();const ticket=generation,request=signature.value;pending.value=true;
 try{const result=await props.api('document-bundles/preview',JSON.parse(request));if(active&&ticket===generation&&request===signature.value)review.value=result}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)pending.value=false}
}
async function save(){
 if(!review.value||!confirmed.value||downloading.value)return;
 const token=review.value.token;downloading.value=true;error.value='';notice.value='';
 try{await props.download('document-bundles/download','EDM-documents.zip',{token});if(active)notice.value='下载已交给浏览器，请检查下载目录。'}
 catch(e:any){if(active){review.value=null;confirmed.value=false;error.value=e.message}}
 finally{if(active)downloading.value=false}
}
const bytes=(value:number)=>(value/1024/1024).toFixed(2)+' MiB';
const labels:Record<string,string>={HISTORICAL:'历史迭代',PENDING_REVIEW:'待审核',APPROVAL:'待批准',DRAFT:'草稿',REVIEW:'审核中',APPROVED:'已批准待发布',RELEASED:'已发布',SUPERSEDED:'已替代',VOID:'已作废'};
onBeforeUnmount(()=>{active=false;invalidate()});
</script>
<template><section v-if="entries.length" class="panel download-basket" aria-label="下载清单">
 <div class="panel-heading"><h3>下载清单 · {{entries.length}} 个固定版本</h3><button :disabled="downloading" @click="emit('clear')">清空清单</button></div>
 <p class="muted">清单保留跨页选择，退出账号后清空。每次最多 50 个版本、200 个附件、250 MiB。装配交付请使用工程发布包，以保留已核验的引用关系。</p>
 <details><summary>查看 / 移除已选版本</summary><div v-for="row in entries" :key="row.iteration_id" class="action-row"><span>{{row.namespace}} / {{row.code}} · {{row.title}} · {{row.version}}</span><button :disabled="downloading" @click="emit('remove',row.iteration_id)">移除</button></div></details>
 <button :disabled="pending||downloading" @click="emit('watch')">关注清单中图纸的后续版本</button>
 <div class="basket-download-controls"><label>下载内容<select v-model="mode" :disabled="downloading"><option v-if="!pdfOnly" value="all">所选版本全部原件与附件</option><option value="pdf">所选版本 PDF 原件</option></select></label><button :disabled="pending||downloading" @click="inspect">{{pending?'正在核对…':'核对版本与附件'}}</button></div>
 <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
 <div v-if="review" class="bundle-review"><p><strong>{{review.items.length}} 个版本 · {{review.file_count}} 个附件 · {{bytes(review.total_bytes)}}</strong> · 核对结果 15 分钟内有效</p>
  <div v-for="row in review.items" :key="row.iteration_id"><strong>{{row.namespace}} / {{row.code}} · {{row.title}} · {{row.revision}}.{{row.iteration}} · {{labels[row.status]||row.status}}</strong><ul><li v-for="file in row.files" :key="file.id">{{file.path}} · {{bytes(file.size)}}</li></ul></div>
  <p class="muted">包内附版本清单与原件校验值。PDF 保留原内容；需要受控水印、签收和回收时，请使用“协同 / 分发”。</p>
  <label class="checkbox"><input v-model="confirmed" type="checkbox" :disabled="downloading">已核对全部版本与附件，包含的草稿、历史版或作废版不得作为现行生产依据。</label>
  <button class="primary" :disabled="!confirmed||downloading" @click="save">{{downloading?'正在生成并下载…':'确认并下载 ZIP'}}</button>
 </div>
</section></template>
<style scoped>
.download-basket{margin-bottom:20px;padding:24px;min-width:0;overflow:visible;overflow-wrap:anywhere}
.download-basket .panel-heading{padding:0 0 16px;margin-bottom:16px;flex-wrap:wrap;align-items:center}
.download-basket .panel-heading h3{margin:0;min-width:0}
.download-basket details{margin:16px 0}
.download-basket summary{cursor:pointer;font-weight:600}
.download-basket .action-row{justify-content:space-between;gap:12px;padding:10px 0}
.download-basket .action-row span{flex:1 1 240px;min-width:0}
.download-basket .action-row span,.bundle-review li{overflow-wrap:anywhere}
.download-basket button,.download-basket select{min-height:40px;line-height:20px;font-size:14px;padding:9px 14px;max-width:100%;white-space:normal;overflow-wrap:anywhere}
.basket-download-controls{display:flex;align-items:flex-end;flex-wrap:wrap;gap:12px;margin:20px 0 0}
.basket-download-controls>label{flex:0 1 300px;min-width:0;margin:0}
.basket-download-controls select{width:100%}
.basket-download-controls>button{align-self:flex-end}
.download-basket>p[role]{margin-top:16px}
.bundle-review{border-top:1px solid #dbe4ed;margin-top:20px;padding-top:16px}
.bundle-review>div{padding:12px 0;border-bottom:1px solid #e9eef3}
.bundle-review ul{margin:8px 0;padding-left:22px}
.bundle-review .checkbox{align-items:flex-start;line-height:1.6;gap:10px}
.bundle-review .checkbox input{flex-shrink:0;margin-top:3px}
.bundle-review .primary{margin-top:12px}
@media(max-width:760px){.download-basket{padding:16px}.basket-download-controls>label{flex:1 1 240px}}
</style>
