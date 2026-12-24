<script setup lang="ts">
import CadRanges from './CadRanges.vue';
import {computed,ref,onMounted,onBeforeUnmount} from 'vue';
const props=defineProps<{jobs:any[];api:any;download:any}>();
const emit=defineEmits(['close']);
const form=ref<HTMLDialogElement>(),pending=ref(false),error=ref(''),notice=ref(''),plan=ref<any>(),checked=ref(false);
const allowSplit=props.jobs.length===1&&/\.dwg$/i.test(props.jobs[0].filename);
const mode=ref(allowSplit&&props.jobs[0].panel_count>1?'split':'name');
const ranges=ref<number[][]>();
const pattern=ref('{图号}-{名称}-{版本}');
const labels=['图号','名称','版本','材料','张次','原名','序号','框号'];
const ready=computed(()=>!!plan.value?.token&&checked.value&&!pending.value);
let alive=true;
function reset(){checked.value=false;plan.value=null;error.value=notice.value=''}
function append(label:string){pattern.value+='{'+label+'}';reset()}
async function preview(){
 if(pending.value)return;
 reset();pending.value=true;
 const request={...(ranges.value&&mode.value==='split'?{ranges:ranges.value}:{}),mode:mode.value,pattern:pattern.value,jobs:props.jobs.map(j=>({id:j.id,generation:j.generation}))};
 try{
  const result=await props.api('title-blocks/cad/preview',request);
  if(!alive)return;
  if(!result.rows?.length||result.rows.some((r:any)=>!request.jobs.some(j=>r.id===j.id&&r.generation===j.generation))
    ||request.jobs.some(j=>!result.rows.some((r:any)=>r.id===j.id))||
    (mode.value==='split'?result.rows.length<2:result.rows.length!==request.jobs.length))
   throw Error('预览与所选图纸不符，请刷新后重试');
  plan.value=result;
  if(!result.token)error.value='请按下面提示调整命名或重新核对图纸。'
 }catch(e:any){if(alive)error.value=e.message}
 finally{if(alive)pending.value=false}
}
async function commit(jobs:boolean){
 if(!ready.value||jobs&&mode.value!=='split')return;
 pending.value=true;notice.value=error.value='';
 const payload={token:plan.value.token,confirmed:true};
 try{
  if(jobs){
   const result=await props.api('title-blocks/cad/jobs',payload);
   if(alive)emit('close','共 '+result.jobs.length+' 个拆图任务，本次新增 '+result.created+' 个。请在待建档列表核对图号和图面。')
  }else{
   await props.download('title-blocks/cad/download',mode.value==='split'?'DWG拆图.zip':'图纸命名副本.zip',payload,()=>alive&&!document.hidden);
   if(alive)notice.value='已生成 ZIP，含文件对照表。原件保持不变。'
  }
 }catch(e:any){if(alive){reset();error.value=e.message}}
 finally{if(alive)pending.value=false}
}
onMounted(()=>form.value?.showModal());
onBeforeUnmount(()=>{alive=false;form.value?.close()});
</script>
<template>
 <dialog ref="form" aria-label="拆图与批量命名" @cancel.prevent="!pending&&emit('close')">
  <header><h2>拆图与批量命名</h2><button :disabled="pending" @click="emit('close')">关闭</button></header>
  <fieldset :disabled="pending">
   <div class="switcher">
    <button :aria-pressed="mode==='name'" @click="mode='name';reset()">原件副本 · {{jobs.length}} 份</button>
    <button :aria-pressed="mode==='split'" :disabled="!allowSplit" @click="mode='split';reset()">DWG 自动拆图</button>
   </div>
   <p v-if="mode==='split'">仅处理模型空间 2 至 8 个独立闭合图框。输出为 2010 格式 DWG，逐框重新打开并比对实体与画面。跨框、外部参照和不支持的对象会阻止输出。</p>
   <p v-else>按列表顺序为副本命名，保留原件、扩展名和档案编号。多页文件按当前核对页取值，导出完整文件。装配配套引用不会自动重写。拆图请只选一份 DWG。</p>
   <CadRanges v-if="mode==='split'" :api="api" :job="jobs[0]" :disabled="pending" :ranges="ranges" @change="ranges=$event;reset()"/>
   <label>名称规则<input v-model="pattern" maxlength="120" @input="reset"></label>
   <div class="chips"><button v-for="key in labels" :key="key" :disabled="key==='框号'&&mode!=='split'" @click="append(key)">＋{{key}}</button></div>
   <div class="chips"><button @click="pattern='{图号}-{名称}-{版本}';reset()">图号-名称-版本</button>
    <button @click="pattern='{序号}-{图号}-{名称}';reset()">序号-图号-名称</button>
    <button @click="pattern='{序号}-{原名}';reset()">序号-原名</button>
    <button class="primary" :disabled="!pattern.trim()" @click="preview">预览方案</button>
   </div>
   <p v-if="error" role="alert" class="warn">{{error}}</p>
   <section v-if="plan">
    <h3>输出明细 · {{plan.rows.length}} 份</h3>
    <article v-for="(r,i) in plan.rows" :key="i">
     <small>{{r.source}} · 第 {{r.page}} 页 {{r.index?' · 第 '+r.index+' 框':''}}</small>
     <strong>{{r.name||'无法命名'}}</strong>
     <span v-if="r.error" class="warn">{{r.error}}</span>
     <small v-if="r.geometry">{{r.geometry.bounds.join(' / ')}} · {{r.geometry.entities}} 个实体 · 矢量比对通过 · {{r.geometry.view_sha256.slice(0,16)}}…</small>
    </article>
    <label v-if="plan.token" class="check"><input type="checkbox" v-model="checked">已核实图号、文件名和各图框归属。输出仅供复核，正式使用前须用 CAD 检查。</label>
    <div class="switcher"><button class="primary" :disabled="!ready" @click="commit(false)">下载 ZIP 和对照表</button>
     <button v-if="mode==='split'" :disabled="!ready" @click="commit(true)">拆图转待建档</button>
    </div>
   </section>
   <p v-if="pending" role="status">正在核验原件和输出，请稍候…</p><p v-if="notice" role="status">{{notice}}</p>
  </fieldset>
 </dialog>
</template>
<style scoped>
dialog{width:min(780px,94vw);max-height:92dvh;border:0;border-radius:12px;color:#163c47;padding:0;overflow:auto;overflow-wrap:anywhere}
dialog::backdrop{background:#122f4199}
header,.switcher,.chips,.check{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header{position:sticky;top:0;background:white;justify-content:space-between;border-bottom:1px solid #dde6ea;padding:13px 20px}
h2,h3{margin:0;font-size:17px}fieldset{border:0;padding:18px 20px;min-width:0}
.switcher button[aria-pressed=true]{background:#08675e;color:white}
p,article{padding:10px 12px;background:#eff7f6;line-height:1.65;font-size:14px;border-radius:6px}
article{margin:6px 0;border-left:3px solid #27877d}small,strong,.warn{display:block}.warn{color:#9e4117}
.chips{margin:10px 0}.chips button{font-size:13px;padding:6px 9px;min-height:34px}.check{margin:14px 0;font-size:13px}
.check input{width:auto;margin:0}section{margin-top:18px}
</style>
