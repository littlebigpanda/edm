// Real Vue component setup and SSR, synthetic responses; no browser or live requests.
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
 const source=compileScript(descriptor,{id:'issue-due-notices',inlineTemplate:ssr,templateOptions:{ssr}}).content;
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mount.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,AbortController,console,...runtime});
 return module.exports.default;
}
const stamp='2026-10-29T01:00:00Z';
const row=(extra={})=>({id:1,issue_id:'issue',sequence:2,title:'合成图纸问题',document_code:'SYN-001',revision:'A',state:'IN_PROGRESS',due_date:'2026-10-28',reminder_on:'2026-10-29',created_at:stamp,read_at:null,action:'DUE',kind:'DUE',text:'请核对当前待办。',assignee:{id:3,name:'合成负责人'},target_action:'HANDLE',...extra});
const feed=(items=[row()],extra={})=>({items,total:items.length,page:1,page_size:25,upper:100,box:'unread',...extra});
const detail=(extra={})=>({id:'issue',sequence:2,state:'IN_PROGRESS',due_date:'2026-10-28',assignee:{id:3},...extra});
function setup(name='IssueDueNotices.vue',api=async()=>feed(),extra={},runtime={}){
 const cleanup=[],mount=[],events=[],props=vue.reactive({api,userId:1,userRole:'engineer',revision:0,...extra});
 const app=compiled(name,false,cleanup,mount,runtime).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,mount:()=>Promise.all(mount.map(fn=>fn())),unmount:()=>cleanup.forEach(fn=>fn())};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
const flush=async()=>{await vue.nextTick();await Promise.resolve();await vue.nextTick()};

test('due inbox has a dedicated endpoint and preserves the observed paging boundary',async()=>{
 const paths=[],{app}=setup(undefined,async path=>{paths.push(path);return feed([row()],{page:path.includes('page=2')?2:1})});
 await app.load();app.page.value=2;await app.load();
 assert.equal(paths[0],'issue-due-notices?box=unread&page=1');assert.match(paths[1],/page=2&upper=100/);assert.equal(app.rows.value.length,1);
});
test('explicit refresh resets the boundary while keeping the requested inbox',async()=>{
 const paths=[],{app}=setup(undefined,async path=>{paths.push(path);return feed([],{box:path.includes('box=all')?'all':'unread'})});
 await app.load();app.box.value='all';app.page.value=8;await app.load(true);
 assert.equal(paths[1],'issue-due-notices?box=all&page=1');assert.equal(app.box.value,'all');
});
test('refresh removes old private titles and counts before awaiting its response',async()=>{
 const late=deferred();let calls=0;const {app}=setup(undefined,async()=>++calls===1?feed():late.promise);
 await app.load();const pending=app.load(true);assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);
 late.resolve(feed([]));await pending;assert.equal(app.busy.value,false);
});
test('invalid feed metadata and invalid task identity never become actionable rows',async()=>{
 for(const value of [{items:null},{box:'all'},{page:9},{page_size:50},{total:-1},{upper:null},{items:[row({id:'1'})]},{items:[row({sequence:'2'})]},{items:[row({target_action:'CONFIRM'})]},{items:[row({due_date:'bad'})]},{items:[row({read_at:'bad'})]},{items:[row(),row()]}]){
  const {app}=setup(undefined,async()=>feed([row()],value));await app.load();assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);assert.match(app.error.value,/不匹配/);assert.equal(app.busy.value,false);
 }
});
test('page read writes exactly the unread displayed IDs then reloads the current box',async()=>{
 const calls=[],{app,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return data?{updated:1}:feed([row(),row({id:2,read_at:stamp})])});
 await app.load();await app.readPage();assert.equal(calls[1].path,'issue-due-notices/read');assert.deepEqual([...calls[1].data.ids],[1]);assert.equal(calls.length,3);assert.equal(events.filter(value=>value[0]==='read').length,1);
});
test('opening a due reminder checks current issue and phase before exact sequence navigation',async()=>{
 const calls=[],{app,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return path==='drawing-issues/issue'?detail({sequence:5}):data?{updated:1}:feed()});
 await app.load();await app.open(app.rows.value[0]);assert.equal(calls[1].path,'drawing-issues/issue');assert.equal(calls[2].path,'issue-due-notices/read');
 assert.deepEqual(JSON.parse(JSON.stringify(events.at(-1))),['open',{issue_id:'issue',sequence:2}]);assert.ok(calls.every(call=>!call.data?.action));
});
test('already read due reminder still checks the server phase and does not silently bypass expiry',async()=>{
 const calls=[],{app,events}=setup(undefined,async(path,data)=>{calls.push({path,data});if(data)throw Error('提醒阶段已失效');return path==='drawing-issues/issue'?detail():feed([row({read_at:stamp})])});
 await app.load();await app.open(app.rows.value[0]);assert.equal(calls[2].path,'issue-due-notices/read');assert.equal(app.rows.value.length,0);assert.equal(events.length,0);assert.match(app.error.value,/失效/);
});
test('changed issue state deadline assignee or source cannot navigate or mark the notice read',async()=>{
 for(const value of [{id:'other'},{sequence:1},{sequence:'2'},{state:'RESOLVED'},{due_date:'2026-10-30'},{assignee:{id:4}}]){
  const calls=[],{app,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return path==='drawing-issues/issue'?detail(value):feed()});await app.load();await app.open(app.rows.value[0]);
  assert.equal(calls.length,2);assert.equal(events.length,0);assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);assert.match(app.error.value,/已变化/);
 }
});
test('permission rejection while marking the page clears all rows and permits a fresh load',async()=>{
 const {app,events}=setup(undefined,async(_,data)=>{if(data)throw Error('权限已撤回');return feed()});await app.load();await app.readPage();assert.equal(app.rows.value.length,0);assert.equal(events.length,0);assert.equal(app.busy.value,false);await app.load(true);assert.equal(app.rows.value.length,1);
});
test('account and same-account role changes clear content synchronously and reject old row clicks',async()=>{
 for(const field of ['userId','userRole']){
  const late=deferred(),calls=[],{app,props}=setup(undefined,async path=>{calls.push(path);return calls.length===1?feed():late.promise});await app.load();const old=app.rows.value[0];props[field]=field==='userId'?2:'controller';assert.equal(app.rows.value.length,0);await app.open(old);assert.equal(calls.length,2);late.resolve(feed([]));await flush();
 }
});
test('late list response cannot fill the new account and the new inbox loads once',async()=>{
 const late=deferred();let count=0;const {app,props}=setup(undefined,async()=>++count===1?late.promise:feed([]));const pending=app.load();props.userId=2;late.resolve(feed());await pending;assert.equal(count,2);assert.equal(app.rows.value.length,0);assert.equal(app.busy.value,false);
});
test('identity change during current issue lookup prevents the old notice read and navigation',async()=>{
 const late=deferred(),calls=[],{app,props,events}=setup(undefined,async(path,data)=>{calls.push({path,data});return path==='drawing-issues/issue'?late.promise:feed()});await app.load();const pending=app.open(app.rows.value[0]);props.userId=2;late.resolve(detail());await pending;assert.equal(calls.filter(call=>call.data).length,0);assert.equal(events.length,0);assert.equal(calls.length,3);
});
test('identity change during read response cannot emit old-account read or navigation events',async()=>{
 const late=deferred(),{app,props,events}=setup(undefined,async(path,data)=>data?late.promise:path==='drawing-issues/issue'?detail():feed());await app.load();const pending=app.open(app.rows.value[0]);await Promise.resolve();props.userRole='production';late.resolve({updated:1});await pending;assert.equal(events.length,0);assert.equal(app.busy.value,false);
});
test('double clicks and old non-displayed rows cannot start duplicate writes',async()=>{
 const late=deferred();let writes=0;const {app}=setup(undefined,async(_,data)=>{if(data){writes++;return late.promise}return feed()});await app.load();await app.open(row());assert.equal(writes,0);const pending=app.readPage();await app.readPage();await app.open(app.rows.value[0]);assert.equal(writes,1);late.resolve({updated:1});await pending;
});
test('unmount prevents late list results and read completion from restoring content or navigation',async()=>{
 const late=deferred(),view=setup(undefined,()=>late.promise);const pending=view.app.load();view.unmount();late.resolve(feed());await pending;assert.equal(view.app.rows.value.length,0);assert.equal(view.events.length,0);
 const read=deferred(),other=setup(undefined,async(path,data)=>data?read.promise:path==='drawing-issues/issue'?detail():feed());await other.app.load();const opening=other.app.open(other.app.rows.value[0]);await Promise.resolve();other.unmount();read.resolve({updated:1});await opening;assert.equal(other.events.length,0);
});
test('due inbox SSR explains recipients and read semantics without implicit processing buttons',async()=>{
 const html=await renderToString(createSSRApp(compiled('IssueDueNotices.vue',true),{api:async()=>{},userId:1}));assert.match(html,/问题办理提醒/);assert.match(html,/按北京时间/);assert.match(html,/处理和确认仍须在问题中办理/);assert.match(html,/待确认问题提醒原反馈人/);assert.doesNotMatch(html,/提交处理|确认关闭/);
});

function indicatorRuntime(){const removed=[],listeners=[],intervals=[];return {removed,listeners,intervals,document:{visibilityState:'visible',addEventListener:(...args)=>listeners.push(args),removeEventListener:(...args)=>removed.push(args)},setInterval:fn=>{intervals.push(fn);return 77},clearInterval:id=>removed.push(id)}}
test('indicator uses only due count and refreshes after explicit read revision',async()=>{
 const runtime=indicatorRuntime(),paths=[],{app,props}=setup('IssueDueNoticeIndicator.vue',async path=>{paths.push(path);return {unread:3}},undefined,runtime);await app.refresh();props.revision++;await flush();assert.equal(app.count.value,3);assert.deepEqual(paths,['issue-due-notices/unread','issue-due-notices/unread']);
});
test('indicator rejects malformed counts and clears a previously successful count after failure',async()=>{
 for(const value of [-1,'1',null,1.5]){let calls=0;const {app}=setup('IssueDueNoticeIndicator.vue',async()=>({unread:++calls===1?5:value}),undefined,indicatorRuntime());await app.refresh();await app.refresh();assert.equal(app.count.value,0);assert.equal(app.unavailable.value,true)}
});
test('indicator aborts old-account count and never permits it to overwrite the new account',async()=>{
 const late=deferred();let calls=0,signal;const {app,props}=setup('IssueDueNoticeIndicator.vue',async(_,a,b,s)=>{if(++calls===1){signal=s;return late.promise}return {unread:2}},undefined,indicatorRuntime());const pending=app.refresh();props.userId=2;assert.equal(signal.aborted,true);late.resolve({unread:99});await pending;await flush();assert.equal(app.count.value,2);
});
test('hidden page pauses polling and role changes clear the previously shown count',async()=>{
 const runtime=indicatorRuntime();let calls=0;const {app,props}=setup('IssueDueNoticeIndicator.vue',async()=>({unread:++calls}),undefined,runtime);await app.refresh();runtime.document.visibilityState='hidden';props.userRole='controller';await app.refresh();assert.equal(calls,1);assert.equal(app.count.value,0);runtime.document.visibilityState='visible';await app.refresh();assert.equal(calls,2);
});
test('indicator mount and unmount manage one minute timer visibility listener and pending request',async()=>{
 const runtime=indicatorRuntime(),late=deferred(),view=setup('IssueDueNoticeIndicator.vue',()=>late.promise,undefined,runtime);view.mount();assert.equal(runtime.intervals.length,1);assert.equal(runtime.listeners[0][0],'visibilitychange');view.unmount();late.resolve({unread:7});await flush();assert.ok(runtime.removed.includes(77));assert.equal(view.app.count.value,0);
});
test('App reuses exact issue sequence navigation and resets the separate due count revision',()=>{
 const {app}=setup('App.vue');app.issueDueNoticeRevision.value=4;app.openIssueNotice({issue_id:'issue',sequence:3});assert.equal(app.nav.value,'issues');assert.equal(app.issueTarget.value,'issue');assert.equal(app.issueNoticeSequence.value,3);app.openIssue('other');assert.equal(app.issueNoticeSequence.value,undefined);app.resetWorkspace();assert.equal(app.issueDueNoticeRevision.value,0);
 const source=readFileSync(new URL('../web/src/App.vue',import.meta.url),'utf8');assert.match(source,/IssueDueNotices v-if="nav==='issue-due-notices'"/);assert.match(source,/:user-role="user.role" :revision="issueDueNoticeRevision"/);
});

const scan=(extra={})=>({enabled:true,status:'ok',last_attempt_at:stamp,last_success_at:stamp,scanned:7,created:2,error_count:0,consecutive_failures:0,...extra});
const worker=(extra={})=>({id:'synthetic-worker',run_mode:'continuous',status:'healthy',started_at:stamp,last_seen_at:stamp,last_progress_at:stamp,phase:'reminders',reminders:scan(),...extra});
const operations=instances=>({database:true,disk:{free_bytes:100,total_bytes:200},backup:{},warnings:[],preview_jobs:{},limits:[],workers:{services:[{key:'engineering',label:'工程后台服务',status:'healthy',available_instances:1,instance_count:instances.length,instances}]}});
async function renderOperations(instances){return renderToString(createSSRApp(compiled('OperationsView.vue',true),{data:operations(instances),busy:false}))}
function headingPosition(html,label){const found=html.match(new RegExp('<h4[^>]*>'+label+'</h4>'));assert.ok(found,'missing operational heading '+label);return found.index}
test('operations keeps a failed issue scan visible beside a successful execution scan',async()=>{
 const html=await renderOperations([worker({issue_reminders:scan({status:'failed',error_count:2,consecutive_failures:3})})]);const execution=html.slice(headingPosition(html,'落实期限提醒扫描'),headingPosition(html,'问题期限提醒扫描'));const issue=html.slice(headingPosition(html,'问题期限提醒扫描'));assert.match(execution,/最近扫描成功/);assert.match(issue,/最近扫描失败/);assert.match(issue,/连续失败 3 次/);assert.match(issue,/检查 7 个问题/);
});
test('operations does not fabricate a successful issue scan when the field is absent',async()=>{
 const html=await renderOperations([worker()]);const issue=html.slice(headingPosition(html,'问题期限提醒扫描'));assert.match(issue,/暂时无法确认自动扫描情况/);assert.doesNotMatch(issue,/最近扫描成功/);
});
test('historical stopped issue scan cannot be presented as healthy current automation',async()=>{
 const html=await renderOperations([worker({status:'stopped',issue_reminders:scan()})]);const issue=html.slice(headingPosition(html,'问题期限提醒扫描'));assert.match(issue,/最近历史扫描记录/);assert.match(issue,/历史扫描成功不代表当前自动提醒正常/);assert.doesNotMatch(issue,/当前服务扫描记录/);
});

const approvalRow=()=>({id:8,approval_id:103,document_id:'drawing',iteration_id:'A1',snapshot_hash:'fixed-snapshot',stage:'REVIEW',read_at:null});
test('drawing approval inbox uses notice-bound open and emits its verified snapshot',async()=>{
 const calls=[],r=approvalRow(),{app,events}=setup('ApprovalDueInbox.vue',async(path,data)=>{calls.push({path,data});return {target:r}});
 await app.handle(r);assert.equal(calls[0].path,'approval-due-notices/8/open');
 assert.equal(events.at(-1)[0],'open');assert.equal(events.at(-1)[1].approval_id,103);
});
test('obsolete approval notice cannot navigate or retain prior text',async()=>{
 const r=approvalRow(),{app,events}=setup('ApprovalDueInbox.vue',async()=>({target:{...r,snapshot_hash:'other'}}));
 app.rows.value=[r];await app.handle(r);assert.equal(events.length,0);assert.equal(app.rows.value.length,0);assert.ok(app.error.value);
});
test('drawing approval page read submits only unread IDs and refreshes the inbox',async()=>{
 const calls=[],{app}=setup('ApprovalDueInbox.vue',async(path,data)=>{calls.push({path,data});return feed([])});
 app.rows.value=[approvalRow(),{...approvalRow(),id:9,read_at:'seen'}];await app.handle();
 assert.equal(calls[0].path,'approval-due-notices/read');assert.deepEqual([...calls[0].data.ids],[8]);
 assert.match(calls[1].path,/approval-due-notices[?]/);
});
test('leaving the drawing approval inbox discards a late personal list',async()=>{
 const late=deferred(),{app,unmount}=setup('ApprovalDueInbox.vue',()=>late.promise);
 const pending=app.load();unmount();late.resolve(feed([approvalRow()]));await pending;assert.equal(app.rows.value.length,0);
});
const baseApproval=()=>({id:103,status:'REVIEW',hash:'fixed-snapshot',deadlines:{version:16,assignment_version:2,can_manage:true,review_due_on:'2026-11-10',approval_due_on:null}});
test('approval deadline edits bind stage, assignment, snapshot and prior deadline',async()=>{
 const calls=[],{app,events}=setup('ApprovalDeadlinePanel.vue',async(path,data)=>{calls.push({path,data})},{approval:baseApproval()});
 app.edit();assert.equal(app.day.value,'2026-11-10');app.day.value='';app.reason.value='重新安排';await app.save();
 assert.equal(calls[0].path,'approvals/103/deadline');assert.equal(calls[0].data.due_on,null);assert.equal(calls[0].data.version,16);
 assert.equal(calls[0].data.assignment_version,2);assert.equal(calls[0].data.snapshot_hash,'fixed-snapshot');assert.equal(events.at(-1)[0],'changed');
});
test('transfer during a drawing deadline edit invalidates the draft and its late response',async()=>{
 const late=deferred(),{app,props,events}=setup('ApprovalDeadlinePanel.vue',()=>late.promise,{approval:baseApproval()});
 app.edit();app.reason.value='因转办改期';const pending=app.save();props.approval.deadlines.assignment_version++;
 late.resolve({version:17});await pending;assert.equal(app.editing.value,false);assert.equal(events.length,0);
});
