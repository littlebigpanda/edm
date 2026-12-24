<script setup lang="ts">
import {computed} from 'vue';
import {labels} from './title_fields';
const props=defineProps<{data:any;busy:boolean}>();
const emit=defineEmits(['filter','download']);
const summary=computed(()=>props.data.quality.total);
const fields=computed<any[]>(()=>Object.values(summary.value.fields));
const coverage=(row:any)=>row.required?(100*row.detected/row.required).toFixed(1)+'%':'—';
</script>
<template>
 <details class="panel read-quality">
  <summary>识别质量 · 必填项非空率 {{coverage(summary)}} · 已逐页核实 {{summary.checked}} 页 · 有修正 {{summary.changed}} 页</summary>
  <div class="explain">
   <span>按当前一轮已识别的 {{summary.pages}} 页计算。待处理 {{data.pending}} 页，失败 {{data.counts.failed}} 页，待选栏 {{data.quality.pending_panels||0}} 页，均不计入非空率。原读数是否非空不能说明读值是否正确。</span>
   <button v-if="data.can_export" :disabled="busy" @click="emit('download')">导出识别统计 CSV</button>
  </div>
  <div class="cards">
   <article v-for="(group,i) in data.quality.groups" :key="i">
    <small>{{group.kind}}{{group.vendor?' · '+group.vendor:''}}</small>
    <strong>{{group.name?group.name+' v'+group.version:'自动或自定框位'}} · {{group.pages}} 页</strong>
    <p>必填读到 {{group.detected}} / {{group.required}} 项 · {{coverage(group)}}</p>
    <p>已逐页核实 {{group.checked}} 页 · 有修正 {{group.changed}} 页 · 仍缺 {{group.remaining}} 项</p>
   </article>
  </div>
  <p>点带下划线的数量，在逐页清单查看对应的原件。人工修正统计当前值相对机器原读数的净变化，含选填字段。</p>
  <div class="sheet-table">
   <table>
    <thead><tr><th>字段</th><th>必填读到</th><th>原读数空缺</th><th>当前仍缺</th><th>人工修正</th><th>补录 / 改值 / 清空</th></tr></thead>
    <tbody>
     <tr v-for="field in fields" :key="field.key">
      <th>{{labels[field.key]}}</th><td>{{field.required?field.detected+' / '+field.required:'选填'}}</td>
      <td><button v-if="field.required>field.detected" :disabled="busy" :aria-label="labels[field.key]+'原读数空缺 '+(field.required-field.detected)+' 页'" @click="emit('filter',field.key,'blank')">{{field.required-field.detected}}</button><span v-else>0</span></td>
      <td><button v-if="field.remaining" :disabled="busy" :aria-label="labels[field.key]+'当前仍缺 '+field.remaining+' 页'" @click="emit('filter',field.key,'remaining')">{{field.remaining}}</button><span v-else>0</span></td>
      <td><button v-if="field.fixed" :disabled="busy" :aria-label="labels[field.key]+'人工修正 '+field.fixed+' 页'" @click="emit('filter',field.key,'fixed')">{{field.fixed}}</button><span v-else>0</span></td>
      <td>{{field.filled}} / {{field.replaced}} / {{field.cleared}}</td>
     </tr>
    </tbody>
   </table>
  </div>
 </details>
</template>
<style scoped>
.read-quality{font-size:13px;min-width:0;color:#224350}
.read-quality summary{color:#075e55;font-weight:600;cursor:pointer}
.explain{display:flex;align-items:center;gap:10px;flex-wrap:wrap;justify-content:space-between;padding:9px 0}
.explain span{flex:1 1 280px;line-height:1.7;color:#526a76}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:8px;max-height:275px;overflow:auto}
.cards article{background:#eff6f6;padding:10px 13px;border-radius:7px;min-width:0}
.cards strong{display:block;color:#0a655a;font-size:14px;margin:5px 0}
.read-quality p{font-size:13px;margin:8px 0;color:#496573;line-height:1.6}.cards p{margin:2px 0}
.sheet-table{max-width:100%;overflow-x:auto}
.sheet-table table{width:100%;min-width:590px;font-size:13px;border-collapse:collapse;font-variant-numeric:tabular-nums}
.sheet-table td,.sheet-table th{padding:8px 10px;text-align:right;white-space:nowrap;border-bottom:1px solid var(--edge)}
.sheet-table tr th:first-child{text-align:left}.sheet-table thead{background:#f3f7f9}
.sheet-table td button{border:0;min-height:26px;min-width:30px;padding:2px 5px;color:#066d60;text-decoration:underline;background:#eff8f5}
</style>
