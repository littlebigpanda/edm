<script setup lang="ts">
import {computed,ref,watch} from 'vue';
const props=defineProps<{snapshot:any,comparison:any,comparisonError:string;viewable?:boolean;busy?:boolean}>();
const emit=defineEmits<{inspect:[iterationId:string,fileId:string]}>();
const documentInfo=computed(()=>props.snapshot?.manifest?.document);
const types:Record<string,string>={pdf:'配套 PDF',step:'三维模型',native:'原件',reference:'参考附件'};
function viewType(file:any){
 if(/\.pdf$/i.test(file.path))return 'PDF';
 if(file.preview&&/\.(step|stp)$/i.test(file.path))return '三维模型';
 return '';
}
const allFiles=ref(false);
const entries=computed(()=>props.snapshot?.manifest?.items||[]);
const changes=computed(()=>(props.comparison?.files||[]).filter((file:any)=>allFiles.value||file.status!=='unchanged'));
const labels:any={added:'新增',removed:'移除',changed:'变化',unchanged:'相同'};
const metadataLabels:any={title:'版本名称',category:'分类',attribute_template:'属性模板定义',restored_from:'恢复来源',title_block:'标题栏核对'};
const value=(data:any)=>data===undefined||data===null?'—':typeof data==='object'?JSON.stringify(data):String(data);
watch(()=>props.snapshot?.id,()=>{allFiles.value=false});
</script>
<template>
<h2 class="snapshot-title">审批对象快照与差异</h2>
<header v-if="documentInfo" class="snapshot-identity">
 <strong>{{documentInfo.namespace}} / {{documentInfo.code}}</strong>
 <span v-if="documentInfo.legacy_code">旧号 {{documentInfo.legacy_code}}</span>
 <h3>{{documentInfo.title}}</h3>
 <span>{{documentInfo.category}}</span>
 <span v-for="entry in entries" :key="entry.id">{{entry.revision}}.{{entry.iteration}} · {{entry.files.length}} 份附件</span>
</header>
<details class="snapshot-hashes"><summary>快照编号与校验值</summary>
 <p class="hash-line">快照 {{snapshot.id}}<br>SHA-256 {{snapshot.sha256}}</p>
</details>
<article v-for="entry in entries" :key="entry.id" class="snapshot-section"><h3>送审修订 {{entry.revision}}.{{entry.iteration}}</h3>
 <p v-if="entry.metadata?.restored_from" class="snapshot-note">从 {{entry.metadata.restored_from.revision}}.{{entry.metadata.restored_from.iteration}} 恢复为新迭代；原审批不会继承。</p>
 <div v-for="r in entry.title_reviews||[]" :key="r.review" class="snapshot-note fixed-title">
  <strong>标题栏核对 · {{r.file}} · 第 {{r.page}} 页</strong>
  <p>图号 {{r.values.code||'未记录'}}　名称 {{r.values.title||'未记录'}}　图面版本 {{r.values.revision||'未记录'}}　材料 {{r.values.material||'未记录'}}</p>
  <p v-for="warning in r.warnings" :key="warning" class="fixed-warning">{{warning}}</p>
  <p v-if="r.dictionary">企业 CAD 字典 v{{r.dictionary.version}}</p>
  <p v-if="r.cad_origin">原第 {{r.cad_origin.frame}} 框 · 原件摘要 {{r.cad_origin.original_sha256.slice(0,16)}}…</p>
  <p v-if="r.cad">DWG · {{r.cad.signature}} · {{r.cad.model?'模型空间':r.cad.name}}</p>
  <p v-if="r.panel_origin">采用标题栏 {{r.panel_origin.index}} / {{r.panel_origin.count}}</p>
  <p v-if="r.derivation">合订原第 {{r.derivation.source_page}} 页 → 本件第 {{r.page}} 页 · 原件摘要 {{r.derivation.original_sha256.slice(0,16)}}…</p>
  <p v-if="r.standard">企业模板 · {{r.standard.name}} v{{r.standard.version}}</p>
  <p v-if="r.set_review">成套核对 · {{r.set_review.sha256.slice(0,16)}}…</p>
  <details><summary>核对说明与凭据 · 人工修正 {{r.edits.length}} 项</summary>
   <p>{{r.reason}}</p>
   <p v-for="edit in r.edits" :key="edit.key">{{edit.before||'未读到'}} → {{edit.after||'不采纳'}}</p>
   <code>SHA-256 {{r.sha256}}</code>
  </details>
 </div>
 <div class="snapshot-attributes"><p v-for="(item,key) in entry.metadata?.attributes" :key="String(key)"><strong>{{entry.metadata.attribute_template?.fields?.find((field:any)=>field.key===key)?.label||key}}</strong><span>{{item}}</span></p></div>
 <div class="snapshot-file" v-for="file in entry.files" :key="file.id">
  <div class="snapshot-item">
   <div><strong>{{file.path}}</strong><small>{{types[file.role]||file.role}} · {{file.size.toLocaleString()}} 字节</small></div>
   <button v-if="viewable&&viewType(file)" type="button" :disabled="busy" :aria-label="'查看送审文件 '+file.path" @click="emit('inspect',entry.id,file.id)">查看{{viewType(file)==='PDF'?' PDF':'模型'}}</button>
  </div>
  <p v-if="file.pairing_note">{{file.pairing_note}}</p>
  <details><summary>原件校验值{{file.preview?'与三维转换信息':''}}</summary>
   <code>SHA-256 {{file.sha256}}</code>
   <small v-if="file.preview">三维预览源 {{file.preview.source_hash}}<br>预览 SHA-256 {{file.preview.sha256}}<br>{{file.preview.converter}}</small>
  </details>
 </div>
</article>
<section class="snapshot-section"><h3>与送审时的正式基线比较</h3>
 <p v-if="comparisonError" class="error">{{comparisonError}}；重新打开快照可重试差异加载。</p>
 <p v-else-if="!comparison" class="muted">正在加载固定基线的差异…</p>
 <template v-else-if="!comparison.available"><p class="snapshot-note">{{comparison.reason}}</p></template>
 <template v-else><p v-if="comparison.first_release" class="muted">首次发布，暂无正式基线。所列文件均为新增。</p><p v-else class="hash-line">基线 {{comparison.baseline.revision}}.{{comparison.baseline.iteration}} · {{comparison.baseline.release_id}}<br>SHA-256 {{comparison.baseline.sha256}}</p>
 <div class="diff-counts"><span v-for="(count,status) in comparison.file_counts" :key="String(status)">{{labels[status]}} {{count}}</span></div>
 <label class="checkbox"><input type="checkbox" v-model="allFiles">同时显示相同文件</label>
 <p v-if="!changes.length" class="muted">文件内容、角色、配套说明和预览均未变化。</p>
 <article v-for="file in changes" :key="file.path" class="diff-file"><strong>{{labels[file.status]}} · {{file.path}}</strong><div class="diff-columns"><div><small>基线文件</small><p>{{file.before?(types[file.before.role]||file.before.role)+' · '+file.before.size+' 字节':'—'}}</p><code>{{file.before?.sha256||'—'}}</code><p v-if="file.before?.pairing_note">{{file.before.pairing_note}}</p><small v-if="file.before?.preview">预览 {{file.before.preview.converter}}<br>{{file.before.preview.sha256}}</small></div><div><small>送审文件</small><p>{{file.after?(types[file.after.role]||file.after.role)+' · '+file.after.size+' 字节':'—'}}</p><code>{{file.after?.sha256||'—'}}</code><p v-if="file.after?.pairing_note">{{file.after.pairing_note}}</p><small v-if="file.after?.preview">预览 {{file.after.preview.converter}}<br>{{file.after.preview.sha256}}</small></div></div></article>
 <h3>技术属性变化</h3><p v-if="!comparison.attributes.length" class="muted">技术属性值无变化。</p><div v-for="item in comparison.attributes" :key="item.key" class="diff-value"><strong>{{item.label}}</strong><span>{{value(item.before)}}</span><span>→ {{value(item.after)}}</span></div>
 <details v-if="comparison.metadata.length"><summary>版本说明、模板或恢复来源变化</summary><div v-for="item in comparison.metadata" :key="item.key" class="snapshot-note"><strong>{{metadataLabels[item.key]||item.key}}</strong><p>{{value(item.before)}}</p><p>→ {{value(item.after)}}</p></div></details>
 </template>
</section>
<details class="snapshot-section"><summary>查看完整固定清单</summary><pre class="snapshot-json">{{JSON.stringify(snapshot.manifest,null,2)}}</pre></details>
</template>
<style scoped>
.fixed-title{overflow-wrap:anywhere}
.fixed-title p{margin:5px 0}
.fixed-title .fixed-warning{color:#865212}
.fixed-title summary{font-size:13px}
.snapshot-title{padding-right:38px;margin:0 0 12px}
.snapshot-identity{display:flex;align-items:center;gap:6px 14px;flex-wrap:wrap;background:#edf7f6;color:#135954;border-radius:8px;padding:12px 14px;overflow-wrap:anywhere}
.snapshot-identity h3{margin:0;flex:1 0 100%;color:#173444}
.snapshot-identity span,.snapshot-section .snapshot-file summary,.snapshot-hashes summary{font-size:12px}
.snapshot-hashes{margin:10px 0}
.snapshot-hashes summary,.snapshot-file summary{color:#44657a;cursor:pointer;line-height:1.8}
.snapshot-section .snapshot-file{padding:12px;overflow-wrap:anywhere}
.snapshot-section .snapshot-file p{margin:6px 0;font-size:13px}
.snapshot-item{display:flex;gap:12px;align-items:center;justify-content:space-between}
.snapshot-item>div{min-width:0}
.snapshot-item strong,.snapshot-item small{display:block}
.snapshot-item button{flex:none;font-size:13px;min-height:35px;padding:5px 11px;color:#0d7069}
.snapshot-section .diff-file{overflow-wrap:anywhere}
@media(max-width:600px){.snapshot-item{align-items:start}.snapshot-section .diff-columns{grid-template-columns:1fr}.snapshot-identity{padding:10px}.snapshot-section .snapshot-file{padding:10px}}
</style>
