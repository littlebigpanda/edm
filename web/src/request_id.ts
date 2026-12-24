// Existing business operations request UUIDs from Web Crypto. Non-secure
// intranet origins may have getRandomValues but no randomUUID implementation.
export function installRequestIds(source:Crypto) {
 if(typeof source.randomUUID==='function')return;
 if(typeof source.getRandomValues!=='function')throw Error('当前浏览器不支持生成随机请求编号');
 Object.defineProperty(source,'randomUUID',{configurable:true,value:()=>{
  const bytes=source.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&15)|0x40;
  bytes[8]=(bytes[8]&63)|0x80;
  const raw=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
  return [raw.slice(0,8),raw.slice(8,12),raw.slice(12,16),raw.slice(16,20),raw.slice(20)].join('-')
 }});
}
