// Vue setup + local File/Blob logic only. No browser, network or PDF/WebGL access.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const transpile=source=>ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const manifestModule={exports:{}};
vm.runInNewContext(transpile(readFileSync(new URL('../web/src/migration_manifest.ts',import.meta.url),'utf8')),{module:manifestModule,exports:manifestModule.exports});
const {draftMigration}=manifestModule.exports;
const fingerprintModule={exports:{}};
vm.runInNewContext(transpile(readFileSync(new URL('../web/src/file_fingerprint.ts',import.meta.url),'utf8')),{module:fingerprintModule,exports:fingerprintModule.exports,crypto});
const {fileFingerprint,fingerprintChunkBytes}=fingerprintModule.exports;
const queueModule={exports:{}};
vm.runInNewContext(transpile(readFileSync(new URL('../web/src/migration_queue.ts',import.meta.url),'utf8')),{module:queueModule,exports:queueModule.exports,crypto,require:name=>name==='./file_fingerprint'?fingerprintModule.exports:require(name)});
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
function file(path,bytes='original'){
 const result=new File([bytes],path.split('/').pop());Object.defineProperty(result,'webkitRelativePath',{value:path});return result;
}
function setup(filename,api,additional={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'transfer-recovery-test'});const module={exports:{}};const cleanup=[];
 vm.runInNewContext(transpile(script.content),{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:name==='./migration_manifest'?manifestModule.exports:name==='./file_fingerprint'?fingerprintModule.exports:name==='./migration_queue'?queueModule.exports:require(name),
  File,Blob,FormData,crypto,AbortController,URLSearchParams,console,...additional});
 return {app:module.exports.default.setup({api,user:{id:1},boot:{attribute_templates:[]}},{expose(){},emit(){}}),unmount(){cleanup.forEach(fn=>fn())}};
}
function task(){return {id:'upload-a',status:'OPEN',files:[{path:'原目录/a.dwg',size:8}],chunks:[{file_index:0,offset:0,size:8,sha256:hash('original'),present:true}],chunk_bytes:8,attributes:{},template:{fields:[]}}}
function seed(app,current=task(),bytes='original'){app.task.value=current;app.packet.value=[{path:'原目录/a.dwg',file:file('原目录/a.dwg',bytes)}]}

test('resume verifies same-sized blocks on the server and retransmits a corrupt block',async()=>{
 const calls=[];const {app}=setup('TransfersView.vue',async(path,data)=>{calls.push({path,data});if(data?.operation==='verify')return {verified:false};return data?{ok:true}:task()});seed(app);
 await app.sendChunks();assert.equal(app.error.value,'');assert.equal(calls[0].data.operation,'verify');
 assert.match(calls[1].path,/chunks\/0\/0$/);assert.equal(await calls[1].data.text(),'original');assert.equal(calls.length,3);assert.equal(app.progress.value,8);
});

test('resume skips bytes only after server hash verification succeeds',async()=>{
 const calls=[];const {app}=setup('TransfersView.vue',async(path,data)=>{calls.push({path,data});return data?{verified:true}:task()});seed(app);
 await app.sendChunks();assert.equal(calls.length,2);assert.ok(!calls.some(row=>row.path.includes('/chunks/')));assert.equal(app.error.value,'');
});

test('missing server bytes still reject a same-size but different local file',async()=>{
 const calls=[];const current=task();current.chunks[0].present=false;
 const {app}=setup('TransfersView.vue',async(path,data)=>{calls.push({path,data});return current});seed(app,current,'changed!');
 await app.sendChunks();assert.match(app.error.value,/不能拼接/);assert.equal(calls.length,1);assert.equal(calls[0].data,undefined);
});

test('lost chunk acknowledgement refreshes server progress without erasing the error',async()=>{
 const current=task();current.chunks=[];const {app}=setup('TransfersView.vue',async(path,data)=>{if(data)throw Error('合成响应丢失');return task()});seed(app,current);
 await app.sendChunks();assert.match(app.error.value,/响应丢失/);assert.equal(app.received.value,8);assert.equal(app.busy.value,false);
});

test('pause during server verification sends no following block',async()=>{
 let app;const calls=[];({app}=setup('TransfersView.vue',async(path,data)=>{calls.push(path);if(data){await app.pause();return {verified:false}}return task()}));seed(app);
 await app.sendChunks();assert.ok(!calls.some(path=>path.includes('/chunks/')));assert.match(app.notice.value,/暂停/);assert.equal(app.progress.value,0);
});

test('unmount during verification prevents bytes or follow-up status requests',async()=>{
 let complete,started;const ready=new Promise(resolve=>{started=resolve});const calls=[];
 const {app,unmount}=setup('TransfersView.vue',async(path,data)=>{calls.push(path);started();return new Promise(resolve=>{complete=resolve})});seed(app);
 const pending=app.sendChunks();await ready;unmount();complete({verified:false});await pending;assert.equal(calls.length,1);assert.equal(app.packet.value.length,0);
});

test('directory manifest groups exact original paths without guessing drawing numbers or releases',()=>{
 const rows=draftMigration([file('旧目录/装配/工艺.docx'),file('旧目录/装配/照片.png'),file('旧目录/零件/零件.dwg')],{scope_id:2,namespace:' LEGACY ',category:'机械零件'},['.docx','.png','.dwg']);
 assert.equal(rows.length,2);assert.ok(rows.every(row=>row.code===''&&row.source_revision===''&&row.namespace==='LEGACY'));
 const assembly=rows.find(row=>row.title==='装配');assert.equal(assembly.files.length,2);assert.ok(assembly.files.every(row=>row.path.startsWith('旧目录/装配/')&&row.role==='native'));
});

test('directory manifest reports unsupported files and oversized document groups without silently dropping files',()=>{
 const options={scope_id:2,namespace:'LEGACY',category:'机械零件'};
 assert.throws(()=>draftMigration([file('目录/program.exe')],options,['.dwg']),/暂不支持/);
 assert.throws(()=>draftMigration(Array.from({length:21},(_,i)=>file('目录/'+i+'.dwg')),options,['.dwg']),/20 个/);
 assert.throws(()=>draftMigration([file('目录/A.dwg'),file('目录/a.dwg')],options,['.dwg']),/大小写重复/);
});

test('account editing submits the state originally shown with the form',async()=>{
 const calls=[];const {app}=setup('AdministrationView.vue',async(path,data)=>{calls.push({path,data});return path.endsWith('configurations')?{items:[]}:{companies:[],users:[],roles:[]}});
 app.kind.value='user';app.edit({id:7,username:'employee',first_name:'旧姓名',profile__role:'engineer',is_active:true,expected_state:'original-state'});
 app.form.value.name='新姓名';await app.save();assert.equal(calls[0].data.expected_state,'original-state');assert.equal(calls[0].data.name,'新姓名');
});

test('permission membership operations carry the displayed account state',async()=>{
 const calls=[];const {app}=setup('App.vue',null,{fetch:async(path,options)=>{calls.push({path,data:options?.body?JSON.parse(options.body):undefined});return {ok:true,status:200,json:async()=>({users:[],items:[]})}}});
 app.admin.value.users=[{id:7,expected_state:'group-state'}];app.membershipForm.value={user_id:'7',group_id:3,remove:false};
 await app.changeMembership();assert.equal(calls[0].data.expected_state,'group-state');
});

test('file fingerprints read bounded blocks and bind even the not-yet-uploaded tail',async()=>{
 const bytes=new Uint8Array(fingerprintChunkBytes+4).fill(65);const original=new File([bytes],'large.dwg');const slices=[];let progress=0;
 const bounded={size:original.size,slice(start,end){slices.push(end-start);return original.slice(start,end)}};
 const hashes=await fileFingerprint(bounded,size=>{progress+=size},()=>true);
 assert.deepEqual(slices,[fingerprintChunkBytes,4]);assert.equal(progress,original.size);assert.equal(hashes.length,2);assert.equal(hashes[1],hash('AAAA'));
});

test('cancelled fingerprint does not read another block or create a task',async()=>{
 const original=new File([new Uint8Array(fingerprintChunkBytes+1)],'large.dwg');let active=true;let reads=0;
 const bounded={size:original.size,slice(start,end){reads++;return original.slice(start,end)}};
 await assert.rejects(fileFingerprint(bounded,()=>{active=false},()=>active),/暂停/);assert.equal(reads,1);
});

test('changed local data is rejected against original fingerprint before upload even without a recorded chunk',async()=>{
 const calls=[];const current=task();current.chunks=[];current.files[0].chunk_sha256=[hash('original')];
 const {app}=setup('TransfersView.vue',async(path,data)=>{calls.push({path,data});return current});seed(app,current,'changed!');
 await app.sendChunks();assert.match(app.error.value,/建任务时/);assert.equal(calls.length,1);assert.equal(calls[0].data,undefined);
});

test('creating a task binds source hashes before any byte upload',async()=>{
 const calls=[];const {app}=setup('TransfersView.vue',async(path,data)=>{calls.push({path,data});return data?task():{items:[],original_extensions:['.dwg']}});
 app.selectedDoc.value={id:'doc',version:3};app.packet.value=[{path:'原目录/a.dwg',role:'native',file:file('原目录/a.dwg')}];app.reason.value='合成固定原件';
 await app.begin();assert.equal(app.error.value,'');assert.equal(calls[0].data.files[0].chunk_sha256[0],hash('original'));assert.ok(!calls.some(call=>call.path.includes('/chunks/')));
});
