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
function setup(filename,api,extra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'flow-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[],intervals=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
  crypto,AbortController,URLSearchParams,File,Blob,FormData,document,console,setInterval(fn){intervals.push(fn);return intervals.length},clearInterval(id){intervals[id-1]=null},...extra});
 const app=module.exports.default.setup({api,user:{id:1},revision:0},{expose(){},emit(...args){events.push(args)}});
 return {app,document,events,intervals,mounted,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=(id=1)=>({id,document_id:'document',iteration_id:'fixed',can_open:true,kind:'RELEASED',read_at:null});
const feed=items=>({items,total:items.length,unread:items.filter(r=>!r.read_at).length,page_size:30,upper:items.length?Math.max(...items.map(r=>r.id)):0});

test('switching from feed to watches ignores a late notification response',async()=>{
 const old=deferred(),fresh=deferred();let calls=0;const {app}=setup('DocumentUpdates.vue',()=>++calls===1?old.promise:fresh.promise);
 const pending=app.load();app.switchView('watches');fresh.resolve({items:[{id:8,available:false}]});await Promise.resolve();await Promise.resolve();old.resolve(feed([row()]));await pending;
 assert.equal(app.view.value,'watches');assert.equal(app.watches.value[0].id,8);assert.equal(app.data.value.items.length,0);
});
test('notification refresh clears previous private data on failure',async()=>{
 const {app}=setup('DocumentUpdates.vue',async()=>{throw Error('权限已撤回')});app.data.value=feed([row()]);app.watches.value=[{document:{title:'private'}}];await app.load();assert.equal(app.data.value.items.length,0);assert.equal(app.watches.value.length,0);assert.match(app.error.value,/撤回/);
});
test('page navigation retains upper bound and explicit refresh resets it',async()=>{
 const paths=[];const {app}=setup('DocumentUpdates.vue',async path=>{paths.push(path);return {...feed([row(9)]),upper:9}});
 await app.load(true);app.page.value=2;await app.load();assert.match(paths[1],/upper=9/);assert.match(paths[1],/page=2/);
 await app.load(true);assert.doesNotMatch(paths[2],/upper=/);assert.match(paths[2],/page=1/);
});
test('bulk read captures explicit page ids without marking future arrivals',async()=>{
 const reply=deferred(),sent=[];const {app,events}=setup('DocumentUpdates.vue',(path,payload)=>{if(payload){sent.push({path,payload});return reply.promise}return Promise.resolve(feed([row(3)]))});
 app.data.value=feed([row(1),row(2)]);const ids=app.data.value.items.map(r=>r.id);const marking=app.mark(ids);ids.push(3);reply.resolve({});await marking;
 assert.equal(sent[0].path,'document-notices/read');assert.deepEqual(JSON.parse(JSON.stringify(sent[0].payload.ids)),[1,2]);assert.equal(app.data.value.items[0].id,3);assert.equal(events[0][0],'changed');
});
test('read receipt calls no approval or distribution endpoints',async()=>{
 const paths=[];const {app}=setup('DocumentUpdates.vue',async(path,payload)=>{paths.push(path);return payload?{}:feed([])});await app.mark([1]);assert.equal(paths[0],'document-notices/read');assert.ok(!paths.some(p=>/approvals|receipt|publish/.test(p)));
});
test('read failure removes stale messages without success notification',async()=>{
 const {app,events}=setup('DocumentUpdates.vue',async()=>{throw Error('消息已不可访问')});app.data.value=feed([row()]);await app.mark([1]);assert.equal(app.data.value.items.length,0);assert.equal(events.length,0);
});
test('metadata-only withdrawal cannot open unavailable files',()=>{
 const {app,events}=setup('DocumentUpdates.vue',async()=>feed([]));app.open({...row(),kind:'VOID',can_open:false,iteration_id:null});assert.equal(events.length,0);
 app.open(row());assert.equal(events[0][1].iteration_id,'fixed');assert.equal(events[0][1].document_id,'document');
});
test('hidden watch can be removed by its personal record id',async()=>{
 const paths=[];const {app}=setup('DocumentUpdates.vue',async(path,payload)=>{paths.push(path);return payload?{}:{items:[]}});app.view.value='watches';await app.stopFollowing({id:77,available:false,document:null});assert.equal(paths[0],'document-watches/77/remove');
});
test('unmount prevents late feed data from restoring private state',async()=>{
 const reply=deferred();const {app,unmount}=setup('DocumentUpdates.vue',()=>reply.promise);const pending=app.load();unmount();reply.resolve(feed([row()]));await pending;assert.equal(app.data.value.items.length,0);
});
test('notice indicator polls count endpoint and clears failures',async()=>{
 let fail=false;const paths=[];const {app}=setup('DocumentNoticeIndicator.vue',async path=>{paths.push(path);if(fail)throw Error('不可访问');return {unread:7}});
 await app.refresh();assert.equal(paths[0],'document-notices/unread');assert.equal(app.count.value,7);fail=true;await app.refresh();assert.equal(app.count.value,0);assert.equal(app.unavailable.value,true);
});
test('notice polling pauses while hidden and stops after unmount',async()=>{
 let calls=0;const context=setup('DocumentNoticeIndicator.vue',async()=>{calls++;return {unread:1}});
 context.document.visibilityState='hidden';await context.app.refresh();assert.equal(calls,0);context.document.visibilityState='visible';context.mounted.forEach(fn=>fn());await Promise.resolve();await Promise.resolve();
 assert.equal(calls,1);context.unmount();assert.equal(context.intervals[0],null);assert.equal(context.app.count.value,0);
});
test('old count cannot overwrite new count after read',async()=>{
 const first=deferred(),second=deferred();let calls=0;const {app}=setup('DocumentNoticeIndicator.vue',()=>++calls===1?first.promise:second.promise);
 const pending=app.refresh();app.changed();second.resolve({unread:0});await Promise.resolve();await Promise.resolve();first.resolve({unread:2});await pending;assert.equal(app.count.value,0);
});
test('app opens event exact iteration and refuses silent fallback to latest',async()=>{
 const {app}=setup('App.vue',null,{fetch:async()=>({ok:true,status:200,json:async()=>({id:'document',reviewers:[],approvers:[],revisions:[{iterations:[{id:'new',files:[]},{id:'fixed',files:[]}]}]})})});
 await app.openDocumentNotice({document_id:'document',iteration_id:'fixed'});assert.equal(app.selectedIteration.value,'fixed');assert.equal(app.nav.value,'library');
 await app.openDocumentNotice({document_id:'document',iteration_id:'missing'});assert.equal(app.doc.value,null);assert.match(app.error.value,/不可访问/);
});
test('logout reset clears notice refresh state along with other workspace data',()=>{
 const {app}=setup('App.vue',null);app.noticeRevision.value=9;app.resetWorkspace();assert.equal(app.noticeRevision.value,0);assert.equal(app.doc.value,null);
});
test('batch follow captures distinct document identities from fixed-version basket',async()=>{
 const calls=[],reply=deferred();const {app}=setup('App.vue',null,{fetch:async(path,options)=>{calls.push({path,options});return reply.promise}});
 app.basket.value=[{document_id:'a',iteration_id:'A1'},{document_id:'a',iteration_id:'A2'},{document_id:'b',iteration_id:'B1'}];
 const pending=app.watchBasket();app.basket.value=[{document_id:'later'}];reply.resolve({ok:true,status:200,json:async()=>({watching:2,added:2})});await pending;
 assert.equal(calls[0].path,'/api/document-watches/batch');assert.deepEqual(JSON.parse(calls[0].options.body).document_ids,['a','b']);assert.equal(app.noticeRevision.value,1);
});
