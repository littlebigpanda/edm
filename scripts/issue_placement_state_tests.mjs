// Component logic only, with synthetic responses; no browser/PDF.js rendering.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {promise,resolve}}
function setup(file,props,globals={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8'),{filename:file}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'placement-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[],mounted=[],timers=[],deadlines=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
  crypto,URLSearchParams,FormData,Blob,AbortController,console,document,window:{addEventListener(){},removeEventListener(){}},
  setInterval(fn){timers.push(fn);return timers.length},clearInterval(id){timers[id-1]=null},setTimeout(fn){deadlines.push(fn);return deadlines.length},clearTimeout(id){deadlines[id-1]=null},...globals});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,mounted,timers,deadlines,document,unmount(){cleanup.forEach(fn=>fn())}};
}
const options=()=>({document_id:'doc',iteration_id:'formal',release_id:'release',default_assignee_id:2,
 pdf_files:[{id:'pdfA',path:'a.pdf',sha256:'hashA'},{id:'pdfB',path:'b.pdf',sha256:'hashB'}]});
function report(api){return setup('DrawingIssueReport.vue',{id:'doc',iterationId:'formal',api})}
const located=()=>({issue_id:'issue',document_id:'doc',placement:{attachment_id:'pdfA',can_open:true,page:3,x:.25,y:.75},preview_url:'/api/files/pdfA/preview'});

test('report binds selected PDF hash and point with its formal release',async()=>{
 let sent;const {app}=report(async(_,data)=>{if(data){sent=data;return {id:'issue'}}return options()});await app.load();
 app.locating.value=true;app.choosePdf('pdfB');app.locate({page:2,x:.25,y:.75});await app.submit();
 assert.equal(sent.release_id,'release');assert.deepEqual({...sent.placement},{attachment_id:'pdfB',sha256:'hashB',page:2,x:.25,y:.75});
});
test('requested but incomplete placement cannot accidentally become a text-only submission',async()=>{
 let writes=0;const {app}=report(async(_,data)=>{if(data)writes++;return options()});await app.load();app.locating.value=true;
 await app.submit();assert.equal(writes,0);app.choosePdf('pdfA');await app.submit();assert.equal(writes,0);assert.match(app.error.value,/标记/);
});
test('changing PDF clears the prior position and cancelling explicitly removes placement',async()=>{
 let sent;const {app}=report(async(_,data)=>{if(data){sent=data;return {id:'issue'}}return options()});await app.load();app.locating.value=true;app.choosePdf('pdfA');app.locate({page:2,x:.1,y:.2});
 app.choosePdf('pdfB');assert.equal(app.point.value,null);app.resetLocation();await app.submit();assert.equal(sent.placement,undefined);
});
test('refreshing report context clears previous attachment and point',async()=>{
 const {app}=report(async()=>options());await app.load();app.locating.value=true;app.choosePdf('pdfA');app.locate({page:2,x:.1,y:.2});await app.load();
 assert.equal(app.point.value,null);assert.equal(app.locating.value,false);assert.equal(app.pdfId.value,'');
});
test('busy report ignores attempts to move the pin during submission',async()=>{
 const {app}=report(async()=>options());await app.load();app.locating.value=true;app.choosePdf('pdfA');app.busy.value=true;app.locate({page:2,x:.1,y:.2});assert.equal(app.point.value,null);
});
test('location viewer stays hidden until exact authorized issue has been checked',async()=>{
 const {app}=setup('IssuePlacementView.vue',{issueId:'issue',api:async()=>located()});assert.equal(app.ready.value,false);await app.check();assert.equal(app.ready.value,true);assert.equal(app.detail.value.placement.page,3);
 for(const value of [{...located(),issue_id:'other'},{...located(),placement:{...located().placement,can_open:false}}]){
  const h=setup('IssuePlacementView.vue',{issueId:'issue',api:async()=>value});await h.app.check();assert.equal(h.app.ready.value,false);
 }
});
test('revocation or version denial clears the visible location PDF on recheck',async()=>{
 let denied=false;const {app}=setup('IssuePlacementView.vue',{issueId:'issue',api:async()=>{if(denied)throw Error('denied');return located()}});
 await app.check();denied=true;await app.check();assert.equal(app.ready.value,false);assert.equal(app.detail.value,null);
});
test('hiding the tab hides the PDF before checking permissions when shown again',async()=>{
 let calls=0;const h=setup('IssuePlacementView.vue',{issueId:'issue',api:async()=>{calls++;return located()}});await h.app.check();h.document.visibilityState='hidden';h.app.wake();assert.equal(h.app.ready.value,false);assert.equal(calls,1);
 h.document.visibilityState='visible';h.app.wake();await new Promise(r=>setImmediate(r));assert.equal(h.app.ready.value,true);assert.equal(calls,2);
});
test('timeout and late response cannot restore a hidden location',async()=>{
 const later=deferred();const h=setup('IssuePlacementView.vue',{issueId:'issue',api:()=>later.promise});const pending=h.app.check();h.deadlines[0]();later.resolve(located());await pending;
 assert.equal(h.app.ready.value,false);assert.match(h.app.error.value,/超时/);
});
test('closed viewer discards late replies and releases polling',async()=>{
 const later=deferred();const h=setup('IssuePlacementView.vue',{issueId:'issue',api:()=>later.promise});h.mounted.forEach(fn=>fn());h.unmount();later.resolve(located());await new Promise(r=>setImmediate(r));
 assert.equal(h.app.ready.value,false);assert.equal(h.app.detail.value,null);assert.equal(h.timers[0],null);
});
