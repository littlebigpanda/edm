"""Bounded process supervision. Disk I/O or CPU progress extends idle deadline."""
import os
import subprocess
import tempfile
import time

import psutil


def hours():
    return max(1,min(168,int(os.environ.get('EDM_RECOVERY_HOURS','48'))))


def run(args,**kw):
    started=active=time.monotonic()
    hard=hours()*3600
    idle=max(300,min(hard,int(os.environ.get('EDM_RECOVERY_IDLE','3600'))))
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with subprocess.Popen(args,stdout=out,stderr=err,**kw) as proc:
            last=None
            while proc.poll() is None:
                try:
                    proc.wait(timeout=3)
                    break
                except subprocess.TimeoutExpired:
                    pass
                try:
                    p=psutil.Process(proc.pid)
                    reading=[]
                    for worker in [p]+p.children(recursive=True):
                        stats=worker.io_counters()
                        times=worker.cpu_times()
                        reading.append((worker.pid,tuple(stats),int(times.user+times.system)))
                    if reading!=last:
                        active=time.monotonic()
                        last=reading
                except (psutil.Error,OSError,AttributeError):
                    # The hard cap still applies on platforms without I/O accounting.
                    active=time.monotonic()
                if time.monotonic()-active>idle or time.monotonic()-started>hard:
                    try:
                        for child in psutil.Process(proc.pid).children(recursive=True):
                            child.kill()
                    except psutil.Error:
                        pass
                    proc.kill()
                    proc.wait()
                    raise subprocess.TimeoutExpired(args,hard)
            out.seek(0)
            return subprocess.CompletedProcess(args,proc.returncode,stdout=out.read(1024**2))
