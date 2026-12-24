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
function setup(filename,api,extra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'flow-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[],intervals=[],watchers=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(source,fn){watchers.push(fn)}}:name.endsWith('.vue')?{}:require(name),
  crypto,AbortController,URLSearchParams,File,Blob,FormData,document,console,setInterval(fn){intervals.push(fn);return intervals.length},clearInterval(id){intervals[id-1]=null},...extra});
 const props={api,user:{id:1},revision:0,flow:{kind:'document',id:'7',status:'REVIEW',snapshot_hash:'fixed-sha',assignment_version:0}};
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,watchers,document,events,intervals,mounted,unmount(){cleanup.forEach(fn=>fn())}};
}
const flow=()=>({kind:'document',id:'7',status:'REVIEW',snapshot_hash:'fixed-sha',assignment_version:0,recipients:[{id:2}],can_transfer:true});
const detail=()=>({kind:'document',id:'7',stage:'REVIEW',snapshot_hash:'fixed-sha',assignment_version:0,can_transfer:true,candidates:[{id:3,name:'新审核人'}],history:[]});
const list=items=>({items,total:items.length,page_size:30,labels:{}});

test('opening handover checks candidates without choosing or submitting a person',async()=>{
 const calls=[];const {app}=setup('FlowHandover.vue',async(path,payload)=>{calls.push({path,payload});return detail()});
 await app.load();assert.equal(app.target.value,'');assert.equal(app.reason.value,'');assert.equal(calls.length,1);
 assert.ok(calls[0].path.startsWith('flows/handovers?'));assert.equal(calls[0].payload,undefined);assert.equal(app.data.value.candidates[0].id,3);
});

test('confirmation submits the fetched fixed snapshot, stage and assignment version',async()=>{
 const calls=[];const {app,events}=setup('FlowHandover.vue',async(path,payload)=>{calls.push({path,payload});return payload?{}:{...detail(),assignment_version:4}});
 await app.load();app.target.value='3';app.reason.value='同岗离岗交接';await app.submit();
 assert.equal(calls[1].path,'flows/handovers');assert.deepEqual(JSON.parse(JSON.stringify(calls[1].payload)),{kind:'document',id:'7',stage:'REVIEW',snapshot_hash:'fixed-sha',assignment_version:4,to_user_id:3,reason:'同岗离岗交接',key:calls[1].payload.key});
 assert.ok(calls[1].payload.key);assert.equal(events[0][0],'changed');assert.equal(app.data.value,null);assert.equal(app.reason.value,'');
});

test('lost response retries the same key and editing a draft rotates it',async()=>{
 const sent=[];const {app}=setup('FlowHandover.vue',async(path,payload)=>{if(payload){sent.push(payload);throw Error('合成丢失响应')}return detail()});
 await app.load();app.target.value='3';app.reason.value='接续';const key=app.requestKey.value;await app.submit();await app.submit();
 assert.equal(sent.length,2);assert.equal(sent[0].key,key);assert.equal(sent[1].key,key);assert.equal(app.reason.value,'接续');
 app.reason.value='修正原因';app.changedDraft();assert.notEqual(app.requestKey.value,key);
});

test('blank reason, missing target or read-only history cannot submit',async()=>{
 let mutations=0;const {app}=setup('FlowHandover.vue',async(path,payload)=>{if(payload)mutations++;return detail()});
 await app.load();await app.submit();app.target.value='3';app.reason.value='   ';await app.submit();
 app.reason.value='有效原因';app.data.value.can_transfer=false;await app.submit();assert.equal(mutations,0);
});

test('late candidate response after closing is ignored',async()=>{
 const reply=deferred();const {app}=setup('FlowHandover.vue',()=>reply.promise);const pending=app.load();app.reset();reply.resolve(detail());await pending;
 assert.equal(app.data.value,null);assert.equal(app.expanded.value,false);assert.equal(app.busy.value,false);
});

test('unmount clears private draft and ignores late mutation completion',async()=>{
 const reply=deferred();const {app,events,unmount}=setup('FlowHandover.vue',async(path,payload)=>payload?reply.promise:detail());
 await app.load();app.target.value='3';app.reason.value='private draft';const pending=app.submit();unmount();reply.resolve({id:1});await pending;
 assert.equal(app.data.value,null);assert.equal(app.reason.value,'');assert.equal(events.length,0);
});

test('changing the effective flow invalidates candidates and unsent draft',async()=>{
 const {app,props,watchers}=setup('FlowHandover.vue',async()=>detail());await app.load();app.target.value='3';app.reason.value='原节点';
 props.flow.assignment_version=1;watchers.forEach(fn=>fn());assert.equal(app.data.value,null);assert.equal(app.reason.value,'');assert.equal(app.target.value,'');
});

test('failed candidate refresh clears the previous permission result',async()=>{
 let fail=false;const {app}=setup('FlowHandover.vue',async()=>{if(fail)throw Error('权限已撤回');return detail()});
 await app.load();app.target.value='3';app.reason.value='旧原因';fail=true;await app.load();assert.equal(app.data.value,null);assert.equal(app.reason.value,'');assert.match(app.error.value,/撤回/);
});

test('an older candidate response cannot replace a later refresh',async()=>{
 const old=deferred(),fresh=deferred();let count=0;const {app}=setup('FlowHandover.vue',()=>++count===1?old.promise:fresh.promise);
 const first=app.load(),second=app.load();fresh.resolve({...detail(),assignment_version:2});await second;old.resolve(detail());await first;
 assert.equal(app.data.value.assignment_version,2);
});

test('duplicate submit during a request cannot create another request',async()=>{
 const reply=deferred();let sent=0;const {app}=setup('FlowHandover.vue',async(path,payload)=>{if(payload){sent++;return reply.promise}return detail()});
 await app.load();app.target.value='3';app.reason.value='接续';const first=app.submit();await app.submit();assert.equal(sent,1);reply.resolve({});await first;
});

test('waiting filter is sent with a reset page and not applied to reminder inbox',async()=>{
 const calls=[];const {app}=setup('FlowCenter.vue',async path=>{calls.push(path);return list([])});app.page.value=5;app.waitingHours.value='72';await app.filter();
 assert.equal(app.page.value,1);assert.match(calls[0],/waiting_hours=72/);app.view.value='received';await app.load();assert.ok(!calls[1].includes('waiting_hours'));
});

test('assignment change closes stale reminder even when stage and snapshot are unchanged',async()=>{
 const {app}=setup('FlowCenter.vue',async()=>list([{...flow(),assignment_version:1}]));app.prepare(flow());app.comment.value='旧处理人催办';await app.load();
 assert.equal(app.selected.value,null);assert.equal(app.comment.value,'');assert.match(app.notice.value,/流程已变化/);
});

test('handover completion refreshes the flow and clears prior reminder draft',async()=>{
 let calls=0;const {app}=setup('FlowCenter.vue',async()=>{calls++;return list([])});app.prepare(flow());app.comment.value='旧接收人';await app.transferred();
 assert.equal(calls,1);assert.equal(app.selected.value,null);assert.equal(app.comment.value,'');assert.match(app.notice.value,/转办已记录/);
});
