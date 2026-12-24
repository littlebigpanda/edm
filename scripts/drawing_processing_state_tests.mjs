// Vue controller checks with fixed synthetic data. Browser evidence is recorded separately.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {createRequire} from 'node:module';
import test from 'node:test';
import ts from 'typescript';
import {parse,compileScript} from '@vue/compiler-sfc';
const require=createRequire(import.meta.url),vue=require('vue');
const sourceCache=new Map();
const flush=async()=>{await vue.nextTick();await new Promise(r=>setImmediate(r));await vue.nextTick()};
const hold=()=>{let resolve;const promise=new Promise(r=>{resolve=r});return {promise,resolve}};
function mount(name,props){
 if(!sourceCache.has(name)){
  const descriptor=parse(readFileSync(new URL('../web/src/'+name+'.vue',import.meta.url),'utf8')).descriptor;
  const code=ts.transpileModule(compileScript(descriptor,{id:'synthetic-'+name}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
  sourceCache.set(name,code);
 }
 const mounted=[],closing=[],events=[],module={exports:{}},document={hidden:false,addEventListener(){},removeEventListener(){}};
 const runtime={...vue,onMounted:f=>mounted.push(f),onBeforeUnmount:f=>closing.push(f)};
 const reactive=vue.reactive(props);
 vm.runInNewContext(sourceCache.get(name),{module,exports:module.exports,require:n=>n==='vue'?runtime:n.endsWith('.vue')?{}:require(n),
   URLSearchParams,console,document,setInterval(){return 1},setTimeout(){return 2},clearTimeout(){},clearInterval(){}});
 const app=module.exports.default.setup(reactive,{expose(){},emit:(name,...args)=>{
  events.push([name,...args]);if(name==='update:modelValue')reactive.modelValue=args[0];
 }});
 return {app,props:reactive,events,document,start:()=>mounted.forEach(f=>f()),stop:()=>closing.forEach(f=>f())};
}
const file=(id='aaa',more={})=>({id,iteration_id:'it-1',document_id:'doc-'+id,kind:'step',can_retry:true,state:'ATTENTION',...more});
const page=(items=[file()],more={})=>({items,basis:'active',page:1,page_size:25,total:items.length,counts:{ATTENTION:items.length},...more});
const board=(api,extra={})=>mount('DrawingProcessing',{api,user:{id:1,role:'engineer'},busy:false,...extra});
test('initial navigation still loads once when the parent releases its busy state',async()=>{
 const requests=[];const h=board(async path=>{requests.push(path);return page()},{busy:true});
 h.start();await flush();assert.equal(requests.length,0);
 h.props.busy=false;await flush();assert.equal(requests.length,1);assert.equal(h.app.report.value.total,1);
 h.props.busy=true;await flush();h.props.busy=false;await flush();assert.equal(requests.length,1);h.stop();
});
test('board repeats only a conflicting read during a live transition and caps conflicts',async()=>{
 let n=0;const h=board(async()=>{if(++n!==2)throw Object.assign(Error('changed'),{status:409});return page()});
 await h.app.load();assert.equal(n,2);assert.equal(h.app.report.value.total,1);
 await h.app.load();assert.equal(n,5);assert.equal(h.app.report.value,null);assert.equal(h.app.error.value,'changed');
});
test('an empty final page is refetched at the last valid page',async()=>{
 const calls=[];const h=board(async path=>{calls.push(path);return calls.length===1?page([],{page:2,total:1}):page()});
 await h.app.load(2);assert.equal(calls.length,2);assert.match(calls[1],/page=1/);assert.equal(h.app.request.value.page,1);
});
test('production requests current releases only and cannot start manual retries',async()=>{
 const calls=[];const h=board(async path=>{calls.push(path);return page([file()],{basis:'released'})},{user:{id:5,role:'production'},initial:{basis:'active'}});
 await h.app.load();assert.match(calls[0],/basis=released/);h.app.begin(file());assert.equal(h.app.selected.value.length,0);
 h.app.selectAll();h.app.reason.value='unexpected';await h.app.retry(false);assert.equal(calls.length,1);
});
test('opening a job pins both the document and its iteration, never an unrelated row',async()=>{
 const h=board(async()=>page());await h.app.load();h.app.open(file('missing'));h.app.open(file('aaa',{iteration_id:'stale'}));h.app.open(file());
 const opens=h.events.filter(e=>e[0]==='open');assert.equal(opens.length,1);assert.equal(opens[0][1].id,'doc-aaa');assert.equal(opens[0][1].selected_iteration_id,'it-1');assert.equal(opens[0][2],'aaa');
 h.app.query.value.q='changed';h.app.open(file());assert.equal(h.events.filter(e=>e[0]==='open').length,1);
});
test('losing visibility clears retry selections and ignores a pending read',async()=>{
 const later=hold(),h=board(()=>later.promise);
 const first=h.app.load();h.app.reason.value='only while visible';h.app.selected.value=['aaa'];
 h.document.hidden=true;h.app.focusUpdate();later.resolve(page());await first;
 assert.equal(h.app.report.value,null);assert.equal(h.app.selected.value.length,0);assert.equal(h.app.reason.value,'');
});
test('only eligible jobs are selected, preview is required and confirms once even during refresh conflicts',async()=>{
 const sent=[];let reads=0;
 const h=board(async(path,data)=>{
  if(!data){reads++;if(reads===2)throw Object.assign(Error('finished'),{status:409});return page([file(),file('no',{can_retry:false})])}
  sent.push(data);return data.operation==='preview'?{token:'signed-test',items:[file()]}:{queued:1};
 });
 await h.app.load();h.app.selectAll();h.app.begin();h.app.reason.value=' restored ';
 await h.app.retry(true);assert.equal(sent.length,0);
 await h.app.retry();assert.equal(h.app.plan.value.items.length,1);
 assert.equal(sent[0].ids.join(','),'aaa');assert.equal(sent[0].reason,'restored');
 await h.app.retry(true);assert.equal(sent[1].token,'signed-test');assert.equal(sent.length,2);assert.equal(reads,3);
 assert.equal(h.app.selected.value.length,0);assert.equal(h.app.plan.value,null);assert.equal(h.app.report.value.total,2);
});
test('a changed version, duplicate item, or missing entry cannot be confirmed',async()=>{
 for(const items of [[file(),file()],[file('aaa',{iteration_id:'v2'}),file('bbb')],[file()]]){
  let writes=0;const h=board(async(path,data)=>{if(!data)return page([file(),file('bbb')]);writes++;return {items,token:'wrong'}});
  await h.app.load();h.app.selectAll();h.app.reason.value='test';await h.app.retry();await h.app.retry(true);
  assert.equal(h.app.plan.value,null);assert.equal(writes,1);assert.match(h.app.retryError.value,/变化/);
 }
});
test('a conflicting write is never repeated or retained in the view',async()=>{
 let writes=0;const h=board(async(_,data)=>{if(!data)return page();writes++;throw Object.assign(Error('stale'),{status:409})});
 await h.app.load();h.app.begin(file());h.app.reason.value='synthetic';await h.app.retry();
 assert.equal(writes,1);assert.equal(h.app.report.value,null);assert.equal(h.app.plan.value,null);assert.equal(h.app.selected.value.length,0);
});
const stepJob={id:4,source_hash:'hash1',status:'PENDING',attachment_id:'file-A',iteration_id:'i1'};
const step=(api,extra={})=>mount('StepStatus',{id:'file-A',iterationId:'i1',job:{...stepJob},edit:true,busy:false,api,...extra});
test('the STEP status reads a newly ready conversion even if mounted during navigation',async()=>{
 let n=0;const h=step(async()=>{if(++n===1)throw Object.assign(Error('transition'),{status:409});return {...stepJob,status:'SUCCESS'}},{busy:true});
 h.start();h.props.busy=false;await flush();assert.equal(n,2);assert.equal(h.events[0][0],'ready');h.stop();
});
test('a late or misbound STEP result cannot open a different model',async()=>{
 const pending=hold();let n=0;const h=step(async()=>++n===1?pending.promise:{...stepJob,status:'SUCCESS'});
 h.start();h.props.id='file-B';await flush();pending.resolve({...stepJob,status:'SUCCESS'});await flush();
 assert.equal(h.events.length,0);assert.equal(h.app.current.value,null);assert.match(h.app.error.value,/变化/);h.stop();
});
test('authorisation failure removes stale model status and notifies the parent',async()=>{
 const h=step(async()=>{throw Object.assign(Error('expired'),{status:404})});h.start();await flush();
 assert.equal(h.events[0][0],'denied');assert.equal(h.app.current.value,null);h.stop();
});
const editor=(extra={})=>mount('LegacyManifest',{scopes:[{id:3,name:'demo',create:true}],categories:[],modelValue:'[]',busy:false,demo:true,result:null,...extra});
test('paste preserves literal identifiers, quoted cells and blank legacy codes',()=>{
 const h=editor();h.app.pasted.value='000007\t"test\tcase"\tA/001.dxf\t0007\t零件\r\n000008\t"line ""B"""\tA/002.dxf\r\n';
 h.app.appendCells();const rows=JSON.parse(h.props.modelValue);assert.equal(rows[0].title,'test\tcase');assert.equal(rows[0].legacy_code,'0007');assert.equal(rows[1].code,'000008');assert.equal(rows[1].title,'line "B"');assert.equal(rows[1].legacy_code,'');assert.equal(rows[1].scope_id,3);
 h.app.change(h.app.undo.value);assert.equal(h.props.modelValue,'[]');
});
test('malformed pasted data never overwrites the edited sheet',()=>{
 const h=editor();h.app.add(true);const initial=h.props.modelValue;
 for(const bad of ['图号\t名称\t来源','A\tB\tC\nbad','A\t"broken\tC','A\tB\tC\tD\tE\tF','A\tB\tC\n'.repeat(100)]){
  h.app.pasted.value=bad;h.app.appendCells();assert.ok(h.app.issue.value.length);assert.equal(h.props.modelValue,initial);
 }
});
test('invalid JSON remains editable; structured edits preserve fields and scope',()=>{
 const h=editor({modelValue:'[?]'});assert.equal(h.app.rows.value,null);h.app.add();assert.equal(h.props.modelValue,'[?]');
 h.app.change('[{"scope_id":3,"code":"0001","legacy_code":" old ","source_path":"file"}]');h.app.edit(0,'title',{target:{value:'new'}});
 assert.equal(h.app.rows.value[0].legacy_code,' old ');assert.equal(h.app.rows.value[0].title,'new');
});
