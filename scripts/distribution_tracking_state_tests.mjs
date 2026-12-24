// Actual component state with synthetic data; no live browser or network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const descriptor=parse(readFileSync(new URL('../web/src/CollaborationView.vue',import.meta.url),'utf8')).descriptor;
const code=ts.transpileModule(compileScript(descriptor,{id:'distribution-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function setup(api,download){
 const module={exports:{}},cleanup=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),URLSearchParams,console});
 const app=module.exports.default.setup({api,download,user:{id:1,role:'controller',actions:['publish']}},{expose(){},emit(){}});
 return {app,unmount(){cleanup.forEach(fn=>fn())}};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
const result=(extra={})=>({items:[{id:'one'}],total:1,page:1,pages:1,counts:{total:1,ACTIVE:1,EXPIRED:0,RECALLED:0,pending_receive:1,pending_return:0},...extra});

test('filters send explicit relation state keyword and page and apply authoritative counts',async()=>{
 let path;const {app}=setup(async value=>{path=value;return result()});app.distributionFilters.value={q:'图纸 & 版本',relation:'received',state:'ACTIVE',pending:'receive'};
 await app.load();const query=new URLSearchParams(path.split('?')[1]);assert.equal(query.get('q'),'图纸 & 版本');assert.equal(query.get('relation'),'received');assert.equal(query.get('pending'),'receive');assert.equal(app.distributionCounts.value.pending_receive,1);
});
test('changing filters resets page and clears an old download link',async()=>{
 const {app}=setup(async()=>result());app.distributionPage.value=4;app.copyLink.value='/old';await app.filterDistributions();assert.equal(app.distributionPage.value,1);assert.equal(app.copyLink.value,'');
});
test('summary shortcuts clear incompatible state or progress filters',async()=>{
 const {app}=setup(async()=>result());app.distributionFilters.value.q='保留搜索';app.distributionFilters.value.relation='received';app.distributionFilters.value.state='ACTIVE';
 await app.distributionQuick('pending_return');assert.equal(app.distributionFilters.value.pending,'return');assert.equal(app.distributionFilters.value.state,'');
 await app.distributionQuick('EXPIRED');assert.equal(app.distributionFilters.value.pending,'');assert.equal(app.distributionFilters.value.state,'EXPIRED');assert.equal(app.distributionFilters.value.q,'保留搜索');
});
test('failed reload clears old rows totals and copies rather than retaining revoked information',async()=>{
 const {app}=setup(async()=>{throw Error('denied')});app.items.value=[{id:'old'}];app.distributionTotal.value=19;app.distributionCounts.value={total:19};app.copyLink.value='/old';
 await app.run(app.load);assert.equal(app.items.value.length,0);assert.equal(app.distributionTotal.value,0);assert.equal(app.distributionCounts.value.total,0);assert.equal(app.copyLink.value,'');assert.equal(app.error.value,'denied');
});
test('late previous-page results cannot replace a newer page',async()=>{
 const old=deferred();let n=0;const {app}=setup(async()=>++n===1?old.promise:result({items:[{id:'new'}],page:2,pages:2}));
 const pending=app.load();app.distributionPage.value=2;await app.load();old.resolve(result());await pending;assert.equal(app.items.value[0].id,'new');assert.equal(app.distributionPage.value,2);
});
test('closing or switching tabs discards an outstanding distribution response',async()=>{
 for(const close of [true,false]){const old=deferred();const view=setup(async()=>old.promise);const pending=view.app.load();if(close)view.unmount();else view.app.tab.value='cad-tasks';old.resolve(result());
  if(close)await assert.rejects(pending,/关闭/);else await pending;assert.equal(view.app.items.value.length,0);
 }
});
test('pagination respects bounds and server clamp after the last pending item is processed',async()=>{
 let page;const {app}=setup(async path=>{page=new URLSearchParams(path.split('?')[1]).get('page');return result()});app.distributionPage.value=2;app.distributionPages.value=2;
 await app.distributionPaging(1);assert.equal(page,'2');assert.equal(app.distributionPage.value,1);assert.equal(app.distributionPages.value,1);
});
test('completed receipt refreshes pending work without recording any other recipient',async()=>{
 let sent;const {app}=setup(async(path,data)=>{if(data){sent={path,data};return {id:1}}return result({items:[],total:0})});const row={id:'selected'};app.items.value=[row];app.comments.value[app.commentKey(row)]='我的回收说明';
 await app.receipt({id:'selected'},'RETURNED');assert.equal(sent.path,'engineering/distributions/selected/receipt');assert.equal(sent.data.stage,'RETURNED');assert.equal(sent.data.actor_id,undefined);assert.equal(app.items.value.length,0);
});
test('no signature or recall is submitted without a reason and navigation stays blocked during work',async()=>{
 let n=0;const {app}=setup(async()=>{n++;return result()});await app.receipt({id:'selected'},'RECEIVED');assert.equal(n,0);assert.match(app.error.value,/依据/);
 app.busy.value=true;await app.distributionQuick('EXPIRED');await app.distributionPaging(1);assert.equal(n,0);assert.equal(app.distributionFilters.value.state,'');
});

test('exports use the reviewed complete filter without a page parameter and distinguish formats',async()=>{
 const calls=[];const {app}=setup(async()=>result({page:2,pages:2}),async(...args)=>calls.push(args));
 app.distributionFilters.value={q:'A & B',relation:'received',state:'RECALLED',pending:'return'};app.distributionPage.value=2;await app.load();
 for(const mode of ['summary','recipients'])await app.exportDistributions(mode);
 assert.equal(calls.length,2);for(const [path,name,,current] of calls){const params=new URLSearchParams(path.split('?')[1]);assert.equal(params.get('q'),'A & B');assert.equal(params.get('pending'),'return');assert.equal(params.has('page'),false);assert.equal(current(),true);assert.match(name,/distribution-(summary|recipients)\.csv/)}
});
test('edited unqueried filters and failed reloads cannot export old results',async()=>{
 let n=0,fail=false;const {app}=setup(async()=>{if(fail)throw Error('revoked');return result()},async()=>{n++});
 await app.load();app.distributionFilters.value.q='changed';await app.exportDistributions('summary');assert.equal(n,0);
 await app.filterDistributions();await app.exportDistributions('summary');assert.equal(n,1);
 fail=true;await app.run(app.load);await app.exportDistributions('summary');assert.equal(n,1);assert.equal(app.distributionTotal.value,0);
});
test('duplicate export clicks are blocked while the first report is being prepared',async()=>{
 const later=deferred();let n=0;const {app}=setup(async()=>result(),async()=>{n++;await later.promise});await app.load();
 const pending=app.exportDistributions('summary');await app.exportDistributions('recipients');assert.equal(n,1);assert.equal(app.busy.value,true);
 later.resolve();await pending;assert.equal(app.busy.value,false);assert.match(app.notice.value,/汇总/);
});
test('an export validator becomes false on filter change, navigation or closure',async()=>{
 for(const mode of ['filter','navigate','close']){
  let check;const later=deferred();const view=setup(async()=>result(),async(_path,_name,_data,current)=>{check=current;await later.promise});await view.app.load();
  const pending=view.app.exportDistributions('recipients');assert.equal(check(),true);
  if(mode==='filter')view.app.distributionFilters.value.q='new';else if(mode==='navigate')view.app.tab.value='cad-tasks';else view.unmount();
  assert.equal(check(),false);later.resolve();await pending;assert.equal(view.app.notice.value,'');
 }
});
test('server export failures do not display a success notice or modify receipts',async()=>{
 const {app}=setup(async()=>result(),async()=>{throw Error('分发状态已变化')});await app.load();await app.exportDistributions('recipients');
 assert.equal(app.notice.value,'');assert.equal(app.error.value,'分发状态已变化');assert.equal(app.busy.value,false);assert.equal(app.items.value[0].id,'one');
});
test('empty results unknown formats and other tabs do not issue an export',async()=>{
 let n=0;const {app}=setup(async()=>result({items:[],total:0}),async()=>{n++});await app.load();await app.exportDistributions('summary');
 app.distributionTotal.value=1;await app.exportDistributions('files');app.tab.value='erp';await app.exportDistributions('summary');assert.equal(n,0);
});
test('changing filters during a pending list response keeps exports blocked until requery',async()=>{
 let n=0;const later=deferred();const {app}=setup(()=>later.promise,async()=>{n++});const pending=app.load();app.distributionFilters.value.state='RECALLED';later.resolve(result());await pending;
 assert.equal(app.distributionDirty.value,true);await app.exportDistributions('summary');assert.equal(n,0);
});
test('shared downloader refuses a stale view before saving the received blob',async()=>{
 const descriptor=parse(readFileSync(new URL('../web/src/App.vue',import.meta.url),'utf8')).descriptor;
 const appCode=ts.transpileModule(compileScript(descriptor,{id:'distribution-download'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 for(const phase of ['headers','body']){
  let valid=true,saves=0;const module={exports:{}};
  vm.runInNewContext(appCode,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,FormData,Blob,
   URL:{createObjectURL(){saves++;return 'blob:test'}},fetch:async()=>{if(phase==='headers')valid=false;return {ok:true,status:200,blob:async()=>{valid=false;return new Blob(['report'])}}}});
  const app=module.exports.default.setup({}, {expose(){}});app.user.value={id:1};await assert.rejects(app.download('engineering/distributions/export','test.csv',undefined,()=>valid),/停止下载/);assert.equal(saves,0);
 }
});
