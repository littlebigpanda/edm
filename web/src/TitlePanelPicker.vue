<script setup lang="ts">
import {labels} from './title_fields';
const props=defineProps<{job:any;active:number;locked:boolean;ready:boolean;changed:boolean}>();
const emit=defineEmits(['inspect','pick']);
function pick(row:any){
 if(props.locked||!props.ready||props.changed||!props.job.result.panels?.some((p:any)=>p.index===row.index))return;
 emit('pick',row.index)
}
</script>
<template>
 <section class="panel candidate-list" aria-label="选择本页标题栏">
  <header><h2>本页有 {{job.result.panels.length}} 个标题栏</h2>
   <button :disabled="locked" @click="emit('inspect',0)">查看整页</button></header>
  <p>先定位核实，再选一个主栏重读。本页只采用一栏，不合并其他栏的图号和字段。</p>
  <div v-if="changed" class="tip">已调整读图设置。可按选区重读，或撤销后选择下列标题栏。</div>
  <article v-for="row in job.result.panels" :key="row.index" :class="{inspected:active===row.index}">
   <div class="identity"><b>{{row.index}}</b><strong>{{row.values.code||'未读到图号'}}</strong>
    <button :disabled="locked||!ready" :aria-pressed="active===row.index" @click="emit('inspect',row.index)">定位第 {{row.index}} 栏</button>
   </div>
   <div class="facts"><span>{{row.values.title||'名称待核实'}}</span><span>版本 {{row.values.revision||'—'}}</span>
    <span>材料 {{row.values.material||'—'}}</span><span>张次 {{row.values.sheet||'—'}}</span>
   </div>
   <details v-if="Object.keys(row.values).some(k=>!['code','title','revision','material','sheet'].includes(k))">
    <summary>其他字段</summary>
    <small v-for="k in Object.keys(row.values).filter(k=>!['code','title','revision','material','sheet'].includes(k))" :key="k">{{labels[k]}} · {{row.values[k]}}</small>
   </details>
   <small v-if="row.conflicts?.length" class="tip">候选值有分歧 · {{row.conflicts.map((k:string)=>labels[k]).join('、')}}</small>
   <button class="use" :disabled="locked||!ready||changed" @click="pick(row)">选用第 {{row.index}} 栏重读</button>
  </article>
  <p class="tip">若同一物理页含多份独立图纸，需另行取得各图号独立原件。选择标题栏不会裁图。</p>
 </section>
</template>
<style scoped>
.candidate-list{padding:16px;margin:0;min-width:0;font-size:14px;overflow-wrap:anywhere}
.candidate-list header,.candidate-list .identity{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.candidate-list header{justify-content:space-between}.candidate-list h2{font-size:17px;color:#153e48;margin:0}
.candidate-list p,.candidate-list small{display:block;color:#466574;font-size:13px;line-height:1.65;margin:8px 0}
.candidate-list article{border:1px solid #d6e1e5;padding:14px;border-radius:8px;margin-top:12px}
.candidate-list .inspected{background:#f1f9f8;border-color:#218776}
.identity b{color:#fff;background:#09685f;border-radius:6px;display:grid;place-items:center;width:27px;height:27px}
.identity strong{flex:1 1 115px;color:#153e48;font-size:16px}
.facts{display:grid;grid-template-columns:1fr 1fr;gap:5px 12px;font-size:13px;margin:12px 0;color:#405d6c}
.candidate-list .tip{font-size:13px;color:#89430e;background:#fff4e7;border-radius:6px;padding:9px 11px;margin:10px 0 0}
.candidate-list button{padding:6px 11px;min-height:35px;font-size:13px;margin:0}
.candidate-list .use{background:#08665d;border-color:#08665d;color:white;margin-top:10px;width:100%}
.candidate-list summary{cursor:pointer;font-size:13px;color:#325464}
</style>
