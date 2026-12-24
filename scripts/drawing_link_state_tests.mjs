// Actual component setup logic with synthetic responses; no browser or network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const id='11111111-2222-3333-4444-555555555555';
const formal=()=>({id,iteration_id:'formal-A',files:[{id:'cad',name:'part.dxf'},{id:'pdf',name:'drawing.PDF'}]});
const response=(value,status=200)=>({ok:status<400,status,json:async()=>value});
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}}
function setup(filename,props={},globals={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+filename,import.meta.url),'utf8'),{filename}).descriptor;
 const script=compileScript(descriptor,{id:'drawing-link-state'});
 const code=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],mounted=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(fn){mounted.push(fn)},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),
  crypto,URL,URLSearchParams,FormData,Blob,console,...globals});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,mounted,events,unmount(){cleanup.forEach(fn=>fn())}};
}
test('formal landing selects the returned formal PDF and never requests full working history',async()=>{
 const calls=[];const {app}=setup('CurrentDrawingView.vue',{id,api:async path=>{calls.push(path);return formal()}});await app.load();
 assert.equal(app.selected.value,'pdf');assert.equal(app.drawing.value.iteration_id,'formal-A');assert.deepEqual(calls,['documents/'+id+'/current-formal']);
});
test('refresh clears an existing drawing while checking and stays empty on denial',async()=>{
 let deny=false;const later=deferred();const {app}=setup('CurrentDrawingView.vue',{id,api:async()=>{if(deny){await later.promise;throw Error('no access')}return formal()}});
 await app.load();deny=true;const loading=app.load();assert.equal(app.drawing.value,null);assert.equal(app.selected.value,'');later.resolve();await loading;
 assert.equal(app.drawing.value,null);assert.equal(app.error.value,'no access');
});
test('late response for a former drawing does not replace the newly selected document',async()=>{
 const old=deferred();const props={id,api:async path=>path.includes(id)?old.promise:{...formal(),id:'next',iteration_id:'next-formal'}};
 const {app}=setup('CurrentDrawingView.vue',props);const pending=app.load();props.id='next';await app.load();old.resolve(formal());await pending;
 assert.equal(app.drawing.value.id,'next');assert.equal(app.drawing.value.iteration_id,'next-formal');
});
test('mismatched formal response and closed view cannot reveal a drawing',async()=>{
 const {app}=setup('CurrentDrawingView.vue',{id,api:async()=>({...formal(),id:'other'})});await app.load();assert.equal(app.drawing.value,null);assert.match(app.error.value,/确认/);
 const later=deferred();const view=setup('CurrentDrawingView.vue',{id,api:()=>later.promise});const pending=view.app.load();view.unmount();later.resolve(formal());await pending;assert.equal(view.app.drawing.value,null);
});
test('login preserves a stable drawing destination until bootstrap completes',async()=>{
 const user={id:1,name:'生产',role:'production',must_change_password:false};const calls=[];
 const {app}=setup('App.vue',{}, {window:{location:{search:'?drawing='+id}},fetch:async path=>{calls.push(path);return response(path==='/api/session'?{csrf:'ready',user:null}:path==='/api/login'?{user,csrf:'csrf'}:path==='/api/bootstrap'?{user,scopes:[],actions:[]}:{items:[],total:0})}});
 await app.signIn();assert.equal(app.nav.value,'drawing');assert.equal(app.drawingTarget.value,id);assert.equal(app.advanced.value.basis,'released');assert.ok(calls.includes('/api/bootstrap'));
});
test('required password change defers drawing navigation until password is changed',async()=>{
 const user={id:1,name:'生产',role:'production',must_change_password:true};let bootCalls=0;
 const {app}=setup('App.vue',{}, {window:{location:{search:'?drawing='+id}},fetch:async path=>{if(path==='/api/bootstrap'){bootCalls++;return response({user:{...user,must_change_password:false},scopes:[],actions:[]})}return response(path==='/api/session'?{csrf:'ready',user:null}:path==='/api/login'?{user,csrf:'csrf'}:{items:[],total:0})}});
 await app.signIn();assert.equal(bootCalls,0);assert.equal(app.drawingTarget.value,'');
 await app.passwordSaved({user:{...user,must_change_password:false},csrf:'new'});assert.equal(app.drawingTarget.value,id);assert.equal(bootCalls,1);
});
test('invalid or repeated drawing parameters are rejected without navigation',()=>{
 for(const search of ['?drawing=https://example.test/','?drawing='+id+'&drawing='+id,'?drawing=']){
  const {app}=setup('App.vue',{}, {window:{location:{search}}});assert.throws(()=>app.applyDrawingEntry(),/链接无效/);assert.equal(app.drawingTarget.value,'');assert.equal(app.nav.value,'library');
 }
});
test('closing the entry removes only its drawing parameter and workspace reset clears link content',()=>{
 let replaced;const {app}=setup('App.vue',{}, {window:{location:{href:'https://edm.example.test/?drawing='+id+'&keep=yes#part'},history:{replaceState(...args){replaced=args[2]}}}});
 app.drawingTarget.value=id;app.drawingLinkOpen.value=true;app.closeDrawingEntry();assert.equal(replaced,'/?keep=yes#part');assert.equal(app.nav.value,'library');
 app.resetWorkspace();assert.equal(app.drawingTarget.value,'');assert.equal(app.drawingLinkOpen.value,false);
});
test('clipboard failure keeps a selectable link and does not claim it was copied',async()=>{
 const {app}=setup('DrawingLinkCard.vue',{id,api:async()=>({url:'https://edm.example.test/?drawing='+id})},{navigator:{clipboard:{writeText:async()=>{throw Error('denied')}}}});
 await app.load();await app.copy();assert.equal(app.copied.value,false);assert.match(app.error.value,/手动复制/);assert.ok(app.link.value.url);
});
test('clipboard and link responses from an old card cannot mark a new card copied',async()=>{
 const late=deferred();const {app,unmount}=setup('DrawingLinkCard.vue',{id,api:async()=>({url:'https://edm.example.test/?drawing='+id})},{navigator:{clipboard:{writeText:()=>late.promise}}});
 await app.load();const copying=app.copy();unmount();late.resolve();await copying;assert.equal(app.link.value,null);assert.equal(app.copied.value,false);
});
