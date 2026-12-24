// Real EngineeringView setup and SSR with synthetic APIs; no browser or production data.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function compiled(ssr=false,cleanup=[],seed='',state={}){
 const source=readFileSync(new URL('../web/src/EngineeringView.vue',import.meta.url),'utf8').replace('onMounted(initialize);','onMounted(initialize);'+seed);
 const descriptor=parse(source,{filename:'EngineeringView.vue'}).descriptor;
 const script=compileScript(descriptor,{id:'change-editor-tests',inlineTemplate:ssr,templateOptions:{ssr}});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{}:require(name),FormData,Date,URLSearchParams,crypto,console,__testState:state});return module.exports.default;
}
const member=(id,label,required=false)=>({revision_id:id,id:id+'-head',label,required,status:'DRAFT'});
const draft=(extra={})=>({id:'change',version:7,status:'DRAFT',created_by:'author',title:'原整改标题',reason:'原整改原因',test_only:true,can_edit:true,snapshot:null,issue_origin:null,items:['item-r'],boms:['bom-r'],documents:['source-r'],member_details:{items:[member('item-r','已选物料名称')],boms:[member('bom-r','已选 BOM 名称')],documents:[member('source-r','来源图纸名称',true)]},...extra});
const candidates=()=>({items:[member('new-item','新配套物料')],boms:[],documents:[member('new-doc','新配套图纸')],attachments:[]});
const user=()=>({id:1,username:'author',role:'engineer',actions:['view','edit','submit']});
function router(initial=draft()){
 let current=initial;const calls=[];
 const api=async(path,data)=>{calls.push({path,data:data?JSON.parse(JSON.stringify(data)):undefined});
  if(data){if(path==='engineering/changes')current={...current,id:'created',version:0,...data};else current={...current,...data,version:current.version+1};for(const kind of ['items','boms','documents'])current.member_details[kind]=current[kind].map(id=>[...draft().member_details[kind],...candidates()[kind]].find(row=>row.revision_id===id)||member(id,id));return {...current}}
  if(path==='engineering/options')return {units:{},kinds:{},users:[]};
  if(path.startsWith('engineering/references?'))return candidates();
  if(path.startsWith('engineering/changes/')&&!path.includes('?'))return current;
  return {items:[],total:0};
 };return {api,calls,get:()=>current};
}
function setup(api,extra={}){const cleanup=[],props=vue.reactive({api,user:user(),boot:{scopes:[{id:1,create:true}]},...extra});const app=compiled(false,cleanup).setup(props,{expose(){},emit(){}});app.section.value='changes';app.selected.value=draft();return {app,props,unmount:()=>cleanup.forEach(fn=>fn())}}
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
test('editing refreshes the target and retains every member absent from the candidate page',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange(true);assert.equal(app.editor.value,'change');assert.equal(app.changeContext.value.id,'change');assert.equal(app.changeContext.value.version,7);assert.equal(app.form.value.title,'原整改标题');assert.deepEqual([...app.changeItems.value],['item-r']);assert.equal(app.chosenMembers('items')[0].label,'已选物料名称');assert.equal(app.changeCandidates.value.items[0].revision_id,'new-item');assert.equal(server.calls[0].path,'engineering/changes/change');assert.match(server.calls[1].path,/for_change=1/);
});
test('editing posts the fixed change ID version and all selected members without creating another change',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange(true);app.form.value.title='新标题';app.toggleChangeMember('items',app.changeCandidates.value.items[0],true);await app.saveChange();const write=server.calls.find(row=>row.data);assert.equal(write.path,'engineering/changes/change');assert.equal(write.data.version,7);assert.deepEqual(write.data.items,['item-r','new-item']);assert.deepEqual(write.data.documents,['source-r']);assert.equal(app.selected.value.version,8);assert.equal(app.selected.value.title,'新标题');assert.equal(app.editor.value,'');assert.match(app.notice.value,/仍须正常送审/);
});
test('new change uses the existing creation API without a fabricated version',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange();app.form.value.title='新建标题';app.form.value.reason='新建原因';app.toggleChangeMember('items',app.changeCandidates.value.items[0],true);await app.saveChange();const write=server.calls.find(row=>row.data);assert.equal(write.path,'engineering/changes');assert.equal(write.data.version,undefined);assert.equal(app.selected.value.id,'created');
});
test('source document cannot be removed through either selection control or direct payload mutation',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange(true);app.removeChangeMember('documents','source-r');assert.deepEqual([...app.changeDocs.value],['source-r']);app.changeDocs.value=[];await app.saveChange();assert.equal(server.calls.filter(row=>row.data).length,0);assert.match(app.error.value,/必须保留来源图纸/);
});
test('candidate searching preserves selections and known labels while replacing only candidate results',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange(true);app.changeQuery.value='新配套';await app.searchChangeMembers();assert.match(server.calls.at(-1).path,/q=/);assert.deepEqual([...app.changeItems.value],['item-r']);assert.equal(app.chosenMembers('items')[0].label,'已选物料名称');
});
test('ordinary selected members can be explicitly removed and selected again without duplicates',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange(true);app.removeChangeMember('items','item-r');assert.equal(app.changeItems.value.length,0);const row=app.changeCandidates.value.items[0];app.toggleChangeMember('items',row,true);app.toggleChangeMember('items',row,true);assert.deepEqual([...app.changeItems.value],['new-item']);
});
test('another author frozen state or missing submit capability cannot start editing',async()=>{
 for(const changed of [{can_edit:false},{created_by:'other'},{status:'REVIEW'}]){const server=router(draft(changed)),{app}=setup(server.api);app.selected.value=draft(changed);await app.startChange(true);assert.equal(server.calls.length,0);assert.equal(app.editor.value,'')}
 const server=router(),{app}=setup(server.api,{user:{...user(),actions:['edit']}});await app.startChange(true);await app.startChange();assert.equal(server.calls.length,0);
});
test('missing current member descriptions fail closed instead of silently dropping IDs',async()=>{
 const server=router(draft({member_details:{items:[],boms:[],documents:[]}})),{app}=setup(server.api);await app.startChange(true);assert.equal(app.selected.value,null);assert.equal(app.changeItems.value.length,0);assert.equal(app.editor.value,'');assert.match(app.error.value,/核对不完整/);
});
test('server conflict clears old member labels fields and candidates',async()=>{
 const server=router(),{app}=setup(async(path,data)=>{if(data)throw Object.assign(Error('版本冲突'),{status:409});return server.api(path)});await app.startChange(true);await app.saveChange();assert.equal(app.selected.value,null);assert.equal(app.editor.value,'');assert.equal(Object.keys(app.form.value).length,0);assert.equal(app.changeCandidates.value.items.length,0);assert.equal(app.chosenMembers('items').length,0);
});
test('uncertain transport result blocks blind repeated save until an explicit refresh',async()=>{
 const server=router();let writes=0;const {app}=setup(async(path,data)=>{if(data){writes++;throw Error('network lost')}return server.api(path)});await app.startChange(true);await app.saveChange();await app.saveChange();assert.equal(writes,1);assert.equal(app.changeUncertain.value,true);assert.match(app.error.value,/结果尚未确认/);
});
test('mismatched change identity or version receipt is discarded',async()=>{
 for(const reply of [{id:'other',version:8},{id:'change',version:7}]){const server=router(),{app}=setup(async(path,data)=>data?reply:server.api(path));await app.startChange(true);await app.saveChange();assert.equal(app.selected.value,null);assert.match(app.error.value,/回执不匹配/)}
});
test('opening an inaccessible replacement clears the previous detail and editor before waiting',async()=>{
 const server=router(),{app}=setup(async(path,data)=>path==='engineering/changes/denied'?Promise.reject(Object.assign(Error('无权查看'),{status:404})):server.api(path,data));await app.startChange(true);await app.run(()=>app.open('denied'));assert.equal(app.selected.value,null);assert.equal(app.editor.value,'');assert.equal(app.changeItems.value.length,0);
});
test('two target reads cannot let the earlier late detail overwrite the newer selection',async()=>{
 const late=deferred(),{app}=setup(async path=>path.endsWith('/old')?late.promise:draft({id:'new'}));const pending=app.open('old');await app.open('new');late.resolve(draft({id:'old'}));await pending;assert.equal(app.selected.value.id,'new');
});
test('account change during candidate search clears old names and ignores its late result',async()=>{
 const late=deferred(),server=router();let slow=false;const {app,props}=setup(async(path,data)=>slow&&path.includes('for_change')?late.promise:server.api(path,data));await app.startChange(true);slow=true;const pending=app.searchChangeMembers();props.user={...user(),id:2,username:'next'};assert.equal(app.selected.value,null);late.resolve(candidates());await pending;assert.equal(app.changeCandidates.value.items.length,0);assert.equal(Object.keys(app.form.value).length,0);
});
test('account change during save never applies the old result or success message',async()=>{
 const late=deferred(),server=router(),{app,props}=setup(async(path,data)=>data?late.promise:server.api(path));await app.startChange(true);const pending=app.saveChange();props.user={...user(),id:2,username:'next'};late.resolve(draft({version:8}));await pending;assert.equal(app.selected.value,null);assert.equal(app.notice.value,'');assert.equal(app.changeContext.value,null);
});
test('initial target switching while detail is pending continues to the latest requested target',async()=>{
 const late=deferred(),server=router(),{app,props}=setup(async(path,data)=>path==='engineering/changes/old'?late.promise:path==='engineering/changes/next'?draft({id:'next'}):server.api(path,data));const pending=app.run(()=>app.open('old'));props.initialChange='next';late.resolve(draft({id:'old'}));await pending;assert.equal(app.selected.value.id,'next');assert.equal(app.editor.value,'');
});
test('unmount clears draft fields and ignores a pending save receipt',async()=>{
 const late=deferred(),server=router(),view=setup(async(path,data)=>data?late.promise:server.api(path));await view.app.startChange(true);const pending=view.app.saveChange();view.unmount();late.resolve(draft({version:8}));await pending;assert.equal(view.app.selected.value,null);assert.equal(Object.keys(view.app.form.value).length,0);
});
test('double click save sends one mutation with captured member arrays',async()=>{
 const late=deferred(),server=router();let writes=0,payload;const {app}=setup(async(path,data)=>{if(data){writes++;payload=data;return late.promise}return server.api(path)});await app.startChange(true);const pending=app.saveChange();await app.saveChange();app.changeItems.value.push('late-edit');assert.equal(writes,1);assert.deepEqual([...payload.items],['item-r']);late.resolve(draft({version:8}));await pending;
});
test('candidate labels cannot be injected from a detached stale row object',async()=>{
 const server=router(),{app}=setup(server.api);await app.startChange(true);app.toggleChangeMember('items',member('injected','未知候选'),true);assert.deepEqual([...app.changeItems.value],['item-r']);
});
test('whitespace title reason and empty membership never reach the save endpoint',async()=>{
 for(const field of ['title','reason','members']){const server=router(),{app}=setup(server.api);await app.startChange();app.form.value.title='标题';app.form.value.reason='原因';if(field!=='members')app.changeItems.value=['new-item'];if(field!=='members')app.form.value[field]=' ';await app.saveChange();assert.equal(server.calls.filter(row=>row.data).length,0)}
});
async function renderDraft(value=draft(),mode='detail',actor=user()){
 const seed="section.value='changes';selected.value=__testState.value;"+(mode==='edit'?"changeContext.value={id:selected.value.id,version:selected.value.version,owner:scopeIdentity(),required:['source-r']};rememberMembers(selected.value.member_details);changeItems.value=[...selected.value.items];changeBoms.value=[...selected.value.boms];changeDocs.value=[...selected.value.documents];form.value={title:selected.value.title,reason:selected.value.reason,test_only:true};editor.value='change';changeCandidates.value=__testState.candidates;":"");
 return renderToString(createSSRApp(compiled(true,[],seed,{value,candidates:candidates()}),{api:async()=>{},user:actor,boot:{scopes:[]}}));
}
test('draft detail SSR shows all named members and an authorized edit entry',async()=>{
 const html=await renderDraft();for(const label of ['已选物料名称','已选 BOM 名称','来源图纸名称','编辑标题、原因与配套成员'])assert.ok(html.includes(label),label);
});
test('draft editor SSR shows pinned members source retention search and normal approval semantics',async()=>{
 const html=await renderDraft(draft(),'edit');for(const label of ['编辑配套变更草稿','已选物料名称','来源图纸必须保留','查询可选成员','已选成员单独保留','保存变更草稿','后续按原流程审核'])assert.ok(html.includes(label),label);assert.doesNotMatch(html,/创建配套变更<\/button>/);
});
test('read-only or non-owner draft SSR cannot expose edit or submit controls',async()=>{
 for(const value of [draft({can_edit:false}),draft({created_by:'other'})]){const html=await renderDraft(value);assert.doesNotMatch(html,/编辑标题、原因与配套成员|冻结整套快照并送审/)}
});
