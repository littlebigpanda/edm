<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount,watch} from 'vue';
const props=defineProps<{api:any,id:string}>();
const link=ref<any>(null),busy=ref(false),error=ref(''),copied=ref(false);let active=true,generation=0;
async function load(){const ticket=++generation;link.value=null;error.value='';copied.value=false;busy.value=true;
 try{const value=await props.api('documents/'+props.id+'/drawing-link');if(active&&ticket===generation)link.value=value}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)busy.value=false}
}
async function copy(){const value=link.value;if(!value)return;error.value='';copied.value=false;
 try{await navigator.clipboard.writeText(value.url);if(active&&link.value===value)copied.value=true}
 catch{if(active&&link.value===value)error.value='未能自动复制，请选中下方地址手动复制'}
}
watch(()=>props.id,load);onMounted(load);onBeforeUnmount(()=>{active=false;generation++;link.value=null});
</script>
<template><section class="panel drawing-link-card"><div class="panel-heading"><h3>正式图纸查阅链接</h3><button :disabled="busy" @click="load">重新核对</button></div><p v-if="busy">正在核对正式版与访问权限…</p><p v-if="error" class="error" role="alert">{{error}}</p><template v-if="link"><div class="drawing-link-body"><img :src="link.qr_url" width="180" height="180" alt="打开当前正式图纸的二维码"><div><strong>{{link.namespace}} / {{link.code}}</strong><p>打开后显示当前正式发布版，新版发布后仍使用此地址。接收人须登录，并具有图纸查看权限。</p><label>查图地址<input :value="link.url" readonly @focus="($event.target as HTMLInputElement).select()"></label><div class="actions"><button @click="copy">{{copied?'已复制链接':'复制链接'}}</button><a class="button" :href="link.path" target="_blank" rel="noopener">打开查图页</a><a class="button" :href="link.qr_url" download="drawing-link.svg">保存二维码</a></div></div></div><p v-if="link.local_only" class="notice">当前地址仅在本机可访问；手机扫码需使用公司内网可访问的系统地址。</p><p class="muted">此入口用于查看在线正式图纸，不校验纸面副本版本。固定批次请使用“原领用 / 当前返工配套图”。</p></template></section></template>
