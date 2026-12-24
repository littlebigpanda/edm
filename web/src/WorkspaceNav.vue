<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue';
import EdmIcon from './EdmIcon.vue';

const props=defineProps<{boot:any;user:any;nav:string;roleName:string;busy:boolean;demo:boolean;unread:number;incomplete:boolean}>();
const emit=defineEmits<{go:[target:string],account:[],logout:[]}>();
type Link=[key:string,title:string,icon:string,hidden?:boolean];
const groups=computed(()=>{
 const access=props.boot.actions||[];
 const items:{title:string;links:Link[]}[]=[
  {title:'图纸与文档',links:[
   ['library','图纸文档库','library',!access.includes('view')&&!access.includes('create')],['content-search','文档正文检索','search',!access.includes('view')],
   ['titles','图框与标题栏','title-block',!['view','preview','edit'].every(key=>access.includes(key))],
   ['title-sets','成套图纸识别','title-sets',!['view','preview','edit','create'].every(key=>access.includes(key))],
   ['standards','企业图框模板','standards',!props.boot.manage&&!['view','preview','publish'].every(key=>access.includes(key))&&!['view','preview','edit','create'].every(key=>access.includes(key))],
   ['processing','图纸处理','processing',!access.includes('view')||!access.includes('preview')],
   ['verify','副本核验','verify',!access.includes('view')||!access.includes('preview')],
   ['updates','关注与图纸动态','updates',!access.includes('view')],
   ['draft-bin','草稿回收站','bin',!access.includes('edit')]]},
  {title:'任务与协作',links:[
   ['workbench','我的待办','workbench',!access.includes('view')],['tracking','审批跟踪 / 催办','tracking',!access.includes('view')],
   ['issues','图纸问题反馈','issues',!access.includes('view')],
   ['collaboration','协同 / 分发 / 接口','collaboration']]},
  {title:'工程资料',links:[
   ['transfers','续传 / 原件迁移','transfers',!access.includes('edit')],
   ['import','图纸清单迁移','import',!access.includes('create')],
   ['engineering','物料 / BOM / 变更','engineering',!access.includes('view')],
   ['manufacturing','制造 / 配置 / 生效','manufacturing',!access.includes('view')&&!access.includes('manufacturing_use')]]},
  {title:'管理',links:[
   ['users','用户管理','users',!props.boot.manage],['companies','公司管理','companies',!props.boot.manage],
   ['configuration','部门与业务配置','configuration',!props.boot.manage],
   ['admin','资料授权','admin',!props.boot.manage],
   ['audit','操作审计','audit',!props.boot.audit],['operations','运行状态','operations',!props.boot.manage],
   ['backups','备份与恢复','backups',!props.boot.manage]]}
 ];
 return items.map(g=>({...g,links:g.links.filter(row=>!row[3])})).filter(g=>g.links.length)
});
const extra:Record<string,string>={
 'issue-due-notices':'问题办理提醒','execution-notices':'落实动态','approval-due-notices':'图纸审批期限提醒',
 'distribution-due-notices':'图纸分发期限提醒','distribution-reminders':'分发催办','issue-notices':'问题动态',
 drawing:'正式图纸查阅','void-review':'作废审批'
};
const current=computed(()=>groups.value.flatMap(g=>g.links).find(row=>row[0]===props.nav)?.[1]||extra[props.nav]||'工作空间');
const compact=ref(false),drawer=ref<HTMLDialogElement>(),menu=ref(''),tools=ref<HTMLElement>();
let media:MediaQueryList|undefined;
function close(){menu.value='';if(compact.value&&drawer.value?.open)drawer.value.close()}
function responsive(){close();compact.value=!!media?.matches}
function select(key:string){if(props.busy)return;close();emit('go',key)}
function outside(e:Event){if(!tools.value?.contains(e.target as Node))menu.value=''}
function escape(){
 const prior=menu.value;close();
 if(prior)tools.value?.querySelector<HTMLButtonElement>('[data-menu="'+prior+'"]')?.focus()
}
function toggle(key:string){menu.value=menu.value===key?'':key}
watch(()=>[props.user.id,props.nav],close);
onMounted(()=>{
 media=window.matchMedia('(max-width: 940px)');responsive();media.addEventListener('change',responsive);
 document.addEventListener('pointerdown',outside);document.addEventListener('focusin',outside)
});
onBeforeUnmount(()=>{
 media?.removeEventListener('change',responsive);
 document.removeEventListener('pointerdown',outside);document.removeEventListener('focusin',outside)
});
</script>

<template>
 <component :is="compact?'dialog':'aside'" ref="drawer" class="workspace-nav" aria-label="工作空间导航"
            @click.self="compact&&close()">
  <div class="nav-inner">
   <div class="nav-logo">
    <span class="brand-mark">ED</span><div>EDM<small>工程资料管理</small></div>
    <button v-if="compact" type="button" aria-label="关闭导航" @click="close"><EdmIcon name="close"/></button>
   </div>
   <nav aria-label="主要功能">
    <section v-for="g in groups" :key="g.title">
     <strong>{{g.title}}</strong>
     <button v-for="[key,title,icon] in g.links" :key="key" type="button" :disabled="busy"
             :aria-current="nav===key?'page':undefined" @click="select(key)">
      <EdmIcon :name="icon"/>{{title}}
     </button>
    </section>
   </nav>
   <div class="nav-environment"><i/>{{demo?'本地演示':'受控工程资料库'}}</div>
  </div>
 </component>
 <header class="workspace-header" @keydown.esc="escape">
  <div class="workspace-title">
   <button v-if="compact" type="button" aria-label="打开导航" @click="drawer?.showModal()"><EdmIcon name="menu"/></button>
   <span v-if="!compact">工作空间</span><EdmIcon v-if="!compact" name="right"/><strong>{{current}}</strong>
  </div>
  <div ref="tools" class="workspace-tools">
   <button type="button" class="messages" data-menu="messages" :aria-expanded="menu==='messages'"
           :aria-label="'消息中心，'+unread+' 条未读'+(incomplete?'，部分待刷新':'')" @click="toggle('messages')">
    <EdmIcon name="bell"/><span>消息中心</span><b v-if="unread">{{unread>99?'99+':unread}}</b>
    <i v-if="incomplete" title="部分消息待刷新">!</i>
   </button>
   <div class="menu-panel messages-panel" v-show="menu==='messages'">
    <div class="menu-heading">消息中心 <small>{{unread?unread+' 条未读':incomplete?'部分待刷新':'暂无未读'}}</small></div>
    <div @click="!busy&&close()"><slot/></div>
   </div>
   <button type="button" class="account" data-menu="account" :aria-expanded="menu==='account'"
           :aria-label="'账号菜单，'+user.name+'，'+roleName" @click="toggle('account')">
    <b>{{user.name.slice(0,1)}}</b><span>{{user.name}}<small>{{roleName}}</small></span><EdmIcon name="down"/>
   </button>
   <div v-if="menu==='account'" class="menu-panel account-panel">
    <div class="menu-heading">{{user.name}}<small>{{roleName}}</small></div>
    <button type="button" :disabled="busy" @click="close();emit('account')"><EdmIcon name="lock"/>修改密码</button>
    <button type="button" :disabled="busy" @click="close();emit('logout')"><EdmIcon name="right"/>退出</button>
   </div>
  </div>
 </header>
</template>

<style scoped>
.workspace-nav{position:fixed;inset:0 auto 0 0;background:#143641;width:var(--nav-size);height:100dvh;color:#fff;border:0;padding:0;margin:0;z-index:22}
dialog.workspace-nav{width:268px;max-width:88vw;max-height:100dvh}
dialog.workspace-nav::backdrop{background:#102d405c}
.nav-inner{height:100%;display:flex;flex-direction:column}
.nav-logo{display:flex;align-items:center;gap:11px;padding:18px 20px;font-size:18px;font-weight:700;letter-spacing:.4px}
.nav-logo small{display:block;font-size:11px;letter-spacing:1.5px;font-weight:400;color:#abc6cf}
.nav-logo .brand-mark{width:36px;height:36px;border-radius:9px;background:#138e86}
.nav-logo button{margin-left:auto;border:none;background:#274954;padding:8px;color:#fff}
nav{overflow-y:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:#476571 transparent;padding:0 12px 10px;flex:1}
nav section+section{margin-top:12px}
nav strong{font-size:11px;font-weight:500;letter-spacing:1px;color:#99b5c0;display:block;padding:6px 12px}
nav button{display:flex;color:#d2e3e8;border:0;background:transparent;width:100%;height:39px;line-height:1.4;border-radius:6px;padding:0 12px;gap:12px;justify-content:flex-start;margin:2px 0;font-size:13px}
nav button:hover{background:#204955;color:white}
nav button:disabled{opacity:.85;cursor:progress}
nav button[aria-current]{font-weight:600;color:white;background:#17645f;box-shadow:inset 3px 0 #6bdbbf}
nav button[aria-current] svg{color:#9ef6e6}
nav button:focus-visible{outline:2px solid #91e2da;outline-offset:0}
.nav-environment{border-top:1px solid #36545f;margin:0 16px;padding:14px 4px;display:flex;align-items:center;gap:9px;font-size:12px;color:#b8cdd3}
.nav-environment i{display:inline-block;border-radius:50%;width:7px;height:7px;background:#55cfad}
.workspace-header,.workspace-title,.workspace-tools,.menu-heading{display:flex;align-items:center;gap:10px;min-width:0}
.workspace-header{position:sticky;top:0;z-index:20;justify-content:space-between;border-bottom:1px solid #dbe5e8;background:white;min-height:60px;padding:6px var(--gutter);color:#49616b}
.workspace-title{font-size:13px}
.workspace-title strong{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-weight:600}
.workspace-title span{color:#647984;flex:none}
.workspace-title svg{color:#77929b;width:14px}
.workspace-tools{flex:none;position:relative}
.workspace-tools>button,.workspace-title button{border:0;background:transparent;color:#314f59;padding:5px 8px;font-size:13px}
.workspace-title button{padding:9px 6px}
.workspace-title button svg{width:21px;height:21px;color:#20525b}
.workspace-tools>button:hover,.workspace-title button:hover,.workspace-tools>button[aria-expanded=true]{background:#eff6f6}
.workspace-tools .account{gap:9px;text-align:left;line-height:1.45;padding-right:0;max-width:230px;overflow-wrap:anywhere}
.account>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.account>b{border-radius:50%;background:#ddf2ee;color:#12655f;width:32px;height:32px;display:grid;place-items:center;flex-shrink:0}
.account>svg{width:14px}
.account small{display:block;font-size:11px;color:#56717c}
.messages:after{content:"";border-left:1px solid #dbe5e8;height:22px;margin-left:12px}
.messages b,.messages i,.messages-panel :deep(.text-button strong){border-radius:10px;background:#bd432f;color:#fff;font-size:11px;min-width:19px;line-height:19px;text-align:center;padding-inline:5px;font-style:normal}
.menu-panel{position:absolute;top:calc(100% + 7px);right:0;z-index:21;width:min(300px,calc(100vw - 26px));max-height:calc(100dvh - 78px);overflow:auto;padding:8px;border:1px solid #dbe4e6;border-radius:10px;background:white;box-shadow:0 10px 32px #142d4024;overflow-wrap:anywhere}
.menu-heading{font-size:14px;font-weight:600;padding:8px 12px 11px;justify-content:space-between;border-bottom:1px solid #e4ebed;margin-bottom:6px}
.menu-heading small{font-weight:400;color:#57717b;flex-shrink:0;font-size:12px}
.account-panel button,.messages-panel :deep(.text-button){display:flex;width:100%;margin:0;justify-content:space-between;align-items:center;padding:9px 12px;color:#284650;font-size:14px;border:0;text-align:left}
.account-panel button{justify-content:flex-start;gap:10px}
.messages-panel :deep(.text-button:hover){background:#ecf7f6}
@media(min-width:941px) and (max-height:780px){.nav-logo{padding:13px 18px}nav section+section{margin-top:6px}nav button{height:35px}}
@media(max-width:640px){.workspace-header{min-height:54px}.workspace-title,.workspace-tools{gap:5px}.account>span,.messages>span,.messages:after{display:none}.messages-panel,.account-panel{position:fixed;top:53px;right:12px}.workspace-tools .account{gap:1px}.workspace-title strong{font-size:14px}}
</style>
