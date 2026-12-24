<script setup lang="ts">
import {ref,watch,onBeforeUnmount,nextTick} from 'vue';
const props=defineProps<{id:string;api:any;initialPosition?:number;iterationId?:string;indexedAt?:string}>();
const emit=defineEmits(['invalid']);
const data=ref<any>(null),error=ref(''),busy=ref(false),page=ref(1),root=ref<HTMLElement>();
let epoch=0;
const states:Record<string,string>={PENDING:'等待后台提取',PROCESSING:'正在提取',FAILED:'提取失败，请联系管理员检查索引',LIMIT:'超过本地解析限额',ENCRYPTED:'文件已加密',UNSUPPORTED:'暂不支持该结构或文本编码',NO_TEXT:'没有可读文字'};
function place(loc:any){
 if(loc.kind==='paragraph')return '正文第 '+loc.paragraph+' 段';
 if(loc.kind==='slide')return '第 '+loc.slide+' 张幻灯片 · 第 '+loc.paragraph+' 段';
 if(loc.kind==='line')return '第 '+loc.line+' 行';
 if(loc.kind==='csv')return '第 '+loc.record+' 条记录 · 第 '+loc.column+' 列（起始行 '+loc.line+'）';
 return loc.sheet+' · '+loc.cell
}
async function load(target:number){
 const ticket=++epoch,id=props.id;data.value=null;error.value='';busy.value=true;
 try{
  const result=await props.api('files/'+id+'/office-preview?page='+target);
  if(ticket!==epoch)return;
  if(result.attachment_id!==id||result.page!==target||!Array.isArray(result.items))throw Error('预览响应无效，请刷新');
  if((props.iterationId&&result.iteration_id!==props.iterationId)||(props.indexedAt&&result.indexed_at!==props.indexedAt)){
   emit('invalid');throw Error('匹配位置已变化，请重新查询')
  }
  data.value=result;page.value=target;
  if(props.initialPosition!==undefined){
   await nextTick();
   if(ticket===epoch)root.value?.querySelector('.matched')?.scrollIntoView({block:'nearest'})
  }
 }catch(e:any){if(ticket===epoch){error.value=e.message;if([401,403,404,409].includes(e.status))emit('invalid')}}
 finally{if(ticket===epoch)busy.value=false}
}
watch(()=>[props.id,props.initialPosition,props.iterationId,props.indexedAt],()=>load(1+Math.floor((props.initialPosition||0)/25)),{immediate:true,flush:'sync'});
onBeforeUnmount(()=>{epoch++;data.value=null});
</script>
<template>
 <section ref="root" class="office-reader">
  <h3>正文只读预览</h3>
  <p class="muted">显示提取的文字，不还原排版或执行公式。尺寸、格式和原始符号请核对原件。</p>
  <p v-if="busy" role="status">正在核对版本与预览权限…</p>
  <p v-if="error" class="error" role="alert">{{error}}</p>
  <template v-if="data">
   <p>{{data.name}} · {{data.total}} 处文字</p>
   <p v-if="data.status!=='READY'">{{states[data.status]||'索引状态待核对'}}</p>
   <p v-if="data.omissions?.formula_cells_skipped">跳过 {{data.omissions.formula_cells_skipped}} 个公式单元格。</p>
   <p v-if="data.omissions?.hidden_slides_skipped">跳过 {{data.omissions.hidden_slides_skipped}} 张隐藏幻灯片。</p>
   <p v-if="data.omissions?.slides_without_text">{{data.omissions.slides_without_text}} 张幻灯片未提取到文字。</p>
   <article v-for="row in data.items" :key="row.position" :class="{matched:row.position===initialPosition}">
    <strong>{{place(row.location)}}</strong><p>{{row.text}}</p>
   </article>
   <div class="pagination" v-if="data.status==='READY'&&data.total>25">
    <button :disabled="busy||page<=1" @click="load(page-1)">上一页</button> 第 {{page}} / {{Math.ceil(data.total/25)}} 页
    <button :disabled="busy||page*25>=data.total" @click="load(page+1)">下一页</button>
   </div>
  </template>
  <button :disabled="busy" @click="load(page)">刷新正文</button>
 </section>
</template>
<style scoped>
.office-reader{padding:16px;overflow-wrap:anywhere}
.office-reader article{border-top:1px solid #d6e1e6;padding:10px;scroll-margin-top:100px}
.office-reader .matched{background:#fff3d6;border-left:3px solid #b87a11}
.office-reader article p{white-space:pre-wrap;margin:5px 0}
.office-reader article strong{color:#436271;font-size:12px}
.office-reader .pagination{margin-block:12px}
</style>
