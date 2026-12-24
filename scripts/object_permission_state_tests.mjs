// Actual Vue state and compiled SSR with synthetic data. No browser/DOM acceptance.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript,compileTemplate} from '@vue/compiler-sfc';
import ts from 'typescript';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
const require=createRequire(import.meta.url),vue=require('vue');
const descriptor=parse(readFileSync(new URL('../web/src/ObjectPermissions.vue',import.meta.url),'utf8'),{filename:'ObjectPermissions.vue'}).descriptor;
const transpile=source=>ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function compiled(cleanup=[],ssr=false){
 const script=compileScript(descriptor,{id:'permission-state'}),mod={exports:{}};
 const scope={module:mod,exports:mod.exports,require:name=>name==='vue'?{...vue,onBeforeUnmount(fn){cleanup.push(fn)}}:require(name),console};
 vm.runInNewContext(transpile(script.content),scope);
 if(ssr){const template=compileTemplate({source:descriptor.template.content,filename:'ObjectPermissions.vue',id:'permission-state',ssr:true,ssrCssVars:[],compilerOptions:{bindingMetadata:script.bindings}});assert.equal(template.errors.length,0);const output={exports:{}};vm.runInNewContext(transpile(template.code),{...scope,module:output,exports:output.exports});mod.exports.default.ssrRender=output.exports.ssrRender}
 return mod.exports.default;
}
const user=()=>({id:1,role:'engineer',role_key:'engineer',actions:['view','edit']});
const result=(extra={})=>({subject:{id:1,base_role:'engineer',role_key:'engineer'},target:{id:'doc-a',kind:'document',label:'合成图纸',scope:{id:1,name:'共同资料区'}},checked_at:'2026-10-23T03:00:00Z',actions:[{action:'view',allowed:true,role_allowed:true,reason:'allowed',allow_sources:['grant:1'],deny_sources:[]},{action:'download',allowed:false,role_allowed:true,reason:'explicit_deny',allow_sources:[],deny_sources:['document:2']}],sources:[{id:'grant:1',group:'本人组',kind:'scope',scope:{id:1,name:'共同资料区'},actions:['view'],deny:false,wildcard:false,status:'effective',expires:null},{id:'document:2',group:'本人组',kind:'document',scope:null,actions:['download'],deny:true,wildcard:false,status:'expired',expires:'2026-10-22T00:00:00Z'}],constraints:['workflow'],...extra});
function setup(api=async()=>result()){
 const cleanup=[],events=[],props=vue.reactive({api,user:user(),kind:'document',objectId:'doc-a',disabled:false});
 const app=compiled(cleanup).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}}

test('explicit expand reads only the current object and never mutates or queries another user',async()=>{
 const calls=[],{app}=setup(async(...args)=>{calls.push(args);return result()});assert.equal(calls.length,0);await app.refresh();assert.equal(calls.length,0);await app.toggle();assert.deepEqual(calls,[['object-permissions/document/doc-a']]);assert.equal(app.data.value.target.id,'doc-a');assert.equal(app.loading.value,false);
});
test('refresh clears old sources before fetching and failure leaves none',async()=>{
 const late=deferred();let count=0;const {app}=setup(()=>++count===1?Promise.resolve(result()):late.promise);await app.toggle();app.action.value='download';const pending=app.refresh();assert.equal(app.data.value,null);assert.equal(app.action.value,'');late.reject(Error('断网'));await pending;assert.equal(app.data.value,null);assert.match(app.error.value,/断网/);assert.equal(app.loading.value,false);
});
test('account role action or object changes clear immediately and ignore late responses',async()=>{
 for(const field of ['account','role','actions','kind','object']){
  const late=deferred(),{app,props}=setup(()=>late.promise);const pending=app.toggle();
  if(field==='account')props.user=user(),props.user.id=2;else if(field==='role')props.user.role='production';else if(field==='actions')props.user.actions=['view'];else if(field==='kind')props.kind='item';else props.objectId='doc-b';
  assert.equal(app.data.value,null);assert.equal(app.expanded.value,false);late.resolve(result());await pending;assert.equal(app.data.value,null);assert.equal(app.error.value,'');
 }
});
test('same-tick A to B to A identity reuse cannot resurrect a stale response',async()=>{
 const late=deferred(),{app,props}=setup(()=>late.promise);const pending=app.toggle();props.objectId='doc-b';props.objectId='doc-a';late.resolve(result());await pending;assert.equal(app.data.value,null);
});
test('collapse unmount or parent busy state clears state and prevents late disclosure',async()=>{
 for(const how of ['collapse','unmount','disabled']){
  const late=deferred(),view=setup(()=>late.promise),{app,props}=view;const pending=app.toggle();if(how==='collapse')await app.toggle();else if(how==='unmount')view.unmount();else props.disabled=true;late.resolve(result());await pending;assert.equal(app.data.value,null);assert.equal(app.loading.value,false);assert.equal(app.expanded.value,false);
 }
});
test('parallel refreshes are suppressed and disabled panel makes no calls',async()=>{
 let count=0;const late=deferred(),{app,props}=setup(()=>{count++;return late.promise});const pending=app.toggle();await app.refresh();assert.equal(count,1);late.resolve(result());await pending;props.disabled=true;await app.toggle();assert.equal(count,1);
});
test('mismatched subject target or malformed response is never displayed',async()=>{
 for(const value of [result({subject:{id:2}}),result({target:{id:'doc-b',kind:'document'}}),result({target:{id:'doc-a',kind:'bom'}}),result({sources:null})]){const {app}=setup(async()=>value);await app.toggle();assert.equal(app.data.value,null);assert.match(app.error.value,/不一致/)}
});
test('permission failures signal parent to clear controlled detail while old request errors stay silent',async()=>{
 for(const status of [401,403,404,409]){const {app,events}=setup(async()=>{throw Object.assign(Error('权限已变化'),{status})});await app.toggle();assert.equal(app.data.value,null);assert.equal(events.length,1);assert.equal(events[0][0],'invalid')}
 const late=deferred(),{app,props,events}=setup(()=>late.promise);const pending=app.toggle();props.objectId='new';late.reject(Object.assign(Error('旧请求失败'),{status:404}));await pending;assert.equal(events.length,0);
});
test('a new request may succeed after an old request finishes without erasing the new result',async()=>{
 const late=deferred();let count=0;const {app,props}=setup(()=>++count===1?late.promise:Promise.resolve(result({target:{...result().target,id:'doc-b'}})));const pending=app.toggle();props.objectId='doc-b';await app.toggle();late.resolve(result());await pending;assert.equal(app.data.value.target.id,'doc-b');assert.equal(app.loading.value,false);
});
test('action filter includes inactive and expired matching sources but excludes other actions',async()=>{
 const {app}=setup();await app.toggle();assert.equal(app.sources.value.length,2);app.action.value='download';assert.equal(app.sources.value.length,1);assert.equal(app.sources.value[0].status,'expired');app.action.value='edit';assert.equal(app.sources.value.length,0);
});
async function render(data){const component=compiled([],true),original=component.setup;component.setup=(props,context)=>{const state=original(props,context);if(data){state.expanded.value=true;state.data.value=data}return state};return renderToString(createSSRApp(component,{api:async()=>{throw Error('SSR must not fetch')},user:user(),kind:'document',objectId:'doc-a'}))}
test('closed SSR is read-only and expanded SSR shows action/source distinctions and workflow boundary',async()=>{
 let html=await render();assert.match(html,/查看权限来源/);assert.doesNotMatch(html,/允许：/);html=await render(result());for(const text of ['岗位与当前授权通过','匹配到明确拒绝','已到期','业务阶段','职责分离','本人组','grant:1','重新核对'])assert.ok(html.includes(text),text);
});
test('SSR escapes source and object text and explains production and BOM boundaries',async()=>{
 const value=result();value.target.label='<script>alert(1)</script>';value.sources[0].group='<img src=x onerror=alert(2)>';value.subject.base_role='production';value.subject.role_key='limited';value.constraints=['workflow','production_current','bom_parent'];const html=await render(value);assert.doesNotMatch(html,/<script>|<img src=x/);assert.match(html,/&lt;script&gt;/);assert.match(html,/当前正式图纸/);assert.match(html,/父物料/);assert.match(html,/自定义动作子集/);
});
