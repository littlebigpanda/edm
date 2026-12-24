// Exercise the actual Vue setup logic with synthetic responses; no browser or network access.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';

const require=createRequire(import.meta.url),vue=require('vue');
const source=readFileSync(new URL('../web/src/App.vue',import.meta.url),'utf8');
const descriptor=parse(source,{filename:'App.vue'}).descriptor;
const script=compileScript(descriptor,{id:'edm-state-test'});
const compiled=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const fingerprint={exports:{}};
const sourceFingerprint=readFileSync(new URL('../web/src/file_fingerprint.ts',import.meta.url),'utf8');
vm.runInNewContext(ts.transpileModule(sourceFingerprint,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,
 {module:fingerprint,exports:fingerprint.exports,crypto,require,Uint8Array});
function setup(fetch){
  const module={exports:{}};
  vm.runInNewContext(compiled,{module,exports:module.exports,
    require:name=>name==='./file_fingerprint'?fingerprint.exports:name==='vue'?{...vue,onMounted(){},onBeforeUnmount(){}}:name.endsWith('.vue')?{}:require(name),
    fetch,FormData,Blob,URLSearchParams,crypto,console},{filename:'App.vue.setup.js'});
  return module.exports.default.setup({}, {expose(){}});
}
const response=(body,status=200)=>({ok:status<400,status,json:async()=>body});
test('engineering snapshot navigation selects the fixed old iteration and file',async()=>{
  const app=setup(async()=>response({id:'d',reviewers:[],approvers:[],revisions:[
    {label:'B',iterations:[{id:'new',files:[{id:'new-pdf',role:'pdf'}]}]},
    {label:'A',iterations:[{id:'fixed',files:[{id:'fixed-pdf',role:'pdf'}]}]}]}));
  app.nav.value='engineering';await app.openEngineeringDocument({document_id:'d',iteration_id:'fixed',attachment_id:'fixed-pdf'});
  assert.equal(app.selectedIteration.value,'fixed');assert.equal(app.selectedFile.value,'fixed-pdf');assert.equal(app.nav.value,'library');
});
test('grouped approval opens its change and clears the single-document modal',()=>{
  const app=setup(async()=>response({}));app.modal.value='snapshot';app.snapshot.value={id:'single-doc'};
  app.openEngineeringChange('fixed-change');assert.equal(app.engineeringTarget.value,'fixed-change');assert.equal(app.nav.value,'engineering');assert.equal(app.modal.value,'');assert.equal(app.snapshot.value,null);
});
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
function seedPrivate(app){
  app.engineeringTarget.value='private-change-target';
  app.user.value={id:1,name:'synthetic',role:'engineer'};
  app.doc.value={id:'private-document',version:7,lock:{token:'synthetic-lock'}};
  app.items.value=[{title:'synthetic private title'}];app.total.value=1;
  app.modal.value='snapshot';app.snapshot.value={id:'private-snapshot'};
  app.admin.value={items:[{id:1}],users:[{id:1}],groups:[],scopes:[],departments:[],projects:[]};
  app.events.value=[{object_id:'private-document'}];app.packet.value=[{path:'private.dxf'}];
  app.importText.value='synthetic private import';app.importResult.value={items:[1],errors:[]};
  app.q.value='private title';app.scope.value='private-scope';app.page.value=4;
  app.tab.value='approval';app.comment.value='private comment';app.reason.value='private change';
  app.workbenchData.value={items:[{title:'private task'}]};app.workbenchKind.value='review';app.workbenchPage.value=5;
  app.operationsData.value={backup:{last_completed_target:'private backup'}};app.attributeDraft.value={material:'private material'};
  app.comparison.value={files:[{path:'private-previous-file'}]};app.comparisonError.value='private error';app.restoreSource.value={id:'private-old-version'};
}
function assertCleared(app){
  assert.equal(app.engineeringTarget.value,'');
  assert.equal(app.user.value,null);assert.equal(app.doc.value,null);assert.equal(app.modal.value,'');
  assert.equal(app.snapshot.value,null);assert.equal(app.items.value.length,0);assert.equal(app.total.value,0);
  assert.equal(app.events.value.length,0);assert.equal(app.admin.value.users.length,0);
  assert.equal(app.packet.value.length,0);assert.equal(app.importText.value,'');assert.equal(app.importResult.value,null);
  assert.equal(app.q.value,'');assert.equal(app.scope.value,'');assert.equal(app.page.value,1);
  assert.equal(app.comment.value,'');assert.equal(app.reason.value,'');assert.equal(app.nav.value,'library');
  assert.equal(app.workbenchData.value.items.length,0);assert.equal(app.workbenchKind.value,'');assert.equal(app.workbenchPage.value,1);
  assert.equal(Object.keys(app.operationsData.value).length,0);assert.equal(Object.keys(app.attributeDraft.value).length,0);
  assert.equal(app.comparison.value,null);assert.equal(app.comparisonError.value,'');assert.equal(app.restoreSource.value,null);
}
test('expired session clears private document, snapshot modal and user-specific caches',async()=>{
  const app=setup(async()=>response({error:'请重新登录'},401));seedPrivate(app);
  await assert.rejects(app.api('documents/private-document'),/重新登录/);assertCleared(app);
});
test('comparison transport failure preserves the specific snapshot and gives a local error',async()=>{
  const app=setup(async path=>{
    if(path.endsWith('/comparison'))return response({error:'合成比较服务失败'},503);
    return response({id:'fixed-snapshot',manifest:{items:[{id:'old-iteration'}]}});
  });
  app.doc.value={revisions:[{iterations:[{id:'old-iteration',files:[{id:'old-pdf',role:'pdf'}]}]}]};
  await app.showSnapshot({id:7,iteration_id:'old-iteration'});
  assert.equal(app.snapshot.value.id,'fixed-snapshot');assert.equal(app.comparison.value,null);
  assert.equal(app.comparisonError.value,'合成比较服务失败');assert.equal(app.modal.value,'snapshot');
  assert.equal(app.selectedFile.value,'old-pdf');
});
test('session expiry during comparison clears the already loaded snapshot and all restoration context',async()=>{
  const app=setup(async path=>response(path.endsWith('/comparison')?{error:'expired'}:{id:'fixed-snapshot',manifest:{items:[{id:'old-iteration'}]}},path.endsWith('/comparison')?401:200));
  seedPrivate(app);app.doc.value.revisions=[{iterations:[{id:'old-iteration',files:[]}]}];
  await app.showSnapshot({id:7,iteration_id:'old-iteration'});assertCleared(app);assert.match(app.error.value,/重新登录/);
});
test('restore requires edit, history, original download and a current checkout or a formal revision',()=>{
  const app=setup(async()=>{throw Error('unexpected network access')});
  app.doc.value={actions:['edit','history','download'],revisions:[{status:'RELEASED'}],lock:null};
  assert.equal(app.canRestore.value,true);
  app.doc.value.actions=['edit','history'];assert.equal(app.canRestore.value,false);
  app.doc.value.actions=['edit','history','download'];app.doc.value.revisions[0].status='DRAFT';assert.equal(Boolean(app.canRestore.value),false);
  app.doc.value.lock={mine:true,expired:false,token:'new'};assert.equal(app.canRestore.value,true);
  app.doc.value.lock.expired=true;assert.equal(app.canRestore.value,false);
  app.doc.value.revisions[0].status='REVIEW';assert.equal(Boolean(app.canRestore.value),false);
});
test('restoration request binds its source, version, token and reason before async completion',async()=>{
  const gate=deferred();let sent;
  const app=setup(async(path,options)=>{
    if(path.endsWith('/restore')){sent={path,body:JSON.parse(options.body)};await gate.promise;return response({iteration_id:'restored-iteration'})}
    if(path.includes('/documents?'))return response({items:[],total:0});
    return response({id:'document-A',revisions:[{iterations:[{id:'restored-iteration',files:[{id:'restored-pdf',role:'pdf'}]}]}],reviewers:[],approvers:[]});
  });
  app.doc.value={id:'document-A',version:9,actions:['edit','history','download'],revisions:[{status:'DRAFT'}],lock:{mine:true,expired:false,token:'token-A'}};
  app.openRestore({id:'old-A',number:2,files:[{}]},'A');app.reason.value='恢复 A.2';
  const pending=app.restoreHistory();app.reason.value='changed';app.restoreSource.value={id:'old-B'};
  assert.equal(sent.path,'/api/documents/document-A/restore');assert.equal(sent.body.source_iteration_id,'old-A');
  assert.equal(sent.body.version,9);assert.equal(sent.body.token,'token-A');assert.equal(sent.body.reason,'恢复 A.2');
  gate.resolve();await pending;assert.equal(app.selectedIteration.value,'restored-iteration');assert.equal(app.modal.value,'');
});
test('restore dialog cannot change source while another operation is pending',()=>{
  const app=setup(async()=>{throw Error('unexpected network access')});
  app.openRestore({id:'old-A',number:1,files:[{}]},'A');app.busy.value=true;
  app.openRestore({id:'old-B',number:2,files:[]},'B');app.closeModal();
  assert.equal(app.restoreSource.value.id,'old-A');assert.equal(app.modal.value,'restore');
});
test('logout clears private state and obtains a fresh login CSRF token',async()=>{
  const app=setup(async path=>response(path.endsWith('/session')?{csrf:'fresh-token',user:null}:{}));seedPrivate(app);
  await app.signOut();assertCleared(app);assert.equal(app.csrf.value,'fresh-token');
});
test('HTML session expiry and proxy failures give actionable errors',async()=>{
  let status=401;
  const app=setup(async()=>({ok:false,status,json:async()=>{throw new SyntaxError('HTML response')}}));seedPrivate(app);
  await assert.rejects(app.api('documents'),/重新登录/);assertCleared(app);
  status=503;await assert.rejects(app.api('documents'),/稍后重试/);
});
test('navigation while a mutation is pending preserves its document context',async()=>{
  let requests=0;const app=setup(async()=>{requests++;return response({})});seedPrivate(app);app.busy.value=true;
  await app.navigate('audit');assert.equal(app.nav.value,'library');assert.equal(app.doc.value.id,'private-document');
  assert.equal(requests,0);
});
test('upload captures its document, lock, reason and complete packet before hashing',async()=>{
  const bytes=deferred();let sent;
  const app=setup(async(path,options)=>{
    if(path.endsWith('/checkin')){sent={path,options};return response({})}
    if(path.includes('/documents?'))return response({items:[],total:0});
    return response({id:'document-A',revisions:[{iterations:[]}],reviewers:[],approvers:[]});
  });
  app.doc.value={id:'document-A',version:7,lock:{token:'lock-A'}};app.reason.value='change-A';app.pairConfirmed.value=true;
  app.attributeDraft.value={material:'material-A'};
  const file=new File(['synthetic CAD bytes'],'original.dxf');
  file.arrayBuffer=()=>bytes.promise;
  app.packet.value=[{file,path:'original.dxf',role:'native',pairing_note:''}];
  const uploading=app.upload();
  app.doc.value={id:'document-B',version:22,lock:{token:'lock-B'}};
  app.reason.value='change-B';app.packet.value[0].path='changed-during-upload.dxf';
  app.attributeDraft.value.material='material-B';
  bytes.resolve(new TextEncoder().encode('synthetic CAD bytes').buffer);await uploading;
  assert.equal(sent?.path,'/api/documents/document-A/checkin');
  assert.equal(sent.options.body.get('token'),'lock-A');assert.equal(sent.options.body.get('version'),'7');
  assert.equal(sent.options.body.get('reason'),'change-A');
  assert.deepEqual(JSON.parse(sent.options.body.get('attributes')),{material:'material-A'});
  const manifest=JSON.parse(sent.options.body.get('manifest'));assert.equal(manifest[0].path,'original.dxf');
});
test('opening a work item selects its fixed historical iteration and snapshot',async()=>{
  const paths=[];
  const app=setup(async path=>{
    paths.push(path);
    if(path.endsWith('/snapshot'))return response({id:'snapshot-A',manifest:{items:[{id:'iteration-A'}]}});
    return response({id:'document-1',revisions:[{iterations:[{id:'iteration-B',files:[{id:'pdf-B',role:'pdf'}]},{id:'iteration-A',files:[{id:'pdf-A',role:'pdf'}]}]}],reviewers:[],approvers:[]});
  });
  await app.openTask({document_id:'document-1',approval_id:7,iteration_id:'iteration-A'});
  assert.equal(app.selectedIteration.value,'iteration-A');assert.equal(app.selectedFile.value,'pdf-A');
  assert.equal(app.snapshot.value.id,'snapshot-A');assert.equal(app.modal.value,'snapshot');assert.equal(app.tab.value,'approval');
  assert.equal(paths[1],'/api/approvals/7/snapshot');assert.equal(app.nav.value,'library');
});
test('work queue filters reset pagination and mutations block queue switching',async()=>{
  const paths=[];const app=setup(async path=>{paths.push(path);return response({kind:'approve',items:[],counts:{},page:1})});
  app.workbenchPage.value=4;await app.changeWorkbench('approve');
  assert.equal(app.workbenchPage.value,1);assert.match(paths[0],/kind=approve&page=1/);
  app.busy.value=true;await app.changeWorkbench('publish',3);
  assert.equal(paths.length,1);assert.equal(app.workbenchKind.value,'approve');assert.equal(app.workbenchPage.value,1);
});
test('expired lock offers reclaim and never offers upload with the old credential',()=>{
  const app=setup(async()=>{throw Error('unexpected network access')});
  app.doc.value={actions:['edit'],revisions:[{status:'DRAFT',iterations:[]}],lock:{mine:true,expired:true}};
  assert.equal(app.canCheckOut.value,true);assert.equal(app.canCheckIn.value,false);
  app.doc.value.lock.expired=false;assert.equal(app.canCheckOut.value,false);assert.equal(app.canCheckIn.value,true);
  app.doc.value.lock.mine=false;assert.equal(app.canCheckIn.value,false);
  app.doc.value.revisions[0].status='RELEASED';assert.equal(app.canCheckOut.value,false);
});
test('new revision inherits attributes and history labels come from its frozen template',()=>{
  const app=setup(async()=>{throw Error('unexpected network access')});
  app.doc.value={category:'机械零件',revisions:[{iterations:[]},{label:'A',iterations:[{id:'A1',files:[],metadata:{attributes:{material:'Al'},attribute_template:{id:'old',version:1,fields:[{key:'material',label:'旧材料标签'}]}}}]}]};
  app.boot.value={attribute_templates:[{id:'mechanical-v2',category:'机械零件',fields:[{key:'material',label:'新标签'}]}]};
  app.openUpload();assert.equal(app.attributeDraft.value.material,'Al');app.chooseIteration('A1');
  assert.equal(app.attributeSummary.value[0].label,'旧材料标签');assert.equal(app.attributeTemplate.value.id,'mechanical-v2');
});
test('opening another document resets preview tab and selects eligible approvers',async()=>{
  const app=setup(async()=>response({id:'new-document',revisions:[{iterations:[]}],reviewers:[{id:4}],approvers:[{id:5}]}));
  seedPrivate(app);app.reviewer.value='99';app.approver.value='100';
  await app.openDoc('new-document');
  assert.equal(app.tab.value,'files');assert.equal(app.reviewer.value,'4');assert.equal(app.approver.value,'5');
  assert.equal(app.comment.value,'');assert.equal(app.reason.value,'');
});
test('pending upload cannot close its dialog or discard its document through back navigation',()=>{
  const app=setup(async()=>{throw Error('unexpected network access')});seedPrivate(app);
  app.busy.value=true;app.backToList();app.closeModal();app.openUpload();app.newDoc();
  assert.equal(app.doc.value.id,'private-document');assert.equal(app.modal.value,'snapshot');
  assert.equal(app.packet.value[0].path,'private.dxf');
});
test('a new login clears the previous users filters and approval context before loading its list',async()=>{
  const paths=[];
  const app=setup(async path=>{
    paths.push(path);
    if(path.endsWith('/session'))return response({csrf:'preflight',user:null});
    if(path.endsWith('/login'))return response({csrf:'new-token',user:{id:2,name:'new-user',role:'production'}});
    if(path.endsWith('/bootstrap'))return response({user:{id:2,name:'new-user',role:'production'},scopes:[],companies:[],actions:['view']});
    return response({items:[],total:0});
  });
  seedPrivate(app);await app.signIn();
  const list=new URL(paths.find(path=>path.includes('/documents?')),'http://synthetic.invalid');
  assert.equal(list.searchParams.get('scope'),'');assert.equal(list.searchParams.get('q'),'');assert.equal(list.searchParams.get('page'),'1');
  assert.equal(app.user.value.id,2);assert.equal(app.csrf.value,'new-token');
  assert.equal(app.doc.value,null);assert.equal(app.modal.value,'');assert.equal(app.snapshot.value,null);
  assert.equal(app.admin.value.users.length,0);assert.equal(app.events.value.length,0);
});


test('ordinary employee login has no preset credentials and required password change skips workspace loading',async()=>{
  const paths=[];
  const app=setup(async path=>{paths.push(path);if(path==='/api/session')return response({csrf:'ready',user:null});return response({csrf:'new-token',user:{id:44,name:'employee',role:'engineer',must_change_password:true}})});
  assert.equal(app.loginForm.value.username,'');assert.equal(app.loginForm.value.password,'');
  app.loginForm.value={username:'employee.custom',password:'synthetic-initial-password'};
  await app.signIn();assert.deepEqual(paths,['/api/session','/api/login']);
  assert.equal(app.user.value.must_change_password,true);assert.equal(app.loginForm.value.password,'');
});

test('password change requirement clears cached workspace while retaining the identity for password change',async()=>{
  const app=setup(async()=>response({code:'password_change_required',error:'change password'},403));seedPrivate(app);
  await assert.rejects(app.api('documents'),/change password/);
  assert.equal(app.user.value.id,1);assert.equal(app.user.value.must_change_password,true);
  assert.equal(app.doc.value,null);assert.equal(app.items.value.length,0);assert.equal(app.snapshot.value,null);
  assert.equal(app.compareOpen.value,false);assert.equal(app.metadataOpen.value,false);
});

test('preflight supplies a fresh CSRF token without replaying rejected credentials',async()=>{
 const calls=[];
 const app=setup(async(path,options)=>{
   calls.push(path);
   if(path==='/api/session')return response({csrf:'fresh',user:null});
   assert.equal(options.headers['X-CSRFToken'],'fresh');
   return response({error:'登录地址校验失败',code:'login_origin'},403);
 });
 app.csrf.value='stale';await app.signIn();
 assert.deepEqual(calls,['/api/session','/api/login']);assert.equal(app.error.value,'登录地址校验失败')
});
test('active session or missing CSRF challenge blocks login submission',async()=>{
 for(const body of [{csrf:'token',user:{id:4}},{}]){
   const calls=[];const app=setup(async path=>{calls.push(path);return response(body)});
   await app.signIn();assert.deepEqual(calls,['/api/session']);assert.match(app.error.value,/登录会话|无法获取/)
 }
});
