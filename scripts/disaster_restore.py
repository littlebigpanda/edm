"""Offline authenticated package recovery. Always restores to NEW database and runtime."""
import argparse
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import backup_volumes as volumes
from scripts.recovery_verification import verify_backup, targets
from scripts.restore_instance import ROOT, run


def recover(args):
    secret=volumes.regular(Path(args.key_file).absolute()).read_bytes().strip()
    if not secret:
        raise ValueError('Missing site key')
    work=Path(args.work).resolve()
    runtime=Path(args.runtime).resolve()
    package=Path(args.package).absolute()
    if work.exists() or not work.parent.is_dir() or (package.is_dir() and package in work.parents):
        raise ValueError('Use a new recovery workspace outside the package')
    targets(work,runtime,args.database,ROOT)
    if os.environ.get('PGDATABASE')==args.database:
        raise ValueError('Refuse current database')
    work.mkdir(mode=volumes.PRIVATE)
    total=sum(p.stat().st_size for p in volumes.members(package))
    volumes.room(work,total)
    manifest=volumes.decode(package,secret,work)
    if (work/'secret.key').read_bytes()!=secret:
        raise ValueError('Site mismatch')
    _,check=verify_backup(work,ROOT,allow_073=True)
    vault=sum(item['size'] for name,item in manifest['files'].items() if name.startswith('vault/'))
    print(json.dumps(dict(stage='unpacked',verified=check,required_vault_bytes=vault,
                          database_dump_bytes=manifest['files']['database.dump']['size'])),flush=True)
    if args.check_only:
        return
    if not runtime.parent.is_dir():
        raise ValueError('Missing isolated target parent')
    volumes.room(runtime.parent,vault)
    opts=SimpleNamespace(backup=work,database=args.database,runtime=runtime,pg_bin=args.pg_bin,
                         compatible_073=True,mode='restore',report=None)
    report,_=run(opts)
    # No previously authenticated sessions may cross a server rebuild.
    import psycopg
    with psycopg.connect(dbname=args.database,host=os.environ.get('PGHOST','127.0.0.1'),
                         user=os.environ.get('PGUSER','edm'),password=os.environ.get('PGPASSWORD',''),
                         port=os.environ.get('PGPORT','55432')) as c:
        from edm.core.backup_recovery import privacy
        privacy(c)
        c.execute('delete from django_session')
    print(json.dumps(dict(stage='isolated_restore',verification=report['verification'],
                          sessions_cleared=True,activated=False)),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    for name in ('package','key-file','work','runtime','database'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--pg-bin',default='/usr/local/bin')
    p.add_argument('--check-only',action='store_true')
    try:
        recover(p.parse_args())
    except Exception as exc:
        print('Recovery stopped: '+type(exc).__name__+'. Preserve the isolated directory for diagnosis.',file=sys.stderr)
        raise SystemExit(1)
