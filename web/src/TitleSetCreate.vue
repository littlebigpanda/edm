<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref} from 'vue';
import {labels} from './title_fields';
import TitleLayoutMap from './TitleLayoutMap.vue';
import TitleSetFiles from './TitleSetFiles.vue';
import TitleSetGuide from './TitleSetGuide.vue';
import TitleSetRules from './TitleSetRules.vue';

const props=defineProps<{api:any;initial?:any}>();
const emit=defineEmits(['created','cancel']);
const rules=ref({mode:'drawing',namespace:'RT',directory:'',same_revision:false,expected_total:'',expected_revision:'',required:['code','title','revision','sheet','material']});
const catalog=ref<any>(),busy=ref(false),error=ref(''),name=ref(''),scope=ref<number>(),files=ref<File[]>([]);
const selection=ref('auto'),vendor=ref('');
const existing=ref<any[]>([...(props.initial?.sources||[])]);
const scopes=computed(()=>(catalog.value?.scopes||[]).filter((s:any)=>s.use));
const templates=computed<any[]>(()=>(catalog.value?.items||[]).filter((r:any)=>r.scope===scope.value&&r.can_use));
const vendors=computed(()=>Array.from(new Set<string>(templates.value.map(r=>r.vendor))));
const chosen=computed(()=>{
 const [kind,id]=selection.value.split('/');
 if(!id)return;
 return (kind==='standard'?templates.value:catalog.value?.personal||[]).find((v:any)=>v.id===id)
});
const selectedCount=computed(()=>files.value.length+existing.value.length);
const canSend=computed(()=>!!(scope.value&&catalog.value&&name.value.trim()&&selectedCount.value&&rules.value.namespace.trim()&&
 (selection.value==='auto'||selection.value==='smart'&&templates.value.length>0||(selection.value==='match'?vendors.value.includes(vendor.value):chosen.value))));
let live=true,seq=0,key='',previous='',sentFiles:File[]=[];
function reset(){selection.value='auto';vendor.value=''}
async function load(){
 const ticket=++seq;busy.value=true;error.value='';
 try{
  const data=await props.api('title-blocks/standards');
  if(!live||ticket!==seq)return;
  catalog.value=data;
  if(existing.value.length&&!scopes.value.some((s:any)=>s.id===existing.value[0].scope)){
   existing.value=[];error.value='原资料区已不可用，请返回图框任务重新核对。'
  }
  scope.value=existing.value[0]?.scope||scopes.value[0]?.id;
  reset()
 }catch(e:any){if(live&&ticket===seq){catalog.value=null;error.value=e.message}}
 finally{if(live&&ticket===seq)busy.value=false}
}
function template(){
 if(selection.value==='smart')return {kind:'smart'};
 if(selection.value==='auto')return {kind:'auto'};
 if(selection.value==='match')return {kind:'match',vendor:vendor.value};
 return {kind:selection.value.split('/')[0],id:chosen.value.id,version:chosen.value.version}
}
async function submit(){
 if(busy.value||!canSend.value)return;
 const data={name:name.value.trim(),scope:scope.value,rules:rules.value,template:template(),
  sources:existing.value.map((e:any)=>e.attachment?{attachment:e.attachment}:{intake:e.id})};
 const fingerprint=JSON.stringify(data);
 if(previous!==fingerprint||sentFiles.length!==files.value.length||sentFiles.some((f,i)=>f!==files.value[i])){
  previous=fingerprint;sentFiles=[...files.value];key=crypto.randomUUID();
 }
 const body=new FormData();body.append('data',JSON.stringify({...data,key}));files.value.forEach(f=>body.append('files',f));
 const n=++seq;busy.value=true;error.value='';
 try{
  const result=await props.api('title-blocks/sets',body);
  if(live&&seq===n)emit('created',result.id)
 }catch(e:any){
  if(live&&seq===n){
   error.value=e.message;
   if([401,403,404].includes(e.status)){catalog.value=null;existing.value=[];files.value=[]}
  }
 }finally{if(live&&seq===n)busy.value=false}
}
onMounted(load);onBeforeUnmount(()=>{live=false;seq++;files.value=[];sentFiles=[];catalog.value=null;existing.value=[]});
</script>
<template>
 <form class="make-set" @submit.prevent="submit">
  <header class="page-title"><div><h1>新建成套识别</h1><p>整套原件仅本人核对。识别后不会自动建档或更改既有图纸。</p></div>
   <button type="button" :disabled="busy" @click="emit('cancel')">返回套图列表</button>
  </header>
  <TitleSetGuide/>
  <p v-if="error" class="notice error" role="alert">{{error}}<button v-if="!catalog" type="button" @click="load">刷新</button></p>
  <p v-if="!catalog&&busy" role="status">正在核对可用的资料区和模板…</p>
  <fieldset v-if="catalog" :disabled="busy">
   <div class="make-columns">
    <section class="panel">
     <h2>原件清单 <span>{{selectedCount}} / 20</span></h2>
     <div class="inputs">
      <label>套图名称<input v-model="name" maxlength="120" required placeholder="如 驱动器外壳试制图"></label>
      <label>资料区<select required v-model="scope" :disabled="!!existing.length" @change="reset"><option v-for="s in scopes" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
     </div>
     <p v-if="!scopes.length" class="error">当前没有可建档、编辑和预览的资料区。</p>
     <ul v-if="existing.length">
      <li v-for="(item,i) in existing" :key="item.attachment||item.id">
       <div>{{item.filename}}<small>{{item.attachment?'现有草稿':'待建档'}} · 全部页</small></div>
       <button type="button" @click="existing.splice(i,1)">移除</button>
      </li>
     </ul>
     <TitleSetFiles v-model:files="files" :other="existing.length" :disabled="busy"/>
    </section>
    <section class="panel">
     <h2>图框与标题栏</h2>
     <label>读图方式<select v-model="selection" @change="vendor=vendors[0]||''">
      <option value="auto">自动定位标题栏</option>
      <option v-if="templates.length" value="smart">智能匹配企业标准图框</option>
      <option v-if="templates.length" value="match">按供应商、图幅和方向匹配</option>
      <optgroup v-if="templates.length" label="企业模板">
       <option v-for="t in templates" :key="t.id" :value="'standard/'+t.id">{{t.name}} · v{{t.version}} · {{t.paper||'不限图幅'}}</option>
      </optgroup>
      <optgroup v-if="catalog.personal.length" label="个人模板">
       <option v-for="t in catalog.personal" :key="t.id" :value="'personal/'+t.id">{{t.name}} · v{{t.version}}</option>
      </optgroup>
     </select></label>
     <template v-if="selection==='match'">
      <label>供应商或版式标识<select v-model="vendor"><option v-for="v in vendors" :key="v" :value="v">{{v||'通用（未填写）'}}</option></select></label>
      <p>按每页实际尺寸和宽高比匹配，多个候选时改用自动定位并提示核实。</p>
      <small v-for="t in templates.filter(v=>v.vendor===vendor)" :key="t.id">{{t.name}} v{{t.version}} · {{t.paper||'不限图幅'}} · {{t.config.aspect>=1?'横向':'纵向'}}</small>
     </template>
     <p v-else-if="selection==='smart'">按本区启用的模板逐页匹配块名、属性标记、图幅和位置。多栏或依据不足时保留原读数，请人工核对。</p>
     <div v-else-if="chosen" class="chosen-map">
      <div><TitleLayoutMap :config="chosen.config"/></div>
      <div><strong>{{chosen.name}} · v{{chosen.version}}</strong>
       <p>{{chosen.vendor||'通用'}} · {{chosen.paper||'不限图幅'}} · {{chosen.config.aspect>=1?'横向':'纵向'}}</p>
       <small>{{chosen.required?'模板必填 · '+chosen.required.map((k:string)=>labels[k]).join('、'):'个人框位'}}</small>
      </div>
     </div>
     <p v-else>适用于有图号、名称等文字标签的常见图框。无标签或固定版式，可在核对图上框选并共享位置后再套用。</p>
     <p>识别按页在本机执行。模板记录固定版本，导入后可逐页改读和补正。</p>
    </section>
   </div>
   <section class="panel">
    <h2>完整性检查</h2>
    <TitleSetRules :rules="rules"/>
   </section>
   <div class="submit-set"><span>{{busy?'正在接收并校验原件…':'提交后可离开页面，稍后在套图列表中查看进度。'}}</span>
    <button class="primary" :disabled="busy||!canSend">开始成套识别{{selectedCount?' · '+selectedCount+' 份':''}}</button>
   </div>
  </fieldset>
 </form>
</template>
<style scoped>
.make-set{max-width:1240px;margin:auto;overflow-wrap:anywhere}
.make-set fieldset{display:grid;gap:14px;grid-template-columns:minmax(0,1fr);border:none;margin:0;min-width:0;padding:0}
.make-columns{display:grid;grid-template-columns:1.18fr 1fr;gap:14px;min-width:0}
.make-set .panel{min-width:0;padding:18px 20px;margin:0}
.make-set h2{font-size:16px;margin:0 0 16px;display:flex;justify-content:space-between;align-items:center}
.make-set h2 span{font-size:13px;color:#52707d;font-weight:500}
.inputs{display:grid;gap:12px;grid-template-columns:1.4fr 1fr;min-width:0}
.make-set .inputs label,.make-columns>.panel>label{display:grid;gap:6px;margin:0 0 14px;font-size:13px;color:#365560;font-weight:500;min-width:0}
.inputs :is(input,select),.make-columns>.panel>label select{margin:0;width:100%;max-width:100%;min-width:0;padding:7px 10px;min-height:39px}
.make-set .panel p,.make-set small,.submit-set span{font-size:13px;line-height:1.65;color:#506b76}
.make-set small{display:block;font-size:12px}
.make-set ul{list-style:none;padding:0;max-height:170px;overflow:auto}
.make-set li,.submit-set,.chosen-map{display:flex;align-items:center;gap:12px;justify-content:space-between;flex-wrap:wrap}
.make-set li{padding:6px 0;border-bottom:1px solid #e4ebef;font-size:13px}
.chosen-map{background:#eff7f7;border-radius:8px;justify-content:start;padding:12px;margin:14px 0}
.chosen-map>div:first-child{width:118px;height:80px}.chosen-map>div+div{flex:1 1 120px;min-width:0}
.chosen-map p{margin:3px 0}
.submit-set{padding:6px 0 18px}.submit-set button{min-height:41px}
@media(max-width:940px){.make-columns{grid-template-columns:1fr}}
@media(max-width:580px){.make-set .panel{padding:14px}.inputs{grid-template-columns:1fr;gap:0}.submit-set button{width:100%}}
</style>
