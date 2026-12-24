// Local, CPU-only second reading for digit and letter cells. No URLs or application credentials.
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {createRequire} from 'node:module';
const require=createRequire(import.meta.url);
const count=Number(process.argv[2]);
if(!Number.isInteger(count)||count<1||count>12)throw Error('cell_count');
const root=new URL('../node_modules/',import.meta.url);
const core=await require('tesseract.js-core/tesseract-core-lstm.wasm.js')({print(){},printErr(){}});
const data=gunzipSync(readFileSync(new URL('@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz',root)));
core.FS.writeFile('eng.traineddata',data);
const api=new core.TessBaseAPI();
if(api.Init(null,'eng',1)!==0)throw Error('engine');
const cells=[];
try{
  api.SetVariable('tessedit_pageseg_mode','7');
  api.SetVariable('user_defined_dpi','300');
  for(let i=0;i<count;i++){
    const bytes=readFileSync('cell-'+i+'.png');
    if(bytes.length>2*1024*1024)throw Error('cell_size');
    core.FS.writeFile('/input',bytes);
    if(api.SetImageFile(1,0)!==0)throw Error('input');
    const text=api.GetUTF8Text().trim();
    cells.push(text.length<=170?text:'');
    api.Clear();
  }
}finally{api.End();core.destroy(api)}
process.stdout.write(JSON.stringify(cells));
