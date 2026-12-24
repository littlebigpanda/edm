<script setup lang="ts">
import {ref} from 'vue';
const props=defineProps<{api:(path:string,data?:any)=>Promise<any>,required:boolean}>();
const emit=defineEmits(['saved','cancel','logout']);
const oldPassword=ref(''),newPassword=ref(''),confirmation=ref(''),error=ref(''),pending=ref(false);
async function save(){
 if(pending.value)return;pending.value=true;error.value='';
 try{const value=await props.api('account/password',{old_password:oldPassword.value,new_password:newPassword.value,confirmation:confirmation.value});oldPassword.value='';newPassword.value='';confirmation.value='';emit('saved',value)}
 catch(e:any){error.value=e.message}finally{pending.value=false}
}
</script>
<template><div class="account-page"><form class="login-card" @submit.prevent="save"><h1>修改密码</h1><p>{{required?'账号使用初始或重置密码，请设置自己的密码后继续。':'修改后保留当前会话，其他设备需要使用新密码重新登录。'}}</p><fieldset :disabled="pending"><label>当前密码<input v-model="oldPassword" type="password" autocomplete="current-password" maxlength="128" required></label><label>新密码<input v-model="newPassword" type="password" autocomplete="new-password" minlength="12" maxlength="128" required></label><label>确认新密码<input v-model="confirmation" type="password" autocomplete="new-password" minlength="12" maxlength="128" required></label><p class="muted">使用至少 12 位密码，避免纯数字、常见密码和与账号相似的内容。</p><p v-if="error" class="error" role="alert">{{error}}</p><button class="primary">{{pending?'正在保存…':'保存新密码'}}</button><button v-if="!required" type="button" @click="emit('cancel')">取消</button><button type="button" @click="emit('logout')">退出登录</button></fieldset></form></div></template>
