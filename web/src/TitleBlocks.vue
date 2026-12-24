<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import CadOutput from './CadOutput.vue';
import EdmIcon from './EdmIcon.vue';
import TrialSamples from './TrialSamples.vue';
import TitleReviewPanel from './TitleReviewPanel.vue';
import {phases,labels,timeText} from './title_fields';
const props=defineProps<{user:any;api:any;busy:boolean;download?:any;initial?:any}>();
const emit=defineEmits(['open','remember','sets','standards']);
const start=()=>({q:'',group:'all',state:'all',page:1,...props.initial?.filter});
const filter=ref(start()),applied=ref(start()),list=ref<any>(),notice=ref(''),error=ref(''),pending=ref(false);
const selected=ref(''),root=ref<HTMLElement>(),intakeOpen=ref(!!props.initial?.intake);
const scope=ref(''),fileInput=ref<HTMLInputElement>(),picks=ref<{file:File;key:string;error:string}[]>([]);
const sending=ref(false),step=ref(''),paused=ref(false),hidden=ref(false),checked=ref('');
const locked=computed(()=>pending.value||sending.value||props.busy);
const changed=computed(()=>filter.value.q.trim()!==applied.value.q||filter.value.group!==applied.value.group);
const pages=computed(()=>Math.max(1,Math.ceil((list.value?.total||0)/(list.value?.page_size||20))));
const pendingCount=computed(()=>list.value?.counts?.processing||0);
const fileKind=(name:string)=>name.split('.').at(-1)?.toUpperCase()||'图';
const visibleValues=(item:any)=>item.review_values||item.values;
const picked=ref<any[]>([]);
const exportJobs=ref<any[]>([]);
function openOutput(){
 const ids=new Set(picked.value.map(item=>item.id));
 const tasks=list.value.items.filter((r:any)=>ids.has(r.id));
 if(tasks.length!==ids.size||tasks.some((r:any)=>r.status!=='READY'||!r.id)){
  error.value='请先完成所有所选图纸的识别';return
 }
 exportJobs.value=tasks
}
function finishOutput(note=''){exportJobs.value=[];if(note)void back(note)}
const sourceKey=(row:any)=>row.attachment||row.id;
function canPick(row:any){
 return list.value?.intake_scopes.some((s:any)=>s.id===row.scope_id)&&(!picked.value.length||row.scope_id===picked.value[0].scope)
}
function selectSource(row:any){
 if(locked.value||changed.value||!canPick(row))return;
 const before=picked.value.filter(item=>sourceKey(item)!==sourceKey(row));
 if(before.length<picked.value.length)picked.value=before;
 else if(before.length<20)picked.value=[...before,{id:row.id,attachment:row.attachment,filename:row.filename,scope:row.scope_id}]
}
function toSet(){
 if(locked.value||changed.value||!picked.value.length)return;
 emit('sets',{sources:picked.value.map(item=>({...item}))})
}
const missing=(item:any)=>item.missing.map((k:string)=>labels[k]).join('、');
let alive=true,seq=0,timer:ReturnType<typeof setInterval>,first=true;
function top(){void nextTick(()=>root.value?.scrollIntoView({block:'start'}))}
function resetPick(){picks.value=[];if(fileInput.value)fileInput.value.value='';step.value=''}
function pick(event:Event){
 const input=event.target as HTMLInputElement;
 const files=Array.from(input.files||[]);
 resetPick();error.value='';notice.value='';
 if(files.length>20){error.value='一次最多选 20 份图纸。';return}
 picks.value=files.map(file=>({file,key:crypto.randomUUID(),error:''}))
}
async function load(page=1,quiet=false){
 if(!alive||selected.value||sending.value||pending.value||hidden.value)return;
 const current=++seq,p={...filter.value,q:filter.value.q.trim(),page};
 pending.value=true;error.value='';
 if(!quiet){list.value=null;picked.value=[]}
 try{
  const query=new URLSearchParams({q:p.q,group:p.group,state:p.state,page:String(page)});
  const data=await props.api('title-blocks/?'+query);
  if(!alive||current!==seq||hidden.value)return;
  list.value=data;
  picked.value=picked.value.filter(s=>data.items.some((row:any)=>sourceKey(row)===sourceKey(s)&&row.scope_id===s.scope));
  filter.value=applied.value={...p,page:data.page};
  filter.value={...applied.value};
  checked.value=new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false});
  emit('remember',{filter:applied.value});
  if(!data.intake_scopes.some((s:any)=>String(s.id)===scope.value))scope.value=String(data.intake_scopes[0]?.id||'')
 }catch(e:any){
  if(alive&&current===seq){list.value=null;picked.value=[];error.value=e.message}
 }finally{if(current===seq)pending.value=false}
}
async function send(){
 if(locked.value||!scope.value||!picks.value.length)return;
 const current=++seq,total=picks.value.length,done:string[]=[],target=scope.value;
 sending.value=true;notice.value=error.value='';paused.value=false;
 const jobs=[...picks.value];
 try{
  for(const [i,item] of jobs.entries()){
   if(!alive||current!==seq||paused.value||hidden.value)break;
   step.value='正在上传 '+(i+1)+' / '+total;
   const body=new FormData();body.append('key',item.key);body.append('scope',target);body.append('file',item.file);
   try{
    const reply=await props.api('title-blocks/intake',body);
    if(!alive||current!==seq)return;
    done.push(reply.id);
    picks.value=picks.value.filter(x=>x.key!==item.key)
   }catch(e:any){
    if(current!==seq||!alive)return;
    item.error=e.message;
    if([401,403,404].includes(e.status)){list.value=null;paused.value=true;break}
   }
  }
 }finally{
  if(alive&&current===seq){
   sending.value=false;step.value='';
   notice.value=done.length+' 份已送去识别'+(picks.value.length?'，余下 '+picks.value.length+' 份可重试。':'。核对后才会建档。');
   if(!picks.value.length){intakeOpen.value=false;resetPick()}
   filter.value={q:'',group:'intake',state:'all',page:1};
   if(done.length===1&&total===1){show(done[0]);return}
   if(!hidden.value)await load()
  }
 }
}
function show(id:string){
 ++seq;pending.value=false;selected.value=id;error.value=notice.value='';list.value=null;top()
}
async function open(item:any){
 if(locked.value||changed.value||!alive)return;
 if(item.id){show(item.id);return}
 const current=++seq;pending.value=true;notice.value=error.value='';
 try{
  const row=await props.api('title-blocks/queue',{attachment:item.attachment,page:1});
  if(alive&&current===seq)show(row.id)
 }catch(e:any){if(alive&&current===seq){error.value=e.message;list.value=null}}
 finally{if(current===seq)pending.value=false}
}
async function back(note=''){
 selected.value='';notice.value=note;error.value='';
 if(note){filter.value={q:'',group:'all',state:'all',page:1}}
 await load(filter.value.page);top()
}
function go(state:string){filter.value.state=state;notice.value='';void load()}
function choosePage(page:number){void load(page);top()}
function visit(row:any){emit('open',row,applied.value)}
function begin(){
 if(!alive||props.busy||!first)return;
 first=false;
 if(props.initial?.attachment)void open({attachment:props.initial.attachment});
 else void load(filter.value.page)
}
function viewChanged(){
 hidden.value=document.hidden;
 if(selected.value)return;
 if(document.hidden){exportJobs.value=[];list.value=null;picked.value=[];paused.value=true;if(!sending.value){++seq;pending.value=false}}
 else if(!sending.value){filter.value={...applied.value};void load(filter.value.page)}
}
function refresh(){
 if(!hidden.value&&!selected.value&&pendingCount.value&&!locked.value&&!changed.value&&!intakeOpen.value)void load(applied.value.page,true)
}
watch(()=>props.busy,begin);
onMounted(()=>{begin();timer=setInterval(refresh,6500);document.addEventListener('visibilitychange',viewChanged)});
onBeforeUnmount(()=>{alive=false;++seq;clearInterval(timer);resetPick();document.removeEventListener('visibilitychange',viewChanged)});
</script>
<template>
<section class="title-desk" ref="root">
 <CadOutput v-if="exportJobs.length" :jobs="exportJobs" :api="api" :download="download" @close="finishOutput"/>
 <TitleReviewPanel v-if="selected" :key="selected" :id="selected" :api="api" :busy="busy" :user="user"
   @back="back" @select="show" @open="visit"/>
 <template v-else-if="!hidden">
  <header class="td-heading">
   <div><h1>图框与标题栏</h1><p>核对图号、名称、版本与材料，再建档或更新草稿。</p></div>
   <div class="td-tools">
    <span v-if="checked">更新于 {{checked}}</span>
    <TrialSamples v-if="list?.trial_owner" :api="api" :disabled="locked" @done="(count:number)=>back('已移出 '+count+' 项示例，原件和历史保留。')"/>
    <button :disabled="locked" @click="load(changed?1:applied.page)"><EdmIcon name="updates"/>刷新</button>
    <button v-if="list?.intake_scopes.length" :disabled="locked" @click="emit('standards')">企业模板</button>
    <button v-if="list?.intake_scopes.length" :disabled="locked" @click="emit('sets',{})">成套图纸识别</button>
    <button v-if="list?.intake_scopes.length" class="primary" :aria-expanded="intakeOpen" :disabled="locked" @click="intakeOpen=!intakeOpen"><EdmIcon name="plus"/>从图纸建档</button>
   </div>
  </header>
  <p v-if="notice" class="td-info" role="status">{{notice}}</p>
  <p v-if="error" class="td-info error" role="alert">{{error}}</p>
  <div v-if="intakeOpen&&scope&&(list||sending)" class="panel td-upload">
   <div class="td-topline"><h2>先读图，核对后建档</h2><button :disabled="sending" @click="intakeOpen=false">收起</button></div>
   <p>待建档原件仅本人可见。每个文件单独核对，已有图纸请从下方的当前草稿进入。</p>
   <div class="td-form">
    <label>存入资料区<select v-model="scope" :disabled="sending||!!picks.length"><option v-for="s in list?.intake_scopes" :key="s.id" :value="String(s.id)">{{s.name}}</option></select></label>
    <label>选择文件（最多 20 份）<input ref="fileInput" type="file" multiple accept=".pdf,.dwg,.dxf,.jpg,.jpeg,.png,.tif,.tiff,.webp" :disabled="sending" @change="pick"></label>
    <button class="primary" :disabled="locked||!picks.length" @click="send">{{sending?step:'上传并识别'+(picks.length?' · '+picks.length:'')}}</button>
    <button v-if="sending" :disabled="paused" @click="paused=true">{{paused?'本份结束后暂停':'暂停后续上传'}}</button>
    <button v-else-if="picks.length" @click="resetPick">清空选择</button>
   </div>
   <small>PDF、独立二维 DWG 和 DXF 每份限 20 MiB，扫描图片每份限 30 MiB。默认先读首页，检查全部页面或 DWG 布局请用「成套图纸识别」。</small>
   <ul v-if="picks.length"><li v-for="p in picks" :key="p.key">{{p.file.name}} <span v-if="p.error" role="alert">{{p.error}}</span></li></ul>
  </div>
  <section class="panel td-search" aria-label="识别任务查询">
   <div class="td-phases">
    <button v-for="(label,key) in phases" :key="key" :aria-pressed="applied.state===key" :class="'is-'+key" :disabled="locked" @click="go(String(key))">
     <span>{{label}}</span><b>{{list?.counts[key]??'–'}}</b>
    </button>
   </div>
   <form class="td-filter" @submit.prevent="load()">
    <select v-model="filter.group" aria-label="任务来源" :disabled="locked" @change="load()">
     <option value="all">全部来源</option><option value="intake">我的待建档</option><option value="draft">当前草稿</option>
    </select>
    <label><EdmIcon name="search"/><input type="search" aria-label="搜索识别任务" :disabled="locked" v-model="filter.q" maxlength="120" placeholder="图号、名称、材料、文件名或布局"></label>
    <button class="primary" :disabled="locked">查询</button>
    <button v-if="filter.q||filter.group!=='all'||filter.state!=='all'" type="button" :disabled="locked" @click="filter={q:'',state:'all',group:'all',page:1};load()">重置</button>
   </form>
  </section>
  <div v-if="list" class="panel td-list" :aria-busy="pending">
   <div class="td-topline"><h2>{{phases[applied.state]}} <span>{{list.total}} 项</span></h2>
    <small v-if="changed">检索词已变更，请查询后再操作。</small>
    <small v-else-if="pendingCount">后台识别中，列表自动刷新。</small>
    <small v-else>{{list.auto?'新检入的图纸自动识别首页':'自动识别已关闭'}}{{list.ocr?'':' · 扫描 OCR 未启用'}}</small>
   </div>
   <div v-if="!list.items.length" class="td-empty">
    <EdmIcon name="title-block"/><strong>{{applied.state==='all'&&!applied.q?'暂无可核对的图纸':'没有符合条件的任务'}}</strong>
    <p>{{applied.state==='all'&&!applied.q?'可从图纸建档，或先在文档库检入一份图纸。':'试试其他状态，或清除检索条件。'}}</p>
   </div>
   <template v-else>
    <div v-if="list.intake_scopes?.length" class="td-set">
     <small>勾选同一资料区的原件，核对整套张次、重号和版本。多页文件只需勾选一次。</small>
     <button v-if="download" class="primary" :disabled="locked||changed||!picked.length" @click="openOutput">拆图与批量命名</button>
     <button :disabled="locked||changed||!picked.length" @click="toSet">成套识别 · {{picked.length}} 份</button>
    </div>
    <div class="td-line td-columns"><span>文件与来源</span><span>图面图号与名称</span><span>版本 / 材料</span><span>处理状态</span><span>操作</span></div>
    <article v-for="r in list.items" :key="r.id||r.attachment" class="td-line">
     <div class="td-file"><input v-if="list.intake_scopes?.length" type="checkbox" class="pick-source" :aria-label="'选择成套原件 '+r.filename+' 第 '+r.page+' 页'"
        :checked="picked.some((item:any)=>sourceKey(item)===sourceKey(r))" :disabled="locked||changed||!canPick(r)" @change="selectSource(r)">
      <span class="td-kind" :data-kind="fileKind(r.filename)">{{fileKind(r.filename)}}</span>
      <div><strong :title="r.path">{{r.filename}}</strong><small>{{r.document?r.document.code+' · '+r.document.label:'待建档 · '+r.scope}} · 第 {{r.page}} 页{{r.cad?' · '+r.cad.name:''}}{{r.panel_origin?' · 采用第 '+r.panel_origin.index+' 栏':''}}</small></div>
     </div>
     <div class="td-values" v-if="r.status==='READY'&&r.panel_count">
      <b>候选图号 · 待选栏</b><small :title="r.panel_codes?.join('、')">{{r.panel_codes?.join('、')||'请打开图面核实'}}</small>
     </div>
     <div class="td-values" v-else-if="r.status==='READY'">
      <b>{{visibleValues(r).code||'未读到图号'}}</b><small>{{visibleValues(r).title||'未读到名称'}}</small>
     </div>
     <div v-else class="td-hint">{{r.failure||({NEW:'可按需识别',RUNNING:'正在读图',PENDING:'等待后台识别'} as any)[r.status]}}</div>
     <div class="td-material" v-if="r.panel_count"><span>待选栏</span></div>
     <div class="td-material" v-else><span v-if="r.status==='READY'">版 {{visibleValues(r).revision||'—'}}</span><small v-if="r.status==='READY'">{{visibleValues(r).material||'材料待补'}}</small><span v-else>—</span></div>
     <div class="td-status"><span class="td-pill" :class="'is-'+r.state">{{r.retry_at?'等待重试':phases[r.state]}}</span>
      <small v-if="r.retry_at">{{timeText(r.retry_at)}}</small>
      <small v-else-if="r.state==='attention'">{{r.panel_count?'请选择标题栏 · '+r.panel_count+' 栏':r.notes.includes('attribute_mismatch')?'块属性需核对':r.notes.includes('conflict')?'多条候选值':r.missing.length?'缺 '+missing(r):'与档案不同'}}</small>
      <small v-else>{{timeText(r.updated)}}</small>
     </div>
     <div class="td-action"><button :disabled="locked||changed" @click="open(r)">{{r.state==='unread'?'开始识别':r.state==='failed'?'查看原因':r.state==='reviewed'?'核对记录':r.state==='processing'?'查看进度':'核对图面'}}</button></div>
    </article>
    <footer v-if="pages>1"><button :disabled="locked||changed||list.page<=1" @click="choosePage(list.page-1)">上一页</button><span>{{list.page}} / {{pages}}</span><button :disabled="locked||changed||list.page>=pages" @click="choosePage(list.page+1)">下一页</button></footer>
   </template>
  </div>
  <p v-else-if="pending" class="td-empty" role="status">正在读取可核对的图面…</p>
 </template>
</section>
</template>
<style scoped>
.td-set{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin:0 14px 10px;padding:8px 11px;background:#f0f7f7;border-radius:7px}
.td-set button{color:#08685f;font-size:13px;padding:6px 10px;border-color:#b5d7d3;min-height:36px}
.td-file input.pick-source{width:17px;height:17px;flex:none;margin:0}
.title-desk{min-width:0;container:desk / inline-size;color:var(--ink)}
.td-heading,.td-tools,.td-form,.td-filter,.td-topline,.td-file,.td-line,.td-list footer{display:flex;align-items:center;gap:10px}
.td-heading,.td-topline{justify-content:space-between;flex-wrap:wrap}
.td-heading{margin-bottom:16px}
.td-heading h1{font-size:24px;color:#143843;letter-spacing:0;margin:0 0 4px}
.td-heading p,.td-upload p,.td-tools span,.title-desk small,.td-hint,.td-list footer span{color:var(--muted);font-size:13px;line-height:1.55;margin:0}
.td-tools,.td-form,.td-filter{flex-wrap:wrap}
.td-tools span,.title-desk small{font-size:12px}
.td-tools button,.td-form button,.td-filter button,.td-filter select,.td-filter input,.td-form input,.td-form select{min-height:39px}
.td-info{padding:12px 16px;background:#e8f6f2;color:#126553;border-radius:8px;margin:0 0 14px}
.td-upload,.td-search{margin-bottom:15px;padding:17px 20px}
.td-upload{border-color:#b6d6d3}
.td-upload p{margin:5px 0 14px}
.td-form{align-items:end;margin-bottom:8px}
.td-form label{display:grid;flex:1 1 170px;font-weight:500;color:#345665;gap:5px;min-width:0;margin:0}
.td-form label:nth-child(2){flex-basis:300px}
.td-form :is(input,select){min-width:0;max-width:100%;padding:6px 10px}
.td-upload ul{margin:6px 0 0;overflow-wrap:anywhere;max-height:180px;overflow:auto}
.td-upload li span{color:#9f412e}
.td-phases{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:9px;margin-bottom:16px}
.td-phases button{border-color:#e2eaee;padding:10px 12px;display:flex;justify-content:space-between;background:#f8fafb;min-width:0;line-height:1.35;color:var(--muted);flex-wrap:wrap}
.td-phases b{font:600 21px/1.3 system-ui,sans-serif;color:#203f4e;font-variant-numeric:tabular-nums}
.td-phases .is-attention b{color:#a56011}
.td-phases .is-failed b{color:#ad4841}
.td-phases [aria-pressed="true"],.td-phases button:hover{background:#ecf8f6;border-color:#268e83;color:#0c655c}
.td-phases [aria-pressed="true"] b{color:#086c62}
.td-filter label{display:flex;align-items:center;gap:0;position:relative;flex:1;min-width:165px;margin:0}
.td-filter label svg{position:absolute;left:10px;color:#6d818a}
.td-filter label input{padding-left:36px;width:100%}
.td-filter select{min-width:142px;width:auto}
.td-list{overflow:clip}
.td-list .td-topline{padding:16px 20px}
.td-topline h2{font-size:17px;margin:0;line-height:1.5}
.td-topline h2 span{font-size:13px;font-weight:400;color:var(--muted);margin-left:6px}
.td-line{display:grid;grid-template-columns:minmax(170px,1.65fr) minmax(140px,1.2fr) minmax(94px,.75fr) minmax(106px,.75fr) 100px;gap:15px;padding:15px 20px;border-top:1px solid #e4ebee}
.td-line>*{min-width:0;overflow-wrap:anywhere}
.td-line strong,.td-line b{font-weight:600;font-size:14px}
.td-line small{display:block;margin-top:3px;overflow-wrap:anywhere}
.td-columns{padding-block:9px;font-size:12px;color:#4b646f;background:#f5f8fa}
.td-columns span:last-child{text-align:right;padding-right:30px}
.td-line:not(.td-columns):hover{background:#f9fcfd}
.td-file>div{min-width:0}
.td-kind{display:inline-grid;place-items:center;background:#ebf1fb;color:#355d95;font-size:11px;font-weight:650;letter-spacing:.1px;min-width:40px;height:43px;border:1px solid #d5e3f6;border-radius:6px;position:relative}
.td-kind[data-kind="PDF"]{background:#fff2ef;color:#ad5146;border-color:#f0dcd7}
.td-kind[data-kind="DWG"],.td-kind[data-kind="DXF"]{background:#eaf7f4;color:#216d62;border-color:#c5e7e3}
.td-values b{font-variant-numeric:tabular-nums;letter-spacing:.15px}
.td-pill{font-size:12px;line-height:1.4;display:inline-flex;border-radius:5px;padding:3px 8px;background:#eef2f5;color:#536b7b;font-weight:550}
.td-pill.is-processing,.td-pill.is-review{background:#e8f2fc;color:#2c628c}
.td-pill.is-attention{background:#fff3d8;color:#90530e}
.td-pill.is-reviewed{background:#e4f5ed;color:#136a4c}
.td-pill.is-failed{background:#ffefec;color:#a94034}
.td-action{text-align:right}
.td-action button{color:#116e68;font-size:13px;border-color:#c9dfdc;white-space:nowrap}
.td-list footer{border-top:1px solid var(--edge);justify-content:center;padding:12px 16px}
.td-empty{min-height:220px;display:grid;justify-items:center;align-content:center;gap:10px;padding:30px;color:var(--muted);text-align:center}
.td-empty svg{height:44px;width:44px;color:#438d8a}
.td-empty p{margin:0}
@container desk (max-width:1100px){
 .td-phases button{flex-direction:column-reverse;justify-content:center;gap:2px}
}
@container desk (max-width:800px){
 .td-tools{flex:1 1 100%;justify-content:flex-end}
 .td-tools span{margin-right:auto}
 .td-line{grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) auto;padding:14px 16px;gap:10px}
 .td-columns{display:none}
 .td-file{grid-area:1/1/2/3}
 .td-status{grid-area:1/3/2/4;text-align:right;max-width:130px}
 .td-action{grid-area:2/3}
 .td-material{grid-area:2/2}
 .td-filter select{min-width:112px}
}
@container desk (max-width:560px){
 .td-tools{justify-content:space-between}
 .td-tools span{display:none}
 .td-phases{grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin-bottom:12px}
 .td-phases button{padding:5px 2px;gap:1px;font-size:12px}
 .td-phases b{font-size:17px}
 .td-filter{gap:7px}
 .td-filter label{order:-1;flex-basis:100%}
 .td-filter select{flex:1;max-width:none}
 .td-upload,.td-search,.td-list .td-topline,.td-line{padding:12px}
 .td-line{grid-template-columns:minmax(0,1fr) auto;gap:9px}
 .td-file{grid-area:1/1/2/3}
 .td-values,.td-hint{grid-area:2/1}
 .td-material{grid-area:2/2;text-align:right;max-width:115px}
 .td-status{grid-area:3/1;text-align:left;max-width:none}
 .td-status small{display:inline-block;margin:0 0 0 6px}
 .td-action{grid-area:3/2}
 .td-kind{min-width:37px;height:40px;font-size:10px}
}
</style>
