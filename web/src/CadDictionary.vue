<script setup lang="ts">
import {ref,computed,onBeforeUnmount} from 'vue';
import {labels} from './title_fields';
const props=defineProps<{api:any;catalog:any;busy:boolean}>();
const selected=ref<number>(),data=ref<any>(),rows=ref<any[]>([]),active=ref(true),reason=ref(''),msg=ref(''),error=ref(''),pending=ref(false);
const locked=computed(()=>props.busy||pending.value);
const dirty=computed(()=>!!data.value&&(reason.value||(data.value.version>0&&active.value!==data.value.active)||JSON.stringify(rows.value)!==JSON.stringify(data.value.rules)));
let serial=0,alive=true;
function populate(r:any){rows.value=r.rules.map((x:any)=>({...x}));active.value=r.version?r.active:true;reason.value=''}
async function request(save=false){
 if(!selected.value||locked.value||save&&!data.value?.manage)return;
 const n=++serial,s=selected.value;
 pending.value=true;error.value=msg.value='';
 try{
  const reply=await props.api('title-blocks/cad/dictionary'+(save?'':'?scope='+s),save?{version:data.value.version,scope:s,active:active.value,rules:rows.value,reason:reason.value}:undefined);
  if(!alive||n!==serial)return;
  if(reply.scope!==s)throw Error('返回的资料区已变化');
  data.value=reply;populate(reply);
  if(save)msg.value='已保存 v'+reply.version+'，新识别或重读时生效。'
 }catch(e:any){if(alive&&n===serial){if(e.status!==400){data.value=null;rows.value=[];reason.value=''}error.value=e.message}}
 finally{if(alive&&n===serial)pending.value=false}
}
function load(){data.value=null;rows.value=[];reason.value='';msg.value=error.value='';void request()}
onBeforeUnmount(()=>{alive=false;serial++})
</script>
<template>
 <details v-if="catalog.scopes.length" class="panel mapping">
  <summary>企业 CAD 属性映射字典</summary>
  <p>同一公司和资料区共用。填写 CAD 块名和属性标记，指定块优先于通用块 *。从「图框与标题栏」中的「图块属性」查看原标记。</p>
  <div class="controls">
   <select aria-label="字典资料区" v-model="selected" :disabled="locked||!!dirty" @change="load">
    <option :value="undefined" disabled>选择资料区</option>
    <option v-for="s in catalog.scopes" :key="s.id" :value="s.id">{{s.name}}</option>
   </select>
   <button v-if="selected" :disabled="locked" @click="load">{{dirty?'放弃修改并重载':'重新载入'}}</button>
   <b v-if="data">{{data.version?'v'+data.version+' · '+(data.active?'已启用':'已停用'):'尚未配置'}}</b>
  </div>
  <p v-if="error" role="alert" class="error">{{error}}</p><p v-if="msg" role="status">{{msg}}</p>
  <fieldset v-if="data" :disabled="locked||!data.manage">
   <div v-for="(row,i) in rows" :key="i" class="rule">
    <label>块名<input maxlength="100" v-model="row.block" placeholder="例如 MECH_FRAME"></label>
    <label>属性标记<input maxlength="100" v-model="row.tag" placeholder="例如 R20"></label>
    <label>对应字段<select v-model="row.field"><option v-for="(name,key) in labels" :value="key" :key="key">{{name}}</option></select></label>
    <button v-if="data.manage" @click="rows.splice(i,1)">移除</button>
   </div>
   <template v-if="data.manage">
    <div class="controls"><button :disabled="rows.length>=128" @click="rows.push({block:'*',tag:'',field:'code'})">添加映射</button>
     <label class="active"><input type="checkbox" v-model="active">启用字典</label>
    </div>
    <label>变更依据<input v-model="reason" maxlength="300" placeholder="说明规则来源和生效范围"></label>
    <button class="primary" :disabled="!rows.length||!reason.trim()" @click="request(true)">保存为新版本</button>
   </template>
  </fieldset>
  <p v-if="data&&!data.manage">当前可查看规则，修改需具备本区企业模板管理权限。</p>
  <details v-if="data?.history.length"><summary>最近 20 次版本记录</summary>
   <div class="controls" v-for="rev in data.history" :key="rev.version">
    <span>v{{rev.version}} · {{rev.rules.length}} 条 · {{rev.active?'启用':'停用'}} · {{rev.reason}}</span>
    <button :disabled="locked" @click="populate(rev);msg='已载入历史规则，请核对后另存新版本'">载入此版</button>
   </div>
  </details>
 </details>
</template>
<style scoped>
.mapping{padding:14px 18px;overflow-wrap:anywhere;font-size:14px;line-height:1.65;margin-bottom:12px}
.mapping summary{font-weight:600;cursor:pointer;color:#096a60}.mapping p{font-size:13px;color:#49626d}.mapping p.error{color:#a14316}
.controls{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin:10px 0}
.controls select{width:auto;max-width:100%}.rule{display:grid;grid-template-columns:1fr 1fr 1fr auto;gap:10px;align-items:end;margin:8px 0}
.mapping fieldset{padding:0;border:0;min-width:0}.mapping input,.mapping select,.mapping label{margin:0;min-width:0}
.active input{width:auto;margin-right:7px}.mapping button{min-height:38px;font-size:13px}.mapping button.primary{margin:10px 0}
@media(max-width:720px){.rule{grid-template-columns:1fr 1fr;background:#eef6f6;padding:9px}}
</style>
