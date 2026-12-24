<script setup lang="ts">
import CadStyles from './CadStyles.vue';
import CadDictionary from './CadDictionary.vue';
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
import EdmIcon from './EdmIcon.vue';
import TitleLayoutMap from './TitleLayoutMap.vue';
import TitleStandardForm from './TitleStandardForm.vue';
import TitleStandardReviews from './TitleStandardReviews.vue';
import {labels,timeText} from './title_fields';

const props=defineProps<{user:any;api:any;busy:boolean}>();
const emit=defineEmits(['titles','sets']);
const catalog=ref<any>(null),busy=ref(false),error=ref(''),notice=ref('');
const term=ref(''),scope=ref(''),status=ref('all'),history=ref<any>(),form=ref<any>(),hidden=ref(false);
const section=ref('library');
const locked=computed(()=>props.busy||busy.value);
const canUse=computed(()=>catalog.value?.scopes.some((s:any)=>s.use));
const visible=computed(()=>(catalog.value?.items||[]).filter((r:any)=>
 (!scope.value||String(r.scope)===scope.value)&&(status.value==='all'||r.active===(status.value==='active'))&&
 [r.name,r.description,r.vendor,r.scope_name,r.owner,r.paper].join(' ').toLowerCase().includes(term.value.trim().toLowerCase())));
const counts=computed(()=>catalog.value?.items.filter((r:any)=>r.active).length||0);
const required=(row:any)=>row.required.map((key:string)=>labels[key]).join('、');
let live=true,ticket=0, timer:ReturnType<typeof setInterval>|undefined;
async function read(quiet=false){
 if(!live||hidden.value||busy.value)return;
 busy.value=true;error.value='';const request=++ticket;
 if(!quiet){history.value=null;catalog.value=null}
 try{
  const data=await props.api('title-blocks/standards');
  if(!live||request!==ticket)return;
  if(quiet&&catalog.value&&JSON.stringify(catalog.value)!==JSON.stringify(data)){
   form.value=undefined;history.value=null;notice.value='模板或授权已变化，请按最新版本核对。'
  }
  catalog.value=data
 }catch(e:any){if(live&&request===ticket){catalog.value=null;form.value=null;history.value=null;error.value=e.message}}
 finally{if(live&&request===ticket)busy.value=false}
}
async function versions(row:any){
 if(locked.value)return;
 if(history.value?.id===row.id){history.value=null;return}
 const request=++ticket;busy.value=true;error.value='';history.value=null;
 try{
  const data=await props.api('title-blocks/standards/'+row.id);
  if(live&&request===ticket){
   if(data.id!==row.id||data.items[0]?.version!==row.version)throw Error('模板已变化，请刷新清单');
   history.value=data
  }
 }catch(e:any){if(live&&request===ticket){catalog.value=null;error.value=e.message}}
 finally{if(live&&request===ticket)busy.value=false}
}
function open(operation:string,entry?:any,restore?:any){
 if(locked.value||!catalog.value)return;
 form.value={operation,entry,restore};notice.value=error.value=''
}
async function saved(row:any){
 form.value=null;scope.value=term.value='';status.value='all';
 notice.value=row.submitted?'已提交文控复核，原有版式继续有效。':'已保存企业模板 v'+row.version+'，原有读图记录保持不变。';
 section.value=row.submitted?'mine':'library';await read()
}
function showLibrary(){section.value='library';notice.value='';void read()}
function hide(){
 hidden.value=document.hidden;
 if(hidden.value){ticket++;busy.value=false;catalog.value=null;history.value=null;form.value=null}
 else void read()
}
onMounted(()=>{void read();timer=setInterval(()=>{if(!form.value)void read(true)},45000);document.addEventListener('visibilitychange',hide)});
onBeforeUnmount(()=>{live=false;ticket++;if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',hide);catalog.value=null;history.value=null;form.value=null});
</script>
<template>
 <section class="standards">
  <header class="page-title">
   <div><h1>企业图框模板</h1><p>按资料区共享标题栏位置和字段规则，使用时固定模板版本。</p></div>
   <div class="tools">
    <button v-if="section!=='library'" :disabled="locked" @click="showLibrary">返回模板库</button>
    <button :disabled="locked" @click="read()"><EdmIcon name="updates"/>刷新</button>
    <button v-if="canUse" :disabled="locked" @click="emit('sets')">成套识别</button>
    <button class="primary" v-if="canUse&&section==='library'" :disabled="locked" @click="catalog.personal.length?open('create'):emit('titles')">
     <EdmIcon name="plus"/>{{catalog.personal.length?'从个人模板发布':'从图面制作模板'}}
    </button>
   </div>
  </header>
  <p class="notice" role="status" v-if="notice">{{notice}}</p>
  <p class="notice error" role="alert" v-if="error">{{error}}</p>
  <CadStyles v-if="catalog&&!hidden&&section==='library'" :api="api" :catalog="catalog" :busy="locked"/>
  <CadDictionary v-if="catalog&&!hidden&&section==='library'" :api="api" :catalog="catalog" :busy="locked"/>
  <TitleStandardReviews v-if="catalog&&!hidden" :catalog="catalog" :api="api" :section="section" :disabled="locked"
    @switch="(s:string)=>{section=s;history=null;notice=''}"
    @saved="(text:string)=>{notice=text;read()}" @refresh="read()"/>
  <template v-if="section==='library'">
  <section v-if="catalog" class="panel standard-filter">
   <div class="identity"><strong>{{catalog.company}}</strong><span>已启用 {{counts}} / {{catalog.items.length}}</span></div>
   <div class="tools">
    <input aria-label="搜索企业模板" v-model="term" type="search" placeholder="模板、供应商、图幅或制版人">
    <select aria-label="筛选共享资料区" v-model="scope"><option value="">全部可见资料区</option><option v-for="s in catalog.scopes" :value="String(s.id)" :key="s.id">{{s.name}}</option></select>
    <select aria-label="筛选启用状态" v-model="status"><option value="all">全部状态</option><option value="active">启用中</option><option value="inactive">已停用</option></select>
   </div>
   <p v-if="canUse">在「图框与标题栏」或「成套识别」打开任意核对图，框好位置后点击「共享当前版式」，也可以先保存为个人模板。</p>
   <p v-else>可管理已共享的版式设置。这里不展示制版用的原图及读数。</p>
  </section>
  <p v-if="busy&&!catalog" role="status">正在核对共享范围…</p>
  <div v-else-if="catalog&&!visible.length" class="panel blank">
   <EdmIcon name="title-block"/><h2>{{catalog.items.length?'没有匹配的企业模板':'暂无可见的企业模板'}}</h2>
   <button v-if="canUse" @click="emit('titles')">打开图面核对</button>
  </div>
  <article v-for="entry in visible" :key="entry.id" class="panel standard-card">
   <div class="standard-row">
    <div class="example"><TitleLayoutMap :config="entry.config"/></div>
    <div class="info">
     <div class="title"><h2>{{entry.name}}</h2><span class="badge" :class="{released:entry.active}">v{{entry.version}} · {{entry.active?'启用中':'已停用'}}</span></div>
     <p v-if="entry.block||entry.tags?.length">块名 {{entry.block||'不限'}} · 标记 {{entry.tags.join('、')||'不限'}}</p>
     <p>{{entry.scope_name}} · {{entry.vendor||'通用'}} · {{entry.paper||'不限图幅'}} · {{entry.config.aspect>=1?'横向':'纵向'}} · {{entry.config.rotation}}°</p>
     <p>必填 · {{required(entry)}}</p>
     <small v-if="entry.description">{{entry.description}}</small>
     <small>{{entry.actor}} 于 {{timeText(entry.at)}} 更新 · {{entry.reason}}</small>
     <small v-if="entry.approval" class="approved-note">已由 {{entry.approval.actor}} 于 {{timeText(entry.approval.at)}} 复核通过</small>
    </div>
    <div class="tools">
     <button :disabled="locked" @click="versions(entry)">{{history?.id===entry.id?'收起版本':'版本记录'}}</button>
     <template v-if="entry.can_change">
      <button :disabled="locked" @click="open('update',entry)">编辑</button>
      <button :disabled="locked" @click="open(entry.active?'disable':'enable',entry)">{{entry.active?'停用':'启用'}}</button>
     </template>
    </div>
   </div>
   <div v-if="history?.id===entry.id" class="history">
    <div v-for="rev in history.items" :key="rev.version" class="change">
     <div class="mini"><TitleLayoutMap :config="rev.config"/></div>
     <div><b>v{{rev.version}} · {{rev.name}} · {{rev.active?'启用':'停用'}}</b>
      <p>{{rev.vendor||'通用'}} / {{rev.paper||'不限图幅'}} · {{required(rev)}}</p>
      <small>{{rev.actor}} · {{new Date(rev.at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}} · {{rev.reason}}</small>
      <small v-if="rev.approval" class="approved-note">文控 {{rev.approval.actor}} · {{timeText(rev.approval.at)}} 通过 · {{rev.approval.reason}}</small>
     </div>
     <button v-if="entry.can_change&&rev.version!==entry.version" :disabled="locked" @click="open('restore',entry,rev)">恢复此版式</button>
    </div>
   </div>
  </article>
  </template>
  <TitleStandardForm v-if="form&&catalog" :api="api" :catalog="catalog" v-bind="form" @close="(refresh?:boolean)=>{form=null;if(refresh)read()}" @saved="saved"/>
 </section>
</template>
<style scoped>
.standards{min-width:0;overflow-wrap:anywhere}
.tools,.identity,.title,.change,.standard-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.tools button,.standard-filter input,.standard-filter select{min-height:38px;margin:0;display:inline-flex;align-items:center;gap:6px;max-width:100%;padding:7px 11px}
.tools button svg{width:16px;height:16px}
.standard-filter,.standard-card{padding:16px 19px;margin:0 0 13px}
.identity{justify-content:space-between;margin-bottom:12px;font-size:14px;color:#23515d}
.standard-filter input{flex:2 1 240px;min-width:0}.standard-filter select{flex:1 1 135px;min-width:0}
.standard-filter p,.standard-card p,.standard-card small,.identity span{font-size:13px;color:#506b76;line-height:1.6;margin:6px 0 0}
.standard-card small{display:block;font-size:12px;margin:4px 0 0}
.standard-row{gap:16px}.standard-row .info{flex:1 1 255px;min-width:0}
.example,.mini{display:grid;place-items:center;background:#f0f5f7;border-radius:7px;width:163px;height:116px;padding:10px}
.mini{width:88px;height:64px;padding:5px}
.title h2,.blank h2{font-size:17px;margin:0}
.change{border-top:1px solid #dce5e8;margin:12px 0 0;padding:11px 0 0;gap:12px}
.change>div:nth-child(2){flex:1 1 220px;min-width:0;font-size:14px}
.standard-card small.approved-note{color:#0a675d}
.blank{text-align:center;padding:45px 20px;color:#456673}.blank>svg{width:34px;height:34px}.blank h2{margin:12px 0 18px}
@media(max-width:620px){.standard-row{gap:10px}.example{width:100%;height:100px}.standard-card,.standard-filter{padding:13px}.standard-card .tools{width:100%}.standard-card .tools button{flex:1;justify-content:center}.mini{display:none}}
</style>
