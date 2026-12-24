<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;automatic?:boolean}>();
const endpoint=props.automatic?"engineering/distribution-due-notices":"engineering/distribution-reminders";const emit=defineEmits(['open','read']);
const rows=ref<any[]>([]),total=ref(0),page=ref(1),upper=ref<number|null>(null),box=ref('unread'),busy=ref(false),error=ref('');
const states:any={pending:'尚待办理',completed:'本阶段已完成',stage_changed:'办理阶段已变化',expired:'文件已到期',unavailable:'当前无法获取文件，请停止使用并核对分发单'};
let active=true,generation=0;
async function load(reset=false){if(busy.value)return;if(reset){page.value=1;upper.value=null}const ticket=++generation;
 busy.value=true;error.value='';rows.value=[];total.value=0;
 const params=new URLSearchParams({box:box.value,page:String(page.value)});if(upper.value!==null)params.set('upper',String(upper.value));
 try{const data=await props.api(endpoint+'?'+params);if(active&&ticket===generation){rows.value=data.items;total.value=data.total;upper.value=data.upper}}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function read(ids:number[]){if(busy.value||!ids.length)return;busy.value=true;error.value='';const ticket=generation;
 try{await props.api(endpoint+'/read',{ids:[...ids]});if(!active||ticket!==generation)return;emit('read');busy.value=false;await load(true)}
 catch(e:any){if(active&&ticket===generation){rows.value=[];total.value=0;error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
function readPage(){return read(rows.value.filter(row=>!row.read_at).map(row=>row.id))}
async function open(row:any){if(busy.value)return;const ticket=generation;busy.value=true;error.value='';
 try{const detail=await props.api('engineering/distributions/'+row.distribution_id);if(!active||ticket!==generation)return;
  if(detail.id!==row.distribution_id)throw Error('催办目标与当前分发不一致，请刷新');
  if(props.automatic||!row.read_at)await props.api(endpoint+'/read',{ids:[row.id]});
  if(active&&ticket===generation){emit('read');emit('open',{distribution_id:row.distribution_id})}
 }catch(e:any){if(active&&ticket===generation){rows.value=[];total.value=0;error.value=e.message}}
 finally{if(active&&ticket===generation)busy.value=false}
}
let timer:ReturnType<typeof setInterval>|undefined;
onMounted(()=>{
 void load();
 if(props.automatic)timer=setInterval(()=>{if(document.visibilityState==='visible')void load(page.value===1)},60000);
});
onBeforeUnmount(()=>{active=false;generation++;if(timer)clearInterval(timer);rows.value=[]});
</script>
<template><section><div class="page-title"><div><h1>{{automatic?'图纸分发期限提醒':'分发催办'}}</h1><p>需要我办理的签收与回收提醒。已阅仅表示查看，签收或回收须在分发单中明确确认。</p></div><button :disabled="busy" @click="load(true)">刷新</button></div><p v-if="error" class="error notice" role="alert">{{error}}</p><section class="panel"><div class="panel-heading"><label>查看<select v-model="box" :disabled="busy" @change="load(true)"><option value="unread">未阅</option><option value="all">全部</option></select></label><button :disabled="busy||!rows.some(row=>!row.read_at)" @click="readPage">本页标为已阅</button></div><p v-if="busy">正在核对催办与权限…</p><p v-else-if="!rows.length" class="muted">当前没有可访问的分发提醒。</p><article v-for="row in rows" :key="row.id" class="collaboration-card"><div class="panel-heading"><h3>{{row.stage==='RETURNED'?'回收确认':'签收'}}{{automatic?(row.overdue?'逾期':'到期'):'催办'}}<small>{{row.read_at?'已阅':'未阅'}}</small></h3><button :disabled="busy" @click="open(row)">打开对应分发单</button></div><strong>{{row.title}}</strong><template v-if="automatic"><p>{{row.code}} · 修订 {{row.revision}}</p><p>办理期限 {{row.due_on}} · 提醒日期 {{row.reminder_on}}</p></template><p v-else class="issue-text">{{row.comment}}</p><p>{{automatic?'系统提醒':row.sender}} · {{new Date(row.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}</p><small v-if="!automatic">催办时期限：{{row.due_on||'未指定'}} · 当前情况：{{states[row.current_state]}}</small></article><div class="actions"><button :disabled="busy||page<=1" @click="page--;load()">上一页</button><span>第 {{page}} 页 · {{total}} 条</span><button :disabled="busy||page*25>=total" @click="page++;load()">下一页</button></div></section><p v-if="automatic" class="muted">按北京时间每天提醒仍需本人办理的事项。期限或阶段变化后，只显示仍然适用的提醒。</p><p v-else class="muted">仅接收功能启用后的新催办。接收人和催办内容固定保留；权限撤回后不再显示。查看消息不会开放旧图纸。</p></section></template>
