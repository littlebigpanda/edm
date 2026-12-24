export type Box=[number,number,number,number];
export type Layout={rotation:number;auto_rotate?:boolean;method:string;aspect?:number;area?:Box;zones?:Record<string,Box>};
export type Trace={value:string;source:string;rule:string;quality:string;box:Box;cell:Box;alternatives:Trace[]};
export type Sheet={medium:'pdf'|'dxf'|'dwg'|'image';cad?:any;match_reason?:string;cad_tags?:any[];cad_blocks?:string[];dictionary?:any;frames?:Box[];panels?:any[];panel_origin?:any;width:number;height:number;aspect:number;page:number;pages:number;rotation:number;
 paper?:string;paper_mm?:number[];standard?:any;frame:Box|null;block:Box|null;fields:Record<string,Trace>;ocr_engine:string;method:string;regions:Box[];notes:string[]};
export const labels:Record<string,string>={code:'图号',title:'名称',revision:'版本',material:'材料',scale:'比例',format:'图幅',
 surface_finish:'表面处理',sheet:'张次',weight:'重量',reference_standard:'引用标准',designer:'设计',date:'日期'};
export const mainFields=['code','title','revision','material'];
export const writable=['title','material','surface_finish','reference_standard'];
export const phases:Record<string,string>={all:'全部',attention:'需核实',review:'待核对',processing:'识别中',failed:'失败',reviewed:'已核对',unread:'未识别'};
export const tips:Record<string,string>={
 attribute_mismatch:'块属性标记与提示文字不一致，请核实字段对应关系。',
 dwg:'DWG 为本地解析的二维核对图。外观、字体及布局视口以原生 CAD 为准。',dwg_warning:'DWG 含简化项目，请对照原图核实。',
 multiple_blocks:'检测到多个标题栏，请先选用一个栏位重读。',panel_selected:'已按指定的标题栏重新读取，请核对读数。',panel_limit:'候选区域过多或识别时间不足，请手动框选主栏后重读。',
 matched:'已按指定的版式标识、图幅与方向匹配企业模板。',match_none:'没有匹配模板，已改为自动定位，请核实。',match_ambiguous:'多个企业模板匹配，已改为自动定位，请明确选择。',
 paper_unknown:'不能从本原件核实实际纸张尺寸，请人工确认。',
 auto_rotated:'图面已自动转正，原件未改动。',conflict:'同一字段有不同读法，请对照原图选择。',dxf:'DXF 为二维定位示意，线型和字形可能与 CAD 不同。',
 frame_missing:'未找到闭合图框。',block_missing:'未定位标题栏，可在图面上框选重读。',no_fields:'标题栏中没有读到字段，可框选值或手工补录。',
 ocr_off:'本机 OCR 已关闭，扫描页需手工录入。',ocr_timeout:'扫描识别达到时限，可缩小范围后重读。',
 ocr_rescaled:'部分字段通过更换识别分辨率补读，请对照原图核实。',
 ocr_unavailable:'扫描识别暂不可用，可核对图面后补录。',single_engine:'未取得辅助读数，请特别核对英文和数字。'
};
export const sourceNames:Record<string,string>={ocr:'扫描识别',latin:'英文复读',pdf:'PDF 文字',dxf:'DXF 文字',dwg:'DWG 文字',attribute:'图块属性',attribute_prompt:'块属性提示',dictionary:'企业字典'};
export const operation:Record<string,string>={create:'新建草稿',amend:'检入新迭代',record:'只记核对结果'};
export const timeText=(value:string)=>new Date(value).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Shanghai'});
export function templateFields(templates:any[],category:string){
 const target=templates.find(t=>t.category===category);
 return writable.filter(k=>k==='title'||target?.fields.some((f:any)=>f.key===k&&f.type==='text'))
}
export const pageBox:Box=[0,0,10000,10000];
export function expanded(box:Box,pad=300):Box{
 return [Math.max(0,box[0]-pad),Math.max(0,box[1]-pad),Math.min(10000,box[2]+pad),Math.min(10000,box[3]+pad)]
}
export function asBox(a:number[],b:number[]):Box|null{
 const [x,y,u,v]=[a[0],a[1],b[0],b[1]].map(n=>Math.max(0,Math.min(10000,Math.round(n))));
 if(!(Math.abs(x-u)>=20&&Math.abs(y-v)>=20))return null;
 return [Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]
}
export function centered(box:Box,zoom:number):Box{
 const w=(box[2]-box[0])/zoom,h=(box[3]-box[1])/zoom;
 const x=Math.min(10000-w,Math.max(0,(box[0]+box[2]-w)/2)),y=Math.min(10000-h,Math.max(0,(box[1]+box[3]-h)/2));
 return [x,y,x+w,y+h]
}
export function relayout(cfg:Layout,key:string,box?:Box){
 const next:Layout=JSON.parse(JSON.stringify(cfg));
 if(key==='area'){if(box)next.area=box;else delete next.area}
 else{
  next.zones={...next.zones};
  if(box)next.zones[key]=box;else delete next.zones[key];
  if(!Object.keys(next.zones).length)delete next.zones
 }
 return next
}
export function layoutPreset(cfg:Layout,r:Sheet){
 const area=cfg.area||r.block;
 const result:Layout={...cfg,aspect:r.aspect};
 if(area)result.area=area;
 return result
}
export function submittedValues(values:Record<string,string>,apply:string[],permitted:string[]){
 const fields:Record<string,string>={};
 for(const key of Object.keys(labels)){const value=values[key]?.trim();if(value)fields[key]=value}
 return {values:fields,apply:apply.filter(k=>permitted.includes(k)&&fields[k])}
}
