"""Local fixed-package node client; optional licensed adapters run in a separate process."""
import argparse,hashlib,json,os,subprocess,sys,threading,time,urllib.request,uuid
from pathlib import Path
from cad_transport import unpack,verify_inputs,MAX_PACKAGE_BYTES
from cad_node_connection import connection

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--base',default='http://127.0.0.1:8001');parser.add_argument('--key-file',required=True)
    parser.add_argument('--adapter',help='Explicit trusted local Python adapter exporting process(task,source,workdir)')
    parser.add_argument('--synthetic',action='store_true',help='Protocol only; never opens native CAD or claims compatibility')
    parser.add_argument('--server-config',help='Explicit JSON server origin and optional enterprise CA file; remote servers require verified HTTPS')
    parser.add_argument('--timeout',type=int,default=180);parser.add_argument('--once',action='store_true');args=parser.parse_args()
    try:args.base,opener=connection(args.base,args.server_config)
    except (ValueError,OSError) as error:raise SystemExit(str(error)) from None
    if bool(args.adapter)==args.synthetic or not 30<=args.timeout<=900:raise SystemExit('Select one explicit adapter or --synthetic; timeout must be 30–900 seconds')
    adapter=Path(args.adapter).resolve(strict=True) if args.adapter else None
    key=Path(args.key_file).read_text(encoding='utf-8').strip();root=Path(__file__).resolve().parent.parent
    def request(path,data=None,token=None,raw=None,content_type=None):
        headers={'Authorization':'Bearer '+key}
        if token:headers['X-Task-Token']=token
        body=raw if raw is not None else json.dumps(data,ensure_ascii=False).encode('utf-8') if data is not None else None
        if body is not None:headers['Content-Type']=content_type or 'application/json'
        return opener.open(urllib.request.Request(args.base+path,data=body,headers=headers),timeout=40)
    def call(path,data=None,token=None,raw=None,content_type=None):
        with request(path,data,token,raw,content_type) as response:
            value=response.read(2*1024*1024+1)
            if len(value)>2*1024*1024:raise ValueError('Node response exceeds metadata limit')
            return json.loads(value)
    def download(path,target,token,maximum):
        size=0
        with request(path,token=token) as response,target.open('xb') as output:
            for block in iter(lambda:response.read(1024*1024),b''):
                size+=len(block)
                if size>maximum:raise ValueError('Node input exceeds limit')
                output.write(block)
    while True:
        task=call('/api/engineering/node/claim',{})['task']
        if task:
            identity=str(uuid.UUID(task['id']));endpoint='/api/engineering/node/tasks/'+identity
            scratch=Path(os.environ.get('EDM_RUNTIME',root/'runtime')).resolve();work=scratch/'cad-node-work'/identity/str(uuid.uuid4());work.mkdir(parents=True)
            stopped=threading.Event();lease_failed=threading.Event()
            def heartbeat(endpoint=endpoint,token=task['token'],stopped=stopped,lease_failed=lease_failed):
                while not stopped.wait(30):
                    try:call(endpoint+'/heartbeat',{},token)
                    except Exception:lease_failed.set();return
            thread=threading.Thread(target=heartbeat,daemon=True);thread.start()
            try:
                archive=work/'input.zip';download(endpoint+'/package',archive,task['token'],MAX_PACKAGE_BYTES+4*1024*1024)
                source=unpack(task,archive,work)
                if args.synthetic:
                    metadata={'result':'SUCCESS' if task['operation'] in {'EXTRACT_REFERENCES','EXTRACT_PROPERTIES'} else 'FAILED',
                        'software':'synthetic protocol client; not CAD','evidence':'Package bytes/hashes checked; no native CAD was opened or converted',
                        'test_only':True,'references':[],'properties':[]}
                else:
                    envelope=work/'adapter-input.json';result_file=work/'adapter-result.json'
                    envelope.write_text(json.dumps({'task':task,'source':str(source),'work':str(work)},ensure_ascii=False),encoding='utf-8')
                    # Node credentials are not passed to the adapter process.
                    child_env={k:v for k,v in os.environ.items() if k not in {'PGPASSWORD','EDM_CONVERTER_TOKEN','EDM_SECRET_KEY','EDM_ERP_SIMULATOR_TOKEN'}}
                    with (work/'adapter-stdout.log').open('wb') as out,(work/'adapter-stderr.log').open('wb') as err:
                        child=subprocess.Popen([sys.executable,str(root/'scripts/cad_adapter_runner.py'),str(envelope),str(adapter),str(result_file)],cwd=work,env=child_env,stdout=out,stderr=err)
                        started=time.monotonic()
                        try:
                            while child.poll() is None:
                                if lease_failed.is_set():raise ValueError('Task lease or authorization was revoked')
                                if time.monotonic()-started>args.timeout:raise TimeoutError('CAD adapter exceeded configured execution limit')
                                time.sleep(.2)
                        finally:
                            if child.poll() is None:child.kill();child.wait(timeout=10)
                    if child.returncode or not result_file.is_file() or result_file.stat().st_size>2*1024*1024:raise ValueError('CAD adapter did not return bounded metadata')
                    metadata=json.loads(result_file.read_text(encoding='utf-8'));verify_inputs(task,work)
                if lease_failed.is_set():raise ValueError('Task lease or authorization no longer valid')
            except Exception as error:
                metadata={'result':'FAILED','software':'EDM fixed-package node client','test_only':True,'evidence':(type(error).__name__+': '+str(error))[:1000]}
            try:
                metadata.update(source_hash=task['source_hash'],configuration=task['configuration'],input_sha256=task['input_sha256'])
                if task['operation'] in {'EXPORT_STEP','EXPORT_PDF'} and metadata.get('result')=='SUCCESS':
                    output=Path(metadata.pop('output_path')).resolve(strict=True)
                    if not output.is_relative_to(work.resolve()) or output.is_relative_to((work/'inputs').resolve()) or not 0<output.stat().st_size<=100*1024*1024:raise ValueError('Adapter output must be a bounded file in its output workspace')
                    content=output.read_bytes();metadata['sha256']=hashlib.sha256(content).hexdigest();boundary='edm-node-'+uuid.uuid4().hex
                    raw=(f'--{boundary}\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n'.encode()+json.dumps(metadata,ensure_ascii=False).encode()+
                        f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="output"; filename="candidate.bin"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()+content+f'\r\n--{boundary}--\r\n'.encode())
                    result=call(endpoint+'/complete',token=task['token'],raw=raw,content_type='multipart/form-data; boundary='+boundary)
                else:result=call(endpoint+'/complete',metadata,task['token'])
                print(json.dumps({'task_id':identity,'status':result['status'],'test_only':metadata.get('test_only',True),'workdir':str(work)},ensure_ascii=False),flush=True)
            except Exception as error:
                print(json.dumps({'task_id':identity,'status':'NOT_SUBMITTED','error_type':type(error).__name__,'workdir':str(work)},ensure_ascii=False),flush=True)
            finally:stopped.set();thread.join(timeout=1)
        if args.once:return
        time.sleep(2)

if __name__=='__main__':main()
