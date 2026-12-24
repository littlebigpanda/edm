<script setup lang="ts">
import {ref,computed,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:(path:string)=>Promise<any>,user:any,kind:'document'|'item'|'bom',objectId:string,disabled?:boolean}>();
const emit=defineEmits(['invalid']);
const expanded=ref(false),loading=ref(false),error=ref(''),data=ref<any>(null),action=ref('');
let active=true,generation=0;
const identity=()=>JSON.stringify([props.user?.id,props.user?.role,props.user?.role_key,props.user?.actions,props.kind,props.objectId,!!props.disabled]);
const actionLabels:Record<string,string>={view:'查看资料',preview:'网页预览',download:'下载原件',download_pdf:'下载 PDF',history:'查看历史',edit:'编辑草稿',submit:'送审',review:'审核',approve:'批准',publish:'正式发布',void:'作废'};
const roleLabels:Record<string,string>={engineer:'工程人员',reviewer:'审核人员',approver:'批准人员',controller:'文控人员',production:'生产人员',admin:'管理员',auditor:'审计人员'};
const reasons:Record<string,string>={allowed:'岗位与当前授权通过',role_missing:'当前岗位不含此动作',explicit_deny:'匹配到明确拒绝',no_current_allow:'没有当前有效的允许授权',object_rule:'资料状态或父对象规则限制'};
const statusLabels:Record<string,string>={effective:'当前有效',expired:'已到期',inactive:'已停用',private_cutoff:'被专用资料区边界截断'};
const sources=computed(()=>(data.value?.sources||[]).filter((source:any)=>!action.value||source.actions.includes(action.value)));
function clear(){generation++;data.value=null;error.value='';action.value='';loading.value=false}
watch(identity,()=>{clear();expanded.value=false},{flush:'sync'});
onBeforeUnmount(()=>{active=false;clear();expanded.value=false});
async function refresh(){
 if(loading.value||props.disabled||!expanded.value||!props.objectId||!props.user?.id)return;
 clear();loading.value=true;
 const token=generation,owner=identity(),current=()=>active&&token===generation&&owner===identity()&&expanded.value;
 try{
  const result=await props.api(`object-permissions/${props.kind}/${encodeURIComponent(props.objectId)}`);
  if(!current())return;
  if(result?.subject?.id!==props.user.id||result?.target?.kind!==props.kind||result?.target?.id!==props.objectId||!Array.isArray(result.actions)||!Array.isArray(result.sources))throw Error('返回的权限说明与当前账号或资料不一致，请重新查看');
  data.value=result;
 }catch(e:any){if(current()){data.value=null;error.value=e.message||'权限来源加载失败，请重试';if([401,403,404,409].includes(e.status))emit('invalid',error.value)}}
 finally{if(current())loading.value=false}
}
async function toggle(){if(props.disabled)return;if(expanded.value){clear();expanded.value=false}else{expanded.value=true;await refresh()}}
function time(value:string){return new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}
</script>

<template>
<section class="object-permissions panel">
 <div class="permission-heading"><div><h3>我的权限</h3><p class="muted">查看本人在这份资料上的动作和授权来源。</p></div><button type="button" :disabled="disabled" :aria-expanded="expanded" @click="toggle">{{expanded?'收起权限来源':'查看权限来源'}}</button></div>
 <div v-if="expanded" class="permission-content">
  <p v-if="loading" role="status">正在核对当前岗位和授权…</p><p v-if="error" class="error" role="alert">{{error}}</p>
  <div class="permission-toolbar"><button type="button" :disabled="disabled||loading" @click="refresh">重新核对</button><small v-if="data">核对时间：{{time(data.checked_at)}}（北京时间）</small></div>
  <template v-if="data">
   <p><strong>{{data.target.label}}</strong> · {{data.target.scope.name}}</p><p>当前岗位：{{roleLabels[data.subject.base_role]||'未配置'}}<span v-if="data.subject.role_key!==data.subject.base_role"> / {{data.subject.role_key}}（自定义动作子集）</span></p>
   <p class="permission-boundary">授权通过后，办理时仍须核对业务阶段、检出、固定审批指派、职责分离及配套资料权限。这里的结果不代表可以直接审批或发布。</p>
   <p v-if="data.constraints.includes('production_current')" class="permission-boundary">生产查图仍仅开放当前正式图纸；这里不提供历史图纸或历史文件入口。</p>
   <p v-if="data.constraints.includes('bom_parent')" class="permission-boundary">BOM 还须保有父物料的查看权限；引用子件和图纸由原业务入口继续核对。</p>
   <div class="permission-scroll"><table><thead><tr><th>动作</th><th>当前授权</th><th>依据</th><th>允许 / 拒绝记录</th></tr></thead><tbody><tr v-for="row in data.actions" :key="row.action"><td>{{actionLabels[row.action]||row.action}}</td><td><strong :class="row.allowed?'permission-allowed':'permission-blocked'">{{row.allowed?'通过':'未通过'}}</strong></td><td>{{reasons[row.reason]||'请重新核对'}}</td><td><span>允许：{{row.allow_sources.join('、')||'无'}}</span><br><span>拒绝：{{row.deny_sources.join('、')||'无'}}</span></td></tr></tbody></table></div>
   <div class="permission-toolbar"><h4>匹配本人的授权记录</h4><label>按动作查看来源 <select v-model="action"><option value="">全部动作</option><option v-for="row in data.actions" :key="row.action" :value="row.action">{{actionLabels[row.action]||row.action}}</option></select></label></div>
   <p class="muted">岗位动作与有效允许授权须同时具备，明确拒绝优先。普通继承允许止于最近的专用资料区；上级拒绝继续生效。已停用、到期或被边界截断的记录不参与当前允许。</p>
   <p v-if="!sources.length" class="muted">没有匹配的授权记录。</p>
   <div v-else class="permission-scroll permission-source-scroll"><table><thead><tr><th>记录 / 本人所属组</th><th>来源</th><th>授权动作</th><th>效果 / 状态</th><th>到期时间（北京时间）</th></tr></thead><tbody><tr v-for="source in sources" :key="source.id"><td>{{source.id}}<br>{{source.group}}</td><td>{{source.kind==='scope'?'资料区：'+source.scope.name:'本对象显式授权'}}</td><td>{{source.actions.map((value:string)=>actionLabels[value]||value).join('、')||'无本页动作'}}<small v-if="source.wildcard">按本页支持的动作解释通配授权</small></td><td>{{source.deny?'拒绝':'允许'}} · {{statusLabels[source.status]||'请重新核对'}}</td><td>{{source.expires?time(source.expires):'未设到期'}}</td></tr></tbody></table></div>
  </template>
 </div>
</section>
</template>

<style scoped>
.object-permissions{padding:18px 22px;margin:14px 0;min-width:0}.permission-heading,.permission-toolbar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.permission-heading h3,.permission-toolbar h4{margin:0}.permission-heading p{margin:5px 0 0}.permission-heading button,.permission-toolbar button{min-height:36px}.permission-content{padding-top:14px}.permission-toolbar{margin:12px 0}.permission-toolbar label{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.permission-toolbar select{min-height:36px}.permission-scroll{overflow:auto;max-width:100%;margin:12px 0;border:1px solid var(--border,#dde3eb);border-radius:7px}.permission-scroll table{width:100%;min-width:620px;margin:0}.permission-scroll th,.permission-scroll td{text-align:left;vertical-align:top;padding:10px 12px;overflow-wrap:anywhere}.permission-scroll small{display:block;margin-top:5px}.permission-source-scroll{max-height:360px}.permission-boundary{padding:10px 12px;background:var(--bg,#f4f6fa);border-radius:6px;line-height:1.7}.permission-allowed{color:#236b45}.permission-blocked{color:#9a4328}@media(max-width:700px){.object-permissions{padding:14px}.permission-heading{align-items:flex-start}.permission-heading button{width:100%}}
</style>
