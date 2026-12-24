<script setup lang="ts">
import {ref,watch,onBeforeUnmount} from 'vue';
const props=defineProps<{api:any;download?:any;user:any;row?:any;epoch:number}>();
const emit=defineEmits(['changed']);
const opened=ref(false),pending=ref(false),error=ref(''),data=ref<any>(null);
const number=ref(''),recipient=ref(''),note=ref(''),filter=ref(''),outstanding=ref(!props.row),cursor=ref('');
const pages=ref<string[]>([]);let generation=0,active=true,receipt:any=null;
const states:Record<string,string>={REGISTERED:'已编号，尚未发放',ISSUED:'已发放，待签收',SIGNED:'已签收，待回收',RETURNED:'已确认收回',CANCELLED:'未发放，编号已取消'};
const actions:Record<string,string>={ISSUED:'登记实物已发放',SIGNED:'确认本人收到此份纸本',RETURNED:'登记已收回此份纸本',CANCELLED:'取消未发放编号'};
function mayAct(copy:any,stage:string){
 if(stage==='SIGNED')return copy.active_release&&copy.mine&&copy.status==='ISSUED';
 if(!copy.manager)return false;
 if(stage==='ISSUED')return copy.active_release&&copy.status==='REGISTERED';
 if(stage==='CANCELLED')return copy.status==='REGISTERED';
 return stage==='RETURNED'&&['ISSUED','SIGNED'].includes(copy.status)
}
const base=()=>props.row?'paper-copies/distributions/'+props.row.id:'paper-copies/';
function clear(){generation++;data.value=null;error.value='';pending.value=false}
function reset(){clear();opened.value=false;number.value='';recipient.value='';note.value='';filter.value='';outstanding.value=!props.row;cursor.value='';pages.value=[];receipt=null}
watch(()=>[props.user.id,props.user.role,props.row?.id],reset,{flush:'sync'});
watch(()=>props.epoch,()=>{if(opened.value)void read()},{flush:'sync'});
watch(()=>[filter.value,outstanding.value],()=>{clear();cursor.value='';pages.value=[]},{flush:'sync'});
onBeforeUnmount(()=>{active=false;reset()});
async function read(){
 clear();const t=generation;pending.value=true;
 try{const p=new URLSearchParams({serial:filter.value,after:cursor.value,outstanding:outstanding.value?'1':'0'});
 const result=await props.api(base()+'?'+p);if(active&&t===generation)data.value=result
 }catch(e:any){if(active&&t===generation)error.value=e.message}finally{if(active&&t===generation)pending.value=false}
}
function toggle(){if(opened.value){reset();return}opened.value=true;void read()}
async function page(next:boolean){if(next){if(!data.value?.next)return;pages.value.push(cursor.value);cursor.value=data.value.next}else{if(!pages.value.length)return;cursor.value=pages.value.pop()!}await read()}
async function write(target:any,stage?:string){
 if(pending.value||!data.value?.enabled||!note.value.trim())return;
 const t=generation,path=stage?'paper-copies/'+target.id+'/events':base();
 const payload=stage?{stage,expected:target.status,reason:note.value.trim()}:{serial:number.value.trim(),recipient_id:Number(recipient.value),reason:note.value.trim()};
 const identity=JSON.stringify([path,payload]);if(receipt?.identity!==identity)receipt={identity,key:crypto.randomUUID()};
 pending.value=true;error.value='';
 try{await props.api(path,{...payload,key:receipt.key});if(!active||t!==generation)return;
  receipt=null;note.value='';number.value='';emit('changed');
 }catch(e:any){if(active&&t===generation){const message=e.message;await read();if(active&&opened.value)error.value=message}}
 finally{if(active&&t===generation)pending.value=false}
}
async function printPDF(copy:any){
 if(pending.value||!props.download)return;const t=generation;pending.value=true;error.value='';
 try{await props.download('paper-copies/'+copy.id+'/print',copy.serial+'.pdf',{},()=>active&&t===generation&&opened.value)}
 catch(e:any){if(active&&t===generation){const message=e.message;await read();if(active&&opened.value)error.value=message}}
 finally{if(t===generation)pending.value=false}
}
</script>
<template><section class="paper-panel"><button @click="toggle">{{opened?'收起':row?'查看本单纸质受控副本':'打开纸质副本跨分发台账'}}</button>
 <div v-if="opened"><h3>{{row?'本单纸质副本':'纸质副本台账'}}</h3><p>编号、获取打印文件、实物发放、本人签收和文控回收分别记录。电子签收或系统下载不会改变纸本状态。</p>
 <div class="paper-filters"><label>副本编号<input v-model="filter" maxlength="64" :disabled="pending"></label><label><input type="checkbox" v-model="outstanding" :disabled="pending">只看已发放未收回</label><button :disabled="pending" @click="read">查询 / 刷新</button></div>
 <p v-if="pending">正在核对…</p><p role="alert" v-if="error">{{error}}</p>
 <template v-if="data"><p v-if="!data.enabled">本部署未启用纸本制度，只读查看已有记录。</p>
 <template v-if="data.enabled"><label>本次办理依据<input v-model="note" :disabled="pending" maxlength="500" placeholder="填写经手情况，例如领用单号或实物交接地点"></label>
 <fieldset v-if="row?.issuer&&data.can_register" :disabled="pending"><legend>新登记一份固定正式纸本</legend><label>终身唯一的副本编号<input v-model="number" maxlength="64" placeholder="例如 P-2026-0123"></label><label>指定接收人<select v-model="recipient"><option value="">请选择</option><option v-for="r in row.recipients.filter((r:any)=>r.active)" :key="r.user_id" :value="String(r.user_id)">{{r.user__username}}</option></select></label><button :disabled="!number.trim()||!recipient||!note.trim()" @click="write(null)">登记编号，生成带编号 PDF</button></fieldset></template>
 <p v-if="!data.items.length">当前条件下没有可查副本。</p>
 <article v-for="copy in data.items" :key="copy.id"><strong>{{copy.serial}} · {{states[copy.status]}}</strong><p>{{copy.title}} · 接收人 {{copy.recipient}} · 分发编号 {{copy.distribution_id}}</p>
 <a :href="'/?verify='+copy.id" target="_blank" rel="noopener" class="button">核验本件状态</a>
 <details><summary>查看交接历史及打印依据</summary><p>{{new Date(copy.registered_at).toLocaleString('zh-CN')}} · {{copy.registered_by}} · 登记编号 · {{copy.reason}}</p><p v-for="e in copy.events" :key="e.stage">{{new Date(e.at).toLocaleString('zh-CN')}} · {{e.actor}} · {{actions[e.stage]}} · {{e.reason}}</p><p>固定发布 {{copy.release_id}} · 打印文件 SHA-256 {{copy.pdf_sha256}}</p></details>
 <div class="paper-filters" v-if="data.enabled"><button v-if="download && copy.manager && copy.active_release && copy.status==='REGISTERED'" :disabled="pending" @click="printPDF(copy)">获取此编号的打印 PDF</button>
 <template v-for="stage in Object.keys(actions)" :key="stage"><button v-if="mayAct(copy,stage)" :disabled="pending||!note.trim()" @click="write(copy,stage)">{{actions[stage]}}</button></template></div></article>
 <div><button :disabled="pending||!pages.length" @click="page(false)">上一页</button><button :disabled="pending||!data.next" @click="page(true)">下一页</button></div>
 </template></div></section></template>
<style scoped>.paper-panel{margin:12px 0;padding:12px;border:1px solid #d9e2ea;border-radius:8px}.paper-panel article,.paper-panel fieldset{border:1px solid #d9e2ea;padding:12px;margin:12px 0;overflow-wrap:anywhere}.paper-filters{display:flex;align-items:end;flex-wrap:wrap;gap:8px;margin:8px 0}.paper-panel label{margin:6px 8px 6px 0}.paper-panel input:not([type=checkbox]),.paper-panel select{display:block}.paper-panel [role=alert]{color:#aa3024}</style>
