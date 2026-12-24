// Actual component logic, synthetic APIs; no browser or application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
function setup(file,props){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8'),{filename:file}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'batch-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[],watchers=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(source,fn){watchers.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,watchers,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=(id='one')=>({id,sequence:0,title:id,actions:{assign:true}});
const reviewed=()=>({batch_id:'batch',token:'signed-token',items:[{...row(),changed:true}],changed_count:1,unchanged_count:0});
const receipt=()=>({batch_id:'batch',updated:1,unchanged:0,items:[{id:'one',sequence:1}],replayed:false});
function fixture(api,items=[row()]){return setup('IssueBatchAssign.vue',{api,items})}
async function ready(app){await app.load();app.assignee.value='7';app.reason.value='合成调整';await app.preview()}

test('batch preview preserves selected sequences and explicit deadline modes',async()=>{
 const calls=[];const {app}=fixture(async(path,data)=>{calls.push({path,data});return path.endsWith('options')?{items:[row()],assignees:[]}:reviewed()});
 await app.load();app.assignee.value='7';app.dueMode.value='set';app.due.value='2026-12-01';app.reason.value='统一处理';await app.preview();
 const sent=calls[1].data;assert.deepEqual(JSON.parse(JSON.stringify(sent.items)),[{id:'one',sequence:0}]);assert.equal(sent.changes.due_date,'2026-12-01');assert.equal(app.canCommit.value,true);
 app.dueMode.value='clear';assert.equal(app.canCommit.value,false);await app.preview();assert.equal(calls[2].data.changes.due_date,null);
});
test('empty reason unchanged operation or missing set-date cannot request preview',async()=>{
 let calls=0;const {app}=fixture(async()=>{calls++;return {items:[row()],assignees:[]}});await app.load();await app.preview();
 app.reason.value='依据';await app.preview();app.dueMode.value='set';await app.preview();assert.equal(calls,1);
});
test('commit requires an unchanged reviewed request and sends only its signed token',async()=>{
 const calls=[];const {app}=fixture(async(path,data)=>{calls.push({path,data});return path.endsWith('options')?{items:[row()],assignees:[]}:path.endsWith('preview')?reviewed():receipt()});
 await ready(app);app.reason.value='changed';await app.commit();assert.equal(calls.length,2);await app.preview();await app.commit();
 assert.deepEqual(JSON.parse(JSON.stringify(calls.at(-1).data)),{token:'signed-token'});assert.equal(app.result.value.updated,1);assert.equal(app.canCommit.value,false);
});
test('lost response retries exact same token without issuing a new preview',async()=>{
 let tries=0;const tokens=[];const {app}=fixture(async(path,data)=>{if(path.endsWith('options'))return {items:[row()],assignees:[]};if(path.endsWith('preview'))return reviewed();tokens.push(data.token);if(++tries===1)throw Error('network');return {...receipt(),replayed:true}});
 await ready(app);await app.commit();assert.equal(app.canCommit.value,true);await app.commit();assert.deepEqual(tokens,['signed-token','signed-token']);assert.equal(app.result.value.replayed,true);
});
test('double clicks cannot send concurrent commits',async()=>{
 const later=deferred();let commits=0;const {app}=fixture(async path=>{if(path.endsWith('options'))return {items:[row()],assignees:[]};if(path.endsWith('preview'))return reviewed();commits++;return later.promise});
 await ready(app);const first=app.commit();await app.commit();assert.equal(commits,1);later.resolve(receipt());await first;
});
test('unrelated options preview or commit receipts never enable false success',async()=>{
 const bad=fixture(async()=>({items:[row('other')],assignees:[]}));await bad.app.load();assert.equal(bad.app.options.value,null);
 const {app}=fixture(async path=>path.endsWith('options')?{items:[row()],assignees:[]}:path.endsWith('preview')?reviewed():{...receipt(),batch_id:'other'});
 await ready(app);await app.commit();assert.equal(app.result.value,null);assert.match(app.error.value,/核对/);
});
test('late preview after editing or unmount cannot restore a confirmation',async()=>{
 const later=deferred();const {app,unmount}=fixture(async path=>path.endsWith('options')?{items:[row()],assignees:[]}:later.promise);
 await app.load();app.reason.value='合成';app.assignee.value='7';const pending=app.preview();app.dueMode.value='clear';later.resolve(reviewed());await pending;assert.equal(app.review.value,null);
 unmount();assert.equal(app.options.value,null);assert.equal(app.canCommit.value,false);
});
test('selection changes clear old options and preview before new request resolves',async()=>{
 const later=deferred();let n=0;const {app}=fixture(async path=>path.endsWith('preview')?reviewed():++n===1?{items:[row()],assignees:[]}:later.promise);
 await ready(app);const pending=app.load();assert.equal(app.options.value,null);assert.equal(app.review.value,null);later.resolve({items:[row()],assignees:[]});await pending;
});
test('page selection excludes readonly rows and cannot change during batch review',()=>{
 const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>({items:[],total:0})});
 app.appliedFilters.value=app.parameters().toString();app.rows.value=[row(),{...row('closed'),actions:{assign:false}}];app.selectBatchPage();assert.equal(app.batchRows.value.length,1);
 app.openBatch();assert.equal(app.batchOpen.value,true);app.toggleBatch(row());assert.equal(app.batchRows.value.length,1);
});
test('loading a new page immediately clears selection and batch details',async()=>{
 const later=deferred();const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:()=>later.promise});app.batchRows.value=[row()];app.batchOpen.value=true;
 const pending=app.load();assert.equal(app.batchRows.value.length,0);assert.equal(app.batchOpen.value,false);later.resolve({items:[],total:0});await pending;
});
test('unapplied filters and readonly rows cannot enter batch editing',()=>{
 const {app}=setup('DrawingIssues.vue',{user:{role:'production'},api:async()=>({})});app.rows.value=[row()];app.selectBatchPage();assert.equal(app.batchRows.value.length,0);
 app.appliedFilters.value=app.parameters().toString();app.toggleBatch({...row(),actions:{assign:false}});assert.equal(app.batchRows.value.length,0);
 app.toggleBatch(row());assert.equal(app.batchRows.value.length,1);app.q.value='new';app.openBatch();assert.equal(app.batchOpen.value,false);
});
