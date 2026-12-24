// Actual component state with synthetic API responses. No browser or live network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {resolve,promise}}
function setup(file,props,extra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8'),{filename:file}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'attribute-batch'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(source,fn){cleanup.push(vue.watch(source,fn))}}:name.endsWith('.vue')?{}:require(name),
  crypto,URL,URLSearchParams,FormData,Blob,console,...extra});
 props=vue.reactive(props);const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=()=>({document_id:'doc',iteration_id:'old',iteration:1,revision:'A',changed:true,differences:[]});
const options=()=>({items:[row()],template:{fields:[{key:'material',type:'text'},{key:'enabled',type:'boolean'}]}});
const review=()=>({batch_id:'batch',token:'signed',items:[row()],changed_count:1,unchanged_count:0});
const receipt=()=>({batch_id:'batch',updated:1,unchanged:0,items:[{document_id:'doc',iteration_id:'new',iteration:2,revision:'A',version:4}],replayed:false});
const defaultApi=async path=>path.endsWith('options')?options():path.endsWith('preview')?review():receipt();
function fixture(api=defaultApi){return setup('DocumentAttributeBatch.vue',{api,entries:[{document_id:'doc',iteration_id:'old'}],busy:false})}
async function ready(app){await app.open();app.modes.value.material='set';app.values.value.material='钢';app.reason.value='合成调整';await vue.nextTick();await app.preview()}

test('preview fixes exact selected iterations and only explicitly edited fields',async()=>{
 const calls=[];const {app}=fixture(async(path,data)=>{calls.push({path,data});return defaultApi(path)});await ready(app);
 assert.deepEqual(JSON.parse(JSON.stringify(calls[1].data)),{items:[{document_id:'doc',iteration_id:'old'}],changes:[{key:'material',mode:'set',value:'钢'}],reason:'合成调整'});
 assert.equal(app.canCommit.value,true);
});
test('missing reason unchanged fields and blank set values cannot request preview',async()=>{
 let calls=0;const {app}=fixture(async path=>{calls++;return defaultApi(path)});await app.open();await app.preview();app.reason.value='依据';await app.preview();app.modes.value.material='set';await app.preview();app.values.value.material='  ';await app.preview();assert.equal(calls,1);
});
test('clear and false boolean remain distinct explicit operations',async()=>{
 const calls=[];const {app}=fixture(async(path,data)=>{calls.push(data);return defaultApi(path)});await app.open();app.modes.value.material='clear';app.modes.value.enabled='set';app.values.value.enabled=false;app.reason.value='依据';await app.preview();
 assert.deepEqual(JSON.parse(JSON.stringify(calls[1].changes)),[{key:'material',mode:'clear',value:null},{key:'enabled',mode:'set',value:false}]);assert.equal(app.display(false),'否');
});
test('editing after preview immediately disables commit before watchers flush',async()=>{
 let commits=0;const {app}=fixture(async path=>{if(path.endsWith('commit'))commits++;return defaultApi(path)});await ready(app);app.values.value.material='铜';assert.equal(app.canCommit.value,false);await app.commit();assert.equal(commits,0);
});
test('selection changes discard old options and late preview responses',async()=>{
 const late=deferred();const {app,props}=fixture(async path=>path.endsWith('preview')?late.promise:options());await app.open();app.modes.value.material='set';app.values.value.material='钢';app.reason.value='依据';const waiting=app.preview();props.entries=[{document_id:'other',iteration_id:'other-head'}];await vue.nextTick();late.resolve(review());await waiting;assert.equal(app.ready.value,null);assert.equal(app.context.value,null);assert.equal(app.opened.value,false);
});
test('a mismatched response cannot authorize or report the selected batch',async()=>{
 const a=fixture(async()=>({...options(),items:[{...row(),document_id:'other'}]}));await a.app.open();assert.equal(a.app.context.value,null);
 const b=fixture(async path=>path.endsWith('preview')?{...review(),items:[{...row(),iteration_id:'wrong'}]}:options());await ready(b.app);assert.equal(b.app.ready.value,null);
 const c=fixture(async path=>path.endsWith('commit')?{...receipt(),batch_id:'other'}:defaultApi(path));await ready(c.app);await c.app.commit();assert.equal(c.events.length,0);assert.equal(c.app.canCommit.value,true);
});
test('lost response retries the same reviewed token and emits success once',async()=>{
 let attempts=0;const tokens=[];const {app,events}=fixture(async(path,data)=>{if(!path.endsWith('commit'))return defaultApi(path);tokens.push(data.token);if(++attempts===1)throw Error('network');return {...receipt(),replayed:true}});
 await ready(app);await app.commit();assert.equal(app.canCommit.value,true);await app.commit();assert.deepEqual(tokens,['signed','signed']);assert.equal(events.length,1);assert.equal(events[0][1].replayed,true);assert.equal(app.canCommit.value,false);
});
test('double clicks never submit the same pending batch twice',async()=>{
 const late=deferred();let n=0;const {app}=fixture(async path=>{if(path.endsWith('commit')){n++;return late.promise}return defaultApi(path)});await ready(app);const waiting=app.commit();await app.commit();assert.equal(n,1);late.resolve(receipt());await waiting;
});
test('closing a component discards late commit success and clears private metadata',async()=>{
 const late=deferred();const {app,events,unmount}=fixture(async path=>path.endsWith('commit')?late.promise:defaultApi(path));await ready(app);const waiting=app.commit();unmount();late.resolve(receipt());await waiting;assert.equal(events.length,0);assert.equal(app.context.value,null);assert.equal(app.ready.value,null);
});
test('parent busy state blocks new preview or commit',async()=>{
 let n=0;const {app,props}=fixture(async path=>{n++;return defaultApi(path)});await ready(app);props.busy=true;await app.commit();await app.preview();assert.equal(n,2);
});
test('successful parent integration replaces only changed draft selections',async()=>{
 const {app}=setup('App.vue',{}, {fetch:async()=>({ok:true,status:200,json:async()=>({items:[],total:0})})});
 app.basket.value=[{document_id:'doc',iteration_id:'old',version:'A.1'},{document_id:'untouched',iteration_id:'keep',version:'C.1'}];await app.attributesBatchSaved(receipt());
 assert.equal(app.basket.value[0].iteration_id,'new');assert.equal(app.basket.value[0].version,'A.2');assert.equal(app.basket.value[1].iteration_id,'keep');assert.match(app.message.value,/保存 1/);
});
