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
function compiled(name,ssr=false,cleanup=[]){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name,import.meta.url),'utf8'),{filename:name}).descriptor;
 const source=compileScript(descriptor,{id:'issue-draft',inlineTemplate:ssr,templateOptions:{ssr}}).content;
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console});
 return module.exports.default;
}
const issue=()=>({id:'problem',sequence:3,can_create_change_draft:true,change_drafts:[]});
const candidate=()=>({revision_id:'revision-B',iteration_id:'iteration-1',document_version:12,document_code:'DWG-1',revision:'B',iteration:1});
const option=()=>({issue_id:'problem',sequence:3,candidate:candidate(),title:'整改安装孔',reason:'核对配套尺寸',unavailable:''});
function setup(api=async()=>option()){
 const cleanup=[],events=[],props=vue.reactive({api,issue:issue(),userId:1,disabled:false});
 const app=compiled('IssueChangeDrafts.vue',false,cleanup).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
test('preparation returns the exact source issue and checked-in candidate',async()=>{
 let path;const {app}=setup(async value=>{path=value;return option()});await app.prepare();assert.equal(path,'drawing-issues/problem/change-drafts');assert.equal(app.options.value.candidate.iteration_id,'iteration-1');assert.equal(app.title.value,'整改安装孔');assert.equal(app.testOnly.value,true);
});
test('explicit creation sends exact work identifiers and editable title/reason only',async()=>{
 let sent;const {app,events}=setup(async(_,data)=>{if(data){sent=data;return {...issue(),sequence:4}}return option()});await app.prepare();app.title.value='明确的变更标题';app.reason.value='明确的变更原因';await app.create();
 assert.equal(sent.draft.iteration_id,'iteration-1');assert.equal(sent.draft.document_version,12);assert.equal(sent.draft.title,'明确的变更标题');assert.equal(sent.draft.reason,'明确的变更原因');assert.equal(sent.draft.test_only,true);assert.ok(sent.key);assert.equal(sent.action,undefined);assert.equal(sent.resolution,undefined);assert.ok(events.some(e=>e[0]==='changed'));
});
test('missing candidate and empty required fields cannot create',async()=>{
 let writes=0;const {app}=setup(async(_,data)=>{if(data)writes++;return option()});await app.create();await app.prepare();app.title.value=' ';await app.create();app.title.value='标题';app.reason.value='';await app.create();assert.equal(writes,0);
});
test('stale option identity cannot be used after issue sequence changes',async()=>{
 let writes=0;const {app,props}=setup(async(_,data)=>{if(data)writes++;return option()});await app.prepare();props.issue.sequence=4;await app.create();assert.equal(writes,0);await vue.nextTick();assert.equal(app.options.value,null);
});
test('late preparation responses are discarded after changing issue or account',async()=>{
 for(const field of ['issue','userId']){const late=deferred(),{app,props}=setup(()=>late.promise);const pending=app.prepare();if(field==='issue')props.issue={...issue(),id:'other'};else props.userId=2;await vue.nextTick();late.resolve(option());await pending;assert.equal(app.options.value,null);assert.equal(app.reason.value,'')}
});
test('same-tick issue/account changes cannot submit a previous candidate before watchers run',async()=>{
 for(const field of ['issue','userId']){let writes=0;const {app,props}=setup(async(_,data)=>{if(data)writes++;return option()});await app.prepare();if(field==='issue')props.issue={...issue(),id:'other'};else props.userId=2;await app.create();assert.equal(writes,0)}
});
test('mismatched source response clears parent through invalid event',async()=>{
 const {app,events}=setup(async()=>({...option(),sequence:4}));await app.prepare();assert.equal(app.options.value,null);assert.ok(events.some(e=>e[0]==='invalid'));
});
test('transport retry preserves one idempotency key and exact candidate',async()=>{
 const sent=[];const {app}=setup(async(_,data)=>{if(!data)return option();sent.push(data);if(sent.length===1)throw Error('connection lost');return {...issue(),sequence:4}});await app.prepare();await app.create();assert.match(app.error.value,/重试/);await app.create();assert.equal(sent.length,2);assert.equal(sent[0].key,sent[1].key);assert.deepEqual(sent[0].draft,sent[1].draft);
});
test('editing after transport failure uses a distinct request key',async()=>{
 const sent=[];const {app}=setup(async(_,data)=>{if(!data)return option();sent.push(data);throw Error('connection lost')});await app.prepare();await app.create();app.title.value='新标题';await app.create();assert.notEqual(sent[0].key,sent[1].key);
});
test('server permission or stale rejection clears form and asks parent to discard details',async()=>{
 for(const status of [403,404,409]){const {app,events}=setup(async(_,data)=>{if(!data)return option();throw Object.assign(Error('denied'),{status})});await app.prepare();await app.create();assert.equal(app.options.value,null);assert.equal(app.title.value,'');assert.ok(events.some(e=>e[0]==='invalid'))}
});
test('duplicate clicks start one request and late result cannot affect another account',async()=>{
 const late=deferred();let count=0;const {app,props,events}=setup(async(_,data)=>{if(!data)return option();count++;return late.promise});await app.prepare();const pending=app.create();await app.create();assert.equal(count,1);props.userId=2;await vue.nextTick();late.resolve({...issue(),sequence:4});await pending;assert.ok(!events.some(e=>e[0]==='changed'));
});
test('unmount suppresses late mutation result and clears confidential form values',async()=>{
 const late=deferred(),view=setup(async(_,data)=>data?late.promise:option());await view.app.prepare();const pending=view.app.create();view.unmount();late.resolve({...issue(),sequence:4});await pending;assert.equal(view.app.reason.value,'');assert.ok(!view.events.some(e=>e[0]==='changed'));
});
test('mismatched mutation response cannot be accepted as a new issue draft',async()=>{
 for(const response of [{id:'other',sequence:4},{id:'problem',sequence:3},{id:'problem',sequence:'invalid'}]){const {app,events}=setup(async(_,data)=>data?response:option());await app.prepare();await app.create();assert.ok(events.some(e=>e[0]==='invalid'));assert.ok(!events.some(e=>e[0]==='changed'))}
});
test('production read-only and disabled components cannot prepare or create',async()=>{
 let count=0;const {app,props}=setup(async()=>{count++;return option()});props.issue.can_create_change_draft=false;await app.prepare();await app.create();props.issue.can_create_change_draft=true;props.disabled=true;await app.prepare();assert.equal(count,0);
});
test('origin navigation emits concrete change ID and respects pending state',()=>{
 const {app,events}=setup();app.open({change_id:'change-1'});assert.deepEqual(JSON.parse(JSON.stringify(events[0])),['open',{kind:'changes',id:'change-1'}]);app.pending.value=true;app.open({change_id:'change-2'});assert.equal(events.length,1);
});
test('SSR hides unauthorized panel and escapes authorized origin metadata',async()=>{
 let html=await renderToString(createSSRApp(compiled('IssueChangeDrafts.vue',true),{api:async()=>{},issue:{...issue(),can_create_change_draft:false},userId:2}));assert.doesNotMatch(html,/从问题发起变更/);
 html=await renderToString(createSSRApp(compiled('IssueChangeDrafts.vue',true),{api:async()=>{},issue:{...issue(),change_drafts:[{id:'origin',title:'<script>标题</script>',status:'DRAFT',source_sequence:0,actor:{name:'设计员'},revision:'B',iteration:1}]},userId:1}));
 assert.match(html,/&lt;script&gt;/);assert.match(html,/创建前问题序号 0/);assert.match(html,/不会修改图纸、自动送审或解决问题/);assert.match(html,/打开来源变更/);
});
