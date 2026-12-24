<script setup lang="ts">
import {ref,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,issue:any,disabled?:boolean}>();
const emit=defineEmits(['changed','busy']);
const file=ref<File|null>(null),description=ref(''),withdrawId=ref(''),withdrawReason=ref(''),preview=ref(''),busy=ref(false),error=ref(''),picker=ref<HTMLInputElement>();
let active=true,generation=0,pending:any=null;
function choose(event:Event){file.value=(event.target as HTMLInputElement).files?.[0]||null;error.value='';pending=null;
 if(file.value&&(!/\.(png|jpe?g|webp)$/i.test(file.value.name)||file.value.size>10*1024*1024)){file.value=null;if(picker.value)picker.value.value='';error.value='请选择不超过 10 MiB 的 PNG、JPEG 或 WebP 图片'}
}
function reset(){generation++;file.value=null;description.value='';withdrawId.value='';withdrawReason.value='';preview.value='';pending=null;error.value='';if(picker.value)picker.value.value=''}
async function submit(mode:'upload'|'withdraw'){
 if(busy.value||props.disabled)return;
 if(mode==='upload'&&(!file.value||!description.value.trim()))return;
 if(mode==='withdraw'&&(!withdrawId.value||!withdrawReason.value.trim()))return;
 const target=props.issue.id,ticket=generation,sequence=props.issue.sequence;
 const signature=JSON.stringify([target,sequence,mode,mode==='upload'?description.value:withdrawReason.value,withdrawId.value]);
 if(!pending||pending.signature!==signature||pending.file!==file.value)pending={signature,file:file.value,key:crypto.randomUUID()};
 let data:any,path:string;
 if(mode==='upload'){data=new FormData();data.append('file',file.value!);data.append('text',description.value);data.append('sequence',String(sequence));data.append('key',pending.key);path='drawing-issues/'+target+'/evidence'}
 else{data={key:pending.key,sequence,text:withdrawReason.value};path='drawing-issues/'+target+'/evidence/'+withdrawId.value+'/withdraw'}
 busy.value=true;emit('busy',true);error.value='';
 try{const result=await props.api(path,data);if(!active||ticket!==generation||target!==props.issue.id)return;
  if(result.id!==target)throw Error('证据处理结果与当前问题不一致，请刷新');reset();emit('changed',result);
 }catch(e:any){if(active&&ticket===generation){preview.value='';error.value=e.message}}
 finally{if(active){busy.value=false;emit('busy',false)}}
}
watch(()=>[props.issue.id,props.issue.sequence],reset);
onBeforeUnmount(()=>{active=false;reset();if(busy.value)emit('busy',false)});
</script>
<template><section class="issue-evidence"><h3>现场图片证据</h3><p class="muted">照片、截图用于说明问题；正式图纸请使用上方查图入口。每张最多 10 MiB，每个问题最多保留 20 张、合计 100 MiB，包含已撤下记录。</p><p v-if="error" class="error" role="alert">{{error}}</p><ul v-if="issue.evidence?.length" class="evidence-list"><li v-for="row in issue.evidence" :key="row.id"><strong>{{row.name}}</strong><small>{{row.actor.name}} · {{row.created_at}} · {{(row.size/1024).toFixed(1)}} KiB</small><p class="issue-text">{{row.description}}</p><p v-if="row.withdrawn" class="notice">已撤下 · {{row.withdrawal.actor.name}} · {{row.withdrawal.text}}</p><div v-else class="actions"><button :disabled="busy||disabled" @click="preview=preview===row.id?'':row.id">{{preview===row.id?'收起图片':'查看图片'}}</button><a v-if="row.download_url" :href="row.download_url" download>下载证据图片</a><button v-if="row.can_withdraw" :disabled="busy||disabled" @click="withdrawId=row.id;withdrawReason=''">撤下图片</button></div><img v-if="preview===row.id&&!row.withdrawn" class="evidence-image" :src="row.preview_url" :alt="row.description" @error="preview='';error='图片不可读取，请刷新问题并核对当前权限'"/><form v-if="withdrawId===row.id&&!row.withdrawn" @submit.prevent="submit('withdraw')"><fieldset :disabled="busy||disabled"><label>撤下原因<textarea v-model="withdrawReason" required maxlength="4000"></textarea></label><p class="muted">撤下后停止在线查看，原文件和撤下记录保留用于追溯。</p><button :disabled="!withdrawReason.trim()">确认撤下</button><button type="button" @click="withdrawId=''">取消</button></fieldset></form></li></ul><p v-else class="muted">尚未添加图片证据。</p><form v-if="issue.actions.comment" @submit.prevent="submit('upload')"><fieldset :disabled="busy||disabled"><label>选择照片或截图<input ref="picker" type="file" accept=".png,.jpg,.jpeg,.webp" @change="choose"></label><label>图片说明<textarea v-model="description" maxlength="4000" required placeholder="说明拍摄位置、现象或截图所指问题。"></textarea></label><button class="primary" :disabled="!file||!description.trim()">{{busy?'正在保存…':'追加图片证据'}}</button></fieldset></form><p v-else class="muted">当前问题或账号不允许追加证据；已关闭问题须先重新打开。</p></section></template>
