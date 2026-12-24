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
const target=()=>({plan_id:'plan',iteration_id:'fixed',review_id:'review',source_hash:'sha'});
const plan=()=>({id:'plan',head_id:'latest',actions:[],windows:[],stops:[],iterations:[
 {id:'latest',content:{groups:[]},review:{id:'new-review',sha256:'new-sha'}},
 {id:'fixed',content:{groups:[]},review:{id:'review',sha256:'sha',release_id:'release'}}]});
const request=()=>({id:'rework',sha256:'rework-sha',manifest:{target:{iteration_id:'fixed'}}});

test('manufacturing handover uses its own endpoint and immutable payload',async()=>{
 const calls=[];const data={kind:'manufacturing',id:'review',stage:'REVIEW',snapshot_hash:'sha',assignment_version:2,can_transfer:true,candidates:[{id:3}],history:[]};
 const {app}=setup('FlowHandover.vue',async(path,payload)=>{calls.push({path,payload});return payload?{}:data},{},{endpoint:'manufacturing/handovers'});
 await app.load();app.target.value='3';app.reason.value='交接';await app.submit();
 assert.ok(calls[0].path.startsWith('manufacturing/handovers?'));assert.equal(calls[1].path,'manufacturing/handovers');
 assert.equal(calls[1].payload.snapshot_hash,'sha');assert.equal(calls[1].payload.assignment_version,2);
});

test('tracking navigation carries the exact manufacturing target and logout clears it',async()=>{
 const {app}=setup('App.vue',null);await app.openTrackedFlow({kind:'rework',manufacturing_target:{...target(),rework_id:'rework'}});
 assert.equal(app.nav.value,'manufacturing');assert.equal(app.manufacturingTarget.value.rework_id,'rework');
 app.resetWorkspace();assert.equal(app.manufacturingTarget.value,null);
});

test('fixed manufacturing task opens its original iteration instead of the latest',async()=>{
 const {app}=setup('ManufacturingView.vue',async()=>plan());await app.loadTarget(target());
 assert.equal(app.iterationId.value,'fixed');assert.equal(app.review.value.id,'review');
});

test('missing fixed iteration clears old content and does not fall back to head',async()=>{
 const {app}=setup('ManufacturingView.vue',async()=>({...plan(),iterations:[plan().iterations[0]]}));app.selected.value=plan();
 await assert.rejects(app.loadTarget(target()),/指定制造版本/);assert.equal(app.selected.value,null);
});

test('snapshot mismatch cannot open an unrelated manufacturing review',async()=>{
 const {app}=setup('ManufacturingView.vue',async()=>plan());await assert.rejects(app.loadTarget({...target(),source_hash:'other'}),/不一致/);
 assert.equal(app.selected.value,null);
});

test('precise rework navigation fetches and verifies its request',async()=>{
 const paths=[];const {app}=setup('ManufacturingView.vue',async path=>{paths.push(path);return path.includes('/reworks?')?{items:[request()]}:plan()});
 await app.loadTarget({plan_id:'plan',iteration_id:'fixed',rework_id:'rework',source_hash:'rework-sha'});
 assert.equal(app.focusedRework.value.id,'rework');assert.equal(app.iterationId.value,'fixed');assert.ok(paths.some(path=>path.includes('id=rework')));
});

test('missing or changed rework request never opens a different request',async()=>{
 const {app}=setup('ManufacturingView.vue',async path=>path.includes('/reworks?')?{items:[]}:plan());
 await assert.rejects(app.loadTarget({plan_id:'plan',iteration_id:'fixed',rework_id:'rework',source_hash:'rework-sha'}),/返工审批/);
 assert.equal(app.selected.value,null);assert.equal(app.focusedRework.value,null);
});

test('stop navigation validates the fixed release and places the request first',async()=>{
 const detail={...plan(),stops:[{id:'other'},{id:'stop',sha256:'stop-sha',release_id:'release'}]};
 const {app}=setup('ManufacturingView.vue',async()=>detail);await app.loadTarget({plan_id:'plan',iteration_id:'fixed',stop_id:'stop',source_hash:'stop-sha'});
 assert.equal(app.selected.value.stops[0].id,'stop');assert.equal(app.focusedStop.value,'stop');assert.equal(app.stopRelease.value,'release');
});

test('stop pointing at a different release cannot open as the requested fixed task',async()=>{
 const {app}=setup('ManufacturingView.vue',async()=>({...plan(),stops:[{id:'stop',sha256:'stop-sha',release_id:'other'}]}));
 await assert.rejects(app.loadTarget({plan_id:'plan',iteration_id:'fixed',stop_id:'stop',source_hash:'stop-sha'}),/撤销申请/);assert.equal(app.selected.value,null);
});

test('unmounted manufacturing navigation cannot restore late private content',async()=>{
 const reply=deferred();const {app,unmount}=setup('ManufacturingView.vue',()=>reply.promise);const pending=app.loadTarget(target());unmount();reply.resolve(plan());
 await assert.rejects(pending,/已关闭/);assert.equal(app.selected.value,null);assert.equal(app.focusedRework.value,null);
});

test('refresh cannot silently substitute a head after fixed-version access disappears',async()=>{
 const {app}=setup('ManufacturingView.vue',async path=>path.endsWith('/plans')?{items:[]}:{...plan(),iterations:[plan().iterations[0]]});
 app.selected.value=plan();app.iterationId.value='fixed';await assert.rejects(app.refresh(),/固定制造版本/);assert.equal(app.selected.value,null);
});

test('history resolves a precise older rework beyond its normal list window',async()=>{
 const calls=[];const {app}=setup('ManufacturingHistory.vue',async path=>{calls.push(path);return {items:path.includes('id=rework')?[request()]:[]}},
 {},{plan:plan(),users:[],initialRequest:request()});await app.load();assert.equal(app.requests.value[0].id,'rework');assert.ok(calls.some(path=>path.includes('id=rework')));
});

test('history clears old results when the exact rework is no longer authorized',async()=>{
 const {app}=setup('ManufacturingHistory.vue',async()=>({items:[]}),{},{plan:plan(),users:[],initialRequest:request()});
 app.requests.value=[request()];app.context.value={files:[{id:'private'}]};await assert.rejects(app.load(),/不可访问/);
 assert.equal(app.requests.value.length,0);assert.equal(app.context.value,null);
});

test('a slow history refresh cannot overwrite a later one',async()=>{
 const old=deferred();let calls=0;const {app}=setup('ManufacturingHistory.vue',async()=>++calls<=2?old.promise:{items:[{id:'fresh'}]}, {},{plan:plan(),users:[]});
 const first=app.load();await app.load();old.resolve({items:[{id:'old'}]});await first;assert.equal(app.requests.value[0].id,'fresh');
});
