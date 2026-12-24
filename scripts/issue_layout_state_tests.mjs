// Vue state and server-rendered synthetic markup only. No browser or application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import {renderToString} from '@vue/server-renderer';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
const descriptor=parse(readFileSync(new URL('../web/src/IssueListView.vue',import.meta.url),'utf8')).descriptor;
const plain=value=>JSON.parse(JSON.stringify(value));
const key=id=>'edm.issue-list.v1.user.'+id;
function storage(){const values=new Map();return {values,getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v)}}
function component(store,inlineTemplate=false,hooks={}){
 const compiled=compileScript(descriptor,{id:'issue-layout',inlineTemplate});
 const code=ts.transpileModule(compiled.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,...hooks}:require(name),window:{localStorage:store}});
 return module.exports.default;
}
const row=(id='issue-1')=>({id,title:'装配尺寸请核对',document_code:'DWG-合成',revision:'A',priority:'HIGH',state:'OPEN',assignee_eligible:false,assignee:{name:'合成负责人'},creator:{name:'合成反馈人'},due_date:'2026-10-20',overdue:true,created_at:'2026-10-19T00:00:00Z',updated_at:'2026-10-21T01:00:00Z',actions:{assign:true}});
function setup(store=storage(),extra={}){
 const props=vue.reactive({userId:1,rows:[row()],selectedIds:[],...extra}),events=[],cleanup=[],scope=vue.effectScope();
 const app=scope.run(()=>component(store,false,{onBeforeUnmount:fn=>cleanup.push(fn)}).setup(props,{expose(){},emit(...args){events.push(args)}}));
 return {app,props,events,store,unmount(){cleanup.forEach(fn=>fn());scope.stop()}};
}
async function markup(store=storage(),extra={}){return renderToString(vue.createSSRApp(component(store,true),{userId:1,rows:[row()],selectedIds:[],...extra}))}

test('display preferences survive remount and contain only whitelisted layout metadata',()=>{
 const store=storage(),view=setup(store);view.app.toggleColumn('creator');view.app.setDensity('compact');view.app.setMode('cards');
 const data=JSON.parse(store.getItem(key(1)));
 assert.deepEqual(Object.keys(data).sort(),['columns','density','mode','version']);assert.ok(!JSON.stringify(data).includes('合成'));
 view.unmount();const next=setup(store);assert.deepEqual(plain(next.app.layout.value),data);next.unmount();
});
test('account changes immediately load separate settings without copying the previous account',()=>{
 const view=setup();view.app.setMode('cards');const first=view.store.getItem(key(1));view.props.userId=2;
 assert.equal(view.app.layout.value.mode,'auto');assert.equal(view.store.getItem(key(2)),null);
 view.app.setDensity('compact');view.props.userId=1;assert.equal(view.app.layout.value.mode,'cards');assert.equal(view.app.layout.value.density,'comfortable');assert.equal(view.store.getItem(key(1)),first);view.unmount();
});
test('missing or invalid account identity does not use a shared storage entry',()=>{
 for(const id of ['',null,'../2',0,-1]){const view=setup(storage(),{userId:id});view.app.setMode('cards');assert.equal(view.store.values.size,0);assert.match(view.app.storageNotice.value,/当前页面/);view.unmount()}
});
test('unknown and duplicate saved columns are discarded while deliberately empty columns remain empty',()=>{
 for(const [values,expected] of [[['due','title','due','creator',{},'__proto__'],['due','creator']],[[],[]]]){
  const store=storage();store.setItem(key(1),JSON.stringify({version:1,columns:values,mode:'unknown',density:'unknown',title:'sensitive'}));const view=setup(store);
  assert.deepEqual(plain(view.app.layout.value.columns),expected);assert.equal(view.app.layout.value.mode,'auto');assert.equal(view.app.layout.value.density,'comfortable');assert.ok(!('title' in view.app.layout.value));view.unmount();
 }
});
test('corrupt or incompatible saved formats fall back without preventing issue access',()=>{
 for(const value of ['{','null','[]',JSON.stringify({version:2,columns:['creator']}),JSON.stringify({version:1,columns:'creator'})]){
  const store=storage();store.setItem(key(1),value);const view=setup(store);assert.deepEqual(plain(view.app.layout.value.columns),['assignee','due','updated']);view.app.openRow('issue-1');assert.equal(view.events[0][0],'open');view.unmount();
 }
});
test('unavailable browser storage leaves controls usable and explains that persistence failed',()=>{
 const view=setup({getItem(){throw Error('denied')},setItem(){throw Error('quota')}});assert.match(view.app.storageNotice.value,/无法读取/);
 view.app.setDensity('compact');assert.equal(view.app.layout.value.density,'compact');assert.match(view.app.storageNotice.value,/未能保存/);view.app.openRow('issue-1');assert.equal(view.events.length,1);view.unmount();
});
test('column reorder obeys boundaries and hiding then adding a column keeps unique ordering',()=>{
 const view=setup();view.app.moveColumn('due',-1);assert.deepEqual(plain(view.app.layout.value.columns),['due','assignee','updated']);
 view.app.moveColumn('due',-1);view.app.moveColumn('creator',1);view.app.moveColumn('due',2);view.app.toggleColumn('title');
 assert.deepEqual(plain(view.app.layout.value.columns),['due','assignee','updated']);view.app.toggleColumn('due');view.app.toggleColumn('due');assert.deepEqual(plain(view.app.layout.value.columns),['assignee','updated','due']);view.unmount();
});
test('display changes and resetting defaults preserve selected rows and never emit business actions',()=>{
 const view=setup(storage(),{selectedIds:['issue-1']});view.app.toggleColumn('assignee');view.app.setMode('table');view.app.setDensity('compact');view.app.resetLayout();
 assert.deepEqual(plain(view.app.layout.value),{version:1,columns:['assignee','due','updated'],density:'comfortable',mode:'auto'});
 assert.deepEqual(plain(view.props.selectedIds),['issue-1']);assert.equal(view.events.length,0);assert.ok(view.app.chosen.value.has('issue-1'));view.unmount();
});
test('both presentations dispatch only current allowed rows and honor busy and dirty-selection guards',()=>{
 for(const mode of ['cards','table','auto']){
  const view=setup();view.app.setMode(mode);view.app.selectRow('issue-1');view.app.openRow('issue-1');assert.deepEqual(view.events.map(x=>x[0]),['select','open']);view.events.length=0;
  view.props.selectionDisabled=true;view.app.selectRow('issue-1');assert.equal(view.events.length,0);view.props.selectionDisabled=false;
  for(const flag of ['disabled','loading']){view.props[flag]=true;view.app.selectRow('issue-1');view.app.openRow('issue-1');assert.equal(view.events.length,0);view.props[flag]=false}
  view.props.rows[0].actions.assign=false;view.app.selectRow('issue-1');assert.equal(view.events.length,0);view.props.rows=[];view.app.openRow('issue-1');assert.equal(view.events.length,0);view.unmount();view.app.resetLayout();view.app.openRow('issue-1');assert.equal(view.events.length,0);
 }
});
test('dates use Shanghai time and missing optional values degrade safely',()=>{
 const view=setup();assert.match(view.app.cell(row(),'created'),/08:00:00/);assert.match(view.app.cell(row(),'updated'),/09:00:00/);assert.equal(view.app.cell({},'assignee'),'未指定');assert.equal(view.app.cell({},'creator'),'—');assert.equal(view.app.date('invalid'),'—');assert.equal(view.app.cell(row(),'due'),'2026-10-20 · 已逾期');view.unmount();
});
test('rendered table and cards retain title status permission warning and actions when all optional fields are hidden',async()=>{
 const store=storage();store.setItem(key(1),JSON.stringify({version:1,columns:[],density:'compact',mode:'auto'}));const html=await markup(store);
 assert.equal((html.match(/装配尺寸请核对/g)||[]).length,4);assert.equal((html.match(/负责人权限已变化，需重新指派/g)||[]).length,2);assert.equal((html.match(/查看 \/ 处理/g)||[]).length,2);
 assert.ok(!html.includes('合成负责人'));assert.ok(!html.includes('合成反馈人'));assert.ok(html.includes('tabindex="0"'));assert.ok(html.includes('<th scope="col">状态</th>'));assert.ok(html.includes('issue-density-compact'));
});
test('rendered optional fields follow saved order and untrusted text stays escaped in both views',async()=>{
 const store=storage();store.setItem(key(1),JSON.stringify({version:1,columns:['creator','due','created'],density:'comfortable',mode:'cards'}));
 const item=row();item.title='<script>alert(1)</script>'+'长图纸标题'.repeat(80);const html=await markup(store,{rows:[item],selectedIds:[item.id]});
 assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));assert.ok(html.includes('长图纸标题'.repeat(80)));
 const heads=html.slice(html.indexOf('<thead>'),html.indexOf('</thead>'));assert.ok(heads.indexOf('反馈人')<heads.indexOf('期限'));assert.ok(heads.indexOf('期限')<heads.indexOf('反馈时间'));assert.ok(html.includes('合成反馈人'));assert.ok(html.includes('checked'));assert.ok(html.includes('issue-mode-cards'));
});
test('loading and withdrawn results render neither table nor cards with obsolete business text',async()=>{
 for(const extra of [{loading:true},{rows:[]}]){const html=await markup(storage(),extra);assert.ok(!html.includes('装配尺寸请核对'));assert.ok(!html.includes('<table'));assert.ok(!html.includes('<article'))}
});
