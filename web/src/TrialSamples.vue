<script setup lang="ts">
import {ref,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;disabled:boolean}>();
const emit=defineEmits(['done']);
const dialog=ref<HTMLDialogElement>(),busy=ref(false),plan=ref<any>(),error=ref(''),why=ref(''),checked=ref<string[]>([]);
let active=true;
function clear(){dialog.value?.close();plan.value=null;error.value=why.value='';checked.value=[]}
async function preview(){
 if(busy.value||props.disabled)return;
 clear();dialog.value?.showModal();busy.value=true;
 try{const r=await props.api('trial-samples/preview');if(active)plan.value=r}
 catch(e:any){if(active)error.value=e.message}
 finally{busy.value=false}
}
async function submit(){
 if(busy.value||!why.value.trim()||!checked.value.length||!plan.value)return;
 busy.value=true;
 try{
  const result=await props.api('trial-samples/remove',{token:plan.value.token,selected:checked.value,reason:why.value.trim(),confirmed:true});
  if(active){clear();emit('done',result.count)}
 }catch(e:any){if(active){error.value=e.message;plan.value=null;checked.value=[]}}
 finally{busy.value=false}
}
onBeforeUnmount(()=>{active=false;clear()});
</script>
<template>
 <button :disabled="busy||disabled" @click="preview">清理示例</button>
 <dialog ref="dialog" class="examples" aria-label="清理示例图纸" @cancel.prevent="!busy&&clear()">
  <h2>清理示例图纸</h2>
  <p>仅列出初始化时导入、仍可操作的示例。草稿移至草稿回收站，可恢复。待建档任务将结束，无法在列表恢复。原件、编号及历史保留。</p>
  <p v-if="error" role="alert" class="error">{{error}}</p>
  <p v-if="busy" role="status">正在核对所选样例…</p>
  <template v-if="plan?.items.length">
   <button :disabled="busy" @click="checked=checked.length===plan.items.length?[]:plan.items.map((i:any)=>i.id)">{{checked.length===plan.items.length?'取消全选':'全选示例'}}</button>
   <div class="sample-list">
    <label v-for="row in plan.items" :key="row.id" class="sample-row">
     <input type="checkbox" :disabled="busy" v-model="checked" :value="row.id">
     <span>{{row.code?row.code+' · ':''}}{{row.name}}</span>
     <small>{{row.kind==='draft'?'撤销草稿':'放弃建档'}}</small>
    </label>
   </div>
   <label>清理原因<input type="text" maxlength="500" v-model="why" :disabled="busy" placeholder="请说明移出原因"></label>
  </template>
  <p v-else-if="plan">当前没有符合清理条件的示例。</p>
  <div class="example-action"><button :disabled="busy" @click="clear">取消</button><button v-if="plan?.items.length" class="danger" :disabled="busy||!checked.length||!why.trim()" @click="submit">确认移出 {{checked.length}} 项</button></div>
 </dialog>
</template>
<style scoped>
.examples{max-width:calc(100vw - 26px);width:620px;max-height:92dvh;overflow:auto;border-radius:13px;background:#fff;color:#183e49;border:1px solid #c9dadd;padding:20px}
.examples::backdrop{background:#0e253a99}.examples p{color:#465f6c;font-size:14px}.sample-list{margin:10px 0 14px;max-height:40vh;overflow:auto}
.examples .sample-row{display:flex;flex-direction:row;align-items:center;gap:10px;margin:0;line-height:1.5;font-size:13px;color:#284e5a;border-top:1px solid #e0eaeb;padding:10px 4px;font-weight:500}
.sample-row input{width:16px;height:16px;margin:0;flex:none}.sample-row span{overflow-wrap:anywhere}.sample-row small{margin-left:auto;white-space:nowrap;font-size:12px;color:#765223}
.examples .example-action{display:flex;justify-content:flex-end;gap:10px;padding-top:5px}
.examples .example-action button{font-size:14px;min-height:40px}
.examples .sample-list{max-height:35dvh}
.examples label{margin-bottom:10px}
@media(max-width:540px){.examples{padding:15px}.examples .sample-list{max-height:39dvh}}
</style>
