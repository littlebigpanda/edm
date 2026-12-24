// Actual Vue setup/SSR with synthetic operational data. No browser or server access.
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
 const source=compileScript(descriptor,{id:'operations-test',inlineTemplate:ssr,templateOptions:{ssr}}).content;
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,AbortController,FormData,Blob,console,...runtime});
 return module.exports.default;
}
const stamp='2026-10-22T06:00:00Z';
const reminder=(extra={})=>({enabled:true,status:'ok',last_attempt_at:stamp,last_success_at:stamp,scanned:9,created:2,error_count:0,consecutive_failures:0,last_error_code:'INTERNAL_REMINDER_CODE',...extra});
const instance=(extra={})=>({id:'private-instance-id',pid:543210,status:'healthy',started_at:stamp,last_seen_at:stamp,last_progress_at:stamp,phase:'idle',phase_started_at:stamp,phase_deadline_at:null,stopped_at:null,last_error_code:'INTERNAL_SERVICE_CODE',consecutive_errors:0,reminders:reminder(),...extra});
const service=(extra={})=>({key:'engineering',label:'工程后台服务',status:'healthy',available_instances:1,instance_count:1,instances:[instance()],...extra});
const data=(extra={})=>({status:'ok',checked_at:stamp,database:true,disk:{free_bytes:10737418240,total_bytes:107374182400},preview_jobs:{PENDING:0},expired_leases:0,engineering_jobs:{},maintenance:false,warnings:[],limits:[],backup:{last_completed_at:stamp,last_completed_target:'synthetic-backup-point',last_event:'backup.completed',last_event_at:stamp,files:4,seconds:2},workers:{checked_at:stamp,maintenance:false,services:[service()],thresholds:{idle_stale_seconds:90,busy_stale_seconds:240,queue_wait_seconds:300}},queues:[{key:'preview',label:'三维预览',paused:false,pending_count:2,oldest_pending_at:stamp,oldest_wait_seconds:360,warning:true,threshold_seconds:300,age_basis:'source_iteration'}],...extra});
const response=(body,status=200)=>({ok:status<400,status,json:async()=>body});
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(fetch=async()=>response(data())){
 const cleanup=[],app=compiled('App.vue',false,cleanup,{fetch}).setup({}, {expose(){}});
 app.user.value={id:1,name:'测试管理员',role:'admin'};app.boot.value={manage:true,scopes:[],actions:[]};app.nav.value='operations';
 return {app,unmount:()=>cleanup.forEach(fn=>fn())};
}
async function render(value=data(),props={}){return renderToString(createSSRApp(compiled('OperationsView.vue',true),{data:value,busy:false,...props}))}
test('authorized operations request uses credentials and a cancellable no-store GET',async()=>{
 let request;const {app}=setup(async(path,options)=>{request={path,options};return response(data())});await app.loadOperations();assert.equal(request.path,'/api/operations');assert.equal(request.options.credentials,'same-origin');assert.equal(request.options.cache,'no-store');assert.ok(request.options.signal);assert.equal(request.options.method,undefined);assert.equal(app.operationsData.value.database,true);assert.equal(app.operationsPending.value,false);
});
test('operations navigation uses dedicated loading and permits later safe cancellation',async()=>{
 const late=deferred();const {app}=setup(()=>late.promise);app.nav.value='library';const pending=app.navigate('operations');assert.equal(app.operationsPending.value,true);assert.equal(app.busy.value,false);app.nav.value='engineering';late.resolve(response(data()));await pending;assert.equal(Object.keys(app.operationsData.value).length,0);
});
test('missing identity management permission or required password change prevents status reads',async()=>{
 for(const field of ['user','manage','password','page']){let calls=0;const {app}=setup(async()=>{calls++;return response(data())});if(field==='user')app.user.value=null;if(field==='manage')app.boot.value.manage=false;if(field==='password')app.user.value.must_change_password=true;if(field==='page')app.nav.value='library';await app.loadOperations();assert.equal(calls,0);assert.equal(Object.keys(app.operationsData.value).length,0)}
});
test('refresh clears previous service and backup results before the next response',async()=>{
 const late=deferred();const {app}=setup(()=>late.promise);app.operationsData.value=data();const pending=app.loadOperations();assert.equal(Object.keys(app.operationsData.value).length,0);assert.equal(app.operationsPending.value,true);late.resolve(response(data()));await pending;assert.equal(app.operationsData.value.backup.last_completed_target,'synthetic-backup-point');
});
test('duplicate refresh requests are coalesced while the first is pending',async()=>{
 const late=deferred();let count=0;const {app}=setup(()=>{count++;return late.promise});const pending=app.loadOperations();await app.loadOperations();assert.equal(count,1);late.resolve(response(data()));await pending;
});
test('permission rejection clears old operational metadata and hides server internals',async()=>{
 const {app}=setup(async()=>response({error:'PRIVATE_PATH_STACK_TRACE'},404));app.operationsData.value=data();await app.loadOperations();assert.equal(Object.keys(app.operationsData.value).length,0);assert.match(app.operationsError.value,/管理员权限/);assert.doesNotMatch(app.operationsError.value,/PRIVATE/);
});
test('maintenance rejection displays the specific maintenance message and clears healthy data',async()=>{
 const {app}=setup(async()=>response({error:'正在备份维护，请稍后重试'},503));app.operationsData.value=data();await app.loadOperations();assert.equal(Object.keys(app.operationsData.value).length,0);assert.match(app.operationsError.value,/正在备份维护/);assert.equal(app.operationsPending.value,false);
});
test('HTML failures and malformed responses show a neutral retry message without internal details',async()=>{
 for(const fetch of [async()=>({ok:false,status:503,json:async()=>{throw Error('HTML_INTERNAL')}}),async()=>response({disk:{free_bytes:1}}),async()=>{throw Error('NETWORK_INTERNAL')}]){const {app}=setup(fetch);await app.loadOperations();assert.equal(Object.keys(app.operationsData.value).length,0);assert.match(app.operationsError.value,/稍后刷新/);assert.doesNotMatch(app.operationsError.value,/INTERNAL/)}
});
test('account change aborts previous request and discards its late successful response',async()=>{
 const late=deferred();let signal;const {app}=setup(async(_,options)=>{signal=options.signal;return late.promise});const pending=app.loadOperations();app.user.value={id:2,name:'新管理员',role:'admin'};assert.equal(signal.aborted,true);late.resolve(response(data()));await pending;assert.equal(Object.keys(app.operationsData.value).length,0);assert.equal(app.user.value.id,2);
});
test('old-account unauthorized response cannot log out a newly selected account',async()=>{
 const late=deferred();const {app}=setup(()=>late.promise);const pending=app.loadOperations();app.user.value={id:2,name:'新管理员',role:'admin'};late.resolve(response({error:'expired'},401));await pending;assert.equal(app.user.value.id,2);assert.equal(app.nav.value,'operations');
});
test('management removal clears current status synchronously and rejects late refill',async()=>{
 const late=deferred();const {app}=setup(()=>late.promise);app.operationsData.value=data();const pending=app.loadOperations();app.boot.value.manage=false;late.resolve(response(data()));await pending;assert.equal(Object.keys(app.operationsData.value).length,0);assert.equal(app.operationsPending.value,false);
});
test('navigating away and back cannot revive an earlier response over a fresh check',async()=>{
 const late=deferred();let calls=0;const {app}=setup(()=>++calls===1?late.promise:Promise.resolve(response(data({checked_at:'2026-10-22T07:00:00Z'}))));const pending=app.loadOperations();app.nav.value='library';app.nav.value='operations';await app.loadOperations();late.resolve(response(data()));await pending;assert.equal(app.operationsData.value.checked_at,'2026-10-22T07:00:00Z');
});
test('identity changes while response JSON is loading discard its private body',async()=>{
 const late=deferred();const {app}=setup(async()=>({ok:true,status:200,json:()=>late.promise}));const pending=app.loadOperations();await Promise.resolve();app.user.value={id:2,role:'admin'};late.resolve(data());await pending;assert.equal(Object.keys(app.operationsData.value).length,0);
});
test('explicit workspace reset invalidates pending operational requests even for the same account',async()=>{
 const late=deferred();const {app}=setup(()=>late.promise);const pending=app.loadOperations();app.resetWorkspace();app.boot.value.manage=true;app.nav.value='operations';late.resolve(response(data()));await pending;assert.equal(Object.keys(app.operationsData.value).length,0);
});
test('current-session expiry clears the workspace and requests normal login',async()=>{
 const {app}=setup(async()=>response({error:'expired'},401));await app.loadOperations();assert.equal(app.user.value,null);assert.equal(app.nav.value,'library');assert.equal(Object.keys(app.operationsData.value).length,0);assert.match(app.error.value,/重新登录/);
});
test('password reset requirement removes operational information and enters required password change',async()=>{
 const {app}=setup(async()=>response({code:'password_change_required'},403));await app.loadOperations();assert.equal(app.user.value.must_change_password,true);assert.equal(Object.keys(app.operationsData.value).length,0);
});
test('unmount aborts request and late result cannot restore operational data',async()=>{
 const late=deferred();let signal;const view=setup(async(_,options)=>{signal=options.signal;return late.promise});const pending=view.app.loadOperations();view.unmount();late.resolve(response(data()));await pending;assert.equal(signal.aborted,true);assert.equal(Object.keys(view.app.operationsData.value).length,0);
});
test('loading and error SSR hide stale backup and service cards completely',async()=>{
 for(const props of [{busy:true},{error:'正在备份维护，请稍后重试。'}]){const html=await render(data(),props);assert.doesNotMatch(html,/synthetic-backup-point|工程后台服务|本次检查未发现告警/);assert.match(html,props.busy?/正在重新核对/:/正在备份维护/)}
});
test('empty SSR explains missing inspection instead of claiming normal operation',async()=>{
 const html=await render({});assert.match(html,/尚未取得运行状态/);assert.doesNotMatch(html,/连接正常|本次检查未发现告警/);
});
test('all worker states render distinct Chinese operational meanings',async()=>{
 for(const [status,label] of [['unknown','尚未确认服务就绪'],['healthy','运行中'],['busy','正在处理任务'],['stopped','已停止'],['stale','心跳延迟或失联'],['paused','维护暂停'],['degraded','运行异常']]){const value=data();value.workers.services=[service({status,instances:[]})];const html=await render(value);assert.ok(html.includes(label),status)}
});
test('a healthy instance and historical lost instance retain one available service',async()=>{
 const value=data();value.workers.services=[service({available_instances:1,instance_count:2,instances:[instance(),instance({id:'old',status:'stale',last_seen_at:'2026-10-21T06:00:00Z'})]})];const html=await render(value);assert.match(html,/可用实例 <strong[^>]*>1<\/strong> \/ 已记录 2/);assert.match(html,/历史失联记录不等于全部服务停止/);assert.match(html,/运行中/);assert.match(html,/心跳延迟或失联/);
});
test('reminder disabled and never scanned states are clearly different',async()=>{
 for(const [settings,label] of [[{enabled:false,status:'never'},'自动提醒已关闭'],[{enabled:true,status:'never'},'尚无扫描记录']]){const value=data();value.workers.services=[service({instances:[instance({reminders:reminder(settings)})]})];const html=await render(value);assert.ok(html.includes(label));assert.ok(!html.includes(settings.enabled?'自动提醒已关闭':'尚无扫描记录'))}
});
test('failed reminder scans retain last success and display safe failure counts only',async()=>{
 const value=data();value.workers.services=[service({instances:[instance({consecutive_errors:2,reminders:reminder({status:'failed',error_count:3,consecutive_failures:2})})]})];const html=await render(value);assert.match(html,/最近扫描失败/);assert.match(html,/最近成功扫描/);assert.match(html,/最近批次失败 3 项/);assert.doesNotMatch(html,/INTERNAL_REMINDER_CODE|INTERNAL_SERVICE_CODE|private-instance-id|543210/);
});
test('queue displays source-based age approximation and retry boundary without precise wait claims',async()=>{
 const html=await render();assert.match(html,/最早来源迭代/);assert.match(html,/最长任务年龄：6 分钟/);assert.match(html,/重试不重置/);assert.match(html,/不表示本次进入队列后的精确等待时长/);assert.match(html,/5 分钟 提示阈值/);
});
test('paused interface queue is shown as paused without an active backlog warning',async()=>{
 const value=data({queues:[{key:'ERP',label:'标准接口',paused:true,pending_count:5,oldest_pending_at:stamp,oldest_wait_seconds:900,warning:true,threshold_seconds:300,age_basis:'created_at'}]});const html=await render(value);assert.match(html,/已暂停/);assert.match(html,/最早任务创建/);assert.doesNotMatch(html,/需要核对积压/);
});
test('unknown service and malformed timestamps cannot appear as healthy or Invalid Date',async()=>{
 const value=data();value.workers.services=[service({status:'unexpected-internal',instances:[instance({last_seen_at:'bad-date',last_progress_at:null})]})];const html=await render(value);assert.match(html,/状态待核对/);assert.doesNotMatch(html,/unexpected-internal|Invalid Date/);
});
test('operations SSR preserves exact ninety-second stale threshold and snapshot semantics',async()=>{
 const html=await render();assert.match(html,/1 分钟 30 秒/);assert.match(html,/状态以本次检查时间为准/);assert.match(html,/本次检查未发现告警/);assert.doesNotMatch(html,/业务服务可用/);
});
test('missing worker data is reported as not yet checked and does not hide existing backup facts',async()=>{
 const html=await render(data({workers:null,queues:[]}));assert.match(html,/尚无后台服务检查记录/);assert.match(html,/尚无积压检查记录/);assert.match(html,/synthetic-backup-point/);
});
test('role or action changes clear operational data even before bootstrap management flags update',async()=>{
 for(const key of ['role','actions']){const late=deferred();const {app}=setup(()=>late.promise);const pending=app.loadOperations();app.user.value[key]=key==='role'?'engineer':['view'];late.resolve(response(data()));await pending;assert.equal(Object.keys(app.operationsData.value).length,0)}
});
test('only current service scans are expanded while historical failure records stay in startup details',async()=>{
 const value=data();value.workers.services=[service({instance_count:2,instances:[instance(),instance({id:'old',status:'stopped',last_seen_at:'2026-10-21T01:00:00Z',reminders:reminder({status:'failed',error_count:8,consecutive_failures:4})})]})];const html=await render(value);const outsideDetails=html.replace(/<details[\s\S]*?<\/details>/g,'');assert.match(outsideDetails,/当前服务扫描记录 1/);assert.doesNotMatch(outsideDetails,/最近扫描失败|失败 8 项/);assert.match(html,/<details[\s\S]*历史批次失败 8 项[\s\S]*<\/details>/);
});
test('latest historical success is labelled as historical when all instances are unavailable',async()=>{
 const value=data();value.workers.services=[service({status:'stale',available_instances:0,instances:[instance({status:'stale'})]})];const html=await render(value);assert.match(html,/最近历史扫描记录/);assert.match(html,/历史扫描成功不代表当前自动提醒正常/);
});
test('one-shot execution remains in history and cannot replace current service heartbeat or scan summary',async()=>{
 const onceTime='2026-10-22T09:00:00Z',value=data();value.workers.services=[service({instance_count:2,instances:[instance({id:'once',run_mode:'once',last_seen_at:onceTime,last_progress_at:onceTime,reminders:reminder({last_attempt_at:onceTime,last_success_at:onceTime,scanned:77,created:33})}),instance()]})];const html=await render(value),summary=html.replace(/<details[\s\S]*?<\/details>/g,'');assert.match(html,/一次执行/);assert.match(html,/常驻服务/);assert.match(summary,/最近批次检查 9 个任务/);assert.doesNotMatch(summary,/17:00:00|检查 77 个任务|新增 33 条提醒/);
});
test('one-shot history alone does not establish permanent service readiness or current reminder activity',async()=>{
 const value=data();value.workers.services=[service({status:'unknown',available_instances:0,instances:[instance({run_mode:'once'})]})];const html=await render(value),summary=html.replace(/<details[\s\S]*?<\/details>/g,'');assert.match(summary,/尚未确认服务就绪/);assert.match(summary,/尚无成功运行记录/);assert.match(summary,/最近心跳：尚无记录/);assert.match(summary,/尚无常驻工程服务扫描记录/);assert.doesNotMatch(summary,/当前服务扫描记录|最近扫描成功/);
});
