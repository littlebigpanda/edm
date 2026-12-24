import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import test from 'node:test';
import ts from 'typescript';
import {compileScript,parse} from '@vue/compiler-sfc';
const require=createRequire(import.meta.url),vue=require('vue');
const d=parse(readFileSync(new URL('../web/src/EnterpriseApprovalPolicy.vue',import.meta.url),'utf8'),{filename:'policy.vue'}).descriptor;
const compiled=ts.transpileModule(compileScript(d,{id:'enterprise'}).content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
function setup(api){
 const module={exports:{}};const props=vue.reactive({api,user:{id:1,role:'reviewer'},approvalId:7});
 vm.runInNewContext(compiled,{module,exports:module.exports,require:n=>n==='vue'?{...vue,onBeforeUnmount(){}}:require(n),console,Date});
 const events=[];return {props,app:vue.proxyRefs(module.exports.default.setup(props,{expose(){},emit:(...args)=>events.push(args)})),events}
}
const detail={stage:'REVIEW',version:5,snapshot_hash:'fixed-A',mandate_id:17};
test('use the reviewed snapshot and fixed mandate; refresh after success',async()=>{
 const seen=[];const {app,events}=setup(async(path,data)=>{seen.push({path,data});return {...detail}});
 app.opened=true;await app.load();app.comment='  checked  ';await app.send('decide','APPROVE');
 assert.equal(seen[1].path,'enterprise-approvals/7');assert.equal(seen[1].data.mandate_id,17);
 assert.equal(seen[1].data.comment,'checked');assert.equal(seen[1].data.snapshot_hash,'fixed-A');assert.equal(seen[1].data.version,5);
 assert.equal(seen.length,3);assert.equal(events[0][0],'changed');assert.equal(app.comment,'')
});
test('after a conflict the stale assignment form cannot submit again',async()=>{
 let posts=0;const {app}=setup(async(path,data)=>{if(data){posts++;throw Object.assign(Error('stale'),{status:409})}return {...detail}});
 await app.load();app.comment='x';app.signers=[5,6];await app.send('assign');assert.equal(app.data,null);
 await app.send('assign');assert.equal(posts,1);assert.equal(app.error,'stale')
});
test('late policy response cannot populate another account or snapshot',async()=>{
 let resolve;const {app,props}=setup(()=>new Promise(r=>resolve=r));
 const pending=app.load();props.user={id:2,role:'engineer'};props.approvalId=8;resolve({...detail});await pending;
 assert.equal(app.data,null);assert.equal(app.opened,false);assert.equal(app.busy,false)
});
