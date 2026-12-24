<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,parameters:string,disabled?:boolean}>();
const emit=defineEmits(['apply','busy']);
const rows=ref<any[]>([]),selected=ref<any>(null),name=ref(''),busy=ref(false),error=ref(''),notice=ref(''),confirmDelete=ref(false);
let active=true,generation=0,pendingCreate:any=null;
function working(value:boolean){busy.value=value;emit('busy',value)}
async function load(){if(busy.value||props.disabled)return;const ticket=++generation;pendingCreate=null;working(true);error.value='';confirmDelete.value=false;rows.value=[];selected.value=null;name.value='';
 try{const data=await props.api('issue-filters');if(active&&ticket===generation)rows.value=data.items}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}finally{if(active&&ticket===generation)working(false)}
}
async function choose(id:string){if(busy.value||props.disabled)return;const ticket=++generation;working(true);error.value='';notice.value='';confirmDelete.value=false;selected.value=null;name.value='';let value:any=null;
 try{value=await props.api('issue-filters/'+id);if(!active||ticket!==generation)return;if(value.id!==id)throw Error('筛选回执不一致，请刷新');selected.value=value;name.value=value.name}
 catch(e:any){value=null;if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)working(false)}
 if(active&&ticket===generation&&value)emit('apply',value.parameters);
}
async function save(action:string){if(busy.value||props.disabled)return;const ticket=++generation;working(true);error.value='';notice.value='';
 try{
  const payload:any={action,name:name.value};
  if(action==='create'||action==='update')payload.parameters=Object.fromEntries(new URLSearchParams(props.parameters));
  if(action==='create'){
   const signature=JSON.stringify(payload);if(!pendingCreate||pendingCreate.signature!==signature)pendingCreate={signature,id:crypto.randomUUID()};payload.id=pendingCreate.id;
  }else{if(!selected.value)throw Error('请先选择常用筛选');payload.id=selected.value.id;payload.version=selected.value.version;if(action==='delete'&&!confirmDelete.value)throw Error('请先确认删除此常用筛选')}
  const value=await props.api('issue-filters',payload);if(!active||ticket!==generation)return;
  if(value.id!==payload.id)throw Error('保存回执与当前筛选不一致，请刷新核对');
  if(action==='delete'){rows.value=rows.value.filter(row=>row.id!==payload.id);selected.value=null;name.value='';notice.value='已删除常用筛选，当前查询条件保持不变'}
  else{rows.value=[value,...rows.value.filter(row=>row.id!==value.id)];selected.value=value;name.value=value.name;notice.value='常用筛选已保存，仅本人可见'}
  pendingCreate=null;confirmDelete.value=false;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message+'；可重试，若已在其他页面修改请刷新后重新选择'}
 finally{if(active&&ticket===generation)working(false)}
}
watch(()=>props.parameters,()=>{confirmDelete.value=false;notice.value=''});
onMounted(load);onBeforeUnmount(()=>{active=false;generation++;rows.value=[];selected.value=null;emit('busy',false)});
</script>
<template><section class="panel issue-saved-filters"><div class="panel-heading"><h2>个人常用筛选</h2><button :disabled="busy||disabled" @click="load">刷新常用筛选</button></div><p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p><div class="actions"><button v-for="row in rows" :key="row.id" :disabled="busy||disabled" :class="{primary:selected?.id===row.id}" @click="choose(row.id)">{{row.name}}</button><span v-if="!rows.length" class="muted">尚未保存常用筛选</span></div><fieldset :disabled="busy||disabled"><label>筛选名称<input v-model="name" maxlength="80" placeholder="例如：我关注的逾期问题"></label><div class="actions"><button :disabled="!name.trim()" @click="save('create')">另存当前条件</button><button v-if="selected" :disabled="!name.trim()" @click="save('update')">用当前条件更新所选</button><button v-if="selected" :disabled="!name.trim()" @click="save('rename')">仅重命名</button><button v-if="selected&&!confirmDelete" @click="confirmDelete=true">删除所选</button><template v-if="selected&&confirmDelete"><span>删除“{{selected.name}}”？</span><button @click="save('delete')">确认删除</button><button @click="confirmDelete=false">取消</button></template></div></fieldset><p class="muted">最多 30 个。保存筛选和排序，每次使用重新查询；逾期及到期范围按当天计算，反馈日期区间保持所填日期。{{selected?'当前选择：'+selected.name+'。修改条件后可更新或另存。':''}}</p></section></template>
