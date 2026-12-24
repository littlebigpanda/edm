// Actual Vue setup logic, synthetic responses only; no browser or application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}}
function setup(filename,api,props={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8')).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-filter-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console});
 const app=module.exports.default.setup({api,user:{id:1,role:'engineer'},parameters:'box=watched&state=active&overdue=1',...props},{expose(){},emit(...args){events.push(args)}});
 return {app,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=(id='saved')=>({id,version:3,name:'我的逾期',parameters:{box:'watched',state:'active',overdue:'1',q:'',priority:'',assignee_id:'',created_from:'',created_to:''}});

test('saved filter is read freshly before applying and parent is unlocked first',async()=>{
 let requested;const {app,events}=setup('IssueSavedFilters.vue',async path=>{requested=path;return row()});await app.choose('saved');
 assert.equal(requested,'issue-filters/saved');assert.equal(app.selected.value.version,3);
 assert.deepEqual(events.map(event=>event[0]),['busy','busy','apply']);assert.equal(events[1][1],false);assert.equal(events[2][1].overdue,'1');
});
test('failed or mismatched saved filter response does not apply an unrestricted default',async()=>{
 for(const reply of [async()=>{throw Error('deleted')},async()=>row('other')]){
  const {app,events}=setup('IssueSavedFilters.vue',reply);await app.choose('saved');assert.equal(app.selected.value,null);assert.ok(!events.some(event=>event[0]==='apply'));
 }
});
test('lost create response retries the same identity and exact parameters',async()=>{
 const sent=[];let fail=true;const {app}=setup('IssueSavedFilters.vue',async(path,data)=>{sent.push({...data});if(fail)throw Error('lost');return {...row(data.id),name:data.name,parameters:data.parameters,version:1}});
 app.name.value='关注逾期';await app.save('create');fail=false;await app.save('create');assert.equal(sent[0].id,sent[1].id);assert.equal(sent[0].parameters.box,'watched');assert.equal(sent[0].parameters.overdue,'1');assert.equal(app.rows.value.length,1);
});
test('rename sends only name and expected version while update sends current conditions',async()=>{
 const sent=[];const {app}=setup('IssueSavedFilters.vue',async(path,data)=>{sent.push(data);return {...row(),version:data.version+1,name:data.name}});
 app.selected.value=row();app.name.value='改名';await app.save('rename');assert.equal(sent[0].version,3);assert.equal(sent[0].parameters,undefined);
 await app.save('update');assert.equal(sent[1].version,4);assert.equal(sent[1].parameters.overdue,'1');
});
test('conflict leaves the old selection unchanged and does not report success',async()=>{
 const {app}=setup('IssueSavedFilters.vue',async()=>{throw Error('其他页面已更新')});app.selected.value=row();app.name.value='改名';await app.save('rename');
 assert.equal(app.selected.value.version,3);assert.equal(app.notice.value,'');assert.match(app.error.value,/刷新/);
});
test('deletion requires explicit local confirmation and does not change the current query',async()=>{
 let calls=0;const {app,events}=setup('IssueSavedFilters.vue',async()=>{calls++;return {id:'saved',ok:true}});app.selected.value=row();app.rows.value=[row()];
 await app.save('delete');assert.equal(calls,0);app.confirmDelete.value=true;await app.save('delete');assert.equal(calls,1);assert.equal(app.rows.value.length,0);assert.ok(!events.some(event=>event[0]==='apply'));assert.match(app.notice.value,/当前查询条件保持/);
});
test('closed preference component discards late list and apply responses',async()=>{
 for(const operation of ['load','choose']){const later=deferred();const view=setup('IssueSavedFilters.vue',()=>later.promise);const pending=view.app[operation]('saved');view.unmount();later.resolve(operation==='load'?{items:[row()]}:row());await pending;
  assert.equal(view.app.rows.value.length,0);assert.equal(view.app.selected.value,null);assert.ok(!view.events.some(event=>event[0]==='apply'));
 }
});
test('applying saved filters clears stale hidden conditions and page selection before querying',async()=>{
 const calls=[];const {app}=setup('DrawingIssues.vue',async path=>{calls.push(path);return {items:[],total:0}});
 app.page.value=4;app.q.value='旧关键词';app.createdFrom.value='2026-01-01';app.assigneeFilter.value='9';app.batchRows.value=[{id:'old'}];app.text.value='未提交说明';
 await app.applySavedFilter({box:'watched',state:'',overdue:'1'});const params=new URLSearchParams(calls[0].split('?')[1]);
 assert.equal(params.get('box'),'watched');assert.equal(params.get('state'),'');assert.equal(params.get('q'),'');assert.equal(params.get('created_from'),'');assert.equal(params.get('assignee_id'),'');assert.equal(params.get('page'),'1');assert.equal(app.batchRows.value.length,0);assert.equal(app.text.value,'未提交说明');
});
test('quick filters use existing query semantics and reset previous dates and keywords',async()=>{
 for(const [kind,box,state,overdue] of [['assigned','assigned','active',''],['confirm','created','RESOLVED',''],['watched','watched','active','1']]){
  let path;const {app}=setup('DrawingIssues.vue',async p=>{path=p;return {items:[],total:0}});app.q.value='old';await app.quickFilter(kind);const params=new URLSearchParams(path.split('?')[1]);
  assert.equal(params.get('box'),box);assert.equal(params.get('state'),state);assert.equal(params.get('overdue'),overdue);assert.equal(params.get('q'),'');
 }
});
test('filter switching is blocked during batch review export or issue mutation',async()=>{
 for(const flag of ['batchOpen','exporting','busy','loading']){let calls=0;const {app}=setup('DrawingIssues.vue',async()=>{calls++;return {items:[]}});app[flag].value=true;await app.quickFilter('watched');assert.equal(calls,0);assert.equal(app.box.value,'assigned')}
});
test('explicit refresh ends an uncertain create attempt and permits a new deliberate creation',async()=>{
 const sent=[];const {app}=setup('IssueSavedFilters.vue',async(path,data)=>{if(!data)return {items:[]};sent.push(data.id);throw Error('uncertain')});
 app.name.value='筛选';await app.save('create');await app.load();app.name.value='筛选';await app.save('create');assert.notEqual(sent[0],sent[1]);
});
