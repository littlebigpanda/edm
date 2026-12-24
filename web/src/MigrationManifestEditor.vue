<script setup lang="ts">
import {ref,computed,watch} from 'vue';
const props=defineProps<{rows:any[];boot:any;disabled?:boolean;preview?:any}>();
const emit=defineEmits<{change:[rows:any[]]}>();
const page=ref(1),selected=ref(0),pageSize=25;
const pages=computed(()=>Math.max(1,Math.ceil(props.rows.length/pageSize)));
const visible=computed(()=>props.rows.slice((page.value-1)*pageSize,page.value*pageSize));
const detail=computed(()=>props.rows[selected.value]);
const template=computed(()=>(props.boot.attribute_templates||[]).find((entry:any)=>entry.category===detail.value?.category)||(props.boot.attribute_templates||[]).find((entry:any)=>entry.id==='general-v1'));
watch(()=>props.rows.length,()=>{page.value=Math.min(page.value,pages.value);selected.value=Math.min(selected.value,Math.max(0,props.rows.length-1))});
function change(index:number,key:string,value:any){if(props.disabled)return;const rows=JSON.parse(JSON.stringify(props.rows));rows[index][key]=value;emit('change',rows)}
function fileChange(index:number,key:string,value:any){if(props.disabled)return;const files=JSON.parse(JSON.stringify(detail.value.files));files[index][key]=value;change(selected.value,'files',files)}
function attribute(key:string,value:any){change(selected.value,'attributes',{...detail.value.attributes,[key]:value})}
function remove(index:number){if(props.disabled)return;emit('change',props.rows.filter((_,position)=>position!==index))}
function rowError(index:number){return props.preview?.items?.find((entry:any)=>entry.position===index+1)?.error||''}
const value=(event:Event)=>(event.target as HTMLInputElement).value;
</script>
<template><section class="migration-editor" v-if="rows.length">
 <div class="editor-heading"><h3>核对 {{rows.length}} 份资料</h3><span>文件名与相对路径保留；图号留空时按现有规则分配。</span></div>
 <div class="editor-table"><table><thead><tr><th>行</th><th>原图号</th><th>资料名称</th><th>分类</th><th>附件</th><th>核对</th></tr></thead><tbody>
  <tr v-for="(row,index) in visible" :key="(page-1)*pageSize+index" :class="{chosen:selected===(page-1)*pageSize+index}">
   <td>{{(page-1)*pageSize+index+1}}<small v-if="row.workbook_origin">{{row.workbook_origin.sheet}} · 原表第 {{row.workbook_origin.row}} 行</small></td>
   <td><input aria-label="原图号" :value="row.code" :disabled="disabled" maxlength="100" placeholder="留空自动分配" @input="change((page-1)*pageSize+index,'code',value($event))"></td>
   <td><input aria-label="资料名称" :value="row.title" :disabled="disabled" maxlength="200" @input="change((page-1)*pageSize+index,'title',value($event))"><small>{{row.source_path}}</small><p v-if="rowError((page-1)*pageSize+index)" class="error">{{rowError((page-1)*pageSize+index)}}</p></td>
   <td><input aria-label="资料分类" :value="row.category" :disabled="disabled" maxlength="80" list="migration-categories" @change="change((page-1)*pageSize+index,'category',value($event))"></td>
   <td>{{row.files.length}}</td><td><button :disabled="disabled" @click="selected=(page-1)*pageSize+index">详细核对</button><button :disabled="disabled" @click="remove((page-1)*pageSize+index)">移出本清单</button></td>
  </tr>
 </tbody></table></div>
 <datalist id="migration-categories"><option v-for="entry in boot.attribute_templates||[]" :value="entry.category"/></datalist>
 <div class="editor-pagination"><button :disabled="disabled||page===1" @click="page--">上一页</button><span>{{page}} / {{pages}}</span><button :disabled="disabled||page===pages" @click="page++">下一页</button></div>
 <section class="row-detail" v-if="detail"><h3>第 {{selected+1}} 行 · {{detail.title||'未填写名称'}}</h3>
  <div class="editor-fields">
   <label>目标资料区<select :value="detail.scope_id" :disabled="disabled" @change="change(selected,'scope_id',Number(value($event)))"><option v-for="scope in boot.scopes||[]" :value="scope.id">{{scope.name}}</option></select></label>
   <label>编号命名空间<input :value="detail.namespace||'LEGACY'" :disabled="disabled" maxlength="40" @input="change(selected,'namespace',value($event))"></label>
   <label>旧编号<input :value="detail.legacy_code??detail.code" :disabled="disabled" maxlength="100" @input="change(selected,'legacy_code',value($event))"></label>
   <label>来源版本声明<input :value="detail.source_revision" :disabled="disabled" maxlength="80" @input="change(selected,'source_revision',value($event))"></label>
   <label>来源时间声明<input :value="detail.source_modified" :disabled="disabled" maxlength="80" placeholder="保留原记录，不作为发布时间" @input="change(selected,'source_modified',value($event))"></label>
  </div>
  <p class="muted">逐份确认哪些附件是配套 PDF / STEP，并填写与原件及配置的核验说明。按名称分组只提供整理建议。</p>
  <div class="editor-table"><table><thead><tr><th>原相对路径</th><th>用途</th><th>配套核验说明</th></tr></thead><tbody><tr v-for="(file,index) in detail.files" :key="file.path">
   <td class="original-path">{{file.path}}<small>{{file.size}} 字节</small></td>
   <td><select aria-label="附件用途" :value="file.role||'native'" :disabled="disabled" @change="fileChange(index,'role',value($event))"><option value="native">原件</option><option value="pdf">配套 PDF</option><option value="step">配套 STEP</option><option value="reference">参考附件</option></select></td>
   <td><input aria-label="配套核验说明" :value="file.pairing_note" :disabled="disabled" maxlength="300" @input="fileChange(index,'pairing_note',value($event))"></td>
  </tr></tbody></table></div>
  <div class="editor-fields" v-if="template"><label v-for="field in template.fields" :key="field.key">{{field.label}}{{field.required?' *':''}}
   <select v-if="field.type==='choice'||field.type==='boolean'" :value="detail.attributes?.[field.key]??''" :disabled="disabled" @change="attribute(field.key,field.type==='boolean'&&value($event)!==''?value($event)==='true':value($event))"><option value="">请选择</option><template v-if="field.type==='boolean'"><option value="true">是</option><option value="false">否</option></template><option v-else v-for="choice in field.choices" :value="choice">{{choice}}</option></select>
   <input v-else :type="field.type==='decimal'?'number':field.type==='date'?'date':'text'" :value="detail.attributes?.[field.key]??''" :disabled="disabled" :step="field.type==='decimal'?'any':undefined" :min="field.min" :max="field.max" :maxlength="field.max_length" @input="attribute(field.key,value($event))">
  </label></div>
  <button v-if="Object.keys(detail.attributes||{}).some(key=>!template?.fields.some((field:any)=>field.key===key))" :disabled="disabled" @click="change(selected,'attributes',Object.fromEntries(Object.entries(detail.attributes||{}).filter(([key])=>template?.fields.some((field:any)=>field.key===key))))">清除不属于当前模板的属性</button>
 </section>
</section></template>
<style scoped>
.migration-editor{margin:18px 0;border:1px solid #dbe3eb;border-radius:10px;overflow:hidden;background:#fff}.editor-heading,.editor-pagination,.row-detail{padding:16px}.editor-heading h3,.row-detail h3{margin:0 0 10px}.editor-heading span{color:#586779}.editor-table{overflow:auto;max-width:100%}.editor-table table{min-width:760px;width:100%;border-collapse:collapse}.editor-table td,.editor-table th{padding:10px;vertical-align:top}.editor-table input,.editor-table select{width:100%;min-width:120px;box-sizing:border-box}.editor-table small{display:block;color:#637286;overflow-wrap:anywhere}.editor-table button{white-space:nowrap;margin:0 6px 6px 0}.chosen{background:#f1f7ff}.editor-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin:14px 0}.editor-fields label{display:flex;flex-direction:column;gap:6px}.editor-fields input,.editor-fields select{width:100%;min-width:0;box-sizing:border-box}.original-path{overflow-wrap:anywhere;max-width:360px}.editor-pagination{display:flex;gap:14px;align-items:center}.row-detail{border-top:1px solid #dbe3eb;background:#f8fafc}.error{max-width:360px;white-space:normal;overflow-wrap:anywhere}
</style>
