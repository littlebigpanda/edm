import path from 'node:path';
import {createHash} from 'node:crypto';
import {parse,compileScript,compileStyle} from '@vue/compiler-sfc';

// Share the exact production compiler with build checks. Scoped CSS must have
// the same identity on both the component and its emitted selectors.
export function compileVueComponent(source,filename,root=process.cwd()){
 const relative=path.relative(root,filename).replaceAll('\\','/');
 const scopeId='data-v-'+createHash('sha256').update(relative).digest('hex').slice(0,12);
 const {descriptor,errors}=parse(source,{filename});
 if(errors.length)throw errors[0];
 const scoped=descriptor.styles.some(style=>style.scoped);
 const styles=descriptor.styles.map(style=>{
  if(style.src||style.module||(style.lang&&style.lang!=='css'))throw Error(`Unsupported component style in ${relative}; use inline CSS.`);
  const result=compileStyle({source:style.content,filename,id:scopeId,scoped:style.scoped,isProd:true});
  if(result.errors.length)throw result.errors[0];
  return result.code;
 });
 const script=compileScript(descriptor,{id:scopeId,inlineTemplate:true,isProd:true,genDefaultAs:'__edmComponent'});
 return {code:script.content+(scoped?`\n__edmComponent.__scopeId = ${JSON.stringify(scopeId)};`:'')+'\nexport default __edmComponent;',
  css:styles.join('\n'),scopeId:scoped?scopeId:null,styleBlocks:styles.length};
}
