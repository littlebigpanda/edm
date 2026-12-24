import os
from pathlib import Path
from edm.processing import Limits

BASE_DIR = Path(__file__).resolve().parent.parent
EDM_ROLE_PILOT_ENABLED = os.environ.get('EDM_ROLE_PILOT_ENABLED','0') == '1'
EDM_TITLE_BLOCK_AUTO = os.environ.get('EDM_TITLE_BLOCK_AUTO','1') == '1'
EDM_OCR_ENABLED = os.environ.get('EDM_OCR_ENABLED','0') == '1'
EDM_OCR_LANGUAGE = os.environ.get('EDM_OCR_LANGUAGE','chi_sim+eng')
EDM_OCR_ENGINE = os.environ.get('EDM_OCR_ENGINE','tesseract')
EDM_PROCESSING = Limits.from_env()
EDM_SEPARATE_INDEX = os.environ.get('EDM_SEPARATE_INDEX','0') == '1'
RUNTIME = Path(os.environ.get('EDM_RUNTIME', BASE_DIR / 'runtime')).resolve()
RUNTIME.mkdir(parents=True, exist_ok=True)
SECRET_FILE = RUNTIME / 'secret.key'
if not SECRET_FILE.exists():
    import secrets
    SECRET_FILE.write_text(secrets.token_urlsafe(64), encoding='utf-8')
SECRET_KEY = os.environ.get('EDM_SECRET_KEY') or SECRET_FILE.read_text(encoding='utf-8').strip()
DEBUG = os.environ.get('EDM_DEBUG', '0') == '1'
EDM_TRIAL_MODE = os.environ.get('EDM_TRIAL_MODE','0') == '1'
DEMO_MODE = os.environ.get('EDM_DEMO_MODE', '0') == '1'
ERP_INTEGRATION_ENABLED = os.environ.get('EDM_ERP_ENABLED','0') == '1'
PAPER_COPIES_ENABLED = os.environ.get('EDM_PAPER_COPIES_ENABLED','0') == '1'
ENTERPRISE_APPROVALS_ENABLED = os.environ.get('EDM_ENTERPRISE_APPROVALS','0') == '1'
EXECUTION_REMINDERS_ENABLED = os.environ.get('EDM_EXECUTION_REMINDERS_ENABLED','1') == '1'
ISSUE_REMINDERS_ENABLED = os.environ.get('EDM_ISSUE_REMINDERS_ENABLED','1') == '1'
APPROVAL_REMINDERS_ENABLED = os.environ.get('EDM_APPROVAL_REMINDERS_ENABLED','1') == '1'
DISTRIBUTION_REMINDERS_ENABLED = os.environ.get('EDM_DISTRIBUTION_REMINDERS_ENABLED','1') == '1'
ALLOWED_HOSTS = os.environ.get('EDM_ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver').split(',')
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'edm.core','edm.engineering','edm.manufacturing']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware', 'edm.core.middleware.ReadOnlyMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
              'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
              'django.contrib.auth.middleware.AuthenticationMiddleware', 'edm.core.role_pilot_middleware.RolePilotMiddleware',
              'django.middleware.clickjacking.XFrameOptionsMiddleware']
ROOT_URLCONF = 'edm.urls'
DATABASES = {'default': {'ENGINE': 'django.db.backends.postgresql', 'NAME': os.environ.get('PGDATABASE', 'edm'),
                        'USER': os.environ.get('PGUSER', 'edm'), 'PASSWORD': os.environ.get('PGPASSWORD', ''),
                        'HOST': os.environ.get('PGHOST', '127.0.0.1'), 'PORT': os.environ.get('PGPORT', '55432'),
                        'CONN_MAX_AGE': 0, 'TEST': {'NAME': os.environ.get('PGTESTDATABASE','test_edm')}}}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
TIME_ZONE = 'Asia/Shanghai'
LANGUAGE_CODE = 'zh-hans'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Strict'
CSRF_COOKIE_SAMESITE = 'Strict'
CSRF_FAILURE_VIEW = 'edm.core.views.csrf_failure'
SESSION_COOKIE_SECURE = os.environ.get('EDM_HTTPS', '0') == '1'
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_TRUSTED_ORIGINS = [value.strip() for value in os.environ.get('EDM_CSRF_TRUSTED_ORIGINS','').split(',') if value.strip()]
# Enable only behind a proxy which replaces this header and blocks direct backend access.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO','https') if os.environ.get('EDM_TRUST_PROXY','0')=='1' else None
SESSION_COOKIE_AGE = 8 * 3600
DATA_UPLOAD_MAX_MEMORY_SIZE = 300 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
MAX_FILE_BYTES = int(os.environ.get('EDM_MAX_FILE_BYTES', 100 * 1024 * 1024))
MAX_PACKET_BYTES = 250 * 1024 * 1024
FILE_UPLOAD_TEMP_DIR = str(RUNTIME / 'tmp')
Path(FILE_UPLOAD_TEMP_DIR).mkdir(exist_ok=True)
PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher']
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 12}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'same-origin'
