<script setup lang="ts">
import {ref,onMounted,onBeforeUnmount} from 'vue';
const props=defineProps<{api:(path:string,data?:any,headers?:any,signal?:AbortSignal)=>Promise<any>}>();
const emit=defineEmits(['open','changed']);
const view=ref('unread'),kind=ref(''),page=ref(1),upper=ref<number|null>(null),data=ref<any>({items:[],total:0,unread:0,page_size:30}),watches=ref<any[]>([]);
const error=ref(''),notice=ref(''),pending=ref(false),loading=ref(false);
let active=true,generation=0,controller:AbortController|null=null;
const states:Record<string,string>={RELEASED:'已发布',SUPERSEDED:'已被新版替代',VOID:'已作废'};
const date=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
async function load(reset=false){
 if(reset){page.value=1;upper.value=null}
 const ticket=++generation;controller?.abort();controller=new AbortController();loading.value=true;error.value='';data.value={items:[],total:0,unread:0,page_size:30};watches.value=[];
 const path=view.value==='watches'?'document-watches':'document-notices?'+new URLSearchParams({box:view.value,kind:kind.value,page:String(page.value),...(upper.value===null?{}:{upper:String(upper.value)})});
 try{const result=await props.api(path,undefined,undefined,controller.signal);if(active&&ticket===generation){if(view.value==='watches')watches.value=result.items;else{data.value=result;upper.value=result.upper}}}
 catch(e:any){if(active&&ticket===generation)error.value=e.message}
 finally{if(active&&ticket===generation)loading.value=false}
}
function switchView(value:string){if(pending.value)return;view.value=value;notice.value='';load(true)}
async function mark(ids:number[]){
 if(pending.value||!ids.length)return;pending.value=true;error.value='';notice.value='';
 try{await props.api('document-notices/read',{ids:[...ids]});if(active){emit('changed');notice.value='所选动态已标记已读。';await load(true)}}
 catch(e:any){if(active){data.value={items:[],total:0,unread:0,page_size:30};error.value=e.message}}
 finally{if(active)pending.value=false}
}
async function stopFollowing(row:any){
 if(pending.value)return;const id=row.id;pending.value=true;error.value='';notice.value='';
 try{await props.api('document-watches/'+id+'/remove',{});if(active){emit('changed');notice.value='已取消关注。再次关注只接收之后的新动态。';await load(true)}}
 catch(e:any){if(active){watches.value=[];error.value=e.message}}
 finally{if(active)pending.value=false}
}
function open(row:any){if(!pending.value&&row.can_open&&row.iteration_id)emit('open',{document_id:row.document_id,iteration_id:row.iteration_id})}
onMounted(()=>load(true));onBeforeUnmount(()=>{active=false;generation++;controller?.abort();data.value={items:[],total:0,unread:0,page_size:30};watches.value=[]});
</script>
<template><div class="page-title"><div><div class="eyebrow">DOCUMENT UPDATES</div><h1>关注与图纸动态</h1><p>关注图纸后，接收之后的正式发布和作废动态。已读只表示读过消息，不代表审批、签收或纸质图回收。</p></div></div>
 <section class="panel document-updates"><div class="tabs"><button v-for="item in [['unread','未读动态'],['all','全部动态'],['watches','我的关注']]" :key="item[0]" :disabled="pending" :class="{active:view===item[0]}" @click="switchView(item[0])">{{item[1]}}</button></div>
 <div class="filters"><select v-if="view!=='watches'" v-model="kind" :disabled="pending" @change="load(true)"><option value="">全部事件</option><option value="RELEASED">正式发布</option><option value="VOID">正式版作废</option></select><button :disabled="pending||loading" @click="load(true)">{{loading?'正在刷新…':'刷新'}}</button><button v-if="view!=='watches'" :disabled="pending||loading||!data.items.some((row:any)=>!row.read_at)" @click="mark(data.items.filter((row:any)=>!row.read_at).map((row:any)=>row.id))">将本页未读标为已读</button></div>
 <p v-if="error" class="error" role="alert">{{error}}</p><p v-if="notice" class="notice" role="status">{{notice}}</p>
 <template v-if="view==='watches'"><p class="muted">每人最多关注 100 份。到图纸详情点击“关注版本动态”；收藏与关注分别管理。</p><article v-for="row in watches" :key="row.id" class="update-row"><div v-if="row.available"><strong>{{row.document.namespace}} / {{row.document.code}} · {{row.document.title}}</strong><p>当前可见版本 {{row.document.revision}}{{row.document.iteration?'.'+row.document.iteration:''}}</p></div><p v-else>此关注记录对应的图纸当前不可访问。</p><small>开始关注：{{date(row.created_at)}}</small><button :disabled="pending" @click="stopFollowing(row)">取消关注</button></article><p v-if="!watches.length&&!loading" class="muted">尚未关注图纸。</p></template>
 <template v-else><article v-for="row in data.items" :key="row.id" class="update-row" :class="{unread:!row.read_at}"><div class="action-row"><strong>{{row.kind==='VOID'?'正式版已作废':'正式版已发布'}} · {{row.namespace}} / {{row.code}} · {{row.revision}}</strong><span class="badge">{{row.read_at?'已读':'未读'}}</span></div><p>{{row.title}}</p><p v-if="row.kind==='VOID'" class="error">此版已作废，请停止使用并核对后续正式版。已下载或打印的副本需按企业流程处理。</p><p v-else>事件对应 {{row.revision}}.{{row.iteration}} · 当前状态：{{states[row.current_status]||row.current_status}} <strong v-if="row.current_release">· 当前正式版</strong></p><small>{{date(row.created_at)}} · {{row.actor}}</small><p v-if="!row.can_open" class="muted">当前仅可查看这条正式变更消息，原文件或历史版本仍按权限限制。</p><div class="action-row"><button v-if="row.can_open" :disabled="pending" @click="open(row)">查看事件对应版本</button><button v-if="!row.read_at" :disabled="pending" @click="mark([row.id])">标记已读</button></div></article>
 <p v-if="!data.items.length&&!loading" class="muted">当前没有符合条件的动态。关注前的历史事件不会补发。</p><div class="table-foot"><span>共 {{data.total}} 条 · 当前有 {{data.unread}} 条未读动态</span><div><button :disabled="pending||loading||page<=1" @click="page--;load()">上一页</button> {{page}} <button :disabled="pending||loading||page*data.page_size>=data.total" @click="page++;load()">下一页</button></div></div></template>
 </section></template>
<style scoped>.document-updates{padding:20px}.update-row{padding:18px 12px;border-bottom:1px solid #e1e7ed;overflow-wrap:anywhere}.update-row.unread{border-left:3px solid #246cbd;background:#f4f8fd}.update-row small{display:block;color:#617080;margin:8px 0}.update-row .action-row{gap:12px;flex-wrap:wrap}.update-row>button{margin-top:10px}</style>
