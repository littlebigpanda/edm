<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{data:any;api:any}>();
const emit=defineEmits(['refresh']);
const plan=ref<any>(null),reason=ref(''),busy=ref(false),error=ref(''),queued=ref(0);
const states:Record<string,string>={READY:'可检索',PENDING:'等待索引',PROCESSING:'提取中',FAILED:'提取失败',
 NO_TEXT:'未提取到文字',LIMIT:'超出限额',ENCRYPTED:'已加密',UNSUPPORTED:'结构或编码不支持'};
let epoch=0,active=true;
function reset(){epoch++;reason.value='';plan.value=null;error.value='';busy.value=false;queued.value=0}
async function retry(confirm=false){
 if(!active||busy.value||!props.data.stopped||!props.api)return;
 if(confirm&&(!plan.value||!reason.value.trim()))return;
 const ticket=++epoch;busy.value=true;error.value='';
 try{
  const payload=confirm?{operation:'confirm',token:plan.value.token,reason:reason.value.trim()}:{operation:'preview'};
  const reply=await props.api('operations/index-retry',payload);
  if(!active||ticket!==epoch)return;
  if(confirm){
   if(reply.queued!==plan.value.count)throw Error('提交结果需要重新核对，请刷新状态。');
   queued.value=reply.queued;plan.value=null;reason.value='';
  }else{
   if(!Number.isInteger(reply.count)||reply.count<=0||reply.count>props.data.retry_limit||!reply.token)throw Error('重试范围已变化，请刷新状态。');
   plan.value=reply
  }
 }catch(e:any){if(active&&ticket===epoch){plan.value=null;reason.value='';error.value=e.message}}
 finally{if(active&&ticket===epoch)busy.value=false}
}
watch(()=>props.data,reset,{flush:'sync'});
onBeforeUnmount(()=>{active=false;reset()});
</script>
<template>
 <section class="panel text-health">
  <div class="text-heading"><h2>正文索引</h2><span>全部版本 · {{data.total}} 份附件 · {{data.searchable_units}} 处可检索文字</span></div>
  <div class="text-counts">
   <div v-for="(title,k) in states" :key="k" :class="{problem:k==='FAILED'&&data.counts[k]}">
    <strong>{{data.counts[k]||0}}</strong>{{title}}
   </div>
  </div>
  <p>已安排重试 {{data.waiting_retry}} 份 · 停止重试 {{data.stopped}} 份 · 处理超时 {{data.expired}} 份 · 部分内容跳过 {{data.with_omissions}} 份</p>
  <p class="muted">统计支持正文检索的附件，包含历史版本。跳过公式或隐藏幻灯片的附件仍可能有可检索文字。</p>
  <button v-if="api&&data.stopped&&!plan&&!queued" :disabled="busy" @click="retry()">核对失败项</button>
  <form class="retry-plan" v-if="plan" @submit.prevent="retry(true)">
   <p>已选最早停止重试的 {{plan.count}} 份附件。确认后由本地预览服务重新提取，原件和已有业务版本保持不变。核对结果 15 分钟内有效。</p>
   <label>重试原因<input v-model="reason" :disabled="busy" maxlength="300" required></label>
   <div class="action-row">
    <button class="primary" :disabled="busy||!reason.trim()">确认重新排队</button>
    <button type="button" :disabled="busy" @click="reset">取消</button>
   </div>
  </form>
  <p v-if="error" class="error" role="alert">{{error}}</p>
  <p v-if="queued" class="notice" role="status">已安排 {{queued}} 份附件重新提取，以上为提交前统计。<button @click="emit('refresh')">刷新状态</button></p>
 </section>
</template>
<style scoped>
.text-health{padding:18px 20px;margin:18px 0;overflow-wrap:anywhere}
.text-heading{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:13px;color:#526e7c}
.text-heading h2{font-size:18px;color:#214453;margin:0}
.text-counts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(108px,100%),1fr));gap:10px;margin:14px 0}
.text-counts>div{padding:10px 12px;background:#f1f6f8;color:#43646f;font-size:12px;border-radius:6px}
.text-counts .problem{background:#fff0dd;color:#913418}
.text-counts strong{font-size:21px;display:block}
.text-health p{margin:10px 0 0}
.text-health>button{margin-top:12px}
.retry-plan{padding:12px 14px;background:#f5f8f9;border-radius:7px;margin-top:12px}
.retry-plan label{margin:10px 0}
</style>
