// Synthetic Vue component state; no browser or live application traffic.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function setup(name,props){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name,import.meta.url),'utf8')).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'deadline-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],watchers=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:key=>key==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(_source,fn){watchers.push(fn)}}:key.endsWith('.vue')?{}:require(key),crypto,URLSearchParams,console});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,watchers,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=()=>({id:'distribution',can_set_deadline:true,deadline_stage:'RECEIVED',deadline_version:2,current_due_on:'2026-10-22'});
const editor=api=>setup('DistributionDeadlineEditor.vue',{api,row:row()});
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
test('editing fixes current stage and version and requires an explicit reason',async()=>{
 const calls=[];const {app,events}=editor(async(path,data)=>calls.push({path,data}));app.start();assert.equal(app.due.value,'2026-10-22');
 await app.save();assert.equal(calls.length,0);app.reason.value='文控确认';app.due.value='2026-10-24';await app.save();
 assert.equal(calls[0].path,'engineering/distributions/distribution/deadline');assert.equal(calls[0].data.expected_version,2);assert.equal(calls[0].data.stage,'RECEIVED');assert.equal(calls[0].data.due_on,'2026-10-24');assert.equal(events[0][0],'changed');
});
test('clearing a deadline sends null without modifying expiration or recipients',async()=>{
 let sent;const {app}=editor(async(_path,data)=>{sent=data});app.start();app.reason.value='改为另行通知';app.due.value='';await app.save();
 assert.equal(sent.due_on,null);assert.equal(sent.expires,undefined);assert.equal(sent.recipient_ids,undefined);
});
test('retry after lost response retains key and payload; edited request gets a fresh key',async()=>{
 const calls=[];const {app}=editor(async(_path,data)=>{calls.push(data);throw Error('response lost')});app.start();app.reason.value='安排签收';
 await app.save();await app.save();assert.equal(calls[0].key,calls[1].key);app.reason.value='新安排';await app.save();assert.notEqual(calls[1].key,calls[2].key);
});
test('duplicate clicks and users without permission cannot submit',async()=>{
 const later=deferred();let n=0;const view=editor(async()=>{n++;await later.promise});view.app.start();view.app.reason.value='确认';
 const pending=view.app.save();await view.app.save();assert.equal(n,1);later.resolve();await pending;
 view.props.row.can_set_deadline=false;view.app.start();await view.app.save();assert.equal(n,1);
});
test('updated stage invalidates an old edit and late result cannot refresh the new selection',async()=>{
 const later=deferred();const view=editor(()=>later.promise);view.app.start();view.app.reason.value='旧签收安排';const pending=view.app.save();
 view.props.row={...row(),deadline_stage:'RETURNED',deadline_version:3,current_due_on:null};view.watchers.forEach(fn=>fn());
 assert.equal(view.app.editing.value,false);assert.equal(view.app.reason.value,'');later.resolve();await pending;assert.equal(view.events.length,0);
 view.app.start();assert.equal(view.app.due.value,'');
});
test('closing the component discards any delayed success or error',async()=>{
 const later=deferred();const view=editor(async()=>{await later.promise;throw Error('late')});view.app.start();view.app.reason.value='确认';
 const pending=view.app.save();view.unmount();later.resolve();await pending;assert.equal(view.events.length,0);assert.equal(view.app.error.value,'');
});
test('overdue shortcut retains search relation and removes conflicting stage filters',async()=>{
 const calls=[];const view=setup('CollaborationView.vue',{user:{id:1,role:'controller'},api:async path=>{calls.push(path);return {items:[],total:0,page:1,pages:1,counts:{overdue:3}}}});
 view.app.distributionFilters.value={q:'查图',relation:'issued',state:'RECALLED',pending:'return',due:''};await view.app.distributionQuick('overdue');
 const params=new URLSearchParams(calls[0].split('?')[1]);assert.equal(params.get('due'),'overdue');assert.equal(params.get('state'),'');assert.equal(params.get('pending'),'');assert.equal(params.get('relation'),'issued');assert.equal(params.get('q'),'查图');
 await view.app.distributionQuick('EXPIRED');assert.equal(view.app.distributionFilters.value.due,'');
});
test('CSV uses applied deadline filter and is blocked after a deadline filter edit',async()=>{
 const calls=[];const view=setup('CollaborationView.vue',{user:{id:1,role:'controller'},api:async()=>({items:[{id:'one'}],total:1,page:1,pages:1,counts:{today:1}}),download:async path=>calls.push(path)});
 view.app.distributionFilters.value.due='today';await view.app.load();await view.app.exportDistributions('summary');assert.match(calls[0],/due=today/);
 view.app.distributionFilters.value.due='overdue';await view.app.exportDistributions('summary');assert.equal(calls.length,1);
});
