<script setup lang="ts">
import {ref,computed,watch} from 'vue';
const props=defineProps<{data:any;busy:boolean;canRead?:boolean}>();
const emit=defineEmits<{open:[task:any],filter:[kind:string],page:[page:number],refresh:[],search:[term:string],releases:[]}>();
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
const term=ref(props.data.q||'');
watch(()=>props.data.q,value=>{term.value=value||''});
const choices=computed(()=>props.data.available||Object.keys(props.data.labels||{}));
const dirty=computed(()=>term.value.trim()!==(props.data.q||''));
const stage:Record<string,string>={review:'审核',approve:'批准',sign:'会签'};
</script>
<template>
 <div class="page-title">
  <div><h1>我的待办</h1><p>图纸审批、退回、检出与异常任务。办理审批时将打开送审快照。</p></div>
  <div class="action-row"><button v-if="canRead" :disabled="busy" @click="emit('releases')">查看最近发布</button><button :disabled="busy" @click="emit('refresh')">刷新待办</button></div>
 </div>
 <slot/>
 <section class="panel workbench-panel">
  <form class="queue-search" v-if="choices.length" @submit.prevent="emit('search',term.trim())">
   <input v-model="term" type="search" maxlength="100" :disabled="busy" placeholder="图号、旧号或名称" aria-label="待办关键词">
   <button class="primary" :disabled="busy">查询待办</button>
   <button v-if="term||data.q" type="button" :disabled="busy" @click="term='';emit('search','')">重置</button>
   <span class="muted" v-if="dirty">请查询以更新各类任务。</span>
  </form>
  <div class="queue-filters" v-if="choices.length">
   <button v-for="key in choices" :key="key" :class="{primary:data.kind===key}" :aria-pressed="data.kind===key"
           :disabled="busy||dirty" @click="emit('filter',key)">{{data.labels[key]}} <strong>{{data.counts[key]||0}}</strong></button>
  </div>
  <p v-if="!busy&&['review','approve'].includes(data.kind)&&data.items.length" class="queue-help">按当前环节办理期限从早到晚排列，未设期限的任务排在最后。</p>
  <p v-if="!busy&&data.kind==='returned'&&data.items.length" class="queue-help">仅列出我送审后被驳回、尚未重新检入的独立图纸。原意见保留在审批记录中。</p>
  <div v-if="!data.items.length" class="empty">
   <h3>{{busy?'正在读取我的待办…':!choices.length?'当前岗位没有图纸办理任务':'当前没有此类待办'}}</h3>
   <p v-if="!busy&&data.q">可清除关键词或切换上方分类。</p>
   <p v-else-if="!busy&&canRead">签收与回收请在“协同 / 分发 / 接口”查看。</p>
  </div>
  <article v-for="task in data.items" :key="task.kind+task.id" class="work-item">
   <div>
    <strong>{{task.title}}</strong>
    <small>{{task.namespace}} / {{task.code}} · {{task.scope}} <template v-if="task.revision"> · {{task.revision}}.{{task.iteration}}</template></small>
    <p v-if="task.returned_at" class="return-line">{{stage[task.returned_stage]}}退回 · {{task.returned_by}} · {{date(task.returned_at)}}</p>
    <p v-if="task.reason" class="request-reason">{{task.reason}}</p>
    <p v-if="task.error" class="error">{{task.error}}</p>
    <p v-if="task.due_on" :class="['deadline',{'urgent':task.remaining_days<=0}]">
     {{task.due_on}} 截止 · {{task.remaining_days<0?'已逾期 '+(-task.remaining_days)+' 天':task.remaining_days===0?'今天到期':'剩余 '+task.remaining_days+' 天'}}
    </p>
    <p v-if="task.kind==='checkout'" class="muted">检出到期 {{task.expires?date(task.expires):'期限无效'}} <strong v-if="task.expired">· 已过期，重新检出后才能提交</strong></p>
    <details v-if="task.snapshot_hash"><summary>查看快照编号和摘要</summary><p class="hash-line">{{task.snapshot_id}}<br>SHA-256 {{task.snapshot_hash}}</p></details>
   </div>
   <button :disabled="busy||dirty" @click="emit('open',task)">{{task.kind==='returned'?'查看退回图纸':task.approval_id?'查看快照并处理':'打开资料处理'}}</button>
  </article>
  <div class="table-foot" v-if="choices.length">
   <span>当前类别共 {{data.total}} 项 · 每页 {{data.page_size}} 项</span>
   <div><button :disabled="busy||dirty||data.page<=1" @click="emit('page',data.page-1)">上一页</button>
    {{data.page}}<button :disabled="busy||dirty||data.page*data.page_size>=data.total" @click="emit('page',data.page+1)">下一页</button>
   </div>
  </div>
 </section>
</template>
<style scoped>
.queue-search{padding:15px 14px 0;display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.queue-search input{flex:1 1 135px;max-width:420px;height:38px}
.queue-search button{height:38px;padding:7px 12px;font-size:13px}
.queue-help{font-size:13px;color:#45626d;padding:11px 18px;background:#f6fafb;margin:0}
.work-item details{margin-top:8px;color:#597483;font-size:12px}
.work-item .return-line,.work-item .urgent{color:#a2421a;font-weight:600}
.work-item .request-reason{font-size:14px;white-space:pre-wrap;color:#1e424a}
@media(max-width:540px){.queue-search{padding-inline:12px}.queue-search button{padding-inline:8px}.work-item>button{width:100%}}
</style>

