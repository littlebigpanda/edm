// Component logic with synthetic API responses. No browser or application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(file,props,globals={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8'),{filename:file}).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
  crypto,URLSearchParams,FormData,Blob,console,...globals});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const options=()=>({document_id:'doc',iteration_id:'formal',release_id:'release',assignees:[{id:2,name:'设计员'}],default_assignee_id:2});
const issue=(id='issue')=>({id,sequence:0,state:'OPEN',assignee:{id:2,name:'设计员'},due_date:null,actions:{comment:true},events:[]});
test('report uses the checked formal release and defaults to eligible formal author',async()=>{
 const calls=[];const {app,events}=setup('DrawingIssueReport.vue',{id:'doc',iterationId:'formal',api:async(path,data)=>{calls.push({path,data});return data?{id:'created'}:options()}});
 await app.load();assert.equal(app.assignee.value,'2');app.title.value='尺寸';app.description.value='请核对';await app.submit();
 assert.equal(calls[1].data.release_id,'release');assert.equal(calls[1].data.assignee_id,2);assert.ok(calls[1].data.key);assert.equal(events[0][1],'created');assert.equal(app.context.value,null);
});
test('a newer formal version cannot silently replace the report source',async()=>{
 const {app}=setup('DrawingIssueReport.vue',{id:'doc',iterationId:'formal',api:async()=>({...options(),iteration_id:'new'})});await app.load();assert.equal(app.context.value,null);assert.match(app.error.value,/正式图纸已变化/);
});
test('double-click submission sends one request and keeps the same retry identity',async()=>{
 const later=deferred();let writes=0;const keys=[];
 const {app}=setup('DrawingIssueReport.vue',{id:'doc',iterationId:'formal',api:async(_,data)=>{if(!data)return options();writes++;keys.push(data.key);await later.promise;throw Error('lost response')}});
 await app.load();const first=app.submit();await app.submit();assert.equal(writes,1);later.resolve();await first;await app.submit();assert.equal(writes,2);assert.equal(keys[0],keys[1]);assert.ok(app.context.value);
});
test('late report options cannot restore a prior document or a closed panel',async()=>{
 const old=deferred();const props={id:'doc',iterationId:'formal',api:async path=>path.includes('/doc/')?old.promise:{...options(),document_id:'next'}};
 const {app,unmount}=setup('DrawingIssueReport.vue',props);const pending=app.load();props.id='next';await app.load();old.resolve(options());await pending;assert.equal(app.context.value.document_id,'next');
 unmount();assert.equal(app.context.value,null);
});
test('production center defaults to reported issues and applies overdue filters',async()=>{
 let path;const {app}=setup('DrawingIssues.vue',{user:{role:'production'},api:async value=>{path=value;return {items:[],total:0}}});
 app.overdue.value=true;app.priority.value='HIGH';await app.load();assert.match(path,/box=created/);assert.match(path,/overdue=1/);assert.match(path,/priority=HIGH/);
});
test('denied listing clears previously visible issue contents and counts',async()=>{
 const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>{throw Error('revoked')}});app.selected.value=issue();app.rows.value=[issue()];app.total.value=1;await app.load();
 assert.equal(app.selected.value,null);assert.equal(app.rows.value.length,0);assert.equal(app.total.value,0);
});
test('late issue detail cannot overwrite another selected issue',async()=>{
 const old=deferred();const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async path=>path.endsWith('/old')?old.promise:issue('new')});
 const pending=app.open('old');await app.open('new');old.resolve(issue('old'));await pending;assert.equal(app.selected.value.id,'new');
});
test('action sends exact sequence and explanatory text then clears the finished form',async()=>{
 let payload;const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async(path,data)=>{if(!data)return {items:[],total:0};payload=data;return {...issue(),sequence:1,state:'RESOLVED'}}});
 app.selected.value=issue();app.text.value='已核对';await app.command('RESOLVE');assert.equal(payload.sequence,0);assert.equal(payload.text,'已核对');assert.ok(payload.key);assert.equal(app.selected.value.state,'RESOLVED');assert.equal(app.text.value,'');
});
test('stale or denied action clears the obsolete detail instead of preserving old buttons',async()=>{
 const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:async()=>{throw Error('stale')}});app.selected.value=issue();app.text.value='处理';await app.command('CLOSE');assert.equal(app.selected.value,null);assert.equal(app.error.value,'stale');
});
test('closing while an action is pending discards its eventual result',async()=>{
 const later=deferred();const {app}=setup('DrawingIssues.vue',{user:{role:'engineer'},api:()=>later.promise});app.selected.value=issue();app.text.value='处理';const pending=app.command('COMMENT');app.close();later.resolve({...issue(),sequence:1});await pending;assert.equal(app.selected.value,null);
});
test('navigation after report selects the issue and workspace reset removes the target',()=>{
 const {app}=setup('App.vue',{});app.issueOpen.value=true;app.openIssue('fixed-issue');assert.equal(app.nav.value,'issues');assert.equal(app.issueTarget.value,'fixed-issue');assert.equal(app.issueOpen.value,false);
 app.resetWorkspace();assert.equal(app.issueTarget.value,'');assert.equal(app.issueOpen.value,false);
});
