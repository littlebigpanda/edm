<script setup lang="ts">
import {computed,ref,onBeforeUnmount} from 'vue';
const props=defineProps<{filters:any,boot:any,user:any,busy:boolean,appliedQuery:string,dirty:boolean,download:any}>();
const emit=defineEmits(['query','content']);const downloading=ref(false),error=ref('');let active=true;onBeforeUnmount(()=>{active=false});
const fields=computed(()=>[...new Map((props.boot.attribute_templates||[]).flatMap((template:any)=>template.fields).map((field:any)=>[field.key,field])).values()] as any[]);
const kind=(key:string)=>fields.value.find(row=>row.key===key)?.type||'text';
function add(){if(props.filters.attributes.length<5)props.filters.attributes.push({key:'',op:'eq',value:''})}
const expanded=ref(false);
const terms=computed(()=>{
 const f=props.filters||{},companies=props.boot?.companies||[];
 return [
  f.owner&&['owner','公司 '+(companies.find((c:any)=>String(c.id)===String(f.owner))?.name||f.owner)],
  f.namespace&&['namespace','编号空间 '+f.namespace],f.category&&['category','分类 '+f.category],
  f.format&&['format',f.format.toUpperCase()],f.author&&['author','检入人 '+f.author],
  f.verification&&['verification',({NEW:'正常新建',UNVERIFIED:'待核验来源',VERIFIED:'来源已核验'} as any)[f.verification]],
  f.lock&&f.lock!=='mine'&&['lock',f.lock==='locked'?'正在检出':'检出已过期'],
  f.created_from&&['created_from','建档自 '+f.created_from],f.created_to&&['created_to','建档至 '+f.created_to],
  f.checked_from&&['checked_from','检入自 '+f.checked_from],f.checked_to&&['checked_to','检入至 '+f.checked_to],
  f.released_from&&['released_from','发布自 '+f.released_from],f.released_to&&['released_to','发布至 '+f.released_to],
  f.attributes?.length&&['attributes',f.attributes.length+' 项属性']
 ].filter(Boolean)
});
function apply(){expanded.value=false;emit('query')}
function remove(key:string){props.filters[key]=key==='attributes'?[]:'';emit('query')}
function clear(){
 Object.assign(props.filters,{owner:'',namespace:'',category:'',format:'',verification:'',created_from:'',created_to:'',
  author:'',checked_from:'',checked_to:'',released_from:'',released_to:'',lock:props.filters.lock==='mine'?'mine':'',attributes:[]});
 apply()
}
async function exportList(){if(downloading.value||props.busy||props.dirty||!props.appliedQuery)return;const query=props.appliedQuery,owner=JSON.stringify([props.user.id,props.user.role,props.user.actions]);const current=()=>active&&!props.dirty&&query===props.appliedQuery&&owner===JSON.stringify([props.user.id,props.user.role,props.user.actions]);downloading.value=true;error.value='';try{await props.download('documents/export?'+query,'EDM-document-metadata.csv',undefined,current)}catch(e:any){if(current())error.value=e.message}finally{if(active)downloading.value=false}}
</script>
<template>
 <div class="document-search-tools">
  <div class="search-options">
   <button type="button" class="expand" :aria-expanded="expanded" @click="expanded=!expanded">
    高级检索<span v-if="terms.length"> ({{terms.length}})</span><span aria-hidden="true">{{expanded?'▴':'▾'}}</span>
   </button>
   <button type="button" v-for="[key,label] in terms" :key="key" class="term" :disabled="busy||downloading"
           :aria-label="'移除条件 '+label" @click="remove(key)">{{label}} ×</button>
   <span v-if="dirty&&!busy&&appliedQuery" class="dirty" role="status">条件已更改，查询后更新结果</span>
   <span class="spacer"/>
   <button v-if="(user.actions||[]).includes('preview')" type="button" :disabled="busy||downloading||dirty||!appliedQuery" @click="emit('content')">在结果中搜正文</button>
   <button v-if="(user.actions||[]).includes('download')" type="button" class="csv-export"
    :disabled="busy||downloading||dirty||!appliedQuery" title="导出全部匹配记录，最多 5000 份。逐份核对下载权限，清单不含文件字节。"
    @click="exportList">{{downloading?'正在生成…':'导出 CSV'}}</button>
  </div>
  <p v-if="error" class="error" role="alert">{{error}}</p>
  <form v-if="expanded" @submit.prevent="apply">
   <fieldset :disabled="busy||downloading">
    <div class="advanced-grid">
     <label>归属公司<select v-model="filters.owner"><option value="">全部已授权归属</option><option v-for="company in boot.companies" :key="company.id" :value="company.id">{{company.name}}</option></select></label>
     <label>编号空间<input v-model.trim="filters.namespace" maxlength="40" placeholder="例如 RT"></label>
     <label>分类<input v-model="filters.category" list="document-query-categories" maxlength="80" placeholder="选择或填写分类"><datalist id="document-query-categories"><option v-for="template in boot.attribute_templates" :key="template.id" :value="template.category"/></datalist></label>
     <label>附件格式<select v-model="filters.format"><option value="">全部格式</option><option v-for="format in ['pdf','step','stp','dxf','dwg','sldprt','sldasm','slddrw','dwt','drwdot','prtdot','slddrt','zip','glb','txt','doc','docx','xls','xlsx','ppt','pptx','csv','jpg','jpeg','png','tif','tiff','bmp','webp']" :key="format" :value="format">{{format.toUpperCase()}}</option></select></label>
     <label>检入人<input v-model.trim="filters.author" maxlength="150" placeholder="姓名或账号"></label>
     <label>检入起始日期<input v-model="filters.checked_from" type="date"></label>
     <label>检入结束日期<input v-model="filters.checked_to" type="date"></label>
     <label v-if="user.role!=='production'&&filters.basis!=='released'">检出情况<select v-model="filters.lock" @change="filters.lock==='mine'&&(filters.personal='')"><option value="">全部</option><option value="mine">我的有效检出</option><option value="locked">正在检出</option><option value="expired">检出已过期</option></select></label>
     <label>来源核验<select v-model="filters.verification"><option value="">全部状态</option><option value="NEW">正常新建</option><option value="UNVERIFIED">历史来源待核验</option><option value="VERIFIED">历史来源已核验</option></select></label>
     <label>建档起始日期<input v-model="filters.created_from" type="date"></label>
     <label>建档结束日期<input v-model="filters.created_to" type="date"></label>
     <template v-if="filters.basis==='released'">
      <label>发布起始日期<input v-model="filters.released_from" type="date"></label>
      <label>发布结束日期<input v-model="filters.released_to" type="date"></label>
     </template>
    </div>
    <h4 v-if="filters.attributes.length">技术属性条件（同时满足，最多 5 项）</h4>
    <datalist id="document-query-fields"><option v-for="field in fields" :key="field.key" :value="field.key">{{field.label}}</option></datalist><div v-for="(row,index) in filters.attributes" :key="index" class="engineering-row"><label>字段标识<input v-model="row.key" list="document-query-fields" maxlength="100" placeholder="material 等，也可填历史模板键" @change="row.value=''"/></label><label>比较<select v-model="row.op"><option value="eq">精确值相同</option><option value="contains">文本包含</option><option value="number_eq">数值等于</option><option value="gte">数值不小于</option><option value="lte">数值不大于</option></select></label><label>值<select v-if="kind(row.key)==='boolean'" v-model="row.value"><option value="">请选择</option><option :value="true">是</option><option :value="false">否</option></select><input v-else v-model="row.value" :type="kind(row.key)==='date'?'date':'text'" maxlength="100" placeholder="不自动换算单位"></label><button type="button" @click="filters.attributes.splice(index,1)">移除条件</button></div>
    <p class="muted">检入人、检入日期、附件格式和属性均针对所选版本。日期按北京时间计算。<span v-if="filters.basis!=='released'">综合检索也会查找有权读取的历史文件名。</span></p>
    <div class="action-row">
     <button type="button" :disabled="filters.attributes.length>=5" @click="add">＋ 属性条件</button>
     <button type="button" @click="clear">清除高级条件</button><span class="spacer"/>
     <button type="submit" class="primary">应用高级条件</button>
    </div>
   </fieldset>
  </form>
 </div>
</template>
<style scoped>
.library-query .document-search-tools{padding:0;border:0}
.search-options{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:6px 0 0}
.search-options button{border:0;font-size:13px;padding:5px 8px;font-weight:500;color:#136d68;background:transparent}
.search-options button:hover,.search-options button[aria-expanded=true]{background:#edf6f5}
.search-options .term{background:#ecf2f5;color:#385864;font-size:12px;max-width:100%;overflow-wrap:anywhere}
.search-options .dirty{font-size:12px;color:#97540e}
fieldset{min-width:0;border:0;border-top:1px solid #e1eaee;margin:8px 0 0;padding:16px 0 6px}
.advanced-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(198px,100%),1fr));gap:12px}
label{min-width:0;margin:0;gap:5px;color:#4c6470}
input,select{width:100%;height:38px;padding:5px 9px}
.engineering-row{display:grid;grid-template-columns:1fr 1fr 1fr auto;align-items:end;gap:10px;margin:12px 0}
.engineering-row button{height:38px}
p{margin:12px 0}
@media(max-width:640px){.engineering-row{grid-template-columns:repeat(2,minmax(0,1fr))}.action-row{gap:6px}.action-row button{padding:7px 10px}.action-row .spacer{display:none}.search-options .dirty{order:5;flex:1 0 100%;padding-left:8px}}
</style>
