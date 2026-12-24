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
const target=()=>({kind:'document_void',id:'42',snapshot_hash:'fixed'});
const row=()=>({...target(),status:'APPROVAL',assignment_version:2,can_decide:true,can_approve:true,blockers:[],fixed_target:{section:'documents',id:'doc',iteration_id:'old'}});
function review(api,provided={}){return setup('VoidReview.vue',api,{},{target:target(),...provided})}

test('void review fetches the exact request and does not preconfirm approval',async()=>{
 const calls=[];const {app}=review(async path=>{calls.push(path);return row()});await app.load();
 assert.match(calls[0],/kind=document_void&id=42/);assert.equal(app.data.value.id,'42');assert.equal(app.confirmed.value,false);
});
test('mismatched request or snapshot clears all previous content',async()=>{
 for(const extra of [{id:'wrong'},{kind:'engineering_void'},{snapshot_hash:'changed'}]){
  const {app}=review(async()=>({...row(),...extra}));app.data.value=row();await app.load();assert.equal(app.data.value,null);assert.match(app.error.value,/不一致/);
 }
});
test('revoked permission clears the previous fixed review and decision text',async()=>{
 const {app}=review(async()=>{throw Error('权限失效')});app.data.value=row();app.comment.value='旧意见';app.confirmed.value=true;await app.load();
 assert.equal(app.data.value,null);assert.equal(app.comment.value,'');assert.equal(app.confirmed.value,false);
});
test('late response after a target switch cannot replace the new request',async()=>{
 const deferredReply=deferred();let n=0;const {app,props}=review(async()=>++n===1?deferredReply.promise:{...row(),id:'43'});
 const first=app.load();props.target={...target(),id:'43'};await app.load();deferredReply.resolve(row());await first;assert.equal(app.data.value.id,'43');
});
test('closing review discards late results and sensitive comment text',async()=>{
 const pending=deferred();const {app,unmount}=review(async()=>pending.promise);const load=app.load();app.comment.value='未提交意见';unmount();pending.resolve(row());await load;
 assert.equal(app.data.value,null);assert.equal(app.comment.value,'');
});
test('approval requires explicit confirmation and sends fixed source plus assignment version',async()=>{
 const calls=[];const {app}=review(async(path,payload)=>{if(payload)calls.push({path,payload});return row()});await app.load();app.comment.value='核对并停用';
 await app.decide(true);assert.equal(calls.length,0);app.confirmed.value=true;await app.decide(true);
 assert.equal(calls[0].path,'void-flows/decide');assert.equal(calls[0].payload.id,'42');assert.equal(calls[0].payload.snapshot_hash,'fixed');assert.equal(calls[0].payload.assignment_version,2);assert.equal(calls[0].payload.approve,true);
});
test('superseded formal revision allows rejection but never approval',async()=>{
 const calls=[];const {app}=review(async(path,payload)=>{if(payload)calls.push(payload);return {...row(),can_approve:false}});await app.load();app.comment.value='版本已更新';app.confirmed.value=true;
 await app.decide(true);assert.equal(calls.length,0);await app.decide(false);assert.equal(calls[0].approve,false);
});
test('decision conflict clears action controls until a fresh check',async()=>{
 const {app}=review(async(path,payload)=>{if(payload)throw Error('批准人已变化');return row()});await app.load();app.comment.value='旧表单';await app.decide(false);
 assert.equal(app.data.value,null);assert.equal(app.comment.value,'');assert.match(app.error.value,/刷新/);
});
test('late decision completion cannot reset a newly loading request',async()=>{
 const post=deferred(),next=deferred();const {app,props}=review(async(path,payload)=>payload?post.promise:props.target.id==='43'?next.promise:row());
 await app.load();app.comment.value='驳回';const decision=app.decide(false);props.target={...target(),id:'43'};const newer=app.load();post.resolve({});await decision;
 assert.equal(app.busy.value,true);next.resolve({...row(),id:'43'});await newer;assert.equal(app.data.value.id,'43');
});
test('fixed content action emits only the reviewed fixed iteration',async()=>{
 const {app,events}=review(async()=>row());await app.load();app.openTarget();assert.equal(events[0][0],'open');assert.equal(events[0][1].iteration_id,'old');
});
test('both void types route to dedicated fixed review and logout clears it',async()=>{
 const {app}=setup('App.vue',null);
 for(const kind of ['document_void','engineering_void']){await app.openTrackedFlow({...target(),kind});assert.equal(app.nav.value,'void-review');assert.equal(app.voidTarget.value.kind,kind)}
 app.resetWorkspace();assert.equal(app.voidTarget.value,null);
});
test('legacy workbench void task opens its precise fixed request',async()=>{
 const {app}=setup('App.vue',null);await app.openTask({void_request_id:42,snapshot_hash:'fixed',document_id:'doc'});
 assert.equal(app.nav.value,'void-review');assert.equal(app.voidTarget.value.id,'42');assert.equal(app.voidTarget.value.snapshot_hash,'fixed');
});
test('void transfer uses its endpoint and never silently selects a replacement',async()=>{
 const calls=[];const {app}=setup('FlowHandover.vue',async(path,payload)=>{calls.push({path,payload});return {...row(),stage:'APPROVAL',can_transfer:true,candidates:[{id:3}],history:[]}},{},{flow:row(),endpoint:'void-flows/handovers'});
 await app.load();assert.equal(app.target.value,'');app.target.value='3';app.reason.value='离岗接续';await app.submit();
 assert.equal(calls[1].path,'void-flows/handovers');assert.equal(calls[1].payload.kind,'document_void');assert.equal(calls[1].payload.assignment_version,2);
});
