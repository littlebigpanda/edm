<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,revision:number}>();
const emit=defineEmits(['open','summary']);const count=ref(0),unavailable=ref(false);
watch([count,unavailable],([value,failed])=>emit('summary',{value,failed}),{flush:'post'});
let active=true,loading=false,generation=0,timer:ReturnType<typeof setInterval>|undefined,controller:AbortController|null=null;
async function refresh(){
 if(!active||loading||document.visibilityState==='hidden')return;
 loading=true;const ticket=++generation;controller=new AbortController();
 try{const data=await props.api('flows/reminders/unread',undefined,undefined,controller.signal);if(active&&ticket===generation){count.value=data.unread;unavailable.value=false}}
 catch{if(active&&ticket===generation){count.value=0;unavailable.value=true}}finally{if(ticket===generation)loading=false}
}
function changed(){generation++;controller?.abort();loading=false;void refresh()}
onMounted(()=>{void refresh();timer=setInterval(refresh,60000);document.addEventListener('visibilitychange',refresh)});
onBeforeUnmount(()=>{active=false;controller?.abort();if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',refresh);count.value=0});
watch(()=>props.revision,changed);
</script>
<template><button class="text-button" :title="unavailable?'暂时无法读取催办，请打开后刷新':'查看收到的站内催办'" @click="emit('open')">收到的催办 <strong v-if="count">{{count>99?'99+':count}}</strong><span v-if="unavailable"> · 待刷新</span></button></template>
