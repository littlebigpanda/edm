import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const descriptor=parse(readFileSync(new URL('../web/src/DesignReuse.vue',import.meta.url),'utf8'),{filename:'DesignReuse.vue'}).descriptor;
const script=compileScript(descriptor,{id:'design-reuse-tests'});
const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const manifest={id:'M',content:{root_path:'top.step',entries:[{path:'top.step',attachment_id:'a'},{path:'x.step',attachment_id:'b'},{path:'embedded'}]}};
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve}};
function setup(api,m=manifest){
 const module={exports:{}};const clean=[];
 vm.runInNewContext(code,{module,exports:module.exports,crypto,console,require:name=>name==='vue'?{...vue,onBeforeUnmount(f){clean.push(f)}}:require(name)});
 const props=vue.reactive({api,user:{id:1,role:'engineer',actions:['edit','create']},boot:{scopes:[{id:1,create:true}]},manifest:m});
 const app=vue.proxyRefs(module.exports.default.setup(props,{expose(){},emit(){}}));return {app,props,clean}
}
test('fixed actions are explicit and changes invalidate preflight',async()=>{
 let body;const {app}=setup(async(url,input)=>{body=input;return {token:'review'}});
 app.code='NEW';app.title='New';app.reason='sample';app.actions['top.step'].code='ROOT';await app.prepare();
 assert.equal(body.actions['top.step'].code,'ROOT');assert.equal(body.actions['x.step'].action,'reuse');assert.equal(Object.keys(body.actions).length,2);
 assert.equal(app.review.token,'review');app.actions['x.step'].action='replace';assert.equal(app.review,null)
});
test('lost response reuses the same commit key',async()=>{
 const calls=[];const {app}=setup(async(url,input)=>{
  if(url.endsWith('/preview'))return {token:'t'};calls.push(input.key);if(calls.length===1)throw Error('network');return {item_id:'new'}
 });
 await app.prepare();await app.commit();assert.equal(app.review.token,'t');await app.commit();
 assert.equal(calls.length,2);assert.equal(calls[0],calls[1]);assert.equal(app.success.item_id,'new');assert.equal(app.review,null)
});
test('account switch drops a late preview and prior selections',async()=>{
 const wait=deferred();const {app,props}=setup(()=>wait.promise);
 const running=app.prepare();props.user={id:2,role:'engineer',actions:['edit','create']};wait.resolve({token:'private'});await running;
 assert.equal(app.review,null);assert.equal(app.expanded,false);assert.equal(app.pending,false)
});
test('engineering view targets the exact assembly iteration even if a newer head exists',async()=>{
 const d=parse(readFileSync(new URL('../web/src/EngineeringView.vue',import.meta.url),'utf8'),{filename:'EngineeringView.vue'}).descriptor;
 const js=ts.transpileModule(compileScript(d,{id:'fixed-target-test'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const mod={exports:{}};vm.runInNewContext(js,{module:mod,exports:mod.exports,URLSearchParams,crypto,console,
  require:n=>n==='vue'?{...vue,onBeforeUnmount(){},onMounted(){}}:n.endsWith('.vue')?{}:require(n)});
 let detail={id:'new-item',revisions:[{iterations:[{id:'later'},{id:'created'}]}]};
 const app=vue.proxyRefs(mod.exports.default.setup({user:{id:1,actions:['edit']},boot:{},
  api:async path=>path.endsWith('/new-item')?detail:{items:[],total:0}},{expose(){},emit(){}}));
 await app.openReusedAssembly({item_id:'new-item',item_iteration_id:'created'});
 assert.equal(app.selected.id,'new-item');assert.equal(app.iterationId,'created');
 detail={id:'new-item',revisions:[{iterations:[{id:'later'}]}]};
 await app.openReusedAssembly({item_id:'new-item',item_iteration_id:'created'});
 assert.equal(app.selected,null);assert.match(app.error,/固定工作内容/);
});
