<script setup lang="ts">
import {computed,onBeforeUnmount,ref,watch} from 'vue';
const props=defineProps<{api:any;user:any;boot:any;manifest?:any}>();
const emit=defineEmits(['created']);
const expanded=ref(false),pending=ref(false),error=ref(''),success=ref<any>(null),review=ref<any>(null);
const scopes=computed(()=>(props.boot.scopes||[]).filter((s:any)=>s.create));
const scope=ref(Number(scopes.value[0]?.id||0)),namespace=ref('RT'),code=ref(''),title=ref(''),reason=ref('');
const actions=ref<Record<string,any>>({}),term=ref(''),choices=ref<any>({attachments:[],documents:[]}),templates=ref<any[]>([]),more=ref(false);
const template=ref(''),source=ref(''),designationReason=ref(''),administration=ref<any>(null);
const physical=computed(()=>(props.manifest?.content?.entries||[]).filter((e:any)=>e.attachment_id));
const editable=computed(()=>props.user.actions.includes('edit')&&props.user.actions.includes('create'));
let epoch=0,request=0,alive=true,key='';
function invalidate(){epoch++;review.value=null;success.value=null;error.value='';key=''}
watch(()=>[props.user.id,props.user.role,props.manifest?.id],()=>{
 invalidate();expanded.value=false;template.value='';source.value='';term.value='';choices.value={attachments:[],documents:[]};templates.value=[];more.value=false;actions.value={};code.value='';title.value='';reason.value='';designationReason.value='';
 for(const e of physical.value)actions.value[e.path]={action:e.path===props.manifest?.content?.root_path?'copy':'reuse',code:'',attachment_id:''};
},{immediate:true,flush:'sync'});
watch(()=>[scope.value,namespace.value,code.value,title.value,reason.value,template.value,actions.value],invalidate,{deep:true,flush:'sync'});
watch(term,()=>{invalidate();choices.value={attachments:[],documents:[]};templates.value=[];more.value=false;source.value='';template.value=''});
watch(source,()=>{invalidate();administration.value=null},{flush:'sync'});
onBeforeUnmount(()=>{alive=false;invalidate()});
async function run(fn:()=>Promise<any>,receive:(value:any)=>void,retry=false){
 if(pending.value)return;
 const stamp=epoch,ticket=++request;pending.value=true;error.value='';
 try{const value=await fn();if(alive&&stamp===epoch)receive(value)}
 catch(e:any){if(alive&&stamp===epoch){if(!retry||e.status&&e.status<500)review.value=null;error.value=review.value&&retry?'尚未确认提交结果。保留当前预览，重试将核对同一回执。':e.message}}
 finally{if(alive&&ticket===request)pending.value=false}
}
function refresh(){
 invalidate();templates.value=[];more.value=false;choices.value={attachments:[],documents:[]};
 return run(async()=>{const q=encodeURIComponent(term.value);
   return Promise.all([props.api('engineering/references?q='+q),props.manifest?Promise.resolve({items:[]}):props.api('engineering/design-reuse/templates?q='+q)])},
 ([refs,catalog])=>{choices.value=refs;templates.value=catalog.items;more.value=!!catalog.more})
}
function toggle(){invalidate();expanded.value=!expanded.value;if(expanded.value)void refresh()}
function prefix(){return 'engineering/design-reuse/'+(props.manifest?'assemblies/'+props.manifest.id:'templates/'+template.value)}
function prepare(){
 invalidate();const input:any={scope_id:scope.value,namespace:namespace.value,title:title.value,reason:reason.value};
 if(props.manifest){
   input.item_code=code.value;input.actions=Object.fromEntries(physical.value.map((e:any)=>{const a=actions.value[e.path];return [e.path,a.action==='copy'?{action:'copy',code:a.code}:a.action==='replace'?{action:'replace',attachment_id:a.attachment_id}:{action:'reuse'}]}))
 }else input.code=code.value;
 return run(()=>props.api(prefix()+'/preview',input),value=>{review.value=value;key=crypto.randomUUID()})
}
function commit(){if(!review.value||!key)return;return run(()=>props.api(prefix()+'/commit',{token:review.value.token,key}),value=>{review.value=null;success.value=value},true)}
function inspectTemplate(){administration.value=null;return run(()=>props.api('engineering/design-reuse/templates/source/'+source.value),v=>administration.value=v)}
function publish(active:boolean){if(!administration.value)return;const version=administration.value.version;invalidate();administration.value=null;return run(()=>props.api('engineering/design-reuse/templates',{iteration_id:source.value,reason:designationReason.value,active,version}),value=>{templates.value=[];template.value='';success.value={designation:value.version}})}
</script>
<template><section class="panel reuse-panel">
 <button :disabled="pending" @click="toggle">{{expanded?'收起':manifest?'从此固定装配复用设计':'正式图纸原件模板'}}</button>
 <template v-if="expanded">
  <h3>{{manifest?'复用整套装配':'从已发布的模板建立图纸'}}</h3>
  <p v-if="manifest">新装配保留原包路径、配置和引用关系。复制为每个选定附件建立独立的待核验图纸，复用或替换则固定所选附件。虚拟件与压缩件保留来源声明。新装配须另行重开验证。</p>
  <p v-else>文控可将当前正式版登记为模板。换版后旧模板停止用于新建，文控可明确登记新版本。使用模板将保留原文件及相对路径，并生成新的待核验草稿。</p>
  <fieldset :disabled="pending"><label>查找候选图纸或模板<input v-model="term" maxlength="100" placeholder="名称或图号"></label><button @click="refresh">查询候选</button>
   <template v-if="!manifest"><p v-if="more">匹配超过 100 条，请缩小检索范围。</p>
    <label v-if="editable">选择模板<select v-model="template"><option value="">请选择</option><option v-for="t in templates" :key="t.id" :value="String(t.id)">{{t.code}} · {{t.title}} · {{t.revision}} · 模板版本 {{t.version}}</option></select></label>
    <details v-if="user.actions.includes('publish')"><summary>登记或停用原件模板</summary><label>图纸版本<select v-model="source"><option value="">选择当前正式版本</option><option v-for="d in choices.documents.filter((d:any)=>d.current_formal)" :key="d.id" :value="d.id">{{d.label}}</option></select></label>
     <button :disabled="!source" @click="inspectTemplate">核对登记状态</button><p v-if="administration">登记版本 {{administration.version}} · {{administration.active?'当前已启用':'当前未启用'}}</p>
     <details v-if="administration?.history?.length"><summary>最近的模板登记记录（最多 20 条）</summary><p v-for="row in administration.history" :key="row.version">版本 {{row.version}} · {{row.active?'启用':'停用'}} · {{new Date(row.time).toLocaleString()}} · {{row.actor}} · {{row.reason}}</p></details>
     <label>登记依据<input v-model="designationReason" maxlength="500"></label><button :disabled="!administration||!designationReason.trim()||administration.active" @click="publish(true)">登记为模板</button><button :disabled="!administration?.active||!designationReason.trim()" @click="publish(false)">停用模板</button></details>
   </template>
   <template v-if="editable&&(manifest||template)">
    <label>目标资料区<select v-model.number="scope"><option v-for="s in scopes" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
    <label>命名空间<input v-model="namespace" maxlength="40"></label><label>{{manifest?'新装配物料号':'新图号'}}<input v-model="code" maxlength="100"></label>
    <label>新名称<input v-model="title" maxlength="200"></label><label>建立原因<input v-model="reason" maxlength="500"></label>
    <div v-for="e in physical" :key="e.path" class="member"><strong>{{e.path}}</strong><select v-model="actions[e.path].action"><option value="copy">复制为新图纸</option><option value="reuse">复用固定版本</option><option value="replace">替换为其他固定附件</option></select>
     <input v-if="actions[e.path].action==='copy'" v-model="actions[e.path].code" maxlength="100" placeholder="独立新图号">
     <select v-if="actions[e.path].action==='replace'" v-model="actions[e.path].attachment_id"><option value="">选择保留原文件名的替代版本</option><option v-for="a in choices.attachments.filter((x:any)=>x.id!==e.attachment_id&&x.name===e.path.split('/').pop())" :key="a.id" :value="a.id">{{a.label}} · {{a.sha256.slice(0,12)}}</option></select>
    </div>
    <button :disabled="!scope||!code.trim()||!title.trim()||!reason.trim()" @click="prepare">预览固定来源与新设计</button>
   </template>
  </fieldset>
  <div v-if="review"><p><strong>核对后将建立新草稿</strong></p><template v-if="manifest"><p>{{review.item_code}} · {{review.title}} · {{review.configuration}}</p>
   <p v-for="r in review.entries" :key="r.path">{{r.path}} · {{({copy:'复制到 '+r.new_code,reuse:'复用',replace:'替换',declared:'保留参照说明'} as any)[r.action]}} · {{r.selected_code}} {{r.selected_sha256?.slice(0,12)}} · 上级引用 {{r.parents.join('、')||'装配根'}}</p></template>
   <template v-else><p>{{review.source.code}} → {{review.target.code}} · {{review.target.title}}</p><p v-for="f in review.files" :key="f.id">{{f.path}} · {{f.size}} 字节 · {{f.sha256.slice(0,12)}}</p></template>
   <button :disabled="pending" @click="commit">确认建立新草稿</button></div>
  <div v-if="success"><span v-if="success.designation">已记录模板版本 {{success.designation}}，请刷新候选。</span><button v-else @click="emit('created',success)">{{manifest?'查看新装配并登记重开核验':'查看新图纸草稿'}}</button></div>
  <p v-if="error" role="alert" class="error">{{error}}</p>
 </template>
</section></template>
<style scoped>.reuse-panel{padding:16px;margin:12px 0}.reuse-panel fieldset{border:0;padding:0;display:grid;gap:8px}.member{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.member strong{overflow-wrap:anywhere}.reuse-panel label{display:flex;gap:8px;align-items:center;flex-wrap:wrap}</style>
