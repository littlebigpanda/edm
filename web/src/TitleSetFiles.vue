<script setup lang="ts">
import {ref} from 'vue';
import EdmIcon from './EdmIcon.vue';
const props=defineProps<{files:File[];other:number;maxMB?:number;disabled?:boolean}>();
const emit=defineEmits(['update:files']);
const error=ref(''),dragging=ref(false);
function add(raw:FileList|null|undefined){
 dragging.value=false;error.value='';
 if(!raw||props.disabled)return;
 const next=[...props.files,...Array.from(raw)];
 if(next.length+props.other>20){error.value='一套最多 20 份原件，请减少选择。';return}
 if(next.reduce((n,f)=>n+f.size,0)>(props.maxMB??200)*1024*1024){error.value='所选原件总量超过上限。';return}
 for(const f of next){
  if(!/\.(pdf|dwg|dxf|png|jpe?g|tiff?|webp)$/i.test(f.name)||!f.size||f.size>(/\.(pdf|dwg|dxf)$/i.test(f.name)?20:30)*1024*1024){
   error.value=f.name+' 为空、格式不支持或超出单文件限额。此次选择未加入。';return;
  }
 }
 emit('update:files',next)
}
function choose(event:Event){const control=event.target as HTMLInputElement;add(control.files);control.value=''}
</script>
<template>
 <div class="set-files">
  <label class="drop" :class="{dragging}" @dragover.prevent="dragging=true" @dragleave="dragging=false" @drop.prevent="add($event.dataTransfer?.files)">
   <EdmIcon name="transfers"/><b>{{files.length?'继续添加文件':'选择文件或拖放到这里'}}</b>
   <span>支持合订 PDF、多帧 TIFF 和二维 DWG 布局</span>
   <input type="file" aria-label="选择成套原件" multiple :disabled="disabled" accept=".pdf,.dwg,.dxf,.png,.jpg,.jpeg,.tif,.tiff,.webp" @change="choose">
  </label>
  <small>每套最多 20 份、200 MiB、500 页。PDF、独立二维 DWG 和 DXF 每份 20 MiB 以内，扫描图片每份 30 MiB 以内。</small>
  <p class="error" role="alert" v-if="error">{{error}}</p>
  <ul v-if="files.length">
   <li v-for="(f,index) in files" :key="index"><span>{{f.name}} <small>{{(f.size/1024/1024).toFixed(2)}} MiB</small></span>
    <button type="button" :disabled="disabled" :aria-label="'移除 '+f.name" @click="error='';emit('update:files',files.filter((_,i)=>i!==index))">移除</button>
   </li>
  </ul>
 </div>
</template>
<style scoped>
.set-files{min-width:0;font-size:13px;overflow-wrap:anywhere}
.set-files .drop{cursor:pointer;display:flex;position:relative;align-items:center;flex-direction:column;gap:4px;background:#f4faf9;border:1px dashed #87b8b0;border-radius:8px;padding:20px 10px;margin:0 0 6px}
.drop b{font-size:15px;color:#12645e}.drop span,.set-files small{color:#526f7a;font-weight:400;font-size:12px;line-height:1.65}
.drop svg{height:23px;width:23px;color:#0b756b;margin-bottom:3px}.drop input{position:absolute;opacity:0;inset:0;margin:0;width:100%;height:100%;cursor:pointer}
.set-files .drop:is(:hover,:focus-within,.dragging){border-color:#00695b;background:#e5f7f2;box-shadow:0 0 0 2px #c7e7e1}
.set-files ul{list-style:none;margin:10px 0;padding:0;max-height:245px;overflow:auto}
.set-files li{display:flex;justify-content:space-between;align-items:center;gap:8px;border-top:1px solid #e0e9ec;padding:6px 0}
.set-files li button{font-size:12px;padding:5px 8px;flex:none}
</style>
