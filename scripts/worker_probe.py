"""Compose probe: check the latest service on this host, without loading Django."""
import argparse
from datetime import datetime,timezone
import hashlib
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from edm.worker_state import observed_state


def status(service):
    if (Path(os.environ['EDM_RUNTIME'])/'maintenance.lock').is_file():
        return 'paused'
    import psycopg
    from psycopg.rows import dict_row
    host_key=hashlib.sha256(socket.gethostname().encode('utf8')).hexdigest()
    with psycopg.connect(host=os.environ.get('PGHOST','127.0.0.1'),port=os.environ.get('PGPORT','55432'),
                         dbname=os.environ.get('PGDATABASE','edm'),user=os.environ.get('PGUSER','edm'),
                         password=os.environ.get('PGPASSWORD',''),connect_timeout=5,autocommit=True,
                         options='-c default_transaction_read_only=on -c statement_timeout=5000',
                         row_factory=dict_row) as db:
        values=db.execute("""SELECT stopped_at,phase_deadline_at,last_seen_at,last_progress_at,
                                    consecutive_errors,reminders
                             FROM core_workerstatus WHERE service=%s AND host_key=%s AND run_mode='service'
                             ORDER BY started_at DESC,id DESC LIMIT 1""",(service,host_key)).fetchone()
    if not values:return 'unknown'
    enabled={key for key in ('execution','issue','distribution','approval')
             if service=='engineering' and os.environ.get('EDM_'+key.upper()+'_REMINDERS_ENABLED','1')=='1'}
    return observed_state(SimpleNamespace(**values),datetime.now(timezone.utc),False,enabled)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service',required=True,choices=['preview','index','engineering'])
    service=parser.parse_args().service
    try:result=status(service)
    except Exception:result='unavailable'
    print(service,result)
    sys.exit(0 if result in {'paused','healthy','busy'} else 1)
