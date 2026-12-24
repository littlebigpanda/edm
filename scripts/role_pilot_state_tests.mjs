import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
import vm from 'node:vm';
import {parse,compileScript,compileTemplate} from '@vue/compiler-sfc';
import ts from 'typescript';
import * as vue from 'vue';
const descriptor=parse(readFileSync(new URL('../web/src/RolePilotPanel.vue',import.meta.url),'utf8')).descriptor;
const script=compileScript(descriptor,{id:'pilot'});
assert.deepEqual(compileTemplate({source:descriptor.template.content,filename:'RolePilotPanel.vue',id:'pilot',compilerOptions:{bindingMetadata:script.bindings}}).errors,[]);
const js=ts.transpileModule(script.content,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const labels={engineer:'研发',reviewer:'审核',approver:'批准',controller:'文控'};
function harness(role,api){
 const mod={exports:{}},events=[],messages=[];
 vm.runInNewContext(js,{module:mod,exports:mod.exports,console,require:()=>({...vue,onMounted(){},onBeforeUnmount(){}}),
     localStorage:{setItem:(key,v)=>messages.push(JSON.parse(v))}});
 const props=vue.reactive({api,user:{id:10,role,actions:role==='admin'?['manage']:[],role_generation:2}});
 return {props,events,messages,state:mod.exports.default.setup(props,{expose(){},emit:name=>events.push(name)})}
}
test('post activation submits a reviewed version, then clears sessions across tabs',async()=>{
 const calls=[],h=harness('engineer',async(path,body)=>{
    calls.push({path,body});return path.endsWith('/mine')?{options:['engineer','reviewer'],active:'engineer',version:2,labels}:{login_required:true}
 });
 await h.state.current();h.state.next.value='reviewer';h.state.reason.value='交接';await h.state.switchPost();
 assert.equal(calls.at(-1).body.version,2);assert.equal(calls.at(-1).body.post,'reviewer');
 assert.deepEqual(h.events,['switched']);assert.equal(h.messages[0].id,'10');
});
test('stale administrator lookup cannot repopulate the next account',async()=>{
 let done;const wait=new Promise(resolve=>{done=resolve});const h=harness('admin',()=>wait);
 h.state.target.value='11';h.props.user={id:19,role:'production',actions:[],role_generation:0};
 done({primary:'engineer',options:['engineer','reviewer']});await vue.nextTick();await Promise.resolve();
 assert.equal(h.state.assignment.value,null);assert.equal(h.state.target.value,'');
});
test('conflicting admin save clears previous grants and requires a fresh inspection',async()=>{
 const h=harness('admin',async(path,body)=>{if(body)throw Error('岗位已变化');return {primary:'engineer',options:['engineer'],active:'engineer',expected_state:'a',version:1}});
 h.state.target.value='11';await h.state.inspect();assert.equal(h.state.assignment.value.version,1);
 h.state.extra.value=['reviewer'];h.state.basis.value='依据';await h.state.save();
 assert.equal(h.state.assignment.value,null);assert.match(h.state.error.value,/变化/);assert.deepEqual(h.messages,[]);
});
