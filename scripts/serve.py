import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
os.environ.setdefault('DJANGO_SETTINGS_MODULE','edm.settings')
from edm.wsgi import application
from waitress import serve
from edm.core.backup_center import start
start()
serve(application,host=os.environ.get('EDM_BIND','127.0.0.1'),port=int(os.environ.get('EDM_PORT','8000')),threads=6,max_request_body_size=270*1024*1024)
