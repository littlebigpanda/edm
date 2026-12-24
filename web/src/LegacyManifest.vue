<script setup lang="ts">
import {computed,ref,watch} from 'vue';

type Row={scope_id:number|string,namespace?:string,code:string,title:string,source_path:string,legacy_code?:string,category?:string};
const props=defineProps<{modelValue:string,scopes:any[],categories:any[],result:any,busy:boolean,demo:boolean}>();
const emit=defineEmits<{'update:modelValue':[text:string],open:[id:string]}>();
const scopesAllowed=computed(()=>props.scopes.filter(scope=>scope.create));
const issue=ref(''),pasted=ref(''),defaultScope=ref<number|string>(scopesAllowed.value[0]?.id||''),ns=ref('LEGACY');
const advanced=ref(false);
const rows=computed<Row[]|null>(()=>{
 try{
  const values=JSON.parse(props.modelValue||'[]');
  if(Array.isArray(values)&&values.length<=100&&values.every(v=>v&&typeof v==='object'&&!Array.isArray(v)))return values;
 }catch{}
 return null;
});
const errors=computed(()=>new Map<number,string>(props.result?.errors?.map((row:any)=>[row.row,row.error])||[]));
const committed=computed(()=>!!props.result?.items?.length&&props.result.items.every((x:any)=>x.id));
const scopeName=(id:any)=>scopesAllowed.value.find(item=>String(item.id)===String(id))?.name||'资料区不可用';
const fallback=()=>({scope_id:defaultScope.value,namespace:ns.value,code:'',title:'',legacy_code:'',category:'机械零件',source_path:''});
const undo=ref('');
function change(value:string){
 if(props.busy)return;
 issue.value='';undo.value='';emit('update:modelValue',value);
}
function update(list:Row[],remember=false){
 const prior=props.modelValue;
 change(JSON.stringify(list,null,2));
 if(remember)undo.value=prior;
}
function edit(i:number,key:keyof Row,e:Event){
 const list=rows.value;
 if(!list||!list[i]||props.busy)return;
 const raw=(e.target as HTMLInputElement).value;
 const next=list.slice();next[i]={...next[i],[key]:key==='scope_id'&&raw?Number(raw):raw};
 update(next);
}
function add(example=false){
 const list=rows.value;
 if(props.busy||!list||list.length>=100)return;
 const row=fallback();
 if(example&&props.demo)Object.assign(row,{namespace:'SYNTHETIC',code:'OLD-DEMO-001',legacy_code:'OLD-DEMO-001',title:'演示迁移资料',source_path:'演示来源/历史图纸/原文件.dxf'});
 update([...list,row]);
}
function remove(i:number){
 const list=rows.value;
 if(!list||!list[i]||props.busy)return;
 update(list.filter((_,index)=>index!==i),true);
}
// Cells are treated as literal text. Embedded quotes and newlines use Excel's TSV quoting.
function parseCells(raw:string){
 const data:string[][]=[];let row:string[]=[],cell='',quoted=false,afterQuote=false;
 const pushCell=()=>{row.push(cell);cell='';afterQuote=false};
 const pushRow=()=>{pushCell();data.push(row);row=[]};
 raw=raw.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
 if(raw.length>1_000_000)throw Error('粘贴内容过长，请拆分成较小批次。');
 for(let i=0;i<raw.length;i++){
  const c=raw[i];
  if(quoted){
   if(c!=='"'){cell+=c;continue}
   if(raw[i+1]==='"'){cell+='"';i++;continue}
   quoted=false;afterQuote=true;continue;
  }
  if(c==='\t'){pushCell();continue}
  if(c==='\n'){pushRow();continue}
  if(afterQuote)throw Error('第 '+(data.length+1)+' 行引号后存在多余字符。');
  if(c==='"'&&!cell){quoted=true;continue}
  cell+=c;
 }
 if(quoted)throw Error('粘贴内容中有未闭合的引号，请核对。');
 if(cell||row.length||afterQuote)pushRow();
 return data;
}
function appendCells(){
 const list=rows.value;
 if(props.busy||!list)return;
 try{
  if(!defaultScope.value||!ns.value.trim())throw Error('请先选择资料区并填写命名空间。');
  const cells=parseCells(pasted.value);
  if(!cells.length||list.length+cells.length>100)throw Error('清单每批限 1 到 100 行，请检查总行数。');
  const parsed=cells.map((values,i)=>{
   if(values.length<3||values.length>5)throw Error('粘贴的第 '+(i+1)+' 行需要 3 至 5 列，请按提示复制。');
   const [code,title,source_path,legacy_code='',category='机械零件']=values;
   if(i===0&&code.trim()==='图号'&&['名称','图纸名称'].includes(title.trim()))throw Error('请去掉表头，仅复制数据行。');
   return {...fallback(),code,title,source_path,legacy_code,category:category||'机械零件'};
  });
  update([...list,...parsed],true);pasted.value='';
 }catch(e:any){issue.value=e.message}
}
watch(()=>props.result,()=>{if(props.result)undo.value=''});
</script>
<template>
 <section class="legacy-editor">
  <div class="manifest-head">
   <strong>图纸主档清单 <small v-if="rows">{{rows.length}} / 100</small></strong>
   <div class="actions">
    <button v-if="demo&&rows&&!rows.length" :disabled="busy" @click="add(true)">填入演示示例</button>
    <button v-if="undo" :disabled="busy" @click="change(undo)">撤销上次行操作</button>
    <button :disabled="busy||!rows||rows.length>=100" @click="add()">添加一行</button>
    <button :disabled="busy" :aria-expanded="advanced" @click="advanced=!advanced">{{advanced?'返回表格':'编辑 JSON'}}</button>
   </div>
  </div>
  <fieldset :disabled="busy">
   <div v-if="advanced||!rows">
    <label>字段映射后的 JSON 主档清单<textarea class="manifest-json" :value="modelValue" @input="change(($event.target as HTMLTextAreaElement).value)" spellcheck="false"></textarea></label>
    <p v-if="!rows" role="alert" class="error">需要不超过 100 行的 JSON 对象数组，当前内容已保留。</p>
    <small>scope_id 对应资料区，code 为图号，title 为名称，source_path 为历史来源路径。可选 namespace、legacy_code、category。</small>
   </div>
   <template v-else>
    <details class="paste-sheet">
     <summary>从 Excel 粘贴多行</summary>
     <div class="manifest-defaults">
      <label>资料区<select v-model="defaultScope"><option value="">请选择</option><option v-for="s in scopesAllowed" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
      <label>编号命名空间<input v-model="ns"></label>
     </div>
     <label>按图号、名称、来源路径、旧图号、分类的列顺序粘贴。后两列可省略，请去掉表头。
      <textarea v-model="pasted" rows="4" placeholder="从表格复制单元格，列之间用制表符分隔"></textarea>
     </label>
     <button :disabled="!pasted.trim()" @click="appendCells">追加到下方清单</button>
     <small>仅按文字读入，不执行公式。请在复制前核对图号中的前导零。</small>
     <p v-if="issue" class="error" role="alert">{{issue}}</p>
    </details>
    <div v-if="!rows.length" class="manifest-empty">添加一行或从 Excel 粘贴。历史路径只用于记录来源，系统不会打开这些文件。</div>
    <article v-for="(row,i) in rows" :key="i" class="manifest-row" :class="{incorrect:errors.has(i+1)}">
     <div class="row-label"><strong>第 {{i+1}} 行</strong><span v-if="errors.has(i+1)" class="error" role="alert">{{errors.get(i+1)}}</span><button @click="remove(i)">移除此行</button></div>
     <div class="row-fields">
      <label>资料区<select :value="row.scope_id" @change="edit(i,'scope_id',$event)">
       <option value="">请选择</option><option v-if="row.scope_id&&!scopesAllowed.some(s=>String(s.id)===String(row.scope_id))" :value="row.scope_id">不可用，请重选</option>
       <option v-for="s in scopesAllowed" :key="s.id" :value="s.id">{{s.name}}</option>
      </select></label>
      <label>命名空间<input :value="row.namespace??'LEGACY'" @input="edit(i,'namespace',$event)"></label>
      <label>图号<input :value="row.code" @input="edit(i,'code',$event)"></label>
      <label>旧图号<input :value="row.legacy_code" @input="edit(i,'legacy_code',$event)" placeholder="可空"></label>
      <label class="wide-cell">名称<input :value="row.title" @input="edit(i,'title',$event)"></label>
      <label>分类<input list="legacy-categories" :value="row.category??'机械零件'" @input="edit(i,'category',$event)"></label>
      <label class="wide-cell">来源路径<input :value="row.source_path" @input="edit(i,'source_path',$event)" placeholder="保留原始路径及文件名"></label>
     </div>
    </article>
    <datalist id="legacy-categories"><option v-for="item in categories" :key="item.category" :value="item.category"></option></datalist>
   </template>
  </fieldset>
  <section v-if="result" class="manifest-result" aria-label="清单核对结果">
   <h3>{{result.existing?'该批次已建档':committed?'已建档 · 待核验':'清单预演'}} · {{result.items.length}} 行{{result.errors.length?'可用，'+result.errors.length+' 行需修正':''}}</h3>
   <p v-if="!result.errors.length&&!committed">请核对下列图号与资料区。修改批次或清单后需重新预演，预演凭据 15 分钟内有效。</p>
   <p v-if="committed">文件需在图纸详情另行检入，送审前需由有权审核人核验历史来源。</p>
   <div v-for="v in result.errors" :key="v.row" class="error">第 {{v.row}} 行 · {{v.error}}</div>
   <div v-for="(r,i) in result.items" :key="r.row||r.id" class="manifest-outcome">
    <span>第 {{r.row||i+1}} 行</span><strong>{{r.code}}</strong><span>{{r.title||rows?.[i]?.title}}</span>
    <span>{{scopeName(rows?.[(r.row||i+1)-1]?.scope_id)}}</span>
    <button v-if="r.id" :disabled="busy" @click="emit('open',r.id)">查看主档</button>
   </div>
  </section>
 </section>
</template>
<style scoped>
.legacy-editor{min-width:0}
.legacy-editor fieldset{min-inline-size:0;border:0;margin:0;padding:0}
.manifest-head,.row-label,.manifest-outcome{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.manifest-head{margin:14px 0 10px}
.manifest-head strong,.row-label strong{margin-right:auto}
.legacy-editor .actions{margin:0}
.legacy-editor button{padding:6px 10px;min-height:36px;font-size:13px}
.paste-sheet,.manifest-row{border:1px solid #dbe4ee;border-radius:8px;padding:12px;margin-block:10px}
.paste-sheet{background:#f6f9fd}
.paste-sheet summary{cursor:pointer;color:#245993;font-weight:600}
.paste-sheet small{margin-left:8px}
.manifest-empty{padding:26px 12px;text-align:center;color:#597082;background:#fafbfd;margin:14px 0}
.manifest-row.incorrect{border-color:#cf755b}
.manifest-defaults,.row-fields{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px 12px;margin:10px 0 0}
.wide-cell{grid-column:span 2}
.legacy-editor label{margin:0;display:grid;gap:4px;min-width:0;font-size:13px}
.legacy-editor input,.legacy-editor select{min-width:0;width:100%;margin:0;padding:6px 9px;min-height:38px}
.legacy-editor textarea{margin:6px 0}
.legacy-editor .manifest-json{min-height:220px;font-family:Consolas,monospace}
.manifest-outcome{border-top:1px solid #e0e8ef;padding:8px 0;overflow-wrap:anywhere}
.manifest-outcome span:last-of-type{margin-right:auto}
@media(max-width:950px){.row-fields,.manifest-defaults{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:430px){.wide-cell{grid-column:1/-1}.row-fields,.manifest-defaults{gap:8px}.paste-sheet small{display:block;margin:8px 0 0}.row-label .error{flex-basis:100%;order:3}}
</style>
