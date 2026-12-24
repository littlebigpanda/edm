<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any,download:any}>();
const editing=ref(false);
const results:Record<string,string>={ok:'成功',failed:'失败',denied:'拒绝'};
const actions:Record<string,string>={
 'file.preview':'文件预览','file.download':'原件下载','file.text.preview':'正文预览','file.matches':'文件查重','attachment.reuse':'沿用附件','login.success':'登录',
 'login.failed':'登录失败',logout:'退出','document.create':'图纸建档',checkout:'检出',checkin:'检入',
 'approval.submit':'提交审核','approval.decide':'审批决定','approval.withdraw':'撤回审批',
 'snapshot.read':'核对快照','snapshot.compare':'快照对比','iteration.compare':'版本对比',
 'release.publish':'正式发布','release.export':'发布包导出','grant.create':'新增授权','grant.revoke':'撤回授权',
 'index.retry':'索引重试','access.denied':'访问被拒绝','audit.read':'查看审计','audit.export':'导出审计',
 'document.metadata.export':'图纸台账导出','integrity.completed':'完整性检查','backup.completed':'备份完成'
};
const quick=[['file.','文件访问'],['approval.','审批'],['release.','发布'],['grant.','授权'],['login.','登录'],['index.','索引']];
const fresh=()=>({actor:'',action:'',object:'',result:'',created_from:'',created_to:''});
const filters=ref(fresh()),items=ref<any[]>([]),page=ref(1),total=ref(0),snapshot=ref<number|null>(null),pending=ref(false),error=ref(''),applied=ref(''),appliedFilters=ref('');let active=true,generation=0;
const signature=computed(()=>new URLSearchParams(filters.value).toString());const dirty=computed(()=>signature.value!==appliedFilters.value);
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
async function load(latest=false,target=1){if(pending.value)return;pending.value=true;error.value='';const stamp=++generation,params=new URLSearchParams(filters.value),filterSignature=params.toString();params.set('page_size','50');params.set('page',String(target));if(!latest&&snapshot.value!==null)params.set('snapshot',String(snapshot.value));items.value=[];total.value=0;applied.value='';appliedFilters.value='';snapshot.value=null;try{const result=await props.api('audit?'+params);if(!active||stamp!==generation)return;items.value=result.items;page.value=result.page;total.value=result.total;snapshot.value=result.snapshot_id;params.set('snapshot',String(result.snapshot_id));params.delete('page');applied.value=params.toString();appliedFilters.value=filterSignature}catch(e:any){if(active&&stamp===generation)error.value=e.message}finally{if(active&&stamp===generation)pending.value=false}}
async function exportRows(){if(pending.value||dirty.value||!applied.value||snapshot.value===null)return;const query=applied.value,ticket=generation;const current=()=>active&&ticket===generation&&query===applied.value&&!dirty.value;pending.value=true;error.value='';try{await props.download('audit/export?'+query,'EDM-audit.csv',undefined,current)}catch(e:any){if(current())error.value=e.message}finally{if(active)pending.value=false}}
function byAction(prefix:string){
 if(pending.value)return;
 filters.value.action=filters.value.action===prefix?'':prefix;
 void load(true)
}
function trace(identity:string){filters.value={...fresh(),object:identity};void load(true)}
onMounted(()=>load(true));onBeforeUnmount(()=>{active=false;generation++;items.value=[]});
</script>
<template>
 <div class="audit-workspace">
  <div class="page-title">
   <div><h1>操作审计</h1><p>在固定的事件范围内查询、翻页和导出，刷新后可查阅新增记录。</p></div>
   <button :disabled="pending" @click="load(true)">刷新到最新记录</button>
  </div>
  <section class="panel">
   <form @submit.prevent="editing=false;load(true)">
    <fieldset :disabled="pending">
     <div class="action-row shortcuts">
      <button v-for="[key,label] in quick" :key="key" type="button" :aria-pressed="filters.action===key" @click="byAction(key)">{{label}}</button>
     </div>
     <button class="filter-toggle" type="button" :aria-expanded="editing" @click="editing=!editing">{{editing?'收起筛选条件':'更多筛选条件'}}</button>
     <div class="form-grid" :class="{editing}">
      <label>操作者账号（精确）<input v-model="filters.actor" maxlength="150" placeholder="例如 reviewer"></label>
      <label>动作前缀<input v-model="filters.action" maxlength="70" placeholder="file. / approval. / cad. 等"></label>
      <label class="identity-filter">对象标识（精确）<input v-model="filters.object" maxlength="100" placeholder="使用记录中的对象标识"></label>
      <label>结果<select v-model="filters.result"><option value="">全部</option><option value="ok">成功</option><option value="failed">失败</option><option value="denied">拒绝</option></select></label>
      <label>起始日期<input v-model="filters.created_from" type="date"></label>
      <label>结束日期<input v-model="filters.created_to" type="date"></label>
     </div>
     <div class="action-row">
      <button class="primary">应用查询</button><button type="button" @click="filters=fresh();load(true)">清除条件</button>
      <button type="button" :disabled="dirty||!applied" @click="exportRows">导出此记录范围 CSV</button>
      <span class="spacer"/><span v-if="snapshot!==null" class="muted">共 {{total}} 条 · 记录上界 #{{snapshot}}</span>
     </div>
    </fieldset>
   </form>
   <p v-if="error" class="error" role="alert">{{error}}</p>
   <p v-if="dirty&&applied" class="notice">条件已改变，列表仍对应上次查询。请点击“应用查询”。</p>
   <div class="table-scroll" tabindex="0" role="region" aria-label="审计事件">
    <table><thead><tr><th>时间 / 记录号</th><th>操作者</th><th>动作 / 结果</th><th>对象 / 详情</th></tr></thead>
     <tbody>
      <tr v-for="event in items" :key="event.id">
       <td><time>{{date(event.created_at)}}</time><small>#{{event.id}}</small></td>
       <td class="actor">{{event.actor__username||'系统 / 未登录'}}</td>
       <td><strong v-if="actions[event.action]">{{actions[event.action]}}</strong>
        <span class="audit-result" :class="event.result">{{results[event.result]||event.result}}</span>
        <code>{{event.action}}</code>
       </td>
       <td>
        <div v-if="event.object_id" class="object">
         <span>{{event.object_id}}</span><button :disabled="pending" @click="trace(event.object_id)">按此对象追溯</button>
        </div>
        <details><summary>查看详情</summary><pre>{{JSON.stringify(event.detail,null,2)}}</pre></details>
       </td>
      </tr>
     </tbody>
    </table>
   </div>
   <p v-if="!items.length" class="empty" role="status">{{pending?'正在查询…':'此记录范围没有符合条件的审计事件。'}}</p>
   <div class="table-foot">
    <span>共 {{total}} 条 · 记录上界 #{{snapshot??'—'}} · 每页 50 条</span>
    <div>
     <button :disabled="pending||dirty||page<=1" @click="load(false,page-1)">上一页</button> {{page}}
     <button :disabled="pending||dirty||page*50>=total" @click="load(false,page+1)">下一页</button>
    </div>
   </div>
   <p class="muted">导出最多 10000 条记录，不包含文件原件。</p>
  </section>
 </div>
</template>

<style scoped>
.audit-workspace{min-width:0}
.audit-workspace fieldset{margin:0;padding:15px 18px;display:grid;gap:14px;min-width:0;border:0}
.form-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px 12px}
.form-grid label{min-width:0;margin:0;gap:5px;color:#496470;font-size:13px}
.form-grid input,.form-grid select{width:100%;height:38px;padding:6px 10px}
.audit-workspace button{font-size:13px;min-height:34px;padding:6px 12px}
.shortcuts{gap:6px}
.shortcuts button{background:#f3f7f9;min-height:32px;border:1px solid transparent;color:#395c68}
.shortcuts button[aria-pressed=true]{color:#0c685f;background:#e5f4f0;border-color:#9accc3}
.audit-workspace .table-scroll{overflow:auto}
.audit-workspace table{table-layout:fixed;width:100%}
.audit-workspace th,.audit-workspace td{padding:12px 15px;font-size:13px;vertical-align:top;overflow-wrap:anywhere}
.audit-workspace th{color:#44606f}
.audit-workspace th:first-child{width:21%}.audit-workspace th:nth-child(2){width:17%}.audit-workspace th:nth-child(3){width:22%}
.audit-workspace td small,.audit-workspace td code{display:block;color:#58727e;font-size:12px;margin-top:4px}
.audit-result{display:inline-block;margin-left:5px;color:#17664d;background:#e9f6ef;border-radius:5px;padding:1px 5px;font-size:12px}
.audit-result.failed,.audit-result.denied{color:#97352a;background:#ffece7}
.audit-workspace .object{display:flex;gap:5px;align-items:center;flex-wrap:wrap}
.object span{font-size:12px}
.object button{background:none;color:#136b66;border:0;min-height:26px;padding:2px;font-size:12px}
.audit-workspace summary{font-size:13px;color:#426273;padding-block:4px}
.audit-workspace pre{max-height:290px;overflow:auto;background:#f2f7f9;padding:10px}
.audit-workspace .panel>p{margin-inline:16px}
.filter-toggle{display:none}
@media(max-width:810px){
 .filter-toggle{display:inline-flex;justify-self:start}
 .form-grid:not(.editing){display:none}
 .audit-workspace fieldset{padding:12px}.form-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 .form-grid label:nth-child(1),.form-grid label:nth-child(2),.identity-filter,.form-grid label:nth-child(4){grid-column:1/-1}
 .audit-workspace .action-row{gap:6px}
 .audit-workspace button{padding:6px 8px}
 .audit-workspace table,.audit-workspace tbody{display:block;min-width:0}
 .audit-workspace thead{display:none}
 .audit-workspace tr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;padding:14px;border-top:1px solid #dce6ea}
 .audit-workspace td{display:block;border:0;padding:0}
 .audit-workspace td:nth-child(n+3){grid-column:1/-1}
 .audit-workspace td.actor{font-weight:600;max-width:132px}
}
</style>
