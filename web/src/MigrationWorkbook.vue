<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;userId:number;scopeId:number;rows:any[];disabled:boolean}>();
const emit=defineEmits<{apply:[rows:any[]]}>();
const fields:Record<string,string>={anchor:'附件相对路径（必选）',title:'资料名称（必选）',code:'图号',legacy_code:'旧编号',category:'资料分类',namespace:'命名空间',source_revision:'来源版本',source_modified:'来源日期'};
const file=ref<File|null>(null),sheets=ref<string[]>([]),sheet=ref(''),headers=ref<string[]>([]);
const mapping=ref<Record<string,string>>({}),pending=ref(false),error=ref(''),note=ref('');
const proposed=ref<any[]|null>(null),matched=ref(0),examples=ref<any[]>([]),rowErrors=ref<string[]>([]);
let generation=0,active=true;
function invalidate(){generation++;pending.value=false;proposed.value=null;matched.value=0;examples.value=[];error.value='';note.value='';rowErrors.value=[]}
function reset(){invalidate();file.value=null;sheets.value=[];sheet.value='';headers.value=[];mapping.value={}}
onBeforeUnmount(()=>{active=false;reset()});
watch(()=>[props.userId,props.scopeId],reset,{flush:'sync'});
watch(()=>props.rows,invalidate,{flush:'sync'});
function chooseFile(e:Event){reset();file.value=(e.target as HTMLInputElement).files?.[0]||null}
async function read(kind:'book'|'sheet'|'rows'){
 invalidate();const ticket=generation;pending.value=true;
 try{
  if(!file.value||!props.scopeId)throw Error('请选择工作簿和目标资料区');
  if(file.value.size>5*1024**2)throw Error('工作簿上限 5 MiB');
  const body=new FormData();body.append('workbook',file.value);body.append('scope_id',String(props.scopeId));
  if(kind!=='book')body.append('sheet',sheet.value);
  if(kind==='rows')body.append('mapping',JSON.stringify(Object.fromEntries(Object.entries(mapping.value).filter(([,v])=>v))));
  const data=await props.api('transfers/migration-workbook',body);
  if(!active||generation!==ticket)return;
  if(kind==='book'){sheets.value=data.sheets;sheet.value=data.sheets[0]||'';headers.value=[];mapping.value={};return}
  if(kind==='sheet'){headers.value=data.headers;mapping.value={};return}
  const rows=JSON.parse(JSON.stringify(props.rows)),known=new Map<string,number[]>();
  rows.forEach((row:any,i:number)=>row.files.forEach((f:any)=>known.set(f.path,[...(known.get(f.path)||[]),i])));
  const affected=new Set<number>();const errors=(data.errors||[]).map((e:any)=>'原表第 '+e.row+' 行 · '+e.error);
  for(const entry of data.rows){
   const hits=known.get(entry.anchor)||[];if(hits.length!==1){errors.push('原表第 '+entry.row+' 行 · 未找到唯一的完整附件路径 '+entry.anchor);continue}
   const i=hits[0];if(affected.has(i)||Number(rows[i].scope_id)!==props.scopeId){errors.push('原表第 '+entry.row+' 行 · 同一资料组被重复映射，或其资料区与导入目标不同');continue}
   affected.add(i);examples.value.push({row:entry.row,path:entry.anchor,before:rows[i].title,after:entry.values.title});
   Object.assign(rows[i],entry.values,{workbook_origin:entry.origin,workbook_proof:entry.proof});
  }
  rowErrors.value=errors;if(errors.length)throw Error('请修正列出的源行后重新读取，本次未应用任何行');
  if(!affected.size)throw Error('没有可应用的资料行');
  matched.value=affected.size;proposed.value=rows;
 }catch(e:any){if(active&&ticket===generation){error.value=e.message;if([401,403,404].includes(e.status)){reset();error.value='无法读取目标资料区，请重新选择'}}}
 finally{if(active&&generation===ticket)pending.value=false}
}
function changeSheet(){invalidate();headers.value=[];mapping.value={}}
function remember(load:boolean){
 try{
  const key='edm.migration-column-map.v1.'+props.userId;invalidate();
  if(!load){if(!mapping.value.anchor||!mapping.value.title)throw Error('须映射附件相对路径和名称');localStorage.setItem(key,JSON.stringify(mapping.value));note.value='列名映射已保存在本浏览器的当前账号下';return}
  const raw=localStorage.getItem(key);if(!raw)throw Error('尚未保存映射');
  const stored=JSON.parse(raw);const m:Record<string,string>={};for(const [k,v] of Object.entries(stored)){if(!(k in fields)||!v)continue;if(typeof v!=='string'||!headers.value.includes(v))throw Error('当前表头缺少已保存的列 '+String(v));m[k]=v}
  mapping.value=m;note.value='已载入列名映射，请重新核对'
 }catch(e:any){error.value=e.message}
}
function apply(){if(!props.disabled&&!pending.value&&proposed.value){emit('apply',proposed.value);invalidate()}}
</script>
<template><details class="workbook"><summary>使用 Excel 列映射补全清单</summary><p>先选择原目录并生成待核对清单。工作簿首行填写列名，每行通过一份附件的完整相对路径定位一组资料。图号请存为文本，以保留前导零。</p>
 <fieldset :disabled="disabled||!scopeId||!rows.length||pending"><label>选择工作簿<input type="file" accept=".xlsx" @change="chooseFile"></label><button type="button" :disabled="!file" @click="read('book')">读取工作表清单</button>
 <template v-if="sheets.length"><label>工作表<select v-model="sheet" @change="changeSheet"><option v-for="s in sheets" :key="s">{{s}}</option></select></label><button type="button" @click="read('sheet')">读取当前表头</button></template>
 <div v-if="headers.length" class="columns"><label v-for="(label,k) in fields" :key="k">{{label}}<select v-model="mapping[k]" @change="invalidate"><option value="">不映射</option><option v-for="h in headers" :key="h">{{h}}</option></select></label></div>
 <div v-if="headers.length"><button @click="remember(true)">载入上次映射</button><button @click="remember(false)">保存当前映射</button><button :disabled="!mapping.anchor||!mapping.title" @click="read('rows')">预览逐行匹配</button></div>
 <p v-if="proposed">匹配 {{matched}} 份，另有 {{rows.length-matched}} 份保留原清单值。仅更新页面清单，建立批次前还需检查全部资料。</p><details v-if="examples.length"><summary>查看匹配位置与名称</summary><p v-for="e in examples" :key="e.row">第 {{e.row}} 行 · {{e.path}} · {{e.before}} → {{e.after}}</p></details><button v-if="proposed" @click="apply">应用映射到清单</button></fieldset>
 <p v-if="pending">正在读取工作簿…</p><p v-if="error" role="alert">{{error}}</p><p v-for="msg in rowErrors" :key="msg">{{msg}}</p><p v-if="note">{{note}}</p></details></template>
<style scoped>.workbook{margin:14px 0;padding:14px;border:1px solid #dce4ed;border-radius:8px}.workbook fieldset{border:0;padding:0}.workbook label{display:flex;flex-direction:column;gap:4px;margin:8px 0}.columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.workbook button{margin:4px 8px 4px 0}.workbook p{overflow-wrap:anywhere}</style>
