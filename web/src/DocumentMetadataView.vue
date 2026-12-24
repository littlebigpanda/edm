<script setup lang="ts">
import {ref,computed,onBeforeUnmount} from 'vue';
import AttributeFields from './AttributeFields.vue';
const props=defineProps<{doc:any,boot:any,api:(path:string,data?:any)=>Promise<any>}>();
const emit=defineEmits(['saved','cancel']);
let active=true;onBeforeUnmount(()=>{active=false});
const title=ref(props.doc.title),category=ref(props.doc.category),reason=ref(''),pending=ref(false),error=ref('');
const source=props.doc.revisions[0]?.iterations[0];
const attributes=ref<any>({...source?.metadata?.attributes});
const template=computed(()=>(props.boot.attribute_templates||[]).find((t:any)=>t.category===category.value)||(props.boot.attribute_templates||[]).find((t:any)=>t.id==='general-v1'));
async function save(){if(pending.value)return;pending.value=true;error.value='';try{await props.api(`documents/${props.doc.id}/metadata`,{title:title.value,category:category.value,attributes:attributes.value,reason:reason.value,version:props.doc.version,token:props.doc.lock.token});if(active)emit('saved')}catch(e:any){if(active)error.value=e.message}finally{if(active)pending.value=false}}
</script>
<template><section class="panel metadata-editor"><h2>维护草稿信息</h2><p>图号、原文件名和旧版本保持不变。有附件时会生成一个新迭代，并结束本次检出；正式版仍使用原快照。</p><form @submit.prevent="save"><fieldset :disabled="pending"><label>名称<input v-model="title" required maxlength="200"></label><label>分类<input v-model="category" list="document-categories" required maxlength="80" @change="attributes={}"><datalist id="document-categories"><option v-for="t in boot.attribute_templates" :value="t.category"/></datalist></label><p class="muted">更换分类后请重新填写对应属性；原属性仍保留在历史迭代中。</p><AttributeFields v-if="source&&template" :template="template" :values="attributes" :disabled="pending"/><label>维护原因<textarea v-model="reason" required maxlength="500"></textarea></label><p v-if="error" class="error">{{error}}</p><button class="primary">保存草稿信息</button><button type="button" @click="emit('cancel')">取消</button></fieldset></form></section></template>
