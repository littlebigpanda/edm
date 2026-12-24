<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,nextTick} from 'vue';
import EdmIcon from './EdmIcon.vue';
import TitleSetGuide from './TitleSetGuide.vue';
import TitleSetCreate from './TitleSetCreate.vue';
import TitleSetReport from './TitleSetReport.vue';
const props=defineProps<{api:any;download:any;user:any;busy:boolean;initial?:any}>();
const emit=defineEmits(['open','standards','titles','remember']);
const id=ref(props.initial?.id||''),adding=ref(!!props.initial?.sources?.length);
const selected=ref(props.initial?.sources||[]),list=ref<any>(),loading=ref(false),error=ref(''),term=ref(''),applied=ref('');
const views:Record<string,string>={all:'全部',open:'未封存',reading:'识别中',failed:'识别失败',panel:'待选栏',paused:'已暂停',sealed:'已封存未建档',drafted:'已建档',split:'已拆页'};
const view=ref('all');
let lastPage=1;
function filterBy(key:string){
 if(work.value||!Object.hasOwn(views,key))return;
 view.value=key;void load()
}
function reset(){term.value='';filterBy('all')}
const work=computed(()=>props.busy||loading.value);
let live=true,seq=0,timer:ReturnType<typeof setInterval>|undefined;
function top(){void nextTick(()=>{if(live&&typeof window!=='undefined')window.scrollTo?.(0,0)})}
async function load(page=1,quiet=false){
 if(!live||id.value||adding.value||loading.value||document.hidden)return;
 const ticket=++seq,q=term.value.trim(),filter=view.value;
 if(!quiet){list.value=null;loading.value=true}
 error.value='';
 try{
  const result=await props.api('title-blocks/sets?'+new URLSearchParams({q,page:String(page),view:filter}));
  if(result.view!==filter||!result.totals)throw Error('筛选结果已变化，请刷新页面');
  if(live&&ticket===seq){list.value=result;applied.value=q;lastPage=result.page}
 }catch(e:any){
  if(live&&ticket===seq){list.value=null;error.value=e.message}
 }finally{if(live&&ticket===seq)loading.value=false}
}
function add(){seq++;loading.value=false;list.value=null;adding.value=true;selected.value=[];top()}
function open(pk:string){
 seq++;id.value=pk;list.value=null;loading.value=adding.value=false;selected.value=[];
 emit('remember',{id:pk});top()
}
async function back(){
 id.value='';adding.value=false;selected.value=[];term.value=applied.value;emit('remember',{});top();await load(lastPage)
}
function visibility(){
 if(document.hidden){seq++;loading.value=false;list.value=null}
 else void load(term.value.trim()===applied.value?lastPage:1)
}
onMounted(()=>{
 void load();timer=setInterval(()=>{if(list.value&&term.value.trim()===applied.value&&(list.value.totals.reading||list.value.items.some((r:any)=>r.pending)))void load(list.value.page,true)},4500);
 document.addEventListener('visibilitychange',visibility)
});
onBeforeUnmount(()=>{live=false;seq++;if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',visibility);list.value=null;selected.value=[]});
</script>
<template>
 <TitleSetCreate v-if="adding" :api="api" :initial="{sources:selected}" @created="open" @cancel="back"/>
 <TitleSetReport :initial-view="view" v-else-if="id" :key="id" :id="id" :api="api" :user="user" :download="download" @open="emit('open',$event,id)" @back="back"/>
 <section v-else class="sets-home">
  <header class="page-title">
   <div><h1>成套图纸识别</h1><p>逐页检查漏页、重号、图面版本和必填字段。仅显示本人当前有权核对的套图。</p></div>
   <div class="tools">
    <button :disabled="work" @click="emit('standards')">企业图框模板</button>
    <button :disabled="work" @click="emit('titles')">从任务选择</button>
    <button class="primary" :disabled="work" @click="add"><EdmIcon name="plus"/>新建成套识别</button>
   </div>
  </header>
  <TitleSetGuide/>
  <form class="panel tools query" @submit.prevent="load()">
   <label><EdmIcon name="search"/><input type="search" v-model="term" aria-label="搜索套图、图号或文件" maxlength="120" :disabled="work" placeholder="套图、图号、编号空间、文件或布局"></label>
   <button class="primary" :disabled="work">查询</button>
   <button type="button" :disabled="work" @click="reset">清空筛选</button>
   <button type="button" :disabled="work" @click="load(term.trim()===applied?list?.page||1:1)">刷新进度</button>
  </form>
  <nav class="view-tabs" v-if="list" aria-label="按套图状态筛选">
   <button v-for="(name,key) in views" :key="key" :disabled="work" :aria-pressed="view===key" @click="filterBy(String(key))">
    {{name}} <b>{{list.totals[key]}}</b>
   </button>
   <small>按当前查询跨页统计。同一套可有多种状态，已拆页包含在已建档中。</small>
  </nav>
  <p v-if="error" role="alert" class="notice error">{{error}}</p>
  <p v-if="loading" role="status">正在核对可用的成套任务…</p>
  <section v-if="list" class="panel">
   <div class="list-head"><h2>我的套图 <span>{{list.total}}</span></h2><small>识别进度自动更新</small></div>
   <div v-if="!list.items.length" class="empty"><EdmIcon name="title-block"/><h2>{{applied||view!=='all'?'未找到相符的套图':'尚未创建成套任务'}}</h2><p v-if="applied||view!=='all'">试试其他状态、关键词或清空筛选。</p><p v-else>可以上传一份多页 PDF，也可以把同一资料区的多份图纸放在一起核对。</p></div>
   <article v-for="row in list.items" :key="row.id" class="batch">
    <div class="batch-name"><strong>{{row.name}}</strong><small>{{row.scope_name}} · {{row.files}} 份原件 · {{row.template?row.template.name+' v'+row.template.version:row.smart?'智能匹配企业图框':row.matching?'自动匹配 · '+(row.vendor||'通用'):'自动定位'}}</small></div>
    <div class="progress">
     <div><span>{{row.ready}} / {{row.pages+row.unknown}} 页</span><small v-if="row.unknown">{{row.unknown}} 份页数待定</small><small v-else-if="row.failed">{{row.failed}} 页失败</small></div>
     <progress :class="{attention:row.failed||row.blocked}" :value="row.ready" :max="row.pages+row.unknown||1"></progress>
    </div>
    <div class="set-state"><span class="badge" :class="row.status==='SEALED'?'released':row.failed||row.stale?'void':row.pending||row.blocked?'review':'approved'">
     {{row.split_files?'已拆页建档':row.drafts?'已建档':row.status==='SEALED'?'已确认':row.status==='PAUSED'?'已暂停':row.pending?'识别中':row.stale?'来源变化':row.blocked?row.blocked+' 项待处理':'待确认'}}
    </span><small v-if="row.panel">待选栏 {{row.panel}} 页</small><small v-if="row.drafts">{{row.drafts}} 份草稿{{row.split_files?' · '+row.split_files+' 份拆页件':''}}</small><small v-else-if="row.missing_sheets">{{row.unresolved?'待核实':'缺'}} {{row.missing_sheets}} 张</small></div>
    <small>{{new Date(row.at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}}</small>
    <button :disabled="work" :aria-label="'打开套图 '+row.name" @click="open(row.id)">{{row.split_files?'拆页对照':row.status==='SEALED'?'查看结果':'打开核对'}}</button>
   </article>
   <div v-if="list.pages>1" class="tools pager"><button :disabled="work||list.page===1" @click="load(list.page-1)">上一页</button>{{list.page}} / {{list.pages}}<button :disabled="work||list.page===list.pages" @click="load(list.page+1)">下一页</button></div>
  </section>
 </section>
</template>
<style scoped>
.view-tabs{display:flex;align-items:center;flex-wrap:wrap;gap:7px;margin:0 0 15px}
.view-tabs button{display:inline-flex;gap:9px;align-items:center;font-size:13px;padding:7px 11px;min-height:36px;color:#325767;background:#fff}
.view-tabs b{font-variant-numeric:tabular-nums;color:#087167}
.view-tabs button[aria-pressed=true]{background:#08655b;color:white;border-color:#08655b}
.view-tabs button[aria-pressed=true] b{color:white}
.view-tabs small{flex-basis:100%;line-height:1.6}
.tools,.tools button,.query label,.list-head,.progress>div{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.tools button{min-height:38px;padding:7px 12px;justify-content:center}
.tools svg{width:17px;height:17px}
.sets-home .panel{padding:15px 18px;margin:0 0 13px}
.query label{position:relative;flex:1 1 220px;margin:0;min-width:0}
.query label svg{position:absolute;top:12px;left:11px;color:#53727c}
.query input{width:100%;padding:8px 10px 8px 36px;min-height:39px;font-size:14px}
.list-head,.progress>div{justify-content:space-between}
.list-head{margin:0 0 8px}.sets-home h2{margin:0;font-size:16px;color:#163945}.list-head span{color:#0a7168}
.sets-home small{display:block;font-size:12px;color:var(--muted);line-height:1.65;overflow-wrap:anywhere}
.batch{display:grid;grid-template-columns:minmax(200px,1.55fr) minmax(155px,1fr) 112px 145px auto;gap:18px;align-items:center;border-top:1px solid var(--edge);padding:15px 0;font-size:14px}
.batch-name{line-height:1.6;overflow-wrap:anywhere}.batch .badge{justify-self:start}.batch button{min-height:38px;padding:7px 12px}
.progress{min-width:0;font-variant-numeric:tabular-nums;font-size:13px}
.progress progress{width:100%;height:7px;border-radius:4px;accent-color:var(--teal)}
.empty{padding:40px 15px;text-align:center;line-height:1.7;color:#51707e}.empty svg{height:35px;width:35px;margin-bottom:8px}
.pager{justify-content:flex-end;margin-top:8px}
.progress progress::-webkit-progress-bar{background:#e7eef1;border-radius:9px}
.progress progress::-webkit-progress-value{background:#0b766e;border-radius:9px}
.progress progress.attention::-webkit-progress-value{background:#ce812d}
.progress progress{appearance:none;background:#e7eef1;border:none;display:block;margin-top:5px}
.set-state small{color:#8e4519}
@media(max-width:1100px){.batch{grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:6px 15px}.batch-name{grid-column:1/3}.batch .progress{grid-area:2/1}.batch>small{grid-area:2/2}.batch button{grid-area:2/3}}
@media(max-width:600px){.sets-home .panel{padding:12px}.batch{grid-template-columns:minmax(0,1fr) auto;gap:8px}.batch-name{grid-area:1/1}.batch .set-state{grid-area:1/2}.batch>small{grid-area:3/1}.batch button{grid-area:2/2/4/3;min-height:42px}.query label{flex-basis:100%}.tools button{padding:7px 10px}}
</style>
