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
function setup(filename,api,extra={},propsExtra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'flow-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[],intervals=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch:vue.watch}:name.endsWith('.vue')?{}:require(name),
  crypto,AbortController,URLSearchParams,File,Blob,FormData,URL,document,console,setTimeout,setInterval(fn){intervals.push(fn);return intervals.length},clearInterval(id){intervals[id-1]=null},...extra});
 const props=vue.reactive({api,user:{id:1},revision:0,entries:[],download:async()=>{},...propsExtra});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,document,events,intervals,mounted,unmount(){cleanup.forEach(fn=>fn())}};
}
const entry=(id='old')=>({document_id:'doc',iteration_id:id,code:'DWG',title:'合成图纸',version:'A.1'});
const preview={token:'signed-fixed-selection',items:[],file_count:1,total_bytes:10};

test('basket preserves exact iterations in preview request',async()=>{
 const calls=[];const {app}=setup('DownloadBasket.vue',async(path,data)=>{calls.push({path,data});return preview},{},{entries:[entry()]});
 await app.inspect();assert.equal(calls[0].data.items[0].iteration_id,'old');assert.equal(calls[0].data.mode,'all');assert.equal(app.review.value.token,preview.token);
});
test('selection edit invalidates old preview and ignores slow reply',async()=>{
 const reply=deferred();const {app,props}=setup('DownloadBasket.vue',()=>reply.promise,{},{entries:[entry()]});
 const pending=app.inspect();props.entries=[entry('new')];reply.resolve(preview);await pending;
 assert.equal(app.review.value,null);assert.equal(app.pending.value,false);
});
test('mode changes require a new review and clear confirmation',async()=>{
 const {app}=setup('DownloadBasket.vue',async()=>preview,{},{entries:[entry()]});await app.inspect();app.confirmed.value=true;app.mode.value='pdf';
 assert.equal(app.review.value,null);assert.equal(app.confirmed.value,false);
});
test('production defaults to PDF mode',async()=>{
 const {app}=setup('DownloadBasket.vue',async()=>preview,{},{entries:[entry()],pdfOnly:true});assert.equal(app.mode.value,'pdf');
});
test('download requires confirmation and sends only reviewed token',async()=>{
 const calls=[];const {app}=setup('DownloadBasket.vue',async()=>preview,{},{entries:[entry()],download:async(...args)=>calls.push(args)});
 await app.inspect();await app.save();assert.equal(calls.length,0);app.confirmed.value=true;await app.save();
 assert.equal(calls[0][0],'document-bundles/download');assert.deepEqual(JSON.parse(JSON.stringify(calls[0][2])),{token:preview.token});
});
test('failed download invalidates review and keeps a readable error',async()=>{
 const {app}=setup('DownloadBasket.vue',async()=>preview,{},{entries:[entry()],download:async()=>{throw Error('权限变化')}});
 await app.inspect();app.confirmed.value=true;await app.save();assert.equal(app.review.value,null);assert.equal(app.confirmed.value,false);assert.match(app.error.value,/权限变化/);
});
test('late preview after leaving library cannot restore private state',async()=>{
 const reply=deferred();const {app,unmount}=setup('DownloadBasket.vue',()=>reply.promise,{},{entries:[entry()]});const pending=app.inspect();unmount();reply.resolve(preview);await pending;assert.equal(app.review.value,null);
});
test('repeated confirmation while download runs submits once',async()=>{
 const reply=deferred();let calls=0;const {app}=setup('DownloadBasket.vue',async()=>preview,{},{entries:[entry()],download:()=>{calls++;return reply.promise}});
 await app.inspect();app.confirmed.value=true;const pending=app.save();await app.save();assert.equal(calls,1);reply.resolve();await pending;
});
test('app selection deduplicates fixed iterations and clears on logout',()=>{
 const {app}=setup('App.vue',null);const row={id:'doc',selected_iteration_id:'A1',revision:'A',iteration:1,code:'D'};
 app.addBasket(row);app.addBasket(row);assert.equal(app.basket.value.length,1);app.addBasket({...row,selected_iteration_id:'A2',iteration:2});assert.equal(app.basket.value.length,2);
 app.resetWorkspace();assert.equal(app.basket.value.length,0);
});
test('select page is atomic when capacity would be exceeded',()=>{
 const {app}=setup('App.vue',null);app.basket.value=Array.from({length:49},(_,i)=>entry(String(i)));
 app.items.value=[{id:'a',selected_iteration_id:'new1'},{id:'b',selected_iteration_id:'new2'}];assert.throws(()=>app.addPage(),/50/);assert.equal(app.basket.value.length,49);
});
test('detail selection uses selected history iteration instead of latest',()=>{
 const {app}=setup('App.vue',null);app.doc.value={id:'doc',title:'new title',revisions:[{label:'B',status:'DRAFT',iterations:[{id:'new',number:1}]},{label:'A',status:'RELEASED',iterations:[{id:'old',number:2,metadata:{title:'old title'}}]}]};
 app.selectedIteration.value='old';app.addCurrent();assert.equal(app.basket.value[0].iteration_id,'old');assert.equal(app.basket.value[0].title,'old title');assert.equal(app.basket.value[0].version,'A.2');
});
test('bundle fetch posts CSRF and refuses content after account switch',async()=>{
 let captured;const reply=deferred();const {app}=setup('App.vue',null,{fetch:async(path,options)=>{captured={path,options};return reply.promise}});
 app.user.value={id:1};app.csrf.value='csrf';const pending=app.download('document-bundles/download','file.zip',{token:'fixed'});app.user.value={id:2};reply.resolve({ok:true,status:200});
 await assert.rejects(pending,/账号已变化/);assert.equal(captured.options.method,'POST');assert.equal(captured.options.headers['X-CSRFToken'],'csrf');assert.equal(JSON.parse(captured.options.body).token,'fixed');
});
test('clearing recent records cannot be undone by an older list response',async()=>{
 const reply=deferred();const {app}=setup('PersonalLibrary.vue',(path,data)=>data?Promise.resolve({}):reply.promise);
 app.recent.value=[{id:'private'}];const pending=app.load();await app.clearRecent();reply.resolve({items:[{id:'old'}]});await pending;assert.equal(app.recent.value.length,0);
});
test('recent view clears private state on unmount and ignores slow load',async()=>{
 const reply=deferred();const {app,unmount}=setup('PersonalLibrary.vue',()=>reply.promise);const pending=app.load();unmount();reply.resolve({items:[{id:'private'}]});await pending;assert.equal(app.recent.value.length,0);
});
