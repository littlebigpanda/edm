<script setup lang="ts">
import {computed,ref,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any;user:any}>();
const emit=defineEmits(['switched']);
const mine=ref<any>(null),people=ref<any[]>([]),target=ref(''),assignment=ref<any>(null);
const labels=ref<Record<string,string>>({}),extra=ref<string[]>([]),next=ref(''),reason=ref(''),basis=ref('');
const busy=ref(false),error=ref(''),note=ref(''),open=ref(false);
const manage=computed(()=>props.user?.actions?.includes('manage'));
const ordinary=computed(()=>['engineer','reviewer','approver','controller'].includes(props.user?.role));
const key='edm.post.change.v1';let live=true,timer:any,epoch=0;
const identity=()=>[props.user?.id,props.user?.role,props.user?.role_generation].join(':');
function broadcast(id:any){
 try{localStorage.setItem(key,JSON.stringify({id:String(id),stamp:Date.now()}))}catch{/* other sessions are fenced by the server */}
}
function storage(event:StorageEvent){
 if(event.key!==key||!event.newValue)return;
 try{if(JSON.parse(event.newValue).id===String(props.user?.id))emit('switched')}catch{}
}
async function current(){
 const who=props.user?.id;if(!who||!ordinary.value)return;
 try{const data=await props.api('role-pilot/mine');if(live&&who===props.user?.id){mine.value=data;labels.value=data.labels}}
 catch(e:any){if(live)error.value=e.message}
}
async function refreshAdmin(){
 const who=identity();try{const data=await props.api('role-pilot/users');if(live&&who===identity()&&manage.value){people.value=data.items;labels.value=data.labels}}
 catch(e:any){if(live&&who===identity())error.value=e.message}
}
async function inspect(){
 const ticket=++epoch,id=target.value;assignment.value=null;extra.value=[];basis.value='';error.value='';note.value='';
 if(!id)return;
 try{const data=await props.api('role-pilot/users/'+id);if(live&&ticket===epoch){assignment.value=data;extra.value=data.options.filter((p:string)=>p!==data.primary)}}
 catch(e:any){if(live&&ticket===epoch)error.value=e.message}
}
async function save(){
 if(busy.value||!assignment.value)return;
 const id=target.value,old=assignment.value.version;busy.value=true;error.value='';note.value='';
 try{const data=await props.api('role-pilot/users/'+id,{version:old,expected_state:assignment.value.expected_state,additional:extra.value,reason:basis.value});
 if(old!==data.version)broadcast(id);
 if(live&&target.value===id){assignment.value=data;extra.value=data.options.filter((p:string)=>p!==data.primary);basis.value='';note.value=old===data.version?'授权未变化':'已保存，原有登录需要重新验证'}}
 catch(e:any){if(live){assignment.value=null;error.value=e.message}}
 finally{if(live)busy.value=false}
}
async function switchPost(){
 if(busy.value||!mine.value)return;busy.value=true;error.value='';
 try{await props.api('role-pilot/switch',{version:mine.value.version,post:next.value,reason:reason.value});
 broadcast(props.user.id);if(live)emit('switched')}
 catch(e:any){if(live)error.value=e.message}finally{if(live)busy.value=false}
}
function show(e:Event){open.value=(e.target as HTMLDetailsElement).open;if(open.value){if(manage.value)refreshAdmin();else current()}}
function focus(){if(!document.hidden&&!busy.value)current()}
watch(target,inspect,{flush:'sync'});
watch(identity,()=>{++epoch;mine.value=null;assignment.value=null;people.value=[];extra.value=[];target.value='';reason.value='';basis.value='';next.value='';error.value='';note.value='';if(live)current()},{flush:'sync'});
onMounted(()=>{window.addEventListener('storage',storage);window.addEventListener('focus',focus);document.addEventListener('visibilitychange',focus);
 if(ordinary.value){current();timer=setInterval(focus,30000)}});
onBeforeUnmount(()=>{live=false;++epoch;clearInterval(timer);window.removeEventListener('storage',storage);window.removeEventListener('focus',focus);document.removeEventListener('visibilitychange',focus)});
</script>
<template><details v-if="manage||mine?.options?.length>1" class="post-panel" @toggle="show">
 <summary>{{manage?'试点岗位分配':'当前岗位 · '+(labels[mine?.active]||mine?.active)}}</summary>
 <p>每个账号同一时间只使用一个岗位。切换后所有设备需重新登录；在办任务保留原指派，请在换岗前核对待办。</p>
 <div v-if="manage"><label>普通业务账号<select v-model="target" :disabled="busy"><option value="">请选择</option><option v-for="p in people" :key="p.id" :value="String(p.id)">{{p.first_name}} · {{p.username}}</option></select></label>
 <button v-if="target" :disabled="busy" @click="inspect">重新核对</button>
 <div v-if="assignment"><p>主岗位 {{labels[assignment.primary]}} · 活动岗位 {{labels[assignment.active]}}</p>
 <fieldset :disabled="busy"><legend>附加岗位</legend><label v-for="(label,k) in labels" :key="k" v-show="k!==assignment.primary"><input v-model="extra" type="checkbox" :value="k">{{label}}</label></fieldset>
 <label>授权或撤回依据<input v-model="basis" maxlength="500"></label>
 <button :disabled="busy||!basis.trim()" @click="save">保存该账号的岗位授权</button></div></div>
 <div v-else-if="mine"><label>切换到<select v-model="next" :disabled="busy"><option value="">请选择</option><option v-for="p in mine.options.filter((v:string)=>v!==mine.active)" :key="p" :value="p">{{labels[p]}}</option></select></label>
 <label>切换原因<input v-model="reason" maxlength="500"></label><button :disabled="busy||!next||!reason.trim()" @click="switchPost">切换并退出登录</button></div>
 <p v-if="error" role="alert" class="error">{{error}}</p><p v-if="note" role="status">{{note}}</p>
</details></template>
<style scoped>.post-panel{padding:10px 16px;border:1px solid #d5e1e7;border-radius:6px;margin:8px 0;background:#fff}.post-panel label{display:inline-flex;gap:8px;align-items:center;margin:6px 12px 6px 0}.post-panel summary{cursor:pointer}.post-panel fieldset{border:1px solid #d5e1e7}</style>
