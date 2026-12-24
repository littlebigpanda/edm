// Local component logic and template expressions, with an in-memory API.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import ts from 'typescript';
import { compileScript, parse } from '@vue/compiler-sfc';
const require = createRequire(import.meta.url), vue = require('vue');
const descriptor = parse(readFileSync(new URL('../web/src/App.vue', import.meta.url), 'utf8')).descriptor;
const compiled = ts.transpileModule(compileScript(descriptor, {id:'inspection'}).content,
  {compilerOptions:{module:ts.ModuleKind.CommonJS, target:ts.ScriptTarget.ES2022}}).outputText;
function setup(fetch) {
  const module = {exports:{}};
  vm.runInNewContext(compiled, {module, exports:module.exports, fetch, FormData, Blob, URLSearchParams, crypto, console,
    require: name => name === 'vue' ? {...vue, onMounted(){}, onBeforeUnmount(){}} : name.endsWith('.vue') ? {} : require(name)});
  return vue.proxyRefs(module.exports.default.setup({}, {expose(){}}));
}
const elements = [];
function visit(node) { if (node.tag) elements.push(node); for (const child of node.children || []) visit(child) }
visit(descriptor.template.ast);
function button(label) {
  const node = elements.find(n => n.tag === 'button' && n.children.some(c => c.content === label));
  assert.ok(node, label); return node;
}
function expression(node, directive, name) {
  const prop = node.props.find(p => p.name === directive && p.arg?.content === name);
  assert.ok(prop, name); return prop.exp.content;
}
function evalExpr(app, src) {return Function('app', 'with(app){return ('+src+')}')(app)}
const response = value => ({ok:true, status:200, json:async()=>value});
const calls = [];
const app = setup(async (path, options) => {
  calls.push({path, body:options.body && JSON.parse(options.body)});
  if (path.startsWith('/api/documents?')) {
    const page = Number(new URLSearchParams(path.split('?')[1]).get('page'));
    return response({total:1, items:page === 1 ? [{code:'ONLY'}] : []});
  }
  return response({errors:[], items:[], receipt:'preview-receipt'});
});
app.page = 2; app.q = 'ONLY';
await evalExpr(app, expression(button('查询'), 'on', 'click'));
assert.equal(app.total, 1); assert.equal(app.items.length, 1); assert.equal(app.page, 1);
console.log('LIBRARY_SEARCH', JSON.stringify({page:app.page,total:app.total,rows:app.items.length}));
const btn = button('按此批次建档（待核验）');
app.importText = JSON.stringify([{code:'ROW-A'}]); await app.importRows(false);
app.importText = JSON.stringify([{code:'ROW-B'}]); await vue.nextTick();
assert.equal(evalExpr(app, expression(btn, 'bind', 'disabled')), true);
await app.importRows(true);
assert.equal(calls.at(-1).body.operation,'preview');
await app.importRows(false);
assert.equal(evalExpr(app, expression(btn, 'bind', 'disabled')), false);
await evalExpr(app, expression(btn,'on','click'));
assert.equal(calls.at(-1).body.receipt,'preview-receipt');
assert.equal(calls.at(-1).body.rows[0].code,'ROW-B');
console.log('A changed manifest requires a fresh preview and a matching receipt.');
const reads=[];
const prod=setup(async path=>{
  reads.push(path);
  if(path.startsWith('/api/documents?'))return response({items:[],total:0});
  return response({id:'drawing',history_window:{mode:'focus',page:1},reviewers:[],approvers:[],
    revisions:[{label:'C',status:'RELEASED',iterations:[{id:'current-C',files:[]}]}]});
});
prod.user={id:8,role:'production'};
prod.doc={id:'drawing',history_window:{mode:'focus',page:1},revisions:[]};
prod.selectedIteration='obsolete-B';
await prod.refreshDoc();
assert.ok(reads[0].includes('window=focus'));
assert.ok(!reads[0].includes('obsolete-B'));
assert.equal(prod.selectedIteration,'current-C');
console.log('Production refresh selected current C and did not request obsolete B.');
