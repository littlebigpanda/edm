import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import {parse,compileScript} from '@vue/compiler-sfc';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
import ts from 'typescript';

const require=createRequire(import.meta.url),vue=require('vue');
const later=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {resolve,promise}};
const sources=new Map();
function source(name,ssr){
 const key=name+':'+ssr;
 if(!sources.has(key)){
  const desc=parse(readFileSync(new URL('../web/src/'+name+'.vue',import.meta.url),'utf8'),{filename:name+'.vue'}).descriptor;
  const code=compileScript(desc,{id:'library-62',inlineTemplate:ssr,templateOptions:{ssr}}).content;
  sources.set(key,ts.transpileModule(code,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.CommonJS}}).outputText);
 }
 return sources.get(key)
}
function setup(name,initial={},globals={},ssr=false){
 const module={exports:{}},hooks=[],events=[];
 const lifecycle={...vue,onBeforeUnmount:fn=>hooks.push(fn),onMounted(){}};
 const context={module,exports:module.exports,URLSearchParams,crypto,AbortController,FormData,Blob,File,console,
  require:key=>key==='vue'?lifecycle:key.endsWith('.vue')?{default:{render:()=>null}}:require(key),...globals};
 vm.runInNewContext(source(name,ssr),context);
 const c=module.exports.default;
 if(ssr)return renderToString(createSSRApp(c,initial));
 const props=vue.reactive(initial);
 const app=c.setup(props,{expose(){},emit:(...args)=>events.push(args)});
 return {app,props,events,unmount:()=>hooks.forEach(f=>f())}
}
const user=()=>({id:1,name:'合成设计员',role:'engineer',actions:['view','edit','download','preview']});
const draw=(id='1')=>({id,selected_iteration_id:id+'-a',code:'RT-'+id,title:'合成图纸',namespace:'RT',
 status:'DRAFT',revision:'A',iteration:1,query_basis:'active',file_count:1,formats:['PDF'],favorite:false});
const list=()=>({user:user(),items:[draw(),draw('2')],api:async()=>({}),queryKey:'q=test',states:{DRAFT:'草稿'},canBatch:true,
 basket:[],page:1,pages:1,total:2,sort:'newest',ready:true,busy:false,dirty:false});
const response=(data,status=200)=>({ok:status<400,status,json:async()=>data});
function detail(id='1'){
 const file={id:id+'-pdf',name:'a.pdf',path:'a.pdf',role:'pdf',sha256:'8'.repeat(64),size:123,pairing_note:'测试说明'};
 return {id,title:'工作名称',version:7,category:'通用',status:'DRAFT',actions:user().actions,lock:{mine:true,token:'token'},reviewers:[],approvers:[],
  revisions:[{label:'B',status:'DRAFT',iterations:[{id:id+'-b',is_work_head:true,is_revision_head:true,files:[file],metadata:{title:'工作名称'}}]},
   {label:'A',status:'RELEASED',iterations:[{id:id+'-a',is_work_head:false,is_revision_head:true,is_current_release:true,metadata:{title:'正式名称'},files:[{...file,id:id+'a-pdf'}]},
     {id:id+'-old',is_work_head:false,is_revision_head:false,metadata:{title:'历史名称'},files:[]}]}]}
}
test('layout is per account/role and stores only validated fields',()=>{
 const saved=new Map(),localStorage={getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)};
 const {app,props}=setup('LibraryResults',list(),{window:{localStorage}});
 app.save({mode:'cards',compact:true,fields:['author','private','author','created'],files:['secret']});
 assert.deepEqual(JSON.parse(saved.get('edm.library.v1.1.engineer')),{version:1,mode:'cards',compact:true,fields:['author','created']});
 app.move(0,1);
 assert.deepEqual([...app.layout.value.fields],['created','author']);
 props.user.id=2;app.read();assert.equal(app.layout.value.mode,'auto');
 props.user.role='production';app.save({fields:['author','checkout']});assert.deepEqual([...app.layout.value.fields],['author'])
});
test('auto mode follows available width, manual table keeps horizontal scrolling',()=>{
 const {app}=setup('LibraryResults',list());
 app.available.value=340;assert.equal(app.cards.value,true);
 app.available.value=1320;assert.equal(app.cards.value,false);
 app.save({mode:'table'});app.available.value=320;assert.equal(app.cards.value,false)
});
test('select page considers only checked-in iterations and ignores older selected revisions',()=>{
 const props=list();props.basket=[{iteration_id:'1-old'},{iteration_id:'1-a'}];props.items.push({...draw('3'),selected_iteration_id:null});
 const {app}=setup('LibraryResults',props);
 assert.equal(app.selectedCount.value,1);assert.equal(app.all.value,false);
 app.go(4);assert.equal(app.jump.value,1)
});
test('results render accessible file actions even with long registered identifiers',async()=>{
 const props=list();props.items[0].code='QA-'.repeat(33);
 const html=await setup('LibraryResults',props,{},true);
 assert.ok(html.includes('速览 '+props.items[0].code));assert.ok(html.includes('合成图纸'));assert.ok(html.includes('显示设置'))
});
test('a late preview cannot replace an adjacent file',async()=>{
 const first=later(),second=later();
 const {app,props}=setup('LibraryPreview',{user:user(),initial:'1',items:[draw(),draw('2')],api:p=>p.startsWith('documents/1')?first.promise:second.promise});
 props.items.forEach(row=>row.query_basis='released');
 const pending=app.load();app.move(1);second.resolve(detail('2'));await vue.nextTick();await vue.nextTick();
 first.resolve(detail());await pending;
 assert.equal(app.data.value.id,'2-a');assert.equal(app.selected.value,'2a-pdf');
});
test('preview does not silently substitute a newer head or show stale history',async()=>{
 const {app}=setup('LibraryPreview',{user:user(),initial:'1',items:[draw()],api:async()=>detail()});
 await app.load();assert.equal(app.data.value,null);assert.match(app.error.value,/变化/)
});
test('detail title and actions follow the selected immutable iteration',()=>{
 const {app}=setup('App');app.user.value=user();app.doc.value=detail();
 app.chooseIteration('1-a');assert.equal(app.viewingTitle.value,'正式名称');assert.equal(app.onWorkHead.value,false);
 app.openUpload();assert.equal(app.modal.value,'');
 app.chooseIteration('1-old');assert.equal(app.iteration.value.status,'HISTORICAL');
 app.chooseIteration('1-b');assert.equal(app.onWorkHead.value,true);assert.equal(app.viewingTitle.value,'工作名称');
 app.compareOpen.value=true;app.selectedFile.value='new';assert.equal(app.compareOpen.value,false)
});
test('new selections append, invalidate prior confirmations and preserve previous entries on invalid file',()=>{
 const {app}=setup('App');app.user.value=user();app.doc.value=detail();app.chooseIteration('1-b');app.openUpload();
 app.kept.value=['1-pdf'];
 app.appendUploads([new File(['one'],'x.txt')]);app.pairConfirmed.value=true;
 app.appendUploads([new File(['two'],'y.csv')]);assert.equal(app.packet.value.length,2);assert.equal(app.pairConfirmed.value,false);
 app.appendUploads([new File([],'empty.txt')]);assert.equal(app.packet.value.length,2);assert.match(app.error.value,/已保留/);
 assert.equal(app.retentionPlan().keep[0].id,'1-pdf');
 app.closeModal();assert.equal(app.discardPending.value,true);app.cancelDialog();assert.equal(app.packet.value.length,0)
});
test('snapshot links refuse mismatched hashes, IDs and paths and select the pinned file',()=>{
 for(const variant of ['same','id','hash','path','converted']){
  const {app}=setup('App');app.user.value=user();app.doc.value=detail();app.chooseIteration('1-a');app.modal.value='snapshot';
  const file=app.doc.value.revisions[0].iterations[0].files[0];
  app.snapshot.value={id:'s',manifest:{document:{id:variant==='id'?'2':'1'},items:[{id:'1-b',files:[{...file,sha256:variant==='hash'?'different':file.sha256,path:variant==='path'?'wrong':file.path,preview:variant==='converted'?{job_id:34,source_hash:file.sha256}:undefined}]}]}};
  app.inspectSnapshotFile('1-b',file.id);
  assert.equal(app.modal.value,'');
  if(variant==='same'){assert.equal(app.selectedIteration.value,'1-b');assert.equal(app.selectedFile.value,file.id)}
  else{assert.equal(app.selectedIteration.value,'1-a');assert.match(app.error.value,/版本不一致/)}
 }
});
test('retain all skips conflicting replacements and incomplete pairings',()=>{
 const source={files:[{id:'a',path:'CAD/A.step',role:'step',pairing_note:'approved'},{id:'b',path:'B.pdf',role:'pdf',pairing_note:' '},{id:'c',path:'C.dxf',role:'native'}]};
 const {app,props,events}=setup('CheckinFiles',{busy:false,packet:[{path:'cad/a.STEP'}],kept:[],source,canRetain:true});
 app.chooseAll();assert.equal(events[0][0],'retain');assert.equal(events[0][1].join(','),'c');
 props.canRetain=false;app.chooseAll();assert.equal(events.length,1);
});
test('checkin of technical attributes only reuses the active work packet and metadata endpoint',async()=>{
 let posts=[];const {app}=setup('App',{}, {fetch:async(url,opts)=>{
  if(opts.method==='POST'){posts.push({url,data:JSON.parse(opts.body)});return response({})}
  if(url.includes('documents/1'))return response(detail());
  return response({items:[],total:0})
 }});
 app.user.value=user();app.doc.value=detail();app.chooseIteration('1-b');app.openUpload();
 app.kept.value=['1-pdf'];assert.equal(app.attributesOnly.value,true);assert.match(app.packetIssue.value,/修改技术属性/);
 app.attributeDraft.value={material:'iron'};assert.equal(app.packetIssue.value,'');
 app.pairConfirmed.value=true;app.reason.value='metadata only';await app.upload();
 assert.equal(posts.length,1);assert.equal(posts[0].url,'/api/documents/1/metadata');assert.equal(posts[0].data.token,'token');
 assert.equal(posts[0].data.title,'工作名称');assert.equal(posts[0].data.version,7);assert.equal(posts[0].data.attributes.material,'iron');
 assert.equal(Object.hasOwn(posts[0].data,'files'),false)
});
test('a partial packet or historical iteration never switches to attributes-only mode',()=>{
 const {app}=setup('App');app.user.value=user();app.doc.value=detail();app.chooseIteration('1-b');app.openUpload();
 app.attributeDraft.value={material:'new'};assert.equal(app.attributesOnly.value,false);assert.ok(app.packetIssue.value);
 app.kept.value=['1-pdf'];assert.equal(app.attributesOnly.value,true);
 app.chooseIteration('1-a');assert.equal(app.attributesOnly.value,false);
});
test('case-insensitive path collisions require an explicit correction',()=>{
 const {app}=setup('App');app.user.value=user();app.doc.value=detail();app.chooseIteration('1-b');app.openUpload();
 app.appendUploads([new File(['one'],'x.txt'),new File(['two'],'X.txt')]);assert.match(app.packetIssue.value,/冲突/);
 app.packet.value[1].path='B/X.txt';assert.equal(app.packetIssue.value,'')
});
test('failed workbench refresh clears stale names and cannot reopen a prior rejected step',async()=>{
 const {app}=setup('App',{}, {fetch:async()=>response({error:'拒绝'},404)});
 app.workbenchData.value={items:[{title:'old'}]};await app.changeWorkbench('returned');
 assert.equal(app.workbenchData.value.items.length,0);assert.match(app.error.value,/拒绝/)
});
test('a failed return from detail never shows the cached library table',async()=>{
 const {app}=setup('App',{}, {fetch:async()=>response({error:'授权变更'},404)});
 app.user.value=user();app.doc.value=detail();app.items.value=[draw()];app.total.value=1;
 await app.backToList();
 assert.equal(app.doc.value,null);assert.equal(app.items.value.length,0);
 assert.equal(app.total.value,0);assert.equal(app.appliedSearch.value,'');assert.match(app.error.value,/授权/)
});
test('search within library preserves checked filter data and separates terms and formats',async()=>{
 let url;
 const {app}=setup('ContentSearchView',{api:async path=>{url=path;return {items:[],total:0,page:1,coverage:[],basis:'released'}},user:user(),boot:{scopes:[]},
 libraryQuery:'q=RT&format=pdf&basis=released&scope=1&sort=code&personal=favorites'});
 app.term.value='检验项目';app.format.value='pptx';await app.search();
 const params=new URLSearchParams(url.split('?')[1]);
 assert.equal(params.get('document_q'),'RT');assert.equal(params.get('document_format'),'pdf');assert.equal(params.get('q'),'检验项目');
 assert.equal(params.get('format'),'pptx');assert.equal(params.get('personal'),'favorites');assert.equal(params.has('sort'),false);
});
test('text preview rejects a regenerated index with the same attachment id',async()=>{
 const {app,events}=setup('OfficeTextPreview',{api:async()=>({attachment_id:'x',iteration_id:'A',indexed_at:'new',page:1,items:[{text:'different'}]}),id:'x',iterationId:'A',indexedAt:'prior'});
 await app.load(1);
 assert.equal(app.data.value,null);assert.equal(events[0][0],'invalid')
});
test('cross-document matches cannot reappear after identity change',async()=>{
 const late=later(),{app,props}=setup('FileMatches',{user:user(),docId:'d',file:{id:'f'},iterationId:'i',api:()=>late.promise});
 const loading=app.load();props.user.role='reviewer';
 late.resolve({source:'f',document_id:'d',iteration_id:'i',page:1,kind:'content',basis:'active',counts:{content:1,name:0},items:[{path:'old'}]});
 await loading;assert.equal(app.data.value,null)
});
test('index retry requires a fresh reviewed count, reason, and single in-flight operation',async()=>{
 const calls=[],late=later();
 const {app}=setup('TextIndexHealth',{api:(path,payload)=>{calls.push(payload);return payload.operation==='preview'?{count:2,token:'checked'}:late.promise},data:{stopped:2,retry_limit:50}});
 await app.retry();await app.retry(true);assert.equal(calls.length,1);app.reason.value='本地已复核';
 const pending=app.retry(true);await app.retry(true);assert.equal(calls.length,2);late.resolve({queued:2});await pending;
 assert.equal(app.queued.value,2);assert.equal(app.plan.value,null)
});
test('changing a comparison pair immediately invalidates the old report',async()=>{
 const late=later(),{app}=setup('VersionComparison',{user:user(),documentId:'d',api:()=>late.promise});
 app.before.value='a';app.after.value='b';const promise=app.compare();app.after.value='c';
 late.resolve({before:{id:'a'},after:{id:'b'},files:[{path:'old'}]});await promise;
 assert.equal(app.comparison.value,null)
});
