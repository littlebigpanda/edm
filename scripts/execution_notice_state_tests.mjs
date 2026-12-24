// Component setup and SSR with synthetic data; no browser or external services.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
const require=createRequire(import.meta.url),vue=require('vue');
function compiled(name,ssr=false,cleanup=[],mount=[],runtime={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name,import.meta.url),'utf8'),{filename:name}).descriptor;
 const source=compileScript(descriptor,{id:'execution-notices',inlineTemplate:ssr,templateOptions:{ssr}}).content;
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mount.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,AbortController,console,...runtime});
 return module.exports.default;
}
const row=(extra={})=>({id:1,task_id:'task',change_id:'change',sequence:2,kind:'UPDATE',action:'COMPLETE',title:'落实检查',change_title:'合成变更',text:'已核对',state:'READY',current_state:'READY',source_current:true,due_on:'2026-10-22',actor:{id:2,name:'技术人员'},created_at:'2026-10-22T01:00:00Z',read_at:null,...extra});
const feed=(items=[row()],extra={})=>({items,total:items.length,page:1,page_size:25,upper:100,box:'unread',...extra});
const task=(extra={})=>({id:'task',change_id:'change',sequence:2,...extra});
function setup(name='ExecutionNotices.vue',api=async()=>feed(),extra={},runtime={}){
 const cleanup=[],mount=[],events=[],props=vue.reactive({api,userId:1,revision:0,...extra});
 const app=compiled(name,false,cleanup,mount,runtime).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,mount:()=>Promise.all(mount.map(fn=>fn())),unmount:()=>cleanup.forEach(fn=>fn())};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
const flush=async()=>{await vue.nextTick();await Promise.resolve();await vue.nextTick()};
test('inbox loads unread metadata and freezes the returned paging upper bound',async()=>{
 const calls=[],{app}=setup(undefined,async path=>{calls.push(path);return feed([row()],{page:path.includes('page=2')?2:1})});await app.load();app.page.value=2;await app.load();
 assert.equal(calls[0],'engineering/execution-notices?box=unread&page=1');assert.match(calls[1],/upper=100/);assert.equal(app.rows.value.length,1);assert.equal(app.page.value,2);
});
test('malformed or mismatched inbox response is cleared and offers explicit retry',async()=>{
 for(const value of [{items:null},{box:'all'},{page:9},{total:'1'},{upper:null}]){const {app}=setup(undefined,async()=>feed([row()],value));await app.load();assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);assert.match(app.error.value,/不匹配/);assert.equal(app.busy.value,false)}
});
test('refresh and changing boxes resets the upper bound and first page',async()=>{
 const calls=[],{app}=setup(undefined,async path=>{calls.push(path);return feed([],{box:path.includes('box=all')?'all':'unread'})});await app.load();app.box.value='all';app.page.value=4;await app.load(true);
 assert.equal(calls[1],'engineering/execution-notices?box=all&page=1');assert.equal(app.box.value,'all');
});
test('marking the page reads only its unread notice IDs and reloads the current box',async()=>{
 const calls=[],{app,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return data?{updated:1}:feed([row(),row({id:2,read_at:'2026-10-22'})])});await app.load();await app.readPage();
 assert.equal(calls[1].path,'engineering/execution-notices/read');assert.deepEqual([...calls[1].data.ids],[1]);assert.equal(calls.length,3);assert.equal(events.filter(value=>value[0]==='read').length,1);
});
test('opening unread notice validates exact task and marks it read without sending a task action',async()=>{
 const calls=[],{app,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return path.includes('/execution-tasks/')?task():data?{updated:1}:feed()});await app.load();await app.open(app.rows.value[0]);
 assert.equal(calls[1].path,'engineering/execution-tasks/task');assert.equal(calls[1].data,undefined);assert.equal(calls[2].path,'engineering/execution-notices/read');assert.ok(calls.every(value=>!value.data?.action));
 assert.equal(events.at(-1)[0],'open');assert.equal(events.at(-1)[1].task_id,'task');assert.equal(events.at(-1)[1].change_id,'change');
});
test('already read notice opens without a duplicate read write',async()=>{
 const calls=[],{app}=setup(undefined,async(path,data)=>{calls.push({path,data});return path.includes('/execution-tasks/')?task():feed([row({read_at:'2026-10-22'})])});await app.load();await app.open(app.rows.value[0]);assert.equal(calls.length,2);
});
test('mismatched task change or sequence clears all content and cannot navigate',async()=>{
 for(const extra of [{id:'other'},{change_id:'other'},{sequence:1},{sequence:'2'}]){const {app,events}=setup(undefined,async path=>path.includes('/execution-tasks/')?task(extra):feed());await app.load();await app.open(app.rows.value[0]);assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);assert.equal(events.length,0);assert.match(app.error.value,/不一致/)}
});
test('revoked read request clears titles and counts and never emits navigation',async()=>{
 const {app,events}=setup(undefined,async(path,data)=>{if(data)throw Error('无当前权限');return path.includes('/execution-tasks/')?task():feed()});await app.load();await app.open(app.rows.value[0]);assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);assert.equal(events.length,0);
});
test('failed page read clears stale rows and allows an explicit refresh',async()=>{
 const {app}=setup(undefined,async(_,data)=>{if(data)throw Error('权限变化');return feed()});await app.load();await app.readPage();assert.equal(app.rows.value.length,0);assert.equal(app.busy.value,false);await app.load(true);assert.equal(app.rows.value.length,1);
});
test('account switch immediately clears rows and cannot use a prior row in the same tick',async()=>{
 const late=deferred(),calls=[],{app,props}=setup(undefined,async path=>{calls.push(path);return calls.length===1?feed():late.promise});await app.load();const old=app.rows.value[0];props.userId=2;assert.equal(app.rows.value.length,0);await app.open(old);assert.equal(calls.length,2);late.resolve(feed([]));await flush();
});
test('late list result is discarded and new account loads once without an empty loop',async()=>{
 const late=deferred();let count=0;const {app,props}=setup(undefined,async()=>++count===1?late.promise:feed([]));const pending=app.load();props.userId=2;late.resolve(feed());await pending;await flush();assert.equal(count,2);assert.equal(app.rows.value.length,0);assert.equal(app.busy.value,false);
});
test('account switch during detail prevents reading the old notice and resumes new inbox',async()=>{
 const late=deferred(),calls=[],{app,props,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return path.includes('/execution-tasks/')?late.promise:feed()});await app.load();const pending=app.open(app.rows.value[0]);props.userId=2;late.resolve(task());await pending;
 assert.equal(calls.filter(value=>value.data).length,0);assert.equal(events.length,0);assert.equal(calls.length,3);
});
test('account switch during read never navigates or emits old account read updates',async()=>{
 const late=deferred(),{app,props,events}=setup(undefined,async(path,data)=>data?late.promise:path.includes('/execution-tasks/')?task():feed());await app.load();const pending=app.open(app.rows.value[0]);await Promise.resolve();props.userId=2;late.resolve({updated:1});await pending;assert.equal(events.length,0);assert.equal(app.busy.value,false);
});
test('double-click opening or page read produces one request while pending',async()=>{
 const late=deferred();let writes=0;const {app}=setup(undefined,async(path,data)=>{if(data){writes++;return late.promise}return feed()});await app.load();const pending=app.readPage();await app.readPage();await app.open(app.rows.value[0]);assert.equal(writes,1);late.resolve({updated:1});await pending;
});
test('unmount suppresses late inbox content and read/navigation events',async()=>{
 const late=deferred(),view=setup(undefined,()=>late.promise);const pending=view.app.load();view.unmount();late.resolve(feed());await pending;assert.equal(view.app.rows.value.length,0);assert.equal(view.events.length,0);
});
test('inbox SSR explains read semantics and exposes no implicit completion button',async()=>{
 const html=await renderToString(createSSRApp(compiled('ExecutionNotices.vue',true),{api:async()=>{},userId:1}));assert.match(html,/落实动态/);assert.match(html,/本页标为已阅/);assert.match(html,/完成和确认仍须在任务中办理/);assert.doesNotMatch(html,/提交完成|确认落实/);
});
function indicatorRuntime(){const removed=[],listeners=[],intervals=[];return {removed,listeners,intervals,document:{visibilityState:'visible',addEventListener:(...args)=>listeners.push(args),removeEventListener:(...args)=>removed.push(args)},setInterval:fn=>{intervals.push(fn);return 77},clearInterval:id=>removed.push(id)}}
test('indicator requests only notice count and refreshes on explicit revision',async()=>{
 const runtime=indicatorRuntime();let calls=0;const {app,props}=setup('ExecutionNoticeIndicator.vue',async path=>{assert.equal(path,'engineering/execution-notices/unread');return {unread:++calls}},undefined,runtime);await app.refresh();assert.equal(app.count.value,1);props.revision++;await flush();assert.equal(app.count.value,2);
});
test('indicator errors and invalid counts clear previous unread values',async()=>{
 for(const response of [null,{unread:-1},{unread:'5'}]){const runtime=indicatorRuntime(),{app}=setup('ExecutionNoticeIndicator.vue',async()=>{if(response===null)throw Error('拒绝');return response},undefined,runtime);app.count.value=5;await app.refresh();assert.equal(app.count.value,0);assert.equal(app.unavailable.value,true)}
});
test('indicator account switch aborts old read and ignores its late count',async()=>{
 const runtime=indicatorRuntime(),late=deferred();let count=0,signal;const {app,props}=setup('ExecutionNoticeIndicator.vue',async(_,a,b,s)=>{if(++count===1){signal=s;return late.promise}return {unread:2}},undefined,runtime);
 const pending=app.refresh();props.userId=2;assert.equal(signal.aborted,true);late.resolve({unread:99});await pending;await flush();assert.equal(app.count.value,2);
});
test('indicator pauses while hidden and resumes on visibility without retaining old account count',async()=>{
 const runtime=indicatorRuntime();let calls=0;const {app,props}=setup('ExecutionNoticeIndicator.vue',async()=>({unread:++calls}),undefined,runtime);await app.refresh();runtime.document.visibilityState='hidden';props.userId=2;await app.refresh();assert.equal(calls,1);assert.equal(app.count.value,0);runtime.document.visibilityState='visible';await app.refresh();assert.equal(calls,2);
});
test('indicator mounts one polling timer and releases it and listeners on unmount',async()=>{
 const runtime=indicatorRuntime(),view=setup('ExecutionNoticeIndicator.vue',async()=>({unread:3}),undefined,runtime);view.mount();await flush();assert.equal(runtime.intervals.length,1);assert.equal(runtime.listeners[0][0],'visibilitychange');view.unmount();assert.ok(runtime.removed.includes(77));assert.equal(view.app.count.value,0);
});
test('indicator unmount ignores pending response',async()=>{
 const late=deferred(),runtime=indicatorRuntime(),view=setup('ExecutionNoticeIndicator.vue',()=>late.promise,undefined,runtime);const pending=view.app.refresh();view.unmount();late.resolve({unread:7});await pending;assert.equal(view.app.count.value,0);
});
test('indicator SSR exposes its own task inbox label',async()=>{
 const html=await renderToString(createSSRApp(compiled('ExecutionNoticeIndicator.vue',true),{api:async()=>{},userId:1,revision:0}));assert.match(html,/落实动态/);assert.match(html,/查看落实任务动态与到期提醒/);
});
test('App navigation carries exact task and resets it on logout and ordinary engineering navigation',async()=>{
 const {app}=setup('App.vue',async()=>({}));app.openExecutionNotice({task_id:'task',change_id:'change'});assert.equal(app.nav.value,'engineering');assert.equal(app.executionTarget.value,'task');assert.equal(app.engineeringTarget.value,'');await app.navigate('engineering');assert.equal(app.executionTarget.value,'');app.openExecutionNotice({task_id:'next'});app.resetWorkspace();assert.equal(app.executionTarget.value,'');assert.equal(app.executionNoticeRevision.value,0);
});
test('Engineering initial task routes to personal task view without relying on a list row',async()=>{
 const calls=[],view=setup('EngineeringView.vue',async path=>{calls.push(path);return path==='engineering/options'?{units:{},kinds:{},users:[]}:{items:[],boms:[],documents:[],attachments:[]}},{user:{id:1,role:'engineer',actions:['edit']},boot:{scopes:[]},initialExecutionTask:'task'});await view.mount();assert.equal(view.app.section.value,'execution-tasks');assert.equal(calls.filter(path=>/^engineering\/(items|changes)\?/.test(path)).length,0);
});
