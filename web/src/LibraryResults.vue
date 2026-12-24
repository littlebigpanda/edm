<script setup lang="ts">
import {computed,ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue';
import EdmIcon from './EdmIcon.vue';
import LibraryPreview from './LibraryPreview.vue';
const props=defineProps<{
 user:any;api:any;items:any[];states:Record<string,string>;basket:any[];page:number;pages:number;total:number;
 sort:string;busy:boolean;dirty:boolean;ready:boolean;canBatch:boolean;queryKey:string
}>();
const emit=defineEmits(['page','sort','open','toggle','favorite','all','remove-page','basket','query']);
const sorts:Record<string,string>={
 newest:'最近建档',oldest:'最早建档',checked_desc:'最近检入',checked_asc:'最早检入',released_desc:'最近发布',released_asc:'最早发布',
 recent:'最近查看',code:'图号升序',code_desc:'图号降序',title:'名称升序',title_desc:'名称降序',status:'状态升序',status_desc:'状态降序'
};
const choices=[
 {id:'scope',label:'资料区与归属',width:156},{id:'category',label:'分类',width:110},
 {id:'files',label:'附件格式',width:118},{id:'checked',label:'检入时间',width:134},
 {id:'author',label:'检入人',width:102},{id:'checkout',label:'检出情况',width:124},
 {id:'created',label:'建档时间',width:132},{id:'released',label:'当前发布时间',width:136},{id:'source',label:'来源核验',width:108},
];
const columns=computed(()=>choices.filter(c=>props.user.role!=='production'||c.id!=='checkout'));
type Layout={version:1;mode:'auto'|'cards'|'table';compact:boolean;fields:string[]};
const defaults=():Layout=>({version:1,mode:'auto',compact:false,fields:['scope','files','checked']});
const layout=ref<Layout>(defaults()),warning=ref(''),editing=ref(false),preview=ref<any>(null);
const root=ref<HTMLElement>(),jump=ref<number>(props.page);
const key=computed(()=>/^[1-9][0-9]*$/.test(String(props.user.id))?'edm.library.v1.'+props.user.id+'.'+props.user.role:'');
const identity=computed(()=>[key.value,props.user.role_generation,props.queryKey,props.page].join('/'));
const visible=computed(()=>layout.value.fields.map(key=>columns.value.find(c=>c.id===key)!).filter(Boolean));
const width=computed(()=>464+(props.canBatch?41:0)+visible.value.reduce((v,c)=>v+c.width,0));
const available=ref(0);
const cards=computed(()=>layout.value.mode==='cards'||(layout.value.mode==='auto'&&available.value>0&&available.value<width.value));
let observer:ResizeObserver|undefined;
const unchecked=computed(()=>props.dirty||props.busy||!props.ready);
const selected=computed(()=>new Set(props.basket.map(item=>item.iteration_id)));
const selectable=computed(()=>props.items.filter(d=>d.selected_iteration_id));
const selectedCount=computed(()=>selectable.value.filter(d=>selected.value.has(d.selected_iteration_id)).length);
const all=computed(()=>!!selectable.value.length&&selectedCount.value===selectable.value.length);
const stamp=(date:string)=>date?new Date(date).toLocaleString('sv-SE',{year:'numeric',month:'2-digit',day:'2-digit',
 hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Shanghai'}):'—';
const version=(row:any)=>row.revision+(row.iteration?'.'+row.iteration:'');
const names:Record<string,string>={NEW:'正常新建',VERIFIED:'已核验',UNVERIFIED:'待核验'};
const sortColumn=(key:string)=>key==='created'?['oldest','newest']:['checked','released'].includes(key)?[key+'_asc',key+'_desc']:[key,key+'_desc'];
function sortDirection(key:string){
 const [asc,desc]=sortColumn(key);
 return props.sort===asc?'ascending':props.sort===desc?'descending':'none'
}
function order(field:string){
 const [asc,desc]=sortColumn(field);
 emit('sort',props.sort===asc?desc:asc)
}
function normalize(value:any):Layout{
 if(value?.version!==1||!Array.isArray(value.fields))return defaults();
 const valid=columns.value.map(c=>c.id);
 return {version:1,mode:['auto','cards','table'].includes(value.mode)?value.mode:'auto',compact:value.compact===true,
  fields:[...new Set<string>(value.fields.filter((k:any)=>valid.includes(k)))]}
}
function read(){
 layout.value=defaults();warning.value='';editing.value=false;
 if(!key.value||typeof window==='undefined')return;
 try{const value=window.localStorage.getItem(key.value);if(value)layout.value=normalize(JSON.parse(value))}
 catch{warning.value='无法读取显示设置，已使用默认布局。'}
}
function save(next:Partial<Layout>){
 layout.value=normalize({...layout.value,...next});warning.value='';
 if(!key.value||typeof window==='undefined')return;
 try{window.localStorage.setItem(key.value,JSON.stringify(layout.value))}
 catch{warning.value='浏览器无法保存显示设置，本次调整仅在此页面生效。'}
}
function toggle(key:string){
 const fields=layout.value.fields;
 save({fields:fields.includes(key)?fields.filter(k=>k!==key):[...fields,key]})
}
function move(from:number,step:number){
 const fields=[...layout.value.fields],to=from+step;
 if(from<0||from>=fields.length||to<0||to>=fields.length)return;
 fields.splice(to,0,fields.splice(from,1)[0]);save({fields})
}
function go(n:number){
 if(props.busy||!Number.isInteger(n)||n<1||n>props.pages){jump.value=props.page;return}
 emit('page',n)
}
function focusList(){void nextTick(()=>root.value?.scrollIntoView?.({block:'start'}))}
watch(key,read,{immediate:true});
watch(identity,()=>{preview.value=null;jump.value=props.page},{flush:'sync'});
watch(()=>props.page,focusList);
watch(()=>[props.items,props.dirty],()=>{preview.value=null},{flush:'sync'});
onMounted(()=>{
 if(!root.value||typeof ResizeObserver==='undefined')return;
 observer=new ResizeObserver(([entry])=>{available.value=entry.contentRect.width});
 observer.observe(root.value)
});
onBeforeUnmount(()=>{observer?.disconnect();preview.value=null});
</script>

<template>
 <section ref="root" class="library-results panel" aria-label="图纸查询结果" :aria-busy="busy" :class="{cards,compact:layout.compact}">
  <div class="result-toolbar">
   <div class="result-overview">
    <span v-if="ready" role="status">{{total?((page-1)*50+1)+'–'+Math.min(page*50,total):0}} / {{total}} 份</span>
    <span v-else role="status">{{busy?'查询中…':'结果待刷新'}}</span>
    <button v-if="basket.length" class="basket-toggle" @click="emit('basket')">已选 {{basket.length}} 个版本 · 批量操作</button>
    <button v-else-if="canBatch&&selectable.length" class="select-page" :disabled="unchecked" @click="emit('all')">选择本页</button>
   </div>
   <div class="result-options">
    <select aria-label="排序" :value="sort" :disabled="busy" @change="emit('sort',($event.target as HTMLSelectElement).value)">
     <option v-for="(name,key) in sorts" :key="key" :value="key">{{name}}</option>
    </select>
    <button type="button" :aria-expanded="editing" @click="editing=!editing"><EdmIcon name="columns"/>显示设置</button>
   </div>
  </div>
  <div v-if="editing" class="display-options">
   <div class="layout-options">
    <div class="basis-switch" role="group" aria-label="显示方式">
     <button v-for="c in (['auto','table','cards'] as const)" type="button" :key="c" :aria-pressed="layout.mode===c" @click="save({mode:c})">
      {{({auto:'自动适配',table:'表格',cards:'卡片'})[c]}}
     </button>
    </div>
    <label class="checkbox"><input type="checkbox" :checked="layout.compact" @change="save({compact:!layout.compact})">紧凑行距</label>
    <button @click="save(defaults())">恢复默认</button><button class="primary" @click="editing=false">收起设置</button>
   </div>
   <div class="layout-options" aria-label="可选列">
    <strong>显示列</strong>
    <label v-for="c in columns" :key="c.id" class="checkbox"><input type="checkbox" :checked="layout.fields.includes(c.id)" @change="toggle(c.id)">{{c.label}}</label>
   </div>
   <div v-if="visible.length>1" class="layout-options">
    <strong>列顺序</strong>
    <div v-for="(c,i) in visible" :key="c.id" class="move-column">
     <button :aria-label="c.label+' 前移'" :disabled="i===0" @click="move(i,-1)"><EdmIcon name="left"/></button>
     {{c.label}}
     <button :aria-label="c.label+' 后移'" :disabled="i===visible.length-1" @click="move(i,1)"><EdmIcon name="right"/></button>
    </div>
   </div>
   <p>图号、名称、版本与状态始终显示。浏览器只按账号和岗位记住布局，检索条件可在“我的常用”保存。</p>
  </div>
  <p v-if="warning" class="layout-warning" role="status">{{warning}}</p>
  <div v-if="!items.length" class="empty">
   <h3>{{busy?'正在查询图纸…':ready?'没有符合条件的资料':'尚未取得查询结果'}}</h3>
   <p v-if="ready">{{user.role==='production'?'请核对检索条件，或联系文控确认正式版与授权。':'可以修改条件或重置筛选，再检查资料区和版本依据。'}}</p>
   <button v-else-if="!busy" @click="emit('query')">重新查询</button>
  </div>
  <div v-else class="table-region" role="region" aria-label="文档列表" tabindex="0">
   <table class="library-table" :style="{'--table-min':width+'px'}">
    <thead><tr>
     <th v-if="canBatch" class="pick">
      <input type="checkbox" aria-label="选择本页已检入版本" :checked="all" :indeterminate="selectedCount>0&&!all"
       :disabled="!selectable.length||unchecked" @change="emit(all?'remove-page':'all')">
     </th>
     <th class="name-col" :aria-sort="sortDirection(sort.startsWith('code')?'code':'title')">
      <button @click="order('title')" :disabled="busy">文档名称 <span>{{sort==='title'?'↑':sort==='title_desc'?'↓':''}}</span></button>
      <span aria-hidden="true"> / </span><button @click="order('code')" :disabled="busy">图号 <span>{{sort==='code'?'↑':sort==='code_desc'?'↓':''}}</span></button>
     </th>
     <th class="version-cell">所选版本<small v-if="sort.startsWith('released_')">发布日期</small><small v-else-if="user.role!=='production'&&items[0]?.query_basis!=='released'">当前正式版</small></th>
     <th class="status-cell" :aria-sort="sortDirection('status')">
      <button :disabled="busy" @click="order('status')">状态 {{sort==='status'?'↑':sort==='status_desc'?'↓':''}}</button>
     </th>
     <th v-for="col in visible" :key="col.id" :style="{width:col.width+'px'}" :aria-sort="['created','checked','released'].includes(col.id)?sortDirection(col.id):undefined">
      <button v-if="['created','checked','released'].includes(col.id)" :disabled="busy" @click="order(col.id)">{{col.label}} {{sortDirection(col.id)==='ascending'?'↑':sortDirection(col.id)==='descending'?'↓':''}}</button>
      <template v-else>{{col.label}}</template>
     </th>
     <th class="row-tools">操作</th>
    </tr></thead>
    <tbody>
     <tr v-for="d in items" :key="d.id" :class="{chosen:selected.has(d.selected_iteration_id)}" @click="!unchecked&&emit('open',d)">
      <td v-if="canBatch" class="pick" @click.stop>
       <input type="checkbox" :aria-label="'选择 '+d.code+' 的查询版本'" :disabled="!d.selected_iteration_id||unchecked"
              :checked="selected.has(d.selected_iteration_id)" @change="emit('toggle',d)">
      </td>
      <td class="name-col">
       <button class="open-row" :disabled="unchecked" @click.stop="emit('open',d)">
        <EdmIcon name="file"/>
        <span><strong>{{d.title}}</strong><small>{{d.namespace}} / {{d.code}}<template v-if="d.legacy_code"> · 旧号 {{d.legacy_code}}</template></small>
         <small v-if="d.verification==='UNVERIFIED'" class="waiting">待核验来源</small>
         <small v-if="d.checkout&&!layout.fields.includes('checkout')&&d.query_basis!=='released'" class="lock-label">
          <EdmIcon name="lock"/>{{d.checkout.mine?'我':d.checkout.owner}}{{d.checkout.expired?'的检出已过期':'已检出'}}
         </small>
        </span>
       </button>
      </td>
      <td class="version-cell">
       <strong>{{version(d)}}</strong>
       <small v-if="user.role!=='production'&&d.query_basis!=='released'">{{d.current_revision?'正式 '+d.current_revision:'未发布'}}</small>
       <small v-if="sort.startsWith('released_')&&!layout.fields.includes('released')&&d.released_at" class="short-date" :title="'发布时间 '+stamp(d.released_at)">{{stamp(d.released_at).slice(0,10)}}</small>
      </td>
      <td class="status-cell">
       <span class="badge" :class="d.status.toLowerCase()">{{d.approval_stage==='REVIEW'?'待审核':states[d.approval_stage||d.status]||d.status}}</span><small v-if="!d.iteration">未检入</small>
      </td>
      <td v-for="col in visible" :key="col.id" class="optional" :data-label="col.label">
       <span v-if="col.id==='scope'">{{d.scope}}<small>{{d.owner}}</small></span>
       <span v-else-if="col.id==='category'">{{d.category||'—'}}</span>
       <span v-else-if="col.id==='files'" class="format-list">
        <template v-if="d.file_count">
         <span v-for="format in d.formats" :key="format">{{format}}</span>
        </template><template v-else>—</template>
       </span>
       <span v-else-if="col.id==='checked'">{{stamp(d.checked_at)}}</span>
       <span v-else-if="col.id==='author'">{{d.author||'—'}}</span>
       <span v-else-if="col.id==='checkout'">{{d.checkout?(d.checkout.expired?'已过期 · ':'检出 · ')+d.checkout.owner:'未检出'}}</span>
       <span v-else-if="col.id==='created'">{{stamp(d.created_at)}}</span>
       <span v-else-if="col.id==='released'">{{stamp(d.released_at)}}</span>
       <span v-else-if="col.id==='source'">{{names[d.verification]||'—'}}</span>
      </td>
      <td class="row-tools" @click.stop>
       <div>
        <button :aria-pressed="d.favorite" :aria-label="(d.favorite?'取消收藏 ':'收藏 ')+d.code" :title="d.favorite?'取消收藏':'收藏'"
                class="star" :disabled="unchecked" @click="emit('favorite',d)"><EdmIcon name="star"/></button>
        <button :aria-label="'速览 '+d.code" :disabled="unchecked||!d.selected_iteration_id" @click="preview=d">速览</button>
       </div>
      </td>
     </tr>
    </tbody>
   </table>
  </div>
  <div class="result-footer" v-if="total">
   <small>{{basket.length?'已选版本跨页保留，清单最多 50 个。':'勾选固定版本可加入下载清单。'}}</small>
   <div class="pagination">
    <button :disabled="busy||page<=1" @click="go(page-1)">上一页</button>
    <form v-if="pages>1" @submit.prevent="go(jump)">
     <input v-model.number="jump" aria-label="前往页码" :disabled="busy" type="number" min="1" :max="pages" required> / {{pages}}
     <button type="submit" :disabled="busy">跳转</button>
    </form><span v-else>1 / 1</span>
    <button :disabled="busy||page>=pages" @click="go(page+1)">下一页</button>
   </div>
  </div>
  <LibraryPreview v-if="preview" :api="api" :user="user" :items="items" :initial="preview.id" :states="states"
    @close="preview=null" @refresh="preview=null;emit('query')" @open="(row:any,file:string)=>{preview=null;emit('open',row,file)}"/>
 </section>
</template>
