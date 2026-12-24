<script setup lang="ts">
import {computed,ref} from 'vue';
import EdmIcon from './EdmIcon.vue';

const props=defineProps<{source?:any;canRetain:boolean;packet:any[];kept:string[];busy:boolean;
  maxFile:number;maxPacket:number;summary:string;warning:string}>();
const emit=defineEmits(['add','remove','retain','reset']);
const hovering=ref(false);
const uploaded=computed(()=>new Set(props.packet.map(f=>f.path)));
const eligible=computed<string[]>(()=>{
 if(!props.canRetain)return [];
 const paths=props.packet.map(f=>String(f.path||'').toLowerCase());
 return (props.source?.files||[]).filter((file:any)=>{
  if(['pdf','step'].includes(file.role)&&!file.pairing_note?.trim())return false;
  const original=String(file.path).toLowerCase();
  return !paths.some(path=>path===original||path.startsWith(original+'/')||original.startsWith(path+'/'));
 }).map((file:any)=>file.id);
});
function chooseAll(){
 if(!props.busy&&props.canRetain)emit('retain',[...eligible.value])
}
const formatSize=(size:number)=>size>=1024**2?(size/1024**2).toFixed(1)+' MiB':size>=1024?(size/1024).toFixed(1)+' KiB':size+' B';
const roles:Record<string,string>={native:'原件',pdf:'配套 PDF',step:'配套 STEP',reference:'参考附件'};
function select(input:HTMLInputElement){
 if(!props.busy&&input.files)emit('add',Array.from(input.files));
 input.value=''
}
function drop(event:DragEvent){
 hovering.value=false;
 if(!props.busy&&event.dataTransfer?.files.length)emit('add',Array.from(event.dataTransfer.files))
}
function toggle(id:string){emit('retain',props.kept.includes(id)?props.kept.filter(i=>i!==id):[...props.kept,id])}
</script>
<template>
 <section class="checkin-files">
  <p>可分次添加。单个新文件不超过 {{formatSize(maxFile)}}，新迭代最多 20 份、合计 {{formatSize(maxPacket)}}。大文件请使用断点续传。</p>
  <label class="add-files" :class="{hovering}" @dragover.prevent="hovering=true" @dragleave="hovering=false" @drop.prevent="drop">
   <span><EdmIcon name="transfers"/>选择文件或拖到此处</span>
   <input type="file" multiple :disabled="busy" aria-label="选择检入文件" @change="select($event.target as HTMLInputElement)">
  </label>
  <div v-if="source?.files.length" class="source-set">
   <h3>来源 {{source.label}}.{{source.number}} · {{source.files.length}} 份附件</h3>
   <template v-if="canRetain">
    <p>沿用的文件保持原路径、角色与配套说明。上传同路径文件后可一键沿用其余附件。</p>
    <div class="retain-set">
     <button type="button" :disabled="busy||!eligible.length" @click="chooseAll">沿用未修改附件（{{eligible.length}}）</button>
     <button type="button" :disabled="busy||!kept.length" @click="emit('retain',[])">清空沿用</button>
     <small v-if="source.is_work_head&&!packet.length">仅更新技术属性时，可沿用全部附件。</small>
    </div>
   </template>
   <p v-else>请重新上传本次迭代的完整附件。装配、压缩包、CAD 核验来源及无原件下载权限的资料不能直接沿用。</p>
   <div class="source-row" v-for="f in source.files" :key="f.id">
    <label class="checkbox">
     <input v-if="canRetain" type="checkbox" :checked="kept.includes(f.id)" :aria-label="'沿用 '+f.path"
      :disabled="busy||(!kept.includes(f.id)&&!eligible.includes(f.id))" @change="toggle(f.id)">
     <span>{{f.path}}<small>{{roles[f.role]}} · {{formatSize(f.size)}}<template v-if="f.pairing_note"> · {{f.pairing_note}}</template></small></span>
    </label>
    <strong :class="kept.includes(f.id)?'kept':uploaded.has(f.path)?'changed':'omitted'">
     {{kept.includes(f.id)?'沿用原件':uploaded.has(f.path)?'同路径替换':'不带入'}}
    </strong>
   </div>
  </div>
  <div v-if="packet.length" class="packet-top"><h3>本次上传 · {{packet.length}} 份</h3>
   <button type="button" :disabled="busy" @click="emit('reset')">清空本次选择</button>
  </div>
  <article class="file-edit" v-for="(f,index) in packet" :key="f.uid||index">
   <div class="packet-top"><strong>{{f.file.name}}</strong><small>{{formatSize(f.file.size)}}</small>
    <button type="button" :disabled="busy" :aria-label="'移除 '+f.file.name" @click="emit('remove',index)">移除</button>
   </div>
   <div class="form-row">
    <label>原相对路径<input v-model="f.path" :disabled="busy" maxlength="240" required></label>
    <label>文件角色<select v-model="f.role" :disabled="busy">
     <option value="native">原生 CAD / 原件</option>
     <option v-if="/\.pdf$/i.test(f.file.name)" value="pdf">配套 PDF</option>
     <option v-if="/\.(step|stp)$/i.test(f.file.name)" value="step">配套 STEP</option>
     <option value="reference">参考附件</option>
    </select></label>
   </div>
   <label v-if="['pdf','step'].includes(f.role)">配套原件 / 配置核验说明
    <input v-model="f.pairing_note" :disabled="busy" maxlength="300" required placeholder="说明对应原件及配置">
   </label>
  </article>
  <div v-if="packet.length||kept.length" class="packet-summary" role="status">
   <strong>{{summary}}</strong>
   <p v-if="warning" class="packet-warning">{{warning}}</p>
  </div>
 </section>
</template>
<style scoped>
.checkin-files{font-size:13px;color:#4a626f;overflow-wrap:anywhere}
.checkin-files p{margin:6px 0 12px}
.checkin-files h3{margin:0;color:#1c424c}
.add-files{display:grid;place-items:center;position:relative;padding:19px;border-radius:8px;border:1px dashed #65a8a1;cursor:pointer;background:#f1fbf8;color:#116c65;margin:12px 0}
.add-files input{position:absolute;inset:0;opacity:0;cursor:pointer;width:100%;height:100%}
.add-files span{display:flex;align-items:center;gap:8px;font-size:14px}
.add-files:focus-within,.add-files.hovering{outline:2px solid #1c827c;background:#e1f5ee}
.source-set,.file-edit{border:1px solid #d6e4e7;border-radius:7px;padding:14px;margin-bottom:12px}
.source-set p{font-size:13px}
.source-row,.packet-top{display:flex;justify-content:space-between;align-items:center;gap:8px}
.source-row{border-top:1px solid #dfe7ea;padding:9px 0}
.source-row label{color:#254953;font-weight:600;min-width:0;font-size:13px;margin:0}
.source-row small{display:block;font-size:12px;font-weight:400;color:#536e7a}
.source-row strong{font-size:12px;flex:none}
.omitted,.packet-warning{color:#9d4d0a}
.kept{color:#096958}
.changed{color:#255399}
.packet-top{margin:0 0 10px}
.packet-top small{font-size:12px;color:#486671;white-space:nowrap}
.packet-top button{margin-left:auto;padding:5px 9px;font-size:13px;flex:none}
.file-edit label{margin:0;min-width:0;font-size:13px}
.file-edit label input,.file-edit label select{width:100%;height:38px;padding:5px 9px}
.file-edit .form-row{gap:10px}
.file-edit .form-row+label{margin-top:10px}
.packet-summary{background:#eff6f6;color:#23585a;padding:10px 14px;border-radius:7px}
.packet-summary p{margin-bottom:0}
.retain-set{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:8px 0}
.retain-set button{font-size:13px;min-height:36px;padding:6px 10px}
.retain-set small{color:#516b78}
</style>
