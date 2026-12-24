<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,onMounted,ref} from 'vue';
import EdmIcon from './EdmIcon.vue';
import TitleSetPage from './TitleSetPage.vue';
import TitleSetQuality from './TitleSetQuality.vue';
import TitleSetAction from './TitleSetAction.vue';
import {labels} from './title_fields';
const props=defineProps<{id:string;user:any;api:any;download:any;initialView?:string}>();
const emit=defineEmits(['back','open']);
const types:Record<string,string>={gap:'漏页与张次',duplicate:'重号',revision:'版本不一致',missing:'缺失字段',review:'待人工核实',failed:'识别失败'};
const modes:Record<string,string>={drawing:'同图号内连续',set:'整套连续',single:'独立单张'};
const operations:Record<string,string>={START:'建立套图',ADD:'补入原件',RULES:'调整要求',EDIT:'核对字段',RETRY:'重读',PAUSE:'暂停',RESUME:'继续',SEAL:'整套确认',DRAFT:'建立草稿',REMOVE:'移出原件'};
const status:Record<string,string>={PENDING:'排队中',RUNNING:'识别中',FAILED:'识别失败',READY:'已识别'};
const endpoint='title-blocks/sets/'+props.id;
const data=ref<any>(),error=ref(''),notice=ref(''),pending=ref(false),working=ref(false),hidden=ref(false);
const operation=ref(''),source=ref<any>(),selected=ref<any>(),focus=ref(''),term=ref(''),filter=ref(''),page=ref(1);
const ready=computed(()=>!!data.value);
const locked=computed(()=>pending.value||working.value);
const sealed=computed(()=>data.value?.status==='SEALED');
const paused=computed(()=>data.value?.status==='PAUSED');
const ruleText=computed(()=>data.value?.rules.required.map((k:string)=>labels[k]).join('、'));
const related=computed(()=>new Map<string,any>((data.value?.items||[]).map((r:any)=>[r.id,r])));
const qualityFilter=ref<any>(),rowPanel=ref<HTMLElement>();
const problems=computed<any[]>(()=>qualityFilter.value?[]:data.value?.findings.filter((f:any)=>!filter.value||filter.value===f.kind)||[]);
const issues=(row:any)=>row.issues.map((id:number)=>data.value.findings[id-1]);
const task=ref(['failed','panel'].includes(props.initialView)?props.initialView:'');
const needs=(r:any,k:string)=>k==='failed'?r.status==='FAILED':k==='panel'?!!r.needs_panel:
 r.status==='FAILED'||issues(r).some((f:any)=>f.blocking);
const pendingTasks=computed(()=>['blocked','failed','panel'].map((key,i)=>({
 key,label:['待处理页','失败页','待选栏'][i],count:(data.value?.items||[]).filter((r:any)=>needs(r,key)).length
})));
function selectTask(key:string){
 const same=task.value===key;
 choose('');
 if(!same)task.value=key
}
const rows=computed<any[]>(()=>{
 const q=term.value.trim().toLowerCase();
 return (data.value?.items||[]).filter((r:any)=>
   (!task.value||needs(r,task.value))&&
   (!qualityFilter.value||data.value.quality?.links[r.id]?.[qualityFilter.value.type]?.includes(qualityFilter.value.key))&&
   (!filter.value||issues(r).some((item:any)=>item.kind===filter.value))&&
   (!q||[r.filename,r.cad?.name,...(r.panel_codes||[]),...Object.values(r.values)].join(' ').toLowerCase().includes(q)))
});
const pages=computed(()=>Math.max(1,Math.ceil(rows.value.length/25)));
const visible=computed(()=>rows.value.slice((page.value-1)*25,page.value*25));
const showAll=ref(false),picked=ref<string[]>([]);
const staleFiles=computed(()=>new Set((data.value?.sources||[]).filter((s:any)=>s.stale).map((s:any)=>s.id)));
const eligible=(r:any)=>!sealed.value&&!!r.generation&&['READY','FAILED'].includes(r.status)&&!staleFiles.value.has(r.source);
const available=computed(()=>rows.value.filter(eligible));
const chosen=computed(()=>{const ids=new Set(picked.value);return available.value.filter(r=>ids.has(r.id))});
function pickAll(){if(!locked.value)picked.value=available.value.map(r=>r.id)}
function resetPages(){page.value=1;picked.value=[]}
const when=(date:string)=>new Date(date).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
let alive=true,ticket=0,timer:ReturnType<typeof setTimeout>|undefined;
function top(){void nextTick(()=>{if(alive&&typeof window!=='undefined')window.scrollTo?.(0,0)})}
function renew(){
 clearTimeout(timer);
 if(alive&&!hidden.value&&!operation.value&&!selected.value){
  timer=setTimeout(()=>{if(!working.value)void load(true);else renew()},data.value?.pending?3200:30000)
 }
}
function clear(){operation.value=focus.value='';source.value=selected.value=undefined}
function choose(key:string){task.value='';qualityFilter.value=undefined;filter.value=key;resetPages();term.value='';showAll.value=false}
function focusQuality(key:string,type:string){
 const caption:Record<string,string>={blank:'原读数空缺',fixed:'人工修正',remaining:'当前仍缺'};
 if(locked.value||!labels[key]||!caption[type])return;
 choose('');qualityFilter.value={key,type,label:labels[key]+' · '+caption[type]};
 void nextTick(()=>rowPanel.value?.scrollIntoView?.({block:'start'}))
}
async function load(quiet=false){
 if(!alive||hidden.value||working.value||selected.value||operation.value)return;
 const n=++ticket;clearTimeout(timer);error.value='';pending.value=!quiet;
 if(!quiet){data.value=null;picked.value=[]}
 try{
  let fresh;
  for(let i=0;;i++){
   try{fresh=await props.api(endpoint);break}
   catch(e:any){if(i||e.status!==409||!alive||ticket!==n)throw e}
  }
  if(!alive||ticket!==n||hidden.value)return;
  if(fresh.id!==props.id)throw Error('返回的套图不匹配，请重新选择');
  if(picked.value.length&&data.value?.version!==fresh.version){
   picked.value=[];notice.value='整套记录已更新，请重新勾选需要重读的页面。'
  }
  data.value=fresh;
  if(task.value&&!fresh.items.some((r:any)=>needs(r,task.value)))choose('');
  if(filter.value&&!fresh.counts[filter.value])choose('');
  page.value=Math.min(pages.value,page.value);
 }catch(e:any){if(alive&&ticket===n){data.value=null;picked.value=[];error.value=e.message}}
 finally{if(ticket===n){pending.value=false;renew()}}
}
function open(row:any,field=''){
 if(locked.value||!row||!['FAILED','READY'].includes(row.status))return;
 ticket++;clearTimeout(timer);selected.value=row;focus.value=field||issues(row)[0]?.field||'code';notice.value='';top()
}
function unresolvedPage(){
 const row=data.value?.items.find((r:any)=>r.unresolved_field&&!r.needs_panel)||multi.value[0];
 if(row)open(row,row.unresolved_field)
}
function locate(f:any){
 const affected=f.pages.map((id:string)=>related.value.get(id));
 const counts=new Map<string,number>();
 for(const r of affected){const value=r.values[f.field]||'';counts.set(value,(counts.get(value)||0)+1)}
 const ordered=affected.slice().sort((a:any,b:any)=>(counts.get(a.values[f.field]||'')||0)-(counts.get(b.values[f.field]||'')||0));
 open(ordered[0],f.field)
}
function identify(f:any,id:string){
 const r=related.value.get(id);
 return (data.value.sources.length>1?r.filename+' · ':'')+'第 '+r.page+' 页'+(r.values[f.field]?' · '+r.values[f.field]:'')
}
function act(kind:string,item?:any){
 if(locked.value)return;
 clearTimeout(timer);ticket++;operation.value=kind;source.value=item;notice.value=error.value=''
}
async function close(reload=false){
 clear();if(reload)await load();else renew()
}
async function saved(message:string){
 notice.value=message;clear();await load();top()
}
async function togglePause(){
 if(locked.value||sealed.value)return;
 const n=++ticket;working.value=true;error.value=notice.value='';
 const verb=paused.value?'RESUME':'PAUSE';
 try{
  const reply=await props.api(endpoint+'/change',{version:data.value.version,operation:verb,key:crypto.randomUUID(),reason:verb==='RESUME'?'继续处理排队页面':'暂停领取新页'});
  if(alive&&ticket===n&&reply.id===props.id)notice.value=verb==='RESUME'?'已恢复识别。':'已暂停领取新页，正在处理的页会完成。'
 }catch(e:any){if(alive&&ticket===n)notice.value=e.message}
 finally{if(ticket===n&&alive){working.value=false;await load()}}
}
const multi=computed<any[]>(()=>data.value?.items?.filter((r:any)=>r.needs_panel)||[]);
const books=computed<any[]>(()=>data.value?.sources.filter((s:any)=>data.value.derivatives?.some((d:any)=>d.source===s.id))||[]);
async function original(s:any){
 if(locked.value||!data.value?.can_export||!books.value.some(b=>b.id===s.id&&b.sha256===s.sha256))return;
 const n=++ticket,version=data.value.version,stamp=data.value.check_hash;
 const current=()=>alive&&!hidden.value&&n===ticket&&data.value?.check_hash===stamp&&data.value?.version===version;
 working.value=true;error.value=notice.value='';
 try{
  await props.download(endpoint+'/sources/'+s.id+'/original?'+new URLSearchParams({version:String(version),sha256:s.sha256}),s.name,undefined,current);
  if(current())notice.value='已下载合订原件，请按整套权限保管。'
 }catch(e:any){if(current()){data.value=null;picked.value=[];error.value=e.message}}
 finally{if(alive&&ticket===n){working.value=false;renew()}}
}
async function exportSet(kind='pages'){
 if(locked.value||!data.value?.can_export)return;
 const n=++ticket,stamp=data.value.check_hash;
 const current=()=>alive&&!hidden.value&&n===ticket&&data.value?.check_hash===stamp;
 working.value=true;error.value=notice.value='';
 try{
  await props.download(endpoint+'/export?mode='+kind,(kind==='origins'?'拆页对照表-':kind==='issues'?'套图问题明细-':kind==='quality'?'套图识别统计-':'成套检查表-')+props.id.slice(0,8)+'.csv',undefined,current);
  if(current())notice.value=kind==='origins'?'已导出合订原件与拆页文件的逐页对照表。':kind==='quality'?'已导出全套及分模板的字段统计。':kind==='issues'?'已导出全部问题及其对应原页，每个问题按关联页逐行列出。':'已导出全部保留页及检查结果。'
 }catch(e:any){if(current()){data.value=null;picked.value=[];error.value=e.message}}
 finally{if(alive&&ticket===n){working.value=false;renew()}}
}
function viewChanged(){
 hidden.value=document.hidden;
 if(selected.value||operation.value)return;
 clearTimeout(timer);ticket++;pending.value=working.value=false;data.value=null;picked.value=[];
 if(!hidden.value)void load()
}
onMounted(()=>{void load();document.addEventListener('visibilitychange',viewChanged)});
onBeforeUnmount(()=>{alive=false;ticket++;clearTimeout(timer);document.removeEventListener('visibilitychange',viewChanged);clear();data.value=null});
</script>
<template>
 <TitleSetPage v-if="selected&&data" :key="selected.id+selected.generation" :api="api" :batch="data" :row="selected" :focus="focus"
      :issues="issues(selected)" @close="close(true)" @saved="saved"/>
 <div class="set-report" v-else>
  <header class="page-title">
   <div><button class="return" :disabled="working" @click="emit('back')"><EdmIcon name="left"/>我的套图</button>
    <h1>{{data?.name||'成套检查'}}</h1>
    <p v-if="data">{{data.scope_name}} · {{modes[data.rules.mode]}} · {{data.template?data.template.name+' v'+data.template.version:data.smart?'智能匹配企业图框':data.matching?'自动匹配 · '+(data.vendor||'通用'):'自动定位'}}</p>
   </div>
   <div class="buttons">
    <button :disabled="locked" @click="load()"><EdmIcon name="updates"/>刷新</button>
    <button v-if="ready&&data.can_export" :disabled="locked" @click="exportSet('pages')">导出检查表 CSV</button>
    <button v-if="ready&&!sealed" class="primary" :disabled="locked||!data.can_seal||paused" @click="act('SEAL')">确认整套结果</button>
    <button v-else-if="ready&&!data.drafted&&!data.draft_notes?.length&&!data.sources.some((s:any)=>s.type==='draft')" :disabled="locked" class="primary" @click="act('DRAFT')">{{data.split_sources?.length?'自动拆页建档':'按核对结果建档'}}</button>
   </div>
  </header>
  <p v-if="error" role="alert" class="notice error">{{error}}</p>
  <p v-if="notice" role="status" class="notice">{{notice}}</p>
  <p v-if="pending&&!ready" role="status">正在读取整套图纸…</p>
  <template v-if="data&&!hidden">
   <section class="panel summary">
    <div class="progress-line">
     <div>
      <strong>{{sealed?'已确认':paused?'已暂停':data.pending?'正在识别':data.blocked||data.stale?'需要处理':'可确认整套结果'}}</strong>
      <span>{{data.sources.length}} 份原件 · 已识别 {{data.ready}} / {{data.items.length}} 页</span>
      <small v-if="data.unknown">{{data.unknown}} 份原件尚未确定总页数</small>
      <small v-else-if="data.pending">正在处理 {{data.running}} 页，暂不判定齐套</small>
      <small v-else>{{data.flagged}} 页有提示，{{data.blocked}} 项待处理</small>
     </div>
     <div class="buttons" v-if="!sealed">
      <button v-if="data.pending||paused" :disabled="locked" @click="togglePause">{{paused?'继续识别':'暂停识别'}}</button>
      <button v-if="data.counts.failed" :disabled="locked" @click="act('RETRY')">重试失败页</button>
      <button :disabled="locked" @click="act('RULES')">检查要求</button>
      <button :disabled="locked||data.sources.length>=20" @click="act('ADD')"><EdmIcon name="plus"/>补入原件</button>
     </div>
    </div>
    <progress v-if="data.pending" :value="data.ready+data.counts.failed" :max="data.items.length"></progress>
    <small class="conditions">{{data.rules.namespace}} · {{data.rules.expected_revision?'指定版本 '+data.rules.expected_revision:data.rules.same_revision?'要求整套同版':'按图面版本核对'}}{{data.rules.expected_total?' · 预计 '+data.rules.expected_total+' 张':''}} · 必填 {{ruleText}}</small>
    <details v-if="data.directory_count" class="register-plan">
     <summary>应收目录 · 已收到 {{data.directory_seen}} / {{data.directory_count}} 个图号</summary>
     <pre>{{data.rules.directory}}</pre>
    </details>
    <div class="measures">
     <button v-for="(name,key) in types" :key="key" :aria-pressed="filter===key" :class="{flag:data.counts[key]}" @click="choose(filter===key?'':key)">
      <span>{{name}}</span><b>{{data.counts[key]}}</b>
     </button>
    </div>
    <p v-if="data.stale" class="stop">有来源草稿已换版、冻结或结束，移出并补入正确原件后才能确认。</p>
    <p v-if="data.pending" class="note" role="status">任务完成前，问题统计会随新页加入而变化。可以离开页面，稍后继续办理。</p>
    <p v-else-if="data.unresolved>multi.length" class="stop">有 {{data.unresolved-multi.length}} 个页面识别失败或图号、张次不完整。{{data.missing_sheets?'还有 '+data.missing_sheets+' 张未匹配。':''}}请先核对这些页面，再判断是否漏交。 <button :disabled="locked" @click="unresolvedPage">定位待核实页</button></p>
    <p v-else-if="data.missing_sheets&&!multi.length" class="stop">按已识别张次缺 {{data.missing_sheets}} 张。请先核实重复或误读的张次，再补入缺页。</p>
    <p v-else-if="!data.blocked&&!data.stale&&!sealed" class="note">未发现阻断项。仍需对照原件确认，检查结果不会自动批准、发布或更改正式图纸。</p>
    <div v-if="multi.length" class="stop">
     <strong>{{multi.length}} 页待选栏</strong> · 请逐页选择主栏或框选重读。选定前不计入字段非空率。选栏后仍保留整页。
     <button :disabled="locked" @click="open(multi[0])">核对标题栏</button>
    </div>
    <div v-if="!data.drafted&&data.split_sources?.length&&!data.draft_notes?.length" class="note">
     <strong>合订 PDF · {{data.split_sources.length}} 份</strong>
     <div v-for="s in data.split_sources" :key="s.id">{{s.name}} · {{s.pages}} 页 · 已读到 {{s.codes}} 个图号</div>
     {{sealed?'选择「自动拆页建档」预览每个新档案包含的原页。':'逐页核对并封存后，可按图号自动拆页。'}} 合订原件保留在本套记录。
    </div>
    <div v-if="data.draft_notes?.length" class="stop">
     <strong>{{sealed?'本套保留检查结果':'建档前请注意'}}</strong>
     <div v-for="note in data.draft_notes" :key="note">{{note}}</div>
    </div>
    <details class="source-list">
     <summary>原件与页数 · {{data.sources.length}} 份</summary>
     <div v-for="s in data.sources" :key="s.id" class="file">
      <div><b>{{s.name}}</b><small>{{s.type==='draft'?'原档案草稿':s.type==='intake'?'待建档':'本套上传'}} · {{s.pages?s.pages+' 页':'总页数待定'}}{{s.stale?' · 来源已变化':''}}</small></div>
      <button v-if="!sealed&&data.sources.length>1" :disabled="locked" @click="act('REMOVE',s)">移出原件</button>
     </div>
    </details>
   </section>
   <TitleSetQuality v-if="data.quality?.total.pages" :data="data" :busy="locked" @filter="focusQuality" @download="exportSet('quality')"/>
   <section v-if="data.seal" class="panel proof">
    <h2>整套核对已确认</h2><p>{{data.seal.reason}}</p>
    <small>{{when(data.seal.at)}} · 凭据 {{data.seal.proof}}</small>
    <p v-if="data.drafted">新档案已建立为草稿，仍需按正常流程送审。</p>
    <p v-else-if="data.sources.some((s:any)=>s.type==='draft')">本套包含既有档案，检查结果单独留存，原档案保持不变。</p>
    <div class="buttons"><button v-for="d in data.documents" :key="d.id" @click="emit('open',d)">{{d.code}} · {{d.version}} 查看草稿</button></div>
   </section>
   <section v-if="books.length" class="panel proof">
    <div class="bar">
     <h2>拆页对照 · {{books.length}} 份原件 → {{data.derivatives.length}} 份文件</h2>
     <div class="buttons"><button v-if="data.can_export" :disabled="locked" @click="exportSet('origins')">导出拆页对照表 CSV</button></div>
    </div>
    <article v-for="s in books" :key="s.id" class="book">
     <div class="file"><div><strong>{{s.name}} · {{s.pages}} 页</strong><small>合订原件 SHA-256 · {{s.sha256}}</small></div>
      <button v-if="data.can_export" :disabled="locked" @click="original(s)">下载合订原件</button>
     </div>
     <div class="part" v-for="item in data.derivatives.filter((d:any)=>d.source===s.id)" :key="item.attachment">
      <strong>{{item.code}}</strong> · 原第 {{item.source_pages.join('、')}} 页 → {{item.source_pages.length===1?'新第 1 页':'新第 1 至 '+item.source_pages.length+' 页'}}
      <small>{{item.name}} · {{item.size.toLocaleString()}} 字节</small><small>SHA-256 · {{item.sha256}}</small>
     </div>
    </article>
    <p class="note">以上对应首次建档时的草稿。合订原件包含多个图号，仅供具备整套权限的人员核对。</p>
   </section>
   <section v-if="problems.length" class="panel findings">
    <div class="bar"><h2>{{filter?types[filter]:'检查问题'}} <span>· {{problems.length}} 项</span></h2>
     <div class="buttons"><button v-if="data.can_export" :disabled="locked" @click="exportSet('issues')">导出全部问题 CSV</button>
     <button v-if="filter" @click="choose('')">显示全部</button></div>
    </div>
    <div class="finding" v-for="problem in (showAll?problems:problems.slice(0,6))" :key="problem.id">
     <span class="badge" :class="problem.blocking?'review':'released'">{{problem.blocking?types[problem.kind]:'已提示'}}</span>
     <div><strong>{{problem.message}}</strong>
      <small v-if="!problem.pages.length">{{data.unresolved?'来自应收目录，等待核实未识别页':'来自应收目录，未找到对应文件'}}</small>
      <small v-else-if="problem.pages.length===1">{{related.get(problem.pages[0]).filename}} · 原文件第 {{related.get(problem.pages[0]).page}} 页</small>
      <div v-else class="locations">
       <button v-for="id in problem.pages.slice(0,5)" :key="id" @click="open(related.get(id),problem.field)">{{identify(problem,id)}}</button>
       <button v-if="problem.pages.length>5" @click="choose(problem.kind)">筛选此类问题 · 共 {{problem.pages.length}} 页相关</button>
      </div>
     </div>
     <button v-if="problem.pages.length" @click="locate(problem)">定位图面</button>
     <button v-else-if="data.unresolved" :disabled="locked" @click="unresolvedPage">核实未识别页</button>
     <button v-else-if="!sealed" :disabled="data.sources.length>=20" @click="act('ADD')">补入缺图</button>
    </div>
    <button v-if="problems.length>6" class="more" @click="showAll=!showAll">{{showAll?'收起问题':'展开其余 '+(problems.length-6)+' 项'}}</button>
   </section>
   <section ref="rowPanel" class="panel table-panel">
    <div class="bar">
     <h2>逐页清单 <span>· {{rows.length}} 页</span></h2>
     <div class="buttons">
      <button v-if="filter||qualityFilter" @click="choose('')">{{qualityFilter?.label||types[filter]}} ×</button>
      <input type="search" aria-label="筛选逐页清单" v-model="term" @input="resetPages" placeholder="文件名、布局、图号或字段值">
     </div>
    </div>
    <div class="buttons row-tabs" v-if="!sealed&&pendingTasks.some(t=>t.count)">
     <button :disabled="locked" :aria-pressed="!task&&!filter&&!qualityFilter" @click="choose('')">全部页面</button>
     <template v-for="t in pendingTasks" :key="t.key">
      <button v-if="t.count" :disabled="locked" :aria-pressed="task===t.key" @click="selectTask(t.key)">{{t.label}} · {{t.count}}</button>
     </template>
     <small v-if="task">仅筛选逐页清单，整套检查和导出范围不变。</small>
    </div>
    <div v-if="!sealed&&available.length" class="buttons select-pages">
     <button :disabled="locked||chosen.length===available.length" @click="pickAll">全选筛选结果 · {{available.length}} 页</button>
     <button v-if="chosen.length" :disabled="locked" @click="picked=[]">取消选择</button>
     <button class="primary" :disabled="locked||!chosen.length" @click="act('BULK')">重读选中页 · {{chosen.length}}</button>
     <small v-if="pages>1">全选跨页生效，切换筛选后清空。</small>
    </div>
    <div class="sheet-row column-labels"><span>原件与页码</span><span>图号 / 名称</span><span>张次</span><span>版本 / 材料</span><span>状态</span><span>操作</span></div>
    <article class="sheet-row" v-for="row in visible" :key="row.id">
     <div class="origin">
      <input v-if="eligible(row)" v-model="picked" :value="row.id" type="checkbox" :disabled="locked"
        :aria-label="'选择 '+row.filename+' 第 '+row.page+' 页'">
      <div><b>{{row.filename}}</b><small>原文件第 {{row.page}} 页{{row.paper?' · '+row.paper:''}}</small>
       <small v-if="row.cad">{{row.cad.name}} · {{row.cad.signature}}</small>
       <small v-if="row.needs_panel" class="needs-choice">{{row.panel_count?row.panel_count+' 个标题栏待选择':'请框选标题栏'}}</small>
       <small v-if="row.panel_origin">采用第 {{row.panel_origin.index}} / {{row.panel_origin.count}} 栏</small>
       <small v-if="row.standard">{{row.standard.name}} v{{row.standard.version}}</small>
       <small v-else-if="row.personal">个人 · {{row.personal.name}} v{{row.personal.version}}</small>
      </div>
     </div>
     <div class="code" v-if="row.needs_panel"><b>待选栏</b><small>{{row.panel_codes?.length?'候选图号 · '+row.panel_codes.join('、'):'请定位核实'}}</small></div>
     <div class="code" v-else><b>{{row.values.code||'—'}}</b><small>{{row.values.title||'—'}}</small></div>
     <span class="number">{{row.values.sheet||'—'}}</span>
     <div class="revision">{{row.values.revision||'—'}}<small>{{row.values.material||'—'}}</small></div>
     <div class="state">
      <span v-if="row.status!=='READY'" class="badge" :class="{void:row.status==='FAILED'}">{{status[row.status]}}</span>
      <span v-else-if="issues(row).some((i:any)=>i.blocking)" class="badge review">{{row.issues.length}} 项需处理</span>
      <span v-else class="badge released">{{sealed?'已确认':row.confirmed?'已核实':row.issues.length?'有提示':'已识别'}}</span>
      <small v-if="row.failure">{{row.failure}}</small>
     </div>
     <button class="open" :disabled="!['FAILED','READY'].includes(row.status)||locked" :aria-label="row.filename+' 第 '+row.page+' 页 '+(sealed?'查看':'核对')" @click="open(row,qualityFilter?.key)">{{sealed?'查看':row.status==='FAILED'?'重试':'核对'}}</button>
    </article>
    <p class="note" v-if="!visible.length">没有符合当前筛选条件的页面。</p>
    <div v-if="pages>1" class="buttons pager"><button :disabled="page===1" @click="page--">上一页</button><span>{{page}} / {{pages}}</span><button :disabled="page===pages" @click="page++">下一页</button></div>
   </section>
   <details class="panel audit"><summary>办理记录 · 最近 60 次</summary>
    <article v-for="event in data.history" :key="event.number"><strong>#{{event.number}} {{operations[event.kind]}}</strong><small>{{when(event.at)}}</small><p>{{event.reason}}</p></article>
   </details>
  </template>
  <TitleSetAction v-if="operation&&data" :key="operation" :api="api" :batch="data" :operation="operation" :source="source" :picked="chosen" @close="close" @saved="saved"/>
 </div>
</template>
<style scoped>
.set-report{min-width:0;overflow-wrap:anywhere;container:report / inline-size}
.set-report .panel{padding:16px 19px;margin:0 0 13px}
.buttons,.bar,.progress-line,.file,.buttons button,.return{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.set-report .return{border:0;background:none;color:#16675f;font-size:13px;gap:4px;padding:0;margin:0 0 8px;min-height:22px}
.return svg,.buttons svg{width:16px;height:16px}
.bar,.progress-line,.file{justify-content:space-between}
.bar{margin-bottom:8px}.bar h2,.proof h2{font-size:16px;margin:0;color:#153949}
.bar h2 span{font-size:13px;font-weight:500;color:#506a76}
.set-report button,.buttons input{font-size:13px;min-height:37px;padding:7px 11px;min-width:0;margin:0}
.buttons input{width:232px;max-width:100%}
.set-report button{justify-content:center}
.set-report :is(small,.conditions){display:block;font-size:12px;color:#536d7a;line-height:1.65;margin:3px 0 0}
.progress-line>div:first-child{display:flex;align-items:center;gap:6px 15px;flex-wrap:wrap;font-size:14px}
.progress-line strong{color:#116653;font-size:16px}.progress-line small{margin:0}
.summary progress{margin-top:12px;width:100%;height:7px;accent-color:var(--teal)}
.summary .conditions{margin:9px 0 12px}
.measures{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
.measures button{background:#f3f7f9;color:#3f5c67;display:flex;align-items:center;gap:6px;justify-content:space-between;flex-wrap:wrap;padding:9px 12px;border-color:#dce6e9}
.measures b{font-size:19px;font-variant-numeric:tabular-nums;line-height:1.35}
.measures .flag{color:#93440e;background:#fff6ed;border-color:#f0d7bd}
.measures button[aria-pressed=true]{background:#08665d;border-color:#08665d;color:#fff}
.measures button:hover{box-shadow:inset 0 0 0 1px currentColor}
.summary .stop,.set-report .note{padding:9px 12px;margin:11px 0 0;line-height:1.65;font-size:13px;color:#8a431a;background:#fff5e9;border-radius:6px}
.set-report .note{color:#2a5c60;background:#eef7f6}
.source-list{margin-top:9px}
.register-plan{margin:0 0 10px;padding:4px 12px;background:#eef6f7;border-radius:6px}
.register-plan pre{color:#294f60;font:13px/1.7 Consolas,monospace;white-space:pre-wrap;max-height:220px;overflow:auto;overflow-wrap:anywhere}
.set-report summary{font-size:13px;color:#305e6a;line-height:1.6;padding:5px 0}
.file,.finding,.audit article,.sheet-row{padding:11px 0;border-top:1px solid var(--edge);font-size:13px;line-height:1.55}
.finding{display:grid;grid-template-columns:115px minmax(0,1fr) auto;gap:12px;align-items:center}
.finding .badge,.file .badge{justify-self:start}
.locations{display:flex;flex-wrap:wrap;gap:5px;margin-top:5px}
.set-report .locations button{font-size:12px;padding:3px 7px;border:1px solid #d9e6e9;background:#f5f9fa;min-height:28px;color:#26596a;overflow-wrap:anywhere;white-space:normal;line-height:1.5}
.set-report .locations button:hover{color:#06645c;border-color:#50a398}
.finding strong{font-size:14px;font-weight:500;color:#233f4e}
.set-report .more{color:#14685e;background:none;border:0;padding:0}
.sheet-row{display:grid;grid-template-columns:minmax(135px,1.5fr) minmax(115px,1.2fr) minmax(65px,.72fr) minmax(80px,.9fr) minmax(80px,.84fr) 62px;align-items:center;gap:12px}
.column-labels{background:#f4f8fa;color:#4e6a76;font-size:12px;margin-inline:-18px;padding-inline:18px}
.row-tabs,.select-pages{margin:0 0 12px}
.row-tabs button[aria-pressed=true]{background:#08665d;border-color:#08665d;color:#fff}
.table-panel{scroll-margin-top:80px}
.origin{display:flex;gap:9px;align-items:center;min-width:0}
.origin>div{min-width:0}.origin input{flex:none;margin:0;width:17px;height:17px;accent-color:var(--teal)}
.sheet-row .open{color:#096657;border-color:#c3ded8}
.sheet-row .number{font-variant-numeric:tabular-nums}
.proof h2{color:#116653}.proof .buttons{margin-top:9px}
.book .part{border-left:3px solid #378578;padding:7px 12px;margin:0 0 8px;background:#f3f8fa;font-size:14px;line-height:1.6}
.book .file>div{min-width:0;flex:1 1 215px}.set-report .needs-choice{font-weight:650;color:#964910}
.audit p,.proof p{font-size:14px;margin:5px 0;line-height:1.65}
.pager{justify-content:flex-end;padding-top:7px}
@container report (max-width:900px){.measures{grid-template-columns:repeat(3,minmax(0,1fr))}}
@container report (max-width:745px){
 .set-report .panel{padding:13px}
 .column-labels{display:none}
 .sheet-row:not(.column-labels){grid-template-columns:minmax(0,1fr) auto auto;gap:6px 12px}
 .origin{grid-area:1/1/2/4}.code{grid-area:2/1}.number{grid-area:2/2}.revision{grid-area:2/3}
 .state{grid-area:3/1/4/3}.open{grid-area:3/3}
 .finding{grid-template-columns:minmax(0,1fr) auto;gap:6px}
 .finding>div{grid-area:2/1}.finding>button{grid-area:1/2/3/3}
 .bar .buttons,.bar input{width:100%}
}
@container report (max-width:475px){
 .measures{grid-template-columns:repeat(2,minmax(0,1fr))}
 .set-report button{padding:6px 9px}.buttons{gap:6px}
 .progress-line>div:first-child{gap:5px 9px}
 .sheet-row .revision,.sheet-row .number{max-width:82px}
 .finding>div{grid-area:2/1/3/3}.finding>button{grid-area:1/2}
}
</style>
