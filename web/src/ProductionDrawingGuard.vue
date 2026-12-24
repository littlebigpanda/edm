<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,production:boolean,documentId:string,iterationId:string,fixed?:boolean,context?:{attachment:string,baseline?:string,rework?:string,cad_task?:string}}>();
const emit=defineEmits(['refresh','invalid']);
const status=ref('checking'),message=ref(''),latest=ref('');
const visible=computed(()=>!props.production||status.value==='current');
const contextKey=computed(()=>new URLSearchParams(props.context||{}).toString());
let active=true,loading=false,generation=0,timer:ReturnType<typeof setInterval>|undefined,controller:AbortController|null=null;
let deadline:ReturnType<typeof setTimeout>|undefined;
function invalidate(){generation++;controller?.abort();if(deadline)clearTimeout(deadline);loading=false;status.value='checking';message.value='';latest.value=''}
async function check(){
 if(!active||!props.production||loading||document.visibilityState==='hidden')return;
 if(!props.documentId||!props.iterationId){status.value='blocked';message.value='未能确认当前正式图纸，请刷新后重试';return}
 if(props.fixed&&(!props.context?.attachment||!props.context?.baseline)){status.value='blocked';message.value='未能确认固定配套图，请重新打开批次';emit('invalid');return}
 loading=true;const ticket=++generation;controller=new AbortController();const signal=controller.signal;
 deadline=setTimeout(()=>{if(active&&ticket===generation){generation++;controller?.abort();loading=false;status.value='blocked';message.value='版本核对超时，已停止显示图纸，请重新核对';emit('invalid')}},10000);
 try{const reply=await props.api('documents/'+encodeURIComponent(props.documentId)+'/current-drawing'+(contextKey.value?'?'+contextKey.value:''),undefined,undefined,signal);
  if(!active||ticket!==generation)return;
  latest.value=reply.revision||'';
  if(reply.document_id!==props.documentId||!reply.available){status.value='blocked';message.value='此图纸暂无可用的正式版，已停止显示'}
  else if(!reply.preview_allowed){status.value='blocked';message.value='当前账号已无图纸预览权限，已停止显示'}
  else if(reply.iteration_id!==props.iterationId){status.value='outdated';message.value=props.fixed?'此批次固定图纸已与当前正式版不一致，请文控确认配套版本':'当前图纸已被新版替代，已停止显示旧版'}
  else if(props.context&&(!reply.context||Object.keys(reply.context).length!==Object.keys(props.context).length||Object.entries(props.context).some(([key,value])=>reply.context[key]!==value))){status.value='blocked';message.value='未能确认此文件的配套或核验状态，已停止显示'}
  else{status.value='current';message.value=''}
  if(status.value!=='current')emit('invalid');
 }catch(e:any){if(active&&ticket===generation){status.value='blocked';message.value='暂时无法核对正式版或访问权限，已停止显示，请重试';emit('invalid')}}
 finally{if(ticket===generation){if(deadline)clearTimeout(deadline);loading=false}}
}
function wake(){invalidate();if(props.production)emit('invalid');if(document.visibilityState!=='hidden')void check()}
watch(()=>[props.production,props.documentId,props.iterationId,contextKey.value],wake);
onMounted(()=>{void check();timer=setInterval(check,15000);document.addEventListener('visibilitychange',wake);window.addEventListener('focus',wake);window.addEventListener('online',wake)});
onBeforeUnmount(()=>{active=false;invalidate();if(timer)clearInterval(timer);document.removeEventListener('visibilitychange',wake);window.removeEventListener('focus',wake);window.removeEventListener('online',wake)});
</script>
<template>
<template v-if="visible"><p v-if="production" class="notice production-current">生产查阅：仅当前正式发布版 · 修订 {{latest}}<span>页面定期复核版本；下载时再次校验。</span></p><slot/></template>
<section v-else class="panel production-stop" role="status"><h3>{{status==='checking'?'正在核对当前正式版':'已停止显示图纸'}}</h3><p>{{status==='checking'?'核对通过后显示生产可用图纸。':message}}</p><p v-if="latest&&status==='outdated'">当前正式修订：{{latest}}</p><div v-if="status!=='checking'" class="actions"><button @click="wake">重新核对</button><button v-if="!fixed&&status==='outdated'" class="primary" @click="emit('refresh')">打开当前正式版</button></div><p v-if="fixed&&status!=='checking'" class="muted">固定批次资料不会自动替换为另一版图纸。</p></section>
</template>
<style scoped>
.production-current{display:flex;gap:8px 16px;flex-wrap:wrap;font-size:13px;color:#176350}
.production-current span{color:var(--text-muted,#506b76);font-size:13px}
.production-stop.panel{border-left:4px solid #b45309;max-width:1000px;padding:20px;margin:12px 0}
.production-stop h3{font-size:18px;margin-bottom:8px}
.production-stop p{line-height:1.65}
.production-stop .actions{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
</style>
