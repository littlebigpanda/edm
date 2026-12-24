// Actual Vue setup and SSR with controlled responses; no browser/PDF/WebGL.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function component(name,ssr=false,additional={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name+'.vue',import.meta.url),'utf8'),{filename:name+'.vue'}).descriptor;
 const script=compileScript(descriptor,{id:'metadata-export-check',inlineTemplate:ssr,templateOptions:{ssr}}),mod={exports:{}};
 const cleanup=[];vm.runInNewContext(ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,{module:mod,exports:mod.exports,require:n=>n==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:n.endsWith('.vue')?{}:require(n),crypto,Blob,FormData,AbortController,URLSearchParams,console,...additional});
 return {component:mod.exports.default,cleanup};
}
function setup(name,props,additional){const compiled=component(name,false,additional),reactive=vue.reactive(props);return {app:compiled.component.setup(reactive,{expose(){},emit(){}}),props:reactive,unmount:()=>compiled.cleanup.forEach(fn=>fn())}}
const documentProps=()=>({filters:{attributes:[]},boot:{},user:{id:1,role:'engineer',actions:['download']},busy:false,appliedQuery:'sort=code&q=合成',dirty:false,download:async()=>{}});
const auditResult=(snapshot=12)=>({items:[{id:11,action:'synthetic.action',detail:{}}],total:1,page:1,snapshot_id:snapshot});
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r});return {promise,resolve}};

test('metadata export uses applied complete query and provides delivery guard',async()=>{
 let request;const props=documentProps();props.download=async(...args)=>{request=args};const {app}=setup('DocumentSearchFilters',props);await app.exportList();assert.equal(request[0],'documents/export?sort=code&q=合成');assert.equal(request[2],undefined);assert.equal(request[3](),true);
});
test('dirty missing or busy document queries cannot export even via direct handler',async()=>{
 for(const values of [{dirty:true},{busy:true},{appliedQuery:''}]){let calls=0;const props={...documentProps(),...values,download:async()=>{calls++}},view=setup('DocumentSearchFilters',props);await view.app.exportList();assert.equal(calls,0)}
});
test('changing applied query filters account or role cancels pending metadata delivery',async()=>{
 for(const mutate of [p=>{p.appliedQuery='q=other'},p=>{p.dirty=true},p=>{p.user={id:2,role:'engineer',actions:['download']}},p=>{p.user.role='production'}]){let current;const late=deferred(),view=setup('DocumentSearchFilters',{...documentProps(),download:async(_p,_f,_d,guard)=>{current=guard;await late.promise}});const pending=view.app.exportList();mutate(view.props);assert.equal(current(),false);late.resolve();await pending}
});
test('unmount suppresses downloaded file and late server error',async()=>{
 let current;const late=deferred(),view=setup('DocumentSearchFilters',{...documentProps(),download:async(_p,_f,_d,guard)=>{current=guard;await late.promise;throw Error('old error')}});const pending=view.app.exportList();view.unmount();assert.equal(current(),false);late.resolve();await pending;assert.equal(view.app.error.value,'');
});
test('double click starts one document export and releases loading state on failure',async()=>{
 let calls=0;const late=deferred(),view=setup('DocumentSearchFilters',{...documentProps(),download:async()=>{calls++;await late.promise;throw Error('查询结果已变化')}});const pending=view.app.exportList();await view.app.exportList();assert.equal(calls,1);late.resolve();await pending;assert.match(view.app.error.value,/查询结果/);assert.equal(view.app.downloading.value,false);
});
test('audit export keeps applied snapshot and supplies current view guard',async()=>{
 let request;const view=setup('AuditView',{api:async()=>auditResult(),download:async(...args)=>{request=args}});await view.app.load(true);await view.app.exportRows();assert.ok(request[0].includes('snapshot=12'));assert.ok(!request[0].includes('page='));assert.equal(request[3](),true);
});
test('audit dirty or unread scope cannot call export handler',async()=>{
 let calls=0;const view=setup('AuditView',{api:async()=>auditResult(),download:async()=>{calls++}});await view.app.exportRows();await view.app.load(true);view.app.filters.value.action='changed';await view.app.exportRows();assert.equal(calls,0);
});
test('audit load clears old rows and export watermark before response and on permission failure',async()=>{
 const late=deferred();let calls=0;const view=setup('AuditView',{api:async()=>++calls===1?auditResult():late.promise,download:async()=>{}});await view.app.load(true);const pending=view.app.load(true);assert.equal(view.app.items.value.length,0);assert.equal(view.app.snapshot.value,null);assert.equal(view.app.applied.value,'');late.resolve(Promise.reject(Error('失去审计权限')));await pending;assert.equal(view.app.items.value.length,0);assert.equal(view.app.snapshot.value,null);assert.match(view.app.error.value,/审计权限/);
});
test('audit pagination retains original upper bound while requesting next page',async()=>{
 const calls=[];const view=setup('AuditView',{api:async path=>{calls.push(path);return auditResult()},download:async()=>{}});await view.app.load(true);await view.app.load(false,2);assert.match(calls[1],/snapshot=12/);assert.match(calls[1],/page=2/);
});
test('audit filter changes and unmount prevent old CSV delivery',async()=>{
 for(const action of ['filter','unmount']){let current;const late=deferred(),view=setup('AuditView',{api:async()=>auditResult(),download:async(_p,_f,_d,guard)=>{current=guard;await late.promise}});await view.app.load(true);const pending=view.app.exportRows();if(action==='filter')view.app.filters.value.object='new-object';else view.unmount();assert.equal(current(),false);late.resolve();await pending}
});
test('App download does not create a file when query changes while response bytes are pending',async()=>{
 let clicks=0;const late=deferred(),ready=deferred();const app=setup('App',{}, {fetch:async()=>({status:200,ok:true,blob:async()=>{ready.resolve();return late.promise}}),URL:{createObjectURL(){return 'blob:synthetic'},revokeObjectURL(){}},document:{createElement(){return {style:{},click(){clicks++},remove(){}}},body:{appendChild(){}}},setTimeout(){}}).app;
 app.user.value={id:1,role:'engineer'};const view=setup('DocumentSearchFilters',{...documentProps(),download:app.download});const pending=view.app.exportList();await ready.promise;view.props.appliedQuery='q=changed';late.resolve(new Blob(['synthetic CSV']));await pending;assert.equal(clicks,0);
});
test('metadata and audit SSR display export scope and limits without implying file export',async()=>{
 const docs=await renderToString(createSSRApp(component('DocumentSearchFilters',true).component,documentProps()));assert.match(docs,/5000/);assert.match(docs,/清单不含文件字节/);
 const audit=await renderToString(createSSRApp(component('AuditView',true).component,{api:async()=>{},download:async()=>{}}));assert.match(audit,/10000/);assert.match(audit,/记录上界/);assert.match(audit,/导出此记录范围 CSV/);
});
