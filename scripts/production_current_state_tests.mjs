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
const current=()=>({document_id:'doc',available:true,preview_allowed:true,iteration_id:'A1',revision:'A'});
function guard(api,props={}){
 const timeouts=[],removed=[];
 const result=setup('ProductionDrawingGuard.vue',api,{window:{addEventListener(){},removeEventListener(type){removed.push(type)}},
  setTimeout(fn,ms){timeouts.push({fn,ms});return timeouts.length},clearTimeout(id){if(timeouts[id-1])timeouts[id-1].cleared=true}},
  {production:true,documentId:'doc',iterationId:'A1',...props});
 return {...result,timeouts,removed};
}

test('production content stays hidden until current release is confirmed',async()=>{
 const calls=[];const {app}=guard(async path=>{calls.push(path);return current()});assert.equal(app.visible.value,false);await app.check();
 assert.equal(app.visible.value,true);assert.equal(app.latest.value,'A');assert.equal(calls[0],'documents/doc/current-drawing');
});
test('unpublished newer work does not replace the confirmed formal drawing',async()=>{
 const {app}=guard(async()=>current());await app.check();await app.check();assert.equal(app.status.value,'current');assert.equal(app.latest.value,'A');
});
test('publication of a different iteration hides old content and clears related dialogs',async()=>{
 let changed=false;const {app,events}=guard(async()=>({...current(),iteration_id:changed?'B1':'A1',revision:changed?'B':'A'}));await app.check();changed=true;await app.check();
 assert.equal(app.visible.value,false);assert.equal(app.status.value,'outdated');assert.equal(app.latest.value,'B');assert.ok(events.some(e=>e[0]==='invalid'));
});
test('void or removal of formal release stops drawing display',async()=>{
 const {app}=guard(async()=>({...current(),available:false,iteration_id:null,revision:null}));await app.check();assert.equal(app.status.value,'blocked');assert.equal(app.visible.value,false);
});
test('preview permission revoke and mismatched document both stop display',async()=>{
 for(const override of [{preview_allowed:false},{document_id:'another'}]){const {app}=guard(async()=>({...current(),...override}));await app.check();assert.equal(app.visible.value,false);assert.equal(app.status.value,'blocked')}
});
test('failed version check clears an already confirmed drawing',async()=>{
 let fail=false;const {app}=guard(async()=>{if(fail)throw Error('offline');return current()});await app.check();fail=true;await app.check();assert.equal(app.visible.value,false);assert.match(app.message.value,/无法核对/);
});
test('timeout stops display and a late successful response cannot restore it',async()=>{
 const reply=deferred();const {app,timeouts}=guard(async()=>reply.promise);const checking=app.check();assert.equal(timeouts[0].ms,10000);timeouts[0].fn();
 assert.equal(app.status.value,'blocked');reply.resolve(current());await checking;assert.equal(app.visible.value,false);assert.match(app.message.value,/超时/);
});
test('hiding a tab unloads its drawing and returning rechecks before display',async()=>{
 let calls=0;const {app,document}=guard(async()=>{calls++;return current()});await app.check();document.visibilityState='hidden';app.wake();assert.equal(app.visible.value,false);await app.check();assert.equal(calls,1);
 document.visibilityState='visible';app.wake();await new Promise(resolve=>setImmediate(resolve));assert.equal(app.visible.value,true);assert.equal(calls,2);
});
test('late response from prior document cannot authorize a newly selected drawing',async()=>{
 const old=deferred();let calls=0;const {app,props}=guard(async()=>++calls===1?old.promise:{...current(),document_id:'next',iteration_id:'N1'});
 const first=app.check();props.documentId='next';props.iterationId='N1';app.wake();await new Promise(resolve=>setImmediate(resolve));assert.equal(app.visible.value,true);
 old.resolve({...current(),available:false});await first;assert.equal(app.status.value,'current');
});
test('fixed manufacturing references never auto-switch to the new drawing',async()=>{
 const {app,props,events}=guard(async()=>({...current(),iteration_id:'B1',revision:'B'}),{fixed:true,context:{attachment:'file',baseline:'batch'}});await app.check();
 assert.equal(props.iterationId,'A1');assert.equal(app.visible.value,false);assert.match(app.message.value,/文控/);assert.ok(!events.some(event=>event[0]==='refresh'));
});
test('research content bypasses the production-only view guard without polling',async()=>{
 let calls=0;const {app}=guard(async()=>{calls++;return current()},{production:false});assert.equal(app.visible.value,true);await app.check();assert.equal(calls,0);
});
test('routine successful recheck retains the mounted current drawing while awaiting status',async()=>{
 const later=deferred();let n=0;const {app}=guard(async()=>++n===1?current():later.promise);await app.check();const pending=app.check();assert.equal(app.visible.value,true);
 later.resolve(current());await pending;assert.equal(app.visible.value,true);
});
test('guard polling and focus listeners are removed on close and late replies discarded',async()=>{
 const reply=deferred();const {app,mounted,intervals,timeouts,removed,unmount}=guard(async()=>reply.promise);mounted.forEach(fn=>fn());assert.equal(intervals.length,1);unmount();reply.resolve(current());await new Promise(resolve=>setImmediate(resolve));
 assert.equal(app.visible.value,false);assert.equal(intervals[0],null);assert.equal(timeouts[0].cleared,true);assert.deepEqual(removed.sort(),['focus','online']);
});

test('production saved queries retain a formal-release basis in both UI and request',async()=>{
 const calls=[];const {app}=setup('App.vue',null,{fetch:async path=>{calls.push(path);return {ok:true,status:200,json:async()=>({items:[],total:0})}}});
 app.user.value={role:'production'};await app.applySavedSearch({basis:'active',q:'图号'});
 assert.equal(app.advanced.value.basis,'released');assert.match(calls[0],/basis=released/);
});

test('fixed preview checks the exact attachment baseline and rework without substituting them',async()=>{
 const context={attachment:'file',baseline:'batch',rework:'rework'};let path;
 const {app}=guard(async value=>{path=value;return {...current(),context}},{fixed:true,context});await app.check();
 assert.equal(app.visible.value,true);const query=new URLSearchParams(path.split('?')[1]);assert.deepEqual(Object.fromEntries(query),context);
});

test('an old server or a response for another CAD context cannot authorize display',async()=>{
 const context={attachment:'file',cad_task:'task'};
 for(const returned of [undefined,{...context,cad_task:'other'},{attachment:'file'},{...context,baseline:'unrequested'}]){
  const {app}=guard(async()=>({...current(),context:returned}),{context});await app.check();assert.equal(app.visible.value,false);assert.equal(app.status.value,'blocked');
 }
});

test('invalid manufacturing or CAD context hides content although root release is unchanged',async()=>{
 const context={attachment:'file',cad_task:'task'};let recalled=false;
 const {app,events}=guard(async()=>{if(recalled)throw Error('核验已撤回');return {...current(),context}},{context});
 await app.check();assert.equal(app.visible.value,true);recalled=true;await app.check();assert.equal(app.visible.value,false);assert.ok(events.some(e=>e[0]==='invalid'));
});

test('late approval of a prior context cannot reopen the newly selected denied context',async()=>{
 const old=deferred();let n=0;const firstContext={attachment:'file',baseline:'first'};
 const {app,props}=guard(async()=>{if(++n===1)return old.promise;throw Error('new batch denied')},{fixed:true,context:firstContext});
 const pending=app.check();props.context={attachment:'file',baseline:'second'};app.wake();await new Promise(resolve=>setImmediate(resolve));
 old.resolve({...current(),context:firstContext});await pending;assert.equal(app.visible.value,false);assert.equal(app.status.value,'blocked');
});

test('a fixed preview without a complete batch context is never displayed',async()=>{
 for(const context of [undefined,{attachment:'file'},{baseline:'batch'}]){
  let calls=0;const {app}=guard(async()=>{calls++;return current()},{fixed:true,context});await app.check();assert.equal(calls,0);assert.equal(app.visible.value,false);
 }
});

test('native CAD selection preserves exact task source and manufacturing context',async()=>{
 const first={id:'task1',configuration:'Default'},second={id:'task2',configuration:'Other'};
 const {app,props}=setup('NativeCadPreview.vue',async()=>({items:[first,second]}),{},
  {id:'source',baseline:'batch',rework:'rework',production:true,documentId:'doc',iterationId:'A1'});
 await app.load();assert.deepEqual({...app.previewContext.value},{attachment:'source',baseline:'batch',rework:'rework',cad_task:'task1'});
 app.selected.value='task2';assert.match(app.url.value,/cad-tasks\/task2\/preview\?baseline=batch&rework=rework/);
 assert.equal(app.previewContext.value.cad_task,'task2');props.id='other-source';await app.load();assert.equal(app.previewContext.value.attachment,'other-source');
});

test('native CAD refresh clears the old PDF immediately and stays empty on failure',async()=>{
 const later=deferred();let n=0;
 const {app}=setup('NativeCadPreview.vue',async()=>{if(++n===1)return {items:[{id:'task'}]};await later.promise;throw Error('withdrawn')},{},{id:'source'});
 await app.load();assert.ok(app.current.value);const pending=app.load();assert.equal(app.current.value,undefined);assert.equal(app.url.value,'');
 later.resolve();await pending;assert.equal(app.current.value,undefined);assert.equal(app.error.value,'withdrawn');
});
