<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue';
import PdfView from './PdfView.vue';
const props=defineProps<{api:any,issueId:string}>();
const detail=ref<any>(null),ready=ref(false),error=ref('');
let active=true,loading=false,generation=0,timer:ReturnType<typeof setInterval>|undefined,deadline:ReturnType<typeof setTimeout>|undefined,controller:AbortController|null=null;
function invalidate(){generation++;controller?.abort();if(deadline)clearTimeout(deadline);loading=false;ready.value=false}
async function check(){
 if(!active||loading||document.visibilityState==='hidden')return;
 const ticket=++generation;loading=true;controller=new AbortController();
 deadline=setTimeout(()=>{if(active&&ticket===generation){invalidate();error.value='位置核对超时，已停止显示图纸'}},10000);
 try{const value=await props.api('drawing-issues/'+props.issueId+'/placement',undefined,undefined,controller.signal);if(!active||ticket!==generation)return;
  if(value.issue_id!==props.issueId||!value.placement?.can_open||!value.placement?.attachment_id||!value.placement?.page)throw Error('反馈位置无法核对，请重新打开问题');
  detail.value=value;ready.value=true;error.value='';
 }catch(e:any){if(active&&ticket===generation){ready.value=false;detail.value=null;error.value='该反馈位置目前不可查阅，请核对版本或权限'}}
 finally{if(ticket===generation){if(deadline)clearTimeout(deadline);loading=false}}
}
function wake(){invalidate();error.value='';void check()}
watch(()=>props.issueId,()=>{detail.value=null;wake()});
onMounted(()=>{void check();timer=setInterval(check,15000);document.addEventListener('visibilitychange',wake);window.addEventListener('focus',wake);window.addEventListener('online',wake)});
onBeforeUnmount(()=>{active=false;invalidate();detail.value=null;if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',wake);window.removeEventListener('focus',wake);window.removeEventListener('online',wake)});
</script>
<template><section class="issue-placement-view"><template v-if="ready&&detail"><p>反馈原位置：{{detail.placement.path}} · 第 {{detail.placement.page}} 页。定位固定于反馈时的文件，页面定期复核读取权限。</p><PdfView :key="issueId+detail.placement.attachment_id" :id="detail.placement.attachment_id" :url="detail.preview_url" :initial-page="detail.placement.page" :markers="[{...detail.placement,id:issueId,number:1,text:detail.title}]"/></template><div v-else class="notice" role="status"><p>{{error||'正在核对反馈位置与文件权限…'}}</p><button v-if="error" @click="wake">重新核对</button></div></section></template>
