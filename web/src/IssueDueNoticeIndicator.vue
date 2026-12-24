<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any;userId:number;userRole?:string;revision:number}>();
const emit=defineEmits(['open','summary']);
const count=ref(0),unavailable=ref(false);
watch([count,unavailable],([value,failed])=>emit('summary',{value,failed}),{flush:'post'});
let active=true,loading=false,generation=0,timer:ReturnType<typeof setInterval>|undefined,controller:AbortController|null=null;
const identity=()=>String(props.userId)+':'+(props.userRole||'');
async function refresh(){
 if(!active||loading||document.visibilityState==='hidden')return;
 loading=true;
 const source=identity(),ticket=++generation;controller=new AbortController();
 try{
  const data=await props.api('issue-due-notices/unread',undefined,undefined,controller.signal);
  if(active&&source===identity()&&ticket===generation){
   if(!Number.isSafeInteger(data.unread)||data.unread<0)throw Error('无效未阅数量');
   count.value=data.unread;unavailable.value=false;
  }
 }catch{if(active&&source===identity()&&ticket===generation){count.value=0;unavailable.value=true}}
 finally{if(ticket===generation)loading=false}
}
function changed(){generation++;controller?.abort();loading=false;count.value=0;unavailable.value=false;void refresh()}
watch(()=>[identity(),props.revision],changed,{flush:'sync'});
onMounted(()=>{void refresh();timer=setInterval(refresh,60000);document.addEventListener('visibilitychange',refresh)});
onBeforeUnmount(()=>{active=false;generation++;controller?.abort();if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',refresh);count.value=0});
</script>
<template><button class="text-button" :title="unavailable?'暂时无法读取问题办理提醒，请打开后刷新':'查看图纸问题到期和逾期提醒'" @click="emit('open')">问题办理提醒 <strong v-if="count">{{count>99?'99+':count}}</strong><span v-if="unavailable"> · 待刷新</span></button></template>
