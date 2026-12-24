import {sha256} from '@noble/hashes/sha2.js'

export type TransferAPI=(path:string,data?:any,headers?:Record<string,string>)=>Promise<any>
const hash=async (part:Blob)=>Array.from(sha256(new Uint8Array(await part.arrayBuffer())),n=>n.toString(16).padStart(2,'0')).join('')

export function pickPackage(input:FileList|null){
 const files=Array.from(input||[]).sort((a,b)=>a.name.localeCompare(b.name))
 if(!files.length)return
 if(files.length===1&&/\.edmbak$/i.test(files[0].name))return files[0]
 const prefix=files[0].name.slice(0,-5)
 if(!prefix.endsWith('.edmbak.')||files.some((f,i)=>f.name!==prefix+String(i+1).padStart(5,'0')))throw Error('请选择一个完整包，或同一备份从 00001 开始的所有连续分卷。')
 return new Blob(files)
}

export async function transfer(api:TransferAPI,file:Blob,password:string,stop:()=>boolean,update:(x:any)=>void){
 const name='backups/transfer'
 const fingerprint=await hash(new Blob([String(file.size),file.slice(0,65536),file.slice(-65536)]))
 const grant=await api(name,{action:'start',fingerprint,size:file.size,password})
 let offset=grant.offset
 const start=offset,clock=performance.now()
 const show=()=>{
  const rate=(offset-start)*1000/Math.max(1,performance.now()-clock)
  update({offset,size:file.size,rate,seconds:rate>0?Math.ceil((file.size-offset)/rate):null})
 }
 show()
 while(offset<file.size){
  if(stop())throw Error('已暂停。重新选择原文件并验证密码后，可以从已确认的分块继续。')
  const part=file.slice(offset,offset+grant.chunk)
  const headers={'X-Upload-Id':grant.id,'X-Upload-Offset':String(offset),'X-Block-SHA256':await hash(part)}
  let result
  for(let i=0;i<3;i++){
   try{result=await api(name,part,headers);break}
   catch(e:any){
    if(stop()||i===2||e.status===403||e.status===401)throw e
    await new Promise(r=>setTimeout(r,1000*(i+1)))
   }
  }
  if(result.offset!==offset+part.size)throw Error('服务器确认的位置异常，请重新选择文件续传。')
  offset=result.offset
  show()
 }
 if(stop())throw Error('已暂停，稍后可以继续。')
 return await api(name,{action:'finish',id:grant.id,password})
}
