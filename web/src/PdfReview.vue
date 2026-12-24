<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,computed} from 'vue';
import PdfView from './PdfView.vue';
const props=defineProps<{id:string,api:(path:string,data?:any)=>Promise<any>}>();
const reader=ref<InstanceType<typeof PdfView>>();
function locate(row:any){
 selected.value=row.id;reply.value='';
 reader.value?.goToPage(row.page)
}
const rows=ref<any[]>([]),canWrite=ref(false),error=ref(''),marking=ref(false),point=ref<any>(null),text=ref(''),selected=ref(''),reply=ref(''),pending=ref(false);let active=true;
const markers=computed(()=>rows.value.map((r,i)=>({...r,number:i+1})));
const chosen=computed(()=>rows.value.find(r=>r.id===selected.value));
async function load(){try{const data=await props.api(`files/${props.id}/comments`);if(active){rows.value=data.items;canWrite.value=data.can_write}}catch(e:any){if(active){rows.value=[];canWrite.value=false;error.value=e.message}}}
async function save(){if(pending.value||!point.value)return;pending.value=true;error.value='';try{const row=await props.api(`files/${props.id}/comments`,{...point.value,text:text.value});if(active){point.value=null;text.value='';marking.value=false;selected.value=row.id;await load()}}catch(e:any){if(active)error.value=e.message}finally{if(active)pending.value=false}}
async function event(action:string){if(pending.value||!chosen.value)return;pending.value=true;error.value='';try{await props.api('drawing-comments/'+chosen.value.id,{action,text:reply.value,version:chosen.value.version});if(active){reply.value='';await load()}}catch(e:any){if(active)error.value=e.message}finally{if(active)pending.value=false}}
onMounted(load);onBeforeUnmount(()=>{active=false});
</script>
<template><div class="pdf-review"><PdfView ref="reader" :id="id" :api="api" :markers="markers" :marking="marking" @point="point=$event" @marker="selected=$event"/><section class="drawing-discussion"><div class="action-row"><h3>此版本图面批注</h3><button :disabled="pending" @click="load">刷新</button><button v-if="canWrite" :disabled="pending" @click="marking=!marking;point=null">{{marking?'取消标记':'＋ 在图面标记'}}</button></div><p v-if="error" class="error">{{error}}</p><p v-if="marking" class="notice">点击图面中的问题位置，再填写批注。批注独立保存，原件保持不变。</p><form v-if="point" @submit.prevent="save"><p>第 {{point.page}} 页</p><textarea v-model="text" maxlength="2000" required :disabled="pending" placeholder="描述需要核对的问题"></textarea><button :disabled="pending" class="primary">保存批注</button></form><p v-if="!rows.length" class="muted">此附件版本暂无批注。批注不会自动继承到新版本。</p><div class="comment-list"><button v-for="(row,i) in rows" :class="{selected:row.id===selected}" @click="locate(row)">{{i+1}} · 第 {{row.page}} 页 · {{row.state==='RESOLVED'?'已处理':'待处理'}} · {{row.text}}</button></div><article v-if="chosen" class="comment-thread"><strong>{{chosen.author}} · {{chosen.created_at}}</strong><p>{{chosen.text}}</p><div v-for="entry in chosen.events"><small>{{entry.author}} · {{entry.action==='REPLY'?'回复':entry.action==='RESOLVE'?'标记已处理':'重新打开'}} · {{entry.created_at}}</small><p>{{entry.text}}</p></div><form v-if="canWrite" @submit.prevent="event('REPLY')"><textarea v-model="reply" maxlength="2000" required :disabled="pending" placeholder="回复或填写处理依据"></textarea><button :disabled="pending||!reply.trim()">回复</button><button v-if="chosen.can_resolve" type="button" :disabled="pending||!reply.trim()" @click="event(chosen.state==='OPEN'?'RESOLVE':'REOPEN')">{{chosen.state==='OPEN'?'记录处理结果':'重新打开问题'}}</button></form></article></section></div></template>
