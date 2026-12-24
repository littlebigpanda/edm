"""Private Linux STEP process supervisor.

Only import OCCT in the clean, single-threaded parent. Every actual model is
opened in a new, bounded child which has no access to the control pipes.
"""
import os
from pathlib import Path
import re
import signal
import sys


def main():
    from convert_step import convert, limit_resources
    limit_resources()
    import OCP  # noqa: F401 - native bindings are the expensive cold-start cost
    root = Path.cwd().resolve()
    for raw in sys.stdin.buffer:
        job = raw.strip().decode('ascii')
        if not re.fullmatch('[0-9a-f]{32}', job):
            return 2
        # Do not fork from a thread pool or from the HTTP server. Native
        # libraries that spawn threads on import require the one-shot path.
        if len(os.listdir('/proc/self/task')) != 1:
            print(job, 'oneshot', flush=True)
            return 0
        work = root/job
        if work.resolve() != work or not work.is_dir():
            return 2
        pid = os.fork()
        if pid == 0:
            try:
                with open(os.devnull,'r+b',buffering=0) as devnull:
                    for fd in (0,1,2):
                        os.dup2(devnull.fileno(),fd)
                os.chdir(work)
                os.environ['TMPDIR']=str(work)
                convert('source.step','preview.glb','tree.json')
            except (MemoryError,OverflowError):
                os._exit(3)
            except BaseException:
                os._exit(2)
            os._exit(0)
        _, status = os.waitpid(pid,0)
        rc=os.waitstatus_to_exitcode(status)
        outcome='ok' if rc==0 else 'limit' if rc in (3,-signal.SIGXCPU,-signal.SIGKILL) else 'invalid'
        print(job,outcome,flush=True)
    return 0


if __name__=='__main__':
    sys.exit(main())
