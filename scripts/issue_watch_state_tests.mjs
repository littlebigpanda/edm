// Actual component setup with synthetic responses, no browser or network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
const row=(id='issue')=>({id,sequence:3,assignee:{id:2},watch:{issue_id:id,watching:false,watch_id:null,last_watch_id:7},actions:{comment:true}});
function setup(api){
 const descriptor=parse(readFileSync(new URL('../web/src/DrawingIssues.vue',import.meta.url),'utf8')).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-watch-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console});
 const app=module.exports.default.setup({api,user:{id:1,role:'engineer'}},{expose(){},emit(){}});
 app.selected.value=row();return {app,unmount(){cleanup.forEach(fn=>fn())}};
}
const enabled={issue_id:'issue',watching:true,watch_id:8,last_watch_id:8,after_sequence:3};
test('follow carries current subscription generation and preserves in-progress issue text',async()=>{
 const calls=[];const {app}=setup(async(path,data)=>{calls.push({path,data});return data?enabled:{items:[],total:0}});
 app.text.value='尚未提交的处理说明';await app.toggleWatch();assert.equal(calls[0].data.enabled,true);assert.equal(calls[0].data.last_watch_id,7);
 assert.ok(calls[0].data.key);assert.equal(app.selected.value.watch.watch_id,8);assert.equal(app.text.value,'尚未提交的处理说明');assert.equal(app.selected.value.sequence,3);
});
test('cancellation targets the exact current subscription',async()=>{
 let sent;const {app}=setup(async(path,data)=>{if(data){sent=data;return {issue_id:'issue',watching:false,watch_id:null,last_watch_id:8}}return {items:[],total:0}});
 app.selected.value.watch=enabled;await app.toggleWatch();assert.deepEqual({...sent},{enabled:false,watch_id:8});assert.equal(app.selected.value.watch.watching,false);
});
test('lost response retries the same operation key without assuming completion',async()=>{
 const sent=[];let fail=true;const {app}=setup(async(path,data)=>{if(data){sent.push({...data});if(fail)throw Error('response lost');return enabled}return {items:[],total:0}});
 await app.toggleWatch();assert.equal(app.watchRetry.value,true);assert.equal(app.selected.value.watch.watching,false);
 fail=false;await app.toggleWatch();assert.equal(sent[0].key,sent[1].key);assert.equal(app.watchRetry.value,false);assert.equal(app.selected.value.watch.watching,true);
});
test('cancelled retry response stays cancelled and does not issue another follow',async()=>{
 let count=0;const {app}=setup(async(path,data)=>{if(data){count++;return {issue_id:'issue',watching:false,watch_id:null,last_watch_id:8}}return {items:[],total:0}});
 await app.toggleWatch();assert.equal(count,1);assert.equal(app.selected.value.watch.watching,false);assert.equal(app.watchRetry.value,false);
});
test('late response cannot overwrite a different issue detail',async()=>{
 const reply=deferred();const {app}=setup(async(path,data)=>data?reply.promise:row('other'));
 const pending=app.toggleWatch();await app.open('other');reply.resolve(enabled);await pending;assert.equal(app.selected.value.id,'other');assert.equal(app.selected.value.watch.watching,false);
});
test('closed view discards late subscription responses',async()=>{
 const reply=deferred();const {app,unmount}=setup(()=>reply.promise);const pending=app.toggleWatch();unmount();reply.resolve(enabled);await pending;assert.equal(app.selected.value,null);
});
test('busy export and batch review prevent concurrent subscription changes',async()=>{
 let calls=0;const {app}=setup(async()=>{calls++;return enabled});
 app.busy.value=true;await app.toggleWatch();app.busy.value=false;app.exporting.value=true;await app.toggleWatch();app.exporting.value=false;app.batchOpen.value=true;await app.toggleWatch();assert.equal(calls,0);
});
test('watch list passes its scope to list and export and retains existing filter logic',async()=>{
 const calls=[];const {app}=setup(async path=>{calls.push(path);return {items:[],total:0,summary:{total:0}}});app.box.value='watched';await app.filter();
 assert.match(calls[0],/box=watched/);assert.equal(app.filtersDirty.value,false);assert.equal(app.page.value,1);
});
test('mismatched acknowledgement is not accepted and refreshing resets pending operation',async()=>{
 let good=false;const calls=[];const {app}=setup(async(path,data)=>{if(data){calls.push(data);return good?enabled:{...enabled,issue_id:'foreign'}}return row()});
 await app.toggleWatch();assert.equal(app.watchRetry.value,true);assert.equal(app.selected.value.watch.watching,false);
 await app.open('issue');good=true;await app.toggleWatch();assert.notEqual(calls[0].key,calls[1].key);assert.equal(app.watchRetry.value,false);
});
