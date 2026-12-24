// Pure JS build also works on restricted Windows hosts that deny esbuild child processes.
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import path from 'node:path';
import {rollup} from 'rollup';
import {nodeResolve} from '@rollup/plugin-node-resolve';
import {compileVueComponent} from './vue_component_build.mjs';
import ts from 'typescript';
const out=process.argv[2]||'web/dist';fs.mkdirSync(out,{recursive:true});
const globalStyles=new Map(),componentStyles=new Map();
const version=JSON.parse(fs.readFileSync('package.json','utf8')).version;
if(!/^\d+\.\d+\.\d+$/.test(version))throw Error('Expected a numeric EDM release version');
const fingerprint=name=>createHash('sha256').update(fs.readFileSync(path.join(out,name))).digest('hex').slice(0,16);
const bundle=await rollup({input:'web/src/main.ts',onwarn(warn){if(warn.code!=='CIRCULAR_DEPENDENCY')console.warn(warn.message)},plugins:[
 {name:'vue-and-typescript',resolveId(source,importer){if(source.endsWith('?url'))return path.resolve(path.dirname(importer),source)},
  load(id){if(id.endsWith('?url')){const name='pdf.worker.min.mjs';fs.copyFileSync('node_modules/pdfjs-dist/build/pdf.worker.min.mjs',`${out}/${name}`);return `export default '/assets/${name}';`}
    if(id.endsWith('.css')){globalStyles.set(id,fs.readFileSync(id,'utf8'));return ''}
    if(id.endsWith('.vue')){const compiled=compileVueComponent(fs.readFileSync(id,'utf8'),id);if(compiled.css)componentStyles.set(id,compiled.css);return compiled.code}},
  transform(code,id){let value=code.replaceAll('__EDM_BUILD_VERSION__',version).replaceAll('process.env.NODE_ENV','"production"').replaceAll('__VUE_OPTIONS_API__','false').replaceAll('__VUE_PROD_DEVTOOLS__','false').replaceAll('__VUE_PROD_HYDRATION_MISMATCH_DETAILS__','false');
    if(id.endsWith('.ts')||id.endsWith('.vue'))value=ts.transpileModule(value,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
    return {code:value,map:null}}
 },nodeResolve({browser:true,extensions:['.mjs','.js','.json','.ts','.vue'],exportConditions:['browser','import','module','default']})
]});
await bundle.write({dir:out,format:'esm',entryFileNames:'app.js',chunkFileNames:'chunks/[name]-[hash].js'});await bundle.close();
// Rollup loads CSS modules concurrently. Completion order must never determine the cascade.
const ordered=styles=>[...styles].sort(([a],[b])=>a<b?-1:a>b?1:0).map(([,css])=>css);
const foundation=path.resolve('web/src/style.css');
if(!globalStyles.has(foundation))throw Error('Missing global stylesheet');
const base=globalStyles.get(foundation);globalStyles.delete(foundation);
fs.writeFileSync(`${out}/app.css`,[base,...ordered(globalStyles),...ordered(componentStyles)].join('\n'));
fs.copyFileSync("web/src/edm.svg",`${out}/edm.svg`);
fs.writeFileSync(`${out}/index.html`,`<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="/assets/edm.svg" type="image/svg+xml"><title>EDM · 共同研发资料库</title><link rel="stylesheet" href="/assets/app.css?v=${fingerprint('app.css')}"></head><body><div id="app"></div><script type="module" src="/assets/app.js?v=${fingerprint('app.js')}"></script></body></html>`);
for(const name of ['cmaps','standard_fonts','wasm'])fs.cpSync(`node_modules/pdfjs-dist/${name}`,`${out}/${name}`,{recursive:true});
fs.writeFileSync(`${out}/THIRD_PARTY_NOTICES.txt`,['vue','three','pdfjs-dist','@noble/hashes'].map(name=>`${name}\n${fs.readFileSync(`node_modules/${name}/LICENSE`,'utf8')}\n`).join('\n'));
console.log(`Built local Vue / PDF.js / Three.js assets, including ${componentStyles.size} component stylesheets. No CDN dependencies.`);
