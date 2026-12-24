<script setup lang="ts">
import {computed, nextTick, ref, watch} from 'vue'

type Alert = {
 id:string; title:string; message:string; severity:'warning'|'critical'
 opened_at:string; resolved_at?:string|null; read:boolean
}
type Entry = {
 id:string; at:string; label:string; status:string; message:string
 action?:string; mode?:string; trigger?:string; point?:string
 finished_at?:string; seconds?:number; retry_of?:string
 retryable?:boolean; retry_reason?:string
 detail?:{files?:number; bytes?:number; sent?:number; reused?:number; removed?:number; skipped?:number; code?:string; operator?:string}
}
const props=defineProps<{
 alerts:Alert[]; logs:Entry[]; busy:boolean; online:boolean; retry?:string
 size:(n:number)=>string; stamp:(s?:string)=>string
}>()
const emit=defineEmits<{read:[ids:string[]],retry:[job:Entry]}>()
const active=computed(()=>props.alerts.filter(a=>!a.resolved_at))
const resolved=computed(()=>props.alerts.filter(a=>a.resolved_at))
const unread=computed(()=>active.value.filter(a=>!a.read))
const recoveredPage=ref(1)
const pageSize=5
const recoveredPages=computed(()=>Math.max(1,Math.ceil(resolved.value.length/pageSize)))
watch(recoveredPages,n=>{recoveredPage.value=Math.min(n,recoveredPage.value)})
const displayedResolved=computed(()=>resolved.value.slice((recoveredPage.value-1)*pageSize,recoveredPage.value*pageSize))

const logsOpen=ref(false)
const logBox=ref<HTMLElement>()
const operation=ref(''),result=ref(''),logPage=ref(1)
const types=computed(()=>[...new Set(props.logs.map(j=>j.label).filter(Boolean))])
const failures=computed(()=>props.logs.filter(j=>j.status==='失败').length)
const filtered=computed(()=>props.logs.filter(j=>(!operation.value||operation.value===j.label)&&(!result.value||result.value===j.status)))
const pages=computed(()=>Math.max(1,Math.ceil(filtered.value.length/pageSize)))
const entries=computed(()=>filtered.value.slice((logPage.value-1)*pageSize,logPage.value*pageSize))
watch([operation,result],()=>{logPage.value=1})
watch(pages,n=>{logPage.value=Math.min(n,logPage.value)})
watch(types,items=>{if(operation.value&&!items.includes(operation.value))operation.value=''})

function showLogs(status=''){
 operation.value=''
 result.value=status
 logPage.value=1
 logsOpen.value=true
 nextTick(()=>logBox.value?.focus())
}
function retryOrigin(id:string){
 const source=props.logs.find(j=>j.id===id)
 return source ? source.label+' · '+props.stamp(source.at)+' · '+id : id
}
function details(j:Entry){
 const d=j.detail||{}
 return [
  ['任务编号',j.id],['发起人',d.operator],['完成时间',j.finished_at&&props.stamp(j.finished_at)],
  ['耗时',j.seconds!=null?j.seconds+' 秒':''],['恢复点',j.point],
  ['原任务',j.retry_of&&retryOrigin(j.retry_of)],
  ['文件数',d.files],['备份大小',d.bytes!=null?props.size(d.bytes):''],
  ['已发送',d.sent!=null?props.size(d.sent):''],['已复用',d.reused!=null?props.size(d.reused):''],
  ['已清理',d.removed],['跳过',d.skipped],['错误编号',d.code]
 ].filter(([,value])=>value!=null&&value!=='')
}
</script>

<template>
<section id="backup-alerts" class="panel activity" aria-labelledby="backup-alerts-title" tabindex="-1">
 <header>
  <div class="heading"><h2 id="backup-alerts-title">备份提醒</h2>
   <span aria-live="polite" :class="{attention:active.length}">{{active.length?active.length+' 项待处理 · '+unread.length+' 项未读':'暂无待处理提醒'}}</span>
  </div>
  <div class="actions">
   <button v-if="unread.length>1" :disabled="busy" @click="emit('read',unread.map(a=>a.id))">全部标为已读</button>
   <button v-if="failures" @click="showLogs('失败')">查看失败日志</button>
   <button v-if="!logsOpen" aria-controls="backup-logs" @click="showLogs()">查看备份日志</button>
  </div>
 </header>
 <article v-for="a in active" :key="a.id" class="alert" :class="{critical:a.severity==='critical'}">
  <div>
   <div class="heading"><strong>{{a.title}}</strong><span class="tag">{{a.severity==='critical'?'严重':'警告'}}</span><span v-if="!a.read" class="unread">未读</span></div>
   <p>{{a.message}}</p><small>首次提醒 {{stamp(a.opened_at)}}</small>
  </div>
  <button v-if="!a.read" :disabled="busy" @click="emit('read',[a.id])">标为已读</button>
  <small v-else>已读</small>
 </article>
 <p v-if="retry" class="attention">下次自动备份重试时间为 {{stamp(retry)}}。</p>
 <p v-if="active.length" class="muted">标为已读后仍保留提醒。问题消除后，系统会自动移至已恢复记录。</p>
 <details v-if="resolved.length" class="recovered">
  <summary>已恢复提醒（{{resolved.length}}）</summary>
  <article v-for="a in displayedResolved" :key="a.id" class="line">
   <div><strong>{{a.title}}</strong><small>首次提醒 {{stamp(a.opened_at)}} · 已恢复 {{stamp(a.resolved_at||'')}}</small></div>
  </article>
  <nav v-if="recoveredPages>1" class="actions" aria-label="已恢复提醒分页">
   <button :disabled="recoveredPage===1" @click="recoveredPage--">上一页</button>
   {{recoveredPage}} / {{recoveredPages}}
   <button :disabled="recoveredPage===recoveredPages" @click="recoveredPage++">下一页</button>
  </nav>
 </details>
 <section v-show="logsOpen" id="backup-logs" ref="logBox" tabindex="-1" aria-labelledby="backup-logs-title">
  <header>
   <div class="heading"><h2 id="backup-logs-title">备份日志</h2><small>共 {{filtered.length}} 条</small></div>
   <div class="actions">
    <select aria-label="日志操作类型" v-model="operation">
     <option value="">全部操作</option><option v-for="t in types" :key="t" :value="t">{{t}}</option>
    </select>
    <select aria-label="日志结果" v-model="result">
     <option value="">全部结果</option><option value="失败">失败</option><option value="成功">成功</option>
    </select>
    <button @click="logsOpen=false">收起日志</button>
   </div>
  </header>
  <p v-if="!entries.length" class="muted">{{logs.length?'没有符合当前筛选条件的任务。':'暂无备份任务记录。'}}</p>
  <article v-for="j in entries" :key="j.id" class="line">
   <div>
    <div class="heading">
     <span class="tag" :class="{failed:j.status==='失败',ok:j.status==='成功'}">{{j.status}}</span>
     <strong>{{j.label}}</strong>
     <small v-if="j.trigger&&!j.label?.startsWith(j.trigger)">{{j.trigger}}</small>
     <small v-if="j.mode==='full'||j.mode==='incremental'">{{j.mode==='full'?'全量':'文件增量'}}</small>
     <small>{{stamp(j.at)}}</small>
    </div>
    <p>{{j.message}}</p>
    <small v-if="j.retry_of">重试来源 · {{retryOrigin(j.retry_of)}}</small>
    <small class="attention" v-if="j.status==='失败'&&!j.retryable">{{j.retry_reason||'该记录不能直接重试，请核对当前状态并重新发起。'}}</small>
    <details>
     <summary>任务详情</summary>
     <dl><template v-for="[key,value] in details(j)" :key="String(key)"><dt>{{key}}</dt><dd>{{value}}</dd></template></dl>
    </details>
   </div>
   <button v-if="j.status==='失败'&&j.retryable" :disabled="busy||!online" @click="emit('retry',j)">手动重试</button>
  </article>
  <nav class="actions" v-if="pages>1" aria-label="备份日志分页">
   <button :disabled="logPage===1" @click="logPage--">上一页</button>
   第 {{logPage}} / {{pages}} 页
   <button :disabled="logPage===pages" @click="logPage++">下一页</button>
  </nav>
 </section>
</section>
</template>

<style scoped>
.activity,#backup-logs{display:grid;gap:14px;grid-template-columns:minmax(0,1fr);min-width:0;scroll-margin-top:80px;overflow-wrap:anywhere}
.activity{padding:20px}
.activity h2,.activity p,.activity dl,.activity dd{margin:0;line-height:1.6}
.activity header,.actions,.heading{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.activity header{justify-content:space-between}
.actions,.actions select{width:auto;max-width:100%}
.actions select{min-width:110px}
.activity small,.activity .muted,.activity dt{font-size:13px;color:#526b7e}
.activity summary{cursor:pointer;color:#096d68;font-size:14px;width:fit-content}
.activity dl{margin-top:8px;padding:12px;background:#f3f7fa;border-radius:6px;font-size:13px;display:grid;gap:5px 12px;grid-template-columns:auto minmax(0,1fr)}
.alert,.line{display:grid;gap:14px;grid-template-columns:minmax(0,1fr) auto;align-items:start}
.alert>div,.line>div{display:grid;min-width:0;grid-template-columns:minmax(0,1fr);gap:5px}
.alert{padding:14px;border-radius:8px;border-left:4px solid #c7860b;background:#fffaed}
.alert.critical{background:#fff4f2;border-color:#c03c31}
.tag,.unread{font-size:12px;font-weight:600}
.tag{padding:3px 8px;border-radius:5px;background:#ffedbf;color:#805000}
.tag.failed,.critical .tag{color:#a02721;background:#ffdfd9}
.tag.ok{color:#086648;background:#dff5eb}
.unread{color:#105f91}
.activity .attention{color:#99420a}
#backup-logs,.line{padding-top:14px;border-top:1px solid #dce6ed}
.recovered .line{margin:12px 0}
@media(max-width:660px){
 .activity{padding:14px}
 .alert,.line{grid-template-columns:minmax(0,1fr);gap:8px}
 .alert>button,.line>button{justify-self:start}
 .actions select{flex:1;min-width:106px}
}
</style>
