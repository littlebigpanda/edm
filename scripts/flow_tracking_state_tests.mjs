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
function setup(filename,api,extra={},props={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'flow-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[],intervals=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
  crypto,AbortController,URLSearchParams,File,Blob,FormData,document,console,setInterval(fn){intervals.push(fn);return intervals.length},clearInterval(id){intervals[id-1]=null},...extra});
 const app=module.exports.default.setup({api,user:{id:1},revision:0,...props},{expose(){},emit(...args){events.push(args)}});
 return {app,document,events,intervals,mounted,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=()=>({kind:'document',id:'7',status:'REVIEW',snapshot_hash:'fixed-sha',recipients:[{id:2,name:'审核员'}]});
const list=items=>({items,total:items.length,page_size:30,labels:{},unread:items.length});

test('deadline history opens read-only, appends older rows and clears all rows on loss of access',async()=>{
 const calls=[];let fail=false;
 const {app}=setup('ApprovalDeadlineHistory.vue',async(path,payload)=>{
  assert.equal(payload,undefined);calls.push(path);if(fail)throw Error('无访问权限');
  const id=calls.length===1?30:29;return {approval_id:7,items:[{id}],next_before:id};
 },{},{approvalId:7});
 assert.equal(calls.length,0);await app.load();await app.load();
 assert.deepEqual(calls,['approvals/7/deadline/history','approvals/7/deadline/history?before=30']);
 assert.deepEqual(Array.from(app.items.value,r=>r.id),[30,29]);
 fail=true;await app.load();assert.equal(app.items.value.length,0);assert.equal(app.nextBefore.value,null);assert.match(app.error.value,/权限/);
 fail=false;await app.load();assert.equal(calls.at(-1),'approvals/7/deadline/history');
});

test('closing or unmounting cannot restore a late history response or another approval’s records',async()=>{
 const delayed=deferred(),after=deferred();let n=0;
 const {app,unmount}=setup('ApprovalDeadlineHistory.vue',()=>++n===1?delayed.promise:n===2?{approval_id:8,items:[{reason:'其他图纸'}]}:after.promise,{},{approvalId:7});
 const first=app.load();app.close();delayed.resolve({approval_id:7,items:[{id:1}]});await first;
 assert.equal(app.expanded.value,false);assert.equal(app.items.value.length,0);
 await app.load();assert.equal(app.items.value.length,0);assert.match(app.error.value,/审批记录已变化/);
 const last=app.load();unmount();after.resolve({approval_id:7,items:[{id:2}]});await last;
 assert.equal(app.items.value.length,0);assert.equal(app.busy.value,false);
});

test('switching views cannot restore an old slow private response',async()=>{
 const old=deferred(),fresh=deferred();let calls=0;
 const {app}=setup('FlowCenter.vue',()=>++calls===1?old.promise:fresh.promise);
 const pending=app.load();app.switchView('received');fresh.resolve(list([{id:2}]));await Promise.resolve();await Promise.resolve();
 old.resolve(list([{id:'private-old'}]));await pending;
 assert.equal(app.view.value,'received');assert.equal(app.data.value.items[0].id,2);
});

test('unmount clears reminder draft and ignores late results',async()=>{
 const reply=deferred();const {app,unmount}=setup('FlowCenter.vue',()=>reply.promise);
 app.prepare(row());app.comment.value='private draft';const pending=app.load();unmount();reply.resolve(list([row()]));await pending;
 assert.equal(app.data.value.items.length,0);assert.equal(app.selected.value,null);assert.equal(app.comment.value,'');
});

test('refresh closes a stale reminder form after the workflow advances',async()=>{
 const {app}=setup('FlowCenter.vue',async()=>list([{...row(),status:'APPROVAL'}]));app.prepare(row());app.comment.value='old review request';
 await app.load();assert.equal(app.selected.value,null);assert.equal(app.comment.value,'');assert.match(app.notice.value,/流程已变化/);
});

test('failed refresh clears sensitive results and the prior reminder draft',async()=>{
 const {app}=setup('FlowCenter.vue',async()=>{throw Error('权限已撤回')});app.prepare(row());app.data.value=list([row()]);app.comment.value='旧说明';
 await app.load();assert.equal(app.data.value.items.length,0);assert.equal(app.selected.value,null);assert.equal(app.comment.value,'');assert.match(app.error.value,/撤回/);
});

test('retry preserves idempotency key while an edited reminder gets a new key',async()=>{
 const sent=[];let attempts=0;const {app}=setup('FlowCenter.vue',async(path,payload)=>{if(payload){sent.push(payload);if(++attempts===1)throw Error('响应丢失');return {id:1}}return list([])});
 app.prepare(row());app.comment.value='请处理';const original=app.requestKey.value;await app.send();assert.equal(app.selected.value.id,'7');
 await app.send();assert.equal(sent.length,2);assert.equal(sent[0].key,original);assert.equal(sent[1].key,original);assert.equal(sent[0].snapshot_hash,'fixed-sha');assert.equal(sent[0].recipient_id,2);
 app.prepare(row());const key=app.requestKey.value;app.changedDraft();assert.notEqual(app.requestKey.value,key);
});

test('read receipt only calls the receipt endpoint and refreshes reminders',async()=>{
 const calls=[];const {app,events}=setup('FlowCenter.vue',async(path,payload)=>{calls.push(path);return payload?{}:list([])});app.view.value='received';
 await app.markRead({id:19});assert.equal(calls[0],'flows/reminders/19/read');assert.ok(calls[1].startsWith('flows/reminders?'));
 assert.ok(!calls.some(path=>path.includes('decide')||path.includes('publish')));assert.equal(events[0][0],'read');
});

test('message indicator counts only server-authorized unread messages and clears failures',async()=>{
 let fail=false;const {app}=setup('ReminderIndicator.vue',async()=>{if(fail)throw Error('失效');return {unread:3}});
 await app.refresh();assert.equal(app.count.value,3);fail=true;await app.refresh();assert.equal(app.count.value,0);assert.equal(app.unavailable.value,true);
});

test('indicator pauses in hidden tabs and cancels polling after unmount',async()=>{
 let calls=0;const context=setup('ReminderIndicator.vue',async()=>{calls++;return {unread:1}});
 context.document.visibilityState='hidden';await context.app.refresh();assert.equal(calls,0);
 context.document.visibilityState='visible';context.mounted.forEach(fn=>fn());await Promise.resolve();await Promise.resolve();
 assert.equal(calls,1);assert.equal(context.intervals.length,1);context.unmount();assert.equal(context.intervals[0],null);assert.equal(context.app.count.value,0);
});

test('late unread response after unmount cannot restore private badge state',async()=>{
 const reply=deferred();const {app,unmount}=setup('ReminderIndicator.vue',()=>reply.promise);const pending=app.refresh();unmount();reply.resolve({unread:19});await pending;assert.equal(app.count.value,0);
});

test('a late unread count cannot overwrite the result after a read receipt',async()=>{
 const old=deferred(),fresh=deferred();let calls=0;const {app}=setup('ReminderIndicator.vue',()=>++calls===1?old.promise:fresh.promise);
 const pending=app.refresh();app.changed();fresh.resolve({unread:0});await Promise.resolve();await Promise.resolve();old.resolve({unread:2});await pending;assert.equal(app.count.value,0);
});

test('returning from completed initiated flows resets the assigned queue status',async()=>{
 const {app}=setup('FlowCenter.vue',async()=>list([]));app.view.value='started';app.status.value='REJECTED';app.switchView('assigned');assert.equal(app.status.value,'active');
});

test('tracking navigation preserves the explicit engineering change and fixed document snapshot',async()=>{
 const calls=[];const context=setup('App.vue',null,{fetch:async(path)=>{calls.push(path);return {ok:true,status:200,json:async()=>path.includes('/snapshot')?{id:'snap',manifest:{items:[{id:'old'}]}}:path.includes('/comparison')?{}:{id:'doc',reviewers:[],approvers:[],revisions:[{iterations:[{id:'new',files:[]},{id:'old',files:[{id:'old-pdf',role:'pdf'}]}]}]}}}});
 await context.app.openTrackedFlow({kind:'change',change_id:'fixed-change'});assert.equal(context.app.engineeringTarget.value,'fixed-change');assert.equal(context.app.nav.value,'engineering');
 await context.app.openTrackedFlow({kind:'document',document_id:'doc',iteration_id:'old',approval_id:7});
 assert.equal(context.app.selectedIteration.value,'old');assert.equal(context.app.tab.value,'approval');assert.ok(calls.includes('/api/approvals/7/snapshot'));
 context.app.trackingView.value='received';context.app.reminderRevision.value=4;context.app.resetWorkspace();assert.equal(context.app.trackingView.value,'assigned');assert.equal(context.app.reminderRevision.value,0);
});
