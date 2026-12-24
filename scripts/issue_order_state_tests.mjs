// Component behavior with synthetic responses; no browser, DOM or network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
function setup(api,props={},file='DrawingIssues.vue'){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8')).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-order'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console});
 const app=module.exports.default.setup({api,user:{id:1,role:'engineer'},...props},{expose(){},emit(){}});
 return {app,unmount(){cleanup.forEach(fn=>fn())}};
}
const result=id=>({items:[{id}],total:1,summary:{total:1}});

test('changing order invalidates previous results until query is applied and exported consistently',async()=>{
 const calls=[],exports=[];const {app}=setup(async path=>{calls.push(path);return result('row')},{download:async path=>exports.push(path)});
 await app.load();app.page.value=4;app.batchRows.value=[{id:'old'}];app.sort.value='due_asc';assert.equal(app.filtersDirty.value,true);await app.exportReport();assert.equal(exports.length,0);
 await app.filter();assert.equal(app.page.value,1);assert.equal(app.batchRows.value.length,0);await app.exportReport();assert.match(calls.at(-1),/sort=due_asc/);assert.match(exports[0],/sort=due_asc/);assert.ok(!exports[0].includes('page='));
});

test('deadline range and overdue switches clear one another before requests',async()=>{
 const calls=[];const {app}=setup(async path=>{calls.push(path);return result('row')});app.overdue.value=true;app.dueWindow.value='today';await app.deadlineFilter();
 let params=new URLSearchParams(calls.at(-1).split('?')[1]);assert.equal(params.get('overdue'),'');assert.equal(params.get('due_window'),'today');
 app.overdue.value=true;await app.overdueFilter();params=new URLSearchParams(calls.at(-1).split('?')[1]);assert.equal(params.get('overdue'),'1');assert.equal(params.get('due_window'),'');
});

test('deadline overview drilldown retains owner search and scope but resets state page and selection',async()=>{
 let path;const {app}=setup(async value=>{path=value;return result('row')});app.box.value='watched';app.q.value='安装孔';app.assigneeFilter.value='12';app.state.value='CLOSED';app.page.value=3;app.batchRows.value=[{id:'old'}];app.text.value='正在编写的回复';
 await app.deadlineQuick('next7');const params=new URLSearchParams(path.split('?')[1]);
 for(const [key,value] of Object.entries({box:'watched',q:'安装孔',assignee_id:'12',state:'active',page:'1',sort:'due_asc',due_window:'next7',overdue:''}))assert.equal(params.get(key),value);
 assert.equal(app.batchRows.value.length,0);assert.equal(app.text.value,'正在编写的回复');
});

test('saved order and dynamic deadline are reapplied and legacy preferences reset both defaults',async()=>{
 const {app}=setup(async()=>result('row'));await app.applySavedFilter({box:'created',sort:'priority',due_window:'no_due'});
 assert.equal(app.sort.value,'priority');assert.equal(app.dueWindow.value,'no_due');
 await app.applySavedFilter({box:'watched',overdue:'1'});assert.equal(app.sort.value,'newest');assert.equal(app.dueWindow.value,'');assert.equal(app.overdue.value,true);
});

test('quick filters clear stale order and deadline windows',async()=>{
 const {app}=setup(async()=>result('row'));app.sort.value='updated_asc';app.dueWindow.value='today';await app.quickFilter('watched');
 assert.equal(app.sort.value,'newest');assert.equal(app.dueWindow.value,'');assert.equal(app.overdue.value,true);
});

test('late result for a former sort cannot replace current ordered rows',async()=>{
 const first=deferred();let calls=0;const {app}=setup(async()=>++calls===1?first.promise:result('ordered'));
 const pending=app.load();app.sort.value='updated_desc';await app.filter();first.resolve(result('obsolete'));await pending;
 assert.equal(app.rows.value[0].id,'ordered');assert.match(app.appliedFilters.value,/sort=updated_desc/);
});

test('sort and deadline are saved together with explicit personal filter update',async()=>{
 let sent;const {app}=setup(async(path,data)=>{sent=data;return {id:data.id,version:2,name:data.name,parameters:data.parameters}},
 {parameters:'box=assigned&state=active&sort=priority&due_window=next7'},'IssueSavedFilters.vue');
 app.selected.value={id:'saved',version:1};app.name.value='本周先处理';await app.save('update');assert.equal(sent.parameters.sort,'priority');assert.equal(sent.parameters.due_window,'next7');assert.equal(sent.version,1);
});

test('deadline drilldown cannot disturb in-flight edits exports or batch confirmation',async()=>{
 for(const key of ['busy','exporting','batchOpen']){
  let calls=0;const {app}=setup(async()=>{calls++;return result('row')});app[key].value=true;await app.deadlineQuick('today');await app.deadlineFilter();await app.overdueFilter();assert.equal(calls,0);assert.equal(app.state.value,'active');assert.equal(app.dueWindow.value,'');
 }
});
