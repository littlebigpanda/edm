<script setup lang="ts">
import {computed,ref,onMounted,onBeforeUnmount,nextTick} from 'vue';
import {labels} from './title_fields';
import TitleSetFiles from './TitleSetFiles.vue';
import TitleLayoutMap from './TitleLayoutMap.vue';
import TitleSetRules from './TitleSetRules.vue';

const props=defineProps<{api:any;batch:any;operation:string;source?:any;picked?:any[]}>();
const emit=defineEmits(['close','saved']);
const base='title-blocks/sets/'+props.batch.id;
const titles:Record<string,string>={ADD:'补入原件',REMOVE:'移出原件',RULES:'调整检查要求',RETRY:'重试全部失败页',BULK:'重读选中页',SEAL:'确认整套结果',DRAFT:'按核对结果建档'};
const form=ref<HTMLDialogElement>(),error=ref(''),busy=ref(false),plan=ref<any>(),accepted=ref(false);
const splitting=computed(()=>props.operation==='DRAFT'&&!!props.batch.split_sources?.length);
const splitOK=ref(false);
function validParts(result:any){
 if(!splitting.value)return !result.split_sources&&!result.groups?.some((g:any)=>g.files?.some((f:any)=>f.split));
 if(!Array.isArray(result.groups)||result.split_sources!==props.batch.split_sources.length||
    result.namespace!==props.batch.rules.namespace||result.category!==category.value)return false;
 const wanted=new Map<string,any>(props.batch.sources.map((s:any)=>[s.id,s]));
 const split=new Set<string>(props.batch.split_sources.map((s:any)=>s.id));
 const expected=new Map<string,any>(props.batch.items.map((r:any)=>[r.source+'/'+r.page,r]));
 let pages=0,files=0;
 const groups=new Set<string>();
 for(const group of result.groups){
  if(!group.code||groups.has(group.code)||!group.files?.length)return false;
  groups.add(group.code);
  let total=0;
  const inputs=new Set();
  for(const f of group.files){
   const src=wanted.get(f.id);
   if(!src||inputs.has(f.id)||!!f.split!==split.has(f.id)||src.sha256!==f.hash||!f.name)return false;
   inputs.add(f.id);
   if(f.split){
    if(!Array.isArray(f.source_pages)||!f.pages||f.pages!==f.source_pages.length||
       src.pages!==f.source_count||src.name!==f.source_name||!Number.isSafeInteger(f.bytes)||f.bytes<=0||
       !/^[a-f0-9]{64}$/.test(f.output_hash))return false;
    files++;pages+=f.pages
   }else if(f.pages!==src.pages||f.name!==src.name)return false;
   let last=0;
   for(const page of f.split?f.source_pages:Array.from({length:f.pages},(_,i)=>i+1)){
    const key=f.id+'/'+page,r=expected.get(key);
    if(!Number.isInteger(page)||page<=last||page>src.pages||!r||r.values.code!==group.code||
       r.values.title!==group.title||r.values.revision!==group.revision)return false;
    expected.delete(key);last=page;total++
   }
  }
  if(total!==group.pages)return false
 }
 return !expected.size&&files===result.split_files&&pages===result.split_pages
}
const additional=ref(props.operation==='ADD'?'original':'auto'),layouts=ref<any[]>([]);
const personal=ref<any[]>([]);
const selectedLayout=computed(()=>layouts.value.find(t=>t.id===additional.value)||personal.value.find(t=>'personal/'+t.id===additional.value));
const targets=computed(()=>props.operation==='BULK'?(props.picked||[]):props.batch.items.filter((r:any)=>r.status==='FAILED'));
const reviewed=computed(()=>targets.value.filter((r:any)=>r.confirmed).length);
const template=computed(()=>{
 if(additional.value==='auto')return {kind:'auto'};
 const option=selectedLayout.value;
 if(option)return {kind:additional.value.startsWith('personal/')?'personal':'standard',id:option.id,version:option.version};
 return null
});
function incompatible(row:any){
 const item=selectedLayout.value;
 if(!item||row.status!=='READY')return '';
 if(row.medium==='image'&&item.config.method==='text')return '纯图片需要自动定位或扫描识别';
 if(item.paper&&row.paper_measured&&item.paper!==row.paper)return '原件图幅与 '+item.paper+' 不符';
 if(row.width&&row.height){
  const aspect=item.config.rotation%180===row.rotation%180?row.width/row.height:row.height/row.width;
  if(Math.abs(item.config.aspect/aspect-1)>.05)return '请核实方向或宽高比'
 }
 return ''
}
const conflicts=computed(()=>targets.value.filter((r:any)=>incompatible(r)));
const reason=ref(''),files=ref<File[]>([]),rules=ref(JSON.parse(JSON.stringify(props.batch.rules)));
const category=ref(props.batch.categories.includes('机械零件')?'机械零件':props.batch.categories[0]);
const ready=computed(()=>!!reason.value.trim()&&!busy.value&&(props.operation!=='ADD'||files.value.length>0)
 &&(!['BULK','RETRY'].includes(props.operation)||!!targets.value.length&&!!template.value&&!conflicts.value.length&&(!reviewed.value||accepted.value))
 &&(props.operation!=='ADD'||additional.value==='original'||!!template.value)
 &&(props.operation!=='RULES'||rules.value.namespace?.trim())&&(!plan.value||accepted.value&&(!splitting.value||splitOK.value)));
const button=computed(()=>plan.value?props.operation==='DRAFT'?(splitting.value?'确认拆页并建立草稿':'确认建为草稿'):'确认并封存':
 props.operation==='SEAL'?'预览整套结果':props.operation==='DRAFT'?(splitting.value?'预览拆页与建档明细':'预览建档明细'):'确认'+titles[props.operation]);
let alive=true,key='',signature='',last:File[]=[];
async function submit(){
 if(!ready.value)return;
 busy.value=true;error.value='';
 const version=props.batch.version,operation=props.operation,note=reason.value.trim();
 try{
  if(!plan.value&&['SEAL','DRAFT'].includes(operation)){
   const result=await props.api(base+(operation==='SEAL'?'/preview':'/draft-preview'),{version,reason:note,
     ...(operation==='SEAL'?{check_hash:props.batch.check_hash}:{category:category.value,...(splitting.value?{split:true}:{})})});
   if(!alive)return;
   if(!result.token||operation==='SEAL'&&result.check_hash!==props.batch.check_hash||
      operation==='DRAFT'&&(!result.groups?.length||!props.batch.seal?.proof||result.seal!==props.batch.seal.proof||!validParts(result)))throw Error('核对依据不一致，请刷新后重试');
   plan.value=result;accepted.value=splitOK.value=false;await nextTick();form.value?.scrollTo?.(0,0);return
  }
  let path='/change',payload:any={version,reason:note,operation};
  if(operation==='RULES')payload.rules=rules.value;
  if(operation==='REMOVE')payload.source=props.source.id;
  if(['BULK','RETRY'].includes(operation)){
   payload.operation='RETRY';payload.template=template.value;
   payload.pages=targets.value.map((r:any)=>({id:r.id,generation:r.generation}));
  }
  if(plan.value){
    path=operation==='SEAL'?'/seal':'/drafts';
    payload={token:plan.value.token,confirmed:true,...(splitting.value?{confirm_split:true}:{})}
  }else{
   const next=JSON.stringify([payload,additional.value]);
   if(next!==signature||files.value.length!==last.length||files.value.some((x,i)=>x!==last[i])){
    key=crypto.randomUUID();signature=next;last=[...files.value]
   }
   payload.key=key;
   if(operation==='ADD'){
    path='/add';const data=new FormData();
    const settings=template.value||undefined;
    data.append('data',JSON.stringify({version,reason:note,key,template:settings}));files.value.forEach(file=>data.append('files',file));payload=data
   }
  }
  const reply=await props.api(base+path,payload);
  if(!alive)return;
  if(reply.id!==props.batch.id||reply.operation!==(operation==='BULK'?'RETRY':operation))throw Error('办理回执不匹配，请返回整套记录重新核对');
  emit('saved',['BULK','RETRY'].includes(operation)?'已为 '+targets.value.length+' 页安排重读，其他页面保持原样。':operation==='DRAFT'?'已建立 '+reply.documents.length+' 份草稿，后续仍须正常送审。':operation==='SEAL'?'已确认并封存整套检查结果。':titles[operation]+'已记录。')
 }catch(e:any){
  if(!alive)return;
  if([401,403,404].includes(e.status)){emit('close',true);return}
  if(e.status===409){plan.value=null;accepted.value=splitOK.value=false}
  error.value=e.message
 }finally{if(alive)busy.value=false}
}
function cancel(){if(!busy.value)emit('close',!!error.value)}
onMounted(async()=>{
 form.value?.showModal();
 if(['ADD','BULK','RETRY'].includes(props.operation)){
  try{
   const data=await props.api('title-blocks/standards');
   if(alive){
    layouts.value=data.items.filter((t:any)=>t.scope===props.batch.scope&&t.can_use);
    personal.value=data.personal||[]
   }
  }catch(e:any){if(alive){if([401,403,404].includes(e.status))emit('close',true);else error.value=e.message}}
 }
});
onBeforeUnmount(()=>{alive=false;files.value=[];last=[];plan.value=null;form.value?.close()});
</script>
<template>
 <dialog ref="form" aria-labelledby="set-form-title" class="set-form" @cancel.prevent="cancel">
  <form @submit.prevent="submit">
   <header><div><h2 id="set-form-title">{{splitting?'自动拆页建档':titles[operation]}}</h2><small>{{batch.name}} · {{batch.scope_name}}</small></div>
    <button type="button" :disabled="busy" aria-label="关闭办理窗口" @click="cancel">×</button></header>
   <fieldset :disabled="busy">
    <template v-if="!plan">
     <template v-if="operation==='ADD'">
      <TitleSetFiles v-model:files="files" :other="batch.sources.length" :disabled="busy"/>
      <label>补件识别设置<select v-model="additional"><option value="original">沿用整套原设置</option>
       <option value="auto">自动定位</option>
       <optgroup v-if="layouts.length" label="企业模板"><option v-for="item in layouts" :key="item.id" :value="item.id">{{item.name}} · v{{item.version}}</option></optgroup>
       <optgroup v-if="personal.length" label="个人模板"><option v-for="item in personal" :key="item.id" :value="'personal/'+item.id">{{item.name}} · v{{item.version}}</option></optgroup>
      </select></label>
      <p>保留已核对的页面，加入后整套重新检查。原模板已变更或停用时请选择其他方式。</p>
     </template>
     <p v-if="operation==='REMOVE'">移出「{{source.name}}」的所有页面。移出后不再参与此套检查，原件、历史和档案保留。请确保不会遗漏应交付的图面。</p>
     <TitleSetRules v-if="operation==='RULES'" :rules="rules"/>
     <template v-if="operation==='RETRY'||operation==='BULK'">
      <label>重读方式<select v-model="additional">
       <option value="auto">自动定位</option>
       <optgroup v-if="layouts.length" label="企业模板"><option v-for="item in layouts" :key="item.id" :value="item.id">{{item.name}} · v{{item.version}}{{item.paper?' · '+item.paper:''}}</option></optgroup>
       <optgroup v-if="personal.length" label="个人模板"><option v-for="item in personal" :key="item.id" :value="'personal/'+item.id">{{item.name}} · v{{item.version}}</option></optgroup>
      </select></label>
      <div class="layout-card" v-if="selectedLayout">
       <div class="position"><TitleLayoutMap :config="selectedLayout.config"/></div>
       <div>
        <strong>{{template?.kind==='personal'?'个人':'企业'}}模板 · {{selectedLayout.name}} v{{selectedLayout.version}}</strong>
        <small>{{selectedLayout.paper||'不限图幅'}} · {{selectedLayout.config.aspect>=1?'横向':'纵向'}} · {{selectedLayout.config.method==='text'?'图内文字':selectedLayout.config.method==='ocr'?'扫描识别':'自动读取'}}</small>
        <small v-if="template?.kind==='personal'">仅本人试读，未共享给同事。</small>
        <small v-if="conflicts.length" role="alert" class="error">{{conflicts.length}} 页与模板不匹配，请换用其他模板或返回重新勾选。</small>
       </div>
      </div>
      <div>
       <h3>本次重读 {{targets.length}} 页 · 其中 {{reviewed}} 页已人工核实</h3>
       <p>仅重新识别下列页面。其他页面保持原样，识别完成后重新检查整套结果。</p>
       <div class="seal-items"><div v-for="item in targets" :key="item.id">
        <strong>{{item.filename}} · 第 {{item.page}} 页</strong>
        <small>{{item.status==='FAILED'?'识别失败':item.values.code||'未读到图号'}}{{item.paper?' · '+item.paper:''}}{{item.standard?' · 原模板 '+item.standard.name+' v'+item.standard.version:item.personal?' · 个人模板 '+item.personal.name+' v'+item.personal.version:''}}{{item.confirmed?' · 已人工核实':''}}</small>
        <small v-if="incompatible(item)" class="error">{{incompatible(item)}}</small>
       </div></div>
      </div>
      <label v-if="reviewed" class="ack"><input type="checkbox" v-model="accepted">我已核实范围。重读后保留原人工核对历史，本次结果需要重新核对。</label>
     </template>
     <p v-if="operation==='SEAL'">确认本套 {{batch.sources.length}} 份原件、{{batch.items.length}} 页的最终字段与检查结果。封存后不能再改动本套，不会自动建档或发布。</p>
     <template v-if="operation==='DRAFT'">
      <label>档案分类<select v-model="category"><option v-for="name in batch.categories" :key="name">{{name}}</option></select></label>
      <p v-if="splitting">按已核对的图号拆分 {{batch.split_sources.length}} 份合订 PDF。同图号的页面按原件页序合并，各档案只附对应页面。合订原件保留在本套，下载需有整套权限。</p>
      <p v-else>同一图号的各张归入同一档案，保留原文件和名称。</p>
      <p>存在同名附件、图号已占用或原件校验失败时，整批停止。</p>
     </template>
     <label>办理依据<textarea v-model="reason" required maxlength="500" rows="3" placeholder="请说明核对结果或本次操作的依据"></textarea></label>
    </template>
    <template v-else>
     <section v-if="operation==='SEAL'">
      <h3>{{plan.files}} 份原件 · {{plan.pages}} 页 · {{plan.codes}} 个图号</h3>
      <p>其中 {{plan.confirmed}} 页已单独人工核实，其余页面按本次整套确认保留识别值。</p>
      <p v-if="batch.split_sources?.length&&!batch.draft_notes?.length" class="attention">本套有 {{batch.split_sources.length}} 份多图号 PDF。封存后可预览拆页方案，请先确认各页的归属和次序。</p>
      <p v-for="note in batch.draft_notes" class="attention" :key="note">{{note}}</p>
      <p v-for="item in plan.warnings" class="attention" :key="item.id">{{item.message}}</p>
      <div class="seal-items"><div v-for="item in batch.items" :key="item.id">
       <strong>{{item.values.code}} · {{item.values.title}}</strong>
       <small>{{item.filename}} 第 {{item.page}} 页 · 张次 {{item.values.sheet||'未标'}} · 版本 {{item.values.revision}} · 材料 {{item.values.material||'未标'}}</small>
      </div></div>
     </section>
     <section v-else>
      <h3>{{plan.groups.length}} 份新档案 · {{plan.category}}</h3>
      <p v-if="splitting" class="attention">{{plan.split_sources}} 份合订 PDF · 原 {{plan.split_pages}} 页 → {{plan.split_files}} 份拆页文件。请按下表核对原页和新页的对应关系。</p>
      <article v-for="group in plan.groups" :key="group.code">
       <strong>{{plan.namespace}} / {{group.code}} · {{group.title}}</strong>
       <p :class="{attention:group.revision!=='A'}">图面版本 {{group.revision}} · 系统首版 A.1 草稿 · {{group.pages}} 页</p>
       <div v-for="file in group.files" :key="file.id" :class="{mapping:file.split}">
        <small v-if="file.split">{{file.source_name}} · 共 {{file.source_count}} 页</small>
        <strong v-if="file.split">原第 {{file.source_pages.join('、')}} 页 → {{file.pages===1?'新第 1 页':'新第 1 至 '+file.pages+' 页'}}</strong>
        <small>{{file.name}} · {{file.pages}} 页 {{file.from_intake?' · 完成原待建档任务':''}}</small>
        <details v-if="file.split"><summary>文件核验 · {{file.bytes.toLocaleString()}} 字节</summary>
         <small>原件 SHA-256 · {{file.hash}}</small><small>拆页件 SHA-256 · {{file.output_hash}}</small>
        </details>
       </div>
       <small v-if="Object.keys(group.attributes).length">写入的技术属性 · {{Object.entries(group.attributes).map(([k,v])=>(labels[k]||k)+' '+v).join(' / ')}}</small>
      </article>
      <p>仅写入本分类支持且各页一致的技术属性。原有图号与档案不变。新档案需要按正常流程审核、批准、发布。</p>
     </section>
     <p class="why">{{plan.reason}}</p>
     <label v-if="splitting" class="ack"><input type="checkbox" v-model="splitOK">我已逐项核对原页、顺序和图号，同意保留合订原件并将拆页 PDF 作为新档案附件。</label>
     <label class="ack"><input type="checkbox" v-model="accepted">{{operation==='SEAL'?'我已逐页核对原件与所列读数，确认封存整套记录。':'我已核对图号、原件、图面版本和系统修订，确认整批建立新草稿。'}}</label>
    </template>
    <p v-if="error" role="alert" class="error">{{error}}</p>
    <footer>
     <button type="button" @click="cancel">取消</button>
     <button type="button" v-if="plan" @click="plan=null;accepted=false;splitOK=false;error=''">返回修改</button>
     <button class="primary" :disabled="!ready">{{busy?'正在核对…':button}}</button>
    </footer>
   </fieldset>
  </form>
 </dialog>
</template>
<style scoped>
.set-form{padding:0;border:0;max-height:92dvh;width:min(690px,95vw);border-radius:12px;overflow:auto;color:#173d4a;overflow-wrap:anywhere}
.set-form .mapping{margin:7px 0;background:#f1f8f7;padding:9px 12px;border-left:3px solid #248879;line-height:1.75}
.set-form .mapping strong{color:#075e55;font-size:14px}
.set-form .mapping summary{font-size:12px;color:#356678;cursor:pointer}
.set-form::backdrop{background:#142c416b}
.set-form header,.set-form footer,.set-form .ack{display:flex;align-items:center;gap:12px;flex-direction:row}
.set-form header{justify-content:space-between;padding:16px 20px;border-bottom:1px solid var(--edge)}
.set-form header button{font-size:20px;border:0;background:none;padding:3px 10px}
.set-form fieldset{min-width:0;border:0;padding:16px 20px;margin:0;display:grid;grid-template-columns:minmax(0,1fr);gap:13px}
.set-form h2,.set-form h3{font-size:18px;margin:0 0 4px}
.set-form h3{font-size:16px}
.set-form p,.set-form small{font-size:14px;color:#536b77;line-height:1.65;margin:0}
.set-form small{display:block;font-size:12px}
.set-form article,.seal-items>div{padding:10px 0;border-bottom:1px solid var(--edge);font-size:14px}
.seal-items{max-height:36vh;overflow:auto}
.set-form label{display:grid;gap:7px;font-size:13px;font-weight:500;line-height:1.6;margin:0}
.set-form .ack{font-size:14px;color:#134f49}
.ack input{flex:none;margin:0;width:17px;height:17px}
.set-form footer{margin:0;padding:0;justify-content:flex-end;flex-wrap:wrap;gap:8px}
.set-form footer button{padding:8px 12px;min-height:39px}
.set-form .attention{color:#924019}.set-form .error{color:#a4291a}
.layout-card{display:grid;grid-template-columns:minmax(65px,20%) minmax(0,1fr);align-items:center;gap:11px;background:#f2f7f7;padding:10px;border-radius:7px;font-size:13px}
.layout-card .position{height:64px}
.set-form .why{padding:10px 12px;background:#f1f7f7;border-radius:6px;color:#2c545c}
@media(max-width:560px){.set-form fieldset,.set-form header{padding:13px}}
</style>
