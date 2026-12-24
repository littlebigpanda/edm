<script setup lang="ts">
import {ref,computed,watch,onBeforeUnmount} from 'vue';

const props=defineProps<{userId:number|string,rows:any[],selectedIds:string[],loading?:boolean,disabled?:boolean,selectionDisabled?:boolean}>();
const emit=defineEmits(['select','open']);
const columns=[{key:'assignee',label:'负责人'},{key:'due',label:'期限'},{key:'updated',label:'最近处理'},{key:'creator',label:'反馈人'},{key:'created',label:'反馈时间'}];
const states:Record<string,string>={OPEN:'待处理',IN_PROGRESS:'处理中',RESOLVED:'待确认',CLOSED:'已关闭'};
type Layout={version:1,columns:string[],density:'comfortable'|'compact',mode:'auto'|'table'|'cards'};
const defaults=():Layout=>({version:1,columns:['assignee','due','updated'],density:'comfortable',mode:'auto'});
const layout=ref<Layout>(defaults()),storageNotice=ref('');
let active=true;
const storageKey=computed(()=>/^[1-9]\d*$/.test(String(props.userId))?'edm.issue-list.v1.user.'+props.userId:'');
const visibleColumns=computed(()=>layout.value.columns.map(key=>columns.find(column=>column.key===key)!));
const chosen=computed(()=>new Set(props.selectedIds));

function normalize(value:any):Layout{
 if(!value||value.version!==1||!Array.isArray(value.columns))return defaults();
 return {version:1,columns:[...new Set<string>(value.columns.filter((key:any)=>columns.some(column=>column.key===key)))],
  density:value.density==='compact'?'compact':'comfortable',mode:['auto','table','cards'].includes(value.mode)?value.mode:'auto'};
}
function loadLayout(){
 layout.value=defaults();storageNotice.value='';
 if(!storageKey.value)return;
 try{const stored=window.localStorage.getItem(storageKey.value);if(stored)layout.value=normalize(JSON.parse(stored))}
 catch{storageNotice.value='无法读取已保存的显示设置，已使用默认显示。'}
}
function saveLayout(value:Layout){
 if(!active)return;
 layout.value=normalize(value);storageNotice.value='';
 if(!storageKey.value){storageNotice.value='本次显示设置仅在当前页面有效。';return}
 try{window.localStorage.setItem(storageKey.value,JSON.stringify(layout.value))}
 catch{storageNotice.value='浏览器未能保存显示设置，本次调整仍然有效。'}
}
function toggleColumn(key:string){
 if(!columns.some(column=>column.key===key))return;
 const current=layout.value.columns;
 saveLayout({...layout.value,columns:current.includes(key)?current.filter(value=>value!==key):[...current,key]});
}
function moveColumn(key:string,offset:number){
 const current=[...layout.value.columns],index=current.indexOf(key),target=index+offset;
 if(![-1,1].includes(offset)||index<0||target<0||target>=current.length)return;
 [current[index],current[target]]=[current[target],current[index]];
 saveLayout({...layout.value,columns:current});
}
function setDensity(value:string){if(value==='compact'||value==='comfortable')saveLayout({...layout.value,density:value})}
function setMode(value:string){if(value==='auto'||value==='table'||value==='cards')saveLayout({...layout.value,mode:value})}
function resetLayout(){saveLayout(defaults())}
function date(value:any){if(!value)return '—';const result=new Date(value);return Number.isNaN(result.getTime())?'—':result.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}
function cell(row:any,key:string){
 if(key==='assignee')return row.assignee?.name||'未指定';
 if(key==='creator')return row.creator?.name||'—';
 if(key==='due')return (row.due_date||'未指定')+(row.overdue?' · 已逾期':'');
 return date(key==='created'?row.created_at:row.updated_at||row.created_at);
}
function selectRow(id:string){const row=props.rows.find(item=>item.id===id);if(active&&!props.loading&&!props.disabled&&!props.selectionDisabled&&row?.actions?.assign)emit('select',row)}
function openRow(id:string){if(active&&!props.loading&&!props.disabled&&props.rows.some(row=>row.id===id))emit('open',id)}
watch(()=>props.userId,loadLayout,{immediate:true,flush:'sync'});
onBeforeUnmount(()=>{active=false});
</script>

<template>
 <section class="issue-list-view" :class="['issue-density-'+layout.density,'issue-mode-'+layout.mode]" aria-label="问题列表">
  <details class="issue-layout-settings">
    <summary>显示设置 · 表格、卡片与显示列</summary>
   <div class="issue-list-tools">
   <label>显示方式<select :value="layout.mode" @change="setMode(($event.target as HTMLSelectElement).value)"><option value="auto">自动适应宽度</option><option value="table">表格</option><option value="cards">卡片</option></select></label>
   <label>行间距<select :value="layout.density" @change="setDensity(($event.target as HTMLSelectElement).value)"><option value="comfortable">舒适</option><option value="compact">紧凑</option></select></label>
   <button type="button" @click="resetLayout">恢复默认显示</button>
  </div>
  <details class="issue-column-settings">
   <summary>显示列与顺序 · 已选 {{visibleColumns.length}} 项</summary>
   <p class="muted">问题 / 图纸、状态和操作始终显示。其余信息可勾选，并在下方调整顺序。</p>
   <div class="issue-column-options"><label v-for="column in columns" :key="column.key" class="checkbox"><input type="checkbox" :checked="layout.columns.includes(column.key)" @change="toggleColumn(column.key)">{{column.label}}</label></div>
   <ol v-if="visibleColumns.length" class="issue-column-order"><li v-for="(column,index) in visibleColumns" :key="column.key"><span>{{column.label}}</span><button type="button" :aria-label="'前移'+column.label" :disabled="index===0" @click="moveColumn(column.key,-1)">前移</button><button type="button" :aria-label="'后移'+column.label" :disabled="index===visibleColumns.length-1" @click="moveColumn(column.key,1)">后移</button></li></ol>
   <p class="muted">显示设置在当前浏览器按账号记住，导出仍使用完整台账字段。</p>
  </details>
  </details>
  <p v-if="storageNotice" class="notice" role="status">{{storageNotice}}</p>
  <p v-if="loading" role="status">正在读取问题…</p>
  <p v-else-if="!rows.length" class="muted">当前条件下没有可访问的问题。可在正式图纸详情或查图页点击“反馈图纸问题”。</p>
  <template v-else>
   <div class="issue-table-region" tabindex="0" role="region" aria-label="问题台账表格，可左右滚动">
    <table :style="{minWidth:(480+visibleColumns.length*130)+'px'}">
     <caption>图纸问题台账 · 当前页</caption>
     <thead><tr><th scope="col">选择</th><th scope="col">问题 / 图纸</th><th scope="col">状态</th><th v-for="column in visibleColumns" :key="column.key" scope="col">{{column.label}}</th><th scope="col">操作</th></tr></thead>
     <tbody><tr v-for="row in rows" :key="row.id">
      <td><input type="checkbox" :aria-label="'选择问题：'+row.title" :checked="chosen.has(row.id)" :disabled="disabled||selectionDisabled||!row.actions?.assign" @change="selectRow(row.id)"></td>
      <td class="issue-title-cell"><strong>{{row.title}}</strong><small>{{row.document_code}} · 反馈修订 {{row.revision}} · {{row.priority==='HIGH'?'优先处理':'一般'}}</small></td>
      <td>{{states[row.state]||row.state}}<small v-if="!row.assignee_eligible&&row.state!=='CLOSED'" class="error">负责人权限已变化，需重新指派</small></td>
      <td v-for="column in visibleColumns" :key="column.key" :class="{error:column.key==='due'&&row.overdue}">{{cell(row,column.key)}}</td>
      <td><button type="button" :disabled="disabled" @click="openRow(row.id)">查看 / 处理</button></td>
     </tr></tbody>
    </table>
   </div>
   <div class="issue-list-cards">
    <article v-for="row in rows" :key="row.id" class="issue-list-card">
     <label class="checkbox"><input type="checkbox" :aria-label="'选择问题：'+row.title" :checked="chosen.has(row.id)" :disabled="disabled||selectionDisabled||!row.actions?.assign" @change="selectRow(row.id)"><strong>{{row.title}}</strong></label>
     <p>{{row.document_code}} · 反馈修订 {{row.revision}} · {{row.priority==='HIGH'?'优先处理':'一般'}}</p>
     <p class="issue-card-state">{{states[row.state]||row.state}}<small v-if="!row.assignee_eligible&&row.state!=='CLOSED'" class="error">负责人权限已变化，需重新指派</small></p>
     <dl><template v-for="column in visibleColumns" :key="column.key"><dt>{{column.label}}</dt><dd :class="{error:column.key==='due'&&row.overdue}">{{cell(row,column.key)}}</dd></template></dl>
     <button type="button" :disabled="disabled" @click="openRow(row.id)">查看 / 处理</button>
    </article>
   </div>
  </template>
 </section>
</template>
