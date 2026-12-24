<script setup lang="ts">
import {ref,onBeforeUnmount,watch} from 'vue';

const props=defineProps<{api:any; row:any; version:number}>();
const expanded=ref(false), pending=ref(false), result=ref<any>(null), error=ref('');
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
let active=true,generation=0;
function clear(){generation++;result.value=null;error.value='';pending.value=false}
async function read(page=1){
 if(!active||!expanded.value||pending.value)return;
 clear();pending.value=true;
 const ticket=generation,id=props.row.id;
 try{
  const record=await props.api('engineering/distributions/'+id+'/copies?page='+page);
  if(!active||ticket!==generation||id!==props.row.id)return;
  if(record.distribution_id!==id)throw Error('返回记录不属于当前分发单，请刷新');
  result.value=record;
 }catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)pending.value=false}
}
function toggle(){
 expanded.value=!expanded.value;clear();
 if(expanded.value)void read();
}
watch(()=>props.version,()=>{if(expanded.value){clear();void read()}});
watch(()=>[props.row.id,props.row.available,props.row.issuer,props.row.effective_status],()=>{expanded.value=false;clear()});
onBeforeUnmount(()=>{active=false;clear()});
</script>
<template>
 <section class="controlled-list">
  <button :aria-expanded="expanded" @click="toggle">{{expanded?'收起':'查看'}}受控 PDF 记录 · {{result?.total??row.copy_count??0}}</button>
  <div v-if="expanded" class="records">
   <p v-if="pending" role="status">正在核对副本记录…</p>
   <p v-if="error" role="alert" class="error">{{error}}</p>
   <template v-if="result">
    <div class="toolbar">
     <strong>{{result.scope==='all'?'本单全部接收人':'本人的受控副本'}} · {{result.total}} 份</strong>
     <button @click="read(result.page)">刷新记录</button>
    </div>
    <p class="muted">下载请求仅表示系统开始交付文件，无法确认保存或出纸。编号纸本在纸本台账中单独管理。</p>
    <div class="item" v-for="copy in result.items" :key="copy.id">
     <div><strong>{{copy.holder}} · {{copy.purpose==='PRINT'?'打印用 PDF':'查阅用 PDF'}}</strong>
      <small>生成于 {{date(copy.created_at)}} · {{copy.download_requests?'已请求下载 '+copy.download_requests+' 次':'尚无下载记录'}}</small>
      <small v-if="copy.last_request">最近一次下载请求 {{date(copy.last_request)}}</small>
      <small>核验编号 {{copy.id}}</small>
     </div>
     <div class="actions">
      <a class="button" :href="'/?verify='+copy.id" target="_blank" rel="noopener">核验副本</a>
      <a v-if="copy.can_download&&row.available" class="button" :href="'/api/engineering/copies/'+copy.id+'/file'" download>下载此副本</a>
     </div>
    </div>
    <div v-if="result.pages>1" class="actions">
     <button :disabled="result.page<=1" @click="read(result.page-1)">上一页</button>
     <span>{{result.page}} / {{result.pages}} 页</span>
     <button :disabled="result.page>=result.pages" @click="read(result.page+1)">下一页</button>
    </div>
   </template>
  </div>
 </section>
</template>
<style scoped>
.controlled-list{margin:10px 0}
.records{margin-top:10px;background:#f5f8fa;border-radius:7px;padding:12px 15px;overflow-wrap:anywhere}
.toolbar,.item{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}
.item{padding:12px 0;border-top:1px solid #d8e2e7}
.item small{display:block;color:#506975;margin-top:3px;font-size:12px}
.item .actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.records .muted{font-size:13px;line-height:1.6}
</style>
