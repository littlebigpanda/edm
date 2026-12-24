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
function setup(filename,api,extra={},propsExtra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'flow-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[],intervals=[];
 const document={visibilityState:'visible',addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch:vue.watch}:name.endsWith('.vue')?{}:require(name),
  crypto,AbortController,URLSearchParams,File,Blob,FormData,URL,document,console,setTimeout,setInterval(fn){intervals.push(fn);return intervals.length},clearInterval(id){intervals[id-1]=null},...extra});
 const props=vue.reactive({api,user:{id:1},revision:0,entries:[],basket:[],parameters:'q=current&basis=active',busy:false,download:async()=>{},...propsExtra});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,document,events,intervals,mounted,unmount(){cleanup.forEach(fn=>fn())}};
}
const fixed=(id='old')=>({document_id:'doc',iteration_id:id,version:'A.1',title:'固定版本'});
const collection=(id=1)=>({id,name:'合成资料集',description:'说明',version:2,items:[fixed()],unavailable_count:0});
const teamRow=()=>({id:3,name:'组内查询',description:'说明',group_id:8,version:4,parameters:{q:'stored',basis:'released'},editable:true});
const teamData={items:[],groups:[{id:8,name:'合成组',editable:true}],total:0,page_size:20};
const empty=path=>path.startsWith('team-searches')?teamData:{items:[]};
const plain=value=>JSON.parse(JSON.stringify(value));

test('slow collection response cannot replace a more recent selection',async()=>{
 const first=deferred(),second=deferred();let calls=0;const {app}=setup('LibraryPresets.vue',()=>++calls===1?first.promise:second.promise);
 const one=app.openCollection({id:1}),two=app.openCollection({id:2});second.resolve(collection(2));await two;first.resolve(collection(1));await one;assert.equal(app.selected.value.id,2);
});
test('refresh clears detail and rejects an older detail response',async()=>{
 const reply=deferred();const {app}=setup('LibraryPresets.vue',path=>path.includes('/1')?reply.promise:Promise.resolve(empty(path)));
 const opening=app.openCollection({id:1});await app.load();reply.resolve(collection());await opening;assert.equal(app.selected.value,null);
});
test('unmount clears stored names and rejects late list responses',async()=>{
 const reply=deferred();const {app,unmount}=setup('LibraryPresets.vue',()=>reply.promise);app.selected.value=collection();app.teamEdit.value=teamRow();app.collectionName.value='private';
 const loading=app.load();unmount();reply.resolve({items:[{name:'old private'}],groups:[],total:1,page_size:20});await loading;
 assert.equal(app.collections.value.length,0);assert.equal(app.team.value.items.length,0);assert.equal(app.collectionName.value,'');assert.equal(app.teamEdit.value,null);
});
test('new collection captures exact basket references before saving',async()=>{
 const reply=deferred(),calls=[];const {app,props}=setup('LibraryPresets.vue',(path,data)=>{calls.push({path,data});return data?reply.promise:Promise.resolve(empty(path))},{},{basket:[fixed()]});
 app.collectionName.value='stored set';const saving=app.saveCollection();props.basket=[fixed('new')];reply.resolve({id:1});await saving;
 assert.deepEqual(plain(calls[0].data.items),[{document_id:'doc',iteration_id:'old'}]);assert.equal(calls[0].data.name,'stored set');
});
test('collection rename preserves versions unless replacement is checked',async()=>{
 const calls=[];const {app}=setup('LibraryPresets.vue',async(path,data)=>{if(data)calls.push(data);return empty(path)},{},{basket:[fixed('new')]});
 app.selected.value=collection();app.collectionName.value='rename';await app.saveCollection();assert.equal(calls[0].items[0].iteration_id,'old');assert.equal(calls[0].version,2);
 app.selected.value=collection();app.collectionName.value='replace';app.replaceItems.value=true;await app.saveCollection();assert.equal(calls[1].items[0].iteration_id,'new');
});
test('incomplete collection cannot silently save or load only accessible rows',async()=>{
 let calls=0;const {app,events}=setup('LibraryPresets.vue',async()=>{calls++;return {}});app.selected.value={...collection(),unavailable_count:1};
 await app.useCollection();await app.saveCollection();assert.equal(calls,0);assert.equal(events.length,0);assert.match(app.error.value,/不可访问/);
});
test('loading a collection uses a fresh version-checked server result',async()=>{
 const calls=[];const {app,events}=setup('LibraryPresets.vue',async(path,data)=>{calls.push({path,data});return {items:[fixed('server')]}});app.selected.value=collection();
 await app.useCollection();assert.equal(calls[0].data.action,'use');assert.equal(calls[0].data.version,2);assert.equal(events[0][0],'basket');assert.equal(events[0][1][0].iteration_id,'server');
});
test('revoked collection use clears detail without replacing basket',async()=>{
 const {app,events}=setup('LibraryPresets.vue',async()=>{throw Error('资料不可访问')});app.selected.value=collection();await app.useCollection();assert.equal(app.selected.value,null);assert.equal(events.length,0);assert.match(app.error.value,/不可访问/);
});
test('team query name edit retains stored filters unless explicitly replaced',async()=>{
 const calls=[];const {app}=setup('LibraryPresets.vue',async(path,data)=>{if(data)calls.push(data);return empty(path)});
 app.editTeam(teamRow());app.teamName.value='new name';await app.saveTeam();assert.equal(calls[0].parameters.q,'stored');assert.equal(calls[0].version,4);
 app.editTeam(teamRow());app.replaceFilters.value=true;await app.saveTeam();assert.equal(calls[1].parameters.q,'current');
});
test('team create requires explicit group selection',async()=>{
 let calls=0;const {app}=setup('LibraryPresets.vue',async path=>{calls++;return empty(path)});app.teamName.value='query';await app.saveTeam();assert.equal(calls,0);assert.match(app.error.value,/用户组/);
});
test('team apply rechecks membership and ignores cached parameters',async()=>{
 const calls=[];const {app,events}=setup('LibraryPresets.vue',async(path,data)=>{calls.push({path,data});return {parameters:{q:'fresh'}}});await app.useTeam(teamRow());
 assert.equal(calls[0].path,'team-searches/3');assert.equal(calls[0].data.version,4);assert.equal(events[0][0],'apply');assert.equal(events[0][1].q,'fresh');
});
test('removed group clears cached shared query information on failed apply',async()=>{
 const {app,events}=setup('LibraryPresets.vue',async()=>{throw Error('无访问权限')});app.team.value={...teamData,items:[teamRow()]};app.editTeam(teamRow());
 await app.useTeam(teamRow());assert.equal(app.team.value.items.length,0);assert.equal(app.teamEdit.value,null);assert.equal(events.length,0);
});
test('leaving library during apply cannot restore its old selection',async()=>{
 const reply=deferred();const {app,events,unmount}=setup('LibraryPresets.vue',()=>reply.promise);const applying=app.useTeam(teamRow());unmount();reply.resolve({parameters:{q:'private'}});await applying;assert.equal(events.length,0);
});
test('delete confirmation binds identity and version and cannot submit twice',async()=>{
 const reply=deferred(),calls=[];const {app}=setup('LibraryPresets.vue',(path,data)=>{if(data){calls.push({path,data});return reply.promise}return Promise.resolve(empty(path))});
 app.askDelete('team',teamRow());const deleting=app.remove();app.askDelete('collection',collection());await app.remove();reply.resolve({});await deleting;
 assert.equal(calls.length,1);assert.equal(calls[0].path,'team-searches/3');assert.equal(calls[0].data.version,4);
});
test('newest list response wins over an older successful refresh',async()=>{
 const first=deferred(),second=deferred();let count=0;const {app}=setup('LibraryPresets.vue',()=>++count<=2?first.promise:second.promise);
 const old=app.load(),fresh=app.load();second.resolve({items:[{id:2}],groups:[],total:1,page_size:20});await fresh;first.resolve({items:[{id:1}],groups:[],total:1,page_size:20});await old;
 assert.equal(app.collections.value[0].id,2);assert.equal(app.team.value.items[0].id,2);
});
test('failed refresh removes shared metadata and closes editors',async()=>{
 const {app}=setup('LibraryPresets.vue',async()=>{throw Error('权限已变化')});app.collections.value=[collection()];app.team.value={...teamData,items:[teamRow()]};app.editTeam(teamRow());app.selected.value=collection();
 await app.load();assert.equal(app.collections.value.length,0);assert.equal(app.team.value.items.length,0);assert.equal(app.teamEdit.value,null);assert.equal(app.selected.value,null);assert.match(app.error.value,/权限已变化/);
});
test('app applies shared query from a document detail and returns to results',async()=>{
 const {app}=setup('App.vue',null,{fetch:async()=>({ok:true,status:200,json:async()=>({items:[],total:0})})});app.doc.value={id:'old-doc'};app.snapshot.value={id:'old-snapshot'};
 await app.applySavedSearch({q:'shared',basis:'released'});assert.equal(app.doc.value,null);assert.equal(app.snapshot.value,null);assert.equal(app.q.value,'shared');assert.equal(app.advanced.value.basis,'released');
});
test('app replaces basket with fixed rows and preserves it while another mutation runs',()=>{
 const {app}=setup('App.vue',null);app.basket.value=[fixed('previous')];app.replaceBasket([fixed('saved')]);assert.equal(app.basket.value.length,1);assert.equal(app.basket.value[0].iteration_id,'saved');app.busy.value=true;app.replaceBasket([fixed('blocked')]);assert.equal(app.basket.value[0].iteration_id,'saved');
});
