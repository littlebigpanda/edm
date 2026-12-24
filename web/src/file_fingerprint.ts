export const fingerprintChunkBytes=8*1024*1024;

// The digest agrees with the server on both localhost and a private LAN IP.
// Only load the packaged fallback when the browser lacks the native interface.
export async function sha256Bytes(buffer:ArrayBuffer) {
 if(crypto.subtle?.digest)return new Uint8Array(await crypto.subtle.digest('SHA-256',buffer));
 const {sha256}=await import('@noble/hashes/sha2.js');
 return sha256(new Uint8Array(buffer));
}

// Web Crypto receives one block at a time, never a whole 2 GB File in memory.
export async function fileFingerprint(file:File,onProgress:(bytes:number)=>void,alive:()=>boolean){
 const hashes:string[]=[];
 for(let offset=0;offset<file.size;offset+=fingerprintChunkBytes){
  if(!alive())throw Error('文件核验已暂停；原件未上传，可重新建立任务');
  const block=file.slice(offset,Math.min(offset+fingerprintChunkBytes,file.size));
  const digest=await sha256Bytes(await block.arrayBuffer());
  if(!alive())throw Error('文件核验已暂停；原件未上传，可重新建立任务');
  hashes.push(Array.from(new Uint8Array(digest)).map(value=>value.toString(16).padStart(2,'0')).join(''));
  onProgress(block.size);
 }
 return hashes;
}
