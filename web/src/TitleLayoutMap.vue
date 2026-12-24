<script setup lang="ts">
import {computed} from 'vue';
import {labels} from './title_fields';
const props=defineProps<{config:any}>();
const zones=computed(()=>Object.entries(props.config?.zones||{}).map(([name,box])=>({name,b:box as number[]})));
const area=computed(()=>props.config?.area);
</script>
<template>
 <svg v-if="config" class="layout-map" :viewBox="'0 0 10000 '+10000/config.aspect" role="img" aria-label="标题栏与字段位置示意图">
  <g :transform="'scale(1 '+1/config.aspect+')'">
   <rect x="25" y="25" width="9950" height="9950" fill="#fff" stroke="#b4c8d1" stroke-width="50"/>
   <rect x="340" y="400" width="9320" height="9200" fill="none" stroke="#afc4cf" stroke-width="45"/>
   <path d="M620 730h890m-890 215h470M620 8990h1230M620 9250h760" stroke="#c5d6dd" stroke-width="80"/>
   <rect v-if="area" :x="area[0]" :y="area[1]" :width="area[2]-area[0]" :height="area[3]-area[1]" fill="#c5e8e4" stroke="#14766d" stroke-width="75"/>
   <rect v-for="z of zones" :key="z.name" :x="z.b[0]" :y="z.b[1]" :width="z.b[2]-z.b[0]" :height="z.b[3]-z.b[1]" fill="#05786d" stroke="#fff" stroke-width="45"><title>{{labels[z.name]}}</title></rect>
  </g>
 </svg>
</template>
<style scoped>.layout-map{display:block;max-width:100%;width:100%;height:100%;min-height:48px}</style>
