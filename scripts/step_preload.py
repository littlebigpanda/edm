"""Preload native bindings in an isolated helper, fenced by the converter slot."""
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

from edm.processing import ProcessingError


class StepHost:
    def __init__(self, root, cpu_seconds):
        self.root=Path(root).resolve()
        self.cpu=cpu_seconds
        self.process=None
        self.disabled=not sys.platform.startswith('linux') or not Path('/proc/self/task').is_dir()

    def start(self):
        if self.disabled or self.process is not None:
            return
        # No HTTP credentials, client content, database settings or shared vault.
        env={'PATH':os.environ.get('PATH',''),'TMPDIR':str(self.root),'PYTHONUTF8':'1',
             'PYTHONDONTWRITEBYTECODE':'1','EDM_STEP_CPU_SECONDS':str(self.cpu)}
        self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('step_host.py'))],
            cwd=self.root,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,bufsize=0,start_new_session=True)

    def close(self):
        proc=self.process
        self.process=None
        if proc is None:return
        try:
            # This group is private to the helper. Stop the parser too if the
            # deadline is reached during native meshing or a stuck import.
            if proc.poll() is None:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            proc.wait(timeout=8)
        finally:
            proc.stdin.close()
            proc.stdout.close()

    def run(self,work,timeout):
        """Return False only for an explicitly unsupported preloading method."""
        if self.disabled:return False
        if work.parent.resolve()!=self.root:
            raise ProcessingError('step_config')
        if self.process and self.process.poll() is not None:
            self.close()
        self.start()
        proc=self.process
        until=time.monotonic()+timeout
        try:
            proc.stdin.write((work.name+'\n').encode('ascii'))
            output=b''
            with selectors.DefaultSelector() as poll:
                poll.register(proc.stdout,selectors.EVENT_READ)
                while b'\n' not in output:
                    remaining=until-time.monotonic()
                    if remaining<=0 or not poll.select(remaining):
                        raise subprocess.TimeoutExpired('STEP',timeout)
                    part=os.read(proc.stdout.fileno(),128)
                    if not part or len(output)+len(part)>128:
                        raise ProcessingError('step_offline')
                    output+=part
            name,outcome=output.decode('ascii').strip().split(' ')
            if name!=work.name:raise ProcessingError('step_result')
        except BaseException:
            self.close()
            raise
        if outcome=='oneshot':
            self.close()
            self.disabled=True
            return False
        if outcome!='ok':
            raise ProcessingError('step_limit' if outcome=='limit' else 'step_invalid')
        return True
