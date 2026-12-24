// Component state checks only; no browser or live network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function setup(file,api,extra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8')).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'distribution-reminder-test'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),URLSearchParams,crypto,console});
 const props={api,user:{id:1,role:'controller',actions:['publish']},...extra};
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
const page=(items=[])=>({items,total:items.length,page:1,pages:1,upper:12,counts:{total:items.length}});
test('reminder binds stage deadline and stable retry key after a lost response',async()=>{
 const sent=[];let fail=true;const {app}=setup('CollaborationView.vue',async(path,data)=>{if(data){sent.push(data);if(fail){fail=false;throw Error('lost response')}}return page()});
 const row={id:'fixed',deadline_stage:'RETURNED',deadline_version:4};app.items.value=[row];app.comments.value[app.commentKey(row)]='请办理';await app.remind(row);await app.remind(row);
 assert.equal(sent[0].stage,'RETURNED');assert.equal(sent[0].expected_version,4);assert.equal(sent[0].key,sent[1].key);
});
test('changing reminder content after failure creates a new request identity',async()=>{
 const sent=[];const {app}=setup('CollaborationView.vue',async(path,data)=>{sent.push(data);throw Error('offline')});
 const row={id:'fixed',deadline_stage:'RECEIVED',deadline_version:0};app.items.value=[row];app.comments.value[app.commentKey(row)]='first';await app.remind(row);app.comments.value[app.commentKey(row)]='second';await app.remind(row);assert.notEqual(sent[0].key,sent[1].key);
});
test('processing notes never follow another distribution or stage, and reread clears them',async()=>{
  const sent=[];const a={id:'a',deadline_stage:'RECEIVED',deadline_version:1},b={...a,id:'b'};
  const {app}=setup('CollaborationView.vue',async(path,data)=>{if(data)sent.push(data);return page([a,b])});
  await app.load();app.comments.value[app.commentKey(a)]='指定的记录';await app.receipt(b,'RECEIVED');
  assert.equal(sent.length,0);assert.match(app.error.value,/依据/);
  await app.remind({...a,deadline_version:2});assert.equal(sent.length,0);assert.match(app.error.value,/已变化/);
  await app.revoke(a);assert.equal(sent.length,0);assert.match(app.error.value,/复核/);
  await app.receipt(a,'RECEIVED');assert.equal(sent.length,1);assert.equal(sent[0].comment,'指定的记录');
  assert.equal(app.commentFor(a),'');
 });
 test('controller reads distribution rows before requesting any editor choices',async()=>{
 const paths=[];const {app}=setup('CollaborationView.vue',async path=>{
  paths.push(path);if(path.endsWith('options'))return {users:[{id:1}]};if(path.includes('release-options'))return {documents:[],engineering:[]};return page();
 });
 await app.initialLoad();assert.equal(paths.length,1);assert.ok(paths[0].startsWith('engineering/distributions'));
 await app.beginEditor();assert.equal(paths.length,3);assert.ok(paths.includes('engineering/options'));assert.ok(paths.includes('engineering/release-options?current=1'));
 assert.equal(app.editor.value,true);assert.equal(app.users.value.length,1);assert.equal(app.drawingQueryDirty.value,false);
});
test('editor options are not retained after closing the workspace during load',async()=>{
 const pending=deferred();const {app,unmount}=setup('CollaborationView.vue',async()=>pending.promise);
 const opening=app.beginEditor();unmount();pending.resolve({users:[{id:5}],documents:[{id:'old'}]});await opening;
 assert.equal(app.editor.value,false);assert.equal(app.users.value.length,0);
});
test('a changed release query clears fixed IDs and recipients and never sends a stale baseline',async()=>{
 const calls=[],info={current:true,code:'063',title:'sample',version:'A.2',pdf_names:['x.pdf']};
 const {app}=setup('CollaborationView.vue',async(path,payload)=>{calls.push({path,payload});return {documents:[{id:'new',drawing:info}],more_documents:false}});
 app.start();app.form.value.release_id='old';app.form.value.recipient_ids=[5];
 app.releaseTerm.value='063';await app.searchReleases();assert.equal(app.form.value.release_id,'');assert.equal(app.form.value.recipient_ids.length,0);
 assert.match(calls[0].path,/drawing_q=063&current=1/);app.form.value.release_id='new';app.form.value.recipient_ids=[5];
 app.releaseTerm.value='another';assert.ok(app.drawingQueryDirty.value);await app.save();assert.equal(calls.length,1);
 app.includePast.value=true;await app.searchReleases();assert.match(calls[1].path,/current=0/);
});
test('production is not selectable on a historical baseline, and filtering cannot change existing targets',async()=>{
 const calls=[];const {app}=setup('CollaborationView.vue',async(...args)=>calls.push(args));app.start();
 app.users.value=[{id:5,username:'operator',profile__role:'production',actions:['download_pdf']},{id:8,username:'admin',profile__role:'admin',actions:['manage']}];
 app.releases.value={documents:[{id:'old',drawing:{current:false}}]};app.form.value.release_id='old';app.form.value.recipient_ids=[5];
 app.recipientTerm.value='生产';assert.equal(app.recipientCandidates.value.length,1);app.recipientTerm.value='xxx';assert.equal(app.recipientCandidates.value.length,0);
 assert.deepEqual(Array.from(app.form.value.recipient_ids),[5]);await app.save();assert.equal(calls.length,0);assert.match(app.error.value,/当前正式/);
});
test('controlled PDF link is bound to exactly one visible row and purged on reload',async()=>{
 const a={id:'a',recipient:true,available:true},b={...a,id:'b'};const rows=page([a,b]);
 const {app}=setup('CollaborationView.vue',async(path,data)=>data?{id:'copy-'+path.split('/')[2]}:rows);
 await app.load();await app.copy(a,'READ');assert.equal(app.copyFor.value,app.commentKey(a));
 assert.notEqual(app.copyFor.value,app.commentKey(b));assert.match(app.copyLink.value,/copy-a/);
 await app.copy(b,'PRINT');assert.equal(app.copyFor.value,app.commentKey(b));assert.match(app.copyLink.value,/copy-b/);
 await app.load();assert.equal(app.copyLink.value,'');assert.equal(app.copyFor.value,'');
});
test('a late controlled PDF response cannot reappear after changing the distribution list',async()=>{
 const item={id:'a',recipient:true,available:true},pending=deferred();
 const {app}=setup('CollaborationView.vue',async(path,data)=>data?pending.promise:page([item]));
 await app.load();const copying=app.copy(item,'READ');await app.load();pending.resolve({id:'old'});await copying;
 assert.equal(app.copyLink.value,'');assert.equal(app.copyFor.value,'');
});
test('focused distribution uses exact endpoint and cannot export a broad search',async()=>{
 const calls=[];let exports=0;const {app}=setup('CollaborationView.vue',async path=>{calls.push(path);return {id:'fixed'}},{initialDistribution:'fixed',download:async()=>{exports++}});
 await app.load();assert.deepEqual(calls,['engineering/distributions/fixed']);assert.equal(app.items.value[0].id,'fixed');await app.exportDistributions('summary');assert.equal(exports,0);
});
test('an inaccessible or mismatched focused target never falls back to another row',async()=>{
 const {app}=setup('CollaborationView.vue',async()=>({id:'other'}),{initialDistribution:'fixed'});app.items.value=[{id:'old'}];await app.run(app.load);assert.equal(app.items.value.length,0);assert.match(app.error.value,/不可访问/);
});
test('inbox keeps a fixed upper boundary until explicit refresh',async()=>{
 const paths=[];const {app}=setup('DistributionReminders.vue',async path=>{paths.push(path);return page([{id:4}])});await app.load();app.page.value=2;await app.load();assert.match(paths[1],/upper=12/);await app.load(true);assert.ok(!paths[2].includes('upper='));
});
test('reading a page submits only unread messages and never a receipt',async()=>{
 const calls=[];const {app,events}=setup('DistributionReminders.vue',async(path,data)=>{calls.push({path,data});return page()});app.rows.value=[{id:1,read_at:null},{id:2,read_at:'now'}];await app.readPage();
 assert.equal(calls[0].path,'engineering/distribution-reminders/read');assert.deepEqual([...calls[0].data.ids],[1]);assert.ok(!calls.some(x=>x.path.includes('/receipt')));assert.ok(events.some(x=>x[0]==='read'));
});
test('opening checks exact current distribution then marks read and navigates',async()=>{
 const calls=[];const {app,events}=setup('DistributionReminders.vue',async(path,data)=>{calls.push({path,data});return {id:'fixed'}});
 await app.open({id:8,distribution_id:'fixed',read_at:null});assert.equal(calls[0].path,'engineering/distributions/fixed');assert.equal(calls[1].path,'engineering/distribution-reminders/read');assert.equal(events.at(-1)[1].distribution_id,'fixed');
});
test('revoked target clears old inbox without navigation or false read',async()=>{
 const calls=[];const {app,events}=setup('DistributionReminders.vue',async path=>{calls.push(path);throw Error('denied')});app.rows.value=[{id:8}];await app.open({id:8,distribution_id:'fixed'});
 assert.equal(calls.length,1);assert.equal(app.rows.value.length,0);assert.equal(events.length,0);
});
test('mixed or failed read never pretends the page was read',async()=>{
 const {app,events}=setup('DistributionReminders.vue',async()=>{throw Error('denied')});app.rows.value=[{id:1}];await app.read([1]);assert.equal(events.length,0);assert.equal(app.rows.value.length,0);assert.equal(app.error.value,'denied');
});
test('closing inbox discards a late response and removes displayed private text',async()=>{
 const late=deferred();const {app,unmount}=setup('DistributionReminders.vue',()=>late.promise);const pending=app.load();unmount();late.resolve(page([{id:1,comment:'private'}]));await pending;assert.equal(app.rows.value.length,0);
});

test('automatic inbox uses the separate due feed and read receipt',async()=>{
 const calls=[];const {app}=setup('DistributionReminders.vue',async(path,data)=>{calls.push({path,data});return page([{id:9,read_at:null}])},{automatic:true});
 await app.load();await app.readPage();
 assert.match(calls[0].path,/distribution-due-notices\?box=unread/);
 assert.equal(calls[1].path,'engineering/distribution-due-notices/read');
 assert.deepEqual([...calls[1].data.ids],[9]);
 assert.ok(!calls.some(x=>x.path.includes('/receipt')));
});
test('already read automatic notice must still pass a fresh eligibility check to open',async()=>{
 const calls=[];const {app,events}=setup('DistributionReminders.vue',async path=>{
  calls.push(path);if(path.endsWith('/read'))throw Error('办理阶段已变化');return {id:'fixed'};
 },{automatic:true});
 app.rows.value=[{id:9,read_at:'yesterday',distribution_id:'fixed'}];
 await app.open(app.rows.value[0]);
 assert.deepEqual(calls,['engineering/distributions/fixed','engineering/distribution-due-notices/read']);
 assert.equal(app.rows.value.length,0);assert.equal(events.length,0);
});
test('automatic inbox drops a late result after leaving the account view',async()=>{
 const late=deferred();const {app,unmount}=setup('DistributionReminders.vue',()=>late.promise,{automatic:true});
 const pending=app.load();unmount();late.resolve(page([{id:9,title:'旧账号的分发'}]));await pending;
 assert.equal(app.rows.value.length,0);
});
