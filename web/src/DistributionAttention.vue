<script setup lang="ts">
import {computed,onMounted,onBeforeUnmount,ref} from 'vue';
import EdmIcon from './EdmIcon.vue';

const props=defineProps<{api:any, manager:boolean, busy:boolean}>();
const emit=defineEmits<{open:[task:string]}>();
const counts=ref<Record<string,number>>({}),failed=ref(false);
const labels=computed(()=>[
 ['stop',props.manager?'停用待回收':'已停用，请勿使用'],
 ['paper',props.manager?'旧纸本待收回':'旧纸本待交回'],
 ['return','待我确认回收'],['receive','待我签收']
]);
const active=computed(()=>labels.value.filter(([key])=>counts.value[key]>0));
let alive=true,ticket=0,controller:AbortController|undefined,timer:ReturnType<typeof setInterval>|undefined;
async function update(){
 const current=++ticket;
 controller?.abort();
 if(document.visibilityState==='hidden'){counts.value={};return}
 const request=new AbortController();controller=request;
 const timeout=setTimeout(()=>request.abort(),10000);
 try{
  const data=await props.api('engineering/distributions/tasks',undefined,undefined,controller.signal);
  if(!alive||ticket!==current)return;
  counts.value=data.counts;failed.value=false;
 }catch{if(alive&&ticket===current){counts.value={};failed.value=true}}
 finally{clearTimeout(timeout)}
}
function offline(){ticket++;controller?.abort();counts.value={};failed.value=true}
onMounted(()=>{
 void update();timer=setInterval(update,30000);document.addEventListener('visibilitychange',update);
 window.addEventListener('offline',offline);window.addEventListener('online',update)
});
onBeforeUnmount(()=>{
 alive=false;ticket++;controller?.abort();clearInterval(timer);
 document.removeEventListener('visibilitychange',update);window.removeEventListener('offline',offline);window.removeEventListener('online',update)
});
</script>
<template>
 <aside v-if="active.length||failed" class="drawing-attention" aria-label="图纸分发待办">
  <strong><EdmIcon name="collaboration"/>图纸分发</strong>
  <button v-if="failed" :disabled="busy" @click="update">暂时无法核对，重试</button>
  <button v-for="[key,label] in active" :key="key" :class="{stop:key==='stop'||key==='paper'}" :disabled="busy" @click="emit('open',key)">
   {{label}} <b>{{counts[key]}} 单</b><EdmIcon name="right"/>
  </button>
 </aside>
</template>
<style scoped>
.drawing-attention,.drawing-attention strong,.drawing-attention button{display:flex;align-items:center;gap:7px}
.drawing-attention{margin:0 0 12px;flex-wrap:wrap;font-size:13px}
.drawing-attention strong{font-weight:600;color:#385864;margin-right:3px}
.drawing-attention strong svg{width:17px;height:17px}
.drawing-attention button{color:#075e59;background:#e8f6f2;border:1px solid #c3e2db;font-size:13px;min-height:34px;line-height:1.35;padding:6px 9px;border-radius:6px}
.drawing-attention button.stop{background:#fff3e9;border-color:#f0c7a4;color:#8e380d}
.drawing-attention button:hover{box-shadow:inset 0 0 0 1px currentColor}
.drawing-attention button svg{width:13px;height:13px}
@media(max-width:550px){.drawing-attention strong{width:100%}.drawing-attention button{min-height:40px}}
</style>
