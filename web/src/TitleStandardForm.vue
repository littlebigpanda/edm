<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
import {labels,mainFields} from './title_fields';
import TitleLayoutMap from './TitleLayoutMap.vue';

const props=defineProps<{api:any;catalog:any;scope?:number;entry?:any;source?:any;operation:string;restore?:any}>();
const emit=defineEmits(['close','saved']);
const form=ref<HTMLDialogElement>(),busy=ref(false),error=ref('');
const origin=props.restore||props.entry;
const editing=['create','update'].includes(props.operation);
const names:Record<string,string>={create:'发布企业模板',update:'更新企业模板',disable:'停用企业模板',enable:'启用企业模板',restore:'恢复历史版式'};
const options=computed(()=>props.catalog.scopes.filter((s:any)=>s.use||s.id===props.entry?.scope));
const scope=ref(props.entry?.scope||props.scope||options.value[0]?.id);
const room=computed(()=>options.value.find((s:any)=>s.id===scope.value));
const optionalReview=ref(false);
const needsReview=computed(()=>props.operation!=='disable'&&!!(room.value?.review_required||optionalReview.value));
const name=ref(origin?.name||''),vendor=ref(origin?.vendor||''),paper=ref(origin?.paper||props.source?.paper||'');
const description=ref(origin?.description||''),reason=ref(''),required=ref<string[]>([...(origin?.required||mainFields)]);
const block=ref(origin?.block||''),tags=ref((origin?.tags||[]).join(', '));
const initial=props.source?.config||origin?.config;
const layoutId=ref(initial?'':(props.catalog.personal?.[0]?.id||''));
const personal=computed(()=>props.catalog.personal?.find((p:any)=>p.id===layoutId.value));
const config=computed(()=>personal.value?.config||initial);
const zones=computed(()=>Object.keys(config.value?.zones||{}).map(k=>labels[k]));
let live=true,request='',key='';
async function submit(){
 if(!live||busy.value||!reason.value.trim()||!scope.value)return;
 const data:any={scope:scope.value,operation:props.operation,reason:reason.value.trim()};
 if(needsReview.value)data.review=true;
 if(room.value?.policy_version!==undefined)data.policy_version=room.value.policy_version;
 if(props.entry)Object.assign(data,{id:props.entry.id,version:props.entry.version});
 if(props.restore)data.restore=props.restore.version;
 if(editing){
  if(!config.value||!name.value.trim())return;
  data.fields={name:name.value.trim(),vendor:vendor.value.trim(),paper:paper.value,
    ...((block.value.trim()||tags.value.trim())?{block:block.value.trim(),tags:tags.value.split(/[,，;；\n]/).map((s:string)=>s.trim()).filter(Boolean)}:{}),
    description:description.value.trim(),required:[...required.value],
    ...(personal.value?{personal:{id:personal.value.id,version:personal.value.version}}:{config:config.value})}
 }
 const fingerprint=JSON.stringify(data);
 if(fingerprint!==request){request=fingerprint;key=crypto.randomUUID()}
 busy.value=true;error.value='';
 try{
  const saved=await props.api('title-blocks/standards',{...data,key});
  if(live)emit('saved',saved)
 }catch(e:any){
  if(live){error.value=e.message;if([401,403,404].includes(e.status))emit('close',true)}
 }finally{if(live)busy.value=false}
}
onMounted(()=>form.value?.showModal());
onBeforeUnmount(()=>{live=false;form.value?.close()});
</script>
<template>
 <dialog class="standard-form" ref="form" aria-labelledby="standard-title" @cancel.prevent="!busy&&emit('close')">
  <form @submit.prevent="submit">
   <header><h2 id="standard-title">{{names[operation]}}</h2><button type="button" :disabled="busy" aria-label="关闭模板设置" @click="emit('close')">×</button></header>
   <fieldset :disabled="busy">
    <div class="map-line">
     <div class="map"><TitleLayoutMap :config="config"/></div>
     <div><strong>{{config?.area?'标题栏范围':'分字段定位'}} · {{zones.length?zones.length+' 个固定字段':'按图签标签定位字段'}}</strong>
      <span v-if="zones.length">{{zones.join('、')}}</span>
      <small>仅共享框位、识别设置与检查要求。不会共享制版原图、字段读数或个人模板。</small>
     </div>
    </div>
    <template v-if="editing">
     <div class="group">
      <label>共享资料区<select v-model="scope" :disabled="!!entry||!!source"><option v-for="s in options" :key="s.id" :value="s.id">{{s.name}}</option></select></label>
      <label>模板名称<input v-model="name" required maxlength="60" placeholder="如 电机零件图 A4 横向"></label>
      <label>版式来源<select v-model="layoutId" :disabled="!!source">
       <option v-if="initial" value="">{{source?'当前图面的框选位置':'保留模板现有位置'}}</option>
       <option v-for="p in catalog.personal" :value="p.id" :key="p.id">{{p.name}} · 个人 v{{p.version}}</option>
      </select></label>
      <label>适用图幅<select v-model="paper"><option value="">不限图幅，核对宽高比</option>
       <option v-for="size in catalog.papers" :key="size" :value="size">{{size}}</option></select></label>
     </div>
     <label>供应商或版式标识（选填）<input v-model="vendor" maxlength="60" placeholder="如 内部、供应商代号；留空为通用"></label>
     <label>匹配 CAD 块名（选填）<input v-model="block" maxlength="100" placeholder="如 MECH_FRAME"></label>
     <label>匹配属性标记（选填）<input v-model="tags" maxlength="1500" placeholder="同一块需全部包含，如 DWGNO,TITLE,REV"></label>
     <small>用于智能匹配。多个标记以逗号分隔，最多 16 个。没有 CAD 条件时按实测图幅和图签位置判断。</small>
     <label>版式说明（选填）<input v-model="description" maxlength="200" placeholder="如 右下角六行标题栏"></label>
     <div class="standard-checks">
      <b>成套检查的必填字段</b>
      <div><label v-for="(title,k) in labels" :key="k">
       <input type="checkbox" :value="k" v-model="required" :disabled="['code','title','revision'].includes(k)">{{title}}
      </label></div>
     </div>
     <small>按公司和所选资料区共享。新版不会改变进行中的识别和已确认的核对记录。</small>
    </template>
    <template v-else>
     <p>{{entry.scope_name}} · {{entry.name}} v{{entry.version}}</p>
     <p v-if="restore">将以 v{{restore.version}} 的位置和检查要求生成 v{{entry.version+1}}。保留当前启用状态。</p>
     <p v-else-if="operation==='disable'">停用后不能用于新任务，已有记录和已开始的识别保留。</p>
     <p v-else>启用后本资料区有权的设计人员可以在单张或整套识别时使用。</p>
    </template>
    <div v-if="operation!=='disable'" class="review-choice">
     <strong v-if="room?.review_required">本资料区要求文控复核</strong>
     <label v-else><input type="checkbox" v-model="optionalReview">提交文控独立复核</label>
     <small>{{needsReview?'本次只提交申请，文控通过后生成新版本。可在企业图框模板的「我的申请」中查看及撤回。':'本资料区允许直接保存。也可先申请复核，供另一位有权的文控人员办理。'}}</small>
    </div>
    <label>变更依据<textarea v-model="reason" rows="2" required maxlength="500" placeholder="说明发布、调整或变更原因，模板使用人可见"></textarea></label>
    <p v-if="error" role="alert" class="error">{{error}}</p>
    <footer><button type="button" @click="emit('close')">取消</button>
     <button class="primary" :disabled="!scope||!reason.trim()||editing&&(!name.trim()||!config)">{{busy?'正在保存…':needsReview?'提交复核申请':'确认'+names[operation]}}</button></footer>
   </fieldset>
  </form>
 </dialog>
</template>
<style scoped>
.standard-form{color:#153d48;border:0;border-radius:12px;padding:0;width:min(610px,95vw);max-height:92dvh;overflow:auto;box-shadow:0 20px 75px #17344038}
.standard-form::backdrop{background:#112f426b}
.standard-form header,.map-line,.standard-form footer{display:flex;align-items:center;gap:13px}
.standard-form header{padding:14px 20px;border-bottom:1px solid var(--edge);justify-content:space-between}
.standard-form h2{font-size:18px;margin:0}
.standard-form header button{font-size:20px;border:0;padding:3px 9px}
.standard-form fieldset{border:0;min-width:0;padding:16px 20px 20px;margin:0;display:grid;gap:12px}
.standard-form .map-line{background:#f1f7f8;padding:12px;border-radius:8px;font-size:14px}
.map{flex:none;width:115px;height:75px}
.map-line span,.standard-form small{display:block;color:#536b76;line-height:1.6;font-size:12px;margin:2px 0;overflow-wrap:anywhere}
.standard-form .group{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.standard-form label{display:grid;min-width:0;gap:5px;margin:0;color:#34535e;font-size:13px;font-weight:500}
.standard-form :is(input,textarea,select){font-size:14px;min-width:0;max-width:100%;margin:0;min-height:38px;padding:6px 9px}
.standard-checks b{display:block;margin:0 0 7px;font-size:13px}
.standard-checks>div{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
.standard-checks label{display:flex;align-items:center;flex-direction:row}
.standard-checks input[type=checkbox]{width:16px;height:16px;min-height:0}
.review-choice{padding:11px 13px;background:#edf6f4;border-radius:7px;color:#10675d;font-size:13px}
.review-choice label{display:flex;gap:7px;align-items:center;flex-direction:row;color:#11564f}
.review-choice input[type=checkbox]{width:16px;height:16px;min-height:0}
.standard-form footer{padding:0;justify-content:flex-end;margin:0}
@media(max-width:560px){.standard-form .group{grid-template-columns:1fr}.standard-checks>div{grid-template-columns:repeat(3,1fr)}.map{width:85px;height:60px}.standard-form fieldset{padding:12px}}
</style>
