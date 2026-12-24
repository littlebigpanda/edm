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

const issue=()=>({id:'issue',sequence:3,assignee:{id:2},actions:{resolve:true,close:true},events:[]});
const candidate=()=>({issue_id:'issue',sequence:3,release:{release_id:'fixed-B',snapshot_sha256:'hash-B',revision:'B'}});
function ready(api){const result=setup('DrawingIssues.vue',{api,user:{id:2,role:'engineer'}});result.app.selected.value=issue();result.app.text.value='整改结果';return result}
test('resolution sends the explicitly selected fixed release and digest',async()=>{
 let sent;const {app}=ready(async(path,data)=>{if(path.endsWith('resolution-option'))return candidate();if(data){sent=data;return {...issue(),sequence:4}}return {items:[],total:0}});
 await app.loadBasis();await app.command('RESOLVE');assert.equal(sent.resolution.release_id,'fixed-B');assert.equal(sent.resolution.snapshot_sha256,'hash-B');assert.equal(sent.sequence,3);assert.equal(app.basis.value,null);
});
test('text-only resolution remains available and comments never attach a selected basis',async()=>{
 const calls=[];const {app}=ready(async(path,data)=>{if(path.endsWith('resolution-option'))return candidate();if(data){calls.push(data);return issue()}return {items:[],total:0}});
 await app.command('RESOLVE');assert.equal(calls[0].resolution,undefined);await app.loadBasis();await app.command('COMMENT');assert.equal(calls[1].resolution,undefined);
});
test('failed or pending basis lookup prevents accidentally sending a text-only resolution',async()=>{
 const later=deferred();let mutations=0;const {app}=ready(async(_,data)=>{if(data)mutations++;await later.promise;throw Error('changed')});
 const loading=app.loadBasis();await app.command('RESOLVE');assert.equal(mutations,0);later.resolve();await loading;await app.command('RESOLVE');assert.equal(mutations,0);assert.match(app.basisError.value,/changed/);
 app.resetBasis();assert.equal(app.basisRequested.value,false);
});
test('candidate belonging to a different problem or sequence is not accepted',async()=>{
 for(const change of [{issue_id:'other'},{sequence:4}]){const {app}=ready(async()=>({...candidate(),...change}));await app.loadBasis();assert.equal(app.basis.value,null);assert.match(app.basisError.value,/重新核对/)}
});
test('late basis results cannot survive another issue opening or component closure',async()=>{
 for(const close of [false,true]){const later=deferred();const result=ready(async path=>path.endsWith('resolution-option')?later.promise:{...issue(),id:'other'});const pending=result.app.loadBasis();
  if(close)result.unmount();else await result.app.open('other');later.resolve(candidate());await pending;assert.equal(result.app.basis.value,null);assert.equal(result.app.basisRequested.value,false);
 }
});
test('a changed issue sequence from image evidence clears the chosen basis',async()=>{
 const {app}=ready(async path=>path.endsWith('resolution-option')?candidate():{items:[],total:0});await app.loadBasis();await app.evidenceChanged({...issue(),sequence:4});
 assert.equal(app.selected.value.sequence,4);assert.equal(app.basis.value,null);assert.equal(app.basisRequested.value,false);
});
test('invalidated resolution basis blocks closing but allows reopening',async()=>{
 const sent=[];const {app}=ready(async(_,data)=>{if(data){sent.push(data);return issue()}return {items:[],total:0}});
 app.selected.value.resolution_needs_update=true;await app.command('CLOSE');assert.equal(sent.length,0);await app.command('REOPEN');assert.equal(sent[0].action,'REOPEN');
});
test('reference navigation uses the fixed iteration and cannot open an unavailable historical file',()=>{
 const {app,events}=ready(async()=>issue());const entry={resolution:{document_id:'doc',iteration_id:'fixed-B',can_open:false}};
 app.openBasis(entry);assert.equal(events.length,0);entry.resolution.can_open=true;app.openBasis(entry);assert.equal(events[0][0],'document');assert.equal(events[0][1].iteration_id,'fixed-B');
});
test('permission failure clears detail and prevents a pending detail response from restoring it',async()=>{
 const later=deferred();const {app}=ready(async path=>path.includes('?')?Promise.reject(Error('revoked')):later.promise);
 const pending=app.open('issue');await app.load();later.resolve(issue());await pending;assert.equal(app.selected.value,null);assert.equal(app.basis.value,null);
});

