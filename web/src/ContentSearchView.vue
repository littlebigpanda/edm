<script setup lang="ts">
import {computed,ref,watch,onBeforeUnmount,nextTick} from 'vue';
import OfficeTextPreview from './OfficeTextPreview.vue';
import PdfView from './PdfView.vue';
import ProductionDrawingGuard from './ProductionDrawingGuard.vue';
const props=defineProps<{api:any;user:any;boot:any;libraryQuery?:string}>();
const emit=defineEmits(['library']);
const term=ref(''),scope=ref(''),format=ref('all'),basis=ref(props.user.role==='production'?'released':'active');
const page=ref(1),data=ref<any>(null),preview=ref<any>(null),pending=ref(false),error=ref('');
const linked=ref(false),filters=ref(''),viewer=ref<HTMLDialogElement>(),results=ref<HTMLElement>();
let generation=0,active=true;
const status:Record<string,string>={READY:'已索引',NO_TEXT:'未提取到文字',PROCESSING:'后台正在提取',PENDING:'等待后台建立索引',LIMIT:'超过本机文字提取限额',ENCRYPTED:'文件已加密或采用加密容器',FAILED:'文字提取失败',UNSUPPORTED:'不支持的结构、编码或宏内容'};
const matchIndex=computed(()=>data.value?.items?.indexOf(preview.value)??-1);
const ordinal=computed(()=>(page.value-1)*25+matchIndex.value+1);
function reset(){generation++;data.value=null;preview.value=null;error.value='';pending.value=false;page.value=1}
function link(query=''){
 const params=new URLSearchParams(query);
 linked.value=!!query;scope.value=params.get('scope')||'';
 basis.value=props.user.role==='production'?'released':params.get('basis')||'active';
 for(const key of ['q','format']){
  if(params.get(key))params.set('document_'+key,params.get(key)!);
  params.delete(key)
 }
 params.delete('sort');params.delete('page');
 filters.value=params.toString();
 reset()
}
watch(()=>props.libraryQuery,value=>link(value),{immediate:true});
watch(()=>[props.user.id,props.user.role,props.user.role_generation,term.value,scope.value,basis.value,format.value],reset,{flush:'sync'});
watch(()=>props.user.role,role=>{if(role==='production')basis.value='released'},{flush:'sync'});
function location(row:any){
 const loc=row.location;
 if(loc?.kind==='paragraph')return '正文第 '+loc.paragraph+' 段';
 if(loc?.kind==='cell')return loc.sheet+' · '+loc.cell;
 if(loc?.kind==='slide')return '第 '+loc.slide+' 张幻灯片 · 第 '+loc.paragraph+' 段';
 if(loc?.kind==='line')return '第 '+loc.line+' 行';
 if(loc?.kind==='csv')return '第 '+loc.record+' 条记录 · 第 '+loc.column+' 列（起始行 '+loc.line+'）';
 return '第 '+row.page+' 页'
}
function hitKey(row:any){return row.attachment_id+':'+JSON.stringify(row.location||row.page)}
const positive=(n:any)=>Number.isSafeInteger(n)&&n>0;
function validHit(row:any){
 if(!row||!['pdf','docx','xlsx','txt','csv','pptx'].includes(row.file_type)||typeof row.snippet!=='string'||typeof row.can_download!=='boolean'||
  !['attachment_id','iteration_id','document_id'].every(key=>typeof row[key]==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(row[key])))return false;
 const loc=row.location;if(!loc)return false;
 if(row.highlight!==undefined&&(!Array.isArray(row.highlight)||row.highlight.length!==3||
    !row.highlight.every((v:any)=>typeof v==='string')||row.highlight.join('')!==row.snippet))return false;
 if(row.position!==undefined&&(!Number.isSafeInteger(row.position)||row.position<0))return false;
 if(row.file_type==='pdf')return loc.kind==='page'&&positive(row.page)&&loc.page===row.page;
 if(row.file_type==='docx')return loc.kind==='paragraph'&&positive(loc.paragraph);
 if(row.file_type==='pptx')return loc.kind==='slide'&&positive(loc.slide)&&positive(loc.paragraph);
 if(row.file_type==='txt')return loc.kind==='line'&&positive(loc.line);
 if(row.file_type==='csv')return loc.kind==='csv'&&positive(loc.line)&&positive(loc.record)&&positive(loc.column);
 return loc.kind==='cell'&&typeof loc.sheet==='string'&&typeof loc.cell==='string'&&/^[A-Z]{1,3}[1-9][0-9]{0,6}$/.test(loc.cell)
}
async function search(next=1,fromViewer=0){
 const ticket=++generation;data.value=null;preview.value=null;error.value='';pending.value=true;
 const params=new URLSearchParams(linked.value?filters.value:'');
 params.set('q',term.value);params.set('format',format.value);params.set('basis',basis.value);params.set('page',String(next));
 if(scope.value)params.set('scope',scope.value);
 try{
  const response=await props.api('documents/content-search?'+params);
  if(!active||ticket!==generation)return;
  if(!Array.isArray(response.items)||!response.items.every(validHit)||!Array.isArray(response.coverage)||
   !Number.isSafeInteger(response.total)||response.total<0||!positive(response.page)||response.page!==next||
   (props.user.role==='production'&&response.basis!=='released'))throw Error('正文检索响应无效，请重新查询');
  if(next>1&&!response.items.length){
   if(!fromViewer){await search(1);return}
   throw Error('原有匹配项发生了变化，请重新查询')
  }
  data.value=response;page.value=response.page;
  if(fromViewer){preview.value=response.items[fromViewer>0?0:response.items.length-1]}
  else if(next>1)await nextTick(()=>results.value?.scrollIntoView({block:'start'}))
 }catch(e:any){if(active&&ticket===generation){data.value=null;error.value=e.message}}
 finally{if(active&&ticket===generation)pending.value=false}
}
function adjacent(step:number){
 if(pending.value||matchIndex.value<0)return;
 const next=matchIndex.value+step;
 if(next>=0&&next<data.value.items.length)preview.value=data.value.items[next];
 else if(ordinal.value+step>0&&ordinal.value+step<=data.value.total)void search(page.value+step,step)
}
function invalid(){
 reset();error.value='资料版本、索引或访问权限已变化，请重新查询。';
 void nextTick(()=>results.value?.scrollIntoView({block:'start'}))
}
watch(preview,async row=>{
 if(!row){viewer.value?.close();return}
 await nextTick();
 if(!active||!viewer.value||row!==preview.value)return;
 if(!viewer.value.open)viewer.value.showModal();
 viewer.value.scrollTop=0
});
onBeforeUnmount(()=>{active=false;viewer.value?.close();reset()});
</script>

<template>
 <div class="page-title"><div><h1>文档正文检索</h1>
  <p>按页、段落、单元格或行，定位到有预览权限的固定版本。</p>
 </div><button v-if="libraryQuery" @click="emit('library')">返回文档库</button></div>
 <section ref="results" class="panel content-search-panel">
  <div v-if="linked" class="content-constraint">沿用文档库已查询的条件，按当前权限重新筛选全部匹配文档。
   <button @click="link()">解除文档库筛选</button>
  </div>
  <form class="filters" @submit.prevent="search()">
   <input v-model="term" required minlength="2" maxlength="100" aria-label="正文检索词" placeholder="输入至少两个字符">
   <select v-model="scope" aria-label="资料区" :disabled="linked">
    <option value="">全部授权资料区</option><option v-for="s in boot.scopes" :value="s.id" :key="s.id">{{s.name}}</option>
   </select>
   <select v-model="format" aria-label="文件格式">
    <option value="all">全部正文格式</option><option value="pdf">PDF</option>
    <option value="docx">Word（DOCX）</option><option value="xlsx">Excel（XLSX）</option>
    <option value="pptx">PowerPoint（PPTX）</option><option value="txt">文本（TXT）</option><option value="csv">逗号分隔（CSV）</option>
   </select>
   <select v-model="basis" aria-label="版本依据" :disabled="linked||user.role==='production'"><option value="active">工作版本</option><option value="released">当前正式版</option></select>
   <button class="primary" :disabled="pending">{{pending?'正在查询…':'检索正文'}}</button>
  </form>
  <details class="search-notes"><summary>检索范围和格式限制</summary>
   <p>PDF 按页查询。启用本地 OCR 后，扫描图可按页识别，识别文字请回到原图核对。</p>
   <p>Word 读取正文和表格。Excel 读取保存的单元格值，包括隐藏内容，不计算公式。PPTX 提取非隐藏幻灯片的文字和表格，不读取备注、母版及嵌入对象。</p>
   <p>TXT 按行，CSV 按逗号分隔的记录和列读取，支持 UTF-8 和带字节顺序标记的 UTF-16。旧版 DOC、XLS、PPT 和宏文件不在本次范围内。</p>
  </details>
  <p v-if="error" role="alert" class="error notice">{{error}}</p>
  <template v-if="data">
   <div class="search-count"><strong>{{data.total}} 个匹配位置 · 已核对 {{data.coverage_total??data.coverage.length}} 份文件</strong>
    <span v-if="data.total">第 {{page}} / {{Math.ceil(data.total/25)}} 页</span>
   </div>
   <p v-if="data.incomplete" class="notice">部分文件尚未完成文字检索或有跳过内容。请展开文件状态查看详情。</p>
   <p v-if="data.coverage_counts?.NO_TEXT" class="notice">{{data.coverage_counts.NO_TEXT}} 份文件未提取到文字，请核对原件。</p>
   <details class="search-coverage"><summary>文件检索状态（最多显示 100 份明细）</summary>
    <p v-if="data.coverage_counts"><span v-for="(count,key) in data.coverage_counts" :key="key">{{status[String(key)]||key}} {{count}}　</span></p>
    <p v-for="row in data.coverage" :key="row.attachment_id">{{row.code}} / {{row.name}} · {{status[row.status]||'状态待核对'}}
     <span v-if="row.ocr_pages"> · 已识别 {{row.ocr_pages}} 页</span>
     <span v-if="row.omissions?.ocr_remaining"> · 还有 {{row.omissions.ocr_remaining}} 页排队中</span>
     <span v-if="row.omissions?.ocr_failed"> · {{row.omissions.ocr_failed}} 页未完成</span>
     <span v-if="row.omissions?.ocr_blank"> · {{row.omissions.ocr_blank}} 页未找到文字</span>
     <span v-if="row.omissions?.formula_cells_skipped"> · {{row.omissions.formula_cells_skipped}} 个公式单元格未检索</span>
     <span v-if="row.omissions?.hidden_slides_skipped"> · 跳过 {{row.omissions.hidden_slides_skipped}} 张隐藏幻灯片</span>
     <span v-if="row.omissions?.slides_without_text"> · {{row.omissions.slides_without_text}} 张幻灯片未提取到文字</span>
    </p>
   </details>
   <article v-for="row in data.items" :key="hitKey(row)" class="content-hit">
    <div><strong>{{row.code}} · {{row.title}}</strong>
     <p class="muted">{{row.revision}}.{{row.iteration}} · {{row.name}} · {{location(row)}} {{row.location?.ocr?'（OCR 识别）':''}}</p>
     <p class="snippet"><template v-if="row.highlight">{{row.highlight[0]}}<mark>{{row.highlight[1]}}</mark>{{row.highlight[2]}}</template><template v-else>{{row.snippet}}</template></p>
    </div>
    <div class="hit-actions">
     <button @click="preview=row">{{row.file_type==='pdf'?'查看匹配页':'预览固定版本正文'}}</button>
     <template v-if="row.file_type!=='pdf'">
      <a v-if="row.can_download" class="button" :href="'/api/files/'+row.attachment_id+'/download'">下载此版本原件</a>
      <span v-else class="muted">当前没有原件下载权限</span>
     </template>
    </div>
   </article>
   <p v-if="!data.items.length" class="muted">已检索部分没有匹配位置。</p>
   <div class="pagination">
    <button :disabled="pending||page<=1" @click="search(page-1)">上一页</button>
    <span>第 {{page}} 页</span><button :disabled="pending||page*25>=data.total" @click="search(page+1)">下一页</button>
   </div>
  </template>
 </section>

 <dialog ref="viewer" class="text-result-viewer" aria-label="正文匹配预览" @cancel.prevent="preview=null" @click.self="preview=null">
  <section v-if="preview&&data">
   <header class="match-tools">
    <strong>匹配 {{ordinal}} / {{data.total}}</strong>
    <button :disabled="ordinal<=1" @click="adjacent(-1)">上一处</button>
    <button :disabled="ordinal>=data.total" @click="adjacent(1)">下一处</button>
    <button @click="preview=null">关闭预览</button>
   </header>
   <ProductionDrawingGuard :key="hitKey(preview)" :api="api" :production="user.role==='production'"
      :document-id="preview.document_id" :iteration-id="preview.iteration_id" @refresh="invalid" @invalid="invalid">
    <div class="match-meta">
     <h2>{{preview.code}} · {{preview.revision}}.{{preview.iteration}} · {{location(preview)}}</h2>
     <p>{{preview.name}}<span v-if="preview.location?.ocr"> · OCR 识别</span></p>
     <p v-if="preview.highlight" class="snippet">{{preview.highlight[0]}}<mark>{{preview.highlight[1]}}</mark>{{preview.highlight[2]}}</p>
    </div>
    <OfficeTextPreview v-if="preview.file_type!=='pdf'" :id="preview.attachment_id" :api="api" :initial-position="preview.position"
      :iteration-id="preview.iteration_id" :indexed-at="preview.indexed_at" @invalid="invalid"/>
    <PdfView :api="api" v-else :id="preview.attachment_id" :initial-page="preview.page"/>
   </ProductionDrawingGuard>
  </section>
 </dialog>
</template>
<style scoped>
.content-search-panel{min-width:0;overflow-wrap:anywhere}
.content-search-panel .filters{gap:12px;flex-wrap:wrap}
.content-search-panel .filters>input{min-width:175px;flex:2 1 210px}
.content-hit{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:14px;padding:16px 0;border-top:1px solid #dce5ef;overflow-wrap:anywhere}
.hit-actions{display:flex;flex-wrap:wrap;gap:8px}
.content-hit p,.match-meta p{margin:4px 0 0}
.snippet{white-space:pre-wrap;background:#f3f7f9;padding:9px 12px;border-radius:6px;overflow-wrap:anywhere;font-size:14px}
.snippet mark{background:#ffe59f;border-radius:3px;padding:0 1px}
.search-count,.content-constraint,.match-tools{display:flex;gap:8px;justify-content:space-between;align-items:center;flex-wrap:wrap}
.search-count{margin:16px 0 10px}
.content-constraint{margin-bottom:12px;color:#146761;font-size:13px}
.content-search-panel details{margin:12px 0;font-size:13px;color:#496374}
.content-search-panel details p{margin:6px 0}
.content-search-panel .search-coverage[open]{max-height:280px;overflow:auto}
.text-result-viewer{position:fixed;inset:0 0 0 auto;max-height:100dvh;height:100dvh;width:min(830px,96vw);max-width:100%;margin:0;overflow:auto;padding:0;border:0;color:var(--ink);overscroll-behavior:contain;scrollbar-gutter:stable}
.text-result-viewer::backdrop{background:#112d405c}
.text-result-viewer>section{min-height:100%;overflow-wrap:anywhere}
.match-tools{position:sticky;top:0;z-index:6;background:white;border-bottom:1px solid #dce5e7;padding:12px 18px}
.match-tools strong{margin-right:auto}
.match-tools button,.content-search-panel button,.content-search-panel .button{padding:7px 10px;font-size:13px}
.match-meta{padding:14px 18px}
.match-meta h2{font-size:17px;margin-bottom:4px}
.match-meta p{font-size:13px}
@media(max-width:750px){.content-hit{grid-template-columns:minmax(0,1fr);gap:8px}.text-result-viewer{width:100vw}.match-tools{gap:5px;padding:10px 8px}.match-tools button{padding:6px 8px;font-size:12px}.match-tools strong{font-size:12px}}
</style>
