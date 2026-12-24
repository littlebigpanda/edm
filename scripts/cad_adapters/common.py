"""Explicit native-node configuration and process ownership for optional COM adapters."""
import json
import os
from pathlib import Path
import time

def configuration(name):
    if os.name!='nt':raise RuntimeError('Native CAD adapters require a dedicated Windows node')
    file=os.environ.get('EDM_CAD_ADAPTER_CONFIG')
    if not file:raise RuntimeError('Set EDM_CAD_ADAPTER_CONFIG to an explicit local node configuration')
    data=json.loads(Path(file).resolve(strict=True).read_text(encoding='utf-8'))
    if data.get('isolated_workstation') is not True or data.get('native_security_profile_confirmed') is not True:
        raise RuntimeError('Native-node isolation and application security profile must be configured first')
    selected=data.get(name,{})
    if selected.get('enabled') is not True:raise RuntimeError(name+' adapter is disabled in the node configuration')
    return selected

class OwnedProcess:
    """Bind only a newly created CAD process to a kill-on-close Windows job."""
    def __init__(self,expected_name):
        import psutil
        self.previous=set(psutil.pids());self.started=time.time();self.expected=expected_name.casefold();self.job=None;self.owned=False
    def bind(self,pid):
        import psutil,win32api,win32con,win32job
        process=psutil.Process(int(pid))
        if process.pid in self.previous or process.create_time()<self.started-1 or process.name().casefold()!=self.expected:
            raise RuntimeError('CAD activation reused an existing session; the adapter will not close or operate it')
        self.owned=True
        job=win32job.CreateJobObject(None,None)
        limits=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
        limits['BasicLimitInformation']['LimitFlags']=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE|win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
        limits['ProcessMemoryLimit']=3*1024**3
        win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,limits)
        handle=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,process.pid)
        try:win32job.AssignProcessToJobObject(job,handle)
        except Exception:win32api.CloseHandle(job);raise
        finally:win32api.CloseHandle(handle)
        self.job=job;self.owned=True
    def close(self):
        if self.job:
            import win32api
            win32api.CloseHandle(self.job);self.job=None

def inputs(task,work):
    root=(Path(work)/'inputs').resolve()
    files={}
    for row in task['input_manifest']['entries']:
        if row.get('attachment_id'):
            file=root.joinpath(*Path(row['path']).parts).resolve()
            if not file.is_relative_to(root):raise ValueError('Input path escapes task')
            files[str(file).casefold()]=(row,file)
    return root,files

def reference(raw,current,root,files,configuration='UNRESOLVED'):
    value=Path(str(raw))
    candidate=(value if value.is_absolute() else Path(current).parent/value).resolve()
    match=files.get(str(candidate).casefold())
    if match:
        row,_=match
        return {'path':row['path'],'parent_path':Path(current).relative_to(root).as_posix(),
            'configuration':row.get('configuration',configuration),'reference_type':'file','missing':False}
    # Report unresolved names as candidates without reading or guessing another same-named file.
    import re
    name=re.sub(r'[<>:"|?*\\/\x00-\x1f]','_',value.name).rstrip('. ')[:150] or 'unknown-reference'
    if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL'}:name='reference-'+name
    return {'path':'unresolved/'+name,'parent_path':Path(current).relative_to(root).as_posix(),
        'configuration':configuration,'reference_type':'external','missing':True}
