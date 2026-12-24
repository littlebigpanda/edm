// Component state checks with synthetic images and APIs; no browser access.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const issue=()=>({id:'issue',sequence:4,actions:{comment:true},evidence:[]});
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(filename,props){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-evidence'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[],watchers=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(source,fn){watchers.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,File,Blob,FormData,URLSearchParams,console});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,watchers,unmount(){cleanup.forEach(fn=>fn())}};
}
function ready(api,extras={}){const props={issue:issue(),api,...extras};const ctx=setup('IssueEvidence.vue',props);ctx.app.file.value=new File(['synthetic image bytes'],'现场.png',{type:'image/png'});ctx.app.description.value='孔位现场照片';return {...ctx,props}}

test('upload sends exact issue sequence explanatory text and a single original file',async()=>{
 let path,data;const {app,events}=ready(async(p,d)=>{path=p;data=d;return {...issue(),sequence:5}});await app.submit('upload');
 assert.equal(path,'drawing-issues/issue/evidence');assert.equal(data.get('sequence'),'4');assert.equal(data.get('text'),'孔位现场照片');assert.equal(data.get('file').name,'现场.png');assert.ok(data.get('key'));
 assert.equal(app.file.value,null);assert.equal(app.description.value,'');assert.equal(events.find(e=>e[0]==='changed')[1].sequence,5);assert.deepEqual(events.filter(e=>e[0]==='busy').map(e=>e[1]),[true,false]);
});
test('duplicate click is blocked and a lost response retry keeps the idempotency key',async()=>{
 const later=deferred(),keys=[];const {app}=ready(async(_,data)=>{keys.push(data.get('key'));await later.promise;throw Error('lost response')});
 const first=app.submit('upload');await app.submit('upload');assert.equal(keys.length,1);later.resolve();await first;await app.submit('upload');assert.equal(keys.length,2);assert.equal(keys[0],keys[1]);assert.ok(app.file.value);assert.equal(app.busy.value,false);
});
test('changing upload explanation gets a new retry identity',async()=>{
 const keys=[];const {app}=ready(async(_,data)=>{keys.push(data.get('key'));throw Error('offline')});await app.submit('upload');app.description.value='更正后的图片说明';await app.submit('upload');assert.notEqual(keys[0],keys[1]);
});
test('withdrawal includes exact evidence id sequence and reason',async()=>{
 let path,data;const {app,events}=ready(async(p,d)=>{path=p;data=d;return {...issue(),sequence:5}});app.withdrawId.value='photo';app.withdrawReason.value='上传错误';app.preview.value='photo';await app.submit('withdraw');
 assert.equal(path,'drawing-issues/issue/evidence/photo/withdraw');assert.equal(data.sequence,4);assert.equal(data.text,'上传错误');assert.equal(app.preview.value,'');assert.ok(events.some(e=>e[0]==='changed'));
});
test('missing evidence reasons and disabled form do not send requests',async()=>{
 let calls=0;const {app,props}=ready(async()=>{calls++;return issue()});app.description.value=' ';await app.submit('upload');app.withdrawId.value='photo';await app.submit('withdraw');props.disabled=true;app.description.value='有效说明';await app.submit('upload');assert.equal(calls,0);
});
test('oversized and unsupported choices are cleared before submission',()=>{
 const {app}=ready(async()=>issue());app.choose({target:{files:[new File(['<svg/>'],'image.svg')]}});assert.equal(app.file.value,null);assert.match(app.error.value,/PNG/);
 app.choose({target:{files:[{name:'large.png',size:10*1024*1024+1}]}});assert.equal(app.file.value,null);assert.match(app.error.value,/10 MiB/);
});
test('a late upload cannot update a different problem or a closed component',async()=>{
 const later=deferred();const {app,props,events,watchers}=ready(()=>later.promise);const pending=app.submit('upload');props.issue={...issue(),id:'next'};watchers.forEach(fn=>fn());later.resolve({...issue(),sequence:5});await pending;
 assert.ok(!events.some(e=>e[0]==='changed'));assert.equal(app.file.value,null);
 const other=deferred(),closed=ready(()=>other.promise);const saving=closed.app.submit('upload');closed.unmount();other.resolve({...issue(),sequence:5});await saving;assert.ok(!closed.events.some(e=>e[0]==='changed'));assert.equal(closed.events.at(-1)[1],false);
});
test('denial or mismatched response clears the opened photo without claiming success',async()=>{
 for(const api of [async()=>{throw Error('permission changed')},async()=>({...issue(),id:'other'})]){const {app,events}=ready(api);app.preview.value='old';await app.submit('upload');assert.equal(app.preview.value,'');assert.ok(app.error.value);assert.ok(!events.some(e=>e[0]==='changed'))}
});
test('evidence changes update the current issue sequence and refresh the list only for that issue',async()=>{
 let calls=0;const {app}=setup('DrawingIssues.vue',{user:{role:'production'},api:async()=>{calls++;return {items:[],total:0}}});
 app.selected.value={...issue(),assignee:{id:2}};app.text.value='旧说明';await app.evidenceChanged({...issue(),id:'other',sequence:9,assignee:{id:3}});assert.equal(calls,0);
 await app.evidenceChanged({...issue(),sequence:5,assignee:{id:2},evidence:[{id:'photo'}]});assert.equal(calls,1);assert.equal(app.selected.value.sequence,5);assert.equal(app.selected.value.evidence[0].id,'photo');assert.equal(app.text.value,'');
});
