// Component logic and SSR only; no browser or live application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(filename,api,extra={},providedProps={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'flow-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[],intervals=[],watchers=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(source,fn){watchers.push(fn)}}:name.endsWith('.vue')?{}:require(name),
  crypto,AbortController,URLSearchParams,File,Blob,FormData,document,console,setInterval(fn){intervals.push(fn);return intervals.length},clearInterval(id){intervals[id-1]=null},...extra});
 const props={api,user:{id:1},revision:0,flow:{kind:'document',id:'7',status:'REVIEW',snapshot_hash:'fixed-sha',assignment_version:0},...providedProps};
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,watchers,document,events,intervals,mounted,unmount(){cleanup.forEach(fn=>fn())}};
}
const list=items=>({items,total:items.length,page_size:30,kinds:{manufacturing:'制造方案审批'},labels:{},unread:items.filter(row=>!row.read_at).length});
const flow=kind=>({kind,id:'fixed-request',status:'APPROVAL',snapshot_hash:'fixed-sha',assignment_version:3,recipients:[{id:2,name:'批准员'}]});

test('new reminder kinds send their fixed source and assignment revision',async()=>{
 for(const kind of ['manufacturing','rework','manufacturing_stop','document_void','engineering_void']){
  const calls=[];const {app}=setup('FlowCenter.vue',async(path,payload)=>{if(payload)calls.push({path,payload});return payload?{}:list([])});
  app.prepare(flow(kind));app.comment.value='请处理固定申请';await app.send();
  assert.equal(calls[0].path,'flows/reminders');assert.equal(calls[0].payload.kind,kind);assert.equal(calls[0].payload.assignment_version,3);assert.equal(calls[0].payload.snapshot_hash,'fixed-sha');
 }
});
test('mailbox kind filtering resets pagination and does not affect task filters',async()=>{
 const calls=[];const {app}=setup('FlowCenter.vue',async path=>{calls.push(path);return list([])});
 app.view.value='received';app.page.value=3;app.reminderKind.value='manufacturing_stop';await app.filter();
 assert.equal(app.page.value,1);assert.match(calls[0],/kind=manufacturing_stop/);
 app.view.value='assigned';await app.load();assert.ok(!calls[1].includes('kind='));
});
test('bulk receipt sends only visible unread recipient rows and refreshes the badge',async()=>{
 const calls=[];const {app,events}=setup('FlowCenter.vue',async(path,payload)=>{calls.push({path,payload});return payload?{marked:1}:list([])});
 app.view.value='received';app.data.value=list([{id:11,can_mark_read:true,read_at:null},{id:12,can_mark_read:false,read_at:null},{id:13,can_mark_read:true,read_at:'2026-10-20'}]);
 await app.markPageRead();assert.equal(calls[0].path,'flows/reminders/read');assert.deepEqual(Array.from(calls[0].payload.ids),[11]);assert.equal(events[0][0],'read');
 assert.ok(calls[1].path.startsWith('flows/reminders?'));assert.ok(!calls.some(row=>/decide|publish/.test(row.path)));
});
test('sent mailbox and empty pages cannot submit batch read requests',async()=>{
 let calls=0;const {app}=setup('FlowCenter.vue',async()=>{calls++;return list([])});
 app.view.value='sent';app.data.value=list([{id:1,can_mark_read:true,read_at:null}]);await app.markPageRead();assert.equal(calls,0);
 app.view.value='received';app.data.value=list([]);await app.markPageRead();assert.equal(calls,0);
});
test('batch permission failure clears stale content and does not emit a read event',async()=>{
 const {app,events}=setup('FlowCenter.vue',async()=>{throw Error('权限已变化')});app.view.value='received';app.data.value=list([{id:1,can_mark_read:true,read_at:null}]);
 await app.markPageRead();assert.equal(app.data.value.items.length,0);assert.equal(events.length,0);assert.match(app.error.value,/权限/);assert.match(app.notice.value,/未完成标记/);
});
test('in-flight bulk request freezes ids from the selected page',async()=>{
 const pending=deferred(),calls=[];const {app}=setup('FlowCenter.vue',async(path,payload)=>{if(payload){calls.push(payload);return pending.promise}return list([])});
 app.view.value='received';app.data.value=list([{id:1,can_mark_read:true,read_at:null}]);const job=app.markPageRead();app.data.value=list([{id:2,can_mark_read:true,read_at:null}]);
 assert.deepEqual(Array.from(calls[0].ids),[1]);pending.resolve({marked:1});await job;
});
test('late read response cannot change a newly loading mailbox',async()=>{
 const old=deferred(),fresh=deferred();const {app,events}=setup('FlowCenter.vue',async(path,payload)=>payload?old.promise:fresh.promise);
 app.view.value='received';app.data.value=list([{id:1,can_mark_read:true,read_at:null}]);const receipt=app.markPageRead();app.switchView('sent');
 old.resolve({marked:1});await receipt;assert.equal(events.length,0);assert.equal(app.busy.value,true);assert.equal(app.notice.value,'');
 fresh.resolve(list([{id:2}]));await new Promise(resolve=>setImmediate(resolve));assert.equal(app.data.value.items[0].id,2);
});
test('closing mailbox before receipt completion leaves no unread content or callback',async()=>{
 const reply=deferred();const {app,events,unmount}=setup('FlowCenter.vue',async()=>reply.promise);
 app.view.value='received';app.data.value=list([{id:1,can_mark_read:true,read_at:null}]);const receipt=app.markPageRead();unmount();reply.resolve({});await receipt;
 assert.equal(events.length,0);assert.equal(app.data.value.items.length,0);
});
test('late send completion does not clear a different reminder draft',async()=>{
 const post=deferred(),refresh=deferred();const {app}=setup('FlowCenter.vue',async(path,payload)=>payload?post.promise:refresh.promise);
 app.prepare(flow('manufacturing'));app.comment.value='旧催办';const pending=app.send();app.switchView('started');app.prepare({...flow('document_void'),id:'new'});app.comment.value='新催办';
 post.resolve({});await pending;assert.equal(app.selected.value.id,'new');assert.equal(app.comment.value,'新催办');assert.equal(app.busy.value,true);
 refresh.resolve(list([{...flow('document_void'),id:'new'}]));await Promise.resolve();await Promise.resolve();
});
test('top indicator uses the dedicated permission-filtered count endpoint',async()=>{
 const paths=[];const {app}=setup('ReminderIndicator.vue',async path=>{paths.push(path);return {unread:5}});await app.refresh();assert.deepEqual(paths,['flows/reminders/unread']);assert.equal(app.count.value,5);
});
test('receipt conflict prevents a second click on stale batch rows',async()=>{
 let calls=0;const {app}=setup('FlowCenter.vue',async()=>{calls++;throw Error('来源已失效')});app.view.value='received';app.data.value=list([{id:1,can_mark_read:true,read_at:null}]);
 await app.markPageRead();await app.markPageRead();assert.equal(calls,1);assert.equal(app.pageUnread.value.length,0);
});
