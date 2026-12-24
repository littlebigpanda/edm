// Verify Vue state changes independent of any production instance.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createRequire} from 'node:module';
const vue=createRequire(import.meta.url)('vue');
const source=readFileSync(new URL('../web/src/DirectoryView.vue',import.meta.url),'utf8');
const code=ts.transpileModule(compileScript(parse(source).descriptor,{id:'dir-view'}).content,
 {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const u={id:2,username:'temp',first_name:'样例',profile__role:'engineer',profile__company_id:1,profile__department_id:3,
 groups:[{id:6,name:'研发'}],is_active:true,must_change_password:true,expected_state:'verified'};
const state=()=>({companies:[{id:1,name:'合成公司'}],departments:[{id:3,name:'研发部',company_id:1}],
 roles:[{key:'engineer',actions:['view','edit']}],groups:[{id:6,name:'研发'}],users:[u],state:'v1'});
const flush=async()=>{await vue.nextTick();await new Promise(f=>setImmediate(f));await vue.nextTick()};
function page(api,companies=false){
 const module={exports:{}},hooks=[],events=[],pending=new Map();let counter=0;
 const document={hidden:false,addEventListener(){},removeEventListener(){}};
 vm.runInNewContext(code,{module,exports:module.exports,document,console,
  require:k=>k==='vue'?{...vue,onMounted(){},onBeforeUnmount:f=>hooks.push(f)}:{},
  setTimeout(f){const n=++counter;pending.set(n,f);return n},clearTimeout(n){pending.delete(n)}});
 const app=module.exports.default.setup({api,user:{id:1},companies,busy:false},{emit:(...args)=>events.push(args),expose(){}});
 return {app,events,document,stop(){hooks.forEach(fn=>fn())},async preview(){await flush();const work=[...pending.values()];pending.clear();return Promise.all(work.map(f=>f()))}}
}
test('one company is selected and the user and chosen groups go in one request',async()=>{
 const sent=[],h=page(async(_,d)=>{if(!d)return state();if(d.operation==='preview')return {scopes:[]};sent.push(d);return {id:3}});
 const a=h.app;await a.load();a.open('add');Object.assign(a.form.value,{name:'测试',username:'test',password:'synthetic-test',reason:'合成',groups:[6]});
 assert.equal(a.form.value.company_id,1);await h.preview();await a.save();assert.equal(sent.length,1);
 assert.equal(sent[0].groups[0],6);assert.equal(sent[0].state,'v1');assert.equal(a.form.value.password,undefined);h.stop()
});
test('clear membership on department transfer and require new acknowledgement',async()=>{
 const h=page(async(_,d)=>d?{scopes:[]}:state()),a=h.app;await a.load();a.open('edit',u);a.form.value.department_id='';a.changedOrg(false);
 assert.equal(a.form.value.groups.length,0);a.form.value.groups=[6];a.form.value.reason='调动';await h.preview();
 assert.equal(a.submitDisabled.value,true);a.form.value.confirm_reassignment=true;assert.equal(a.submitDisabled.value,false);h.stop()
});
test('late permission preview cannot replace current selection',async()=>{
 let resolve;const delay=new Promise(r=>{resolve=r});
 const h=page(async(_,d)=>!d?state():d.groups.length?delay:{scopes:[]}),a=h.app;
 await a.load();a.open('groups',u);const first=h.preview();await flush();a.form.value.groups=[];await h.preview();
 resolve({scopes:[{name:'expired'}]});await first;assert.equal(a.grantInfo.value.scopes.length,0);h.stop()
});
test('cannot delete self or submit when the account confirmation differs',async()=>{
 const h=page(async()=>state()),a=h.app;await a.load();a.open('delete',{...u,self:true});assert.equal(a.mode.value,'');
 a.open('delete',u);a.form.value.reason='误建';a.form.value.confirm='other';assert.equal(a.submitDisabled.value,true);
 a.form.value.confirm='temp';assert.equal(a.submitDisabled.value,false);h.stop()
});
test('filters by group and status, then clears stale records on access loss',async()=>{
 let revoked=false;const h=page(async()=>{if(revoked)throw Error('revoked');return state()}),a=h.app;
 await a.load();a.query.value='研发';assert.equal(a.filtered.value.length,1);a.state.value='disabled';assert.equal(a.filtered.value.length,0);
 a.state.value='pending';assert.equal(a.filtered.value.length,1);revoked=true;await a.load();assert.equal(a.records.value.length,0);h.stop()
});
test('renaming a company updates the active name search',async()=>{
 const org={id:4,name:'临时名称',state:'s1',counts:{}};
 const calls=[],h=page(async(_,d)=>{if(d){calls.push(d);return {id:4}}return {items:[org]}},true),a=h.app;
 await a.load();a.query.value=org.name;a.open('edit',org);a.form.value.name='新名称';a.form.value.reason='编辑';await a.save();
 assert.equal(calls[0].state,'s1');assert.equal(a.query.value,'新名称');h.stop()
})
