// Compiled Vue state/SSR only; no browser, DOM or PDF.js rendering.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import {randomUUID} from 'node:crypto';
import {parse,compileScript,compileTemplate} from '@vue/compiler-sfc';
import ts from 'typescript';
import {createSSRApp} from 'vue';
import {renderToString} from '@vue/server-renderer';
const require=createRequire(import.meta.url),vue=require('vue');
const transpile=source=>ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const later=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}};
function component(name,props,ssr=false){
 const descriptor=parse(readFileSync(new URL('../web/src/'+name+'.vue',import.meta.url),'utf8')).descriptor;
 const cleanup=[],events=[],script=compileScript(descriptor,{id:'discovery-state'}),mod={exports:{}};
 const context={module:mod,exports:mod.exports,URLSearchParams,crypto:{randomUUID},console,require:name=>name==='vue'?{...vue,onBeforeUnmount(fn){cleanup.push(fn)}}:name.endsWith('.vue')?{default:{template:'<div />'}}:require(name)};
 vm.runInNewContext(transpile(script.content),context);
 if(ssr){const template=compileTemplate({source:descriptor.template.content,filename:name+'.vue',id:'discovery-state',ssr:true,ssrCssVars:[],compilerOptions:{bindingMetadata:script.bindings}});assert.deepEqual(template.errors,[]);const rendered={exports:{}};vm.runInNewContext(transpile(template.code),{...context,module:rendered,exports:rendered.exports});mod.exports.default.ssrRender=rendered.exports.ssrRender;return mod.exports.default}
 const reactive=vue.reactive(props),state=mod.exports.default.setup(reactive,{expose(){},emit:(...args)=>events.push(args)});
 return {state,props:reactive,events,unmount:()=>cleanup.forEach(fn=>fn())};
}
const user=()=>({id:1,role:'engineer'}),boot={scopes:[{id:1,name:'共同库',create:true}]};
const empty=()=>({items:[],total:0,page:1,page_size:25,coverage:[],basis:'active',incomplete:false});
const search=api=>component('ContentSearchView',{api,user:user(),boot});
const copy=api=>component('DocumentCopyPanel',{api,user:user(),boot,document:{id:'doc-a'},iterationId:'iteration-a',enabled:true});
const review=()=>({token:'signed',source:{code:'OLD',revision:'A',iteration:1},target:{code:'NEW',scope_name:'共同库'},files:[]});

test('read-only Office viewer opens the page containing the matched position and discards a stale reply',async()=>{
 const first=later(),second=later(),seen=[];
 const instance=component('OfficeTextPreview',{id:'file-a',initialPosition:27,api:path=>{seen.push(path);return seen.length===1?first.promise:second.promise}});
 assert.match(seen[0],/file-a\/office-preview\?page=2/);
 instance.props.id='file-b';
 second.resolve({attachment_id:'file-b',page:2,items:[],status:'READY'});await new Promise(resolve=>setTimeout(resolve,0));
 first.resolve({attachment_id:'file-a',page:2,items:[{text:'old'}]});await new Promise(resolve=>setTimeout(resolve,0));
 assert.equal(instance.state.data.value.attachment_id,'file-b');instance.unmount();
});

test('content search sends explicit basis scope and current page',async()=>{
 const calls=[],{state}=search(async(...args)=>{calls.push(args);return empty()});state.term.value='安装孔';state.scope.value='1';await state.search();assert.match(calls[0][0],/basis=active/);assert.match(calls[0][0],/scope=1/);assert.equal(state.data.value.total,0);
});
test('editing content conditions immediately clears previous hits and PDF preview',async()=>{
 const {state}=search(async()=>empty());state.term.value='尺寸';await state.search();state.preview.value={attachment_id:'a'};state.term.value='孔距';assert.equal(state.data.value,null);assert.equal(state.preview.value,null);
});
test('late content response after role or account switch cannot revive results',async()=>{
 for(const mode of ['role','account']){const late=later(),{state,props}=search(()=>late.promise);state.term.value='尺寸';const pending=state.search();if(mode==='role')props.user.role='production';else props.user.id=2;late.resolve(empty());await pending;assert.equal(state.data.value,null);assert.equal(state.pending.value,false)}
});
test('unmount prevents content response and errors from restoring data',async()=>{
 const late=later(),{state,unmount}=search(()=>late.promise);state.term.value='尺寸';const pending=state.search();unmount();late.resolve(empty());await pending;assert.equal(state.data.value,null);
});
test('content error and malformed response clear hits',async()=>{
 for(const api of [async()=>{throw Error('失权')},async()=>({items:null})]){const {state}=search(api);state.term.value='尺寸';await state.search();assert.equal(state.data.value,null);assert.ok(state.error.value)}
});
test('copy preview is invalidated by any target input edit',async()=>{
 const {state}=copy(async()=>review());state.title.value='新图';state.code.value='N';state.scope.value='1';state.reason.value='复用';await state.preview();assert.ok(state.review.value);state.code.value='N2';assert.equal(state.review.value,null);
});
test('late copy preview is ignored after source iteration change',async()=>{
 const late=later(),{state,props}=copy(()=>late.promise);const pending=state.preview();props.iterationId='iteration-b';late.resolve(review());await pending;assert.equal(state.review.value,null);assert.equal(state.pending.value,false);
});
test('copy retry preserves the same receipt after a lost response',async()=>{
 const calls=[],{state,events}=copy(async(path,data)=>{calls.push({path,data});if(path.endsWith('preview'))return review();if(calls.filter(c=>c.path.endsWith('commit')).length===1)throw Error('响应中断');return {document_id:'new-id'}});
 await state.preview();await state.commit();assert.ok(state.review.value);await state.commit();const sent=calls.filter(c=>c.path.endsWith('commit'));assert.equal(sent[0].data.key,sent[1].data.key);assert.equal(sent[0].data.token,sent[1].data.token);assert.deepEqual(events,[['created','new-id']]);
});
test('account switch during commit suppresses navigation to previous account copy',async()=>{
 const late=later(),{state,props,events}=copy(path=>path.endsWith('preview')?Promise.resolve(review()):late.promise);await state.preview();const pending=state.commit();props.user.id=2;late.resolve({document_id:'new'});await pending;assert.equal(events.length,0);assert.equal(state.review.value,null);
});
test('copy origin is cleared on failed refresh and late origin cannot cross documents',async()=>{
 let fail=false;const {state}=copy(async()=>{if(fail)throw Error('失权');return {source:{code:'OLD'}}});await state.loadOrigin();assert.ok(state.origin.value.source);fail=true;await state.loadOrigin();assert.equal(state.origin.value,null);
 const late=later(),next=copy(()=>late.promise),pending=next.state.loadOrigin();next.props.document={id:'other'};late.resolve({source:{code:'OLD'}});await pending;assert.equal(next.state.origin.value,null);
});
test('SSR escapes query errors and shows explicit incomplete coverage',async()=>{
 const props={api:async()=>empty(),user:user(),boot};const cmp=component('ContentSearchView',props,true),original=cmp.setup;
 cmp.setup=(p,ctx)=>{const s=original(p,ctx);s.error.value='<script>private</script>';s.data.value={...empty(),incomplete:true,coverage:[{attachment_id:'a',code:'OLD',name:'scan.pdf',status:'NO_TEXT'}]};return s};const html=await renderToString(createSSRApp(cmp,props));assert.ok(html.includes('&lt;script&gt;'));assert.ok(html.includes('扫描图'));assert.ok(html.includes('部分文件尚未完成'));
});
test('copy SSR displays fixed source and explicit draft confirmation',async()=>{
 const props={api:async()=>review(),user:user(),boot,document:{id:'a'},iterationId:'it',enabled:true};const cmp=component('DocumentCopyPanel',props,true),original=cmp.setup;cmp.setup=(p,ctx)=>{const s=original(p,ctx);s.review.value=review();return s};const html=await renderToString(createSSRApp(cmp,props));assert.ok(html.includes('确认创建新文档草稿'));assert.ok(html.includes('新草稿 A.1'));assert.ok(html.includes('OLD'));
});

const hit=kind=>({attachment_id:'11111111-1111-1111-1111-111111111111',document_id:'22222222-2222-2222-2222-222222222222',iteration_id:'33333333-3333-3333-3333-333333333333',code:'SPEC-01',title:'合成规范',revision:'A',iteration:2,name:kind==='docx'?'规范.docx':kind==='xlsx'?'参数.xlsx':'图纸.pdf',file_type:kind,can_download:true,snippet:'合成安装尺寸',page:kind==='pdf'?2:null,location:kind==='docx'?{kind:'paragraph',paragraph:3}:kind==='xlsx'?{kind:'cell',sheet:'电机参数',cell:'B7'}:{kind:'page',page:2}});
test('Office format selection is sent and invalidates in-flight results',async()=>{
 const late=later(),calls=[],{state}=search((...args)=>{calls.push(args);return late.promise});state.term.value='安装';state.format.value='docx';const pending=state.search();assert.match(calls[0][0],/format=docx/);state.format.value='xlsx';late.resolve({...empty(),items:[hit('docx')],total:1});await pending;assert.equal(state.data.value,null);
});
test('Office locations survive response validation and match keys distinguish cells',async()=>{
 const {state}=search(async()=>({...empty(),items:[hit('docx'),hit('xlsx')],total:2}));state.term.value='安装';await state.search();assert.equal(state.data.value.items.length,2);assert.equal(state.location(state.data.value.items[0]),'正文第 3 段');assert.equal(state.location(state.data.value.items[1]),'电机参数 · B7');assert.notEqual(state.hitKey(hit('xlsx')),state.hitKey({...hit('xlsx'),location:{kind:'cell',sheet:'电机参数',cell:'B8'}}));
});
test('malformed Office locations and unsafe attachment identifiers clear old results',async()=>{
 for(const row of [{...hit('docx'),location:{kind:'page',page:2}},{...hit('xlsx'),attachment_id:'../../unsafe'},{...hit('xlsx'),location:null}]){const {state}=search(async()=>({...empty(),items:[row],total:1}));state.term.value='安装';await state.search();assert.equal(state.data.value,null);assert.ok(state.error.value)}
});
test('switching to production forces the displayed formal basis and clears Office hits',async()=>{
 const {state,props}=search(async()=>({...empty(),items:[hit('docx')],total:1}));state.term.value='安装';await state.search();props.user.role='production';assert.equal(state.basis.value,'released');assert.equal(state.data.value,null);
});
test('Office SSR exposes fixed paragraph and sheet cell with controlled original links',async()=>{
 const props={api:async()=>empty(),user:user(),boot};const cmp=component('ContentSearchView',props,true),original=cmp.setup;cmp.setup=(p,ctx)=>{const s=original(p,ctx);s.data.value={...empty(),items:[hit('docx'),hit('xlsx')],total:2};return s};const html=await renderToString(createSSRApp(cmp,props));assert.ok(html.includes('正文第 3 段'));assert.ok(html.includes('电机参数 · B7'));assert.ok(html.includes('/api/files/11111111-1111-1111-1111-111111111111/download'));assert.ok(!html.includes('查看匹配页'));assert.ok(html.includes('不计算公式'));
});
test('formula omissions and untrusted text are explicit and escaped in Office SSR',async()=>{
 const props={api:async()=>empty(),user:user(),boot};const cmp=component('ContentSearchView',props,true),original=cmp.setup;cmp.setup=(p,ctx)=>{const s=original(p,ctx);s.data.value={...empty(),items:[{...hit('xlsx'),can_download:false,snippet:'<script>private</script>'}],total:1,incomplete:true,coverage:[{attachment_id:'a',code:'SPEC',name:'参数.xlsx',status:'READY',omissions:{formula_cells_skipped:7}}]};return s};const html=await renderToString(createSSRApp(cmp,props));assert.ok(html.includes('7 个公式单元格未检索'));assert.ok(html.includes('&lt;script&gt;private&lt;/script&gt;'));assert.ok(!html.includes('/api/files/11111111'));assert.ok(html.includes('当前没有原件下载权限'));
});
test('PDF matches retain page preview action after mixed format extension',async()=>{
 const props={api:async()=>empty(),user:user(),boot};const cmp=component('ContentSearchView',props,true),original=cmp.setup;cmp.setup=(p,ctx)=>{const s=original(p,ctx);s.data.value={...empty(),items:[hit('pdf')],total:1};return s};const html=await renderToString(createSSRApp(cmp,props));assert.ok(html.includes('第 2 页'));assert.ok(html.includes('查看匹配页'));assert.ok(!html.includes('下载此版本原件'));
});
