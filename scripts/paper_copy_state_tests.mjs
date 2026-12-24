import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const descriptor=parse(readFileSync(new URL('../web/src/PaperCopies.vue',import.meta.url),'utf8')).descriptor;
const script=ts.transpileModule(compileScript(descriptor,{id:'paper-test'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function setup(api,extra={}){
 const props=vue.reactive({api,user:{id:2,role:'controller'},row:{id:'d'},epoch:0,...extra}),module={exports:{}},events=[],clean=[];
 vm.runInNewContext(script,{module,exports:module.exports,require:n=>n==='vue'?{...vue,onBeforeUnmount(f){clean.push(f)}}:require(n),URLSearchParams,crypto});
 const app=module.exports.default.setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount(){clean.forEach(f=>f())}};
}
const ok={enabled:true,items:[]};
test('disabled enterprise switch never requests a registration or physical transition',async()=>{
 const {app}=setup(()=>{throw Error('unexpected network')});app.data.value={enabled:false};app.note.value='已核对';app.number.value='P-1';await app.write(null);await app.write({id:'i',status:'ISSUED'},'SIGNED');
 assert.equal(app.pending.value,false);assert.equal(app.error.value,'');
});
test('manual stages require the reviewed state, retain key after failed response and use a new key for changed evidence',async()=>{
 const writes=[];const {app}=setup(async(path,data)=>{if(data){writes.push({...data});throw Error('暂时失败')}return ok});
 app.opened.value=true;app.data.value=ok;app.note.value='纸面已收回';const copy={id:'id',status:'SIGNED'};
 await app.write(copy,'RETURNED');await app.write(copy,'RETURNED');
 assert.equal(writes.length,2);assert.equal(writes[0].key,writes[1].key);assert.equal(writes[0].expected,'SIGNED');app.note.value='补正实物依据';
 await app.write(copy,'RETURNED');assert.notEqual(writes[0].key,writes[2].key);
});
test('older ledger reply cannot repopulate a different distribution or account',async()=>{
 let resolve;const {app,props}=setup(()=>new Promise(r=>{resolve=r}));app.opened.value=true;const pending=app.read();
 props.user.id=17;resolve({enabled:true,items:[{serial:'old-private'}]});await pending;
 assert.equal(app.data.value,null);assert.equal(app.opened.value,false);
});
test('getting a numbered PDF targets its own file and does not submit physical events',async()=>{
 const calls=[];const {app}=setup(async()=>{throw Error('unexpected write')},{download:async(...args)=>calls.push(args)});
 app.opened.value=true;await app.printPDF({id:'c-12',serial:'P-12'});assert.equal(calls.length,1);
 assert.equal(calls[0][0],'paper-copies/c-12/print');assert.equal(calls[0][1],'P-12.pdf');assert.equal(calls[0][3](),true);
 app.toggle();assert.equal(calls[0][3](),false);
});
