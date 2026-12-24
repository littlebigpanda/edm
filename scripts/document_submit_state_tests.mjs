// Actual component state with synthetic API responses. No browser or live network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
import {compileVueComponent} from './vue_component_build.mjs';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {resolve,promise}}
function setup(file,props,extra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8'),{filename:file}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'submit-batch'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(source,fn){cleanup.push(vue.watch(source,fn))}}:name.endsWith('.vue')?{}:require(name),
  crypto,URL,URLSearchParams,FormData,Blob,console,...extra});
 props=vue.reactive(props);const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=()=>({document_id:'doc',iteration_id:'head',snapshot_sha256:'sha',revision:'A',iteration:1,workflow:{version:'flow'},file_count:2,files:[]});
const options=()=>({items:[row()],reviewers:[{id:2,name:'审核人'}],approvers:[{id:3,name:'批准人'}]});
const review=()=>({batch_id:'batch',token:'signed',items:[row()],reviewer:{id:2,name:'审核人'},approver:{id:3,name:'批准人'}});
const receipt=()=>({batch_id:'batch',submitted:1,items:[{...row(),approval_id:4,snapshot_id:'snap'}],replayed:false});
const api=async path=>path.endsWith('options')?options():path.endsWith('preview')?review():receipt();
function fixture(fn=api){return setup('DocumentSubmitBatch.vue',{api:fn,entries:[{document_id:'doc',iteration_id:'head'}],busy:false})}
async function ready(app){await app.open();app.reviewer.value='2';app.approver.value='3';app.reason.value='送审依据';await vue.nextTick();await app.preview()}

test('batch preview submits exact selected drafts with explicitly selected people',async()=>{
 const calls=[];const {app}=fixture(async(path,data)=>{calls.push(data);return api(path)});await ready(app);
 assert.deepEqual(JSON.parse(JSON.stringify(calls[1])),{items:[{document_id:'doc',iteration_id:'head'}],reviewer_id:2,approver_id:3,reason:'送审依据'});assert.equal(app.canCommit.value,true);
});
test('missing people reason or identical reviewer and approver never trigger preview',async()=>{
 let calls=0;const {app}=fixture(async path=>{calls++;return api(path)});await app.open();await app.preview();app.reviewer.value='2';app.approver.value='2';app.reason.value='依据';await app.preview();assert.equal(calls,1);
});
test('editing the reviewed choices immediately disables commit before watcher flush',async()=>{
 let commits=0;const {app}=fixture(async path=>{if(path.endsWith('commit'))commits++;return api(path)});await ready(app);app.reason.value='修改后的说明';assert.equal(app.canCommit.value,false);await app.commit();assert.equal(commits,0);
});
test('selection changes clear old context and ignore late previews',async()=>{
 const later=deferred();const {app,props}=fixture(async path=>path.endsWith('preview')?later.promise:api(path));await app.open();app.reviewer.value='2';app.approver.value='3';app.reason.value='依据';const waiting=app.preview();
 props.entries=[{document_id:'other',iteration_id:'other-head'}];await vue.nextTick();later.resolve(review());await waiting;assert.equal(app.ready.value,null);assert.equal(app.context.value,null);
});
test('mismatched draft or participants cannot authorize submission',async()=>{
 for(const value of [{...review(),items:[{...row(),iteration_id:'new'}]},{...review(),approver:{id:7}}]){
  const {app}=fixture(async path=>path.endsWith('preview')?value:api(path));await ready(app);assert.equal(app.ready.value,null);assert.equal(app.canCommit.value,false);
 }
});
test('duplicate documents in an options response are rejected',async()=>{
 const {app}=fixture(async()=>({...options(),items:[row(),row()]}));await app.open();assert.equal(app.context.value,null);
});
test('lost response retries exactly the same token and reports the idempotent receipt once',async()=>{
 const tokens=[];let tries=0;const {app,events}=fixture(async(path,data)=>{if(!path.endsWith('commit'))return api(path);tokens.push(data.token);if(++tries===1)throw Error('network');return {...receipt(),replayed:true}});
 await ready(app);await app.commit();assert.equal(app.canCommit.value,true);await app.commit();assert.deepEqual(tokens,['signed','signed']);assert.equal(events.length,1);assert.equal(events[0][0],'submitted');assert.equal(app.canCommit.value,false);
});
test('double click and late result after closing never produce duplicate success',async()=>{
 const later=deferred();let calls=0;const {app,events,unmount}=fixture(async path=>{if(path.endsWith('commit')){calls++;return later.promise}return api(path)});
 await ready(app);const waiting=app.commit();await app.commit();assert.equal(calls,1);unmount();later.resolve(receipt());await waiting;assert.equal(events.length,0);
});
test('wrong receipt snapshot cannot claim success and retains safe retry',async()=>{
 const {app,events}=fixture(async path=>path.endsWith('commit')?{...receipt(),items:[{...receipt().items[0],snapshot_sha256:'wrong'}]}:api(path));
 await ready(app);await app.commit();assert.equal(events.length,0);assert.equal(app.canCommit.value,true);
});
test('failed options clear previous private titles and a pending operation respects parent busy state',async()=>{
 let failed=false;const {app,props}=fixture(async path=>{if(failed)throw Error('denied');return api(path)});await app.open();failed=true;await app.open();assert.equal(app.context.value,null);
 props.busy=true;await app.open();assert.equal(app.context.value,null);
});
test('approval tracking action selects the real started-flow view',async()=>{
 const {app}=setup('App.vue',{}, {fetch:async()=>({ok:true,status:200,json:async()=>({items:[],total:0})})});
 app.openSubmittedFlows();assert.equal(app.trackingView.value,'started');assert.equal(app.nav.value,'tracking');
});
test('production SSR disables an oversized selection and never starts submission on render',async()=>{
 const source=readFileSync(new URL('../web/src/DocumentSubmitBatch.vue',import.meta.url),'utf8');
 const built=compileVueComponent(source,process.cwd()+'/web/src/DocumentSubmitBatch.vue',process.cwd());
 const compiled=ts.transpileModule(built.code,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(compiled,{module,exports:module.exports,require});let calls=0;
 const html=await renderToString(createSSRApp(module.exports.default,{api:async()=>{calls++},entries:Array.from({length:26},(_,n)=>({document_id:'d'+n,iteration_id:'i'+n}))}));
 assert.match(html,/<button[^>]*disabled[^>]*>送审已选 26 份图纸/);assert.ok(html.includes('配套物料 / BOM'));assert.equal(calls,0);assert.ok(html.includes(built.scopeId));
});
