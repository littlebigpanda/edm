<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue'
const props=defineProps<{api:any;revision:number}>()
const emit=defineEmits<{open:[],summary:[summary:{value:number;failed:boolean;active:number;title:string}]}>()
const count=ref(0),active=ref(0),failed=ref(false)
let timer:ReturnType<typeof setInterval>,controller:AbortController|undefined,disposed=false
async function refresh(){
 if(disposed||document.visibilityState==='hidden')return
 controller?.abort()
 const request=new AbortController()
 controller=request
 let title=''
 try{
  const result=await props.api('backups/unread',undefined,undefined,request.signal)
  if(request.signal.aborted||disposed)return
  if(!Number.isSafeInteger(result.unread)||!Number.isSafeInteger(result.active))throw Error()
  count.value=result.unread;active.value=result.active;failed.value=false;title=result.title
 }catch{
  if(request.signal.aborted||disposed)return
  count.value=0;active.value=0;failed.value=true
 }
 emit('summary',{value:count.value,failed:failed.value,active:active.value,title})
}
onMounted(()=>{refresh();timer=setInterval(refresh,30000);document.addEventListener('visibilitychange',refresh)})
watch(()=>props.revision,refresh)
onBeforeUnmount(()=>{disposed=true;controller?.abort();clearInterval(timer);document.removeEventListener('visibilitychange',refresh)})
</script>
<template><button class="text-button" @click="emit('open')">备份提醒
 <strong v-if="count">{{count}}</strong><span v-else-if="failed">待刷新</span><span v-else-if="active">{{active}} 项待处理</span>
</button></template>
