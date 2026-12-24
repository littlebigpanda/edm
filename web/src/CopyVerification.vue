<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref} from 'vue';
import EdmIcon from './EdmIcon.vue';

const props = defineProps<{api:any; initialId?:string}>();
const emit = defineEmits<{open:[target:{distribution_id:string}], target:[id:string]}>();
const mode=ref<'id'|'serial'>('id'), value=ref(props.initialId||'');
const result=ref<any>(null), error=ref(''), pending=ref(false);
const local=ref(''), match=ref<'checking'|'different'|'same'|'failed'|''>('');
const descriptions:Record<string,[string,string]> = {
 CURRENT:['登记版本与当前正式版一致','请逐项核对手中副本的图号、修订、接收人和页码。'],
 UNSIGNED:['当前正式版，尚未签收','请在分发单核对文件并办理签收。'],
 SUPERSEDED:['已换版，请停用这份副本','请交回旧件，向文控确认换发。下方可另行查阅当前正式图纸。'],
 VOID:['已作废，请停止使用','请交回副本，向文控确认后续安排。'],
 RECALLED:['已发起回收，请停止使用','请核对回收记录，按要求处置已下载和打印的副本。'],
 EXPIRED:['分发已到期，请停止使用','如需继续使用，请联系文控重新分发。'],
 REFERENCE:['历史参考件，禁止用于生产','此件仅供获授权的历史追溯使用。'],
 REGISTERED:['已登记，纸本尚未发放','请由文控核对实物并登记发放。'],
 ISSUED:['已发放，纸本尚未签收','请接收人在分发单内核对纸本编号并签收实物。'],
 RETURNED:['纸本已收回，请停止使用','需要新纸本时请联系文控。'],
 CANCELLED:['编号已取消，请停止使用','请勿使用此编号对应的纸本。'],
 RESTRICTED:['授权已变化，请停止使用','请联系文控核实接收账号和图纸权限。'],
 DISABLED:['纸本管理已关闭','暂时无法确认使用状态，请联系文控。'],
 UNAVAILABLE:['无法核对，请停止使用','请联系文控核实正式依据。']
};
const stages:Record<string,string> = {REGISTERED:'已登记',ISSUED:'已发放',SIGNED:'已签收',RETURNED:'已收回',CANCELLED:'已取消'};
const message=computed(()=>match.value==='different'
 ? ['所选 PDF 与登记副本不同，请停止使用','请核对文件来源。即使版本号相同，文件内容也可能不同。']
 : match.value==='failed'?['未能读取所选 PDF','暂时无法确认文件内容，请重新选择本地副本。']
 : match.value==='checking'?['正在核对文件内容','核对完成前请勿使用所选文件。']
 : descriptions[result.value?.verdict]||descriptions.UNAVAILABLE);
const tone=computed(()=>match.value==='different'?'stop':['failed','checking'].includes(match.value)?'waiting':result.value?.verdict==='CURRENT'?'ok':
 ['REGISTERED','ISSUED','UNSIGNED','DISABLED'].includes(result.value?.verdict)?'waiting':'stop');
const date=(iso:string)=>new Date(iso).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
let alive=true, generation=0, fileGeneration=0, watching=false;
let comparedId='';
let controller:AbortController|undefined, timer:ReturnType<typeof setTimeout>|undefined;
function clearFile(){fileGeneration++;match.value='';local.value='';comparedId=''}
function clear(keepWarning=false){
 generation++;controller?.abort();clearTimeout(timer);pending.value=false;result.value=null;error.value='';
 if(!keepWarning||match.value!=='different')clearFile();
}
function edited(){
 watching=false;clear();emit('target','');
}
function changeMode(){
 value.value='';edited();
}
async function lookup(passive=false){
 if(!alive||!value.value.trim())return;
 if(pending.value&&passive)return;
 const input=value.value.trim(), key=mode.value;
 const previous=passive?result.value?.fingerprint:'';
 if(!passive)clear(true);
 clearTimeout(timer);watching=true;pending.value=true;error.value='';
 const ticket=++generation;
 const current=()=>alive&&ticket===generation&&key===mode.value&&value.value.trim()===input;
 controller=new AbortController();
 const timeout=setTimeout(()=>{
  if(current()){clear();error.value='核验超时，已清除先前结果。请重新核验。'}
 },10000);
 try{
  const reply=await props.api('engineering/distributions/verify',{[key]:input,...(previous?{previous}:{})},undefined,controller.signal);
  if(!current())return;
  if(!reply?.id||!reply.fingerprint||!descriptions[reply.verdict]||
     (key==='serial'?reply.serial!==input.toUpperCase():reply.id.replaceAll('-','')!==input.toLowerCase().replaceAll('-',''))){
   throw Error('核验结果和所选副本不一致，请重新核对');
  }
  if(reply.id!==comparedId||!reply.pdf_sha256)clearFile();
  result.value=reply;
  emit('target',reply.id);
  const remaining=reply.expires?Date.parse(reply.expires)-Date.parse(reply.checked_at):Infinity;
  const delay=reply.state==='ACTIVE'&&remaining>0?Math.min(15000,remaining):15000;
  timer=setTimeout(()=>{if(current()){if(remaining<=15000&&reply.state==='ACTIVE')clear();void lookup(true)}},delay);
 }catch(e:any){
  if(current()){clear();error.value=e.message||'核验未完成，请联系文控。'}
 }finally{clearTimeout(timeout);if(current())pending.value=false}
}
function visibility(){
 if(!watching)return;
 clear(true);if(document.visibilityState!=='hidden')void lookup();
}
function offline(){
 if(watching){clear();error.value='网络已断开。请联网后重新核验。'}
}
async function compareFile(file?:File){
 clearFile();
 if(!file||!result.value?.pdf_sha256)return;
 const ticket=fileGeneration, expected=result.value.pdf_sha256;
 const current=()=>alive&&ticket===fileGeneration&&expected===result.value?.pdf_sha256;
 comparedId=result.value.id;match.value='checking';local.value=file.name;
 try{
  const {sha256}=await import('@noble/hashes/sha2.js');
  const hash=sha256.create(), size=4*1024*1024;
  for(let offset=0;offset<file.size;offset+=size){
   if(!current())return;
   hash.update(new Uint8Array(await file.slice(offset,offset+size).arrayBuffer()));
  }
  const actual=Array.from(hash.digest(),v=>v.toString(16).padStart(2,'0')).join('');
  if(current())match.value=actual===expected?'same':'different';
 }catch{if(current())match.value='failed'}
}
function fileChange(event:Event){
 const input=event.target as HTMLInputElement;
 const file=input.files?.[0];input.value='';if(file)void compareFile(file);
}
onMounted(()=>{
 document.addEventListener('visibilitychange',visibility);
 window.addEventListener('offline',offline);
 window.addEventListener('online',visibility);
 window.addEventListener('pageshow',visibility);
 if(value.value)void lookup();
});
onBeforeUnmount(()=>{
 alive=false;clear();
 document.removeEventListener('visibilitychange',visibility);
 window.removeEventListener('offline',offline);
 window.removeEventListener('online',visibility);
 window.removeEventListener('pageshow',visibility);
});
</script>
<template>
 <section class="verify-area">
  <div class="page-title"><div><h1>副本核验</h1><p>核对受控 PDF 或编号纸本。查询仅限本件接收人和有权文控。</p></div></div>
  <form class="panel verify-form" @submit.prevent="lookup()">
   <label>核验方式<select v-model="mode" @change="changeMode"><option value="id">副本核验编号</option><option value="serial">纸本编号</option></select></label>
   <label>{{mode==='id'?'核验编号':'纸本编号'}}<input v-model="value" maxlength="64" autocomplete="off" spellcheck="false"
    :placeholder="mode==='id'?'输入 PDF 上方的完整核验编号':'输入纸本编号，如 P-001'" @input="edited"></label>
   <button class="primary" :disabled="!value.trim()||pending">{{pending?'核验中…':result?'重新核验':'核验副本'}}</button>
  </form>
  <p v-if="error" class="notice error" role="alert">{{error}} 未确认前请勿使用此副本。</p>
  <article v-if="result" class="panel verify-result" :class="tone">
   <div class="verdict" role="status">
    <span class="status-symbol" aria-hidden="true"><EdmIcon :name="tone==='ok'?'check':tone==='stop'?'close':'updates'"/></span>
    <div><h2>{{message[0]}}</h2><p>{{message[1]}}</p></div>
   </div>
   <dl>
    <div><dt>本件类型</dt><dd>{{result.kind==='paper'?'编号纸本 · '+result.serial:'分发受控 PDF'}}</dd></div>
    <div><dt>本件修订与迭代</dt><dd>{{result.version||'原版本不可查阅'}}</dd></div>
    <div><dt>指定接收账号</dt><dd>{{result.recipient}}{{result.mine?'（本人）':''}}</dd></div>
    <div><dt>{{result.kind==='paper'?'纸本交接':'电子签收'}}</dt><dd>{{result.stage?stages[result.stage]:result.returned?'已确认回收':result.received?'已签收':'未签收'}}</dd></div>
    <div><dt>登记时间</dt><dd>{{date(result.created_at)}}</dd></div>
    <div><dt>分发到期时间</dt><dd>{{result.expires?date(result.expires):'未设置'}}</dd></div>
    <div class="full-id"><dt>核验编号</dt><dd>{{result.id}}</dd></div>
   </dl>
   <div class="verify-current">
    <div><small>当前正式图纸</small><strong v-if="result.current">{{result.current.namespace}} / {{result.current.code}}　{{result.current.version}} · {{result.current.title}}</strong>
     <strong v-else>暂无可查阅的正式版</strong></div>
    <div class="actions">
     <a class="button" v-if="result.current" :href="'/?drawing='+result.current.document_id" target="_blank" rel="noopener">另开当前正式版</a>
     <button @click="emit('open',{distribution_id:result.distribution_id})">查看对应分发单</button>
    </div>
   </div>
   <div v-if="result.pdf_sha256" class="file-verify">
    <strong>比对本地 PDF</strong><p>请选择这份受控 PDF 的原始下载文件。文件只在本机读取，不会上传。</p>
    <label class="button choose-file">选择 PDF<input type="file" accept="application/pdf,.pdf" @change="fileChange"></label>
    <span v-if="match" class="match" :class="match" role="status">{{local}} · {{match==='checking'?'正在计算…':match==='same'?'文件与登记副本一致':match==='different'?'文件不一致':'读取失败，请重试'}}</span>
   </div>
   <p class="verify-checked">北京时间 {{date(result.checked_at)}} 核验 · 页面打开时定期复查</p>
  </article>
  <aside class="verify-help">
   <strong>核验范围</strong>
   <p>核验码对应一份已登记的副本。扫码无法判断纸面有没有被修改或调换，请对照实物和最新正式图。查阅和比对不会代替签收或回收。</p>
   <p>没有核验码的早期文件可使用原下载文件名中的完整副本编号，或在纸本台账查找编号。普通查图二维码只打开当前正式版。</p>
  </aside>
 </section>
</template>
<style scoped>
.verify-area{max-width:935px;margin:0 auto;overflow-wrap:anywhere}
.verify-form{display:grid;grid-template-columns:170px 1fr auto;gap:12px;align-items:end;padding:18px;margin:0 0 16px}
.verify-form label{display:grid;gap:6px;font-weight:500;margin:0;min-width:0}
.verify-form input,.verify-form select,.verify-form button{width:100%;margin:0;min-width:0;min-height:40px}
.verify-form input{font-variant-numeric:tabular-nums}
.verify-result{padding:0;overflow:hidden;--tone:#943220;--wash:#fff0eb}
.verify-result.waiting{--tone:#79440d;--wash:#fff5df}
.verify-result.ok{--tone:#09624c;--wash:#e7f6ef}
.verdict,.verify-current{display:flex;gap:14px;align-items:center;padding:20px 22px;background:var(--wash);color:var(--tone)}
.verdict h2{font-size:21px;font-weight:650;color:inherit;line-height:1.4;margin:0 0 5px}
.verdict p,.file-verify p{font-size:14px;line-height:1.6;margin:0}
.status-symbol{display:grid;place-items:center;flex:none;height:38px;width:38px;background:var(--tone);color:white;border-radius:50%}
.status-symbol svg{width:24px;height:24px}
dl{padding:20px 22px;margin:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
dt,.verify-current small{display:block;font-size:12px;color:#56707a;margin-bottom:5px}
dd,.verify-current strong{font-size:14px;line-height:1.6;margin:0;color:#143843;font-weight:600}
.full-id{grid-column:1/-1}
.full-id dd{font:13px/1.5 Consolas,monospace}
.verify-current{background:#f4f8fa;justify-content:space-between;flex-wrap:wrap;gap:10px}
.actions{display:flex;gap:8px;flex-wrap:wrap}
.file-verify{padding:18px 22px 0}
.file-verify p{color:#506976;margin:5px 0 10px}
.choose-file{display:inline-flex;position:relative;overflow:hidden;align-items:center;margin:0;cursor:pointer}
.choose-file:focus-within{outline:2px solid var(--teal);outline-offset:2px}
.choose-file input{opacity:0;position:absolute;inset:0;cursor:pointer;width:100%;margin:0}
.match{font-size:13px;margin-left:10px}.same{color:#09624c}.different,.failed{color:#a72f24;font-weight:600}
.verify-checked{padding:16px 22px;margin:0;font-size:12px;color:#526e79}
.verify-help{font-size:13px;line-height:1.65;color:#526c77;margin:18px 2px}
.verify-help p{margin:5px 0}
@media(max-width:740px){.verify-form{grid-template-columns:1fr;gap:10px;padding:14px}dl{grid-template-columns:repeat(2,minmax(0,1fr));padding:15px;gap:12px}.verdict,.verify-current{padding:15px}.verdict{align-items:start}.verdict h2{font-size:18px}.file-verify{padding:15px 15px 0}.verify-checked{padding:15px}.status-symbol{height:30px;width:30px}.match{display:block;margin:8px 0}}
</style>
