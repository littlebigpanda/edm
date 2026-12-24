<script setup lang="ts">
import {computed} from 'vue';
import TextIndexHealth from './TextIndexHealth.vue';
const props=defineProps<{data:any;busy:boolean;error?:string;api?:any}>();
const emit=defineEmits<{refresh:[]}>();
const ready=computed(()=>!props.busy&&!props.error&&!!props.data?.disk);
const date=(value:string|null|undefined)=>value&&Number.isFinite(Date.parse(value))?new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'尚无记录';
const size=(value:number)=>Number.isFinite(value)?(value/1024**3).toFixed(2)+' GB':'尚无记录';
function duration(value:number|null|undefined){if(value==null||!Number.isFinite(value)||value<0)return '尚无记录';if(value<60)return Math.floor(value)+' 秒';if(value<3600)return Math.floor(value/60)+' 分钟'+(Math.floor(value%60)?' '+Math.floor(value%60)+' 秒':'');if(value<86400)return Math.floor(value/3600)+' 小时 '+Math.floor(value%3600/60)+' 分钟';return Math.floor(value/86400)+' 天 '+Math.floor(value%86400/3600)+' 小时'}
const states:any={PENDING:'等待转换',RUNNING:'正在转换',SUCCESS:'转换成功',FAILED:'转换失败'};
const jobs:any={PENDING:'等待领取',RUNNING:'正在处理',SUCCESS:'处理成功',FAILED:'处理失败',READY:'等待核验',VERIFIED:'已核验',REJECTED:'已拒绝',CANCELLED:'已取消',WITHDRAWN:'已撤回'};
const serviceStates:any={unknown:'尚未确认服务就绪',healthy:'运行中',busy:'正在处理任务',stopped:'已停止',stale:'心跳延迟或失联',paused:'维护暂停',degraded:'运行异常'};
const phases:any={idle:'等待新任务',index:'处理正文或扫描识别',preview:'处理三维预览',drawing:'处理二维预览',erp:'处理接口任务',reminders:'扫描办理期限',stopped:'服务已停止'};
const reminderKinds=[{key:'reminders',title:'落实期限提醒扫描',unit:'任务'},{key:'issue_reminders',title:'问题期限提醒扫描',unit:'问题'},{key:'distribution_reminders',title:'图纸分发期限提醒扫描',unit:'接收记录'},{key:'approval_reminders',title:'单图审批期限提醒扫描',unit:'审批节点'}];
const reminderStates:any={never:'尚无扫描记录',ok:'最近扫描成功',failed:'最近扫描失败',paused:'维护暂停',disabled:'自动提醒已关闭',running:'正在扫描'};
const backupEvents:any={'backup.started':'已开始备份','backup.completed':'备份成功','backup.failed':'备份失败','backup.schedule.failed':'备份安排或副本检查失败','backup.schedule.completed':'备份安排执行完成'};
const processing=computed(()=>props.data?.processing);
 const services=computed(()=>props.data?.workers?.services||[]);
function newest(instances:any[],field:string){return instances.filter(instance=>instance.run_mode!=='once').map(instance=>instance[field]).filter((value:any)=>typeof value==='string'&&Number.isFinite(Date.parse(value))).sort((a:string,b:string)=>Date.parse(b)-Date.parse(a))[0]||null}
function serviceState(value:string){return serviceStates[value]||'状态待核对'}
function reminderState(value:any){if(!value)return '尚未确认扫描状态';return value.enabled===false?reminderStates.disabled:reminderStates[value.status]||'扫描状态待核对'}
function tone(status:string){return ['healthy','busy','ok'].includes(status)?'ok':['stale','degraded','failed'].includes(status)?'warning':'neutral'}
function currentReminders(service:any,field='reminders'){const all=service.instances.filter((entry:any)=>entry.run_mode!=='once'&&entry[field]).sort((a:any,b:any)=>(Date.parse(b.last_seen_at)||0)-(Date.parse(a.last_seen_at)||0));const current=all.filter((entry:any)=>['healthy','busy','paused','degraded'].includes(entry.status));return current.length?current:all.slice(0,1)}
function historicalReminder(instance:any){return !['healthy','busy','paused','degraded'].includes(instance.status)}
</script>
<template>
 <div class="page-title"><div><div class="eyebrow">OPERATIONS</div><h1>运行状态</h1><p>管理员检查后台服务、任务积压、容量和备份；状态以本次检查时间为准。</p></div><button :disabled="busy" @click="emit('refresh')">{{busy?'正在检查…':'刷新状态'}}</button></div>
 <p v-if="busy" class="notice" role="status">正在重新核对运行状态…</p><p v-else-if="error" class="error notice" role="alert">{{error}}</p><p v-else-if="!ready" class="notice">尚未取得运行状态，请刷新检查。</p>
 <template v-if="ready">
  <div class="summary-strip"><div><span>数据库</span><strong>{{data.database?'连接正常':'连接异常'}}</strong></div><div><span>数据卷可用空间</span><strong>{{size(data.disk.free_bytes)}}</strong><small>总容量 {{size(data.disk.total_bytes)}}</small></div><div><span>最近成功备份</span><strong class="small-value">{{date(data.backup.last_completed_at)}}</strong></div></div>
  <section class="panel form-panel"><h3>{{data.warnings.length?'需要处理的状态':'本次检查未发现告警'}}</h3><p v-for="warning in data.warnings" :key="warning" class="operations-warning">{{warning}}</p><p class="muted">检查时间 {{date(data.checked_at)}} · {{data.maintenance?'备份维护中':'维护暂停未开启'}}</p></section>
  <section v-if="processing?.limits" class="panel processing-operations">
    <div class="operations-heading">
     <h2>图纸处理</h2><strong class="operations-status" :class="processing.dedicated?'ok':'neutral'">{{processing.dedicated?'识别与三维分开运行':'共用后台进程'}}</strong>
    </div>
    <div class="processing-columns">
     <article>
      <h3>PDF 与扫描识别</h3>
      <p>{{processing.ocr_enabled?(processing.ocr_engine==='windows'?'Windows OCR':'Tesseract')+' · '+processing.ocr_language:'扫描识别已关闭，保留原生文字提取'}}</p>
      <p>原生文字提取上限 {{duration(processing.limits.extract_seconds)}} · 已沿用识别 {{processing.reused_scans||0}} 份</p>
      <p v-if="processing.ocr_enabled">每批最多 {{processing.limits.batch_pages}} 页 · 单页渲染 {{duration(processing.limits.render_seconds)}} · 单页识别 {{duration(processing.limits.ocr_seconds)}}</p>
      <p v-for="row in processing.text_failures" :key="row.code" class="operations-warning">{{row.label}} · {{row.count}} 份</p>
     </article>
     <article>
      <h3>STEP 转换</h3>
      <p>等待自动重试 {{processing.retrying_previews}} 份 · 已复用同图预览 {{processing.converted_by_reuse}} 份</p>
      <p>单次转换上限 {{duration(processing.limits.step_seconds)}} · 等待转换服务响应 {{duration(processing.limits.response_seconds)}}</p>
      <p v-for="row in processing.step_failures" :key="row.code" class="operations-warning">{{row.label}} · {{row.count}} 份</p>
     </article>
     <article v-if="processing.titles">
      <h3>图框与标题栏</h3>
      <p>{{processing.titles.auto?'检入后自动识别首页':'只按需识别'}} · 单页处理上限 {{duration(processing.titles.timeout)}}</p>
      <p>等待 {{processing.titles.waiting}} 页 · 识别中 {{processing.titles.running}} 页 · 已读 {{processing.titles.ready}} 页</p>
      <p>待重试 {{processing.titles.retry}} 页 · 超时 {{processing.titles.expired}} 页 · 失败 {{processing.titles.failed}} 页</p>
      <p v-if="processing.titles.waiting">最早任务已等待 {{duration(processing.titles.oldest_seconds)}}</p>
      <p v-for="row in processing.titles.failures" :key="row.label" class="operations-warning">{{row.label}} · {{row.count}} 页</p>
     </article>
    </div>
    <small>标题栏统计待建档和当前草稿，原件由有权的编辑人员在“图框与标题栏”核对。正文和三维任务按各版本统计。</small>
   </section>
   <TextIndexHealth v-if="data.text_index" :api="api" :data="data.text_index" @refresh="emit('refresh')"/>
  <section class="panel operations-services"><div class="operations-heading"><div><h2>后台服务</h2><p>可用实例仅统计常驻服务；历史失联记录不等于全部服务停止。</p></div><small>检查时间 {{date(data.workers?.checked_at)}}</small></div>
   <p v-if="!services.length" class="notice">尚无后台服务检查记录，请启动服务后刷新核对。</p>
   <div class="operations-service-grid"><article v-for="service in services" :key="service.key" class="operations-service"><div class="operations-heading"><h3>{{service.label}}</h3><strong class="operations-status" :class="tone(service.status)">{{serviceState(service.status)}}</strong></div>
    <p>可用实例 <strong>{{service.available_instances}}</strong> / 已记录 {{service.instance_count}}</p>
    <p>最近心跳：{{date(newest(service.instances,'last_seen_at'))}}</p><p>最近处理进展：{{date(newest(service.instances,'last_progress_at'))}}</p>
    <p v-if="service.status==='unknown'" class="muted">尚无成功运行记录，请核对是否启动或完成首次处理。</p><p v-if="service.status==='stale'" class="notice">心跳超过检查阈值，请检查服务进程及连接情况。</p><p v-if="service.status==='paused'" class="notice">当前处于维护暂停，维护结束后重新检查。</p>
    <details v-if="service.instances.length"><summary>查看各次启动记录</summary><section v-for="(instance,index) in service.instances" :key="instance.id" class="operations-instance"><div class="operations-heading"><strong>启动记录 {{Number(index)+1}} · {{instance.run_mode==='once'?'一次执行':'常驻服务'}}</strong><span class="operations-status" :class="tone(instance.status)">{{serviceState(instance.status)}}</span></div><p>启动：{{date(instance.started_at)}}</p><p>最后心跳：{{date(instance.last_seen_at)}}</p><p>当前工作：{{phases[instance.phase]||'待核对'}}</p><p>最近处理进展：{{date(instance.last_progress_at)}}</p><p v-if="instance.stopped_at">停止：{{date(instance.stopped_at)}}</p><p v-if="instance.consecutive_errors" class="notice">连续处理异常 {{instance.consecutive_errors}} 次，请由维护人员检查服务日志。</p><template v-if="service.key==='engineering'"><section v-for="kind in reminderKinds" :key="kind.key" class="operations-reminder-record"><h4>本次启动的{{kind.title}}记录</h4><template v-if="instance[kind.key]"><p>{{reminderState(instance[kind.key])}} · 最近成功 {{date(instance[kind.key].last_success_at)}}</p><p>最近尝试 {{date(instance[kind.key].last_attempt_at)}} · 检查 {{instance[kind.key].scanned}} 个{{kind.unit}} · 新增 {{instance[kind.key].created}} 条提醒</p><p v-if="instance[kind.key].error_count||instance[kind.key].consecutive_failures" class="notice">历史批次失败 {{instance[kind.key].error_count}} 项 · 连续失败 {{instance[kind.key].consecutive_failures}} 次</p></template><p v-else class="muted">尚未确认扫描状态。</p></section></template></section></details>
    <template v-if="service.key==='engineering'">
     <section v-for="kind in reminderKinds" :key="kind.key" class="operations-reminders">
      <h4>{{kind.title}}</h4>
      <p v-if="!currentReminders(service,kind.key).length" class="muted">尚无常驻工程服务扫描记录，暂时无法确认自动扫描情况。</p>
      <section v-for="(instance,index) in currentReminders(service,kind.key)" :key="instance.id" class="operations-reminder-record">
       <div class="operations-heading"><strong>{{historicalReminder(instance)?'最近历史扫描记录':'当前服务扫描记录 '+(Number(index)+1)}}</strong><span class="operations-status" :class="historicalReminder(instance)?'neutral':tone(instance[kind.key].status)">{{reminderState(instance[kind.key])}}</span></div>
       <p>服务状态：{{serviceState(instance.status)}}</p>
       <p v-if="historicalReminder(instance)" class="notice">该实例已停止或失联，历史扫描成功不代表当前自动提醒正常。</p>
       <p>最近扫描尝试：{{date(instance[kind.key].last_attempt_at)}}</p><p>最近成功扫描：{{date(instance[kind.key].last_success_at)}}</p>
       <p>最近批次检查 {{instance[kind.key].scanned}} 个{{kind.unit}} · 新增 {{instance[kind.key].created}} 条提醒</p>
       <p v-if="instance[kind.key].error_count||instance[kind.key].consecutive_failures" class="notice">最近批次失败 {{instance[kind.key].error_count}} 项 · 连续失败 {{instance[kind.key].consecutive_failures}} 次，请检查服务日志。</p>
       <p v-if="instance[kind.key].enabled===false" class="muted">提醒已通过运行配置关闭，当前不自动发送期限提醒。</p>
      </section>
      <small v-if="service.instances.length">其余历史扫描记录收在上方“查看各次启动记录”中。</small>
     </section>
    </template>
   </article></div><p v-if="data.workers?.thresholds" class="muted">空闲心跳 {{duration(data.workers.thresholds.idle_stale_seconds)}}、任务处理中 {{duration(data.workers.thresholds.busy_stale_seconds)}} 未更新时提示核对。阈值为运行检查基线。</p>
  </section>
  <section class="panel operations-queues"><h2>待领取任务积压</h2><p>任务年龄按来源迭代或任务创建时间估算，重试不重置；不表示本次进入队列后的精确等待时长。</p><div class="operations-queue-grid"><article v-for="queue in (data.queues||[])" :key="queue.key" class="operations-queue"><div class="operations-heading"><h3>{{queue.label}}</h3><span v-if="queue.paused" class="operations-status neutral">已暂停</span><span v-else-if="queue.warning" class="operations-status warning">需要核对积压</span></div><p>等待领取：<strong>{{queue.pending_count}}</strong></p><p>{{queue.age_basis==='source_iteration'?'最早来源迭代':'最早任务创建'}}：{{date(queue.oldest_pending_at)}}</p><p>最长任务年龄：{{queue.pending_count?duration(queue.oldest_wait_seconds):'暂无待领取任务'}}</p><p v-if="queue.paused" class="muted">暂停期间保留历史任务，当前不领取或重试。</p><p v-else class="muted">{{duration(queue.threshold_seconds)}} 提示阈值用于检查积压，不是业务办理时限。</p></article></div><p v-if="!data.queues?.length" class="muted">尚无积压检查记录。</p></section>
  <div class="admin-grid operations-grid"><section class="panel form-panel"><h3>三维转换任务</h3><p v-for="(label,key) in states" :key="String(key)">{{label}}：<strong>{{data.preview_jobs[key]||0}}</strong></p><p>过期运行租约：{{data.expired_leases}}</p><small>失败资料由获授权的研发人员在“我的待办”中处理。</small></section><section v-for="(group,name) in (data.engineering_jobs||{})" :key="String(name)" class="panel form-panel"><h3>{{String(name)==='DXF'?'二维预览':String(name)==='CAD'?'CAD 节点':'标准接口'}}任务</h3><p v-if="group.paused" class="notice">对接已暂停；历史任务保留，当前不执行或重试。</p><p v-for="(count,status) in group.counts" :key="String(status)">{{jobs[status]||'其他状态'}}：<strong>{{count}}</strong></p><p>过期租约：{{group.expired_leases}}</p></section><section class="panel form-panel"><h3>备份记录</h3><p>最近事件：{{backupEvents[data.backup.last_event]||'尚无记录'}}</p><p>事件时间：{{date(data.backup.last_event_at)}}</p><p>成功恢复点：<code>{{data.backup.last_completed_target||'尚无记录'}}</code></p><p v-if="data.backup.files">清单文件 {{data.backup.files}} 个 · {{data.backup.seconds}} 秒</p><small>备份通过运行手册中的维护命令执行；成功记录不能替代独立设备副本和恢复演练。</small></section><section v-if="data.integrity" class="panel form-panel"><h3>文件完整性检查</h3><p>最近检查：{{date(data.integrity.checked_at)}}</p><p>结果：{{data.integrity.status==='ok'?'通过':data.integrity.status==='failed'?'失败':'尚无登记'}}</p><p v-if="data.integrity.checked_at">通过校验 {{data.integrity.checked_blobs}} 个文件 · 异常 {{data.integrity.error_count}} 项 · {{data.integrity.seconds}} 秒</p><small>按运行手册执行带登记选项的校验命令；失败时先保留原件和日志，由维护人员核对与恢复。</small></section></div><p v-for="limit in data.limits" :key="limit" class="muted">{{limit}}</p>
 </template>
</template>
<style scoped>
.operations-services,.operations-queues{padding:20px;margin:20px 0;min-width:0}.operations-heading{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}.operations-heading h2,.operations-heading h3{margin:0}.operations-service-grid,.operations-queue-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:16px;margin:16px 0}.operations-service,.operations-queue{padding:16px;border:1px solid #dce5ef;border-radius:9px;min-width:0}.operations-service p,.operations-queue p,.operations-grid p{overflow-wrap:anywhere}.operations-status{display:inline-block;padding:5px 9px;border-radius:6px;font-size:13px}.operations-status.ok{background:#e5f5ee;color:#17633e}.operations-status.warning{background:#fff0db;color:#87520d}.operations-status.neutral{background:#edf1f6;color:#536274}.operations-instance,.operations-reminder-record{border-top:1px solid #dce5ef;margin-top:14px;padding-top:14px}.operations-reminders{margin-top:20px}.operations-reminders h4{margin-bottom:10px}.operations-grid code{overflow-wrap:anywhere}@media(max-width:700px){.operations-services,.operations-queues{padding:14px}.operations-service,.operations-queue{padding:13px}}
.processing-operations{padding:16px 18px;margin-bottom:14px}
 .processing-operations h2,.processing-operations h3{margin:0}
 .processing-columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(285px,100%),1fr));gap:12px;margin:12px 0}
 .processing-columns article{padding:14px;border-radius:9px;background:#f5f8fb;min-width:0;overflow-wrap:anywhere}
 .processing-columns p{font-size:13px;line-height:1.6;margin:6px 0 0}
 @media(max-width:620px){.processing-operations{padding:12px}.processing-operations>.operations-heading{flex-wrap:wrap;gap:8px}}
 </style>
