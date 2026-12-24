// Actual component state logic, synthetic APIs; no browser or live network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(filename,props={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-notices'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},events=[],cleanup=[],mounted=[],timers=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
 crypto,AbortController,URLSearchParams,File,Blob,FormData,document,console,setInterval(fn){timers.push(fn);return timers.length},clearInterval(id){timers[id-1]=null}});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,mounted,timers,document,unmount(){cleanup.forEach(fn=>fn())}};
}
const row=(id=1)=>({id,issue_id:'issue',sequence:2,read_at:null});
const feed=items=>({items,total:items.length,upper:20});
test('pagination keeps the observed upper bound and explicit refresh starts a fresh page',async()=>{
 const paths=[];const {app}=setup('IssueNotices.vue',{api:async path=>{paths.push(path);return feed([row()])}});
 await app.load();app.page.value=2;await app.load();assert.match(paths[1],/page=2&upper=20/);await app.load(true);assert.match(paths[2],/page=1/);assert.doesNotMatch(paths[2],/upper=/);
});
test('failed feed refresh clears stale private messages',async()=>{
 const {app}=setup('IssueNotices.vue',{api:async()=>{throw Error('权限已撤回')}});app.rows.value=[row()];app.total.value=1;await app.load();assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);assert.match(app.error.value,/撤回/);
});
test('page read marks only unread displayed ids and leaves later arrivals for a new read',async()=>{
 const sent=[];const {app}=setup('IssueNotices.vue',{api:async(path,data)=>{if(data){sent.push({path,data});return {updated:1}}return feed([row(3)])}});
 app.rows.value=[row(1),{...row(2),read_at:'before'}];await app.readPage();assert.deepEqual(JSON.parse(JSON.stringify(sent[0].data)),{ids:[1]});assert.equal(app.rows.value[0].id,3);assert.equal(sent[0].path,'issue-notices/read');
});
test('read captures ids before awaiting and calls no issue status mutation',async()=>{
 const late=deferred(),calls=[];const {app}=setup('IssueNotices.vue',{api:async(path,data)=>{calls.push({path,data});if(data)await late.promise;return feed([])}});
 const ids=[1,2];const pending=app.read(ids);ids.push(3);late.resolve();await pending;assert.deepEqual(JSON.parse(JSON.stringify(calls[0].data.ids)),[1,2]);assert.ok(!calls.some(call=>call.path.endsWith('/events')));
});
test('read denial clears the page and emits no success',async()=>{
 const {app,events}=setup('IssueNotices.vue',{api:async()=>{throw Error('denied')}});app.rows.value=[row()];await app.readPage();assert.equal(app.rows.value.length,0);assert.equal(events.length,0);
});
test('opening a notice first rechecks the issue and preserves exact source sequence',async()=>{
 const calls=[];const {app,events}=setup('IssueNotices.vue',{api:async(path,data)=>{calls.push({path,data});return path==='drawing-issues/issue'?{id:'issue',sequence:5}:{} }});
 await app.open(row());assert.equal(calls[0].path,'drawing-issues/issue');assert.equal(calls[1].path,'issue-notices/read');
 assert.deepEqual(JSON.parse(JSON.stringify(events.find(event=>event[0]==='open')[1])),{issue_id:'issue',sequence:2});
});
test('an inaccessible or mismatched issue never receives a read receipt or navigation',async()=>{
 for(const value of [{id:'other',sequence:4},{id:'issue',sequence:1}]){
  const calls=[];const {app,events}=setup('IssueNotices.vue',{api:async path=>{calls.push(path);return value}});await app.open(row());assert.equal(calls.length,1);assert.equal(events.length,0);
 }
});
test('closing a pending notice page prevents late read and navigation callbacks',async()=>{
 const late=deferred(),calls=[];const {app,events,unmount}=setup('IssueNotices.vue',{api:async path=>{calls.push(path);return late.promise}});
 const pending=app.open(row());unmount();late.resolve({id:'issue',sequence:2});await pending;assert.equal(events.length,0);assert.equal(calls.length,1);
});
test('problem counter uses its dedicated endpoint and discards late replies after close',async()=>{
 const late=deferred(),paths=[];const {app,unmount}=setup('DocumentNoticeIndicator.vue',{api:async path=>{paths.push(path);return late.promise},revision:0,endpoint:'issue-notices/unread',label:'问题动态'});
 const pending=app.refresh();unmount();late.resolve({unread:9});await pending;assert.equal(paths[0],'issue-notices/unread');assert.equal(app.count.value,0);
});
test('opening an issue notice retains its sequence while normal issue navigation resets it',()=>{
 const {app}=setup('App.vue');app.openIssueNotice({issue_id:'issue',sequence:3});assert.equal(app.nav.value,'issues');assert.equal(app.issueTarget.value,'issue');assert.equal(app.issueNoticeSequence.value,3);
 app.openIssue('other');assert.equal(app.issueNoticeSequence.value,undefined);app.resetWorkspace();assert.equal(app.issueNoticeRevision.value,0);
});
test('issue timeline highlights only the targeted issue sequence',()=>{
 const {app}=setup('DrawingIssues.vue',{user:{role:'production'},initialId:'issue',initialSequence:4});app.selected.value={id:'issue'};assert.equal(app.targetSequence.value,4);app.selected.value={id:'other'};assert.equal(app.targetSequence.value,undefined);
});
