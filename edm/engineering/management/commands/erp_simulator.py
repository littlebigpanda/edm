"""Loopback synthetic ERP test server. Never use it as an enterprise ERP."""
import hashlib,hmac,json,socket,sqlite3
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from django.conf import settings
from django.core.management.base import BaseCommand
from edm.core.services import canonical
from edm.engineering.erp import simulator_secret

class Command(BaseCommand):
    help='Run a loopback-only idempotent ERP simulator for synthetic acceptance.'
    def add_arguments(self,parser):parser.add_argument('--port',type=int,default=8855)
    def handle(self,*args,**options):
        if not settings.ERP_INTEGRATION_ENABLED:raise ValueError('ERP 对接已暂停，不启动模拟器')
        port=options['port']
        if not 1024<=port<=65535:raise ValueError('Use an unprivileged loopback port')
        database=settings.RUNTIME/'erp-simulator.sqlite3';secret=simulator_secret()
        with sqlite3.connect(database) as connection:connection.execute('CREATE TABLE IF NOT EXISTS records (key TEXT PRIMARY KEY, sha256 TEXT NOT NULL, payload TEXT NOT NULL, external_id TEXT NOT NULL)')
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,status,data):
                body=canonical(data);self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):self.reply(200 if self.path=='/healthz' else 404,{'service':'synthetic ERP simulator'})
            def do_POST(self):
                if self.path!='/upsert' or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+secret):self.reply(403,{'error':'forbidden'});return
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=16*1024*1024:raise ValueError('payload limit')
                    self.connection.settimeout(10);data=json.loads(self.rfile.read(length));key=data['key'];digest=data['sha256'];payload=data['payload']
                    if not isinstance(key,str) or not 1<=len(key)<=100 or hashlib.sha256(canonical(payload)).hexdigest()!=digest:raise ValueError('payload mismatch')
                    external_id='MOCK-'+hashlib.sha256(key.encode()).hexdigest()[:20]
                    with sqlite3.connect(database,timeout=10) as connection:
                        connection.execute('BEGIN IMMEDIATE');old=connection.execute('SELECT sha256,external_id FROM records WHERE key=?',(key,)).fetchone()
                        if old and old[0]!=digest:self.reply(409,{'error':'idempotency content mismatch'});return
                        if not old:connection.execute('INSERT INTO records VALUES (?,?,?,?)',(key,digest,canonical(payload).decode(),external_id))
                        else:external_id=old[1]
                    # Local acceptance can simulate a committed write whose response is lost.
                    marker=settings.RUNTIME/'erp-simulator-drop-once'
                    if marker.exists():
                        marker.unlink();self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                    self.reply(200,{'key':key,'sha256':digest,'external_id':external_id,'status':'UNCHANGED' if old else 'UPSERTED'})
                except Exception as error:
                    try:self.reply(400,{'error':str(error)[:200]})
                    except OSError:pass
        ThreadingHTTPServer(('127.0.0.1',port),Handler).serve_forever()
