<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,nextTick} from 'vue';
const props=defineProps<{api:(path:string,data?:any)=>Promise<any>,basket:any[],parameters:string,busy:boolean}>();
const emit=defineEmits(['basket','apply']);
const collections=ref<any[]>([]),team=ref<any>({items:[],groups:[],total:0,page_size:20}),page=ref(1),group=ref('');
const selected=ref<any>(null),collectionName=ref(''),collectionDescription=ref(''),replaceItems=ref(false);
const teamEdit=ref<any>(null),teamName=ref(''),teamDescription=ref(''),targetGroup=ref(''),replaceFilters=ref(false);
const error=ref(''),notice=ref(''),pending=ref(false),loading=ref(false),detailLoading=ref(false),deleteTarget=ref<any>(null);
const teamForm=ref<HTMLElement|null>(null);
let active=true,loadGeneration=0,detailGeneration=0;
const locked=computed(()=>pending.value||props.busy);
const states:Record<string,string>={HISTORICAL:'历史迭代',PENDING_REVIEW:'待审核',APPROVAL:'待批准',DRAFT:'草稿',REVIEW:'审核中',APPROVED:'待发布',RELEASED:'已发布',SUPERSEDED:'已替代',VOID:'已作废'};
function closeCollection(){detailGeneration++;selected.value=null;collectionName.value='';collectionDescription.value='';replaceItems.value=false;detailLoading.value=false;deleteTarget.value=null}
function closeTeam(){teamEdit.value=null;teamName.value='';teamDescription.value='';targetGroup.value='';replaceFilters.value=false;deleteTarget.value=null}
async function load(){
 const ticket=++loadGeneration;loading.value=true;error.value='';closeCollection();closeTeam();
 try{const [c,t]=await Promise.all([props.api('personal/collections'),props.api('team-searches?page='+page.value+(group.value?'&group='+group.value:''))]);if(active&&ticket===loadGeneration){collections.value=c.items;team.value=t}}
 catch(e:any){if(active&&ticket===loadGeneration){collections.value=[];team.value={items:[],groups:[],total:0,page_size:20};error.value=e.message}}
 finally{if(active&&ticket===loadGeneration)loading.value=false}
}
async function openCollection(row:any){
 if(locked.value)return;closeCollection();const ticket=detailGeneration;detailLoading.value=true;error.value='';notice.value='';
 try{const data=await props.api('personal/collections/'+row.id);if(active&&ticket===detailGeneration){selected.value=data;collectionName.value=data.name;collectionDescription.value=data.description}}
 catch(e:any){if(active&&ticket===detailGeneration)error.value=e.message}
 finally{if(active&&ticket===detailGeneration)detailLoading.value=false}
}
async function mutate(task:()=>Promise<any>,message:string){
 if(locked.value)return;pending.value=true;error.value='';notice.value='';
 try{await task();if(active){await load();notice.value=message}}
 catch(e:any){if(active)error.value=e.message}
 finally{if(active)pending.value=false}
}
function refs(rows:any[]){return rows.map(row=>({document_id:row.document_id,iteration_id:row.iteration_id}))}
async function saveCollection(){
 if(locked.value)return;
 const prior=selected.value;
 if(prior&&!replaceItems.value&&prior.unavailable_count){error.value='存在不可访问版本，请用当前下载清单明确替换，或保留原资料集。';return}
 const items=refs(!prior||replaceItems.value?props.basket:prior.items);
 if(!items.length){error.value='请先在图纸列表或详情中加入下载清单。';return}
 const payload={action:'save',name:collectionName.value,description:collectionDescription.value,items,...(prior?{version:prior.version}:{})};
 await mutate(()=>props.api('personal/collections'+(prior?'/'+prior.id:''),payload),'资料集已保存，原件与正式版本未改动。');
}
async function useCollection(){
 if(locked.value||!selected.value||selected.value.unavailable_count)return;
 const target={id:selected.value.id,version:selected.value.version};pending.value=true;error.value='';notice.value='';
 try{const data=await props.api('personal/collections/'+target.id,{action:'use',version:target.version});if(active){emit('basket',data.items);notice.value='已用资料集替换下载清单，请核对后下载。'}}
 catch(e:any){if(active){closeCollection();error.value=e.message}}
 finally{if(active)pending.value=false}
}
function editTeam(row:any){
 if(locked.value||!row.editable)return;closeTeam();teamEdit.value={...row,parameters:{...row.parameters}};teamName.value=row.name;teamDescription.value=row.description;targetGroup.value=String(row.group_id);
 nextTick(()=>{if(active)teamForm.value?.scrollIntoView({block:'nearest'})});
}
function currentParameters(){return Object.fromEntries(new URLSearchParams(props.parameters))}
function describe(parameters:any){
 const bits=[parameters.basis==='released'?'当前正式版':'当前工作版本'];
 if(parameters.q)bits.push('关键词：'+parameters.q);
 if(parameters.status)bits.push('状态：'+(states[parameters.status]||parameters.status));
 if(parameters.category)bits.push('分类：'+parameters.category);
 if(parameters.format)bits.push('格式：'+parameters.format);
 for(const [key,label] of Object.entries({scope:'资料区',owner:'归属公司',namespace:'编号空间',verification:'来源核验',created_from:'开始日期',created_to:'结束日期',lock:'检出状态',attributes:'技术属性',match:'检索方式',personal:'个人范围（按使用者）',author:'检入人',checked_from:'检入起始',checked_to:'检入结束',released_from:'发布起始',released_to:'发布结束',subtree:'下级资料区',sort:'排序'}))if(parameters[key]&&parameters[key]!=='[]')bits.push(label+'筛选已设置');
 return bits.join(' · ');
}
const chosenQuery=computed(()=>teamEdit.value&&!replaceFilters.value?teamEdit.value.parameters:currentParameters());
async function saveTeam(){
 if(locked.value)return;
 if(!targetGroup.value){error.value='请明确选择共享的用户组。';return}
 const prior=teamEdit.value,payload={action:'save',name:teamName.value,description:teamDescription.value,parameters:{...chosenQuery.value},group_id:Number(targetGroup.value),...(prior?{version:prior.version}:{})};
 await mutate(()=>props.api('team-searches'+(prior?'/'+prior.id:''),payload),'共用查询已保存，组内成员可按各自资料权限使用。');
}
async function useTeam(row:any){
 if(locked.value)return;const target={id:row.id,version:row.version};pending.value=true;error.value='';notice.value='';
 try{const data=await props.api('team-searches/'+target.id,{action:'use',version:target.version});if(active)emit('apply',data.parameters)}
 catch(e:any){if(active){team.value={items:[],groups:[],total:0,page_size:20};closeTeam();error.value=e.message}}
 finally{if(active)pending.value=false}
}
function askDelete(kind:string,row:any){if(!locked.value)deleteTarget.value={kind,id:row.id,version:row.version,name:row.name}}
async function remove(){
 if(locked.value||!deleteTarget.value)return;const target={...deleteTarget.value};
 await mutate(()=>props.api((target.kind==='collection'?'personal/collections/':'team-searches/')+target.id,{action:'delete',version:target.version}),'记录已删除，图纸原件和历史版本仍保留。');
}
function changePage(value:number){if(locked.value)return;page.value=value;load()}
onMounted(load);onBeforeUnmount(()=>{active=false;loadGeneration++;closeCollection();closeTeam();collections.value=[];team.value={items:[],groups:[],total:0,page_size:20}});
</script>
<template><section class="panel library-presets"><h2>个人资料集与团队共用查询</h2>
 <div class="action-row"><button :disabled="locked||loading" @click="load">{{loading?'正在刷新…':'刷新资料集与共用查询'}}</button></div>
 <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
 <section><h3>我的固定版本资料集</h3><p class="muted">保存当前下载清单，退出后仍可取用。每人最多 30 个资料集，每集最多 50 个版本。资料集只属于自己。</p>
  <div class="shortcut-list"><button v-for="row in collections" :key="row.id" :disabled="locked" @click="openCollection(row)">{{row.name}} · {{row.count}} 个版本</button></div>
  <p v-if="!collections.length&&!loading" class="muted">还没有资料集。先将图纸加入下载清单，再在下方命名保存。</p>
  <p v-if="detailLoading">正在核对已保存的版本…</p>
  <div v-if="selected" class="preset-detail"><h4>{{selected.name}} · 记录版本 {{selected.version}}</h4>
   <p v-if="selected.unavailable_count" class="error">其中 {{selected.unavailable_count}} 个已选版本当前不可访问，无法整集加入下载清单；下方仅显示可访问项。</p>
   <ul><li v-for="row in selected.items" :key="row.iteration_id">{{row.namespace}} / {{row.code}} · {{row.title}} · {{row.version}} · {{states[row.status]||row.status}} <strong v-if="row.current_release">当前正式版</strong></li></ul>
   <button class="primary" :disabled="locked||!!selected.unavailable_count" @click="useCollection">用此资料集替换下载清单</button>
   <button :disabled="locked" @click="askDelete('collection',selected)">删除此资料集</button>
   <div v-if="deleteTarget?.kind==='collection'&&deleteTarget.id===selected.id" class="preset-delete" role="alert"><p>确认删除“{{deleteTarget.name}}”？图纸原件不会删除。</p><button :disabled="locked" @click="remove">确认删除</button><button :disabled="locked" @click="deleteTarget=null">取消</button></div>
  </div>
  <form class="preset-form" @submit.prevent="saveCollection"><h4>{{selected?'维护所选资料集':'从当前下载清单新建资料集'}}</h4>
   <label>名称<input v-model="collectionName" :disabled="locked" maxlength="80" required></label><label>说明<input v-model="collectionDescription" :disabled="locked" maxlength="300"></label>
   <label v-if="selected" class="checkbox"><input v-model="replaceItems" type="checkbox" :disabled="locked">将已保存版本替换为当前下载清单（{{basket.length}} 个版本）</label>
   <p v-else class="muted">将保存当前清单的 {{basket.length}} 个固定版本。</p>
   <div class="action-row"><button :disabled="locked||detailLoading||(!selected&&!basket.length)">{{selected?'保存资料集修改':'保存为个人资料集'}}</button><button v-if="selected" type="button" :disabled="locked" @click="closeCollection">取消 / 新建资料集</button></div>
  </form>
 </section>
 <section><h3>团队共用查询</h3><p class="muted">共享名称、说明和筛选条件。成员使用时仍按本人权限检索，生产账号只取当前正式版。组内具备编辑或发布动作的成员共同维护这些查询。</p>
  <label>查看用户组<select v-model="group" :disabled="locked" @change="page=1;load()"><option value="">我的全部用户组</option><option v-for="g in team.groups" :key="g.id" :value="g.id">{{g.name}}</option></select></label>
  <div v-for="row in team.items" :key="row.id" class="team-query"><strong>{{row.name}}</strong><small>{{row.group}} · {{row.updated_by}} 最近维护 · 记录版本 {{row.version}}</small><p v-if="row.description">{{row.description}}</p><p class="muted">{{describe(row.parameters)}}</p><div class="action-row"><button :disabled="locked" @click="useTeam(row)">应用此查询</button><button v-if="row.editable" :disabled="locked" @click="editTeam(row)">编辑</button><button v-if="row.editable" :disabled="locked" @click="askDelete('team',row)">删除</button></div><div v-if="deleteTarget?.kind==='team'&&deleteTarget.id===row.id" class="preset-delete" role="alert"><p>确认删除“{{deleteTarget.name}}”？该组其他成员将无法再使用这条查询。</p><button :disabled="locked" @click="remove">确认删除</button><button :disabled="locked" @click="deleteTarget=null">取消</button></div></div>
  <p v-if="!team.items.length&&!loading" class="muted">暂无可访问的共用查询。</p><div class="action-row"><button :disabled="locked||page<=1" @click="changePage(page-1)">上一页</button><span>第 {{page}} 页 · {{team.total}} 条</span><button :disabled="locked||page*team.page_size>=team.total" @click="changePage(page+1)">下一页</button></div>
  <form v-if="team.groups.some((g:any)=>g.editable)" ref="teamForm" class="preset-form" @submit.prevent="saveTeam"><h4>{{teamEdit?'维护团队查询':'将当前筛选条件保存为团队查询'}}</h4>
   <label>共享用户组<select v-model="targetGroup" :disabled="locked||!!teamEdit" required><option value="">请选择</option><option v-for="g in team.groups.filter((g:any)=>g.editable)" :key="g.id" :value="g.id">{{g.name}}</option></select></label>
   <label>名称<input v-model="teamName" :disabled="locked" required maxlength="80"></label><label>说明<input v-model="teamDescription" :disabled="locked" maxlength="300"></label>
   <label v-if="teamEdit" class="checkbox"><input v-model="replaceFilters" type="checkbox" :disabled="locked">将原筛选条件替换为当前图纸库条件</label><p class="muted">将保存：{{describe(chosenQuery)}}</p>
   <div class="action-row"><button :disabled="locked">{{teamEdit?'保存团队查询修改':'保存并共享到所选组'}}</button><button v-if="teamEdit" type="button" :disabled="locked" @click="closeTeam">取消编辑</button></div>
  </form>
 </section>
</section></template>
<style scoped>
.library-presets{padding:24px;margin-bottom:20px;min-width:0;overflow:visible;overflow-wrap:anywhere}
.library-presets summary{cursor:pointer;font-weight:600}
.library-presets>.action-row{margin-top:16px}
.library-presets section{border-top:1px solid #e1e7ed;margin-top:20px;padding-top:20px}
.preset-form{display:grid;gap:16px;max-width:680px;margin-top:20px}
.preset-form>label,.preset-form>p,.preset-form>h4{margin:0}
.library-presets label{min-width:0}
.library-presets button,.library-presets input:not([type=checkbox]),.library-presets select{min-height:40px;line-height:20px;font-size:14px;padding:9px 14px;max-width:100%}
.library-presets button{white-space:normal;overflow-wrap:anywhere}
.preset-form input:not([type=checkbox]),.library-presets select{width:100%;max-width:560px}
.library-presets .checkbox{align-items:flex-start;gap:10px}
.library-presets .checkbox input{flex-shrink:0;margin-top:3px}
.preset-detail,.team-query{padding:16px 0;border-bottom:1px solid #e1e7ed;overflow-wrap:anywhere}
.team-query small{display:block;margin-top:6px;color:#617080}
.preset-detail ul{padding-left:20px}
.preset-detail button{margin:4px 8px 4px 0}
.preset-delete{margin-top:16px;padding:16px;background:#fff5e8;border:1px solid #e2c593}
.preset-delete button{margin-right:10px}
@media(max-width:760px){.library-presets{padding:16px}}
</style>
