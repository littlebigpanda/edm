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
 const source=compileScript(descriptor,{id:'issue-change',inlineTemplate:ssr,templateOptions:{ssr}}).content;
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),crypto,URLSearchParams,console});
 return module.exports.default;
}
const issue=()=>({id:'problem',sequence:3,can_link_change:true,change_links:[],actions:{resolve:true},assignee:{id:1}});
const candidate=()=>({snapshot_id:'snapshot',snapshot_sha256:'a'.repeat(64),change_id:'change',title:'整改变更',status:'REVIEW'});
const option=()=>({issue_id:'problem',sequence:3,items:[candidate()],more:false});
const release=()=>({issue_id:'problem',sequence:3,link_id:'link',release:{release_id:'release-B',snapshot_sha256:'b'.repeat(64),revision:'B'}});
function setup(api=async()=>option(),name='IssueChangeLinks.vue'){
 const cleanup=[],events=[],props=vue.reactive({api,issue:issue(),userId:1,disabled:false,user:{id:1,role:'engineer'}});
 const app=compiled(name,false,cleanup).setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}

test('candidate query is scoped to issue and exact returned sequence',async()=>{
 let path;const {app}=setup(async value=>{path=value;return option()});app.query.value='安装孔';await app.candidates();
 assert.match(path,/drawing-issues\/problem\/changes\?q=/);assert.match(path,/%E5/);assert.equal(app.options.value.sequence,3);assert.equal(app.choice.value,'');
});
test('association submits the selected immutable snapshot and preserves a required reason',async()=>{
 let sent;const {app,events}=setup(async(path,data)=>{if(data){sent=data;return {...issue(),sequence:4}}return option()});await app.candidates();app.choice.value='snapshot';app.text.value='核对后的整改说明';await app.link();
 assert.equal(sent.change.kind,'LINK');assert.equal(sent.change.snapshot_id,'snapshot');assert.equal(sent.change.snapshot_sha256,'a'.repeat(64));assert.equal(sent.text,'核对后的整改说明');assert.equal(sent.sequence,3);assert.ok(sent.key);assert.ok(events.some(row=>row[0]==='changed'&&row[1].sequence===4));
});
test('empty reason, unknown selection and stale choices cannot create an association',async()=>{
 let writes=0;const {app,props}=setup(async(_,data)=>{if(data)writes++;return option()});await app.candidates();app.choice.value='snapshot';await app.link();
 app.text.value='说明';app.choice.value='other';await app.link();app.choice.value='snapshot';props.issue.sequence=4;await app.link();assert.equal(writes,0);
});
test('late candidate responses cannot survive a changed search term',async()=>{
 const late=deferred(),{app}=setup(()=>late.promise);const pending=app.candidates();app.query.value='新的条件';late.resolve(option());await pending;assert.equal(app.options.value,null);
});
test('issue or account changes invalidate pending candidate responses and clear reason',async()=>{
 for(const field of ['issue','userId']){
  const late=deferred(),{app,props}=setup(()=>late.promise);app.text.value='旧账号说明';const pending=app.candidates();
  if(field==='issue')props.issue={...issue(),id:'other'};else props.userId=2;
  await vue.nextTick();late.resolve(option());await pending;assert.equal(app.options.value,null);assert.equal(app.text.value,'');
 }
});
test('duplicate clicks start one mutation and a mismatched response is rejected',async()=>{
 let mutations=0;const late=deferred();const {app,events}=setup(async(_,data)=>{if(data){mutations++;return late.promise}return option()});await app.candidates();app.choice.value='snapshot';app.text.value='说明';const pending=app.link();await app.link();assert.equal(mutations,1);
 late.resolve({...issue(),id:'other',sequence:4});await pending;assert.ok(events.some(row=>row[0]==='invalid'));assert.ok(!events.some(row=>row[0]==='changed'));
});
test('withdrawal uses the exact relationship ID and does not send a lifecycle action',async()=>{
 let sent;const {app}=setup(async(_,data)=>{sent=data;return {...issue(),sequence:4}});app.text.value='撤销误关联';await app.withdraw({id:'link',withdrawn:false,can_withdraw:true});
 assert.equal(sent.change.kind,'WITHDRAW');assert.equal(sent.change.id,'link');assert.equal(sent.action,undefined);assert.equal(sent.resolution,undefined);
});
test('read-only and already withdrawn records cannot trigger withdrawal',async()=>{
 let count=0;const {app}=setup(async()=>{count++;return issue()});app.text.value='说明';await app.withdraw({can_withdraw:false});await app.withdraw({can_withdraw:true,withdrawn:true});assert.equal(count,0);
});
test('explicit basis selection returns only the fixed release after identity checks',async()=>{
 const {app,events}=setup(async()=>release());await app.basis({id:'link',can_use_resolution:true});
 const value=events.find(row=>row[0]==='basis')[1];assert.equal(value.release.release_id,'release-B');assert.equal(value.sequence,3);assert.ok(!events.some(row=>row[0]==='changed'));
});
test('wrong link or stale basis is not emitted for issue resolution',async()=>{
 for(const altered of [{link_id:'other'},{sequence:4}]){
  const {app,events}=setup(async()=>({...release(),...altered}));await app.basis({id:'link',can_use_resolution:true});assert.ok(!events.some(row=>row[0]==='basis'));assert.ok(events.some(row=>row[0]==='invalid'));
 }
});
test('unmount prevents late mutation or basis response from changing the parent',async()=>{
 const late=deferred(),view=setup(()=>late.promise);const pending=view.app.basis({id:'link',can_use_resolution:true});view.unmount();late.resolve(release());await pending;
 assert.ok(!view.events.some(row=>row[0]==='basis'||row[0]==='changed'));assert.equal(view.app.options.value,null);
});
test('permission failures clear choices and ask parent to discard stale detail',async()=>{
 const {app,events}=setup(async()=>{throw Error('revoked')});app.options.value=option();await app.candidates();assert.equal(app.options.value,null);assert.ok(events.some(row=>row[0]==='invalid'&&row[1]==='revoked'));
});
test('navigation emits the concrete change identity and is disabled during a mutation',()=>{
 const {app,props,events}=setup();app.open({change_id:'change'});assert.equal(events[0][0],'open');assert.equal(events[0][1].kind,'changes');assert.equal(events[0][1].id,'change');props.disabled=true;app.open({change_id:'other'});assert.equal(events.length,1);
});
test('parent uses a selected change release only for the current issue and sequence',()=>{
 const {app}=setup(undefined,'DrawingIssues.vue');app.selected.value=issue();app.changeBasis(release());assert.equal(app.basis.value.release_id,'release-B');assert.equal(app.basisRequested.value,true);
 app.resetBasis();app.changeBasis({...release(),sequence:4});assert.equal(app.basis.value,null);app.changeBasis({...release(),issue_id:'other'});assert.equal(app.basis.value,null);
});
test('parent clears issue, placement and selected basis on a link access failure',()=>{
 const {app}=setup(undefined,'DrawingIssues.vue');app.selected.value=issue();app.changeBasis(release());app.changeFailed('关联已不可访问');assert.equal(app.selected.value,null);assert.equal(app.basis.value,null);assert.equal(app.placementOpen.value,false);assert.match(app.error.value,/不可访问/);
});
test('SSR hides an empty production panel and renders authorized state with escaped titles',async()=>{
 let html=await renderToString(createSSRApp(compiled('IssueChangeLinks.vue',true),{api:async()=>{},issue:{...issue(),can_link_change:false},userId:2}));assert.doesNotMatch(html,/关联工程变更/);
 const value={...issue(),change_links:[{id:'link',change_id:'change',title:'<script>变更</script>',status:'RELEASED',actor:{name:'设计员'},sequence:1,snapshot_id:'snapshot',snapshot_sha256:'hash',release:{revision:'B',current:true},can_withdraw:true,can_use_resolution:true}]};
 html=await renderToString(createSSRApp(compiled('IssueChangeLinks.vue',true),{api:async()=>{},issue:value,userId:1}));
 assert.match(html,/&lt;script&gt;/);assert.match(html,/选择此变更正式版作为处理依据/);assert.match(html,/<button[^>]*disabled[^>]*>按下方说明撤销关联/);assert.match(html,/不会自动解决或关闭问题/);
});
