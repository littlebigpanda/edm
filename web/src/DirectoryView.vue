<script setup lang="ts">
import {computed,ref,onMounted,onBeforeUnmount,nextTick,watch} from 'vue';
import EdmIcon from './EdmIcon.vue';

const props=defineProps<{api:any;user:any;companies:boolean;busy:boolean;initialCompany?:number}>();
const emit=defineEmits(['go','changed']);
const pending=ref(false),saving=ref(false),error=ref(''),notice=ref(''),issue=ref('');
const model=ref<any>(null),query=ref(''),company=ref<number|''>(props.initialCompany||''),department=ref<number|''>(''),post=ref(''),state=ref('');
const page=ref(1),limit=20,modal=ref<HTMLDialogElement>(),mode=ref(''),entry=ref<any>(),form=ref<any>({});
const grantInfo=ref<any>(null),grantError=ref(''),loadingGrants=ref(false);
const url=()=>props.companies?'administration/companies':'administration/users';
const records=computed<any[]>(()=>model.value?.[props.companies?'items':'users']||[]);
const waiting=computed(()=>props.busy||pending.value||saving.value);
const roles=computed<any[]>(()=>model.value?.roles||[]);
const names=computed(()=>Object.fromEntries(roles.value.map((r:any)=>[r.key,r.name])));
const orgName=(id:number)=>model.value?.companies.find((org:any)=>org.id===id)?.name||'未指定公司';
const deptName=(id:number)=>model.value?.departments.find((d:any)=>d.id===id)?.name||'未指定部门';
const departments=(id:number|'')=>(model.value?.departments||[]).filter((d:any)=>!id||d.company_id===id);
const totals=computed(()=>({enabled:records.value.filter(r=>r.is_active).length,pending:records.value.filter(r=>r.must_change_password&&r.is_active).length,
 noGroup:records.value.filter(r=>r.is_active&&!r.groups?.length).length,disabled:records.value.filter(r=>!r.is_active).length}));
const filtered=computed(()=>records.value.filter(row=>{
 const text=query.value.trim().toLowerCase();
 if(props.companies)return row.name.toLowerCase().includes(text);
 if(company.value&&row.profile__company_id!==company.value||department.value&&row.profile__department_id!==department.value||
   post.value&&row.profile__role!==post.value)return false;
 if(state.value==='disabled'&&row.is_active||state.value==='enabled'&&!row.is_active||
    state.value==='pending'&&(!row.is_active||!row.must_change_password)||state.value==='noGroup'&&(!row.is_active||row.groups.length))return false;
 return [row.first_name,row.username,...row.groups.map((g:any)=>g.name)].some(v=>v.toLowerCase().includes(text))
}));
const pages=computed(()=>Math.max(1,Math.ceil(filtered.value.length/limit)));
const slice=computed(()=>filtered.value.slice((page.value-1)*limit,page.value*limit));
const hasFilter=computed(()=>!!(query.value||company.value||department.value||post.value||state.value));
const ownerChanged=computed(()=>!props.companies&&mode.value==='edit'&&entry.value&&(
 (entry.value.profile__company_id||'')!==form.value.company_id||(entry.value.profile__department_id||'')!==form.value.department_id));
const title=computed(()=>({add:'新增'+(props.companies?'公司':'用户'),edit:'编辑'+(props.companies?'公司':'用户'),
 delete:'删除'+(props.companies?'公司':'用户'),groups:'分配权限',active:entry.value?.is_active?'停用用户':'启用用户'} as any)[mode.value]);
const verifyName=computed(()=>entry.value?.[props.companies?'name':'username']||'');
const grantsVisible=computed(()=>!props.companies&&['add','edit','groups'].includes(mode.value));
const selectedRole=computed(()=>roles.value.find(r=>r.key===form.value.role));
const stats=computed(()=>[['','全部用户',records.value.length],['enabled','已启用',totals.value.enabled],['pending','待改密',totals.value.pending],
 ['noGroup','未分组',totals.value.noGroup],['disabled','已停用',totals.value.disabled]]);
const actionLabels:Record<string,string>={view:'查看',preview:'预览',history:'历史版本',download:'下载原件',download_pdf:'下载正式 PDF',create:'建档',edit:'编辑检入',
 submit:'送审',review:'审核',approve:'批准',publish:'发布',void:'作废',manage:'组织管理',audit:'审计',unlock:'强制解锁',
 manufacturing_use:'制造领用',manufacturing_export:'制造导出'};
const labels=(keys:string[])=>keys.map(k=>actionLabels[k]||k).join('、');
const inUse=(r:any)=>Object.values(r.counts).some(n=>Number(n)>0);
const countKeys=['用户','部门','图纸','资料区','物料'];
let active=true,ticket=0,accessTicket=0,debounce:ReturnType<typeof setTimeout>|undefined;
function reset(){query.value='';post.value='';department.value='';company.value='';state.value='';page.value=1}
watch([query,department,company,post,state],()=>page.value=1);
function close(){
 ++accessTicket;clearTimeout(debounce);modal.value?.close();mode.value='';form.value={};entry.value=null;
 grantInfo.value=null;grantError.value=issue.value='';loadingGrants.value=false
}
async function load(){
 const id=++ticket;pending.value=true;error.value='';
 try{
  const data=await props.api(url());
  if(!active||id!==ticket)return;
  model.value=data;page.value=Math.min(page.value,pages.value)
 }catch(e:any){if(active&&id===ticket){model.value=null;error.value=e.message;close()}}
 finally{if(id===ticket)pending.value=false}
}
function open(action:string,row?:any){
 if(waiting.value||row?.self)return;
 notice.value=issue.value='';mode.value=action;entry.value=row;
 const onlyCompany=model.value.companies?.length===1?model.value.companies[0].id:'';
 form.value={name:row?.name||row?.first_name||'',username:row?.username||'',password:'',role:row?.profile__role||'engineer',
  company_id:row?(row.profile__company_id||''):(company.value||onlyCompany),department_id:row?.profile__department_id||'',
  groups:row?.groups?.map((g:any)=>g.id)||[],active:row?.is_active??true,reason:'',confirm:'',confirm_reassignment:false};
 void nextTick(()=>{if(active&&mode.value){modal.value?.showModal();modal.value?.scrollTo({top:0})}})
}
function changedOrg(clearDepartment:boolean){
 if(clearDepartment)form.value.department_id='';
 if(mode.value==='edit'){form.value.groups=[];form.value.confirm_reassignment=false}
}
function preview(){
 const id=++accessTicket;
 clearTimeout(debounce);grantInfo.value=null;grantError.value='';
 if(!grantsVisible.value||!form.value.role||!model.value)return;
 loadingGrants.value=true;
 const data={operation:'preview',state:model.value.state,role:form.value.role,groups:[...form.value.groups]};
 debounce=setTimeout(async()=>{
  try{
   const result=await props.api(url(),data);
   if(active&&id===accessTicket)grantInfo.value=result
  }catch(e:any){
   if(active&&id===accessTicket){
    if(e.status===401||e.status===404){model.value=null;close();error.value=e.message}
    else grantError.value=e.message
   }
  }finally{if(id===accessTicket)loadingGrants.value=false}
 },160)
}
watch(()=>[mode.value,form.value.role,form.value.groups?.join(',')],preview);
const submitDisabled=computed(()=>waiting.value||!form.value.reason?.trim()||
 mode.value==='delete'&&form.value.confirm!==verifyName.value||
 grantsVisible.value&&(!selectedRole.value||!grantInfo.value||!!grantError.value||loadingGrants.value)||
 ownerChanged.value&&form.value.groups.length&&!form.value.confirm_reassignment);
async function save(){
 if(submitDisabled.value||!mode.value)return;
 const f=form.value,op=mode.value,row=entry.value;
 const data:any={operation:op,id:row?.id,reason:f.reason.trim(),state:props.companies?row?.state:model.value.state,expected_state:row?.expected_state};
 if(op==='delete')data.confirm=f.confirm;
 else if(op==='active')data.active=!row.is_active;
 else if(props.companies)data.name=f.name.trim();
 else if(op==='groups')data.groups=f.groups;
 else Object.assign(data,{...f,company_id:f.company_id||null,department_id:f.department_id||null});
 const resultLabel=title.value, identity=props.companies?f.name:f.username;
 const id=ticket;
 issue.value='';saving.value=true;
 try{
  await props.api(url(),data);
  if(!active||id!==ticket)return;
  close();
  if(op==='add'||op==='edit'&&query.value){reset();query.value=identity.trim()}
  if(op==='delete'&&query.value.trim()===identity.trim())query.value=''
  if(op==='active'&&state.value)state.value=''
  await load();
  if(active){notice.value=resultLabel+'成功 · '+identity;if(props.companies)emit('changed')}
 }catch(e:any){
  if(active&&id===ticket){
   if([401,403,404].includes(e.status)){close();error.value=e.message;model.value=null}
   else{issue.value=e.message;form.value.password=''}
  }
 }finally{if(active)saving.value=false}
}
function visibility(){
 if(document.hidden){++ticket;close();model.value=null;notice.value='';pending.value=false}
 else void load()
}
onMounted(()=>{void load();document.addEventListener('visibilitychange',visibility)});
onBeforeUnmount(()=>{active=false;++ticket;close();document.removeEventListener('visibilitychange',visibility)});
</script>
<template>
<section class="directory">
 <header class="dir-header">
  <div><h1>{{companies?'公司管理':'用户管理'}}</h1>
   <p>{{companies?'核对公司名下的用户、部门、资料区和图纸归属。':'新增账号、调整岗位和分配用户组。点击“权限”核对可访问的资料区。'}}</p>
  </div>
  <div class="dir-tools">
   <button :disabled="waiting" @click="load"><EdmIcon name="updates"/>刷新</button>
   <button class="primary" :disabled="waiting||!model" @click="open('add')"><EdmIcon name="plus"/>{{companies?'新增公司':'新增用户'}}</button>
  </div>
 </header>
 <p v-if="error" class="dir-msg error" role="alert">{{error}}</p>
 <p v-if="notice" class="dir-msg success" role="status">{{notice}}</p>
 <template v-if="model">
  <div v-if="!companies" class="dir-counts" aria-label="用户状态">
   <button v-for="s in stats" :key="s[0]" :aria-pressed="state===s[0]" @click="state=String(s[0])"><span>{{s[1]}}</span><strong>{{s[2]}}</strong></button>
  </div>
  <div class="panel dir-list">
   <div class="dir-filter">
    <label class="dir-find"><EdmIcon name="search"/><input v-model="query" type="search" :aria-label="companies?'搜索公司':'搜索用户'" :placeholder="companies?'搜索公司名称':'姓名、登录账号或用户组'"></label>
    <template v-if="!companies">
     <select v-model="company" aria-label="公司筛选" @change="department=''"><option value="">全部公司</option><option v-for="c in model.companies" :key="c.id" :value="c.id">{{c.name}}</option></select>
     <select v-model="department" aria-label="部门筛选"><option value="">全部部门</option><option v-for="d in departments(company)" :value="d.id" :key="d.id">{{d.name}}</option></select>
     <select v-model="post" aria-label="岗位筛选"><option value="">全部岗位</option><option v-for="r in roles" :key="r.key" :value="r.key">{{r.name}}</option></select>
    </template>
    <button v-if="hasFilter" @click="reset">重置</button>
    <span class="dir-total">{{filtered.length}} {{companies?'家公司':'人'}}</span>
   </div>
   <p v-if="!filtered.length" class="dir-empty">没有符合条件的{{companies?'公司':'用户'}}。<button v-if="hasFilter" @click="reset">查看全部</button></p>
   <template v-else-if="companies">
    <article class="dir-company" v-for="item in slice" :key="item.id">
     <div class="dir-heading"><span class="dir-symbol"><EdmIcon name="companies"/></span><h2>{{item.name}}</h2>
      <button :disabled="waiting" @click="open('edit',item)">编辑公司</button>
      <button :disabled="waiting||inUse(item)||records.length<2" class="danger" @click="open('delete',item)">删除公司</button>
     </div>
     <div class="dir-usage"><div v-for="k in countKeys" :key="k"><span>{{k}}</span><b>{{item.counts[k]||0}}</b></div></div>
     <div class="dir-tip"><span>{{records.length===1?'系统需保留至少一家公司。':inUse(item)?'仍有关联数据，移交完成后才能删除。':'没有关联数据，可删除空公司。'}}</span>
      <button @click="emit('go','users',item.id)">管理用户 <EdmIcon name="right"/></button></div>
    </article>
   </template>
   <template v-else>
    <div class="dir-line dir-cols"><span>姓名 / 登录账号</span><span>公司 / 部门</span><span>岗位 / 用户组</span><span>状态</span><span>操作</span></div>
    <article class="dir-line" v-for="u in slice" :key="u.id">
     <div class="dir-person"><span class="dir-symbol">{{(u.first_name||u.username).slice(0,1)}}</span><div>
      <strong>{{u.first_name||u.username}}</strong><small>{{u.username}}</small></div></div>
     <div class="dir-org">{{orgName(u.profile__company_id)}}<small>{{deptName(u.profile__department_id)}}</small></div>
     <div class="dir-role"><b>{{names[u.profile__role]||'岗位已停用'}}</b><small>{{u.groups.map((g:any)=>g.name).join('、')||'未分配用户组'}}</small></div>
     <div class="dir-state"><span :class="u.is_active?u.must_change_password?'wait':'ok':'off'">{{u.is_active?u.must_change_password?'待改密':'已启用':'已停用'}}</span></div>
     <div class="dir-actions">
      <small v-if="u.self">当前登录账号</small>
      <template v-else>
       <button :disabled="waiting" @click="open('edit',u)">编辑</button>
       <button :disabled="waiting" @click="open('groups',u)">权限</button>
       <button :disabled="waiting" @click="open('active',u)">{{u.is_active?'停用':'启用'}}</button>
       <button :disabled="waiting||u.used" :title="u.used?'账号有登录历史，请改用停用':'删除未使用的账号'" class="dir-danger" @click="open('delete',u)">删除</button>
      </template>
     </div>
    </article>
   </template>
   <footer v-if="pages>1"><button :disabled="page<=1" @click="page--">上一页</button> {{page}} / {{pages}} <button :disabled="page>=pages" @click="page++">下一页</button></footer>
  </div>
  <div class="dir-foot">
   <p>{{companies?'公司名称可维护，已有图纸的图号、修订和历史保持不变。':'只有未登录且没有业务关联的误建用户可以删除。已使用账号请停用，保留历史记录。'}}</p>
   <button @click="emit('go','configuration')">{{companies?'维护部门':'维护用户组'}}</button>
   <button v-if="!companies" @click="emit('go','admin')">管理资料授权</button>
  </div>

 </template>
 <div v-else-if="pending" class="panel dir-empty" role="status">正在读取管理数据…</div>
 <dialog ref="modal" class="dir-dialog" :aria-label="title" @cancel.prevent="!saving&&close()">
  <form v-if="mode&&model" @submit.prevent="save">
   <div class="dir-heading"><h2>{{title}}</h2><button type="button" aria-label="关闭" :disabled="saving" @click="close"><EdmIcon name="close"/></button></div>
   <fieldset :disabled="saving">
    <p v-if="entry" class="dir-ident">{{companies?entry.name:entry.first_name+' · '+entry.username}}</p>
    <template v-if="mode==='delete'">
     <p class="dir-warning">删除后无法在此恢复。{{companies?'只能删除没有关联用户和资料的空公司。':'仅可删除未使用的账号。已有使用记录的用户请停用。'}}</p>
     <label>输入{{companies?'公司全名':'登录账号'}}确认删除<input autocomplete="off" v-model="form.confirm" :placeholder="verifyName" required></label>
    </template>
    <p v-else-if="mode==='active'" class="dir-warning">{{entry.is_active?'停用后将无法登录。用户组和历史保留，附加岗位会撤回。':'启用后可按当前岗位和用户组访问资料。'}}</p>
    <label v-else-if="companies">公司名称<input v-model="form.name" required maxlength="100" autocomplete="off"></label>
    <template v-else>
     <div class="dir-inputs" v-if="mode!=='groups'">
      <label>姓名<input v-model="form.name" maxlength="150" required autocomplete="off" placeholder="员工姓名"></label>
      <label>登录账号<input v-model="form.username" :disabled="!!entry" required maxlength="150" autocomplete="off" placeholder="建立后不能更改"></label>
      <label>归属公司<select v-model="form.company_id" aria-label="归属公司" @change="changedOrg(true)"><option value="">集团 / 无公司</option><option v-for="c in model.companies" :key="c.id" :value="c.id">{{c.name}}</option></select></label>
      <label>部门<select v-model="form.department_id" :disabled="!form.company_id" aria-label="部门" @change="changedOrg(false)"><option value="">无部门</option><option v-for="d in departments(form.company_id)" :key="d.id" :value="d.id">{{d.name}}</option></select></label>
      <label>岗位<select aria-label="岗位" v-model="form.role" required><option v-for="r in roles" :key="r.key" :value="r.key">{{r.name}}</option></select></label>
      <label>{{entry?'重置密码（留空不变）':'初始密码'}}<input type="password" autocomplete="new-password" :required="!entry" v-model="form.password" minlength="12" maxlength="128" placeholder="12 至 128 位"></label>
     </div>
     <label v-if="mode==='add'" class="dir-check"><input type="checkbox" v-model="form.active">创建后启用，首次登录需修改密码</label>
     <p v-if="entry&&form.password" class="dir-warning">保存后旧密码失效，用户下次登录须修改密码。</p>
     <p v-if="ownerChanged" class="dir-warning">公司或部门变更后，旧组不会自动保留。请重新选择所需的组。</p>
     <section class="dir-access">
      <h3>用户组 <span>已选 {{form.groups.length}} 个</span></h3>
      <p class="dir-sub">岗位决定可做的操作，用户组决定可访问的资料范围。明确拒绝优先。</p>
      <div class="dir-groups">
       <label class="dir-check" v-for="g in model.groups" :key="g.id" :class="{picked:form.groups.includes(g.id)}">
        <input type="checkbox" v-model="form.groups" :value="g.id"><span>{{g.name}}<small>{{g.rules.length}} 条资料区规则 · {{g.objects}} 条对象规则</small></span>
       </label>
      </div>
      <label class="dir-check" v-if="ownerChanged&&form.groups.length"><input type="checkbox" v-model="form.confirm_reassignment">确认将以上用户组授予调动后的用户</label>
      <div class="dir-preview">
       <strong>{{selectedRole?.name||'岗位已失效'}} · 主岗位权限预览</strong>
       <p v-if="selectedRole">{{labels(selectedRole.actions)}}</p>
       <p v-if="loadingGrants">正在核对范围…</p><p v-else-if="grantError" class="error">{{grantError}}</p>
       <template v-else-if="grantInfo">
        <p v-if="!form.active">账号处于停用状态，启用后以下规则才生效。</p>
        <p v-if="!grantInfo.scopes.length">未获得资料区访问权。</p>
        <p v-for="s in grantInfo.scopes" :key="s.id"><b>{{s.name}}</b>　{{labels(s.actions)}}</p>
        <small>另有 {{grantInfo.object_rules}} 条对象规则。具体文件还受对象授权、资料状态和当前岗位限制。</small>
       </template>
      </div>
     </section>
    </template>
   </fieldset>
   <div class="dir-submit">
    <p v-if="issue" class="dir-msg error" role="alert">{{issue}}</p>
    <label>操作原因<input v-model="form.reason" maxlength="500" :disabled="saving" required placeholder="必填，请说明原因"></label>
    <button type="button" :disabled="saving" @click="close">取消</button>
    <button :class="mode==='delete'?'danger':'primary'" :disabled="submitDisabled">{{saving?'保存中…':mode==='delete'?'确认删除':mode==='active'?(entry.is_active?'确认停用':'确认启用'):mode==='groups'?'保存权限':'保存'}}</button></div>
  </form>
 </dialog>
</section>
</template>
<style scoped>
.directory{container:directory / inline-size;color:var(--ink);overflow-wrap:anywhere;min-width:0}
.dir-header,.dir-tools,.dir-heading,.dir-tip,.dir-foot,.dir-actions,.dir-submit,.dir-person,.dir-filter,.dir-list footer{display:flex;align-items:center;gap:10px}
.dir-header,.dir-heading,.dir-tip,.dir-foot,.dir-filter,.dir-actions{flex-wrap:wrap}
.dir-header,.dir-tip{justify-content:space-between}
.dir-header{margin-bottom:17px}.dir-header h1{font-size:24px;letter-spacing:0;margin:0 0 4px}
.directory p{margin:0;color:var(--muted);font-size:13px;line-height:1.65}
.directory :is(.dir-msg,.dir-warning,.dir-ident){padding:10px 14px;background:#eaf6f4;color:#175e5d;border-radius:7px;margin-bottom:14px}
.directory .dir-warning{color:#87531e;background:#fff3de}
.dir-counts,.dir-usage{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin-bottom:14px}
.dir-counts button{justify-content:space-between;gap:5px;padding:14px 16px;color:var(--muted);border-radius:10px}
.dir-counts strong{font:600 22px/1.25 system-ui;color:#224856}
.dir-counts button[aria-pressed=true]{border-color:#469e92;background:#e9f7f4;color:#116d60}
.dir-counts button[aria-pressed=true] strong{color:#076e63}
.dir-list{overflow:clip}
.dir-filter{padding:16px 18px}
.dir-filter .dir-find{position:relative;margin:0;min-width:155px;flex:1.7;display:flex;flex-direction:row;align-items:center}
.dir-find svg{position:absolute;left:11px;color:#617d87}
.dir-filter .dir-find input{padding-left:36px;width:100%;min-width:0;font-size:14px;font-weight:400}
.dir-filter select{width:auto;min-width:112px;flex:1;max-width:230px}
.dir-filter :is(input,select,button){min-height:38px}
.dir-total,.dir-tip,.dir-foot{font-size:13px;color:var(--muted)}
.dir-total{margin-left:auto;white-space:nowrap}
.dir-heading h2{flex:1;min-width:125px;margin:0;font-size:18px}
.dir-company{padding:20px;border-top:1px solid var(--edge)}
.dir-symbol{height:37px;width:37px;flex:none;display:grid;place-items:center;border-radius:12px;font-size:16px;background:#e7f5f3;color:var(--teal);font-weight:600}
.dir-usage{background:#f5f9fa;border-radius:8px;padding:15px 0;margin:16px 0;gap:0}
.dir-usage>div{padding-inline:18px;min-width:0;color:#50707a;font-size:13px}
.dir-usage>div+div{border-left:1px solid #d9e5e8}
.dir-usage b{display:block;color:#1c414d;font-size:20px}
.dir-tip button,.dir-foot button{border:0;background:none;color:var(--teal);font-weight:600;padding:6px 0}
.dir-line{display:grid;grid-template-columns:minmax(120px,1fr) minmax(160px,1.25fr) minmax(105px,1fr) 63px 204px;gap:13px;align-items:center;border-top:1px solid #e7edef;padding:14px 18px;font-size:13px}
.dir-line>*{min-width:0}.dir-line:hover{background:#f8fbfc}
.dir-line strong,.dir-line b{font-weight:580;font-size:14px}
.dir-line small,.dir-groups small,.dir-preview small{display:block;color:#526f7b;line-height:1.55;font-size:12px;margin-top:3px}
.dir-person>div{min-width:0}
.dir-person .dir-symbol{width:33px;height:33px;border-radius:50%}
.dir-cols{font-size:12px;color:#526873;background:#f4f8fa;padding-block:9px}
.dir-cols span:last-child{text-align:center}
.dir-actions{gap:3px;justify-content:flex-end}
.dir-actions button{border-color:transparent;background:none;font-weight:500;padding:6px 8px;color:#0a7167;line-height:1.5;min-height:34px}
.dir-actions button:hover{background:#e9f6f3}
.dir-actions .dir-danger{color:#ae4437}
.dir-actions small{margin-right:18px}
.dir-state span{padding:4px 8px;border-radius:5px;font-size:12px;white-space:nowrap}
.dir-state .ok{color:#136947;background:#e3f6ed}
.dir-state .wait{background:#fff0d8;color:#8d510e}
.dir-state .off{background:#edf0f3;color:#546774}
.dir-foot{margin:12px 0;gap:8px 16px}
.dir-foot p{margin-right:auto}
.dir-list footer{justify-content:center;padding:14px;border-top:1px solid var(--edge)}
.directory .dir-empty{text-align:center;padding:42px 15px}
.dir-dialog{width:min(685px,calc(100vw - 28px));max-height:92dvh;overflow:auto;color:var(--ink);padding:0;border-radius:14px;border:1px solid #dde7e9;box-shadow:0 22px 66px #122f3944}
.dir-dialog::backdrop{background:#0e2636a1}
.dir-dialog .dir-heading,.dir-submit{position:sticky;background:white;z-index:1;padding:14px 22px}
.dir-dialog .dir-heading{top:0;border-bottom:1px solid var(--edge)}
.dir-submit{bottom:0;border-top:1px solid var(--edge);justify-content:flex-end}
.dir-dialog .dir-heading button{padding:5px;border:0}
.dir-dialog fieldset{border:0;padding:16px 22px 0;min-width:0;margin:0}
.dir-dialog label{font-size:13px;margin:0 0 13px;min-width:0;gap:5px}
.dir-dialog input:not([type=checkbox]),.dir-dialog select{width:100%;font-size:14px;font-weight:400;padding:7px 10px;height:38px;min-width:0}
.dir-dialog .dir-check{display:flex;align-items:center;flex-direction:row;gap:9px;cursor:pointer;color:#224b55;font-weight:500}
.dir-dialog .dir-check input{width:16px;height:16px;flex:none;margin:0}
.dir-inputs,.dir-groups{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:15px}
.dir-access{border-top:1px solid var(--edge);padding-top:12px}
.dir-access h3{font-size:15px;margin:0 0 4px}
.dir-access h3 span{font-size:12px;font-weight:400;color:var(--teal);margin-left:7px}
.dir-groups{gap:7px;max-height:175px;overflow:auto;margin:10px 0 12px}
.dir-groups label.dir-check{border-radius:7px;background:#fafcfd;border:1px solid var(--edge);padding:9px 10px;margin:0}
.dir-groups .dir-check.picked{background:#eaf7f5;border-color:#58a69b}
.dir-groups small{font-weight:400;margin-top:1px}
.dir-preview{padding:12px 14px;margin-bottom:14px;background:#f1f7f9;border-radius:8px;font-size:13px}
.dir-preview p{margin-top:4px}
@container directory (max-width:830px){
 .dir-line{grid-template-columns:minmax(0,1.1fr) minmax(0,1fr) auto;gap:10px}
 .dir-person{grid-area:1/1/2/3}.dir-state{grid-area:1/3;text-align:right}
 .dir-org{grid-area:2/1}.dir-role{grid-area:2/2/3/4}
 .dir-actions{grid-area:3/1/4/4;border-top:1px dashed #e5ebef;padding-top:5px;justify-content:flex-start;gap:15px}
 .dir-cols{display:none}
 .dir-counts button{flex-direction:column-reverse;padding:10px 4px;font-size:13px}
 .dir-filter .dir-find{flex-basis:100%}
 .dir-filter select{max-width:none;min-width:100px}
}
@container directory (max-width:540px){
 .dir-counts{gap:5px}.dir-counts button{font-size:12px;padding:7px 1px}.dir-counts strong{font-size:19px}
 .dir-filter,.dir-line,.dir-company{padding:12px}
 .dir-filter{gap:6px}.dir-filter select{font-size:13px;padding:7px 6px;min-width:89px}
 .dir-header h1{font-size:21px}.dir-tools{flex:1;justify-content:space-between}
 .dir-company h2{font-size:16px;flex-basis:70%}
 .dir-usage>div{padding-inline:4px;text-align:center;font-size:12px}
 .dir-tip,.dir-foot{gap:7px 14px}.dir-actions{justify-content:space-between}
}
@media(max-width:550px){
 .dir-inputs,.dir-groups{grid-template-columns:minmax(0,1fr)}
 .dir-dialog fieldset{padding:12px 15px 0}
 .dir-dialog .dir-heading,.dir-submit{padding:11px 15px}
 .dir-submit label{flex-basis:100%}
 .dir-groups{max-height:201px}.dir-dialog{max-height:95dvh}
}
.dir-submit{align-items:end;flex-wrap:wrap;gap:8px 10px}
.dir-submit label{flex-grow:1;margin:0;min-width:130px}
.dir-submit .dir-msg{margin:0;flex-basis:100%}
.dir-submit button{height:38px}
.dir-dialog input[type=checkbox]{accent-color:var(--teal)}
.dir-groups label.dir-check{scroll-margin-block:8px}
.dir-list .dir-actions button:disabled{color:#5f727c}
.dir-dialog fieldset{padding-bottom:12px}
.dir-access .dir-preview{margin-bottom:0}
</style>
