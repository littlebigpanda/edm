// Real Vue setup/SSR and bounded File/crypto operations; no browser/network or company data.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
const require=createRequire(import.meta.url),vue=require('vue'),modules={};
const transpile=source=>ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function moduleFor(name){
 if(!name.startsWith('./'))return require(name);
 if(modules[name])return modules[name];
 const module={exports:{}};vm.runInNewContext(transpile(readFileSync(new URL('../web/src/'+name.slice(2)+'.ts',import.meta.url),'utf8')),{module,exports:module.exports,require:moduleFor,crypto});
 return modules[name]=module.exports;
}
function component(name,ssr=false,cleanup=[]){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name,import.meta.url),'utf8'),{filename:name}).descriptor;
 const module={exports:{}};
 vm.runInNewContext(transpile(compileScript(descriptor,{id:'migration-workbench',inlineTemplate:ssr,templateOptions:{ssr}}).content),{module,exports:module.exports,
  require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?component(name.slice(2),ssr):moduleFor(name),
  File,Blob,FormData,crypto,AbortController,URL,console,setTimeout,localStorage:mapStore});
 return module.exports.default;
}
function setup(api=async()=>({items:[]}),name='TransfersView.vue',extra={}){
 const cleanup=[],events=[],props={api,user:{id:1},boot:{attribute_templates:[],scopes:[]},...extra};
 const app=component(name,false,cleanup).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const clone=value=>JSON.parse(JSON.stringify(value)),hash=value=>createHash('sha256').update(typeof value==='string'?value:new Uint8Array(value)).digest('hex');
const mapStore={values:new Map(),getItem(key){return this.values.get(key)??null},setItem(key,val){this.values.set(key,val)}};
function file(path,bytes='original'){const result=new File([bytes],path.split('/').pop());Object.defineProperty(result,'webkitRelativePath',{value:path});return result}
function server(count=2){
 const calls=[],job={id:'batch',sha256:'fixed',rows:Array.from({length:count},(_,index)=>({id:index+1,position:index+1,status:'PLANNED',source:{title:'图纸'+index,files:[{path:'目录/'+index+'.dwg',size:8,role:'native',pairing_note:'',sha256:''}],attributes:{}}}))};
 const tasks=new Map(),files=new Map(job.rows.map(row=>[row.source.files[0].path,file(row.source.files[0].path)]));
 const api=async(path,data)=>{
  calls.push({path,data});
  if(path==='transfers/migrations/batch'){
   if(data?.operation==='create'){job.rows.find(row=>row.id===data.row_id).status='CREATED'}
   if(data?.operation==='prepare_upload'){
    if(!tasks.has(data.row_id))tasks.set(data.row_id,{id:String(data.row_id),status:'OPEN',files:clone(data.files),chunk_bytes:8*1024**2,chunks:[]});
    return clone(tasks.get(data.row_id));
   }return clone(job);
  }
  const id=Number(path.split('/')[2]),task=tasks.get(id);
  if(path.includes('/chunks/')){task.chunks=[{file_index:0,offset:0,sha256:hash(await data.arrayBuffer()),present:true}];return {ok:true}}
  if(data?.operation==='verify')return {verified:true};
  if(data?.operation==='commit'){task.status='COMMITTED';task.receipt_iteration_id='iteration-'+id;job.rows[id-1].status='UPLOADED';return clone(task)}
  throw Error('Unexpected API '+path);
 };
 return {job,tasks,files,calls,api};
}
const queue=moduleFor('./migration_queue').uploadMigrationBatch;
function options(s,extra={}){return {api:s.api,job:clone(s.job),files:s.files,alive:()=>true,paused:()=>false,signal:new AbortController().signal,progress(){},updated(){},...extra}}

test('filename grouping keeps each original directory and does not invent drawing codes or pairings',()=>{
 const rows=moduleFor('./migration_manifest').draftMigration([file('旧库/a.dwg'),file('旧库/a.pdf'),file('旧库/b.dwg'),file('旧库/子目录/a.dwg')],{scope_id:1,namespace:'OLD',category:'机械零件',group_by:'filename'},['.dwg','.pdf']);
 assert.equal(rows.length,3);assert.equal(rows.find(row=>row.title==='a'&&row.source_path==='旧库').files.length,2);
 assert.ok(rows.every(row=>row.code===''&&row.files.every(f=>f.role==='native'&&f.pairing_note==='')));
});
test('manifest parser rejects excessive rows and malformed attachment or attribute structures',()=>{
 const parse=moduleFor('./migration_manifest').readMigrationDraft;
 for(const value of [{},[],Array(501).fill({files:[{path:'a'}]}),[{files:[]}],[{files:[{}]}],[{files:[{path:'a'}],attributes:[]}]] )assert.throws(()=>parse(JSON.stringify(value)));
});
test('table editing copies rows, preserves attachment paths and leaves the input untouched',()=>{
 const rows=[{title:'old',files:[{path:'原目录/a.dwg',role:'native'}],attributes:{}}];
 const {app,events}=setup(undefined,'MigrationManifestEditor.vue',{rows});app.change(0,'title','new');
 assert.equal(rows[0].title,'old');assert.equal(events[0][1][0].title,'new');assert.equal(events[0][1][0].files[0].path,'原目录/a.dwg');
 app.fileChange(0,'pairing_note','核对记录');assert.equal(rows[0].files[0].pairing_note,undefined);assert.equal(events[1][1][0].files[0].pairing_note,'核对记录');
});
test('editing manifest invalidates preview and old response never approves a new draft',async()=>{
 let finish;const {app}=setup(()=>new Promise(resolve=>{finish=resolve}));
 const rows=[{files:[{path:'a'}]}];app.editManifest(rows);const pending=app.inspectManifest();
 app.manifestText.value=JSON.stringify([{files:[{path:'b'}]}]);finish({valid:true});await pending;
 assert.equal(app.preview.value,null);assert.equal(app.previewText.value,'');await app.planMigration();assert.match(app.error.value,/当前清单/);
});
test('queue creates uploads and commits sequentially and skips completed/retracted rows',async()=>{
 const s=server(4);s.job.rows[0].status='UPLOADED';s.job.rows[1].status='RETRACTED';s.files.delete('目录/0.dwg');s.files.delete('目录/1.dwg');
 const result=await queue(options(s));assert.equal(result.rows.filter(row=>row.status==='UPLOADED').length,3);
 assert.deepEqual(s.calls.filter(call=>call.data?.operation==='create').map(call=>call.data.row_id),[3,4]);
 const firstCommit=s.calls.findIndex(call=>call.data?.operation==='commit');const secondCreate=s.calls.findIndex(call=>call.data?.row_id===4);assert.ok(firstCommit<secondCreate);
});
test('missing directory member fails before any row mutation',async()=>{
 const s=server();s.files.delete('目录/1.dwg');await assert.rejects(queue(options(s)),/第 2 行缺少/);assert.equal(s.calls.length,1);assert.ok(s.job.rows.every(row=>row.status==='PLANNED'));
});
test('lost task acknowledgement resumes the same task and does not duplicate drafts',async()=>{
 const s=server(1);let fail=true;const api=async(path,data)=>{const response=await s.api(path,data);if(fail&&data?.operation==='prepare_upload'){fail=false;throw Error('lost response')}return response};
 await assert.rejects(queue(options(s,{api})),/lost response/);await queue(options(s,{api}));assert.equal(s.tasks.size,1);assert.equal(s.calls.filter(call=>call.data?.operation==='create').length,1);assert.equal(s.job.rows[0].status,'UPLOADED');
});
test('lost commit acknowledgement is reconciled on retry without a second commit',async()=>{
 const s=server(1);let fail=true;const api=async(path,data)=>{const response=await s.api(path,data);if(fail&&data?.operation==='commit'){fail=false;throw Error('lost receipt')}return response};
 await assert.rejects(queue(options(s,{api})),/lost receipt/);await queue(options(s,{api}));assert.equal(s.calls.filter(call=>call.data?.operation==='commit').length,1);
});
test('chunk failure stops later rows and retry verifies stored bytes before skipping them',async()=>{
 const s=server();let fail=true;const api=async(path,data)=>{const result=await s.api(path,data);if(fail&&path.includes('/chunks/')){fail=false;throw Error('connection lost')}return result};
 await assert.rejects(queue(options(s,{api})),/connection lost/);assert.equal(s.job.rows[1].status,'PLANNED');
 await queue(options(s,{api}));assert.ok(s.calls.some(call=>call.data?.operation==='verify'));assert.equal(s.calls.filter(call=>call.path==='transfers/uploads/1/chunks/0/0').length,1);
});
test('pause during hash verification prevents any following bytes or commit',async()=>{
 const s=server(1);let stopped=false;
 const api=async(path,data)=>{if(data?.operation==='prepare_upload'){const task=await s.api(path,data);task.chunks=[{file_index:0,offset:0,sha256:hash('original')}];return task}if(data?.operation==='verify'){stopped=true;return {verified:false}}return s.api(path,data)};
 await assert.rejects(queue(options(s,{api,paused:()=>stopped})),/暂停/);assert.ok(!s.calls.some(call=>call.path.includes('/chunks/')||call.data?.operation==='commit'));
});
test('account change while creating a task prevents later requests',async()=>{
 const s=server(1);let alive=true;const api=async(path,data)=>{const result=await s.api(path,data);if(data?.operation==='prepare_upload')alive=false;return result};
 await assert.rejects(queue(options(s,{api,alive:()=>alive})),/暂停/);assert.ok(!s.calls.some(call=>call.path.includes('/chunks/')||call.data?.operation==='commit'));
});
test('a mismatched task cannot be used to upload or commit a different file',async()=>{
 const s=server(1);const api=async(path,data)=>{const result=await s.api(path,data);if(data?.operation==='prepare_upload')result.files[0].path='other.dwg';return result};
 await assert.rejects(queue(options(s,{api})),/不一致/);assert.ok(!s.calls.some(call=>call.path.includes('/chunks/')||call.data?.operation==='commit'));
});
test('local contents changed after fingerprinting fail before upload',async()=>{
 const s=server(1);let reads=0;s.files.set('目录/0.dwg',{size:8,slice(){return new Blob([++reads===1?'original':'changed!'])}});
 await assert.rejects(queue(options(s)),/核验后发生变化/);assert.ok(!s.calls.some(call=>call.path.includes('/chunks/')));
});
test('same-size corrupt server chunk is repaired instead of silently skipped',async()=>{
 const s=server(1);const api=async(path,data)=>{if(data?.operation==='prepare_upload'){const task=await s.api(path,data);task.chunks=[{file_index:0,offset:0,sha256:hash('original')}];return task}if(data?.operation==='verify')return {verified:false};return s.api(path,data)};
 await queue(options(s,{api}));assert.equal(s.calls.filter(call=>call.path.includes('/chunks/')).length,1);assert.equal(s.job.rows[0].status,'UPLOADED');
});
test('double start is serialized and unmount discards sensitive batch data',async()=>{
 let finish,requests=0;const {app,unmount}=setup(()=>{requests++;return new Promise(resolve=>{finish=resolve})});
 app.job.value={id:'batch',rows:[]};app.batchReviewed.value=true;app.folderFiles.value.set('a',file('a'));
 const pending=app.startBatch();await app.startBatch();assert.equal(requests,1);unmount();finish({id:'batch',rows:[]});await pending;
 assert.equal(app.job.value,null);assert.equal(app.folderFiles.value.size,0);assert.equal(app.manifestText.value,'');assert.equal(requests,1);
});
test('failed permission recheck clears batch, directory and stale confirmation',async()=>{
 const {app}=setup(async()=>{throw Error('revoked')});app.job.value={id:'batch',rows:[]};app.batchReviewed.value=true;app.folderFiles.value.set('a',file('a'));await app.startBatch();
 assert.equal(app.job.value,null);assert.equal(app.batchReviewed.value,false);assert.equal(app.folderFiles.value.size,0);assert.match(app.error.value,/无法核对/);
});
test('SSR renders editable migration controls with paging and escaped file text',async()=>{
 const rows=Array.from({length:27},(_,i)=>({code:'OLD-'+i,title:'第'+i+'份',files:[{path:'目录/<script>.dwg',size:8,role:'native'}],attributes:{},scope_id:1}));
 const html=await renderToString(createSSRApp(component('MigrationManifestEditor.vue',true),{rows,boot:{scopes:[{id:1,name:'研发库'}],attribute_templates:[]}}));
 assert.match(html,/核对 27 份资料/);assert.match(html,/OLD-24/);assert.doesNotMatch(html,/OLD-25/);assert.match(html,/&lt;script&gt;/);assert.match(html,/配套核验说明/);
});

test('workbook applies reviewed exact-path rows and keeps unmapped groups',async()=>{
 const response={rows:[{row:7,anchor:'目录/f.dwg',values:{title:'图号 0007'},origin:{sheet:'图纸',row:7},proof:'signed'}],errors:[]};
 const api=async(path,form)=>{assert.equal(path,'transfers/migration-workbook');assert.equal(JSON.parse(form.get('mapping')).title,'标题');return response};
 const rows=[{scope_id:1,title:'旧名',files:[{path:'目录/f.dwg'}]},{scope_id:1,title:'另一图',files:[{path:'目录/g.dwg'}]}];
 const {app,events}=setup(api,'MigrationWorkbook.vue',{scopeId:1,userId:1,rows});app.file.value=new File(['sheet'],'x.xlsx');app.sheet.value='图纸';app.mapping.value={anchor:'路径',title:'标题'};
 await app.read('rows');assert.equal(events.length,0);assert.equal(app.matched.value,1);app.apply();
 const result=events[0][1];assert.equal(result[0].workbook_origin.row,7);assert.equal(result[1].title,'另一图');assert.equal(rows[0].title,'旧名');
});
test('unmatched workbook source prevents partial apply and profile stores headers only',async()=>{
 const {app,events}=setup(async()=>({rows:[{row:18,anchor:'wrong/f.dwg',values:{title:'new'}}],errors:[]}),'MigrationWorkbook.vue',{scopeId:1,userId:12,rows:[{scope_id:1,title:'old',files:[{path:'folder/f.dwg'}]}]});
 app.file.value=new File(['x'],'source.xlsx');app.mapping.value={anchor:'路径',title:'标题'};app.headers.value=['标题','路径'];app.remember(false);
 assert.deepEqual(JSON.parse(mapStore.getItem('edm.migration-column-map.v1.12')),{anchor:'路径',title:'标题'});app.mapping.value={};app.remember(true);assert.equal(app.mapping.value.title,'标题');
 await app.read('rows');assert.match(app.rowErrors.value[0],/18/);app.apply();assert.equal(events.length,0);
 app.headers.value=['名称'];app.remember(true);assert.match(app.error.value,/缺少/);
});
test('cross-row filename decisions are explicit and allocating a new code preserves the old one',()=>{
 const {app}=setup();const rows=['A','B'].map(i=>({code:'CLASH',scope_id:1,title:i,files:[{path:i+'/f.dwg'}]}));
 app.manifestText.value=JSON.stringify(rows);app.previewText.value=app.manifestText.value;app.preview.value={};
 app.confirmSeparate({token:'fixed',entries:[{row:1},{row:2}]});assert.equal(app.preview.value,null);
 assert.deepEqual(JSON.parse(app.manifestText.value).map(r=>r.accepted_name_conflicts),[['fixed'],['fixed']]);
 app.allocateNew(2);const updated=JSON.parse(app.manifestText.value);assert.equal(updated[1].legacy_code,'CLASH');assert.equal(updated[1].code,'');assert.equal(updated[0].code,'CLASH');
});
test('oversize transfer selections fail before reading or hashing',()=>{
 const {app}=setup();app.pick({target:{files:[{name:'large.dwg',size:2*1024**3+1}]}});assert.match(app.error.value,/2 GiB/);assert.equal(app.packet.value.length,0);
 app.pick({target:{files:[{name:'large.pdf',size:100*1024**2+1}]}});assert.match(app.error.value,/100 MiB/);assert.equal(app.packet.value.length,0);
});
test('checking same-name originals computes actual block identities before submitting metadata',async()=>{
 const seen=[];
 const {app}=setup(async(path,data)=>{seen.push(clone(data));return {valid:false,items:[]}});
 const a=file('A/f.dwg','left'),b=file('B/f.dwg','next');
 app.folderFiles.value=new Map([['A/f.dwg',a],['B/f.dwg',b]]);
 app.manifestText.value=JSON.stringify(['A','B'].map(i=>({scope_id:1,title:i,files:[{path:i+'/f.dwg',size:4}]})));
 await app.inspectManifest();await app.inspectManifest();assert.equal(seen.length,2);
 const hashes=seen[0].rows.map(r=>r.files[0].chunk_sha256[0]);assert.deepEqual(hashes,[hash('left'),hash('next')]);
 assert.deepEqual(seen[0],seen[1]);assert.equal(app.preflightHash.value,null);
});
