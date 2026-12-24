<script setup lang="ts">
import {computed,ref,watch,onMounted,onBeforeUnmount} from 'vue';
import CadVisualCompare from './CadVisualCompare.vue';
import PdfCompare from './PdfCompare.vue';

type Choice={id:string;label:string;created_at:string};
const props=defineProps<{documentId:string;user:any;api:any}>();
const emit=defineEmits(['close']);
const options=ref<Choice[]>([]),page=ref(0),more=ref(false),before=ref(''),after=ref('');
const comparison=ref<any>(null),busy=ref(false),error=ref(''),showSame=ref(false),showPdf=ref(false);
let epoch=0,active=true,controller:AbortController|undefined;
const titles:Record<string,string>={added:'新增',removed:'移除',changed:'变化',unchanged:'相同'};
const fields:Record<string,string>={title:'名称',category:'分类',attribute_template:'属性模板',restored_from:'恢复来源'};
const types:Record<string,string>={native:'原件',pdf:'配套 PDF',step:'配套 STEP',reference:'参考附件'};
const list=computed(()=>comparison.value?.files.filter((f:any)=>showSame.value||f.status!=='unchanged')||[]);
const changes=computed(()=>[...(comparison.value?.metadata||[]).map((row:any)=>({...row,label:fields[row.key]||row.key})),
                            ...(comparison.value?.attributes||[])]);
const pdfs=computed(()=>[...(comparison.value?.before.pdfs||[]),...(comparison.value?.after.pdfs||[])]);
const when=(v:string)=>new Date(v).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
const value=(v:any)=>v==null?'—':typeof v==='object'?JSON.stringify(v,null,2):typeof v==='boolean'?v?'是':'否':String(v);
function discard(){
 epoch++;controller?.abort();busy.value=false;error.value='';comparison.value=null;showSame.value=false;showPdf.value=false
}
function reset(){discard();options.value=[];page.value=0;more.value=false;before.value='';after.value=''}
function fail(message:string){reset();error.value=message||'对比失败，请重新载入版本'}
function swap(){const id=before.value;before.value=after.value;after.value=id}
async function loadOptions(n:number){
 if(!active||busy.value)return;
 if(n===1)reset();else discard();
 const ticket=epoch;busy.value=true;controller=new AbortController();
 try{
  const data=await props.api('documents/'+props.documentId+'/comparison-options?kind=iterations&page='+n,undefined,undefined,controller.signal);
  if(!active||ticket!==epoch)return;
  if(data.page!==n||!Array.isArray(data.items)||data.items.some((row:Choice)=>!row.id||!row.label))throw Error('返回的版本选项不完整');
  const combined=[...options.value,...data.items];
  if(new Set(combined.map(r=>r.id)).size!==combined.length)throw Error('版本列表已变化，请重新载入');
  options.value=combined;page.value=n;more.value=data.more;
  if(n===1){before.value=data.items[1]?.id||'';after.value=data.items[0]?.id||''}
 }catch(e:any){if(active&&ticket===epoch)fail(e.message)}
 finally{if(active&&ticket===epoch)busy.value=false}
}
async function compare(){
 if(!active||busy.value||!before.value||!after.value||before.value===after.value)return;
 discard();const ticket=epoch;busy.value=true;controller=new AbortController();
 const params=new URLSearchParams({before:before.value,after:after.value});
 try{
  const data=await props.api('documents/'+props.documentId+'/iteration-comparison?'+params,undefined,undefined,controller.signal);
  if(!active||ticket!==epoch)return;
  if(data.before?.id!==before.value||data.after?.id!==after.value)throw Error('版本已变化，请重新选择');
  comparison.value=data
 }catch(e:any){if(active&&ticket===epoch)fail(e.message)}
 finally{if(active&&ticket===epoch)busy.value=false}
}
watch([before,after],discard,{flush:'sync'});
watch(()=>[props.documentId,props.user.id,props.user.role,props.user.role_generation],()=>{reset();void loadOptions(1)},{flush:'sync'});
onMounted(()=>{void loadOptions(1)});
onBeforeUnmount(()=>{active=false;reset()});
</script>

<template>
 <section class="compare-versions" aria-label="历史迭代对比">
  <div class="heading"><h3>版本对比</h3><button @click="emit('close')">关闭版本对比</button></div>
  <div v-if="options.length>=2" class="pick-pair">
   <label>基准版本<select v-model="before" :disabled="busy">
    <option v-for="o in options" :value="o.id" :key="o.id">{{o.label}} · {{when(o.created_at)}}</option>
   </select></label>
   <button :disabled="busy" aria-label="交换基准与对比版本" @click="swap">⇄</button>
   <label>对比版本<select v-model="after" :disabled="busy">
    <option v-for="o in options" :value="o.id" :key="o.id">{{o.label}} · {{when(o.created_at)}}</option>
   </select></label>
   <button class="primary" :disabled="busy||before===after" @click="compare">查看差异</button>
  </div>
  <button v-if="more" :disabled="busy" @click="loadOptions(page+1)">载入更早的版本</button>
  <p v-if="busy" role="status">正在核对版本和权限…</p>
  <div v-else-if="error"><p class="error" role="alert">{{error}}</p><button @click="loadOptions(1)">重新载入版本</button></div>
  <p v-else-if="options.length<2" class="muted">当前没有第二个可对比的迭代。</p>
  <p v-else-if="before===after" class="muted">请选择两个不同的迭代。</p>
  <div v-if="comparison" class="version-report">
   <div class="version-pair">
    <div v-for="v in [comparison.before,comparison.after]" :key="v.id">
     <strong>{{v.label}} · {{v.author}}</strong><small>{{when(v.created_at)}}</small><p>{{v.reason}}</p>
    </div>
   </div>
   <CadVisualCompare v-if="comparison.before.cad?.length&&comparison.after.cad?.length" :api="api" :comparison="comparison" :document-id="documentId"/>
   <div class="diff-title">
    <h4>文件变化</h4>
    <button v-if="comparison.before.pdfs.length&&comparison.after.pdfs.length&&!showPdf" @click="showPdf=true">对照这两版 PDF</button>
   </div>
   <PdfCompare v-if="showPdf" :files="pdfs" :initial="comparison.after.pdfs[0].id" :initial-left="comparison.before.pdfs[0].id" @close="showPdf=false"/>
   <div class="diff-counts">
    <span v-for="(count,k) in comparison.file_counts" :key="String(k)">{{titles[k]}} {{count}}</span>
    <label class="checkbox"><input type="checkbox" v-model="showSame">显示相同文件</label>
   </div>
   <p class="muted">按原相对路径核对内容摘要、文件角色和配套说明。路径不同的附件分别计为移除和新增。</p>
   <details v-for="file in list" class="file-change" :key="file.path">
    <summary><b :class="file.status">{{titles[file.status]}}</b> {{file.path}}</summary>
    <div class="version-pair">
     <div v-for="(item,n) in [file.before,file.after]" :key="n">
      <strong>{{n?comparison.after.label:comparison.before.label}}</strong>
      <template v-if="item">
       <p>{{types[item.role]||item.role}} · {{item.size}} 字节</p>
       <p v-if="item.pairing_note">{{item.pairing_note}}</p><code>SHA-256 {{item.sha256}}</code>
      </template><p v-else>无此路径</p>
     </div>
    </div>
   </details>
   <h4>名称、分类与技术属性</h4>
   <p v-if="!changes.length" class="muted">上述字段及模板没有变化。</p>
   <div v-for="row in changes" :key="row.key+row.label" class="attribute-change">
    <strong>{{row.label}}</strong>
    <span>{{comparison.before.label}} · {{value(row.before)}}</span>
    <span>{{comparison.after.label}} · {{value(row.after)}}</span>
   </div>
  </div>
 </section>
</template>
<style scoped>
.compare-versions{padding:18px;background:#fafcfd;border-bottom:1px solid #d3e0e6;overflow-wrap:anywhere}
.heading,.diff-title{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin:0 0 14px}
.heading h3,.diff-title h4{margin:0}
.pick-pair{display:grid;gap:12px;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr) auto;align-items:end;margin-bottom:12px}
.pick-pair label,.checkbox{margin:0;min-width:0}
.pick-pair button,.pick-pair select{height:39px;font-size:13px}
.pick-pair select{width:100%;padding:5px 9px}
.version-report{border-top:1px solid #e1eaee;padding-top:12px}
.version-pair,.attribute-change{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin-bottom:12px}
.version-pair>div{border:1px solid #e0eaef;border-radius:7px;padding:12px;background:white}
.version-pair small{display:block;font-size:12px;color:#59737c;margin-top:4px}
.version-pair p{margin:4px 0;font-size:13px;white-space:pre-wrap}
.file-change{border-bottom:1px solid #e2ecef}
.file-change summary{line-height:1.6;padding:9px 0;font-size:13px}
.file-change b{color:#395d70;margin-inline:5px}
.file-change b.removed{color:#a53e2b}.file-change b.added{color:#0a7060}
.attribute-change{grid-template-columns:minmax(120px,1fr) 2fr 2fr;font-size:13px;background:white;padding:10px;white-space:pre-wrap}
.diff-counts{align-items:center;flex-wrap:wrap}
@media(max-width:760px){.compare-versions{padding:12px}.pick-pair{grid-template-columns:minmax(0,1fr) auto}.pick-pair label:last-of-type{grid-column:1/-1}.version-pair,.attribute-change{grid-template-columns:minmax(0,1fr)}}
</style>
