<script setup lang="ts">
import {ref,computed,onMounted,onBeforeUnmount,watch,nextTick} from 'vue';
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
type Part={name?:string,children?:Part[]};
const props=defineProps<{id:string,url?:string,tree?:{roots?:Part[]}}>();const host=ref<HTMLDivElement>(),error=ref(''),loaded=ref(false);
const clip=ref(false),clipAxis=ref('x'),clipPosition=ref(50),measure=ref(false),distance=ref<number|null>(null),treeNodes=ref<any[]>([]),triangles=ref(0),warning=ref(''),focus=ref('');
const directions={
  iso:[1,1,1],front:[0,0,1],right:[1,0,0],back:[0,0,-1],left:[-1,0,0],top:[0,1,1e-6],bottom:[0,-1,1e-6]
 } as const;
 type ViewKey=keyof typeof directions;
 type Camera=THREE.PerspectiveCamera|THREE.OrthographicCamera;
 const orientation=ref<ViewKey|''>('iso'),orthographic=ref(false);
 const dimensions=ref<number[]>([]);
const partSize=ref<number[]>([]);
const partLabel=computed(()=>treeNodes.value.find(node=>node.id===focus.value)?.name||'');
function inMillimetres(size:THREE.Vector3){
 return [size.x,size.z,size.y].map(n=>Number((n*1000).toFixed(3)));
}
function revealPart(){
 void nextTick(()=>{host.value?.scrollIntoView?.({block:'nearest',inline:'nearest'})})
}
 const displayMode=ref<'shade'|'edges'|'wire'>('shade');
 const outlineLimit=100000;
let automaticFit=true,updatingCamera=false;
 const pointCount=ref(0);
 const canReload=ref(false);
 const FOV=42;
 let aspect=1,bounds:THREE.Box3|undefined;
 const outlines:THREE.LineSegments[]=[];
 const plane=new THREE.Plane(),raycaster=new THREE.Raycaster();let points:THREE.Vector3[]=[],markers:THREE.Group|undefined,pointerStart={x:0,y:0};
let renderer:THREE.WebGLRenderer,scene:THREE.Scene,camera:Camera,controls:OrbitControls,model:THREE.Group|undefined,frame=0,observer:ResizeObserver,aborted=false,loadGeneration=0,transfer:AbortController;
function invalidate(){
  if(aborted||frame||!renderer||!scene||!camera)return;
  frame=requestAnimationFrame(()=>{
   frame=0;
   if(aborted)return;
   controls?.update();
   renderer.render(scene,camera);
  });
 }
 function disposeModel(root:THREE.Object3D){
  const geometries=new Set<any>(),materials=new Set<any>(),textures=new Set<any>();
  root.traverse((object:any)=>{if(object.geometry)geometries.add(object.geometry);for(const material of (Array.isArray(object.material)?object.material:object.material?[object.material]:[])){materials.add(material);for(const value of Object.values(material) as any[])if(value?.isTexture)textures.add(value)}});
  for(const texture of textures)texture.dispose();
  for(const material of materials)material.dispose();
  for(const geometry of geometries)geometry.dispose();
}
function resetMeasurement(){pointCount.value=0;points=[];invalidate();distance.value=null;if(markers){scene?.remove(markers);disposeModel(markers);markers=undefined}}
function discardOutlines(){
  for(const line of outlines){line.removeFromParent();disposeModel(line)}
  outlines.length=0;
 }
 function clearModel(){
  discardOutlines();bounds=undefined;dimensions.value=[];partSize.value=[];orientation.value='iso';measure.value=false;
  clipAxis.value='x';clipPosition.value=50;displayMode.value='shade';resetMeasurement();
  if(model){scene?.remove(model);disposeModel(model);model=undefined}loaded.value=false;treeNodes.value=[];triangles.value=0;warning.value='';clip.value=false;focus.value=''}
function indexModel(parser?:any){
  if(!model)return;
  let count=0,visited=0;
  const nodes:any[]=[],names=new Map<string,number>();
  const stack:{object:THREE.Object3D;depth:number;part?:Part}[]=[{object:model,depth:-1,part:{children:props.tree?.roots}}];
  // Preserve glTF instances; XDE often stores OCCT label references in the node name.
  while(stack.length){
   const {object,depth,part}=stack.pop()!;
   if(++visited>10000||depth>100)throw Error('模型结构超过 100 层或 10000 节点浏览限额');
   const assoc=parser?.associations?.get(object);
   const raw=parser?.json?.nodes?.[assoc?.nodes];
   const meshName=parser?.json?.meshes?.[raw?.mesh??assoc?.meshes]?.name;
   const usable=(name:unknown):name is string=>typeof name==='string'&&name.trim()!==''&&!name.startsWith('=>');
   const sourceName=[raw?.name,meshName,object.name].find(usable);
   const follows=part?.children?.length===object.children.length&&(!usable(part.name)||!sourceName||sourceName===part.name);
   const name=sourceName||(follows&&usable(part?.name)?part.name:object.children.length?'装配组':'部件');
   if(depth>=0&&nodes.length<500){
    const occurrence=(names.get(name)||0)+1;names.set(name,occurrence);
    nodes.push({id:object.uuid,name:occurrence>1?name+' · '+occurrence:name,depth,visible:object.visible});
   }
   for(let k=object.children.length-1;k>=0;k--){
    stack.push({object:object.children[k],depth:depth+1,part:follows?part?.children?.[k]:undefined});
   }
  }
  model.traverse((object:any)=>{if(object.isMesh)count+=(object.geometry.index?.count||object.geometry.attributes.position?.count||0)/3});
  triangles.value=Math.floor(count);treeNodes.value=nodes;
   bounds=new THREE.Box3().setFromObject(model);
   const size=bounds.getSize(new THREE.Vector3());
   if(bounds.isEmpty()||!Number.isFinite(size.length())||size.length()===0||!count)throw Error('预览未包含有效三维网格');
   // The converter maps STEP (X,Y,Z) mm to glTF (X,Z,-Y) metres.
   dimensions.value=inMillimetres(size);
  if(count>2000000)throw Error('模型超过本地浏览 200 万三角形限额，请提供简化 STEP 或查看配套 PDF');
  if(count>500000)warning.value='较大网格，交互速度取决于本机显卡。';
  if(visited>501)warning.value+=' 结构树仅展示前 500 个节点。';
}
function setDisplay(value:'shade'|'wire'|'edges'){
  if(!model||!['shade','wire','edges'].includes(value)||value==='edges'&&triangles.value>outlineLimit)return;
  discardOutlines();
  const meshes:THREE.Mesh[]=[];
  model.traverse((object:any)=>{if(object.isMesh)meshes.push(object)});
  for(const mesh of meshes){
   for(const item of Array.isArray(mesh.material)?mesh.material:[mesh.material]){
    if('wireframe' in item){item.wireframe=value==='wire';item.needsUpdate=true}
   }
   if(value==='edges'){
    const line=new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry,22),
     new THREE.LineBasicMaterial({color:0x304e65,transparent:true,opacity:.75}));
    line.raycast=()=>{};mesh.add(line);outlines.push(line);
   }
  }
  displayMode.value=value;applyClip();
 }
 function applyClip(){
  if(!model)return;const box=bounds||new THREE.Box3().setFromObject(model),axis=clipAxis.value as 'x'|'y'|'z';
  const coordinate=THREE.MathUtils.lerp(box.min[axis],box.max[axis],Number(clipPosition.value)/100);
  plane.set(new THREE.Vector3(axis==='x'?1:0,axis==='y'?1:0,axis==='z'?1:0),-coordinate);
  model.traverse((object:any)=>{for(const material of (Array.isArray(object.material)?object.material:object.material?[object.material]:[])){material.clippingPlanes=clip.value?[plane]:[];material.clipShadows=true;material.needsUpdate=true}});
  resetMeasurement();
}
function syncVisibility(){
 if(!model)return;
 const visible=new Set<string>();
 model.traverseVisible(object=>visible.add(object.uuid));
 treeNodes.value.forEach(row=>{row.visible=visible.has(row.id)});
 resetMeasurement();
}
function showPath(part:THREE.Object3D){
 let cursor:THREE.Object3D|null=part;
 while(cursor&&cursor!==scene){cursor.visible=true;cursor=cursor.parent}
}
function toggleNode(id:string){
 const part=model?.getObjectByProperty('uuid',id),row=treeNodes.value.find(n=>n.id===id);
 if(!part||!row)return;
 if(row.visible)part.visible=false;else showPath(part);
 syncVisibility();
 if(!treeNodes.value.some(n=>n.id===focus.value&&n.visible))focus.value='';
}
function focusNode(id:string){
 const part=model?.getObjectByProperty('uuid',id);
 if(!part)return;
 showPath(part);
 if(!part.children.some(child=>child.visible))part.traverse(child=>{child.visible=true});
 focus.value=id;syncVisibility();fit();revealPart();
}
function isolate(id:string){
 const part=model?.getObjectByProperty('uuid',id);
 if(!model||!part)return;
 model.traverse(object=>{object.visible=false});
 part.traverse(object=>{object.visible=true});showPath(part);
 focus.value=id;syncVisibility();fit();revealPart();
}
function showAll(){
 if(!model)return;
 model.traverse(part=>{part.visible=true});
 focus.value='';syncVisibility();fit();revealPart();
}
function pickPoint(event:PointerEvent){
  if(!measure.value||!model||!renderer||Math.hypot(event.clientX-pointerStart.x,event.clientY-pointerStart.y)>5)return;
  const rect=renderer.domElement.getBoundingClientRect();if(!rect.width||!rect.height)return;
  raycaster.setFromCamera(new THREE.Vector2((event.clientX-rect.left)/rect.width*2-1,-(event.clientY-rect.top)/rect.height*2+1),camera);
  const hit=raycaster.intersectObject(model,true).find(hit=>{let object:THREE.Object3D|null=hit.object;while(object){if(!object.visible)return false;object=object.parent}return !clip.value||plane.distanceToPoint(hit.point)>=0});
  if(hit)addMeasurementPoint(hit.point);
}
function addMeasurementPoint(point:THREE.Vector3){
  if(!model||!scene||!point.toArray().every(Number.isFinite))return;
  if(points.length===2)resetMeasurement();points.push(point.clone());pointCount.value=points.length;invalidate();
  if(!markers){markers=new THREE.Group();scene.add(markers)}
  const bounds=new THREE.Box3().setFromObject(model!),radius=Math.max(bounds.getSize(new THREE.Vector3()).length()/200,.000001);
  const marker=new THREE.Mesh(new THREE.SphereGeometry(radius,10,8),new THREE.MeshBasicMaterial({color:0xe45236,depthTest:false}));marker.position.copy(point);marker.renderOrder=2;markers.add(marker);
  if(points.length===2){distance.value=points[0].distanceTo(points[1])*1000;const line=new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),new THREE.LineBasicMaterial({color:0xe45236,depthTest:false}));line.renderOrder=2;markers.add(line)}
}
function direction(){
  if(orientation.value)return new THREE.Vector3(...directions[orientation.value]).normalize();
  const v=camera.position.clone().sub(controls.target);
  return v.lengthSq()>0?v.normalize():new THREE.Vector3(...directions.iso).normalize();
 }
 function fit(){
  if(!model||!camera||!controls)return;
  const part=focus.value&&model.getObjectByProperty('uuid',focus.value);
  const box=part?new THREE.Box3().setFromObject(part):(bounds||new THREE.Box3().setFromObject(model));
  partSize.value=part&&!box.isEmpty()?inMillimetres(box.getSize(new THREE.Vector3())):[];
  if(box.isEmpty())return;
  const center=box.getCenter(new THREE.Vector3()),radius=Math.max(box.getSize(new THREE.Vector3()).length()/2,1e-6);
  const safeAspect=Math.max(.001,camera instanceof THREE.PerspectiveCamera?camera.aspect:aspect);
  const eye=direction();
  const across=new THREE.Vector3().crossVectors(camera.up,eye).normalize();
  const up=new THREE.Vector3().crossVectors(eye,across).normalize();
  const tangent=Math.tan(THREE.MathUtils.degToRad(FOV/2));
  let distance=radius*1.12,half=1e-7;
  // Fit all eight corners in camera space, including perspective depth. This
  // keeps long flat drawings legible in top view without clipping a corner.
  for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z]){
    const relative=new THREE.Vector3(x,y,z).sub(center);
    const extent=1.16*Math.max(Math.abs(relative.dot(across))/safeAspect,Math.abs(relative.dot(up)));
    half=Math.max(half,extent);distance=Math.max(distance,relative.dot(eye)+extent/tangent);
  }
  automaticFit=true;updatingCamera=true;camera.zoom=1;
  if(camera instanceof THREE.OrthographicCamera){
   camera.top=half;camera.bottom=-half;camera.right=half*safeAspect;camera.left=-camera.right;
  }
  controls.target.copy(center);camera.position.copy(center).add(eye.multiplyScalar(distance));
  const fullRadius=bounds?.getSize(new THREE.Vector3()).length()||radius*2;
  controls.minDistance=radius/1000;controls.maxDistance=Math.max(fullRadius*80,distance*6);
  camera.near=Math.max(radius/10000,1e-8);camera.far=Math.max(controls.maxDistance+fullRadius*2,1);
  camera.updateProjectionMatrix();controls.update();updatingCamera=false;invalidate();
 }
 function standardView(view:ViewKey){
  if(!Object.hasOwn(directions,view))return;
  orientation.value=view;fit();
 }
 function installControls(){
  controls=new OrbitControls(camera,renderer.domElement);
  controls.enableDamping=false;
  controls.addEventListener('change',()=>{
   if(!updatingCamera&&model){
    automaticFit=false;
    if(orientation.value&&camera.position.clone().sub(controls.target).normalize().dot(direction())<.9999999)orientation.value='';
   }
   invalidate();
  });
 }
 function toggleProjection(){
  if(!model||!renderer||!controls)return;
  const eye=direction();
  orthographic.value=!orthographic.value;
  controls.dispose();
  camera=orthographic.value?new THREE.OrthographicCamera(-1,1,1,-1,.0001,100):new THREE.PerspectiveCamera(FOV,aspect,.0001,100);
  camera.position.copy(eye);
  installControls();fit();
 }
 function resizeView(){
  if(!host.value||!renderer||!camera)return;
  const w=host.value.clientWidth,h=host.value.clientHeight;if(w<=0||h<=0)return;
  const next=w/h,ratio=Math.min(1,aspect)/Math.min(1,next);
  renderer.setSize(w,h);
  if(model&&automaticFit){
   aspect=next;if(camera instanceof THREE.PerspectiveCamera)camera.aspect=next;
   fit();return;
  }
  updatingCamera=true;
  if(camera instanceof THREE.PerspectiveCamera){
   camera.aspect=next;
   if(model)camera.position.sub(controls.target).multiplyScalar(ratio).add(controls.target);
  }else{
   camera.top*=ratio;camera.bottom=-camera.top;
   camera.right=camera.top*next;camera.left=-camera.right;
  }
  aspect=next;
  camera.updateProjectionMatrix();controls.update();updatingCamera=false;invalidate();
 }
 async function load(){
  if(aborted)return;
  const current=++loadGeneration,id=props.id;transfer?.abort();transfer=new AbortController();clearModel();error.value='';
  try{
    const res=await fetch(props.url||`/api/files/${id}/preview`,{cache:'no-store',credentials:'same-origin',signal:transfer.signal});
    if(aborted||current!==loadGeneration)return;
    if(!res.ok)throw Error('无权限或当前版本没有三维预览');
     if(Number(res.headers?.get('content-length'))>80*1024*1024)throw Error('三维预览超过 80 MB 浏览限额，请使用简化模型或配套 PDF');
    const bytes=await res.arrayBuffer();if(aborted||current!==loadGeneration)return;
    if(bytes.byteLength>80*1024*1024)throw Error('三维预览超过 80 MB 浏览限额，请使用简化模型或配套 PDF');
    const gltf=await new GLTFLoader().parseAsync(bytes,'');
    if(aborted||current!==loadGeneration){disposeModel(gltf.scene);return}
    model=gltf.scene;indexModel(gltf.parser);scene.add(model);fit();loaded.value=true;
     if(triangles.value<=outlineLimit)setDisplay('edges');
  }catch(e:any){if(!aborted&&current===loadGeneration&&e.name!=='AbortError'){clearModel();error.value=e.message}}
}
onMounted(()=>{
 try{
  scene=new THREE.Scene();scene.background=new THREE.Color('#e9eff2');camera=new THREE.PerspectiveCamera(FOV,1,.0001,100);
  renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});renderer.setPixelRatio(Math.min(devicePixelRatio,2));renderer.outputColorSpace=THREE.SRGBColorSpace;host.value!.appendChild(renderer.domElement);renderer.domElement.setAttribute('aria-label','三维模型');
  renderer.localClippingEnabled=true;renderer.domElement.addEventListener('pointerdown',event=>{pointerStart={x:event.clientX,y:event.clientY}});renderer.domElement.addEventListener('pointerup',pickPoint);
  scene.add(new THREE.HemisphereLight(0xffffff,0x647787,3));const sun=new THREE.DirectionalLight(0xffffff,3);sun.position.set(2,4,3);scene.add(sun);
  installControls();
   observer=new ResizeObserver(resizeView);observer.observe(host.value!);resizeView();
   canReload.value=true;load();
  }catch(e:any){error.value='三维显示初始化失败：'+e.message}
});
watch([clip,clipAxis,clipPosition],applyClip);watch(()=>[props.id,props.url],()=>{if(renderer)load()});onBeforeUnmount(()=>{aborted=true;loadGeneration++;transfer?.abort();cancelAnimationFrame(frame);observer?.disconnect();renderer?.domElement.removeEventListener('pointerup',pickPoint);clearModel();controls?.dispose();renderer?.dispose()});
</script>
<template>
  <div class="model-view">
   <div class="viewer-tools model-toolbar">
    <span class="model-status"><span class="status-dot" :class="{green:loaded}"></span><span data-testid="model-status">{{error?'三维预览不可用':loaded?'三维模型已就绪':'正在加载三维模型'}}</span></span>
    <button :disabled="!loaded" @click="focus='';fit()">适配全模型</button>
    <button :disabled="!loaded" :aria-pressed="clip" @click="clip=!clip">{{clip?'关闭剖切':'剖切'}}</button>
    <button :disabled="!loaded" :aria-pressed="measure" @click="measure=!measure;resetMeasurement()">{{measure?'退出测量':'网格测量'}}</button>
    <button v-if="measure" :disabled="!pointCount" @click="resetMeasurement">清除测点</button>
   </div>
   <div v-if="loaded" class="viewer-tools model-options">
    <select aria-label="标准视角" :value="orientation" @change="standardView(($event.target as HTMLSelectElement).value as ViewKey)">
     <option value="" disabled>自由视角</option><option value="iso">等轴视角</option><option value="front">正视</option><option value="right">右视</option>
     <option value="top">俯视</option><option value="left">左视</option><option value="back">后视</option><option value="bottom">仰视</option>
    </select>
    <button :aria-pressed="orthographic" @click="toggleProjection" :title="orthographic?'切换为透视投影':'切换为正交投影'">{{orthographic?'正交投影':'透视投影'}}</button>
    <select aria-label="模型显示方式" :value="displayMode" @change="setDisplay(($event.target as HTMLSelectElement).value as 'shade'|'wire'|'edges')">
     <option value="shade">实体着色</option><option value="edges" :disabled="triangles>outlineLimit">着色与轮廓</option><option value="wire">三角网格</option>
    </select>
    <button v-if="treeNodes.some(n=>!n.visible)" @click="showAll">显示全部部件</button>
   </div>
   <div v-if="clip" class="viewer-tools model-section">
    <span>剖切（无封口）</span>
    <select v-model="clipAxis" aria-label="预览剖切轴"><option value="x">X</option><option value="y">Y</option><option value="z">Z</option></select>
    <input v-model="clipPosition" type="range" min="0" max="100" aria-label="剖切位置"><span>{{clipPosition}}%</span>
   </div>
   <div ref="host" class="model-canvas"></div>
   <div class="viewer-caption">
    <strong v-if="loaded&&partLabel&&partSize.length" class="part-size">{{partLabel}} · 部件外接尺寸（STEP X × Y × Z） {{partSize.join(' × ')}} mm</strong>
   <strong v-if="loaded&&dimensions.length" :class="{'full-size':partLabel}">整模外接尺寸（STEP X × Y × Z） {{dimensions.join(' × ')}} mm</strong>
    <div v-if="measure" role="status">网格直线距离 {{distance===null?(pointCount?'请选择第二点':'请选择第一点'):distance.toFixed(4)+' mm'}} · 近似测量，制造尺寸请核对正式图纸。</div>
    <div>拖动旋转 · 滚轮或双指缩放 · 右键平移 · 预览 Y 轴朝上 · {{triangles.toLocaleString()}} 个三角形</div>
    <small v-if="triangles>outlineLimit">大模型已关闭轮廓提取，以减少显存占用。</small>
    <p v-if="warning">{{warning}}</p>
   </div>
   <details v-if="loaded" class="model-structure">
    <summary>结构树与部件显隐</summary>
    <div v-for="node in treeNodes" :key="node.id" :style="{paddingLeft:Math.min(node.depth,6)*10+'px'}">
     <button :aria-label="(node.visible?'隐藏':'显示')+'部件 '+node.name" :aria-pressed="node.visible" @click="toggleNode(node.id)">{{node.visible?'◉':'○'}}</button>
     <button :aria-label="'定位部件 '+node.name" :class="{selected:focus===node.id}" @click="focusNode(node.id)">{{node.name}}</button>
     <button :aria-label="'单独显示 '+node.name" class="isolate" @click="isolate(node.id)">单独显示</button>
    </div>
   </details>
   <div v-if="error" class="viewer-error" role="alert">{{error}} <button v-if="canReload" @click="load">重新加载模型</button></div>
  </div>
 </template>
 <style scoped>
 .model-view .model-status{display:inline-flex;gap:7px;align-items:center;margin-right:auto}
 .model-view .model-options select{width:auto;max-width:100%}
 .model-view .viewer-tools button[aria-pressed=true],.model-structure .selected{color:#175196;border-color:#87acda;background:#e8f3ff}
 .model-section input[type=range]{flex:1 1 100px;min-width:0;max-width:340px}
 .model-view .model-canvas{height:clamp(290px,50vh,565px);min-width:0;overflow:hidden}
 .model-view .viewer-caption{color:#445f70;font-size:12px;line-height:1.65;padding:10px 14px}
 .model-view .viewer-caption strong{font-size:13px;overflow-wrap:anywhere;display:block}
.model-view .viewer-caption .part-size{color:#075d57}
.model-view .viewer-caption .full-size{font-size:12px;font-weight:400;color:#53697a}
.model-view .model-canvas{scroll-margin-block:72px 116px}
 .model-structure>div{display:flex;gap:5px;align-items:center;margin:4px 0}
 .model-structure button.isolate{margin-left:auto;flex:none;white-space:nowrap}
.model-structure button+button{min-width:0;overflow-wrap:anywhere;text-align:left}
 .model-view .viewer-error{overflow-wrap:anywhere}
 @media(max-width:640px){
  .model-view .model-status{flex-basis:100%}
  .model-view .model-options select,.model-view .model-options button{font-size:12px;padding:4px 5px;flex:1 1 auto;min-width:0}
  .model-view .viewer-caption{padding:9px}
 }
 </style>
