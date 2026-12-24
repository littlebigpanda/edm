<script setup lang="ts">
import {labels,operation} from './title_fields';
defineProps<{record:any}>();
</script>
<template>
<article class="title-record">
 <strong>{{record.user}} · {{operation[record.action]}} · 第 {{record.page}} 页</strong>
 <small>{{new Date(record.at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}}</small>
 <p v-if="record.dictionary">企业 CAD 字典 v{{record.dictionary.version}} <code>{{record.dictionary.sha256}}</code></p>
 <p v-if="record.cad_origin">自动拆图 · 原第 {{record.cad_origin.frame}} 框 <code>{{record.cad_origin.original_sha256}}</code></p>
 <p v-if="record.cad">DWG · {{record.cad.signature}} · {{record.cad.model?'模型空间':record.cad.name}}</p>
 <p v-if="record.panel_origin">采用第 {{record.panel_origin.index}} 栏 / 共 {{record.panel_origin.count}} 栏</p>
 <p v-if="record.derivation">合订件原第 {{record.derivation.source_page}} / {{record.derivation.source_count}} 页 · 派生第 {{record.derivation.page}} / {{record.derivation.pages}} 页
  <small>合订原件摘要</small><code>{{record.derivation.original_sha256}}</code></p>
 <p v-if="record.standard">企业模板 · {{record.standard.name}} v{{record.standard.version}}</p>
 <p v-if="record.set_review">成套核对凭据 <code>{{record.set_review.sha256}}</code></p>
 <dl>
  <template v-for="(label,k) in labels" :key="k">
   <template v-if="record.values[k]"><dt>{{label}}</dt><dd>{{record.values[k]}}</dd></template>
  </template>
 </dl>
 <div v-if="record.edits.length" class="tr-section"><strong>人工修正</strong>
  <p v-for="change in record.edits" :key="change.key">{{labels[change.key]}}　{{change.before||'未识别'}} → {{change.after||'不采纳'}}</p>
 </div>
 <div v-if="record.changes.length" class="tr-section"><strong>写入档案</strong>
  <p v-for="change in record.changes" :key="change.key">{{labels[change.key]}}　{{change.before||'空'}} → {{change.after}}</p>
 </div>
 <p v-for="warning in record.warnings" :key="warning" class="tr-warning">{{warning}}</p>
 <p>{{record.reason}}</p>
 <small>核对凭据 SHA-256</small><code>{{record.sha256}}</code>
</article>
</template>
<style scoped>
.title-record{padding:12px 0;overflow-wrap:anywhere;font-size:13px;border-top:1px solid #e3ecee}
.title-record small,.title-record code{display:block;font-size:12px;color:#57717e;line-height:1.5;margin:3px 0}
.title-record dl{margin:10px 0;padding:10px 12px;display:grid;grid-template-columns:auto 1fr;gap:5px 10px;border-radius:6px;background:#f5f9fb}
.title-record dt{color:#50707c}
.title-record dd{margin:0;min-width:0}
.title-record p{margin:5px 0}
.tr-warning{color:#956022}
.tr-section{margin:10px 0}
</style>
