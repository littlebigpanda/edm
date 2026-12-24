/** Compare opaque PDF pages rendered with identical dimensions, rotation and scale.
 * Coordinates of reported regions are relative to the displayed page, never CAD units.
 */
export type Region = {x:number;y:number;w:number;h:number};
export const MAX_DIFF_PIXELS=4_000_000;
export function equalGeometry(a?:{width:number;height:number},b?:{width:number;height:number}){
 return !!a&&!!b&&a.width>0&&a.height>0&&Math.abs(a.width-b.width)<0.01&&Math.abs(a.height-b.height)<0.01
}

export function comparePixels(left:Uint8ClampedArray,right:Uint8ClampedArray,width:number,height:number,
                              threshold:number,output?:Uint8ClampedArray){
 const pixels=width*height;
 if(!Number.isSafeInteger(width)||!Number.isSafeInteger(height)||width<1||height<1||pixels>MAX_DIFF_PIXELS||
    !Number.isInteger(threshold)||threshold<0||threshold>254||
    left.length!==4*pixels||right.length!==4*pixels||(output&&output.length!==4*pixels)){
  throw Error('图面尺寸或像素参数无效')
 }
 // Bounded grid. A connected group of changed tiles is one navigation target.
 const step=Math.max(8,Math.round(Math.max(width,height)/64));
 const cols=Math.ceil(width/step),rows=Math.ceil(height/step),tiles=new Uint8Array(cols*rows);
 let darkerLeft=0,darkerRight=0,other=0;
 for(let y=0,p=0;y<height;y++){
  const offset=Math.floor(y/step)*cols;
  for(let x=0;x<width;x++,p+=4){
   const r=left[p]-right[p],g=left[p+1]-right[p+1],b=left[p+2]-right[p+2];
   const delta=Math.max(Math.abs(r),Math.abs(g),Math.abs(b));
   if(delta<=threshold){
    if(output){
     const grey=130+Math.round((right[p]*.30+right[p+1]*.59+right[p+2]*.11)*125/255);
     output[p]=output[p+1]=output[p+2]=grey;output[p+3]=255
    }
    continue
   }
   tiles[offset+Math.floor(x/step)]=1;
   const amount=.30*r+.59*g+.11*b;
   if(amount>delta*.25){
    darkerRight++;
    if(output){output[p]=0;output[p+1]=91;output[p+2]=191}
   }else if(amount<-delta*.25){
    darkerLeft++;
    if(output){output[p]=212;output[p+1]=48;output[p+2]=28}
   }else{
    other++;
    if(output){output[p]=142;output[p+1]=39;output[p+2]=181}
   }
   if(output)output[p+3]=255
  }
 }
 const regions:Region[]=[];
 for(let start=0;start<tiles.length;start++){
  if(!tiles[start])continue;
  tiles[start]=0;
  const stack=[start];
  let x0=cols,y0=rows,x1=0,y1=0;
  while(stack.length){
   const idx=stack.pop()!,x=idx%cols,y=Math.floor(idx/cols);
   x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);
   for(let iy=Math.max(0,y-1);iy<=Math.min(y+1,rows-1);iy++){
    for(let ix=Math.max(0,x-1);ix<=Math.min(x+1,cols-1);ix++){
     const next=iy*cols+ix;
     if(tiles[next]){tiles[next]=0;stack.push(next)}
    }
   }
  }
  regions.push({x:x0*step/width,y:y0*step/height,
    w:(Math.min(width,(x1+1)*step)-x0*step)/width,h:(Math.min(height,(y1+1)*step)-y0*step)/height})
 }
 return {changed:darkerRight+darkerLeft+other,darkerLeft,darkerRight,other,regions}
}
