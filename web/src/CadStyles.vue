<script setup lang="ts">
import {ref,computed,onBeforeUnmount} from 'vue';
const props=defineProps<{catalog:any;api:any;busy:boolean}>();
const blank=()=>({fonts:[] as any[],lines:[] as any[],scale:1,weight:1});
const scope=ref<number>(),record=ref<any>(),profile=ref(blank()),reason=ref(''),pending=ref(false),notice=ref(''),error=ref('');
const types=[{key:'fonts',title:'文字样式',placeholder:'Standard',choices:{noto:'思源黑体',sans:'DejaVu Sans',mono:'DejaVu 等宽',serif:'DejaVu 衬线'}},
 {key:'lines',title:'图层',placeholder:'SHAFT',choices:{solid:'连续实线',dash:'虚线',center:'中心线',dot:'点线'}}] as const;
const locked=computed(()=>props.busy||pending.value);
const dirty=computed(()=>record.value&&(!!reason.value||JSON.stringify(profile.value)!==JSON.stringify(record.value.profile)));
let live=true;
function set(data:any){profile.value=JSON.parse(JSON.stringify(data));reason.value=''}
async function request(save=false){
 if(locked.value||!scope.value||save&&!record.value?.manage)return;
 pending.value=true;error.value=notice.value='';
 if(!save)record.value=null;
 try{
  const reply=await props.api('title-blocks/cad/styles'+(save?'':'?scope='+scope.value),save?{scope:scope.value,version:record.value.version,reason:reason.value,profile:profile.value}:undefined);
  if(!live)return;
  if(reply.scope!==scope.value)throw Error('资料区已变化');
  record.value=reply;set(reply.profile);
  if(save)notice.value='已保存 v'+reply.version+'，重新打开矢量预览生效。'
 }catch(e:any){
  if(live){if(e.status!==400){record.value=null;set(blank())}error.value=e.message}
 }finally{if(live)pending.value=false}
}
onBeforeUnmount(()=>{live=false});
</script>
<template>
 <details class="panel cad-style">
  <summary>CAD 字体与线型管理</summary>
  <p>按公司和资料区设置在线预览。文字样式名和图层名可在矢量预览的「图层」中查看。使用 * 指定通用字体，中文自动保留内置中文字体。</p>
  <div class="bar">
   <select v-model="scope" :disabled="locked||!!dirty" aria-label="显示设置资料区" @change="request()"><option :value="undefined" disabled>选择资料区</option><option v-for="s in catalog.scopes" :key="s.id" :value="s.id">{{s.name}}</option></select>
   <b v-if="record">{{record.version?'企业设置 v'+record.version:'默认设置'}}</b>
   <button v-if="scope" :disabled="locked" @click="request()">{{dirty?'放弃修改并重载':'重新载入'}}</button>
  </div>
  <p v-if="notice" role="status">{{notice}}</p><p class="warn" v-if="error" role="alert">{{error}}</p>
  <template v-if="record">
   <fieldset :disabled="locked||!record.manage">
    <div class="groups">
     <section v-for="t in types" :key="t.key">
      <b>{{t.key==='fonts'?'字体替换':'图层线型'}}</b>
      <div v-for="(row,i) in profile[t.key]" :key="i" class="bar">
       <input v-model="row.source" :aria-label="t.title+'名称 '+(i+1)" :placeholder="t.placeholder" maxlength="100">
       <select v-model="row.target" :aria-label="t.title+'显示方式 '+(i+1)"><option v-for="(name,k) in t.choices" :key="k" :value="k">{{name}}</option></select>
       <button v-if="record.manage" @click="profile[t.key].splice(i,1)">移除</button>
      </div>
      <button v-if="record.manage" :disabled="profile[t.key].length>=64" @click="profile[t.key].push({source:'',target:t.key==='fonts'?'noto':'dash'})">添加{{t.title}}</button>
      <small v-else-if="!profile[t.key].length">沿用默认设置</small>
     </section>
    </div>
    <div class="bar">
     <label>线型比例<input type="number" min="0.25" max="4" step="0.25" v-model.number="profile.scale"></label>
     <label>线宽倍数<input type="number" min="0.25" max="4" step="0.25" v-model.number="profile.weight"></label>
     <button v-if="record.manage" @click="set(blank())">载入默认值</button>
    </div>
    <div v-if="record.manage" class="bar">
     <input aria-label="显示设置变更依据" placeholder="填写变更依据，范围 0.25 至 4 倍" v-model="reason" maxlength="300">
     <button class="primary" :disabled="!reason.trim()" @click="request(true)">保存显示设置</button>
    </div>
   </fieldset>
   <details v-if="record.history.length"><summary>显示设置历史 · 最近 20 版</summary>
    <div class="bar" v-for="r in record.history" :key="r.version"><span>v{{r.version}} · {{r.reason}}</span>
     <button :disabled="locked" @click="set(r.profile);notice='已载入历史设置，填写依据另存后生效'">载入此版</button></div>
   </details>
  </template>
 </details>
</template>
<style scoped>
.cad-style{padding:14px 18px;font-size:14px;line-height:1.7;margin-bottom:12px;overflow-wrap:anywhere}
.cad-style summary{font-weight:600;cursor:pointer;color:#096a60}.cad-style p{font-size:13px;color:#49626d}.cad-style .warn{color:#984311}
.cad-style fieldset{padding:0;border:0;min-width:0}.bar,.groups{display:flex;flex-wrap:wrap;gap:9px;align-items:end;margin:10px 0}
.groups section{flex:1 1 340px;background:#f1f6f7;border-radius:8px;padding:12px;min-width:0}.groups b,.groups small{display:block;margin-bottom:7px}
.bar input,.bar select,.bar label{width:auto;min-width:0;margin:0;flex:1 1 115px}.bar label input{width:100%}
.cad-style button{margin:0;min-height:38px;font-size:13px}
</style>
