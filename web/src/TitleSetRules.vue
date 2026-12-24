<script setup lang="ts">
import {labels} from './title_fields';
const props=defineProps<{rules:any}>();
function modeChange(){
 if(props.rules.mode==='single'){
  props.rules.expected_total='';
  props.rules.required=props.rules.required.filter((key:string)=>key!=='sheet')
 }else if(!props.rules.required.includes('sheet'))props.rules.required.push('sheet')
}
</script>
<template>
 <section class="set-rules">
  <div class="rule-grid">
   <label>张次编号方式<select v-model="rules.mode" @change="modeChange">
    <option value="drawing">同图号内连续</option><option value="set">整套连续</option><option value="single">独立单张</option>
   </select></label>
   <label>{{rules.mode==='drawing'?'每个图号预计张数':'整套预计张数'}}<input type="number" min="1" max="500" v-model="rules.expected_total" :disabled="rules.mode==='single'" :placeholder="rules.mode==='single'?'不适用':'可按图面总张数检查'"></label>
   <label>指定图面版本<input v-model="rules.expected_revision" maxlength="40" placeholder="选填，如 B 或 R02"></label>
   <label>对照编号空间<input v-model="rules.namespace" maxlength="40" placeholder="如 RT" required></label>
  </div>
  <p v-if="rules.mode==='drawing'">同图号可分多张，例如 1/3、2/3、3/3。各图号单独检查连续性和版本。不同图号总张数不同时，请留空预计张数。</p>
  <p v-else-if="rules.mode==='set'">全套共享张次序列，每张使用独立图号。若各图号版次不同，请对照图面核实。</p>
  <p v-else>每张均为独立图号，不推断缺少的尾页。遇到多张标记会提示改用连续编号。</p>
  <label class="strict"><input type="checkbox" v-model="rules.same_revision">要求整套图面版本相同</label>
  <details :open="!!rules.directory">
   <summary>对照应收目录（可选）</summary>
   <p>从表格复制图号、总张数、版本、名称四列，或每行使用逗号分隔。图号必填，其他列可留空。未交付的整份图纸、目录外图号和不符项会单列。</p>
   <label>应收目录<textarea rows="4" spellcheck="false" aria-label="应收目录" maxlength="48000" v-model="rules.directory"
    placeholder="图号,总张数,版本,名称&#10;PART-001,3,A,支架&#10;PART-002,1,A,固定板"></textarea></label>
   <small>不同图号的总张数各不相同时，请选择「同图号内连续」，并留空统一张数。目录不会改写图面读数。</small>
  </details>
  <strong>必填字段</strong>
  <div class="required">
   <label v-for="(text,key) in labels" :key="key"><input type="checkbox" v-model="rules.required" :value="key"
     :disabled="['code','title','revision'].includes(key)||key==='sheet'&&rules.mode!=='single'">{{text}}</label>
  </div>
  <small>企业模板的必填字段会额外生效。图面版本、张次与系统修订、物理页码分别记录。</small>
 </section>
</template>
<style scoped>
.set-rules{font-size:13px;min-width:0}
.rule-grid,.required{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:12px}
.set-rules label{display:grid;gap:6px;min-width:0;font-size:13px;color:#365566;font-weight:500;margin:0}
.set-rules :is(input,select){padding:7px 9px;margin:0;min-width:0;width:100%;min-height:39px}
.set-rules p,.set-rules small{font-size:12px;color:#526c78;line-height:1.65;margin:9px 0 14px}
.set-rules details{padding:10px 12px;border:1px solid #d8e5e8;border-radius:7px;margin-bottom:14px;background:#f7fafb}
.set-rules summary{font-size:13px;font-weight:600;color:#175963}
.set-rules textarea{min-width:0;width:100%;margin:0;font-size:13px;line-height:1.7;padding:8px 10px}
.set-rules .strict{display:flex;flex-direction:row;align-items:center;margin:4px 0 12px;font-weight:600}
.set-rules .strict input{width:16px;min-height:0;height:16px;margin:0}
.set-rules .required{margin:8px 0;grid-template-columns:repeat(auto-fit,minmax(100px,1fr));gap:8px 12px}
.required label{display:flex;align-items:center;flex-direction:row;min-height:28px}
.required input[type=checkbox]{width:16px;height:16px;min-height:0;margin:0}
@media(max-width:480px){.set-rules .required{grid-template-columns:repeat(3,minmax(0,1fr));gap:5px}.rule-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.rule-grid label{font-size:12px}}
</style>
