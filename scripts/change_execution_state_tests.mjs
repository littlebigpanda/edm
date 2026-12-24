// Real component setup/SSR with synthetic APIs. No browser, application network or CAD.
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
function compiled(name,ssr=false,cleanup=[],runtime={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name,import.meta.url),'utf8'),{filename:name}).descriptor;
 const source=compileScript(descriptor,{id:'change-execution',inlineTemplate:ssr,templateOptions:{ssr}}).content;
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console,...runtime});
 return module.exports.default;
}
const candidate=()=>({id:2,name:'工程师'});
const context=()=>({change_id:'change',snapshot_id:'snapshot',snapshot_sha256:'a'.repeat(64),source_current:true,can_create:true,assignees:[candidate()],items:[],limit:25});
const task=()=>({id:'task',change_id:'change',change_title:'合成变更',snapshot_id:'snapshot',snapshot_sha256:'a'.repeat(64),title:'落实检查',instructions:'核对资料',sequence:0,state:'OPEN',assignee:candidate(),due_on:null,source_current:true,assignees:[candidate()],actions:{complete:true,comment:true,assign:false},events:[]});
function setup(api=async()=>context(),extra={},runtime={}){
 const cleanup=[],events=[],props=vue.reactive({api,userId:1,changeId:'change',disabled:false,...extra});
 const app=compiled('ChangeExecution.vue',false,cleanup,runtime).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
test('published change context binds the exact snapshot and only authorized assignees',async()=>{
 let path;const {app}=setup(async value=>{path=value;return context()});await app.load();assert.equal(path,'engineering/changes/change/execution-tasks');assert.equal(app.context.value.snapshot_id,'snapshot');assert.equal(app.context.value.assignees[0].id,2);
});
test('creation requires explicit title instructions and a returned assignee',async()=>{
 let writes=0;const {app}=setup(async(_,data)=>{if(data)writes++;return context()});await app.create();await app.load();app.title.value='标题';app.instructions.value='要求';app.assignee.value='99';await app.create();app.assignee.value='2';app.title.value=' ';await app.create();assert.equal(writes,0);
});
test('creation sends fixed snapshot and nullable natural date without workflow commands',async()=>{
 let sent;const {app}=setup(async(_,data)=>{if(data){sent=data;return task()}return context()});await app.load();app.title.value='工艺落实';app.instructions.value='核对当前资料';app.assignee.value='2';await app.create();assert.equal(sent.snapshot_sha256,'a'.repeat(64));assert.equal(sent.snapshot_id,'snapshot');assert.equal(sent.assignee_id,2);assert.equal(sent.due_on,null);assert.equal(sent.action,undefined);assert.ok(sent.key);assert.equal(app.selected.value.state,'OPEN');
});
test('personal feed uses applied scope state overdue and page parameters',async()=>{
 let path;const {app}=setup(async value=>{path=value;return {items:[],total:0}},{changeId:undefined});app.box.value='created';app.filterState.value='READY';app.overdue.value=true;app.page.value=2;await app.load();assert.match(path,/box=created/);assert.match(path,/state=READY/);assert.match(path,/overdue=1/);assert.match(path,/page=2/);
});
test('opening one task clears prior input and accepts only the requested identity',async()=>{
 const {app}=setup(async path=>path.includes('/execution-tasks/task')?task():context());app.text.value='旧说明';await app.open({id:'task'});assert.equal(app.text.value,'');assert.equal(app.selected.value.id,'task');assert.equal(app.nextAssignee.value,'2');
});
test('completion uses current sequence and required text and does not accept itself',async()=>{
 let sent;const {app}=setup(async(_,data)=>{if(data){sent=data;return {...task(),sequence:1,state:'READY'}}return task()});await app.open({id:'task'});await app.act('COMPLETE');assert.equal(sent,undefined);app.text.value='已核对';await app.act('ACCEPT');assert.equal(sent,undefined);await app.act('COMPLETE');assert.equal(sent.action,'COMPLETE');assert.equal(sent.sequence,0);assert.equal(sent.text,'已核对');
});
test('assignment explicitly submits selected existing actor and deadline clearing',async()=>{
 let sent;const value={...task(),assignees:[{id:3,name:'另一位'}],actions:{assign:true}};const {app}=setup(async(_,data)=>{if(data){sent=data;return {...value,sequence:1,assignee:{id:3,name:'另一位'}}}return value});await app.open({id:'task'});app.text.value='调整依据';app.nextAssignee.value='99';await app.act('ASSIGN');assert.equal(sent,undefined);app.nextAssignee.value='3';app.nextDue.value='';await app.act('ASSIGN');assert.equal(sent.assignee_id,3);assert.equal(sent.due_on,null);
});
test('network loss retains the exact creation key for explicit retry',async()=>{
 const sent=[];const {app}=setup(async(_,data)=>{if(!data)return context();sent.push(data);if(sent.length===1)throw Error('connection lost');return task()});await app.load();app.title.value='任务';app.instructions.value='说明';app.assignee.value='2';await app.create();await app.create();assert.equal(sent.length,2);assert.equal(sent[0].key,sent[1].key);assert.deepEqual(sent[0],sent[1]);
});
test('server rejection clears titles instructions task history and notifies the parent',async()=>{
 const {app,events}=setup(async(_,data)=>{if(data)throw Object.assign(Error('revoked'),{status:404});return context()});await app.load();app.title.value='任务';app.instructions.value='敏感说明';app.assignee.value='2';await app.create();assert.equal(app.context.value,null);assert.equal(app.instructions.value,'');assert.equal(app.selected.value,null);assert.ok(events.some(e=>e[0]==='invalid'));
});
test('wrong snapshot or task receipt is discarded even if sequence looks newer',async()=>{
 for(const extra of [{snapshot_sha256:'wrong'},{snapshot_id:'other'},{id:'other'},{sequence:'bad'}]){const {app,events}=setup(async(_,data)=>data?{...task(),sequence:1,...extra}:task());await app.open({id:'task'});app.text.value='说明';await app.act('COMPLETE');assert.equal(app.selected.value,null);assert.ok(events.some(e=>e[0]==='invalid'))}
});
test('same-tick account or change switches cannot use previous context or selected task',async()=>{
 for(const field of ['userId','changeId']){let writes=0;const {app,props}=setup(async(_,data)=>{if(data)writes++;return context()});await app.load();app.title.value='任务';app.instructions.value='说明';app.assignee.value='2';props[field]=field==='userId'?2:'other';await app.create();assert.equal(writes,0)}
 let writes=0;const {app,props}=setup(async(_,data)=>{if(data)writes++;return task()});await app.open({id:'task'});app.text.value='说明';props.userId=3;await app.act('COMPLETE');assert.equal(writes,0);
});
test('late responses cannot repopulate another account or change',async()=>{
 const late=deferred(),{app,props}=setup(()=>late.promise);const pending=app.load();props.changeId='other';await vue.nextTick();late.resolve(context());await pending;assert.equal(app.context.value,null);assert.equal(app.rows.value.length,0);
});
test('unmount clears all task content and ignores a late detail response',async()=>{
 const late=deferred(),view=setup(()=>late.promise);view.app.instructions.value='旧内容';const pending=view.app.open({id:'task'});view.unmount();late.resolve(task());await pending;assert.equal(view.app.selected.value,null);assert.equal(view.app.instructions.value,'');
});
test('double-click completion sends one request',async()=>{
 let count=0;const late=deferred(),{app}=setup(async(_,data)=>{if(data){count++;return late.promise}return task()});await app.open({id:'task'});app.text.value='完成';const pending=app.act('COMPLETE');await app.act('COMPLETE');assert.equal(count,1);late.resolve({...task(),sequence:1,state:'READY'});await pending;
});
test('read-only response never enables creation or action through the component',async()=>{
 let writes=0;const {app}=setup(async(_,data)=>{if(data)writes++;return {...context(),can_create:false}});await app.load();app.title.value='任务';app.instructions.value='说明';app.assignee.value='2';await app.create();assert.equal(writes,0);
 const readonly=setup(async()=>({...task(),actions:{}}));await readonly.app.open({id:'task'});readonly.app.text.value='说明';await readonly.app.act('COMPLETE');assert.equal(readonly.app.selected.value.sequence,0);
});
test('disabled initial mount is loaded when parent operation finishes without an empty-result loop',async()=>{
 let count=0;const {app,props}=setup(async()=>{count++;return {items:[],total:0}},{changeId:undefined,disabled:true});await app.load();assert.equal(count,0);props.disabled=false;await vue.nextTick();await Promise.resolve();assert.equal(count,1);props.disabled=true;await vue.nextTick();props.disabled=false;await vue.nextTick();assert.equal(count,1);
});
test('navigation uses fixed source change identity and blocks during pending operations',()=>{
 const {app,events}=setup();app.openChange({change_id:'source-change'});assert.equal(events[0][1],'source-change');app.pending.value=true;app.openChange({change_id:'other'});assert.equal(events.length,1);
});
test('SSR presents scope and lifecycle accurately without claiming automatic closure',async()=>{
 const html=await renderToString(createSSRApp(compiled('ChangeExecution.vue',true),{api:async()=>{},userId:1}));assert.match(html,/我的落实任务/);assert.match(html,/待确认/);assert.match(html,/仅逾期/);assert.match(html,/任务不替代发布、问题关闭或生产放行/);assert.doesNotMatch(html,/确认创建落实任务/);
});
function downloadRuntime(fetch){
 const clicks=[],urls=[],removed=[];
 return {clicks,urls,removed,fetch,URL:{createObjectURL:()=>{urls.push('blob:csv');return 'blob:csv'},revokeObjectURL:url=>removed.push(url)},document:{createElement:()=>({href:'',download:'',click(){clicks.push({href:this.href,name:this.download})},remove(){}}),body:{appendChild(){}}}};
}
const csvResponse=()=>({ok:true,headers:{get:()=> 'text/csv; charset=utf-8'},blob:async()=>({synthetic:true})});
test('CSV download uses current full filters without page and revokes its local URL',async()=>{
 let path,options;const runtime=downloadRuntime(async(p,o)=>{path=p;options=o;return csvResponse()});const {app}=setup(undefined,{changeId:undefined},runtime);app.box.value='created';app.filterState.value='READY';app.page.value=4;await app.exportCSV();
 assert.match(path,/box=created/);assert.match(path,/state=READY/);assert.doesNotMatch(path,/page=/);assert.equal(options.credentials,'same-origin');assert.equal(runtime.clicks.length,1);assert.equal(runtime.clicks[0].name,'change-execution-register.csv');assert.equal(runtime.removed[0],'blob:csv');
});
test('fixed change export sends only the selected change ID',async()=>{
 let path;const runtime=downloadRuntime(async p=>{path=p;return csvResponse()});const {app}=setup(undefined,{},runtime);await app.exportCSV();assert.equal(path,'/api/engineering/execution-tasks/export?change_id=change');
});
test('late CSV bytes cannot trigger a download after an account or filter changes',async()=>{
 for(const field of ['account','filter']){const late=deferred(),runtime=downloadRuntime(()=>late.promise),{app,props}=setup(undefined,{changeId:undefined},runtime);const pending=app.exportCSV();if(field==='account'){props.userId=2;await vue.nextTick()}else app.filterState.value='ACCEPTED';late.resolve(csvResponse());await pending;assert.equal(runtime.clicks.length,0);assert.equal(runtime.urls.length,0)}
});
test('rejected or malformed CSV clears stale task contents without creating a download',async()=>{
 for(const response of [{ok:false,status:404,json:async()=>({error:'revoked'})},{ok:true,headers:{get:()=> 'application/json'}}]){const runtime=downloadRuntime(async()=>response),{app,events}=setup(undefined,{},runtime);app.instructions.value='旧任务内容';await app.exportCSV();assert.equal(app.instructions.value,'');assert.equal(runtime.clicks.length,0);assert.ok(events.some(e=>e[0]==='invalid'))}
});

test('notification target opens the exact task even when it is absent from the current page',async()=>{
 const calls=[];const {app}=setup(async path=>{calls.push(path);return path==='engineering/execution-tasks/task'?task():{items:[],total:0}},{changeId:undefined,initialTask:'task'});
 await app.load();assert.equal(app.rows.value.length,0);assert.equal(app.selected.value.id,'task');assert.equal(calls.length,2);
});
test('late list completion loads the new account once and does not repeat empty results',async()=>{
 const late=deferred(),calls=[];const {app,props}=setup(async path=>{calls.push(path);return calls.length===1?late.promise:{items:[],total:0}},{changeId:undefined});
 const pending=app.load();props.userId=2;late.resolve({items:[{id:'old'}],total:1});await pending;await vue.nextTick();
 assert.equal(calls.length,2);assert.equal(app.rows.value.length,0);assert.equal(app.pending.value,false);
 props.disabled=true;await vue.nextTick();props.disabled=false;await vue.nextTick();assert.equal(calls.length,2);
});
test('late detail completion loads a changed fixed change instead of leaving an empty panel',async()=>{
 const late=deferred(),calls=[];const {app,props}=setup(async path=>{calls.push(path);return calls.length===1?late.promise:{...context(),change_id:'next'}});
 const pending=app.open({id:'task'});props.changeId='next';late.resolve(task());await pending;
 assert.equal(calls[1],'engineering/changes/next/execution-tasks');assert.equal(app.context.value.change_id,'next');assert.equal(app.selected.value,null);
});
test('late CSV completion reloads the new target and never downloads previous-account bytes',async()=>{
 const late=deferred(),runtime=downloadRuntime(()=>late.promise),calls=[];const {app,props}=setup(async path=>{calls.push(path);return {items:[],total:0}},{changeId:undefined},runtime);
 const pending=app.exportCSV();props.userId=2;late.resolve(csvResponse());await pending;
 assert.equal(runtime.clicks.length,0);assert.equal(calls.length,1);assert.equal(app.pending.value,false);
});
test('identity reload waits for an independently disabled parent then executes only once',async()=>{
 const late=deferred();let calls=0;const {app,props}=setup(async()=>++calls===1?late.promise:{items:[],total:0},{changeId:undefined});
 const pending=app.load();props.disabled=true;props.userId=2;late.resolve({items:[],total:0});await pending;assert.equal(calls,1);
 props.disabled=false;await new Promise(resolve=>setImmediate(resolve));assert.equal(calls,2);assert.equal(app.pending.value,false);
 props.disabled=true;await vue.nextTick();props.disabled=false;await vue.nextTick();assert.equal(calls,2);
});
test('a newer notification target supersedes an in-flight detail and opens the new task',async()=>{
 const late=deferred(),calls=[];const {app,props}=setup(async path=>{calls.push(path);if(path==='engineering/execution-tasks/old')return late.promise;if(path==='engineering/execution-tasks/next')return {...task(),id:'next'};return {items:[],total:0}},{changeId:undefined,initialTask:'old'});
 const pending=app.load();await Promise.resolve();props.initialTask='next';late.resolve({...task(),id:'old'});await pending;
 assert.equal(app.selected.value.id,'next');assert.equal(calls.filter(path=>path==='engineering/execution-tasks/next').length,1);
});
test('late mutation completion reloads current identity without saving its old receipt',async()=>{
 const late=deferred(),calls=[];const {app,props}=setup(async(path,data)=>{calls.push(path);if(data)return late.promise;return path==='engineering/execution-tasks/task'?task():{items:[],total:0}},{changeId:undefined});
 await app.open({id:'task'});app.text.value='完成说明';const pending=app.act('COMPLETE');props.userId=2;late.resolve({...task(),sequence:1,state:'READY'});await pending;
 assert.equal(app.selected.value,null);assert.match(calls.at(-1),/^engineering\/execution-tasks\?/);assert.equal(app.text.value,'');
});
test('revoked exact notification target clears the page and stops without an automatic retry loop',async()=>{
 let calls=0;const {app,events}=setup(async path=>{calls++;if(path==='engineering/execution-tasks/task')throw Error('目标已不可访问');return {items:[{id:'other'}],total:1}},{changeId:undefined,initialTask:'task'});
 await app.load();assert.equal(calls,2);assert.equal(app.rows.value.length,0);assert.equal(app.selected.value,null);assert.ok(events.some(row=>row[0]==='invalid'));
});
