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
test('PDF export binds the selected issue and current sequence independently of list filters',async()=>{
 const calls=[];const {app}=setup(async()=>({}),{download:async(...args)=>calls.push(args)});
 app.selected.value={id:'fixed',sequence:7,can_export_report:true};app.q.value='unapplied list change';await app.exportDetail();
 assert.equal(calls[0][0],'drawing-issues/fixed/report?sequence=7');assert.equal(calls[0][1],'issue-fixed.pdf');assert.equal(app.exporting.value,false);
});
test('PDF export requires a permitted detail and download capability',async()=>{
 let calls=0;const {app}=setup(async()=>({}),{download:async()=>calls++});
 for(const selected of [null,{id:'i',sequence:0},{id:'i',sequence:0,can_export_report:false}]){app.selected.value=selected;await app.exportDetail()}
 assert.equal(calls,0);
});
test('export blocks duplicate clicks and captures the original target',async()=>{
 const pending=deferred(),calls=[];const {app}=setup(async()=>({}),{download:async path=>{calls.push(path);await pending.promise}});
 app.selected.value={id:'first',sequence:0,can_export_report:true};const first=app.exportDetail();assert.equal(app.exporting.value,true);
 app.selected.value={id:'second',sequence:2,can_export_report:true};await app.exportDetail();assert.equal(calls.length,1);assert.match(calls[0],/first\/report\?sequence=0$/);
 pending.resolve();await first;assert.equal(app.exporting.value,false);
});
test('report failure is visible and leaves the issue evidence and edit text unchanged',async()=>{
 const {app}=setup(async()=>({}),{download:async()=>{throw Error('处理序号已变化')}});
 const row={id:'i',sequence:4,can_export_report:true,events:[{text:'fixed evidence'}]};app.selected.value=row;app.text.value='unsaved explanation';await app.exportDetail();
 assert.equal(app.error.value,'处理序号已变化');assert.equal(app.text.value,'unsaved explanation');assert.equal(app.selected.value.events[0].text,'fixed evidence');assert.equal(app.exporting.value,false);
});
test('late error after closing the detail cannot contaminate the next issue',async()=>{
 const pending=deferred();const {app}=setup(async()=>({}),{download:async()=>{await pending.promise;throw Error('old issue error')}});
 app.selected.value={id:'i',sequence:0,can_export_report:true};const running=app.exportDetail();app.close();app.selected.value={id:'next',sequence:1,can_export_report:true};pending.resolve();await running;
 assert.equal(app.error.value,'');assert.equal(app.selected.value.id,'next');
});
test('busy batch edit and pending list loads cannot start a PDF export',async()=>{
 let calls=0;const {app}=setup(async()=>({}),{download:async()=>calls++});app.selected.value={id:'i',sequence:0,can_export_report:true};
 for(const key of ['busy','loading','batchOpen']){app[key].value=true;await app.exportDetail();app[key].value=false}assert.equal(calls,0);
});
