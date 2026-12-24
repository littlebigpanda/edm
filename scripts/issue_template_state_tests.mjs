// Component state only; no browser or application network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {parse,compileScript} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url),vue=require('vue');
function deferred(){let resolve;const promise=new Promise(r=>{resolve=r});return {promise,resolve}}
function setup(file,api,extra={}){
 const descriptor=parse(readFileSync(new URL('../web/src/'+file,import.meta.url),'utf8')).descriptor;
 const code=ts.transpileModule(compileScript(descriptor,{id:'issue-template-state'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}},cleanup=[],events=[];
 vm.runInNewContext(code,{module,exports:module.exports,require:name=>name==='vue'?{...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)},watch(){}}:name.endsWith('.vue')?{}:require(name),crypto,console});
 const props={api,id:'doc',iterationId:'formal',user:{id:1},...extra};
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,props,events,unmount(){cleanup.forEach(fn=>fn())}};
}
const context=()=>({document_id:'doc',iteration_id:'formal',release_id:'release',default_assignee_id:2,assignees:[{id:2,name:'研发'}],templates:[{id:3,name:'尺寸模板',version:2}],pdf_files:[]});
const preview=()=>({document_id:'doc',iteration_id:'formal',release_id:'release',template:{id:3,name:'尺寸模板',version:2},fields:{title:'模板标题',description:'模板提示',priority:'HIGH',assignee_id:2,due_date:'2026-10-24'},assignee_unavailable:false});
async function form(api){const result=setup('DrawingIssueReport.vue',api||(async path=>path.endsWith('issue-options')?context():preview()));await result.app.load();result.app.templateId.value='3';return result}

test('preview does not replace existing text until explicit apply',async()=>{
 const {app}=await form();app.title.value='已写标题';app.description.value='现场描述';await app.previewTemplate();
 assert.equal(app.title.value,'已写标题');assert.equal(app.description.value,'现场描述');assert.equal(app.templatePreview.value.template.version,2);
 app.applyTemplate();assert.equal(app.title.value,'模板标题');assert.equal(app.description.value,'模板提示');assert.equal(app.due.value,'2026-10-24');assert.equal(app.assignee.value,'2');
});
test('applying defaults preserves the selected PDF placement and changes the submission identity',async()=>{
 const {app}=await form();const oldKey=app.key.value;app.locating.value=true;app.pdfId.value='pdf';app.point.value={page:2,x:.2,y:.4};
 await app.previewTemplate();app.applyTemplate();assert.equal(app.locating.value,true);assert.equal(app.pdfId.value,'pdf');assert.equal(app.point.value.page,2);assert.notEqual(app.key.value,oldKey);
});
test('ineligible default handler is cleared and requires explicit reselection',async()=>{
 const {app}=await form(async path=>path.endsWith('issue-options')?context():{...preview(),fields:{...preview().fields,assignee_id:null},assignee_unavailable:true});
 await app.previewTemplate();app.applyTemplate();assert.equal(app.assignee.value,'');assert.match(app.templateNotice.value,/重新选择/);
});
test('a denied or stale template does not overwrite the user form',async()=>{
 for(const result of [async()=>{throw Error('停用')},async()=>({...preview(),iteration_id:'new'}),async()=>({...preview(),template:{...preview().template,version:3}})]){
  const {app}=await form(async path=>path.endsWith('issue-options')?context():result());app.title.value='保留输入';await app.previewTemplate();
  assert.equal(app.templatePreview.value,null);assert.equal(app.title.value,'保留输入');assert.ok(app.error.value);
 }
});
test('late template responses cannot restore content after close or target reload',async()=>{
 for(const close of [true,false]){const late=deferred();const view=await form(async path=>path.endsWith('issue-options')?context():late.promise);const pending=view.app.previewTemplate();
  if(close)view.unmount();else await view.app.load();late.resolve(preview());await pending;assert.equal(view.app.templatePreview.value,null);assert.equal(view.app.appliedTemplate.value,null);
 }
});
test('changing selection prevents applying the previously previewed template',async()=>{
 const {app}=await form();app.title.value='原输入';await app.previewTemplate();app.templateId.value='other';app.applyTemplate();assert.equal(app.title.value,'原输入');assert.equal(app.templatePreview.value,null);
});
test('template use still creates only the confirmed ordinary issue payload',async()=>{
 let sent;const {app,events}=await form(async(path,data)=>{if(data){sent=data;return {id:'issue'}}return path.endsWith('issue-options')?context():preview()});
 await app.previewTemplate();app.applyTemplate();app.description.value='现场核对后补充';await app.submit();
 assert.equal(sent.description,'现场核对后补充');assert.equal(sent.release_id,'release');assert.equal(sent.template,undefined);assert.ok(events.some(event=>event[0]==='created'));
});
test('admin template serialization distinguishes blank and zero days and keeps expected version',async()=>{
 for(const [days,expected] of [['',null],['0',0],['3',3]]){let sent;const {app}=setup('AdministrationView.vue',async(path,data)=>{if(data){sent=data;return {version:3}}return path.endsWith('configurations')?{items:[]}:{}});
  app.configKind.value='issue_template';app.newPolicy();app.selectedConfig.value={version:2};app.policyKey.value='dimension';app.policy.value={name:'尺寸',scope_id:'1',title:'',description:'',priority:'NORMAL',assignee_id:'',due_days:days};
  await app.savePolicy();assert.equal(sent.version,2);assert.equal(sent.content.scope_id,1);assert.equal(sent.content.due_days,expected);assert.equal(sent.content.assignee_id,null);
 }
});
test('editing an existing template keeps old configuration content unchanged',()=>{
 const {app}=setup('AdministrationView.vue',async()=>({}));app.configKind.value='issue_template';const row={key:'dimension',version:2,active:true,content:{name:'旧名',scope_id:1,title:'旧标题',due_days:0}};
 app.editPolicy(row);app.policy.value.title='新标题';assert.equal(row.content.title,'旧标题');assert.equal(app.policyKey.value,'dimension');
});
