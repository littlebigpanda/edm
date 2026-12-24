"""Isolated, authenticated STEP/DXF converter. No database or vault mount."""
import hmac
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from edm.processing import Limits, ProcessingError
from scripts.step_preload import StepHost

TOKEN=os.environ['EDM_CONVERTER_TOKEN']
if not TOKEN:raise ValueError('EDM_CONVERTER_TOKEN is required')
LIMITS=Limits.from_env()
CONVERSION_SLOT=threading.Lock()
HOST=None


def convert(work, drawing, layout):
    output='preview.svg' if drawing else 'preview.glb'
    source=work/('source.dxf' if drawing else 'source.step')
    timeout=120 if drawing else LIMITS.step
    started=time.monotonic()
    if not drawing and HOST and HOST.run(work,timeout):
        return output,'isolated-preload'
    # The standalone path is also used on platforms where fork is unavailable.
    env={'PATH':os.environ.get('PATH',''),'TMPDIR':str(work),'PYTHONUTF8':'1',
         'PYTHONDONTWRITEBYTECODE':'1','EDM_STEP_CPU_SECONDS':str(LIMITS.step_cpu)}
    if os.name=='nt':
        for name in ['SYSTEMROOT','WINDIR','USERPROFILE']:
            if name in os.environ:env[name]=os.environ[name]
    script='convert_dxf.py' if drawing else 'convert_step.py'
    command=[sys.executable,str(Path(__file__).with_name(script)),str(source),str(work/output),str(work/'tree.json')]
    if drawing:command.append(unquote(layout)[:100])
    remaining=timeout-(time.monotonic()-started)
    if remaining<=0:raise subprocess.TimeoutExpired('STEP',timeout)
    proc=subprocess.run(command,env=env,cwd=work,capture_output=True,timeout=remaining)
    if proc.returncode:
        if not drawing and proc.returncode in (-9,-24):
            raise ProcessingError('step_limit')
        raise ProcessingError('step_invalid')
    return output,'isolated-process'


class Handler(BaseHTTPRequestHandler):
    def reject(self,status):
        try:
            size=int(self.headers.get('Content-Length','0'))
            if 0<size<=65536:
                self.connection.settimeout(1)
                self.rfile.read(size)
        except (ValueError,OSError):pass
        self.send_error(status)

    def reply(self,status,mime,data,method=''):
        try:
            self.send_response(status)
            self.send_header('Content-Type',mime)
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            if method:self.send_header('X-Conversion-Method',method)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            self.close_connection=True

    def do_GET(self):
        if self.path!='/healthz':self.send_error(404);return
        self.reply(200,'text/plain',b'ok')

    def do_POST(self):
        if self.path not in {'/convert','/convert-dxf'} or not hmac.compare_digest(
                self.headers.get('Authorization','').encode(),'Bearer '.encode()+TOKEN.encode()):
            self.reject(403);return
        drawing=self.path=='/convert-dxf'
        try:size=int(self.headers.get('Content-Length','0'))
        except ValueError:self.reject(400);return
        if not 0<size<=100*1024*1024:self.reject(413);return
        if not CONVERSION_SLOT.acquire(blocking=False):self.reject(503);return
        work=Path(os.environ.get('EDM_CONVERTER_TMP','/tmp')).resolve()/uuid.uuid4().hex
        try:
            # Inherit the application's workspace ACL on Windows. Python's
            # special 0700 ACL may exclude the restricted conversion process.
            work.mkdir(mode=0o777 if os.name=='nt' else 0o700)
            source=work/('source.dxf' if drawing else 'source.step')
            until=time.monotonic()+30
            with source.open('xb') as stream:
                remaining=size
                while remaining:
                    left=until-time.monotonic()
                    if left<=0:raise TimeoutError()
                    self.connection.settimeout(min(15,left))
                    chunk=self.rfile.read(min(1024*1024,remaining))
                    if not chunk:raise ValueError('incomplete upload')
                    stream.write(chunk)
                    remaining-=len(chunk)
            output,method=convert(work,drawing,self.headers.get('X-DXF-Layout','Model'))
            filenames=[work/output,work/'tree.json']
            if any(f.is_symlink() or not f.is_file() for f in filenames):
                raise ProcessingError('step_result')
            if sum(f.stat().st_size for f in filenames)>110*1024**2:
                raise ProcessingError('step_limit')
            packet=io.BytesIO()
            with zipfile.ZipFile(packet,'w') as z:
                for f in filenames:z.write(f,f.name)
            data=packet.getvalue()
            if len(data)>110*1024**2:raise ProcessingError('step_limit')
            self.connection.settimeout(30)
            self.reply(200,'application/zip',data,method)
        except Exception as exc:
            timeout=isinstance(exc,(subprocess.TimeoutExpired,TimeoutError))
            code='step_timeout' if timeout else exc.code if isinstance(exc,ProcessingError) else 'step_failed'
            if drawing:
                message='DXF 转换超时' if timeout else 'DXF 转换失败，请核对图层、布局和文件格式'
            else:
                message=str(ProcessingError(code))
            body=json.dumps({'code':code,'error':message}).encode()
            status=504 if timeout else 503 if code=='step_offline' else 422
            self.reply(status,'application/json',body)
        finally:
            shutil.rmtree(work,ignore_errors=True)
            CONVERSION_SLOT.release()


if __name__=='__main__':
    http=ThreadingHTTPServer((os.environ.get('EDM_CONVERTER_BIND','0.0.0.0'),int(os.environ.get('EDM_CONVERTER_PORT','8090'))),Handler)
    if os.environ.get('EDM_STEP_PRELOAD','0')=='1':
        HOST=StepHost(os.environ.get('EDM_CONVERTER_TMP','/tmp'),LIMITS.step_cpu)
        HOST.start()
    try:http.serve_forever()
    finally:
        http.server_close()
        if HOST:HOST.close()
