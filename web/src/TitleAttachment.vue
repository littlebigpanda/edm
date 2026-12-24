<script setup lang="ts">
import {onBeforeUnmount,onMounted,ref} from 'vue';
import TitleRecord from './TitleRecord.vue';
import EdmIcon from './EdmIcon.vue';
const props=defineProps<{api:any;file:any;iteration:string;edit:boolean;disabled:boolean}>();
defineEmits(['start']);
const history=ref<any[]>([]),open=ref(false),loading=ref(false),error=ref('');
let seq=0;
async function toggle(){
 const key=++seq;
 open.value=!open.value;history.value=[];error.value='';
 if(!open.value){loading.value=false;return}
 loading.value=true;
 try{
  const data=await props.api('title-blocks/history/'+props.file.id);
  if(key!==seq||!open.value)return;
  if(data.id!==props.file.id||data.iteration!==props.iteration)throw Error('附件已变化，请重新核对。');
  history.value=data.items
 }catch(e:any){if(key===seq)error.value=e.message}
 finally{if(key===seq)loading.value=false}
}
function hide(){if(document.hidden&&open.value)void toggle()}
onMounted(()=>document.addEventListener('visibilitychange',hide));
onBeforeUnmount(()=>{++seq;history.value=[];document.removeEventListener('visibilitychange',hide)});
</script>
<template>
<div class="title-attachment">
 <button v-if="edit" class="full entry" :disabled="disabled" @click="$emit('start',file.id)"><EdmIcon name="title-block"/>识别与核对标题栏</button>
 <button class="full" :aria-expanded="open" :disabled="disabled" @click="toggle">{{open?'收起':'查看'}}本版标题栏核对记录</button>
 <template v-if="open">
  <p v-if="error" class="error">{{error}}</p><p v-else-if="loading">正在核对…</p>
  <p v-else-if="!history.length" class="muted">当前版本的该附件尚无核对记录。</p>
  <TitleRecord v-for="r in history" :key="r.id" :record="r"/>
  <p v-if="history.length===100">仅显示最近 100 条。</p>
 </template>
</div>
</template>
<style scoped>
.title-attachment{display:grid;grid-template-columns:minmax(0,1fr);gap:7px;margin-top:10px}
.title-attachment button{font-size:13px;line-height:1.5}
.title-attachment .entry{background:#f1faf8;color:#0a6c64;border-color:#b5d9d4;font-weight:600}
</style>
