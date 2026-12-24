"""Local binary DWG intake. Executable and job filenames are owned by the application."""
import json
import os
from pathlib import Path
import subprocess
import time

from .readers import CannotRead, ROOT

VERSIONS = ('AC1014','AC1015','AC1018','AC1021','AC1024','AC1027','AC1032')


def executable():
    if os.name=='nt':
        return ROOT/'.tools/dwg-071/win-x64/Ruite.Dwg.exe'
    return Path('/opt/ruite-dwg/Ruite.Dwg')


def decode(folder,*,write=False):
    if write:
        if (folder/'source.dwg').exists():raise CannotRead('dwg_invalid')
        return run_component(folder,True)
    source=folder/'source.dwg'
    with source.open('rb') as file:
        version=file.read(6).decode('ascii',errors='ignore')
    if version not in VERSIONS:
        raise CannotRead('dwg_version')
    if not 80<=source.stat().st_size<=20*1024**2:
        raise CannotRead('invalid')
    reader=executable()
    if not reader.is_file():
        raise CannotRead('dwg_engine')
    out=folder/'decoded.dxf'
    if out.exists():raise CannotRead('invalid')
    return run_component(folder,False,version)


def run_component(folder,write,version=None):
    import psutil
    reader=executable()
    out=folder/'decoded.dxf'
    # No database, token, user-profile, proxy, shell or application environment is inherited.
    env={k:v for k,v in os.environ.items() if k.upper() in ('WINDIR','SYSTEMROOT','LANG','LC_ALL')}
    env.update(DOTNET_EnableDiagnostics='0', DOTNET_GCHeapHardLimit='0x10000000',
               DOTNET_PROCESSOR_COUNT='1', DOTNET_EnableWriteXorExecute='1',
               HOME=str(folder), TMPDIR=str(folder), TMP=str(folder), TEMP=str(folder))
    try:
        process=subprocess.Popen([str(reader)]+(['--sheet'] if write else []),cwd=folder,env=env,stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    except OSError:
        raise CannotRead('dwg_engine') from None
    try:
        stop=time.monotonic()+38
        while process.poll() is None:
            if time.monotonic()>stop:raise CannotRead('timeout')
            try:
                if psutil.Process(process.pid).memory_info().rss>470*1024**2:
                    raise CannotRead('limit')
            except psutil.NoSuchProcess:
                break
            except psutil.AccessDenied:
                raise CannotRead('dwg_engine') from None
            try:process.wait(timeout=.08)
            except subprocess.TimeoutExpired:pass
        code=process.wait(timeout=2)
        if code:
            raise CannotRead({20:'limit',21:'dwg_version',22:'dwg_invalid',23:'dwg_dependency'}.get(code,'dwg_engine'))
        if write:return
        if not out.is_file() or not 0<out.stat().st_size<=40*1024**2:
            raise CannotRead('dwg_invalid')
        data=json.loads(process.stdout.read(2048))
        if (data.get('version')!=version or type(data.get('count')) is not int or
                not 0<data['count']<=50000 or type(data.get('warnings')) is not int):
            raise CannotRead('dwg_invalid')
        return {'signature':version,'entities':data['count'],'warnings':data['warnings'],'reader':'ACadSharp 3.8.67'}
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=4)
        process.stdout.close()
