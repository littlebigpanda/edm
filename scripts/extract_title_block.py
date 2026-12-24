"""CLI for a single fixed, bounded sheet. The parent supplies a private working directory."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_THREAD_LIMIT='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',
                  XDG_CACHE_HOME=str(Path.cwd()/'cache'),XDG_CONFIG_HOME=str(Path.cwd()/'config'),
                  MPLCONFIGDIR=str(Path.cwd()/'config'))
if os.name!='nt':
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(100,105))
    resource.setrlimit(resource.RLIMIT_FSIZE,(40*1024**2,40*1024**2))
from edm.core.title_blocks.extract import read_drawing,SUPPORTED
from edm.core.title_blocks.readers import CannotRead

if __name__=='__main__':
    parameters=json.loads(Path('request.json').read_text('utf8'))
    try:
        suffix=parameters['format']
        if suffix not in SUPPORTED:raise CannotRead('unsupported')
        if suffix=='.dwg':
            from edm.core.title_blocks.dwg import decode
            parameters['dwg']=decode(Path.cwd())
        if os.name!='nt':
            resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,1536*1024**2))
        def opened(count):
            if parameters.get('discover'):
                Path('pages.txt').write_text(str(count),encoding='ascii')
        data=read_drawing(Path('source'+suffix),parameters,Path('sheet.png'),opened=opened)
        report={'ok':True,'reading':data}
    except CannotRead as failure:
        report={'ok':False,'code':str(failure.args[0])}
    except (MemoryError,OverflowError,RecursionError):
        report={'ok':False,'code':'limit'}
    except Exception:
        report={'ok':False,'code':'invalid'}
    Path('result.json').write_text(json.dumps(report,allow_nan=False,ensure_ascii=False),'utf8')
