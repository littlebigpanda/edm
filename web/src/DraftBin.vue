<script setup lang="ts">
import {onMounted,ref,watch} from 'vue';
const props=defineProps<{api:any}>(),emit=defineEmits(['opened']);
const rows=ref<any[]>([]),ids=ref<string[]>([]),reason=ref(''),q=ref(''),page=ref(1),total=ref(0),pending=ref(false),err=ref(''),notice=ref('');
async function load(next=1){pending.value=true;err.value='';ids.value=[];rows.value=[];try{const r=await props.api('drafts/bin?'+new URLSearchParams({q:q.value,page:String(next)}));rows.value=r.items;total.value=r.total;page.value=r.page} catch(e:any){err.value=e.message}finally{pending.value=false}}
async function restore(){if(pending.value)return;pending.value=true;err.value='';try{const items=rows.value.filter(r=>ids.value.includes(r.id)).map(({id,version})=>({id,version}));const r=await props.api('drafts/restore',{items,reason:reason.value});notice.value='已恢复 '+r.items.length+' 份草稿，编号与版本历史保持不变';reason.value='';await load(1)}catch(e:any){err.value=e.message}finally{pending.value=false}}
watch(q,()=>{rows.value=[];ids.value=[];total.value=0;page.value=1});onMounted(()=>load());
</script>
<template><section class="panel form-panel draft-recovery"><h1>草稿回收站</h1><p>只列出本人已撤销且目前仍有查看与编辑权限的草稿。批量恢复中任何一份发生变化，整批都不会写入。</p>
<form class="restore-search" @submit.prevent="load(1)"><label>图号或名称<input v-model="q" :disabled="pending"></label><button :disabled="pending">查询</button></form>
<p v-if="err" role="alert">{{err}}</p><p v-if="notice" role="status">{{notice}}</p>
<label class="restore-item" v-for="r in rows" :key="r.id"><input type="checkbox" v-model="ids" :value="r.id" :disabled="pending"> {{r.namespace}} / {{r.code}} · {{r.title}}</label>
<p v-if="!pending&&!rows.length">没有符合条件的已撤销草稿。</p><button :disabled="pending||page<=1" @click="load(page-1)">上一页</button> 第 {{page}} 页 · 共 {{total}} 份 <button :disabled="pending||page*25>=total" @click="load(page+1)">下一页</button>
<div class="restore-submit"><label>恢复原因<input v-model="reason" maxlength="500" :disabled="pending"></label><button :disabled="pending||!ids.length||!reason.trim()" @click="restore">恢复勾选的 {{ids.length}} 份草稿</button></div></section></template>
<style scoped>
.draft-recovery{min-width:0;overflow-wrap:anywhere}
.draft-recovery h1{font-size:24px}
.draft-recovery .restore-item{display:flex;align-items:center;flex-direction:row;gap:12px;border:1px solid #d8e6e8;border-radius:8px;margin-bottom:10px;padding:13px;font-size:14px;color:var(--ink);cursor:pointer}
.draft-recovery .restore-item:has(:checked){background:#ecf9f6;border-color:#399283}
.draft-recovery .restore-item input{width:18px;height:18px;flex:none;margin:0}
.restore-search,.restore-submit{display:flex;gap:12px;align-items:end;flex-wrap:wrap;padding-block:14px}
.restore-search label,.restore-submit label{flex:1 1 240px;min-width:0;margin:0}
.restore-search button,.restore-submit button{min-height:41px}
.draft-recovery [role=status]{padding:12px;background:#e8f6f3;color:#13635b}
</style>
