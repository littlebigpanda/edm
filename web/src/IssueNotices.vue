<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any}>();const emit=defineEmits(['open','read']);
const rows=ref<any[]>([]),total=ref(0),page=ref(1),upper=ref<number|null>(null),box=ref('unread'),busy=ref(false),error=ref('');
const actions:any={CREATED:'收到新的图纸问题',COMMENT:'新增问题说明 / 图片证据',ASSIGN:'负责人 / 期限已调整',START:'已开始处理',RESOLVE:'处理结果待确认',CLOSE:'问题已关闭',REOPEN:'问题已重新打开'};
const states:any={OPEN:'待处理',IN_PROGRESS:'处理中',RESOLVED:'待确认',CLOSED:'已关闭'};
let active=true,generation=0;
async function load(reset=false){if(busy.value)return;if(reset){page.value=1;upper.value=null}const ticket=++generation;
 busy.value=true;error.value='';rows.value=[];total.value=0;
 const params=new URLSearchParams({box:box.value,page:String(page.value)});if(upper.value!==null)params.set('upper',String(upper.value));
 try{const data=await props.api('issue-notices?'+params);if(active&&ticket===generation){rows.value=data.items;total.value=data.total;upper.value=data.upper}}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function read(ids:number[]){if(busy.value||!ids.length)return;busy.value=true;error.value='';const ticket=generation;
 try{await props.api('issue-notices/read',{ids:[...ids]});if(!active||ticket!==generation)return;emit('read');busy.value=false;await load(true)}
 catch(e:any){if(active&&ticket===generation){rows.value=[];total.value=0;error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
function readPage(){return read(rows.value.filter(row=>!row.read_at).map(row=>row.id))}
async function open(row:any){if(busy.value)return;const ticket=generation;busy.value=true;error.value='';
 try{const detail=await props.api('drawing-issues/'+row.issue_id);if(!active||ticket!==generation)return;
  if(detail.id!==row.issue_id||detail.sequence<row.sequence)throw Error('问题动态与当前记录不一致，请刷新');
  if(!row.read_at)await props.api('issue-notices/read',{ids:[row.id]});
  if(active&&ticket===generation){emit('read');emit('open',{issue_id:row.issue_id,sequence:row.sequence})}
 }catch(e:any){if(active&&ticket===generation){rows.value=[];total.value=0;error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
onMounted(()=>load());onBeforeUnmount(()=>{active=false;generation++;rows.value=[]});
</script>
<template><section class="issue-notices"><div class="page-title"><div><h1>问题动态</h1><p>与我有关的指派、说明、图片和处理结果。已读只表示查看，不等于处理或关闭。</p></div><button :disabled="busy" @click="load(true)">刷新</button></div><p v-if="error" class="error notice" role="alert">{{error}}</p><section class="panel"><div class="panel-heading"><label>查看<select v-model="box" :disabled="busy" @change="load(true)"><option value="unread">未读动态</option><option value="all">全部动态</option></select></label><button :disabled="busy||!rows.some(row=>!row.read_at)" @click="readPage">本页标为已读</button></div><p v-if="busy">正在核对动态与权限…</p><p v-else-if="!rows.length" class="muted">当前没有可访问的问题动态。</p><article v-for="row in rows" :key="row.id" class="collaboration-card"><div class="panel-heading"><h3>{{actions[row.action]}}<small>{{row.read_at?'已读':'未读'}}</small></h3><button :disabled="busy" @click="open(row)">打开问题</button></div><strong>{{row.title}}</strong><p>{{row.document_code}} · 反馈修订 {{row.revision}} · {{row.sequence===0?'初次反馈':'第 '+row.sequence+' 次处理'}}</p><p class="issue-text">{{row.text}}</p><p>{{row.actor.name}} · {{new Date(row.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}</p><small>当时状态：{{states[row.state]}} · 当时负责人：{{row.assignee.name}} · 期限：{{row.due_date||'未指定'}}</small></article><div class="actions"><button :disabled="busy||page<=1" @click="page--;load()">上一页</button><span>第 {{page}} 页 · {{total}} 条</span><button :disabled="busy||page*25>=total" @click="page++;load()">下一页</button></div></section><p class="muted">仅展示功能启用后新产生、当时发送给本人的动态。后续转派不改变历史接收人，访问始终按当前权限重新核对。</p></section></template>
