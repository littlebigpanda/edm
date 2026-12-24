<script setup lang="ts">
import {ref,computed,watch,onMounted,onBeforeUnmount} from 'vue';
import AttributeFields from './AttributeFields.vue';
import MigrationManifestEditor from './MigrationManifestEditor.vue';
import MigrationWorkbook from './MigrationWorkbook.vue';
import {draftMigration,readMigrationDraft} from './migration_manifest';
import {uploadMigrationBatch,MigrationPaused} from './migration_queue';
import {fileFingerprint,sha256Bytes} from './file_fingerprint';
const props=defineProps<{api:any,user:any,boot:any,initialDocumentId?:string}>();
const tab=ref('uploads'),busy=ref(false),error=ref(''),notice=ref(''),query=ref(''),documents=ref<any[]>([]),selectedDoc=ref<any>(null);
const tasks=ref<any[]>([]),task=ref<any>(null),packet=ref<any[]>([]),reason=ref(''),attributes=ref<any>({}),progress=ref(0),paused=ref(false);
const jobs=ref<any[]>([]),job=ref<any>(null),manifestText=ref(''),batchKey=ref(''),preview=ref<any>(null),migrationRow=ref<any>(null);
const folderFiles=ref<Map<string,File>>(new Map());let active=true;let controller:AbortController|null=null;
let selectionGeneration=0;const sourcePending=ref(false),attributeClearConfirmed=ref(false);
const originalAttributes=ref<any>({});
const previewLimit=ref(100*1024**2);
const preflightHash=ref<{bytes:number,total:number}|null>(null);
let fileHashes=new WeakMap<File,string[]>();
const attributeRemovals=computed(()=>Object.entries(originalAttributes.value).filter(([key,value])=>value!==null&&value!==''&&(attributes.value[key]===undefined||attributes.value[key]===null||String(attributes.value[key]).trim()==='')).map(([key,value])=>({key,value,label:(selectedDoc.value?.source_template||task.value?.template)?.fields?.find((field:any)=>field.key===key)?.label||key})));
watch(()=>JSON.stringify([attributes.value,selectedDoc.value?.id,task.value?.id]),()=>{attributeClearConfirmed.value=false},{flush:'sync'});
const manifestOptions=ref({scope_id:0,namespace:'LEGACY',category:'机械零件',group_by:'directory'}),extensions=ref<string[]>([]);
const previewText=ref(''),batchReviewed=ref(false),batchRunning=ref(false),batchProgress=ref<any>(null);
const manifestRows=computed(()=>{try{return readMigrationDraft(manifestText.value)}catch{return[]}});
const manifestError=computed(()=>{if(!manifestText.value.trim())return '';try{readMigrationDraft(manifestText.value);return ''}catch(e:any){return e.message}});
const batchCounts=computed(()=>({done:job.value?.rows.filter((row:any)=>row.status==='UPLOADED').length||0,
 skipped:job.value?.rows.filter((row:any)=>row.status==='RETRACTED').length||0,
 pending:job.value?.rows.filter((row:any)=>['PLANNED','CREATED'].includes(row.status)).length||0}));
function dispose(){fileHashes=new WeakMap();preflightHash.value=null;selectionGeneration++;sourcePending.value=false;originalAttributes.value={};attributeClearConfirmed.value=false;active=false;paused.value=true;controller?.abort();folderFiles.value.clear();packet.value=[];jobs.value=[];job.value=null;tasks.value=[];task.value=null;manifestText.value='';preview.value=null;selectedDoc.value=null;attributes.value={};batchProgress.value=null;error.value='';notice.value=''}
onBeforeUnmount(dispose);watch(()=>props.user.id,dispose);
const template=computed(()=>task.value?.current_template||task.value?.template||selectedDoc.value?.template||(props.boot.attribute_templates||[]).find((row:any)=>row.category===selectedDoc.value?.category)||(props.boot.attribute_templates||[]).find((row:any)=>row.id==='general-v1'));
const received=computed(()=>task.value?.status==='COMMITTED'?task.value.files.reduce((sum:number,row:any)=>sum+row.size,0):(task.value?.chunks||[]).filter((row:any)=>row.present).reduce((sum:number,row:any)=>sum+row.size,0));
const total=computed(()=>(task.value?.files||packet.value).reduce((sum:number,row:any)=>sum+(row.size||row.file?.size||0),0));
const size=(value:number)=>value>=1024**3?(value/1024**3).toFixed(2)+' GB':(value/1024**2).toFixed(2)+' MB';
function clearDeniedTransfer(){fileHashes=new WeakMap();preflightHash.value=null;selectionGeneration++;sourcePending.value=false;selectedDoc.value=null;task.value=null;migrationRow.value=null;packet.value=[];attributes.value={};originalAttributes.value={};attributeClearConfirmed.value=false;progress.value=0;reason.value='';documents.value=[];tasks.value=[];jobs.value=[];job.value=null;preview.value=null;manifestText.value='';folderFiles.value.clear();batchProgress.value=null;batchReviewed.value=false}
async function run(action:any,message=''){if(busy.value)return;busy.value=true;error.value='';notice.value='';try{await action();if(active&&message)notice.value=message}catch(e:any){if(active){if([401,403,404].includes(e.status))clearDeniedTransfer();error.value=e.message}}finally{if(active)busy.value=false}}
async function load(){const [uploads,migrations]=await Promise.all([props.api('transfers/uploads'),props.api('transfers/migrations')]);if(!active)return;tasks.value=uploads.items;jobs.value=migrations.items;extensions.value=uploads.original_extensions||[];if(Number.isSafeInteger(uploads.preview_source_bytes)&&uploads.preview_source_bytes>0)previewLimit.value=uploads.preview_source_bytes}
async function search(){const response=await props.api('transfers/documents?q='+encodeURIComponent(query.value));if(active)documents.value=response.items}
async function selectDoc(row:any){
 const ticket=++selectionGeneration,actor=props.user.id;progress.value=0;selectedDoc.value=null;task.value=null;migrationRow.value=null;packet.value=[];attributes.value={};originalAttributes.value={};reason.value='';error.value='';notice.value='';sourcePending.value=!!row;
 const current=()=>active&&ticket===selectionGeneration&&props.user.id===actor;
 if(!row)return;
 try{const source=await props.api('transfers/documents/'+row.id);if(!current())return;
  selectedDoc.value=source;originalAttributes.value={...source.attributes};
  const fields=new Set(source.template.fields.map((field:any)=>field.key));attributes.value=Object.fromEntries(Object.entries(source.attributes).filter(([key])=>fields.has(key)));
 }catch(e:any){if(current()){if([401,403,404].includes(e.status))clearDeniedTransfer();error.value=e.message}}finally{if(current())sourcePending.value=false}
}
function pick(event:Event){
 const input=event.target as HTMLInputElement,files=Array.from(input.files||[]);packet.value=[];error.value='';
 if(files.length>20||files.reduce((n,f)=>n+f.size,0)>4*1024**3){error.value='续传附件合计上限 4 GiB、20 份；请重新选择';return}
 for(const file of files)if(file.size<1||file.size>2*1024**3||(/\.pdf$/i.test(file.name)&&file.size>previewLimit.value)){
  error.value=file.name+' 的大小超出上限，未开始读取文件。PDF 最多 '+previewLimit.value/1024**2+' MiB，其他原件最多 2 GiB';return
 }
 if(task.value){packet.value=files.map(file=>({file,path:(file as any).webkitRelativePath||file.name}));return}
 packet.value=files.map(file=>({file,path:(file as any).webkitRelativePath||file.name,size:file.size,role:file.name.toLowerCase().endsWith('.pdf')?'pdf':/\.(stp|step)$/i.test(file.name)&&file.size<=previewLimit.value?'step':'native',pairing_note:''}))
}
async function begin(){await run(async()=>{
 if(sourcePending.value||!selectedDoc.value)throw Error('请先选择并读取当前草稿');
 if(attributeRemovals.value.length&&!attributeClearConfirmed.value)throw Error('请核对并确认将清除的技术属性');
 const target=JSON.parse(JSON.stringify(selectedDoc.value)),values=JSON.parse(JSON.stringify(attributes.value)),selected=packet.value.map(row=>({...row})),entryReason=reason.value,migration=migrationRow.value?.id,ticket=selectionGeneration;
 const current=()=>active&&ticket===selectionGeneration;
 paused.value=false;progress.value=0;const files=[];
 if(packet.value.length>20||packet.value.reduce((sum,row)=>sum+row.file.size,0)>4*1024**3)throw Error('单次续传检入限 20 个附件、4 GB');
 for(const row of selected){
  if(row.path.split('/').pop()!==row.file.name)throw Error('相对路径必须保留原文件名：'+row.file.name);
  if(row.file.size<1||row.file.size>2*1024**3)throw Error('单文件大小限 1 字节—2 GB');
  const hashes=await fileFingerprint(row.file,bytes=>{progress.value+=bytes},()=>current()&&!paused.value);
  files.push({path:row.path,size:row.file.size,role:row.role,pairing_note:row.pairing_note,sha256:row.sha256||'',chunk_sha256:hashes});
 }
 if(!current()||paused.value)return;
 const response=await props.api('transfers/uploads',{key:crypto.randomUUID(),document_id:target.id,version:target.version,source_head_id:target.source_head_id,template:target.template,files,reason:entryReason,attributes:values,migration_row_id:migration});
 if(!current())return;bindTask(response);progress.value=0;await load();
},'已固定原文件分块摘要并建立可续传任务；尚未提交检入')}
function bindTask(response:any){task.value=response;originalAttributes.value={...response.attributes};const fields=new Set((response.current_template||response.template).fields.map((field:any)=>field.key));attributes.value=Object.fromEntries(Object.entries(response.attributes).filter(([key])=>fields.has(key)))}
async function openTask(row:any){await run(async()=>{selectionGeneration++;sourcePending.value=false;const response=await props.api('transfers/uploads/'+row.id);if(!active)return;bindTask(response);selectedDoc.value=null;packet.value=[];reason.value=response.reason;progress.value=received.value;tab.value='uploads'},'重新选择相同的原文件，可核对已接收分块后继续')}
async function sendChunks(){await run(async()=>{
 if(!task.value||task.value.status!=='OPEN')throw Error('请选择活动上传任务');
 paused.value=false;progress.value=0;controller=new AbortController();const current=task.value;
 const recorded=new Map(current.chunks.map((row:any)=>[row.file_index+':'+row.offset,row]));
 try{
  for(let index=0;index<current.files.length;index++){
   const description=current.files[index];const selected=packet.value.find(row=>row.path===description.path);
   if(!selected||selected.file.size!==description.size)throw Error('请重新选择大小、原相对路径一致的文件：'+description.path);
   for(let offset=0;offset<description.size;offset+=current.chunk_bytes){
    if(!active||paused.value)return;
    const block=selected.file.slice(offset,Math.min(offset+current.chunk_bytes,description.size));
    const digest=await sha256Bytes(await block.arrayBuffer());if(!active||paused.value)return;
    const sha=Array.from(new Uint8Array(digest)).map(value=>value.toString(16).padStart(2,'0')).join('');
    if(description.chunk_sha256&&description.chunk_sha256[offset/current.chunk_bytes]!==sha)throw Error('所选文件与建任务时的原文件不同：'+description.path);
    const old:any=recorded.get(index+':'+offset);
    if(old&&old.sha256!==sha)throw Error('所选本地文件与已接收分块不同，不能拼接：'+description.path);
    const verified=old?(await props.api('transfers/uploads/'+current.id,{operation:'verify',file_index:index,offset,sha256:sha},{},controller.signal)).verified:false;
    if(!active||paused.value)return;
    if(!verified)await props.api('transfers/uploads/'+current.id+'/chunks/'+index+'/'+offset,block,{'X-Chunk-SHA256':sha},controller.signal);
    if(!active)return;progress.value+=block.size;
   }
  }
  notice.value='分块已逐块核验；缺失或损坏块已补传，请提交完整检入';
 }finally{
  controller=null;
  if(active){try{const response=await props.api('transfers/uploads/'+current.id);if(active)task.value=response}catch{/* Preserve the original transfer error. */}}
 }
})}
async function pause(){paused.value=true;notice.value='将在当前分块结束后暂停，已接收分块保留'}
async function commit(){await run(async()=>{const response=await props.api('transfers/uploads/'+task.value.id,{operation:'commit'});if(!active)return;task.value=response;await load();if(job.value)job.value=await props.api('transfers/migrations/'+job.value.id)},'完整校验并检入成功；新迭代已建立，原历史未覆盖')}
async function cancel(){await run(async()=>{task.value=await props.api('transfers/uploads/'+task.value.id,{operation:'cancel'});await load()},'已取消暂存任务；正式原件和历史不会删除')}
async function rebind(){await run(async()=>{if(attributeRemovals.value.length&&!attributeClearConfirmed.value)throw Error('请核对并确认将清除的技术属性');const doc=await props.api('documents/'+task.value.document_id);const response=await props.api('transfers/uploads/'+task.value.id,{operation:'rebind',version:doc.version,attributes:attributes.value});if(active)bindTask(response)},'已使用当前检出凭据重新绑定；期间存在新检入时会拒绝')}
function editManifest(rows:any[]){if(busy.value)return;manifestText.value=JSON.stringify(rows,null,2);preview.value=null;previewText.value=''}
async function readManifest(event:Event){await run(async()=>{const file=(event.target as HTMLInputElement).files?.[0];if(!file)return;if(file.size>2*1024**2)throw Error('清单限 2 MB');const text=await file.text();readMigrationDraft(text);if(!active)return;manifestText.value=text;preview.value=null;previewText.value='';batchKey.value='迁移-'+crypto.randomUUID()})}
function report(value:any,name:string){const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{type:'application/json'}));const anchor=document.createElement('a');anchor.href=url;anchor.download=name;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
async function inspectManifest(){await run(async()=>{
 const original=manifestText.value,rows=readMigrationDraft(original),byName=new Map<string,any[]>();preview.value=null;previewText.value='';paused.value=false;
 for(const row of rows)for(const f of row.files){const name=f.path.split('/').pop().toLowerCase();byName.set(name,[...(byName.get(name)||[]),f])}
 // Only same-name candidates need byte comparisons during preflight. Large files stay chunked.
 let changed=false;
 const candidates=Array.from(byName.values()).filter(a=>a.length>1).flat();
 preflightHash.value={bytes:0,total:candidates.reduce((n,f)=>n+(folderFiles.value.has(f.path)?f.size:0),0)};
 try{for(const desc of candidates){
  const file=folderFiles.value.get(desc.path);if(!file)continue;
  if(file.size!==desc.size)throw Error('已选原件与清单大小不一致：'+desc.path);
  const cached=fileHashes.get(file);
  if(cached){desc.chunk_sha256=cached;preflightHash.value.bytes+=file.size}
  else{desc.chunk_sha256=await fileFingerprint(file,bytes=>{if(preflightHash.value)preflightHash.value.bytes+=bytes},()=>active&&!paused.value&&original===manifestText.value);fileHashes.set(file,desc.chunk_sha256)}
  changed=true;
 }}finally{preflightHash.value=null}
 if(!active||original!==manifestText.value)return;
 const text=changed?JSON.stringify(rows,null,2):original;manifestText.value=text;
 const result=await props.api('transfers/migrations',{operation:'preview',rows});
 if(!active||text!==manifestText.value)return;preview.value=result;previewText.value=text
})}
function allocateNew(position:number){
 const rows=readMigrationDraft(manifestText.value),row=rows[position-1];
 if(!row||!row.code)return;
 row.renumber_from=row.code;if(!row.legacy_code)row.legacy_code=row.code;
 row.code='';editManifest(rows)
}
function confirmSeparate(conflict:any){
 if(!preview.value||manifestText.value!==previewText.value||conflict.needs_hash||conflict.accepted)return;
 const rows=readMigrationDraft(manifestText.value);
 for(const entry of conflict.entries){const row=rows[entry.row-1];row.accepted_name_conflicts=[...new Set([...(row.accepted_name_conflicts||[]),conflict.token])]}
 editManifest(rows)
}
async function planMigration(){await run(async()=>{if(!preview.value?.valid||previewText.value!==manifestText.value)throw Error('请先预演当前清单并修正全部错误');if(!batchKey.value)batchKey.value='迁移-'+crypto.randomUUID();const response=await props.api('transfers/migrations',{key:batchKey.value,rows:readMigrationDraft(manifestText.value)});if(!active)return;job.value=response;batchReviewed.value=false;batchProgress.value=null;await load()},'批次清单已固定，可核对原目录后逐份上传并检入')}
async function openJob(row:any){if(!row)return;await run(async()=>{job.value=null;batchReviewed.value=false;batchProgress.value=null;const response=await props.api('transfers/migrations/'+row.id);if(!active)return;job.value=response;tab.value='migrations'})}
async function createRow(row:any){await run(async()=>{job.value=await props.api('transfers/migrations/'+job.value.id,{row_id:row.id,operation:'create'})},'已创建待核验草稿；同一迁移行重复操作不会重复建档')}
async function createAll(){await run(async()=>{const identity=job.value.id;const errors:string[]=[];for(const row of job.value.rows){if(!active||row.status!=='PLANNED')continue;try{await props.api('transfers/migrations/'+identity,{row_id:row.id,operation:'create'})}catch(e:any){errors.push('第 '+row.position+' 行：'+e.message)}}if(!active)return;job.value=await props.api('transfers/migrations/'+identity);if(errors.length)throw Error(errors.join('；'))},'批次主档处理完成；失败行可单独修正或重试')}
function pickFolder(event:Event){const files=Array.from((event.target as HTMLInputElement).files||[]);folderFiles.value=new Map(files.map(file=>[(file as any).webkitRelativePath||file.name,file]));notice.value='已在本机选择 '+files.length+' 个文件，尚未传输'}
async function generateManifest(){await run(async()=>{const rows=draftMigration(Array.from(folderFiles.value.values()),manifestOptions.value,extensions.value,previewLimit.value);manifestText.value=JSON.stringify(rows,null,2);preview.value=null;if(!batchKey.value)batchKey.value='迁移-'+crypto.randomUUID()},'已按所选方式生成清单草稿；请核对图号、资料边界、附件用途及属性')}
async function startBatch(){await run(async()=>{
 if(!job.value||!batchReviewed.value)throw Error('请先核对并确认本批次资料');
 const identity=job.value.id,actor=props.user.id;const current=()=>active&&props.user.id===actor&&job.value?.id===identity;
 const selected=new Map(folderFiles.value);paused.value=false;batchProgress.value=null;batchRunning.value=true;controller=new AbortController();
 try{
  await uploadMigrationBatch({api:props.api,job:job.value,files:selected,signal:controller.signal,alive:current,paused:()=>paused.value,
   progress:value=>{if(current())batchProgress.value=value},updated:value=>{if(current())job.value=value}});
  if(current())notice.value='本批次待处理资料已逐份检入，仍须核验来源并按正常流程送审';
 }catch(e:any){
  if(!current())return;
  if(paused.value||e instanceof MigrationPaused)notice.value='批量上传已暂停；已完成资料和分块保留，可继续';
  else error.value=(batchProgress.value?'第 '+batchProgress.value.row+' 行：':'')+e.message+'；队列已停止，处理后可继续';
  // Reconcile a lost create/commit acknowledgement. Failure to read clears all stale batch data.
  try{const response=await props.api('transfers/migrations/'+identity);if(current())job.value=response}
  catch{if(current()){job.value=null;batchReviewed.value=false;folderFiles.value.clear();error.value='无法核对批次最新状态，请刷新；若权限变化，请联系管理员'}}
 }finally{controller=null;batchRunning.value=false}
})}
async function uploadRow(row:any){await run(async()=>{const doc=await props.api('transfers/documents/'+row.document_id);const selected=row.source.files.map((description:any)=>{const file=folderFiles.value.get(description.path);if(!file||file.size!==description.size)throw Error('目录中未找到清单对应文件：'+description.path);return {...description,file}});if(!active)return;selectionGeneration++;sourcePending.value=false;selectedDoc.value=doc;originalAttributes.value={...doc.attributes};task.value=null;migrationRow.value=row;packet.value=selected;attributes.value=row.source.attributes||{};reason.value='迁移批次 '+job.value.key+' 第 '+row.position+' 行原件检入';tab.value='uploads'},'已定位清单原件；确认配套核验说明后建立续传任务')}
async function retract(row:any){await run(async()=>{if(!reason.value.trim())throw Error('请填写撤销依据');job.value=await props.api('transfers/migrations/'+job.value.id,{row_id:row.id,operation:'retract',reason:reason.value})},'已撤销未进入业务引用的导入草稿；记录、文件和编号保留供追溯')}
onMounted(()=>run(async()=>{await load();if(!active)return;if(props.initialDocumentId)await selectDoc({id:props.initialDocumentId});else await search()}));
</script>
<template><section class="panel extension-panel"><div class="panel-heading"><h2>续传检入与原件迁移</h2><button :disabled="busy" @click="run(load)">刷新进度</button></div><div class="tabs"><button :class="{active:tab==='uploads'}" :disabled="busy" @click="tab='uploads'">续传检入</button><button :class="{active:tab==='migrations'}" :disabled="busy" @click="tab='migrations'">带原件的批量迁移</button></div><p v-if="error" class="error">{{error}}</p><p v-if="notice" class="notice">{{notice}}</p>
<template v-if="tab==='uploads'"><p>CAD、Office 和图片等单个原件最多 2 GB，总包最多 4 GB、20 个文件；PDF 与配套 STEP 的解析上限为 {{previewLimit / 1024**2}} MiB。按 8 MB 分块校验，提交前不会形成正式迭代。</p><div v-if="!task" class="filters"><input v-model="query" :disabled="busy" placeholder="搜索有编辑权限的活动草稿" @keyup.enter="run(search)"><button :disabled="busy" @click="run(search)">查找</button><select :disabled="busy" @change="selectDoc(documents.find(row=>row.id===($event.target as HTMLSelectElement).value))"><option value="">选择草稿</option><option v-for="row in documents" :value="row.id">{{row.code}} · {{row.title}}</option></select></div><p v-if="sourcePending" role="status">正在读取当前草稿与技术属性…</p><div v-if="selectedDoc||task" class="extension-form"><h3>{{task?.document_code||selectedDoc?.code}} {{task?'· '+task.status:''}}</h3><label class="dropzone">{{task?'重新选择原文件续传':'选择本次完整附件集'}}<input type="file" multiple :disabled="busy||task?.status==='COMMITTED'" @change="pick"></label><label v-if="task?.status==='OPEN'">或重新选择完整原目录（保留相对路径）<input type="file" multiple webkitdirectory :disabled="busy" @change="pick"></label><div v-if="!task" class="upload-entry" v-for="row in packet"><strong>{{row.file.name}} · {{size(row.file.size)}}</strong><label>原相对路径<input v-model="row.path" :disabled="busy"></label><label>角色<select v-model="row.role" :disabled="busy"><option value="native">原件</option><option value="pdf">配套 PDF</option><option value="step">配套 STEP</option><option value="reference">参考附件</option></select></label><label v-if="['pdf','step'].includes(row.role)">原件 / 配置核验说明<input v-model="row.pairing_note" :disabled="busy" required></label></div><AttributeFields :template="template" :values="attributes" :disabled="busy||task?.status==='COMMITTED'"/><div v-if="attributeRemovals.length" class="attribute-removals"><p>以下已有属性将在本次检入中清除，请核对：</p><p v-for="field in attributeRemovals" :key="field.key">{{field.label}}：{{field.value}}</p><label><input type="checkbox" v-model="attributeClearConfirmed" :disabled="busy">我确认清除以上属性，历史迭代保持原值。</label></div><label v-if="!task">检入原因<textarea v-model="reason" :disabled="busy" maxlength="500"></textarea></label><p v-if="!task&&busy">正在核验原文件：{{size(progress)}} / {{size(total)}}<button @click="pause">暂停核验</button></p><button v-if="!task" class="primary" :disabled="busy||sourcePending||!packet.length||!reason.trim()||(attributeRemovals.length>0&&!attributeClearConfirmed)" @click="begin">建立可续传任务并绑定检出</button><template v-else><p v-if="task.template_changed" class="notice">属性模板已改版，请核对新字段，再使用“刷新属性并重新绑定检出”。旧检入和已送审快照保持原定义。</p><p>{{size(Math.max(progress,received))}} / {{size(total)}} · 分块已接收 {{task.chunks.filter((row:any)=>row.present).length}} 块</p><progress :value="Math.max(progress,received)" :max="total||1"></progress><div class="action-row" v-if="task.status==='OPEN'"><button :disabled="busy||!packet.length||task.expired" @click="sendChunks">核对并继续传输</button><button v-if="busy" @click="pause">暂停传输</button><button :disabled="busy||task.expired" @click="rebind">刷新属性并重新绑定检出</button><button class="primary" :disabled="busy||received!==total||task.expired||task.template_changed" @click="commit">校验并提交完整检入</button><button :disabled="busy" @click="cancel">取消任务</button></div><p v-if="task.receipt_iteration_id">检入回执：{{task.receipt_iteration_id}}</p><p v-for="file in task.verified_files||[]"><small>{{file.path}} · {{file.blob__sha256}}</small></p><button :disabled="busy" @click="task=null;packet=[];selectedDoc=null">关闭详情</button></template></div><h3>我的上传任务</h3><p v-if="!tasks.length" class="muted">暂无上传任务。选择已检出的草稿后可创建续传任务。</p><div v-else class="scroll-table" tabindex="0" aria-label="本人的续传任务"><table><thead><tr><th>图号</th><th>状态 / 到期</th><th>附件</th><th></th></tr></thead><tbody><tr v-for="row in tasks"><td>{{row.code}}</td><td>{{row.status}}<small>{{row.expires}}</small></td><td>{{row.files}}</td><td><button :disabled="busy" @click="openTask(row)">打开 / 续传</button></td></tr></tbody></table></div></template>
<template v-else>
 <p>选择原目录，核对资料清单，再逐份上传并检入待核验草稿。原文件名、旧号与相对路径保留。</p>
 <div class="migration-steps"><span>1 选择与分组</span><span>2 核对清单</span><span>3 逐份上传与检入</span></div>
 <div class="extension-form" v-if="!job">
  <div class="migration-fields">
   <label>选择原目录<input type="file" multiple webkitdirectory :disabled="busy" @change="pickFolder"></label>
   <label>目标资料区<select v-model.number="manifestOptions.scope_id" :disabled="busy"><option :value="0">请选择</option><option v-for="scope in props.boot.scopes" :value="scope.id">{{scope.name}}</option></select></label>
   <label>编号命名空间<input v-model="manifestOptions.namespace" :disabled="busy" maxlength="40"></label>
   <label>分类<input v-model="manifestOptions.category" :disabled="busy" maxlength="80"></label>
   <label>资料分组<select v-model="manifestOptions.group_by" :disabled="busy"><option value="directory">每个目录一份资料</option><option value="filename">同目录、同文件主名一份资料</option></select></label>
  </div>
  <p class="muted">同文件主名可将“零件.dwg”和“零件.pdf”放入同一份草稿清单，仍需确认是否配套；不会推测图号、版本或装配引用。</p>
  <div class="action-row"><button :disabled="busy||!folderFiles.size||!!manifestText.trim()" @click="generateManifest">生成待核对清单</button><button v-if="manifestText" :disabled="busy" @click="manifestText='';preview=null;previewText='';batchKey=''">清空清单重新整理</button></div>
  <MigrationWorkbook :api="api" :user-id="user.id" :scope-id="manifestOptions.scope_id" :rows="manifestRows" :disabled="busy" @apply="editManifest"/>
  <MigrationManifestEditor :rows="manifestRows" :boot="boot" :disabled="busy" :preview="preview" @change="editManifest"/>
  <p v-if="manifestError" class="error">{{manifestError}}</p>
  <details class="manifest-advanced"><summary>导入、导出或编辑 JSON 清单</summary>
   <label>读取已有清单<input type="file" accept=".json,application/json" :disabled="busy" @change="readManifest"></label>
   <label>清单内容<textarea v-model="manifestText" :disabled="busy" rows="8" @input="preview=null;previewText=''"></textarea></label>
   <label>批次标识<input v-model="batchKey" :disabled="busy" maxlength="100" placeholder="自动生成；重试时保持不变"></label>
   <button :disabled="busy||!manifestRows.length" @click="report(manifestRows,'migration-manifest.json')">下载当前清单</button>
  </details>
  <div class="action-row"><button :disabled="busy||!manifestRows.length||!!manifestError" @click="inspectManifest">检查全部资料</button><button class="primary" :disabled="busy||!preview?.valid||previewText!==manifestText" @click="planMigration">确认清单并建立批次</button><button v-if="preview" :disabled="busy" @click="report(preview,'migration-preview.json')">下载检查报告</button></div>
  <p v-if="preview?.valid" class="notice">全部 {{preview.total}} 份资料通过清单检查，请确认后建立批次。</p>
  <p v-if="preflightHash?.total">正在核对同名原件 {{size(preflightHash.bytes)}} / {{size(preflightHash.total)}} <button :disabled="paused" @click="pause">暂停核验</button></p>
  <p v-for="same in preview?.same_content">相同内容出现 {{same.occurrences.length}} 次：{{same.sha256}}；保留独立资料身份。</p>
  <p v-for="name in preview?.same_name_different_content">同名不同内容：{{name}}，不会覆盖或合并。</p>
  <div v-for="issue in preview?.name_conflicts" :key="issue.token"><strong>{{issue.name}}</strong><p v-for="entry in issue.entries" :key="entry.row+':'+entry.path">清单第 {{entry.row}} 行 · {{entry.path}} · {{entry.size}} 字节</p><p v-if="issue.needs_hash">请重新选择原目录并再次检查，以对照全部同名原件的字节。</p><p v-else-if="issue.accepted">已确认按原路径分别保留。</p><button v-else :disabled="busy" @click="confirmSeparate(issue)">确认这些不同内容应按原路径分别保留</button></div>
  <div v-for="row in (preview?.items||[]).filter((entry:any)=>entry.code_conflict)" :key="row.position"><button :disabled="busy" @click="allocateNew(row.position)">为第 {{row.position}} 行另分配新号，保留旧编号</button></div>
  <p v-for="row in (preview?.items||[]).filter((entry:any)=>!entry.valid)" class="error">第 {{row.position}} 行：{{row.error}}</p>
 </div>
 <div class="migration-fields"><label>继续已有批次<select :disabled="busy" :value="job?.id||''" @change="openJob(jobs.find(row=>row.id===($event.target as HTMLSelectElement).value))"><option value="">请选择</option><option v-for="row in jobs" :value="row.id">{{row.key}} · {{row.rows}} 份</option></select></label><label v-if="job">选择本批次原目录<input type="file" multiple webkitdirectory :disabled="busy" @change="pickFolder"></label></div>
 <section v-if="job" class="batch-panel"><div class="panel-heading"><h3>{{job.key}} · {{job.rows.length}} 份资料</h3><button :disabled="busy" @click="job=null;batchReviewed=false;batchProgress=null">返回清单整理</button></div>
  <div class="batch-summary"><span>已检入 <strong>{{batchCounts.done}}</strong></span><span>待处理 <strong>{{batchCounts.pending}}</strong></span><span>已撤销 <strong>{{batchCounts.skipped}}</strong></span></div>
  <p>逐份提交，遇错即暂停；已完成资料保持不变。刷新或中断后重新选择原目录，即可核对并继续。页面关闭后不会在后台继续上传。</p>
  <label class="batch-confirm"><input type="checkbox" v-model="batchReviewed" :disabled="busy">我已核对本批次的图号、属性、附件及配套说明，同意逐份上传并检入待核验草稿。</label>
  <div class="action-row"><button class="primary" :disabled="busy||!batchReviewed||!folderFiles.size||!batchCounts.pending" @click="startBatch">{{batchCounts.done?'继续上传并检入未完成资料':'开始逐份上传并检入'}}</button><button v-if="batchRunning" :disabled="paused" @click="pause">{{paused?'正在暂停':'暂停批量上传'}}</button><button :disabled="busy" @click="report(job,'migration-progress.json')">下载批次进度</button></div>
  <div v-if="batchProgress" class="batch-progress"><strong>第 {{batchProgress.row}} 行 · {{batchProgress.stage}}</strong><progress :value="batchProgress.bytes" :max="batchProgress.total||1"></progress><span>{{size(batchProgress.bytes)}} / {{size(batchProgress.total)}}</span></div>
  <div class="migration-table"><table><thead><tr><th>行 / 资料</th><th>原件</th><th>状态</th><th>单独处理</th></tr></thead><tbody><tr v-for="row in job.rows" :key="row.id">
   <td>{{row.position}} · {{row.source.code||'按规则分配'}}<small>{{row.source.title}} · {{row.source.source_path}}</small><details><summary>核对本行固定资料</summary><p>{{row.source.namespace}} · {{row.source.category}} · 旧号 {{row.source.legacy_code||'未填写'}}</p><p v-if="row.source.workbook_origin">Excel 来源 {{row.source.workbook_origin.workbook}} · {{row.source.workbook_origin.sheet}} · 原表第 {{row.source.workbook_origin.row}} 行<br>工作簿 SHA-256 {{row.source.workbook_origin.sha256}}</p><p v-if="row.source.renumber_from">因编号冲突重新分配，原拟用图号 {{row.source.renumber_from}}</p><p v-if="row.source.accepted_name_conflicts?.length">已核对 {{row.source.accepted_name_conflicts.length}} 组同名异内容文件，保留原路径。</p><p v-for="(attribute,key) in row.source.attributes">{{key}}：{{attribute}}</p><p v-for="file in row.source.files">{{file.path}} · {{file.role==='pdf'?'配套 PDF':file.role==='step'?'配套 STEP':file.role==='reference'?'参考附件':'原件'}}<br>{{file.pairing_note}}</p></details></td>
   <td>{{row.source.files.length}} 个</td><td>{{({PLANNED:'待建档',CREATED:'待上传',UPLOADED:'已检入，待核验',RETRACTED:'已撤销'} as any)[row.status]||row.status}}<small class="error">{{row.error}}</small></td>
   <td><button v-if="row.status==='PLANNED'" :disabled="busy" @click="createRow(row)">建立草稿</button><button v-if="row.status==='CREATED'&&(row.pending_upload_id||row.open_upload_id)" :disabled="busy" @click="openTask({id:row.pending_upload_id||row.open_upload_id})">打开上传任务</button><button v-else-if="row.status==='CREATED'" :disabled="busy||!folderFiles.size" @click="uploadRow(row)">单独上传</button></td>
  </tr></tbody></table></div>
  <details class="manifest-advanced"><summary>单独建档与撤销未使用资料</summary><button :disabled="busy" @click="createAll">只建立尚未处理的主档</button><label>撤销依据<textarea v-model="reason" :disabled="busy" maxlength="500"></textarea></label><div v-for="row in job.rows.filter((entry:any)=>entry.status!=='RETRACTED')" class="action-row"><span>第 {{row.position}} 行 · {{row.source.title}}</span><button :disabled="busy||!reason.trim()" @click="retract(row)">撤销未使用的导入</button></div></details>
 </section>
</template></section></template>
<style scoped>
.migration-steps{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}.migration-steps span{padding:8px 14px;background:#edf4ff;border-radius:6px;color:#244974}.migration-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px;margin:16px 0}.migration-fields label,.manifest-advanced label{display:flex;flex-direction:column;gap:6px}.migration-fields input,.migration-fields select,.manifest-advanced textarea{width:100%;min-width:0;box-sizing:border-box}.manifest-advanced{padding:14px;border:1px solid #dce4ed;border-radius:8px;margin:16px 0}.manifest-advanced summary{cursor:pointer}.manifest-advanced label{margin:14px 0}.batch-panel{padding:18px;border:1px solid #dce4ed;border-radius:10px;margin-top:18px}.batch-panel .panel-heading{padding:0;flex-wrap:wrap;gap:12px}.batch-summary{display:flex;flex-wrap:wrap;gap:24px;margin:18px 0}.batch-summary strong{margin-left:6px;font-size:20px}.batch-confirm{display:flex;gap:10px;align-items:flex-start;margin:18px 0}.batch-confirm input{width:auto;flex:none;margin-top:4px}.batch-progress{display:flex;flex-wrap:wrap;align-items:center;gap:12px;padding:14px;background:#f2f7fc;margin:16px 0}.batch-progress progress{flex:1;min-width:150px}.migration-table{max-width:100%;overflow:auto;margin-top:18px}.migration-table table{width:100%;min-width:650px}.migration-table td{vertical-align:top;max-width:460px}.migration-table small{display:block;white-space:normal;overflow-wrap:anywhere}.migration-table details{margin-top:8px;white-space:normal;overflow-wrap:anywhere}.migration-table button{margin:0 8px 6px 0}.action-row{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:12px 0}
</style>
