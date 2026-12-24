// Component state and SSR only; no browser or real download.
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
const descriptor=parse(readFileSync(new URL('../web/src/FlowCenter.vue',import.meta.url),'utf8'),{filename:'FlowCenter.vue'}).descriptor;
function compile(ssr=false,source=descriptor){return ts.transpileModule(compileScript(source,{id:'flow-export',inlineTemplate:ssr,templateOptions:{ssr}}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText}
const code=compile();
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {resolve,promise}}
const listing=()=>({items:[{kind:'document',id:'one',status:'REVIEW',snapshot_hash:'sha',assignment_version:0,recipients:[]}],total:61,labels:{REVIEW:'待审核'},kinds:{document:'图纸审批',change:'工程配套审批'},page_size:30});
function setup(api=async()=>listing(),download=async()=>{},watch=()=>{}){
 const module={exports:{}},cleanup=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch}:name.endsWith('.vue')?{}:require(name),crypto,AbortController,URLSearchParams,console});
 const props={api,download,user:{id:1}},app=module.exports.default.setup(props,{expose(){},emit(){}});
 return {app,props,unmount(){cleanup.forEach(fn=>fn())}};
}

test('kind filter goes to listing and full export without the current page',async()=>{
 let listed,exported;const {app}=setup(async path=>{listed=path;return listing()},async(...args)=>{exported=args});
 app.flowKind.value='change';app.view.value='started';app.status.value='all';app.query.value='图纸';app.waitingHours.value='72';app.page.value=3;
 await app.load();await app.exportRegister();assert.match(listed,/page=3/);assert.match(listed,/kind=change/);
 const query=new URLSearchParams(exported[0].split('?')[1]);assert.equal(query.has('page'),false);assert.equal(query.get('view'),'started');assert.equal(query.get('kind'),'change');assert.equal(query.get('q'),'图纸');assert.equal(query.get('waiting_hours'),'72');assert.equal(exported[3](),true);
});
test('editing any filter disables export until that exact query finishes',async()=>{
 let downloads=0;const {app}=setup(undefined,async()=>{downloads++});await app.load();assert.equal(app.canExport.value,true);
 for(const [field,value] of [['query','new'],['flowKind','document'],['status','all'],['waitingHours','24']]){
  app[field].value=value;assert.equal(app.canExport.value,false);await app.exportRegister();await app.load();assert.equal(app.canExport.value,true);
 }assert.equal(downloads,0);
});
test('late list response does not enable export for newly edited controls',async()=>{
 const late=deferred();const {app}=setup(()=>late.promise);const pending=app.load();app.query.value='changed';late.resolve(listing());await pending;
 assert.equal(app.queryDirty.value,true);assert.equal(app.canExport.value,false);
});
test('mailboxes and empty results never enable approval export',async()=>{
 let downloads=0;const {app}=setup(async()=>({...listing(),total:0,items:[]}),async()=>{downloads++});await app.load();await app.exportRegister();assert.equal(downloads,0);
 for(const next of ['received','sent']){app.view.value=next;app.data.value=listing();app.appliedQuery.value=app.flowQuery();assert.equal(app.canExport.value,false)}
});
test('double click starts only one download',async()=>{
 const late=deferred();let downloads=0;const {app}=setup(undefined,async()=>{downloads++;await late.promise});await app.load();const pending=app.exportRegister();await app.exportRegister();assert.equal(downloads,1);late.resolve();await pending;assert.match(app.notice.value,/全部审批台账/);
});
test('delivery guard stops a response after filter change or account switch',async()=>{
 let guard;const late=deferred();const {app,props}=setup(undefined,async(_path,_filename,_data,current)=>{guard=current;await late.promise});await app.load();const pending=app.exportRegister();
 assert.equal(guard(),true);props.user.id=2;assert.equal(guard(),false);props.user.id=1;app.query.value='other';assert.equal(guard(),false);late.resolve();await pending;assert.equal(app.notice.value,'');
});
test('delivery guard stops a response after page refresh or unmount',async()=>{
 let guard;const late=deferred();const view=setup(undefined,async(_path,_filename,_data,current)=>{guard=current;await late.promise});await view.app.load();const pending=view.app.exportRegister();
 await view.app.load();assert.equal(guard(),false);view.unmount();assert.equal(guard(),false);late.resolve();await pending;assert.equal(view.app.data.value.items.length,0);
});
test('rejected export clears old results and reminder form and requires a fresh query',async()=>{
 const {app}=setup(undefined,async()=>{throw Error('permission changed')});await app.load();app.prepare(listing().items[0]);app.comment.value='old note';await app.exportRegister();
 assert.equal(app.data.value.items.length,0);assert.equal(app.selected.value,null);assert.equal(app.comment.value,'');assert.equal(app.canExport.value,false);assert.equal(app.error.value,'permission changed');
});
test('list failure cannot reuse a previously exportable query',async()=>{
 let fail=false;const {app}=setup(async()=>{if(fail)throw Error('failed');return listing()});await app.load();fail=true;await app.load();assert.equal(app.appliedQuery.value,'');assert.equal(app.canExport.value,false);
});
test('SSR renders a disabled export button and type selector only on approval tabs',async()=>{
 const module={exports:{}};vm.runInNewContext(compile(true),{module,exports:module.exports,require:name=>name.endsWith('.vue')?{}:require(name),crypto,AbortController,URLSearchParams,console});
 for(const initialView of ['assigned','started']){
  const html=await renderToString(createSSRApp(module.exports.default,{api:async()=>listing(),user:{id:1},download:async()=>{},initialView}));
  assert.match(html,/审批流程类型/);assert.match(html,/今天到期/);assert.match(html,/未来7天到期/);assert.match(html,/办理期限从早到晚/);assert.match(html,/办理期限从晚到早/);assert.match(html,/已逾期/);assert.match(html,/<button[^>]*disabled[^>]*>导出审批台账 CSV/);assert.match(html,/1000/);
 }
 const html=await renderToString(createSSRApp(module.exports.default,{api:async()=>listing(),user:{id:1},initialView:'received'}));assert.doesNotMatch(html,/导出审批台账 CSV/);
});

test('choosing a drawing deadline selects single drawings, resets the page and exports the same filter',async()=>{
 const calls=[],downloads=[],{app}=setup(async path=>{calls.push(path);return listing()},async(...args)=>downloads.push(args));
 app.page.value=3;app.due.value='today';await app.changeDrawingOptions();await app.exportRegister();
 const list=new URLSearchParams(calls[0].split('?')[1]),exp=new URLSearchParams(downloads[0][0].split('?')[1]);
 assert.equal(app.flowKind.value,'document');assert.equal(list.get('page'),'1');assert.equal(list.get('due'),'today');
 list.delete('page');assert.deepEqual([...exp],[...list]);
 app.due.value='overdue';assert.equal(app.canExport.value,false);assert.equal(downloads[0][3](),false);
 await app.changeDrawingOptions();assert.match(calls.at(-1),/due=overdue/);
});
test('changing flow type clears a drawing deadline and does not pass it into the mailbox',async()=>{
 const calls=[],{app}=setup(async path=>{calls.push(path);return listing()});
 app.due.value='overdue';await app.changeDrawingOptions();app.flowKind.value='change';await app.changeKind();
 assert.equal(app.due.value,'');assert.ok(!calls.at(-1).includes('due='));
 app.flowKind.value='document';app.due.value='today';app.view.value='received';await app.load();
 assert.match(calls.at(-1),/flows\/reminders/);assert.ok(!calls.at(-1).includes('due='));
});

test('a pending due filter removes the prior count, rows and selected reminder',async()=>{
 const late=deferred();let delayed=false;const {app}=setup(()=>delayed?late.promise:Promise.resolve(listing()));
 await app.load();app.prepare(app.data.value.items[0]);delayed=true;app.due.value='overdue';const pending=app.changeDrawingOptions();
 assert.equal(app.data.value.items.length,0);assert.equal(app.data.value.total,0);assert.equal(app.selected.value,null);
 assert.equal(app.canExport.value,false);late.resolve({...listing(),total:0,items:[]});await pending;
});

test('seven-day window and chosen order are shared by listing, every page and CSV',async()=>{
 const calls=[],downloads=[],{app}=setup(async path=>{calls.push(new URLSearchParams(path.split('?')[1]));return listing()},async(...args)=>downloads.push(args));
 app.due.value='next7';app.sort.value='due_desc';app.page.value=4;await app.changeDrawingOptions();
 assert.equal(app.flowKind.value,'document');assert.equal(calls[0].get('page'),'1');
 app.page.value=2;await app.load();assert.equal(calls[1].get('page'),'2');await app.exportRegister();
 const exported=new URLSearchParams(downloads[0][0].split('?')[1]);assert.equal(exported.has('page'),false);
 assert.equal(exported.get('due'),'next7');assert.equal(exported.get('sort'),'due_desc');calls[1].delete('page');assert.deepEqual([...calls[1]],[...exported]);
 app.sort.value='due_asc';assert.equal(app.canExport.value,false);assert.equal(downloads[0][3](),false);
});
test('sort alone selects drawings and changing type clears that sort',async()=>{
 const calls=[],{app}=setup(async path=>{calls.push(path);return listing()});
 app.sort.value='due_asc';await app.changeDrawingOptions();assert.equal(app.flowKind.value,'document');assert.match(calls.at(-1),/sort=due_asc/);
 app.view.value='received';await app.load();assert.ok(!calls.at(-1).includes('sort='));
 app.view.value='assigned';app.flowKind.value='change';await app.changeKind();
 assert.equal(app.sort.value,'stage');assert.ok(!calls.at(-1).includes('sort='));
});

const overview=()=>({...listing(),deadline_overview:{today:3,next7:4,overdue:2,no_due:7},statistics_on:'2026-11-10'});
test('each overview count opens independent drawings on page one with existing criteria and sort',async()=>{
 const calls=[],downloads=[],{app}=setup(async path=>{calls.push(path);return overview()},async(...args)=>downloads.push(args));
 app.view.value='started';app.query.value='零件';app.waitingHours.value='24';app.status.value='REVIEW';await app.load();
 for(const key of ['today','next7','overdue','no_due']){
  app.page.value=3;await app.selectDeadline(key);
  const params=new URLSearchParams(calls.at(-1).split('?')[1]);
  assert.equal(params.get('due'),key);assert.equal(params.get('kind'),'document');assert.equal(params.get('page'),'1');
  assert.equal(params.get('q'),'零件');assert.equal(params.get('status'),'REVIEW');assert.equal(params.get('waiting_hours'),'24');
 }
 app.sort.value='due_desc';await app.changeDrawingOptions();await app.selectDeadline('no_due');await app.exportRegister();
 const list=new URLSearchParams(calls.at(-1).split('?')[1]);list.delete('page');
 const exp=new URLSearchParams(downloads.at(-1)[0].split('?')[1]);assert.deepEqual([...exp],[...list]);assert.equal(exp.get('sort'),'due_desc');
});
test('unapplied edits, mailbox and failed refresh cannot drill into an obsolete count',async()=>{
 let calls=0,fail=false;const {app}=setup(async()=>{calls++;if(fail)throw Error('已撤权');return overview()});
 await app.load();app.query.value='未查询';await app.selectDeadline('no_due');assert.equal(calls,1);
 app.query.value='';app.view.value='received';await app.selectDeadline('today');assert.equal(calls,1);
 app.view.value='assigned';fail=true;await app.load();assert.equal(app.data.value.deadline_overview,undefined);
 await app.selectDeadline('no_due');assert.equal(calls,2);assert.equal(app.canExport.value,false);
});
function ssrComponent(filename,configure,children={}){
 const source=filename==='FlowCenter.vue'?descriptor:parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const mod={exports:{}},server={exports:{}};
 const ctx={require:name=>name.endsWith('.vue')?{default:children[name]||{render:()=>null}}:require(name),crypto,AbortController,URLSearchParams,console};
 vm.runInNewContext(source===descriptor?code:compile(false,source),{...ctx,module:mod,exports:mod.exports});
 const bindings=compileScript(source,{id:'due-overview'}).bindings;
 const template=compileTemplate({source:source.template.content,filename,id:'due-overview',ssr:true,ssrCssVars:[],compilerOptions:{bindingMetadata:bindings}});
 assert.deepEqual(template.errors,[]);
 vm.runInNewContext(ts.transpileModule(template.code,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,{...ctx,module:server,exports:server.exports});
 const component=mod.exports.default,original=component.setup;component.ssrRender=server.exports.ssrRender;
 component.setup=(props,context)=>{const app=original(props,context);configure(app);return app};
 return component;
}
async function renderFlow(configure,children={}){
 const component=ssrComponent('FlowCenter.vue',app=>{configure(app);app.appliedQuery.value=app.flowQuery()},children);
 return renderToString(createSSRApp(component,{api:async()=>overview(),user:{id:1}}));
}

const batchRows=()=>[10,20].map((id,i)=>({...listing().items[0],id:String(id),approval_id:id,
 code:'TEST-'+id,status:i?'APPROVAL':'REVIEW',status_label:i?'待批准':'待审核',assignees:[],
 deadline_version:i?5:0,due_bucket:'no_due',assignment_version:i}));
const batchListing=()=>({...overview(),items:batchRows(),total:2,deadline_overview:{today:0,next7:0,overdue:0,no_due:2}});

test('only a started drawing exposes history, including a finished approval with no current date',async()=>{
 const child=ssrComponent('ApprovalDeadlineHistory.vue',()=>{});
 const render=(view,kind)=>renderFlow(app=>{
  app.view.value=view;app.status.value='all';app.data.value={...batchListing(),items:[{...batchRows()[0],kind,status:'REJECTED'}]};
 },{'./ApprovalDeadlineHistory.vue':child});
 assert.match(await render('started','document'),/查看办理期限变更记录/);
 assert.doesNotMatch(await render('assigned','document'),/查看办理期限变更记录/);
 assert.doesNotMatch(await render('started','change'),/查看办理期限变更记录/);
});

test('history shows Beijing time, stages, before and after dates, source, actor and escaped reason',async()=>{
 const component=ssrComponent('ApprovalDeadlineHistory.vue',app=>{
  app.expanded.value=true;
  const entry={id:2,stage:'APPROVAL',operation:'clear',at:'2026-11-09T16:30:00Z',old_due_on:'2026-11-12',due_on:null,
   actor:'张工',actor_username:'engineer',reason:'<核对>',batch:true};
  app.items.value=[entry,{...entry,id:1,stage:'REVIEW',operation:'set',old_due_on:null,due_on:'2026-11-11',batch:false}];
 });
 const html=await renderToString(createSSRApp(component,{api:async()=>{},approvalId:7}));
 for(const value of ['北京时间','00:30:00','审核','批准','批量清除','单条补设','张工','engineer','&lt;核对&gt;','2026-11-12','未设期限','2026-11-11'])assert.ok(html.includes(value),value);
 const empty=ssrComponent('ApprovalDeadlineHistory.vue',app=>{app.expanded.value=true});
 assert.match(await renderToString(createSSRApp(empty,{api:async()=>{},approvalId:8})),/暂无办理期限变更记录/);
});
const batchDay='2026-11-20';
const reviewed=()=>({token:'signed',items:batchRows().map(r=>({id:r.approval_id,code:r.code,stage_label:r.status_label,due_on:batchDay}))});
function selectBatch(app){
 app.view.value='started';app.flowKind.value='document';app.due.value='no_due';
}
function fillBatch(app){app.checkedApprovals.value=[10,20];app.batchDay.value=batchDay}

test('batch uses explicit selection, server preview, confirmed token and a fresh filtered first page',async()=>{
 const calls=[];let saved=false;
 const {app}=setup(async(path,payload)=>{
  calls.push({path,payload});
  if(path.endsWith('/preview'))return reviewed();
  if(path.endsWith('/commit')){saved=true;return {updated:2}}
  return saved?{...batchListing(),items:[],total:0,deadline_overview:{today:2,next7:0,overdue:0,no_due:0}}:batchListing();
 },undefined,vue.watch);
 selectBatch(app);app.page.value=2;app.sort.value='due_desc';await app.load();fillBatch(app);
 await app.handleDeadlineBatch(true);assert.equal(calls.length,1);
 await app.handleDeadlineBatch(false);
 assert.deepEqual(Array.from(calls[1].payload.items,r=>[r.id,r.stage,r.version,r.assignment_version]),[[10,'REVIEW',0,0],[20,'APPROVAL',5,1]]);
 assert.equal(calls[1].payload.due_on,batchDay);assert.equal(app.batchPreview.value.token,'signed');
 await app.handleDeadlineBatch(true);assert.equal(calls[2].payload.token,'signed');assert.equal(Object.keys(calls[2].payload).length,1);
 assert.match(calls[3].path,/due=no_due/);assert.match(calls[3].path,/sort=due_desc/);assert.match(calls[3].path,/page=1/);
 assert.equal(app.data.value.deadline_overview.no_due,0);assert.equal(app.checkedApprovals.value.length,0);
 assert.equal(app.batchPreview.value,null);assert.match(app.notice.value,/2 条/);
});

test('date, selection, filter and page changes invalidate a batch preview, including an in-flight reply',async()=>{
 const slow=deferred();let response=slow.promise;
 const {app}=setup(async path=>path.endsWith('/preview')?response:batchListing(),undefined,vue.watch);
 selectBatch(app);await app.load();fillBatch(app);
 const pending=app.handleDeadlineBatch(false);app.batchDay.value='2026-11-21';slow.resolve(reviewed());await pending;
 assert.equal(app.batchPreview.value,null);assert.equal(app.busy.value,false);
 response=reviewed();app.batchDay.value=batchDay;await app.handleDeadlineBatch(false);app.checkedApprovals.value=[20];
 assert.equal(app.batchPreview.value,null);
 await app.handleDeadlineBatch(false);app.query.value='changed';assert.equal(app.batchPreview.value,null);assert.equal(app.batchAvailable.value,false);
 await app.load();fillBatch(app);await app.handleDeadlineBatch(false);app.page.value=2;await app.load();
 assert.equal(app.checkedApprovals.value.length,0);assert.equal(app.batchPreview.value,null);
});

test('conflict clears selection and reloads counts without reporting success',async()=>{
 let loads=0;const {app}=setup(async path=>{
  if(path.endsWith('/preview'))return reviewed();
  if(path.endsWith('/commit'))throw Error('办理期限已调整');
  loads++;return batchListing();
 });
 selectBatch(app);await app.load();fillBatch(app);await app.handleDeadlineBatch(false);await app.handleDeadlineBatch(true);
 assert.equal(loads,2);assert.equal(app.batchPreview.value,null);assert.equal(app.checkedApprovals.value.length,0);
 assert.match(app.error.value,/期限已调整/);assert.equal(app.notice.value,'');
});

test('only eligible started missing-deadline rows have checkboxes and the preview shows each code, stage and day',async()=>{
 const configure=app=>{selectBatch(app);app.data.value=batchListing();app.data.value.items[1].deadline_version=undefined};
 const html=(await renderFlow(app=>{configure(app);app.batchPreview.value=reviewed()})).replaceAll('<!---->','');
 assert.equal((html.match(/type="checkbox"/g)||[]).length,1);
 assert.match(html,/<td>TEST-10<\/td><td>待审核<\/td><td>2026-11-20<\/td>/);
 assert.match(html,/<td>TEST-20<\/td><td>待批准<\/td><td>2026-11-20<\/td>/);
 for(const [view,due] of [['assigned','no_due'],['started','today']]){
  const hidden=await renderFlow(app=>{configure(app);app.view.value=view;app.due.value=due});
  assert.doesNotMatch(hidden,/type="checkbox"|确认补设|预览补设期限/);
 }
});

function scheduled(){
 const result=batchListing();
 result.items.forEach((r,i)=>{r.current_due_on=i?'2026-12-20':'2026-11-10';r.deadline_version=i+6});
 return result;
}
const adjustment=()=>({token:'adjustment',reason:'统一联审',changed_count:2,
 items:scheduled().items.map(r=>({id:r.approval_id,code:r.code,stage_label:r.status_label,old_due_on:r.current_due_on,due_on:batchDay}))});

const clearPreview=()=>({...adjustment(),token:'clear-token',reason:'排期撤销',
 items:adjustment().items.map(item=>({...item,due_on:null}))});

test('clear takes only the checked dated stages and reason, then reloads filtered counts on confirmation',async()=>{
 const calls=[];let saved=false;
 const {app}=setup(async(path,payload)=>{
  calls.push({path,payload});
  if(path.endsWith('/preview'))return clearPreview();
  if(path.endsWith('/commit')){saved=true;return {updated:2}}
  return saved?{...scheduled(),items:[],total:0,deadline_overview:{today:0,next7:0,overdue:0,no_due:2}}:scheduled();
 },undefined,vue.watch);
 app.view.value='started';app.flowKind.value='document';app.due.value='overdue';app.sort.value='due_asc';
 app.page.value=2;await app.load();app.checkedApprovals.value=[10,20];app.scheduledAction.value='clear';
 await app.handleDeadlineBatch(false);assert.equal(calls.length,1);
 app.batchReason.value=' 排期撤销 ';await app.handleDeadlineBatch(true);assert.equal(calls.length,1);
 await app.handleDeadlineBatch(false);
 assert.deepEqual(Object.keys(calls[1].payload).sort(),['items','mode','reason']);
 assert.equal(calls[1].payload.mode,'clear');assert.equal(calls[1].payload.reason,'排期撤销');
 assert.deepEqual(Array.from(calls[1].payload.items,r=>[r.id,r.stage,r.version]),[[10,'REVIEW',6],[20,'APPROVAL',7]]);
 assert.equal(app.batchPreview.value.items[1].old_due_on,'2026-12-20');assert.equal(saved,false);
 await app.handleDeadlineBatch(true);
 assert.deepEqual(Object.keys(calls[2].payload),['token']);assert.equal(calls[2].payload.token,'clear-token');
 assert.match(calls[3].path,/due=overdue/);assert.match(calls[3].path,/sort=due_asc/);assert.match(calls[3].path,/page=1/);
 assert.equal(app.data.value.deadline_overview.no_due,2);assert.match(app.notice.value,/已清除 2 条/);
});

test('changing deadline operation or reason discards a signed clear preview and an in-flight response',async()=>{
 const slow=deferred();let reply=slow.promise;let commits=0;
 const {app}=setup(async path=>{
  if(path.endsWith('/commit'))commits++;
  return path.endsWith('/preview')?reply:scheduled();
 },undefined,vue.watch);
 app.view.value='started';await app.load();fillBatch(app);app.batchReason.value='改期原因';
 app.scheduledAction.value='clear';assert.equal(app.batchReason.value,'');assert.equal(app.batchDay.value,'');
 app.batchReason.value='撤销排期';const pending=app.handleDeadlineBatch(false);app.scheduledAction.value='adjust';
 slow.resolve(clearPreview());await pending;assert.equal(app.batchPreview.value,null);
 reply=clearPreview();app.scheduledAction.value='clear';app.batchReason.value='撤销排期';await app.handleDeadlineBatch(false);
 app.batchReason.value='重新核对';await app.handleDeadlineBatch(true);
 assert.equal(app.batchPreview.value,null);assert.equal(commits,0);
});

test('clear preview displays each stage and date being removed and requests only a clear reason',async()=>{
 const html=await renderFlow(app=>{
  app.view.value='started';app.data.value=scheduled();app.scheduledAction.value='clear';app.batchPreview.value=clearPreview();
 });
 assert.match(html,/批量清除办理期限/);assert.match(html,/清除原因：排期撤销/);
 assert.match(html,/<th scope="col">将要清除的期限<\/th>/);
 assert.match(html,/<td>TEST-10<\/td><td>待审核<\/td><td>2026-11-10<\/td>/);
 assert.match(html,/<td>TEST-20<\/td><td>待批准<\/td><td>2026-12-20<\/td>/);
 assert.doesNotMatch(html,/type="date"|新办理期限/);assert.match(html,/确认清除 2 条/);
});

test('started list adjusts selected scheduled stages with the signed reason and reloads the same sort and filters',async()=>{
 const calls=[];
 const {app}=setup(async(path,payload)=>{
  calls.push({path,payload});
  if(path.endsWith('/preview'))return adjustment();
  if(path.endsWith('/commit'))return {updated:2};
  return scheduled();
 },undefined,vue.watch);
 app.view.value='started';app.sort.value='due_desc';app.query.value='TEST';app.flowKind.value='document';
 await app.load();fillBatch(app);
 await app.handleDeadlineBatch(false);app.batchReason.value='   ';await app.handleDeadlineBatch(false);
 assert.equal(calls.length,1);
 app.batchReason.value='  统一联审  ';await app.handleDeadlineBatch(false);
 assert.equal(calls[1].payload.mode,'adjust');assert.equal(calls[1].payload.reason,'统一联审');
 assert.deepEqual(Array.from(calls[1].payload.items,r=>[r.id,r.version]),[[10,6],[20,7]]);
 assert.equal(app.batchPreview.value.items[1].old_due_on,'2026-12-20');
 await app.handleDeadlineBatch(true);
 assert.deepEqual(Object.keys(calls[2].payload),['token']);assert.equal(calls[2].payload.token,'adjustment');
 assert.match(calls[3].path,/sort=due_desc/);assert.match(calls[3].path,/q=TEST/);assert.match(calls[3].path,/page=1/);
 assert.match(app.notice.value,/已调整 2 条/);assert.equal(app.batchReason.value,'');
});

test('editing a reason invalidates the preview and stale reply, and an all-equal preview cannot submit',async()=>{
 const slow=deferred(),calls=[];let reply=slow.promise;
 const {app}=setup(async(path,payload)=>{calls.push(path);return path.endsWith('/preview')?reply:scheduled()},undefined,vue.watch);
 app.view.value='started';app.due.value='today';app.flowKind.value='document';await app.load();fillBatch(app);
 app.batchReason.value='原原因';const pending=app.handleDeadlineBatch(false);app.batchReason.value='新原因';slow.resolve(adjustment());await pending;
 assert.equal(app.batchPreview.value,null);
 reply=adjustment();await app.handleDeadlineBatch(false);app.batchReason.value='第三次原因';await app.handleDeadlineBatch(true);
 assert.equal(app.batchPreview.value,null);
 reply={...adjustment(),changed_count:0};await app.handleDeadlineBatch(false);await app.handleDeadlineBatch(true);
 assert.equal(calls.filter(p=>p.endsWith('/commit')).length,0);
});

test('adjustment markup shows eligible dated rows only, including outside the seven-day window, and both reviewed dates',async()=>{
 const html=await renderFlow(app=>{
  app.view.value='started';app.data.value=scheduled();
  app.data.value.items.push({...app.data.value.items[0],approval_id:30,current_due_on:null});
  app.data.value.items.push({...app.data.value.items[0],approval_id:40,deadline_version:undefined});
  app.batchPreview.value=adjustment();
 });
 assert.equal((html.match(/type="checkbox"/g)||[]).length,2);
 assert.match(html,/批量调整办理期限/);assert.match(html,/调整原因：统一联审/);
 assert.match(html,/<th scope="col">原办理期限<\/th>/);
 assert.match(html,/<td>TEST-20<\/td><td>待批准<\/td><td>2026-12-20<\/td><td>2026-11-20/);
});

test('overview markup pairs each count with its label and marks the active filter',async()=>{
 const html=await renderFlow(app=>{app.due.value='no_due';app.flowKind.value='document';app.data.value={...overview(),items:[]}});
 const section=html.match(/<section[^>]*aria-label="单图审批期限概览"[^>]*>([\s\S]*?)<\/section>/)[1];
 for(const [label,count] of [['今天到期',3],['未来7天到期',4],['已逾期',2],['未设办理期限',7]]){
  const button=(section.match(/<button[^>]*>[\s\S]*?<\/button>/g)||[]).find(b=>b.includes(label));
  assert.ok(button);assert.ok(button.includes('>'+count+'<'));assert.ok(button.includes('aria-pressed="'+(label==='未设办理期限')+'"'));
 }
});
