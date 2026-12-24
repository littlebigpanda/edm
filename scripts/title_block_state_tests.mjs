// Unit checks for intranet compatibility, review state, geometry and transitions.
// Browser interaction and rendered screenshot evidence are kept separately.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash,randomFillSync} from 'node:crypto';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import ts from 'typescript';
import {parse,compileScript} from '@vue/compiler-sfc';
const require=createRequire(import.meta.url),vue=require('vue');
const file=n=>readFileSync(new URL('../web/src/'+n,import.meta.url),'utf8');
const compile=source=>ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const next=async()=>{await vue.nextTick();await new Promise(r=>setImmediate(r));await vue.nextTick()};
const hold=()=>{let resolve;const promise=new Promise(r=>{resolve=r});return {resolve,promise}};
const plain=value=>JSON.parse(JSON.stringify(value));
function lib(n,api=crypto){
 const module={exports:{}};
 vm.runInNewContext(compile(file(n+'.ts')),{module,exports:module.exports,require,crypto:api,Uint8Array});
 return module.exports
}
const fields=lib('title_fields');
const baseJob=()=>({id:'r1',generation:'first',filename:'test.pdf',status:'READY',sha256:'hash',page:1,values:{code:'TX-09',title:'读图样例',material:'AL6061'},
 fields:Object.entries(fields.labels).map(([key,label])=>({key,label,limit:100})),attributes:[{category:'机械零件',fields:[{key:'material',type:'text'}]}],
 result:{page:1,pages:2,rotation:0,aspect:1.5,block:[6100,8100,9400,9800],fields:{title:{value:'读图样例',cell:[7350,9150,8120,9400]}}},
 config:{rotation:0,method:'auto'},history:[],notes:[],missing:['revision']});
const list=()=>({page:1,items:[baseJob()],intake_scopes:[{id:1,name:'合成样例'}],total:1,counts:{all:1},page_size:20});
const cache=new Map();
function setup(name,api,extra={}){
 if(!cache.has(name)){
  const descriptor=parse(file(name+'.vue')).descriptor;
  cache.set(name,compile(compileScript(descriptor,{id:'component-'+name}).content))
 }
 const mounted=[],close=[],events=[],module={exports:{}},document={hidden:false,addEventListener(){},removeEventListener(){}};
 const runtime={...vue,onMounted:f=>mounted.push(f),onBeforeUnmount:f=>close.push(f)};
 const props=vue.reactive({user:{role:'engineer',id:2},api,busy:false,id:'r1',...extra});
 vm.runInNewContext(cache.get(name),{module,exports:module.exports,document,window:document,crypto,console,URLSearchParams,FormData,File,
  require:n=>n==='vue'?runtime:n==='./title_fields'?fields:n.endsWith('.vue')?{}:require(n),
  setTimeout(){return 1},clearTimeout(){},setInterval(){return 2},clearInterval(){}});
 const app=module.exports.default.setup(props,{expose(){},emit:(name,...args)=>events.push([name,...args])});
 return {app,props,document,events,begin:()=>mounted.forEach(fn=>fn()),end:()=>close.forEach(fn=>fn())}
}
test('nonsecure LAN uses UUIDv4 from getRandomValues without replacing native IDs',()=>{
 const {installRequestIds}=lib('request_id');
 const source={getRandomValues:a=>randomFillSync(a)};
 installRequestIds(source);
 const results=new Set(Array.from({length:128},()=>source.randomUUID()));
 assert.equal(results.size,128);
 for(const id of results)assert.match(id,/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
 const original=crypto.randomUUID;installRequestIds(crypto);assert.equal(original,crypto.randomUUID)
});
test('nonsecure LAN fallback agrees with native hashes on empty, Unicode and multi-block streams',async()=>{
 const {fileFingerprint,sha256Bytes}=lib('file_fingerprint',{getRandomValues:a=>randomFillSync(a)});
 for(const part of [new Uint8Array(0),new TextEncoder().encode('图纸与标题栏'),new Uint8Array(8*1024**2+2).fill(221)]){
  const digest=await sha256Bytes(part.buffer);
  assert.equal(Buffer.from(digest).toString('hex'),createHash('sha256').update(part).digest('hex'))
 }
 const stream=new File([new Uint8Array(8*1024**2+24).fill(26)],'test.pdf'),progress=[];
 const result=await fileFingerprint(stream,n=>progress.push(n),()=>true);
 assert.equal(result.length,2);assert.deepEqual(progress,[8*1024**2,24])
});
test('box coordinates clamp and remain valid when dragged from any corner',()=>{
 assert.deepEqual(plain(fields.asBox([11970,9010],[42,8749.8])),[42,8750,10000,9010]);
 assert.deepEqual(plain(fields.asBox([5862,-5],[6874,1990])),[5862,0,6874,1990]);
 assert.equal(fields.asBox([6,7],[6,8]),null);
 const zoom=fields.centered([0,0,10000,10000],2);
 assert.deepEqual(plain(zoom),[2500,2500,7500,7500])
});
test('layout stores geometry alone, preserving the chart and original source positions',()=>{
 const j=baseJob(),fresh=fields.relayout(j.config,'title',j.result.fields.title.cell);
 assert.equal(j.config.zones,undefined);
 assert.equal(fields.relayout(fresh,'title').zones,undefined);
 const t=fields.layoutPreset(fresh,j.result);
 assert.deepEqual(t.area,j.result.block);assert.equal(t.aspect,1.5);
 assert.doesNotMatch(JSON.stringify(t),/TX-09|读图样例|AL6061|test.pdf/)
});
test('unselected values and template-only fields never become writable attributes',()=>{
 const allowed=fields.templateFields([{category:'机械零件',fields:[{key:'material',type:'text'},{key:'surface_finish',type:'choice'}]}],'机械零件');
 assert.deepEqual(plain(allowed),['title','material']);
 const d=fields.submittedValues({title:'标题',revision:'B',material:'  ',legacy_code:'V1',private:'x'},['title','material','revision'],allowed);
 assert.deepEqual(plain(d),{values:{title:'标题',revision:'B'},apply:['title']})
});
test('desk waits for parent navigation and restores only an available intake scope',async()=>{
 const requests=[];const h=setup('TitleBlocks',async key=>{requests.push(key);return list()},{busy:true});
 h.begin();await next();assert.equal(requests.length,0);
 h.props.busy=false;await next();assert.equal(requests.length,1);
 assert.equal(h.app.scope.value,'1');assert.equal(h.app.list.value.items[0].id,'r1');h.end()
});
test('stale tasks cannot reappear after the tab loses visibility',async()=>{
 const deferred=hold(),h=setup('TitleBlocks',()=>deferred.promise);
 h.begin();h.document.hidden=true;h.app.viewChanged();deferred.resolve(list());await next();
 assert.equal(h.app.list.value,null);h.end()
});
test('open attachment entry queues the one fixed page on first render and does not duplicate it',async()=>{
 const requests=[];
 const h=setup('TitleBlocks',async (url,body)=>{requests.push([url,body]);return {id:'r2'}},{initial:{attachment:'file2'}});
 h.begin();await next();assert.deepEqual(plain(requests),[['title-blocks/queue',{attachment:'file2',page:1}]]);
 assert.equal(h.app.selected.value,'r2');h.props.busy=true;await next();h.props.busy=false;await next();
 assert.equal(requests.length,1);h.end()
});
test('new intake requires original review image, explanation and unmodified location settings',async()=>{
 const h=setup('TitleReviewPanel',async()=>baseJob());h.begin();await next();
 assert.match(h.app.msg.value,/图面/);h.app.ready.value=true;assert.match(h.app.msg.value,/说明/);
 h.app.reason.value='日常核对';assert.equal(h.app.msg.value,'');
 h.app.different.value=true;assert.match(h.app.msg.value,/设置/);
 h.app.different.value=false;h.app.values.value.code='';assert.match(h.app.msg.value,/图号/);
 assert.deepEqual(plain(h.app.apply.value),['material']);h.end()
});
test('existing draft starts with no mapped fields and no namespace or category override',async()=>{
 const h=setup('TitleReviewPanel',async()=>({...baseJob(),document:{category:'机械零件',code:'RT-001',attributes:{material:'钢'}}}));
 h.begin();await next();assert.deepEqual(plain(h.app.body.value.apply),[]);
 assert.equal(h.app.body.value.namespace,undefined);assert.equal(h.app.body.value.category,undefined);
 assert.equal(h.app.old('code'),'RT-001');h.app.toggle('material');assert.deepEqual(plain(h.app.body.value.apply),['material']);
 h.app.toggle('material');assert.deepEqual(plain(h.app.body.value.apply),[]);h.end()
});
test('an exact preview retry preserves the key, warnings require acknowledgement and edits rotate request identity',async()=>{
 const calls=[];const h=setup('TitleReviewPanel',async (path,data)=>{
  if(!data)return baseJob();
  calls.push({path,data});
  if(path.endsWith('/preview'))return {plan:{warnings:['差异']},token:'signed'};
  return {document:'d1',review:{id:'review'}}
 });
 h.begin();await next();h.app.ready.value=true;h.app.reason.value='对照原件';
 h.app.prepare();await next();h.app.commit();await next();assert.equal(calls.length,1);
 h.app.closePreview();h.app.prepare();await next();assert.equal(calls[1].data.key,calls[0].data.key);
 h.app.closePreview();h.app.values.value.title='人工补正';h.app.prepare();await next();
 assert.notEqual(calls[1].data.key,calls[2].data.key);
 h.app.ack.value=true;h.app.commit();await next();assert.equal(calls[3].data.token,'signed');
 assert.equal(h.app.job.value,null);assert.equal(h.app.receipt.value.document,'d1');h.end()
});
test('refresh preserves edits to a stable generation and clears them on access loss',async()=>{
 let fail=false;const h=setup('TitleReviewPanel',async()=>{if(fail)throw Object.assign(Error('revoked'),{status:404});return baseJob()});
 h.begin();await next();h.app.values.value.title='手工核对';await h.app.load(true);
 assert.equal(h.app.values.value.title,'手工核对');fail=true;await h.app.load(true);
 assert.equal(h.app.job.value,null);assert.equal(h.app.values.value.title,undefined);h.end()
});
test('late read after leaving the desk never opens an old drawing',async()=>{
 const deferred=hold();const h=setup('TitleReviewPanel',()=>deferred.promise);
 h.begin();h.end();deferred.resolve(baseJob());await next();assert.equal(h.app.job.value,null);assert.equal(h.events.length,0)
});
