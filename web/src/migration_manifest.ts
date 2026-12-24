// Directory selection stays local until the user fixes the reviewed manifest as a batch.
export function draftMigration(files: File[], options: {scope_id: number; namespace: string; category: string; group_by?:string}, extensions: string[],previewLimit=100*1024**2) {
 if(!options.scope_id||!options.namespace.trim()||!options.category.trim())throw Error('请选择资料区并填写命名空间、分类');
 if(!files.length)throw Error('请先选择原目录');
 const allowed=new Set(extensions);const groups=new Map<string, any[]>();const paths=new Set<string>();
 for(const file of files){
  const path=(file as File & {webkitRelativePath?:string}).webkitRelativePath||file.name;
  if(paths.has(path.toLowerCase()))throw Error('目录含大小写重复路径：'+path);
  if(!allowed.has('.'+file.name.split('.').pop()?.toLowerCase()))throw Error('目录含暂不支持的附件，请整理本次导入目录：'+path);
  if(file.size<1||file.size>2*1024**3)throw Error('文件大小超出 1 字节—2 GB：'+path);
  if(/\.pdf$/i.test(file.name)&&file.size>previewLimit)throw Error('PDF 超出 '+previewLimit/1024**2+' MiB：'+path);
  const parent=path.includes('/')?path.slice(0,path.lastIndexOf('/')):'所选文件';
  const key=options.group_by==='filename'?parent+'/'+file.name.replace(/\.[^.]+$/,''):parent;
  const group=groups.get(key)||[];group.push({path,size:file.size,role:'native',pairing_note:'',sha256:''});groups.set(key,group);paths.add(path.toLowerCase());
 }
 if(groups.size>500)throw Error('一次迁移最多 500 份资料，请分批选择目录');
 return Array.from(groups.entries()).sort(([a],[b])=>a.localeCompare(b)).map(([group,files])=>{
  if(files.length>20||files.reduce((sum,file)=>sum+file.size,0)>4*1024**3)throw Error('同组附件超过 20 个或 4 GB，请人工划分清单：'+group);
  const firstPath=files[0].path;const parent=firstPath.includes('/')?firstPath.slice(0,firstPath.lastIndexOf('/')):'所选文件';
  return {scope_id:options.scope_id,namespace:options.namespace.trim(),category:options.category.trim(),code:'',legacy_code:'',
   title:group.split('/').pop(),source_path:parent,source_revision:'',source_modified:'',attributes:{},
   files:files.sort((a,b)=>a.path.localeCompare(b.path))};
 });
}

export function readMigrationDraft(text:string):any[]{
 const rows=JSON.parse(text);
 if(!Array.isArray(rows)||rows.length<1||rows.length>500)throw Error('迁移清单须包含 1—500 份资料');
 if(rows.some(row=>!row||typeof row!=='object'||Array.isArray(row)||!Array.isArray(row.files)||row.files.length<1||row.files.length>20||row.files.some((file:any)=>!file||typeof file!=='object'||typeof file.path!=='string')||row.attributes!=null&&(typeof row.attributes!=='object'||Array.isArray(row.attributes))))throw Error('请核对每份资料的附件及技术属性格式');
 return rows;
}
