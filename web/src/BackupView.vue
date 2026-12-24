<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref} from 'vue'
import {transfer,pickPackage,type TransferAPI} from './backupTransfer.ts'
import BackupActivity from './BackupActivity.vue'
import BackupMonitor from './BackupMonitor.vue'
const emit=defineEmits<{'alerts-read':[]}>()
const transferState=ref<any>(),paused=ref(false),part=ref(0),local=ref<any[]>([]),scope=ref(''),revisionLabel=ref(''),docCode=ref(''),corrupt=ref(false)
const props=defineProps<{api:TransferAPI,csrf:string,generation?:string|number}>()
const data=ref<any>(),policy=ref<any>(),pending=ref(false),notice=ref(''),error=ref(''),waiting=ref(false)
const dialog=ref<HTMLDialogElement>(),action=ref(''),selected=ref<any>(),password=ref(''),confirmation=ref(''),note=ref(''),file=ref<Blob>()
const filter=ref('全部'),page=ref(1),editing=ref(false),revision=ref(0)
const manualMode=ref('incremental')
const modeName=(value:string)=>value==='incremental'?'文件增量':'全量'
const replica=computed(()=>data.value?.replica)
const external=computed(()=>replica.value?.external)
const extForm=ref<any>(),extVersion=ref(0),extPage=ref(1)
function editExternal(){
 extForm.value={...external.value.policy}
 extVersion.value=replica.value.revision
}
const picking=ref(false),targetId=ref(''),folder=ref(''),targetRevision=ref(0)
const chosen=computed(()=>replica.value?.roots.find((r:any)=>r.id===targetId.value))
const destination=computed(()=>chosen.value?chosen.value.base+'/'+folder.value:'')
const pathAction=computed(()=>['probe_target','enable_target','scan_target'].includes(action.value))
function pick(){
 targetRevision.value=replica.value.revision
 targetId.value=replica.value.active?.root||replica.value.roots[0]?.id||''
 folder.value=replica.value.active?.folder||'EDM备份'
 picking.value=true
}
const titles:any={external_policy:'保存外部策略',external_lock:'确认更改保护',drill:'恢复演练',selective:'指定附件修复',scan_target:'扫描存储目录',receive_target:'从存储卷导入',nas:'导入本机备份',cancel:'取消未完成上传',probe_target:'测试目录',enable_target:'验证并启用',replica_off:'停用外部副本',replicate:'立即复制',manual:'立即备份',restore:'隔离恢复',activate:'切换至恢复库',repair:'补回缺失文件',discard:'移除隔离副本',lock:'锁定备份',unlock:'解除锁定',remove:'永久删除备份',export:'生成加密包',download:'下载加密包',clear_export:'移除下载包',import:'导入加密包',check:'校验备份',policy:'保存自动备份设置'}
titles.retry_backup='确认重试'
const hints:any={
 retry_backup:'请先排除故障。提交后将按原任务重新核对执行条件，并单独记录本次重试结果。',
 external_policy:'外部策略单独生效。保存不会开启同步，也不会立即删除文件。启用清理后，下一次自动副本校验通过才会处理过期项。',
 external_lock:'锁定后不参与自动清理。解除保护后，下一次成功的自动复制将重新核对保留策略。',
 drill:'在新数据库和新目录中验证恢复，完成后移除演练副本，不切换站点。',
 selective:'按现库已登记的图号、资料区编号或图号与修订补回缺失原件，匹配文件身份、大小及摘要。健康文件、版本和审批记录保持原样。核对时会暂停写入。',
 scan_target:'只扫描现有目录中的加密备份。不会创建目录或开启外部同步。',
 receive_target:'由服务器读取已选择的加密备份。通过验证后导入独立恢复点，不切换站点。',
 nas:'直接从授权的本机目录读取并校验，原包保持不变。',
 cancel:'清理暂存分块，保留原始文件和已有恢复点。',
 probe_target:'在选定存储卷新建所填目录并试写临时文件，回读后移除测试文件。现有设置保持不变。',
 enable_target:'验证通过后，新建的手动和自动备份都会写入此位置。更换路径时停止向旧路径补传，原有备份和已复制的文件保留。',
 replica_off:'停止后续复制及排队补传。本机计划继续执行，已有外部文件均保留。',
 replicate:'将此恢复点加密并复制到当前外部目录。副本使用当前外部策略，手动复制将永久排除在自动清理之外。',
 manual:'将核验原件并备份整站。备份时会短暂停写，请先通知其他用户保存工作。',
 restore:'将在独立数据库和新目录中还原整站，再与现库逐表比较。此步骤不会切换当前站点。',
 activate:'请先暂停业务并通知所有人退出。系统会再次检查差异、创建保护备份并保留原库。切换后，备份时间以后的业务修改将不再出现在当前站点，所有人需重新登录。',
 repair:'只补回现库已登记、大小及摘要完全匹配的缺失文件。已有文件保持原样。',
 discard:'将删除本次隔离演练的数据库和文件副本。原备份和当前站点继续保留。',
 remove:'此操作无法撤销。请核对时间和编号，确认另有可用的恢复点。',
 export:'生成仅本站密钥可解密的完整备份包。请将包和站点密钥分开保管。下载时可选择整包或单卷。',
 download:'请将加密包保存到独立设备。下载后可移除服务器上的临时包。',
 clear_export:'只移除临时下载包，保留原恢复点。',import:'选择一个 .edmbak 文件或一次选择全部连续分卷。按 8 MiB 分块传输，重新选择原文件即可续传。上传完成前请保持页面打开。',
 unlock:'解锁后可由管理员删除，自动备份还会参与保留策略。',lock:'锁定后，自动清理和手动删除均会跳过此项。',
 check:'逐项核对文件大小、摘要和配套应用版本。历史版本需使用原配套应用恢复。'}
const needPassword=computed(()=>['retry_backup','external_policy','external_lock','activate','repair','discard','unlock','remove','export','download','import','enable_target','probe_target','replica_off','replicate','drill','selective','scan_target','receive_target','cancel','nas'].includes(action.value))
const needId=computed(()=>['activate','remove'].includes(action.value))
const rows=computed(()=>data.value?.items.filter((r:any)=>filter.value==='全部'||r.kind===filter.value)||[])
const busy=computed(()=>pending.value||waiting.value||!!data.value?.job)
const stage=computed(()=>data.value?.stage)
const size=(n:number)=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KiB':n>=1073741824?(n/1073741824).toFixed(2)+' GiB':(n/1048576).toFixed(1)+' MiB'
const stamp=(s?:string)=>s?new Date(s).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'暂无'
let timer:number,disposed=false
function poll(ms:number){
 clearTimeout(timer)
 if(!disposed)timer=window.setTimeout(()=>refresh(),ms)
}
async function refresh(reset=false){
 clearTimeout(timer)
 if(disposed||pending.value)return
 pending.value=true
 try{
  const result=await props.api('backups')
  if(disposed)return
  const done=result.logs?.[0]||result.recent?.[0]
  const completed=(data.value?.job||waiting.value)&&!result.job&&done
  if(completed)emit('alerts-read')
  if(completed)notice.value=done.status==='成功'?done.message:''
  if(extPage.value>1&&(extPage.value-1)*10>=(result.replica?.external?.count||0))extPage.value=1
  data.value=result;error.value=completed&&done.status==='失败'?done.label+'失败。'+done.message:'';waiting.value=false
  if(!editing.value||reset){policy.value={...result.policy};revision.value=result.revision}
  if((page.value-1)*10>=rows.value.length)page.value=1
  if(done?.label==='启用外部备份'&&done.status==='成功'&&result.replica?.revision!==targetRevision.value)picking.value=false
  poll(result.job||result.replica?.pending&&!result.replica?.failure?1800:30000)
 }catch(e:any){
  if(e.status===503){waiting.value=true;poll(2500)}
  else{data.value=null;waiting.value=false;error.value=e.message;dialog.value?.close()}
 }finally{pending.value=false}
}
function ask(op:string,row?:any){
 paused.value=false;transferState.value=null;docCode.value='';revisionLabel.value='';scope.value='';corrupt.value=false;part.value=0
 if(op==='manual')manualMode.value=data.value.policy.mode
 if(op==='replica_off'||op==='replicate'||op==='receive_target')targetRevision.value=replica.value.revision
 clearTimeout(timer);action.value=op;selected.value=row;notice.value='';error.value='';password.value='';confirmation.value='';note.value='';file.value=undefined
 dialog.value?.showModal()
}
function closed(){password.value='';file.value=undefined;action.value='';if(!pending.value)poll(1000)}
async function markRead(ids:string[]){
 if(disposed||busy.value||!ids.length)return
 clearTimeout(timer)
 pending.value=true;error.value='';notice.value=''
 try{
  await props.api('backups',{action:'read_alerts',ids})
  if(!disposed)emit('alerts-read')
 }catch(e:any){
  if(e.status===403||e.status===404)data.value=null
  if(!disposed){error.value=e.message;poll(15000)}
  return
 }finally{pending.value=false}
 if(!disposed)await refresh()
}
async function scanLocal(){
 try{local.value=(await props.api('backups/transfer')).items;notice.value=local.value.length?'扫描完成':'本站导入目录中没有加密包'}
 catch(e:any){error.value=e.message}
}
function chooseFile(event:Event){
 const input=event.target as HTMLInputElement
 try{file.value=pickPackage(input.files);error.value=''}
 catch(e:any){file.value=undefined;input.value='';error.value=e.message}
}
async function download(body:any){
 const res=await props.api('backups/transfer',{...body,action:'authorize'})
 if(disposed)return
 const a=document.createElement('a')
 a.href=res.url+(part.value?'?part='+(part.value-1):'')
 a.download='';a.click()
}
async function send(op=action.value){
 if(busy.value)return
 pending.value=true;notice.value='';error.value=''
 try{
  const body:any={action:op}
  if(op==='retry_backup'){
   body.job_id=selected.value.id
   body.password=password.value
  }else if(op==='policy'){body.policy=policy.value;body.revision=revision.value}
  else{
   if(op==='external_policy')Object.assign(body,{policy:extForm.value,revision:extVersion.value})
   if(op==='external_lock')Object.assign(body,{copy_id:selected.value.id,locked:!selected.value.locked,revision:replica.value.revision})
   if(selected.value)body.point=selected.value.id
   if(pathAction.value||op==='replica_off'||op==='replicate')body.revision=targetRevision.value
   if(pathAction.value){body.root=targetId.value;body.folder=folder.value}
   if(op==='receive_target')Object.assign(body,{root:replica.value.scan.target.root,folder:replica.value.scan.target.folder,stamp:selected.value.stamp,revision:targetRevision.value})
   if(op==='selective')Object.assign(body,{document:docCode.value,scope:scope.value,revision:revisionLabel.value,corrupt:corrupt.value,confirm:confirmation.value})
   if(needPassword.value)body.password=password.value
   if(needId.value)body.confirm=confirmation.value
   if(op==='manual'){body.note=note.value;body.mode=manualMode.value}
   if(stage.value)body.token=stage.value.token
   if(data.value.export)body.id=data.value.export.id
  }
  if(op==='download')await download(body)
  else{
   let res:any
   if(op==='import'){
    if(!file.value)throw Error('请选择备份包')
    paused.value=false
    res=await transfer(props.api,file.value,password.value,()=>disposed||paused.value,x=>transferState.value=x)
   }else if(op==='cancel'||op==='nas'){
    res=await props.api('backups/transfer',{...body,...selected.value})
   }else res=await props.api('backups',body)
   if(res.job){data.value.job=res.job;notice.value='任务已提交，可离开页面，稍后在任务记录查看结果。'}
   else notice.value=op==='policy'?'自动备份设置已保存':'操作已完成'
  }
  if(op==='policy')editing.value=false
  if(op==='external_policy'){extForm.value=undefined;notice.value='外部策略已保存，未更改本机计划或同步开关。'}
  dialog.value?.close()
 }catch(e:any){error.value=e.message;if(e.status===403||e.status===404){dialog.value?.close();data.value=null}
  if(!action.value)poll(15000)
  return}
 finally{pending.value=false;password.value=''}
 await refresh()
}
onMounted(()=>refresh())
onBeforeUnmount(()=>{disposed=true;clearTimeout(timer);password.value=''})
</script>
<template>
<div class="backup-page">
 <div class="page-title"><div><div class="eyebrow">BACKUP &amp; RECOVERY</div><h1>备份与恢复</h1><p>整站备份包含账号、权限、审批记录、历史图纸和原件。时间均为北京时间。</p></div>
 <div class="bk-actions"><button :disabled="pending" @click="refresh()">刷新</button><button class="primary" :disabled="busy||!data?.online" @click="ask('manual')">立即备份</button></div></div>
 <p v-if="error" class="error notice" role="alert">{{error}}</p>
 <p v-if="waiting" class="notice" role="status">站点正在维护，完成后会自动刷新。切换恢复库后请重新登录。</p>
 <p v-else-if="data?.job" class="notice" role="status">{{data.job.label}} · {{data.job.message||data.job.status}}</p>
 <p v-else-if="notice" class="notice" role="status">{{notice}}</p>
 <template v-if="data">
 <label v-if="data.job?.total" class="bk-progress">{{size(data.job.done)}} / {{size(data.job.total)}} · {{Math.floor(data.job.done*100/data.job.total)}}% <progress :value="data.job.done" :max="data.job.total"/></label>
 <p v-if="!data.online" class="notice error">备份服务未运行，请检查 Web 服务。</p>
 <div class="bk-stats panel">
  <div><span>最近成功备份</span><strong>{{stamp(data.last)}}</strong></div>
  <div><span>下次自动备份</span><strong>{{data.policy.enabled?stamp(data.next):'未开启'}}</strong></div>
  <div><span>恢复点 · 逻辑总量</span><strong>{{data.items.length}} 份 · {{size(data.items.reduce((n:number,x:any)=>n+x.size,0))}}</strong></div>
  <div><span>数据卷可用空间</span><strong>{{size(data.free)}}</strong><progress :value="data.free" :max="data.total"/></div>
 </div>
 <BackupActivity :alerts="data.alerts||[]" :logs="data.logs||data.recent||[]" :retry="data.retry"
  :busy="busy" :online="data.online" :size="size" :stamp="stamp" @read="markRead" @retry="ask('retry_backup',$event)"/>
 <section class="panel bk-box">
 <header><h2>自动备份</h2><button :disabled="busy" @click="editing=!editing;policy={...data.policy};revision=data.revision">{{editing?'取消编辑':'修改设置'}}</button></header>
 <form v-if="editing" class="bk-fields" @submit.prevent="send('policy')">
  <label><input type="checkbox" v-model="policy.enabled"> 开启每日备份</label>
  <label>每天执行时间<input type="time" required v-model="policy.time"></label>
  <label>自动备份方式<select v-model="policy.mode"><option value="incremental">文件增量</option><option value="full">全量</option></select></label>
  <label>按日保留（份）<input required type="number" min="1" max="90" v-model.number="policy.daily"></label>
  <label>按周保留（份）<input required type="number" min="0" max="52" v-model.number="policy.weekly"></label>
  <label>按月保留（份）<input required type="number" min="0" max="36" v-model.number="policy.monthly"></label>
  <label class="bk-option"><input type="checkbox" v-model="policy.monthly_full"> 每月首次自动备份使用全量</label>
  <label class="bk-option"><input type="checkbox" v-model="policy.monthly_drill"> 每月首次成功后独立演练</label>
  <button class="primary" :disabled="busy">保存设置</button>
 </form>
 <p v-else>{{data.policy.enabled?'每天 '+data.policy.time:'计划已关闭'}} · {{modeName(data.policy.mode)}} · 保留最近 {{data.policy.daily}} 天、{{data.policy.weekly}} 周、{{data.policy.monthly}} 月各自最新的一份。</p>
 <p v-if="data.policy.monthly_full||data.policy.monthly_drill" class="muted">{{data.policy.monthly_full?'每月首次全量 · ':''}}{{data.policy.monthly_drill?'每月自动演练':''}}</p>
 <p v-if="data.drill">最近一次演练通过 · {{stamp(data.drill.at)}} · {{data.drill.point}} · 差异表 {{data.drill.changed}} 项</p>
 <p>数据库每次完整备份。文件增量只在增量恢复点之间复用相同内容，首次建立基准。每个恢复点都能直接隔离恢复，导出时包含全部文件。</p>
 <p class="muted">备份时短暂停写。自动备份校验成功后才会清理过期的未锁定自动备份。本站恢复点保存在原数据卷，外部副本单独管理。</p>
 </section>
 <BackupMonitor :replica="replica" :api="props.api" :busy="busy" @changed="refresh()"/>
 <section v-if="replica" class="panel bk-box bk-replica">
 <header><h2>外部备份路径</h2>
 <div class="bk-actions">
 <button v-if="replica.active&&!picking" :disabled="busy" @click="ask('replica_off')">停用外部副本</button>
 <button v-if="!picking" :disabled="busy" @click="pick">{{replica.active?'更改路径':'设置路径'}}</button>
 <button v-else :disabled="busy" @click="picking=false">取消编辑</button>
 </div></header>
 <div v-if="replica.active" class="bk-destination">
 <div><span :class="['bk-badge',{'bk-good':replica.available}]">{{replica.available?'已启用':'等待挂载'}}</span> {{replica.active.remote?'网络共享':'本机硬盘'}} <strong>{{replica.active.path}}</strong></div>
 <p v-if="replica.last">上次副本已校验 · {{stamp(replica.last.at)}} · {{size(replica.last.size)}} · 当时剩余 {{size(replica.last.free)}}<small>{{replica.last.filename}}</small></p>
 <p v-else>下一次手动或自动备份完成后将复制到此处。也可以在历史记录中选择「立即复制」。</p>
 </div>
 <p v-else>尚未启用。可将完整加密副本自动保存至另一块硬盘或已挂载的 NAS 共享。</p>
 <p v-if="!replica.online&&!replica.active&&!replica.monitor" class="muted">设备列表暂不可用，外部存储需另行配置发现服务。本机备份保持运行。</p>
 <p v-if="replica.pending" class="notice" :class="{error:!!replica.failure}">待复制 {{replica.pending}} 份。{{replica.failure?.message}} {{replica.failure?'下次尝试 '+stamp(replica.retry):''}}</p>
 <div v-if="picking" class="bk-picker">
 <label>存储位置<select v-model="targetId" :disabled="busy">
 <option disabled value="">请选择已挂载的存储</option>
 <option v-for="r in replica.roots" :key="r.id" :value="r.id">{{r.remote?'网络共享':'本机硬盘'}} · {{r.base}} · {{r.fs}}</option>
 </select></label>
 <label>自定义子目录<input :disabled="busy" maxlength="180" v-model="folder" placeholder="例如 EDM备份/研发中心"></label>
 <p>完整路径 <strong>{{destination||'请选择存储位置'}}</strong></p>
 <div class="bk-actions"><button :disabled="busy||!chosen||!folder" @click="ask('probe_target')">测试目录</button>
 <button :disabled="busy||!chosen||!folder" @click="ask('scan_target')">只扫描备份</button>
 <button class="primary" :disabled="busy||!chosen||!folder" @click="ask('enable_target')">验证并启用</button></div>
 </div>
 <div v-if="replica.scan">
 <strong>扫描结果 · {{replica.scan.target.path}}</strong><small>显示前 50 份，不会启用外部同步。</small>
 <p v-if="!replica.scan.rows.length">未找到受支持的备份包。</p>
 <p v-for="x in replica.scan.rows" :key="x.stamp">{{x.name}} · {{size(x.size)}} <button :disabled="busy" @click="ask('receive_target',x)">从存储卷导入</button></p></div>
 <p v-if="replica.probe" class="muted">最近验证于 {{stamp(replica.probe.at)}} · {{replica.probe.path}} · 当时可用 {{size(replica.probe.free)}}</p>
 <p class="muted">请先在飞牛挂载另一台 NAS 的 SMB 或 NFS 共享，再刷新选择。共享凭据只由飞牛管理。副本失败时保留本机恢复点，每 15 分钟重试。外部保留策略独立设置。请另行保管站点密钥。</p>
 </section>
 <section v-if="external" class="panel bk-box bk-external">
 <header><h2>外部增量与保留策略</h2>
 <button v-if="!extForm" :disabled="busy" @click="editExternal">修改外部策略</button>
 <button v-else :disabled="busy" @click="extForm=undefined">取消修改</button></header>
 <p v-if="!replica.active" class="muted">同步未开启。可以先设置策略，启用外部路径后才会复制和清理。</p>
 <form v-if="extForm" class="bk-fields" @submit.prevent="ask('external_policy')">
 <label>外部备份方式<select v-model="extForm.mode"><option value="incremental">文件增量</option><option value="full">全量</option></select></label>
 <label>按日保留（份）<input required type="number" min="1" max="365" v-model.number="extForm.daily"></label>
 <label>按周保留（份）<input required type="number" min="0" max="104" v-model.number="extForm.weekly"></label>
 <label>按月保留（份）<input required type="number" min="0" max="120" v-model.number="extForm.monthly"></label>
 <label class="ext-toggle"><input type="checkbox" v-model="extForm.cleanup"> 自动清理过期副本</label>
 <button class="primary" :disabled="busy">保存外部策略</button>
 </form>
 <div v-else class="bk-actions">
 <strong>{{modeName(external.policy.mode)}}</strong>
 <span :class="['bk-badge',{'bk-good':external.policy.cleanup}]">{{external.policy.cleanup?'自动清理已开启':'自动清理已关闭'}}</span>
 <span>按日 {{external.policy.daily}} 份 · 按周 {{external.policy.weekly}} 份 · 按月 {{external.policy.monthly}} 份</span>
 </div>
 <p v-if="(extForm||external.policy).mode==='incremental'">首次建立基准，以后只传输变化的文件和完整数据库。每份 .edminc 目录都可单独恢复，请完整保留目录，勿改写共享分片。</p>
 <p v-else>每次生成一份完整的 .edmbak 加密包。切换为文件增量可减少重复传输。</p>
 <p class="muted">按备份日期分别取每日、每周、每月的最新一份，重叠只保留一次。仅清理当前路径下本版登记的过期自动副本。手动、锁定及旧版副本均保留。</p>
 <p v-if="external.cleanup" :class="{error:external.cleanup.skipped}">最近清理 {{stamp(external.cleanup.at)}} · 已删除 {{external.cleanup.removed}} 份 · 未完成 {{external.cleanup.skipped}} 份<span v-if="external.cleanup.skipped">，请检查目标完整性。</span></p>
 <details v-if="external.count"><summary>当前路径的外部记录 · {{external.count}} 份 · 按已保存策略超出保留范围 {{external.eligible}} 份</summary>
 <div class="bk-scroll bk-history"><table><thead><tr><th>备份日期与文件名</th><th>方式</th><th>传输与复用</th><th>保留状态</th><th>操作</th></tr></thead>
 <tbody><tr v-for="x in external.records.slice((extPage-1)*10,extPage*10)" :key="x.id">
 <td>{{stamp(x.source_at)}}<small>{{x.filename}}</small></td><td>{{modeName(x.mode)}}<small>{{x.automatic?'自动':'手动'}}</small></td>
 <td>发送 {{size(x.sent)}}<small>复用 {{size(x.reused)}} · 共享 {{size(x.linked)}}</small></td>
 <td>{{!x.automatic?'手动保护':x.locked?'外部锁定':x.local_lock?'本机锁定':x.eligible?'超出保留范围':'保留'}}</td>
 <td><button v-if="x.automatic" :disabled="busy" @click="ask('external_lock',x)">{{x.locked?'解除外部锁定':'锁定外部副本'}}</button></td>
 </tr></tbody></table></div>
 <div class="bk-actions" v-if="external.count>10"><button :disabled="extPage===1" @click="extPage--">上一页</button>{{extPage}} / {{Math.ceil(external.count/10)}}<button :disabled="extPage*10>=external.count" @click="extPage++">下一页</button></div>
 </details>
 </section>
 <section v-if="stage"   class="panel bk-box bk-stage">
 <header><h2>隔离恢复核对</h2><strong>当前站点尚未切换</strong></header>
 <p>{{stage.point}} · {{stamp(stage.at)}}</p>
 <div class="bk-scroll"><table><thead><tr><th>数据范围</th><th>账号</th><th>授权</th><th>图纸</th><th>文件</th></tr></thead><tbody>
 <tr v-for="(k,i) in ['live','restored']" :key="k"><th>{{i?'隔离库':'核对时现库'}}</th><td v-for="(n,j) in stage[k]" :key="j">{{n}}</td></tr>
 </tbody></table></div>
 <details v-if="stage.changes.length"><summary>发现 {{stage.changes.length}} 项业务差异，展开核对</summary><p>{{stage.changes.join('、')}}</p></details>
 <p v-else>未发现业务表差异。登录会话、审计、登录计数和后台心跳单独处理。</p>
 <p v-if="!stage.allowed" class="error">账号、授权、审批或正式资料等受保护内容有变化，已禁止切换。请联系维护人员核对。</p>
 <div class="bk-actions"><button :disabled="busy" @click="ask('repair',{id:stage.point})">补回缺失文件</button><button :disabled="busy" @click="ask('discard',{id:stage.point})">移除隔离副本</button><button class="bk-danger" :disabled="busy||!stage.allowed" @click="ask('activate',{id:stage.point})">切换至恢复库</button></div>
 </section>
 <section class="panel bk-box">
 <header><h2>备份历史</h2><div class="bk-actions"><select aria-label="备份类型" v-model="filter" @change="page=1"><option v-for="k in ['全部','手动','自动','切换前','导入','升级 / 历史']" :key="k">{{k}}</option></select><button :disabled="busy" @click="ask('import')">导入加密包</button></div></header>
 <details><summary>从服务器目录导入</summary><p>可扫描本站 backup-inbox 和维护人员配置的只读备份目录。使用外接盘或网络共享时，请在「外部备份路径」中选择目录，点「只扫描备份」。</p>
 <button :disabled="busy" @click="scanLocal">扫描本机目录</button>
 <p v-for="x in local" :key="x.alias+x.name">{{x.alias}} / {{x.name}} · {{x.invalid?'无法读取':size(x.size)}} <button v-if="!x.invalid" :disabled="busy" @click="ask('nas',x)">导入</button></p></details>
 <p v-if="data.upload&&!data.job">未完成上传 · {{size(data.upload.offset)}} / {{size(data.upload.size)}} <button :disabled="busy" @click="ask('import')">续传</button> <button :disabled="busy" @click="ask('cancel',data.upload)">取消上传</button></p>
 <div class="notice" v-if="data.export">已生成 {{data.export.point}} · {{size(data.export.size)}} <button :disabled="busy" @click="ask('download')">下载加密包</button> <button :disabled="busy" @click="ask('clear_export')">移除下载包</button></div>
 <p v-if="!rows.length" class="muted">没有符合条件的备份。点击「立即备份」创建首份整站恢复点。</p>
 <div v-else class="bk-scroll bk-history"><table><thead><tr><th>时间与编号</th><th>类型</th><th>内容</th><th>状态</th><th>操作</th></tr></thead>
 <tbody><tr v-for="r in rows.slice((page-1)*10,page*10)" :key="r.id">
 <td><strong>{{stamp(r.at)}}</strong><small>{{r.id}}</small><small v-if="r.note">{{r.note}}</small></td>
 <td>{{r.kind}}<small>{{modeName(r.mode)}}</small><small v-if="r.locked">已锁定</small></td>
 <td>完整 {{size(r.size)}}<small v-if="r.at">{{r.docs}} 份图纸 · {{r.files}} 个文件</small>
 <small v-if="r.mode==='incremental'">本次写入 {{size(r.size-r.shared)}}<br>复用 {{r.reused}} 个文件 · {{size(r.shared)}}</small></td>
 <td><span :class="['bk-badge',{'bk-good':r.status==='已校验'}]">{{r.status}}</span><small v-if="r.checked">{{stamp(r.checked)}}</small>
 <small v-if="r.pending">等待复制</small><details v-if="r.copy"><summary>副本已校验</summary><small>{{stamp(r.copy.at)}} · {{r.copy.path}}/{{r.copy.filename}}</small><small>SHA-256 {{r.copy.sha}}</small></details></td>
 <td><div class="bk-actions">
 <button :disabled="busy" @click="ask('check',r)">校验</button>
 <button :disabled="busy||!!stage||r.status!=='已校验'" @click="ask('restore',r)">隔离恢复</button>
 <button :disabled="busy||!!data.export||r.status!=='已校验'" @click="ask('export',r)">导出完整包</button>
 <button :disabled="busy||r.status!=='已校验'" @click="ask('drill',r)">恢复演练</button>
 <button :disabled="busy||r.status!=='已校验'" @click="ask('selective',r)">指定附件修复</button>
 <button v-if="replica?.active" :disabled="busy||!replica.available||r.status!=='已校验'" @click="ask('replicate',r)">立即复制</button>
 <button v-if="r.managed" :disabled="busy" @click="ask(r.locked?'unlock':'lock',r)">{{r.locked?'解锁':'锁定'}}</button>
 <button v-if="r.managed&&!r.locked" class="bk-danger" :disabled="busy||r.pending" @click="ask('remove',r)">删除</button>
 </div></td></tr></tbody></table></div>
 <div v-if="rows.length>10" class="bk-actions"><button :disabled="page===1" @click="page--">上一页</button>{{page}} / {{Math.ceil(rows.length/10)}}<button :disabled="page*10>=rows.length" @click="page++">下一页</button></div>
 <p class="muted">升级保护点不可删除。旧版备份需使用配套版本核查。校验通过后可隔离恢复，切换另需确认。</p>
 </section>
 </template>
 <dialog ref="dialog" class="bk-dialog" @close="closed" @cancel="pending&&$event.preventDefault()">
 <form v-if="action" @submit.prevent="send()"><h2>{{titles[action]}}</h2>
 <p>{{hints[action]}}</p>
 <template v-if="action==='retry_backup'">
  <p>{{selected.label}} · {{stamp(selected.at)}}<span v-if="['full','incremental'].includes(selected.mode)"> · {{modeName(selected.mode)}}</span></p>
  <p v-if="selected.point">恢复点 {{selected.point}}</p>
  <p class="bk-danger">{{selected.message}}</p>
  <p v-if="['auto','manual'].includes(selected.action)">备份期间会短暂停写，请先保存工作。</p>
 </template>
 <p v-if="action==='external_policy'&&extForm">{{modeName(extForm.mode)}} · {{extForm.cleanup?'启用自动清理':'不自动清理'}} · 日 {{extForm.daily}} / 周 {{extForm.weekly}} / 月 {{extForm.monthly}}</p>
 <p v-if="action==='external_lock'">{{selected.locked?'解除锁定':'锁定'}} · {{selected.filename}}</p>
 <strong v-if="pathAction">{{destination}}</strong>
 <strong v-else-if="action==='replicate'||action==='replica_off'">{{replica?.active?.path}}</strong><strong v-if="selected">{{selected.id}}</strong>
 <p v-if="action==='activate'&&stage?.changes.length" class="bk-danger">存在 {{stage.changes.length}} 项业务差异，切换后将以恢复库为准。</p>
 <template v-if="action==='manual'">
 <label>本次备份方式<select v-model="manualMode"><option value="incremental">文件增量</option><option value="full">全量</option></select></label>
 <p>{{manualMode==='incremental'?'完整备份数据库，复用已校验的相同文件，未命中时新建独立副本。':'完整备份数据库，并独立复制所有文件。'}}不改变自动计划。</p>
 <label>备注（可选）<input maxlength="80" v-model="note" placeholder="例如 月末归档"></label></template>
 <p v-if="selected?.name">{{selected.name}} · {{size(selected.size)}}</p>
 <p v-if="['restore','drill'].includes(action)">隔离文件约 {{size(selected.vault_size)}}，数据库预估 {{size(selected.db_size)}}。文件卷可用 {{size(data.free)}}，数据库卷可用 {{data.db_free?size(data.db_free):'需另行核对'}}。正式切换还需要全量保护点空间。</p>
 <template v-if="action==='selective'">
 <label>图号<input v-model.trim="docCode"></label><label>资料区编号<input inputmode="numeric" v-model.trim="scope"></label><label>系统修订（可选）<input v-model.trim="revisionLabel"></label>
 <label class="bk-option"><input type="checkbox" v-model="corrupt"> 同时隔离并修复内容损坏的文件</label>
 <label v-if="corrupt">输入“隔离损坏文件”确认<input required v-model="confirmation"></label></template>
 <label v-if="action==='download'&&data.export?.volumes">下载范围<select v-model.number="part"><option :value="0">完整包 · 支持续传</option><option v-for="n in data.export.volumes" :key="n" :value="n">第 {{n}} 卷 / {{data.export.volumes}}</option></select></label>
 <template v-if="action==='import'">
 <input required type="file" multiple :disabled="pending" @change="chooseFile">
 <p v-if="file">已选 {{size(file.size)}}，建议预留 {{size(2*file.size+536870912)}} 以上空间。</p>
 <div v-if="transferState" class="bk-progress"><progress :value="transferState.offset" :max="transferState.size"/>
 <p>{{size(transferState.offset)}} / {{size(transferState.size)}} · {{size(transferState.rate)}}/秒 <span v-if="transferState.seconds">· 预计剩余 {{transferState.seconds}} 秒</span></p>
 <button type="button" v-if="pending" :disabled="paused" @click="paused=true">{{paused?'正在暂停':'暂停上传'}}</button></div>
 </template>
 <label v-if="needId">输入上方完整备份编号确认<input required v-model="confirmation" autocomplete="off"></label>
 <label v-if="needPassword">当前管理员密码<input type="password" required autocomplete="current-password" v-model="password"></label>
 <p role="alert" v-if="error" class="error">{{error}}</p>
 <div class="bk-actions"><button type="button" :disabled="pending" @click="dialog?.close()">取消</button><button :disabled="pending||(needId&&confirmation!==selected?.id)" :class="needId?'bk-danger':'primary'">{{pending?'正在提交…':titles[action]}}</button></div>
 </form></dialog>
</div>
</template>
<style scoped>
.bk-progress progress{display:block;width:100%;accent-color:#0f766e}
.bk-box .bk-option,.bk-dialog .bk-option{display:flex;align-items:center;gap:6px}
.bk-option input[type=checkbox]{width:auto}
.bk-dialog{max-height:92vh;overflow:auto}
.bk-dialog input[type=file]{max-width:100%;min-width:0}
.bk-box details{overflow-wrap:anywhere}

.backup-page{display:grid;min-width:0;grid-template-columns:minmax(0,1fr);gap:16px}
.backup-page .page-title,.bk-box header,.bk-actions,.bk-fields{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.backup-page .page-title,.bk-box header{justify-content:space-between}
.bk-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:20px;padding:22px}
.bk-stats strong,.bk-box small{display:block;margin-top:6px}
.bk-stats span,.bk-box small{color:#586e80;font-size:13px}
.bk-stats strong{font-size:17px}
.bk-stats progress{width:100%;height:5px;accent-color:#16796f}
.bk-box{min-width:0;padding:20px;display:grid;gap:14px;grid-template-columns:minmax(0,1fr)}
.bk-box h2,.bk-box p,.bk-dialog p{margin:0;line-height:1.65;overflow-wrap:anywhere}
.bk-fields{align-items:end;gap:16px}
.bk-fields label:not(:first-child),.bk-dialog label{display:grid;gap:6px}
.bk-fields input[type=number]{width:118px}
.bk-fields input[type=checkbox]{width:auto;vertical-align:middle}
.bk-fields select,.bk-actions select{width:auto}
.bk-scroll{overflow-x:auto}
.bk-scroll table{width:100%;min-width:650px}
.bk-scroll td{white-space:normal;overflow-wrap:anywhere;max-width:320px}
.bk-scroll td:first-child{min-width:175px}
.bk-scroll td:last-child{min-width:180px}
.bk-scroll button{padding:5px 10px;font-size:13px}
.bk-badge{background:#fff3d8;color:#86500d;border-radius:6px;display:inline-block;padding:4px 8px;white-space:nowrap}
.bk-good{background:#dff5eb;color:#086648}
.bk-picker,.bk-destination{display:grid;gap:12px;grid-template-columns:minmax(0,1fr);border-radius:8px;background:#f1f7f8;padding:16px;overflow-wrap:anywhere}
.bk-picker label{display:grid;gap:6px;grid-template-columns:minmax(0,1fr)}
.bk-picker select,.bk-picker input{width:100%;min-width:0}
.bk-replica strong,.bk-history details{overflow-wrap:anywhere}
.bk-history summary{cursor:pointer;color:#096d68;font-size:13px;margin-top:5px}
.bk-external summary{cursor:pointer;color:#116960}
.bk-external .bk-fields label:first-child{display:grid;gap:6px}
.bk-external .bk-fields label.ext-toggle:not(:first-child){display:flex;align-items:center;gap:6px;align-self:flex-end;min-height:42px}.bk-external .bk-fields button{min-height:42px}
.bk-external small{overflow-wrap:anywhere}
.bk-stage{border-left:4px solid #ca851c}
.bk-danger{color:#ad2b22;border-color:#dbb1ac}
.bk-dialog{margin:auto;width:min(480px,94vw);padding:24px;border:1px solid #c5d6df;border-radius:14px;color:inherit}
.bk-dialog::backdrop{background:#12283a80}
.bk-dialog form{display:grid;gap:16px;overflow-wrap:anywhere}
.bk-dialog .bk-actions{justify-content:flex-end}
@media(max-width:660px){
 .bk-history table,.bk-history tbody,.bk-history td{display:block;min-width:0!important;width:100%;max-width:none!important}
 .bk-history thead{display:none}
 .bk-history tr{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:12px 0;border-top:1px solid #d5e3eb}
 .bk-history td{padding:5px;border:0}
 .bk-history td:first-child,.bk-history td:last-child,.bk-history td:nth-child(4){grid-column:1/-1}
 .bk-stage table{min-width:0;font-size:12px}
 .bk-stage td,.bk-stage th{min-width:0!important;padding:6px 3px}
 .bk-box{padding:14px}.bk-stats{grid-template-columns:1fr 1fr}.bk-stats strong{font-size:14px}}
</style>
