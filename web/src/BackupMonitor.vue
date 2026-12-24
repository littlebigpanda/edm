<script setup lang="ts">
import {computed,ref,watch} from 'vue'
const props=defineProps<{replica:any,api:(path:string,data?:any)=>Promise<any>,busy:boolean}>()
const emit=defineEmits<{changed:[]}>()
const editing=ref(false),pending=ref(false),target=ref(''),password=ref(''),error=ref(''),revision=ref(0)
const watchInfo=computed(()=>props.replica?.monitor)
const current=computed(()=>props.replica?.roots?.find((r:any)=>r.id===watchInfo.value?.root))
const online=computed(()=>!!current.value&&!current.value.unavailable)
function edit(){
 target.value=watchInfo.value?.root||''
 revision.value=props.replica.monitor_revision
 password.value='';error.value='';editing.value=true
}
watch(()=>props.replica?.active?.root,()=>{editing.value=false;password.value=''})
async function save(){
 if(props.busy||pending.value)return
 pending.value=true;error.value=''
 try{
  await props.api('backups',{action:'monitor_storage',root:target.value,password:password.value,revision:revision.value})
  editing.value=false;emit('changed')
 }catch(e:any){error.value=e.message}
 finally{password.value='';pending.value=false}
}
const size=(n:number)=>(n/1073741824).toFixed(1)+' GiB'
</script>
<template>
<section v-if="replica&&replica.monitor_revision!==undefined" class="panel watch-panel">
 <header><h2>外部存储监测</h2>
 <button v-if="!replica.active&&!editing" :disabled="busy" @click="edit">设置监测</button></header>
 <div v-if="watchInfo" class="watch-state">
  <strong>{{watchInfo.base}}</strong>
  <span :class="{'watch-warn':!online||!replica.online||current?.capacity_unavailable}">{{!replica.online?'监测服务离线':!current?'硬盘离线或挂载已变更':current.unavailable?'目录不可访问':current.capacity_unavailable?'容量暂不可用':!Number.isFinite(current.free)?'正在读取容量':'在线'}}</span>
  <template v-if="online&&Number.isFinite(current?.free)"><span>可用 {{size(current.free)}}</span><span v-if="current.total">总计 {{size(current.total)}}</span></template>
 </div>
 <p v-if="replica.active">正在监测当前同步目标。更改外部备份路径后，监测随之切换。</p>
 <p v-else>{{watchInfo?'只读监测中。':'尚未指定监测目标。'}}监测只检查挂载和容量，不创建目录、不传输文件。硬盘离线或空间不足时，管理员会收到站内提醒。</p>
 <form v-if="editing" @submit.prevent="save">
  <label>监测目标<select v-model="target" :disabled="pending">
   <option value="">停止独立监测</option>
   <option v-if="watchInfo&&!current" :value="watchInfo.root" disabled>{{watchInfo.base}}（离线）</option>
   <option v-for="r in replica.roots" :key="r.id" :value="r.id">{{r.base}} · {{r.fs}}</option>
  </select></label>
  <label>当前管理员密码<input type="password" required autocomplete="current-password" :disabled="pending" v-model="password"></label>
  <button type="button" :disabled="pending" @click="editing=false;password=''">取消</button>
  <button class="primary" :disabled="busy||pending||target===(watchInfo?.root||'')">保存监测设置</button>
  <p v-if="error" role="alert" class="error">{{error}}</p>
 </form>
</section>
</template>
<style scoped>
.watch-panel{padding:20px;display:grid;gap:12px;min-width:0;overflow-wrap:anywhere}
.watch-panel :is(header,form,.watch-state){display:flex;flex-wrap:wrap;align-items:center;gap:12px;min-width:0}
.watch-panel header{justify-content:space-between}
.watch-panel h2,.watch-panel p{margin:0}
.watch-panel p{font-size:13px;line-height:1.65;color:#526978}
.watch-panel p.error{color:#a73326}
.watch-panel form{align-items:end}
.watch-panel label{display:grid;gap:5px;min-width:0;max-width:100%}
.watch-panel select,.watch-panel input{min-width:0;max-width:100%}
.watch-state span:first-of-type{background:#def4eb;color:#126650;padding:4px 10px;border-radius:6px}
.watch-state span.watch-warn:first-of-type{background:#fff0dd;color:#914400}
</style>
