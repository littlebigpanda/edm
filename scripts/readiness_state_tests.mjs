// Actual Vue setup with synthetic responses. No browser or network access.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const plain=value=>JSON.parse(JSON.stringify(value));
const transpile=source=>ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function localModule(name){const mod={exports:{}};vm.runInNewContext(transpile(readFileSync(new URL('../web/src/'+name+'.ts',import.meta.url),'utf8')),{module:mod,exports:mod.exports,crypto,require:n=>n.startsWith('./')?localModule(n.slice(2)):require(n)});return mod.exports}
function setup(name,api,fetch){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name+'.vue',import.meta.url),'utf8'),{filename:name+'.vue'}).descriptor;
 const script=compileScript(descriptor,{id:'readiness-ui'}),mod={exports:{}},cleanup=[];
 vm.runInNewContext(transpile(script.content),{module:mod,exports:mod.exports,require:n=>n==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:n.endsWith('.vue')?{}:n.startsWith('./')?localModule(n.slice(2)):require(n),
 File,Blob,FormData,crypto,AbortController,URLSearchParams,fetch,console});
 const props=vue.reactive({api,user:{id:1},boot:{attribute_templates:[]}});
 return {app:mod.exports.default.setup(props,{expose(){},emit(){}}),props,unmount:()=>cleanup.forEach(fn=>fn())};
}
const response=(body,status=200)=>({status,ok:status<400,json:async()=>body});
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r});return {promise,resolve}};
const doc=(id='a')=>({id,version:2,actions:['view','edit'],reviewers:[],approvers:[],revisions:[{id:1,status:'DRAFT',iterations:[{id:id+'-i',metadata:{attributes:{material:'铝'}},files:[{id:id+'-f',role:'pdf'}]}]}]});
const source=(id='a',extra={})=>({id,code:'合成图号',version:4,source_head_id:id+'-i',attributes:{material:'铝',surface_finish:'阳极'},source_template:{fields:[{key:'material',label:'材料'},{key:'surface_finish',label:'表面处理'}]},template:{id:'mechanical-v1',fields:[{key:'material'},{key:'surface_finish'}]},...extra});
const task=()=>({id:'upload',status:'OPEN',files:[],chunks:[],attributes:{material:'铝',surface_finish:'阳极'},template:source().template});
function seed(app){app.user.value={id:1,role:'engineer'};app.doc.value=doc();app.selectedIteration.value='a-i';app.selectedFile.value='a-f';app.snapshot.value={id:'private'};app.modal.value='snapshot';app.comparison.value={private:true};app.restoreSource.value={id:'old'};}
function packet(app){app.packet.value=[{path:'a.dwg',role:'native',file:new File(['original'],'a.dwg')}];app.reason.value='合成更换原件'}

test('document refresh clears controlled detail preview and snapshot before awaiting permission',async()=>{
 const late=deferred();const {app}=setup('App',null,()=>late.promise);seed(app);const pending=app.openDoc('a',true);
 assert.equal(app.doc.value,null);assert.equal(app.selectedFile.value,'');assert.equal(app.snapshot.value,null);assert.equal(app.restoreSource.value,null);
 late.resolve(response(doc()));await pending;assert.equal(app.doc.value.id,'a');assert.equal(app.selectedFile.value,'a-f');
});
test('permission and network failures leave no old drawing or preview state',async()=>{
 for(const fetch of [async()=>response({error:'失权'},404),async()=>{throw Error('断网')}]){const {app}=setup('App',null,fetch);seed(app);await assert.rejects(app.openDoc('a',true));assert.equal(app.doc.value,null);assert.equal(app.modal.value,'');assert.equal(app.selectedIteration.value,'');assert.equal(app.documentLoading.value,false)}
});
test('older document response cannot replace a more recent selected drawing',async()=>{
 const late=deferred();const {app}=setup('App',null,path=>path.endsWith('/a')?late.promise:Promise.resolve(response(doc('b'))));seed(app);
 const pending=app.openDoc('a').catch(e=>e);await app.openDoc('b');late.resolve(response(doc()));await pending;assert.equal(app.doc.value.id,'b');assert.equal(app.selectedFile.value,'b-f');
});
test('failed older request cannot clear a newer drawing',async()=>{
 const late=deferred();const {app}=setup('App',null,path=>path.endsWith('/a')?late.promise:Promise.resolve(response(doc('b'))));seed(app);
 const pending=app.openDoc('a').catch(e=>e);await app.openDoc('b');late.resolve(response({error:'旧请求'},404));await pending;assert.equal(app.doc.value.id,'b');
});
test('account change clears drawing synchronously and ignores a previous 401',async()=>{
 const late=deferred();const {app}=setup('App',null,()=>late.promise);seed(app);const pending=app.openDoc('a').catch(e=>e);
 app.user.value={id:2,role:'engineer'};late.resolve(response({},401));await pending;assert.equal(app.user.value.id,2);assert.equal(app.doc.value,null);
});
test('reset navigation and unmount invalidate pending drawing loads',async()=>{
 for(const action of ['reset','navigation','unmount']){const late=deferred(),view=setup('App',null,()=>late.promise),app=view.app;seed(app);const pending=app.openDoc('a').catch(e=>e);if(action==='reset')app.resetWorkspace();else if(action==='navigation')app.nav.value='engineering';else view.unmount();late.resolve(response(doc()));await pending;assert.equal(app.doc.value,null)}
});
test('refresh retains only existing iteration and attachment ids and reloads content',async()=>{
 const value=doc();value.revisions[0].iterations[0].files=[{id:'replacement-f',role:'pdf'}];const {app}=setup('App',null,async()=>response(value));seed(app);app.tab.value='history';await app.openDoc('a',true);
 assert.equal(app.selectedIteration.value,'a-i');assert.equal(app.selectedFile.value,'replacement-f');assert.equal(app.tab.value,'history');assert.equal(app.snapshot.value,null);
});
test('late snapshot cannot reopen its modal after another document is opened',async()=>{
 const late=deferred();const {app}=setup('App',null,path=>path.includes('/snapshot')?late.promise:Promise.resolve(response(doc('b'))));seed(app);const pending=app.loadSnapshot({id:1});await app.openDoc('b');late.resolve(response({id:'old',manifest:{items:[{id:'a-i'}]}}));await pending;assert.equal(app.snapshot.value,null);assert.equal(app.doc.value.id,'b');assert.equal(app.modal.value,'');
});
test('source selection prefills current attributes rather than boot or search list data',async()=>{
 const calls=[];const {app}=setup('TransfersView',async path=>{calls.push(path);return source()});await app.selectDoc({id:'a',version:1});assert.deepEqual(plain(app.attributes.value),source().attributes);assert.equal(app.selectedDoc.value.version,4);assert.deepEqual(calls,['transfers/documents/a']);
});
test('only latest source selection can populate attributes',async()=>{
 const late=deferred();const {app}=setup('TransfersView',path=>path.endsWith('/a')?late.promise:Promise.resolve(source('b',{attributes:{material:'钢'}})));
 const pending=app.selectDoc({id:'a'});await app.selectDoc({id:'b'});late.resolve(source());await pending;assert.equal(app.selectedDoc.value.id,'b');assert.equal(app.attributes.value.material,'钢');
});
test('source read failure and account change remove stale upload material',async()=>{
 const {app}=setup('TransfersView',async()=>{throw Object.assign(Error('失权'),{status:404})});app.documents.value=[source()];app.selectedDoc.value=source();app.attributes.value={material:'旧资料'};await app.selectDoc({id:'a'});assert.equal(app.selectedDoc.value,null);assert.equal(Object.keys(app.attributes.value).length,0);assert.equal(app.documents.value.length,0);
 const late=deferred(),view=setup('TransfersView',()=>late.promise);const pending=view.app.selectDoc({id:'a'});view.props.user={id:2};await vue.nextTick();late.resolve(source());await pending;assert.equal(view.app.selectedDoc.value,null);
});
test('task creation preserves source attributes and binds displayed head template and version',async()=>{
 const calls=[];const {app}=setup('TransfersView',async(path,data)=>{calls.push({path,data});return path.startsWith('transfers/documents/')?source():data?task():{items:[]}});
 await app.selectDoc({id:'a'});packet(app);await app.begin();const sent=calls.find(row=>row.data).data;assert.deepEqual(plain(sent.attributes),source().attributes);assert.equal(sent.source_head_id,'a-i');assert.equal(sent.version,4);assert.equal(sent.template.id,'mechanical-v1');
});
test('explicit and template-removed attributes require confirmation before task creation',async()=>{
 const calls=[];const {app}=setup('TransfersView',async(path,data)=>{calls.push({path,data});return path.startsWith('transfers/documents/')?source('a',{template:{id:'v2',fields:[{key:'material'}]}}):data?task():{items:[]}});
 await app.selectDoc({id:'a'});packet(app);assert.equal(app.attributeRemovals.value[0].key,'surface_finish');await app.begin();assert.equal(calls.filter(row=>row.data).length,0);assert.match(app.error.value,/确认/);
 app.attributeClearConfirmed.value=true;await app.begin();assert.equal(calls.filter(row=>row.data).length,1);
});
test('changing another attribute revokes previous clearing confirmation and false zero stay values',async()=>{
 const {app}=setup('TransfersView',async()=>source('a',{attributes:{material:'铝',surface_finish:'阳极',flag:false,number:0},template:{fields:[{key:'material'},{key:'surface_finish'},{key:'flag'},{key:'number'}]}}));await app.selectDoc({id:'a'});
 app.attributes.value.surface_finish='';assert.equal(app.attributeRemovals.value.length,1);app.attributeClearConfirmed.value=true;app.attributes.value.material='钢';assert.equal(app.attributeClearConfirmed.value,false);assert.equal(app.attributeRemovals.value.length,1);
});
test('upload hash computation binds its original target and attribute values',async()=>{
 const late=deferred(),calls=[];const {app}=setup('TransfersView',async(path,data)=>{calls.push({path,data});return data?task():{items:[]}});app.selectedDoc.value=source();app.attributes.value={material:'铝'};app.reason.value='原原因';
 app.packet.value=[{path:'a.dwg',role:'native',file:{name:'a.dwg',size:8,slice(){return {arrayBuffer:()=>late.promise}}}}];const pending=app.begin();app.attributes.value.material='新值';app.reason.value='后原因';late.resolve(new TextEncoder().encode('original').buffer);await pending;
 const sent=calls.find(row=>row.data).data;assert.equal(sent.attributes.material,'铝');assert.equal(sent.reason,'原原因');assert.equal(sent.document_id,'a');
});

test('permission denial while creating a task clears all prefilled protected material',async()=>{
 const {app}=setup('TransfersView',async(path,data)=>{if(data)throw Object.assign(Error('权限已变化'),{status:404});return source()});await app.selectDoc({id:'a'});packet(app);app.documents.value=[source()];await app.begin();assert.equal(app.selectedDoc.value,null);assert.equal(Object.keys(app.attributes.value).length,0);assert.equal(Object.keys(app.originalAttributes.value).length,0);assert.equal(app.packet.value.length,0);assert.equal(app.documents.value.length,0);assert.match(app.error.value,/权限/);
});
test('version conflict preserves edited values for an explicit source recheck',async()=>{
 const {app}=setup('TransfersView',async(path,data)=>{if(data)throw Object.assign(Error('版本已变化'),{status:409});return source()});await app.selectDoc({id:'a'});packet(app);app.attributes.value.material='钢';await app.begin();assert.equal(app.selectedDoc.value.id,'a');assert.equal(app.attributes.value.material,'钢');assert.match(app.error.value,/版本/);
});


test('permission explanation invalidation removes all controlled drawing state',()=>{
 const {app}=setup('App',null,async()=>response({}));seed(app);app.permissionInvalid('授权已变化');assert.equal(app.doc.value,null);assert.equal(app.selectedFile.value,'');assert.equal(app.snapshot.value,null);assert.equal(app.modal.value,'');assert.equal(app.error.value,'授权已变化');
});
test('permission explanation invalidation clears engineering details references and list',()=>{
 const {app}=setup('EngineeringView',async()=>({}));app.selected.value={id:'item'};app.tree.value={private:'content'};app.refs.value={items:[{id:'old'}]};app.list.value=[{id:'old'}];app.total.value=1;app.permissionInvalid('权限已变化');assert.equal(app.selected.value,null);assert.equal(app.tree.value,null);assert.equal(app.refs.value.items.length,0);assert.equal(app.list.value.length,0);assert.equal(app.total.value,0);assert.equal(app.error.value,'权限已变化');
});
