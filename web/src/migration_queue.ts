import {fileFingerprint,sha256Bytes} from './file_fingerprint';

export type MigrationProgress={row:number;stage:string;bytes:number;total:number};
type Options={api:any;job:any;files:Map<string,File>;alive:()=>boolean;paused:()=>boolean;signal:AbortSignal;
 progress:(value:MigrationProgress)=>void;updated:(job:any)=>void};
export class MigrationPaused extends Error {constructor(){super('批量上传已暂停，已完成资料和分块保留')}}

// All writes use existing row/checkout APIs. A failed row stops the queue; committed rows are never repeated.
export async function uploadMigrationBatch(options:Options){
 const {api,files,alive,paused,signal,progress,updated}=options;
 const check=()=>{if(!alive()||paused())throw new MigrationPaused()};
 const request=async(path:string,data?:any,headers?:any)=>{check();const result=await api(path,data,headers,signal);check();return result};
 let job=await request('transfers/migrations/'+options.job.id);updated(job);
 const remaining=job.rows.filter((row:any)=>['PLANNED','CREATED'].includes(row.status));
 // Catch a wrong/missing directory before creating any drafts or sending any bytes.
 for(const row of remaining)for(const description of row.source.files){
  const file=files.get(description.path);
  if(!file||file.size!==description.size)throw Error('第 '+row.position+' 行缺少大小、路径一致的原件：'+description.path);
 }
 for(const initial of remaining){
  check();let row=job.rows.find((entry:any)=>entry.id===initial.id);
  if(!['PLANNED','CREATED'].includes(row.status))continue;
  const total=row.source.files.reduce((sum:number,file:any)=>sum+file.size,0);let bytes=0;
  progress({row:row.position,stage:'核验原文件',bytes,total});
  const manifest=[];
  for(const description of row.source.files){
   check();const file=files.get(description.path)!;
   const hashes=await fileFingerprint(file,count=>{bytes+=count;if(alive())progress({row:row.position,stage:'核验原文件',bytes,total})},()=>alive()&&!paused());
   manifest.push({...description,chunk_sha256:hashes});
  }
  check();
  if(row.status==='PLANNED'){
   job=await request('transfers/migrations/'+job.id,{row_id:row.id,operation:'create'});updated(job);
   row=job.rows.find((entry:any)=>entry.id===row.id);
  }
  const task=await request('transfers/migrations/'+job.id,{row_id:row.id,operation:'prepare_upload',files:manifest});
  if(task.status!=='COMMITTED'){
   if(task.status!=='OPEN'||task.expired||task.template_changed)throw Error('第 '+row.position+' 行上传任务需单独核对');
   if(JSON.stringify(task.files)!==JSON.stringify(manifest)){
    // Object property order is immaterial; compare every binding we will send against the local source.
    if(task.files.length!==manifest.length||task.files.some((entry:any,index:number)=>{
     const local=manifest[index];return entry.path!==local.path||entry.size!==local.size||entry.role!==local.role||
      (entry.pairing_note||'')!==(local.pairing_note||'')||(entry.sha256||'')!==(local.sha256||'')||JSON.stringify(entry.chunk_sha256)!==JSON.stringify(local.chunk_sha256);
    }))throw Error('上传任务与本次核验原件不一致');
   }
   if(task.chunk_bytes!==8*1024**2)throw Error('上传分块配置已变化，请刷新后重试');
   const recorded=new Map(task.chunks.map((chunk:any)=>[chunk.file_index+':'+chunk.offset,chunk]));bytes=0;
   for(let index=0;index<manifest.length;index++){
    const description=manifest[index],file=files.get(description.path)!;
    for(let offset=0;offset<description.size;offset+=task.chunk_bytes){
     check();const block=file.slice(offset,Math.min(offset+task.chunk_bytes,description.size));
     const digest=await sha256Bytes(await block.arrayBuffer());check();
     const sha=Array.from(new Uint8Array(digest)).map(value=>value.toString(16).padStart(2,'0')).join('');
     if(sha!==description.chunk_sha256[offset/task.chunk_bytes])throw Error('原文件在核验后发生变化：'+description.path);
     const old:any=recorded.get(index+':'+offset);
     if(old&&old.sha256!==sha)throw Error('已接收分块与原文件不一致：'+description.path);
     const valid=old?(await request('transfers/uploads/'+task.id,{operation:'verify',file_index:index,offset,sha256:sha})).verified:false;
     if(!valid)await request('transfers/uploads/'+task.id+'/chunks/'+index+'/'+offset,block,{'X-Chunk-SHA256':sha});
     bytes+=block.size;progress({row:row.position,stage:'核对并传输分块',bytes,total});
    }
   }
   check();progress({row:row.position,stage:'完整校验并检入',bytes,total});
   const receipt=await request('transfers/uploads/'+task.id,{operation:'commit'});
   if(receipt.status!=='COMMITTED'||!receipt.receipt_iteration_id)throw Error('未取得完整检入回执，请刷新批次核对');
  }
  job=await request('transfers/migrations/'+job.id);updated(job);
  progress({row:row.position,stage:'已检入',bytes:total,total});
 }
 return job;
}
