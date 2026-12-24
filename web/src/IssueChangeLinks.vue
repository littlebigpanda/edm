<script setup lang="ts">
import {ref,computed,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;issue:any;userId:number;disabled?:boolean}>();
const emit=defineEmits(['busy','changed','invalid','open','basis']);
const query=ref(''),choice=ref(''),text=ref(''),options=ref<any>(null),pending=ref(false),error=ref(''),expanded=ref(false);
const states:any={REVIEW:'审核中',APPROVAL:'待批准',APPROVED:'已批准待发布',RELEASED:'已发布',REJECTED:'已驳回',CANCELLED:'已撤回'};
const links=computed(()=>props.issue.change_links||[]);
let active=true,generation=0,mutation:any=null;
const identity=()=>props.userId+':'+props.issue.id+':'+props.issue.sequence;
function reset(){generation++;query.value='';choice.value='';text.value='';options.value=null;error.value='';expanded.value=false;mutation=null}
watch(identity,reset);
onBeforeUnmount(()=>{active=false;generation++;options.value=null;text.value='';mutation=null;emit('busy',false)});
async function candidates(){
 if(pending.value||props.disabled||!props.issue.can_link_change)return;
 const source=identity(),term=query.value,ticket=++generation;pending.value=true;error.value='';options.value=null;choice.value='';emit('busy',true);
 try{const result=await props.api('drawing-issues/'+props.issue.id+'/changes?q='+encodeURIComponent(term));
  if(!active||ticket!==generation||source!==identity()||term!==query.value)return;
  if(result.issue_id!==props.issue.id||result.sequence!==props.issue.sequence)throw Error('问题已变化，请刷新详情');
  options.value=result;expanded.value=true;
 }catch(e:any){if(active&&ticket===generation){options.value=null;emit('invalid',e.message)}}
 finally{if(active){pending.value=false;emit('busy',false)}}
}
async function write(change:any){
 if(pending.value||props.disabled||!text.value.trim())return;
 const source=identity(),ticket=++generation,target=props.issue.id;
 const data={sequence:props.issue.sequence,text:text.value,change};const signature=source+JSON.stringify(data);
 if(!mutation||mutation.signature!==signature)mutation={signature,key:crypto.randomUUID()};
 pending.value=true;error.value='';emit('busy',true);
 try{const result=await props.api('drawing-issues/'+target+'/changes',{...data,key:mutation.key});
  if(!active||ticket!==generation||source!==identity())return;
  if(result.id!==target||result.sequence!==data.sequence+1)throw Error('关联回执与当前问题不一致，请刷新核对');
  mutation=null;options.value=null;text.value='';emit('changed',result);
 }catch(e:any){if(active&&ticket===generation){options.value=null;emit('invalid','关联操作尚未确认，请重新打开详情核对。'+e.message)}}
 finally{if(active){pending.value=false;emit('busy',false)}}
}
async function link(){
 if(!props.issue.can_link_change||options.value?.sequence!==props.issue.sequence)return;
 const row=options.value.items.find((entry:any)=>entry.snapshot_id===choice.value);
 if(row)await write({kind:'LINK',snapshot_id:row.snapshot_id,snapshot_sha256:row.snapshot_sha256});
}
async function withdraw(row:any){if(row.can_withdraw&&!row.withdrawn)await write({kind:'WITHDRAW',id:row.id})}
function open(row:any){if(pending.value||props.disabled)return;emit('open',{kind:'changes',id:row.change_id})}
async function basis(row:any){
 if(pending.value||props.disabled||!row.can_use_resolution)return;
 const source=identity(),ticket=++generation;pending.value=true;emit('busy',true);
 try{const result=await props.api('drawing-issues/'+props.issue.id+'/changes/'+row.id+'/resolution-option');
  if(!active||ticket!==generation||source!==identity())return;
  if(result.issue_id!==props.issue.id||result.sequence!==props.issue.sequence||result.link_id!==row.id||!result.release?.snapshot_sha256)throw Error('问题或变更结果已变化，请刷新核对');
  emit('basis',result);
 }catch(e:any){if(active&&ticket===generation)emit('invalid',e.message)}
 finally{if(active){pending.value=false;emit('busy',false)}}
}
</script>
<template><section class="issue-change-panel" v-if="issue.can_link_change||links.length"><div class="change-heading"><h3>关联工程变更</h3><button v-if="issue.can_link_change" :disabled="disabled||pending" @click="expanded=!expanded">{{expanded?'收起关联操作':'关联已送审变更'}}</button></div>
 <p>关联固定的变更快照，可追踪本图的审批和发布结果。关联与发布不会自动解决或关闭问题。</p>
 <div class="change-card" v-for="row in links" :key="row.id"><strong>{{row.title}}</strong><p>{{states[row.status]||row.status}} · {{row.withdrawn?'关联已撤销':'关联有效'}} · 第 {{row.sequence}} 次处理</p>
  <small>{{row.actor.name}} · {{row.created_at}}</small><details><summary>固定快照依据</summary><p>{{row.snapshot_id}}</p><p>{{row.snapshot_sha256}}</p></details>
  <p v-if="row.release">发布本图正式修订 {{row.release.revision}} · {{row.release.current?'仍为当前正式版':'现已被替代或作废'}}</p><p v-else>尚未取得本图的正式发布结果。</p>
  <div class="change-actions"><button :disabled="disabled||pending" @click="open(row)">打开对应变更</button><button v-if="row.can_use_resolution" :disabled="disabled||pending" @click="basis(row)">选择此变更正式版作为处理依据</button><button v-if="row.can_withdraw" :disabled="disabled||pending||!text.trim()" @click="withdraw(row)">按下方说明撤销关联</button></div>
 </div>
 <div v-if="expanded&&issue.can_link_change" class="change-editor"><label>变更标题关键词<input v-model="query" :disabled="pending||disabled" maxlength="160" @input="options=null;choice=''" @keyup.enter="candidates"></label><button :disabled="pending||disabled" @click="candidates">查找包含本图的已送审变更</button>
  <label v-if="options">固定变更快照<select v-model="choice" :disabled="pending||disabled"><option value="">请选择</option><option v-for="row in options.items" :key="row.snapshot_id" :value="row.snapshot_id">{{row.title}} · {{states[row.status]||row.status}}</option></select></label>
  <p v-if="options&&!options.items.length">本次查询未找到可关联变更，可输入更准确的标题后重试。工程变更需已送审并直接包含本图。</p><p v-if="options">每次展示部分授权结果，可用标题缩小查询范围。</p><p v-if="options?.more">当前授权结果已达展示限额，请填写更具体的标题关键词。</p>
  <button class="primary" :disabled="pending||disabled||!choice||!text.trim()" @click="link">确认关联固定变更快照</button>
 </div>
 <label v-if="issue.can_link_change" class="change-reason">关联或撤销说明<textarea v-model="text" :disabled="pending||disabled" maxlength="4000" placeholder="说明会追加到问题处理记录，并按问题原有权限向参与人显示。"></textarea></label>
 <p v-if="error" class="error">{{error}}</p>
</section></template>
<style scoped>
.issue-change-panel{padding:18px;border:1px solid #dce5ef;border-radius:10px;margin:20px 0;background:#f8fbff}.change-heading{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}.change-heading h3{margin:0}.change-card{padding:15px;border:1px solid #dce5ef;border-radius:8px;margin:14px 0;background:#fff}.change-card p,.change-card small{overflow-wrap:anywhere}.change-card small{display:block;color:#607286}.change-card details{margin-top:10px}.change-actions{display:flex;flex-wrap:wrap;gap:10px}.change-editor{display:grid;grid-template-columns:minmax(200px,1fr) auto;gap:14px;align-items:end;padding:15px 0}.change-editor label,.change-reason{display:flex;flex-direction:column;gap:7px}.change-editor label:nth-of-type(2),.change-editor p{grid-column:1/-1}.change-editor input,.change-editor select,.change-reason textarea{width:100%;min-width:0;box-sizing:border-box}.change-reason textarea{min-height:85px}.change-reason{margin-top:16px}@media(max-width:700px){.change-editor{grid-template-columns:1fr}.issue-change-panel{padding:14px}}
</style>
