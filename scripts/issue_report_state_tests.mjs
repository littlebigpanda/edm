// Component logic with synthetic API responses. No browser or application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(file,props,globals={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8'),{filename:file}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
  crypto,URLSearchParams,FormData,Blob,console,...globals});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,unmount(){cleanup.forEach(fn=>fn())}};
}

const payload=(total=27)=>({items:[{id:'row'}],total,summary:{total,OPEN:total,overdue:1,assignees:[{id:2,name:'设计员',active:total}]}});
test('overview comes from the same filtered response and covers all pages',async()=>{
 let path;const {app}=setup('DrawingIssues.vue',{user:{role:'production'},api:async value=>{path=value;return payload()}});
 app.page.value=2;app.q.value='孔位';app.createdFrom.value='2026-10-01';await app.load();
 assert.match(path,/page=2/);assert.match(path,/created_from=2026-10-01/);assert.equal(app.summary.value.total,27);assert.equal(app.rows.value.length,1);assert.equal(app.filtersDirty.value,false);
});
test('changed filters prevent exporting a report for an unreviewed scope',async()=>{
 let exports=0;const {app}=setup('DrawingIssues.vue',{user:{role:'production'},api:async()=>payload(),download:async()=>{exports++}});
 await app.load();app.q.value='new';assert.equal(app.filtersDirty.value,true);await app.exportReport();assert.equal(exports,0);
 await app.filter();await app.exportReport();assert.equal(exports,1);
});
test('export uses the exact filters and all pages, with duplicate clicks blocked',async()=>{
 const later=deferred();const calls=[];const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>payload(),download:async(...args)=>{calls.push(args);await later.promise}});
 app.page.value=3;app.assigneeFilter.value='2';app.overdue.value=true;await app.load();const pending=app.exportReport();await app.exportReport();
 assert.equal(calls.length,1);assert.match(calls[0][0],/assignee_id=2/);assert.match(calls[0][0],/overdue=1/);assert.ok(!calls[0][0].includes('page='));
 later.resolve();await pending;assert.equal(app.exporting.value,false);
});
test('assignee drilldown retains the scope and resets pagination',async()=>{
 let path;const {app}=setup('DrawingIssues.vue',{user:{role:'production'},api:async value=>{path=value;return payload(1)}});
 app.page.value=4;await app.selectAssignee('2');assert.equal(app.page.value,1);assert.match(path,/box=created/);assert.match(path,/assignee_id=2/);
 await app.selectAssignee('');assert.equal(app.assigneeFilter.value,'');
});
test('reloading immediately removes old counts and failure clears private details',async()=>{
 const later=deferred();const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>{await later.promise;throw Error('denied')}});
 app.summary.value=payload().summary;app.total.value=27;app.selected.value={title:'private'};
 const pending=app.load();assert.equal(app.summary.value,null);assert.equal(app.total.value,0);later.resolve();await pending;
 assert.equal(app.selected.value,null);assert.equal(app.rows.value.length,0);
});
test('late aggregate results cannot replace a newer filter or closed component',async()=>{
 const old=deferred();let calls=0;const {app,unmount}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>++calls===1?old.promise:payload(1)});
 const pending=app.load();app.q.value='next';await app.filter();old.resolve(payload(50));await pending;assert.equal(app.summary.value.total,1);
 unmount();assert.equal(app.summary.value,null);assert.equal(app.rows.value.length,0);
});
test('failed export reports the server reason and does not leave the button locked',async()=>{
 const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>payload(),download:async()=>{throw Error('生成期间权限变化')}});
 await app.load();await app.exportReport();assert.match(app.error.value,/权限变化/);assert.equal(app.exporting.value,false);
});
