// Exercise the real component setup logic with deterministic request and file lifetimes.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import test from 'node:test';
import vm from 'node:vm';
import {compileScript,parse} from '@vue/compiler-sfc';
import ts from 'typescript';
const require=createRequire(import.meta.url), vue=require('vue');
const sources=new Map();
function setup(name,props,globals={}){
 if(!sources.has(name)){
  const filename=name+'.vue', file=new URL('../web/src/'+filename,import.meta.url);
  const {descriptor}=parse(readFileSync(file,'utf8'),{filename});
  const {content}=compileScript(descriptor,{id:'exchange-test'});
  sources.set(name,ts.transpileModule(content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText);
 }
 const module={exports:{}}, cleanup=[], events=[], timers=new Map(), handlers=new Map();
 let next=0;
 const surface={addEventListener(k,fn){handlers.set(k,fn)},removeEventListener(k){handlers.delete(k)},visibilityState:'visible',scrollTo(){}};
 const schedule=(fn,ms)=>{timers.set(++next,{fn,ms});return next};
 vm.runInNewContext(sources.get(name),{module,exports:module.exports,require:key=>key==='vue'?{
  ...vue,onMounted(){},onBeforeUnmount(fn){cleanup.push(fn)}}:key.endsWith('.vue')?{}:require(key),
  setTimeout:schedule,clearTimeout:id=>timers.delete(id),setInterval:schedule,clearInterval:id=>timers.delete(id),
  AbortController,crypto,FormData,Blob,URL,URLSearchParams,Uint8Array,console,window:surface,document:surface,...globals});
 const app=module.exports.default.setup(props,{expose(){},emit(...args){events.push(args)}});
 return {app,events,timers,unmount(){cleanup.forEach(fn=>fn())}}
}
function deferred(){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return {promise,resolve,reject}}
const plain=value=>JSON.parse(JSON.stringify(value));
const id='11111111-2222-3333-4444-555555555555';
const current={id,verdict:'CURRENT',state:'ACTIVE',fingerprint:'mark',pdf_sha256:createHash('sha256').update('test PDF').digest('hex')};
const makeFile=text=>new File([text],'example.pdf');

test('verification handles the exact printed ID and local match, never uploads the file',async()=>{
 const calls=[];
 const {app,unmount,timers}=setup('CopyVerification',{initialId:id,api:async(path,data)=>{calls.push({path,data});return current}});
 await app.lookup();
 await app.compareFile(makeFile('test PDF'));
 assert.equal(app.match.value,'same');assert.equal(calls.length,1);
 assert.deepEqual(plain(calls[0]),{path:'engineering/distributions/verify',data:{id}});
 assert.equal([...timers.values()][0].ms,15000);
 unmount();assert.equal(app.result.value,null);assert.equal(timers.size,0);
});
test('a mislabeled PDF overrides a valid registry result even after rechecking the same ID',async()=>{
 const {app}=setup('CopyVerification',{initialId:id,api:async()=>current});
 await app.lookup();await app.compareFile(makeFile('unrelated PDF'));
 assert.equal(app.tone.value,'stop');assert.equal(app.match.value,'different');
 await app.lookup();assert.equal(app.tone.value,'stop');
 await app.compareFile(makeFile('test PDF'));assert.equal(app.tone.value,'ok');
});
test('late local digest cannot repopulate a revoked or newly entered copy',async()=>{
 const pending=deferred();
 const {app}=setup('CopyVerification',{initialId:id,api:async()=>current});
 await app.lookup();
 const started=app.compareFile({size:4,name:'old.pdf',slice(){return {arrayBuffer:()=>pending.promise}}});
 app.edited();pending.resolve(new ArrayBuffer(4));await started;
 assert.equal(app.result.value,null);assert.equal(app.match.value,'');assert.equal(app.local.value,'');
});
test('a passive status refresh removes matching files and current status after recall',async()=>{
 const responses=[current,{...current,verdict:'RECALLED',state:'RECALLED',pdf_sha256:null}];
 const calls=[];const {app}=setup('CopyVerification',{initialId:id,api:async(_,data)=>{calls.push(data);return responses.shift()}});
 await app.lookup();await app.compareFile(makeFile('test PDF'));await app.lookup(true);
 assert.equal(calls[1].previous,'mark');assert.equal(app.tone.value,'stop');assert.equal(app.match.value,'');
});
test('offline, failed refresh, timeout and switched search clear sensitive verification results',async()=>{
 const pending=deferred(),responses=[current,Promise.resolve('deny'),current,pending.promise];
 const {app,timers}=setup('CopyVerification',{initialId:id,api:async()=>{const res=await responses.shift();if(res==='deny')throw Error('权限已变');return res}});
 await app.lookup();await app.lookup(true);assert.equal(app.result.value,null);
 await app.lookup();app.offline();assert.equal(app.result.value,null);
 const late=app.lookup();[...timers.values()].find(row=>row.ms===10000).fn();
 pending.resolve(current);await late;assert.equal(app.result.value,null);assert.match(app.error.value,/超时/);
});
test('serial lookups reject a different returned serial and cannot fall back to another copy',async()=>{
 const {app}=setup('CopyVerification',{api:async()=>({...current,serial:'P-2'})});
 app.mode.value='serial';app.value.value='p-1';await app.lookup();
 assert.equal(app.result.value,null);assert.match(app.error.value,/不一致/);
});
test('QR deep link and mixed or repeated identifiers are distinct',()=>{
 const window={location:{search:'?verify='+id}};
 const {app}=setup('App',{}, {window});
 app.applyDrawingEntry();assert.equal(app.nav.value,'verify');assert.equal(app.verificationTarget.value,id);
 for(const search of ['?verify='+id+'&drawing='+id,'?verify='+id+'&verify='+id,'?verify=../../file']){
  window.location.search=search;assert.throws(()=>app.applyDrawingEntry(),/核验链接无效/);
 }
 app.resetWorkspace();assert.equal(app.verificationTarget.value,'');
});
const row=()=>({source_id:'source',title:'合成车间换图',target:{version:'B.1'},recipients:[
 {id:1,username:'production',blocked:''},{id:2,username:'inactive',blocked:'停用'}]});
const select={items:[row()],state_sha256:'stamp'};
const preview={items:[{...row(),recipient_ids:[1]}],token:'token',reason:'办理依据'};
const receipt={items:[{source_id:'source',replacement_id:'new'}],recalled:1,issued:1,deliveries:1};
const wizard=api=>setup('DistributionExchange',{ids:['source'],api});
async function ready(app){
 await app.start();app.reason.value='办理依据';app.selectAll(app.rows.value[0]);await app.preview()
}
test('default is recall only and select-all never includes disabled or previously served recipients',async()=>{
 const calls=[];const {app}=wizard(async(path,data)=>{calls.push({path,data});return select});
 await app.start();app.receiveDue.value='2026-12-30';
 assert.equal(app.inputs().items[0].recipient_ids.length,0);assert.equal(app.inputs().receive_due_on,null);
 app.selectAll(app.rows.value[0]);assert.deepEqual(plain(app.inputs().items[0].recipient_ids),[1]);
 assert.equal(app.inputs().receive_due_on,'2026-12-30');
 app.selectAll(app.rows.value[0]);assert.equal(app.amount.value,0);
 assert.equal(calls.length,1);assert.equal(calls[0].path,'engineering/distributions/exchange/assess');
});
test('only the preview token is committed and duplicate clicks cannot create a second issue',async()=>{
 const pending=deferred(),calls=[];
 const {app}=wizard(async(path,data)=>{calls.push({path,data});return [select,preview,pending.promise][calls.length-1]});
 await ready(app);assert.equal(app.stage.value,'check');
 const saving=app.confirm();await app.confirm();
 assert.equal(calls.length,3);assert.deepEqual(plain(calls[2].data),{token:'token'});
 pending.resolve(receipt);await saving;
 assert.equal(app.stage.value,'done');assert.equal(app.saved.value.items[0].target,'B.1');
 assert.deepEqual(plain(app.saved.value.items[0].people),['production']);
});
test('a network failure retains exactly the reviewed request, but a stale confirmation purges the old names',async()=>{
 const calls=[];const {app}=wizard(async(path,data)=>{
  calls.push(data);if(calls.length<=2)return [select,preview][calls.length-1];
  if(calls.length===3)throw Error('network');
  throw Object.assign(Error('版次已变'),{status:409});
 });
 await ready(app);await app.confirm();assert.equal(app.stage.value,'check');
 await app.confirm();assert.deepEqual(plain(calls[2]),plain(calls[3]));
 assert.equal(app.plan.value,null);assert.equal(app.rows.value.length,0);assert.equal(app.stage.value,'error')
});
test('leaving preview, editing inputs or receiving another document cannot confirm a stale plan',async()=>{
 const pending=deferred();let calls=0;
 const {app}=wizard(async()=>++calls===1?select:pending.promise);
 const work=ready(app);await new Promise(setImmediate);app.reason.value='新原因';pending.resolve(preview);await work;
 assert.equal(app.plan.value,null);assert.equal(app.stage.value,'error');
 await app.confirm();assert.equal(calls,2);
 const other=wizard(async()=>({items:[{...row(),source_id:'another'}]}));await other.app.start();
 assert.equal(other.app.stage.value,'error');
});
test('a closed batch ignores delayed assessment responses',async()=>{
 const pending=deferred();const {app,unmount}=wizard(()=>pending.promise);
 const load=app.start();unmount();pending.resolve(select);await load;
 assert.equal(app.rows.value.length,0);assert.equal(app.plan.value,null);
});
test('the distribution alert uses the newest authorized counts and clears on failure',async()=>{
 const pending=deferred();let n=0;const {app}=setup('DistributionAttention',{api:async()=>{
  n++;if(n===1)return pending.promise;if(n===2)return {counts:{receive:2}};throw Error('失权')
 }});
 const first=app.update();await app.update();pending.resolve({counts:{stop:1}});await first;
 assert.equal(app.counts.value.receive,2);assert.equal(app.counts.value.stop,undefined);
 await app.update();assert.equal(app.active.value.length,0);
});
test('revoked copy history and other distributions do not retain download rows',async()=>{
 const responses=[{distribution_id:'one',items:[{id:'mine'}]},{distribution_id:'two',items:[{id:'other'}]}];
 const {app}=setup('ControlledCopies',{api:async()=>responses.shift(),row:{id:'one'}});
 app.expanded.value=true;await app.read();assert.equal(app.result.value.items[0].id,'mine');
 await app.read();assert.equal(app.result.value,null);assert.match(app.error.value,/当前分发单/);
});
test('copy ledger cannot reopen an earlier page after it is closed',async()=>{
 const pending=deferred();const {app}=setup('ControlledCopies',{api:()=>pending.promise,row:{id:'one'}});
 app.expanded.value=true;const first=app.read();app.toggle();pending.resolve({distribution_id:'one',items:[1]});await first;
 assert.equal(app.result.value,null);assert.equal(app.expanded.value,false);
});
test('impact and current-issue shortcuts pin the approved record, never the draft',async()=>{
 const data={document_id:'one',release_id:'A',current:{code:'D-1',version:'A.1',current:true}};
 const {app,events}=setup('DistributionImpact',{api:async()=>data,documentId:'one',releaseId:'A'});
 await app.read();app.go('',true);
 const target=events[0][1];assert.equal(target.release_id,'A');
 const requests=[];const editor=setup('CollaborationView',{user:{id:4,role:'controller'},initialDrawing:target,api:async path=>{
  requests.push(path);return path==='engineering/options'?{users:[]}:path.includes('impact/')?data:{items:[],counts:{},total:0,page:1,pages:1};
 }});
 await editor.app.initialLoad();
 assert.ok(requests[0].includes('document_id=one'));
 assert.equal(editor.app.form.value.release_id,'A');assert.equal(editor.app.form.value.title,'D-1 · A.1 正式分发');
 assert.deepEqual([...editor.app.form.value.recipient_ids],[]);
});
test('a changed release never prefills the replacement or any recipients',async()=>{
 const target={document_id:'one',release_id:'A',create:true};
 const {app}=setup('CollaborationView',{user:{id:4,role:'controller'},initialDrawing:target,api:async path=>
  path.includes('impact/')?{...target,release_id:'B',current:{current:true}}:{users:[],items:[],counts:{},total:0,page:1,pages:1}});
 await app.run(app.initialLoad);assert.equal(app.editor.value,false);assert.match(app.error.value,/已变化/);
});
test('selected rows and prepared links are discarded on page change and treatment cannot include a live issue',async()=>{
 const {app}=setup('CollaborationView',{user:{id:4,role:'controller'},api:async()=>({items:[{id:'one',can_exchange:true},{id:'two',can_exchange:false}],page:1,pages:1,total:2,counts:{}})});
 await app.load();app.togglePage();assert.deepEqual([...app.exchangeSelection.value],['one']);
 app.beginExchange(['two']);assert.equal(app.exchangeSources.value.length,0);
 await app.load();assert.equal(app.exchangeSelection.value.length,0);
 app.beginExchange(['one']);assert.equal(app.exchangeSources.value[0],'one');assert.equal(app.items.value.length,0)
});

test('a replaced drawing clears the live prepared link and selections without overwriting a new page',async()=>{
 const initial={items:[{id:'one',recipient:true,available:true,effective_status:'ACTIVE'}],page:1,pages:1,total:1,counts:{ACTIVE:1}};
 const replies=[initial,{...initial,items:[{id:'one',recipient:true,available:false,effective_status:'STOPPED'}]}];
 const {app}=setup('CollaborationView',{user:{id:1,role:'production'},api:async()=>replies.shift()});
 await app.load();app.copyFor.value=app.commentKey(initial.items[0]);app.copyLink.value='/download';
 app.comments.value[app.commentKey(initial.items[0])]='old note';app.exchangeSelection.value=['one'];
 await app.checkVisible();
 assert.equal(app.copyLink.value,'');assert.equal(app.items.value[0].effective_status,'STOPPED');
 assert.equal(app.exchangeSelection.value.length,0);assert.equal(Object.keys(app.comments.value).length,0)
});
test('a background failure removes names and private totals and never indicates success',async()=>{
 let n=0;const {app}=setup('CollaborationView',{user:{id:1,role:'controller'},api:async()=>{
  if(n++)throw Error('permission');return {items:[{id:'one',title:'restricted'}],total:1,page:1,pages:1,counts:{total:1}}
 }});
 await app.load();await app.checkVisible();
 assert.equal(app.items.value.length,0);assert.equal(app.distributionCounts.value.total,0);assert.match(app.error.value,/当前权限/)
});
test('wrong assessment or revoked permission clears a displayed approval plan',async()=>{
 const queue=[select,preview,{...select,state_sha256:'new stamp'}];
 const {app}=wizard(async()=>queue.shift());await ready(app);
 assert.equal(app.stage.value,'check');await app.refresh();assert.equal(app.stage.value,'error');
 assert.equal(app.plan.value,null);assert.equal(app.rows.value.length,0)
});
test('distribution impact cannot display a previous release after denial',async()=>{
 let n=0;const {app,events}=setup('DistributionImpact',{documentId:'one',releaseId:'B',api:async()=>{
  if(n++)throw Error('无权查阅');return {document_id:'one',release_id:'B',active:5}
 }});
 await app.read();assert.equal(app.data.value.active,5);
 await app.read(true);app.go();assert.equal(app.data.value,null);assert.equal(events.length,0)
});
