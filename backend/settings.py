"""
Django settings for DocuMind AI (v2).

All environment-specific values come from environment variables / .env.
See .env.example for the full list.
"""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    return str(env(name, '1' if default else '0')).lower() in ('1', 'true', 'yes', 'on')


DEV_SECRET_KEY = 'dev-only-insecure-key-change-me'
SECRET_KEY = env('DJANGO_SECRET_KEY') or DEV_SECRET_KEY
DEBUG = env_bool('DJANGO_DEBUG', True)
if not DEBUG and SECRET_KEY == DEV_SECRET_KEY:
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('Set DJANGO_SECRET_KEY in .env before running with DJANGO_DEBUG=0.')
ALLOWED_HOSTS = [h.strip() for h in env('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',') if h.strip()]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',   # revoked refresh tokens (sign-out, rotation)
    'corsheaders',
    'accounts',
    'documents',
    'assistant',
    'audit',
    'notifications',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',   # serves admin static files when DEBUG is off
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'backend.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'backend.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('DB_NAME', 'docuvault_db'),
        'USER': env('DB_USER', 'postgres'),
        'PASSWORD': env('DB_PASSWORD', 'mysecretpassword'),
        'HOST': env('DB_HOST', 'localhost'),
        'PORT': env('DB_PORT', '5433'),
    }
}

# Passwords follow NIST SP 800-63B rev. 4 (see accounts/security.py): length plus a blocklist of common and
# context-specific passwords, no composition rules, no expiry. 15 characters is NIST's minimum when the password
# is the only sign-in factor.
PASSWORD_MIN_LENGTH = int(env('PASSWORD_MIN_LENGTH', '15'))
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': PASSWORD_MIN_LENGTH}},
    {'NAME': 'accounts.security.MaximumLengthValidator', 'OPTIONS': {'max_length': 128}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'accounts.security.ContextWordsValidator'},
]
PASSWORD_RESET_TIMEOUT = 3600            # reset links work for one hour
LOGIN_LOCKOUT_ATTEMPTS = 10              # failed sign-ins in a row before an account is paused (NIST: at most 100)
LOGIN_LOCKOUT_SECONDS = 15 * 60

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Karachi'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Uploads
MAX_UPLOAD_MB = int(env('MAX_UPLOAD_MB', '25'))
MAX_PAGES = int(env('MAX_PAGES', '300'))
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_MB * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# The browser app reaches the API on its own origin (Vite proxies /api in development, nginx in Docker), so the
# session cookie stays same-site. CORS is kept for tools that call the API from the Vite port directly.
CORS_ALLOWED_ORIGINS = [o.strip() for o in env('CORS_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173').split(',')]
CORS_ALLOW_CREDENTIALS = True

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'accounts.authentication.DocuMindJWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_THROTTLE_CLASSES': (
        'rest_framework.throttling.UserRateThrottle',
        'rest_framework.throttling.AnonRateThrottle',
    ),
    'DEFAULT_THROTTLE_RATES': {
        'user': '600/hour',
        'anon': '60/hour',
        'assistant': env('ASSISTANT_RATE', '20/min'),
        'login': env('LOGIN_RATE', '20/min'),                 # per address, on top of the per-account lockout
        'password_reset': env('PASSWORD_RESET_RATE', '10/hour'),
        'password_check': '60/min',
        'session': '120/min',
    },
}

# Sessions (NIST SP 800-63B, AAL2 reauthentication): a short access token kept only in the page's memory, and a
# refresh token in an HttpOnly cookie that page scripts cannot read. The session ends after SESSION_IDLE_MINUTES
# without activity or SESSION_MAX_HOURS after sign-in, whichever comes first. Each refresh replaces the refresh token
# and revokes the old one; signing out revokes it too.
SESSION_IDLE_MINUTES = int(env('SESSION_IDLE_MINUTES', '30'))
SESSION_MAX_HOURS = int(env('SESSION_MAX_HOURS', '12'))
REFRESH_COOKIE_NAME = 'documind_session'
REFRESH_COOKIE_PATH = '/api/auth/'
REFRESH_COOKIE_SECURE = env_bool('REFRESH_COOKIE_SECURE', not DEBUG)
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(minutes=SESSION_IDLE_MINUTES),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'TOKEN_REFRESH_SERIALIZER': 'accounts.authentication.DocuMindTokenRefreshSerializer',
}

# ---- AI / processing configuration ----
LLM_PROVIDER = env('LLM_PROVIDER', 'groq')
LLM_MODEL = env('LLM_MODEL', 'openai/gpt-oss-20b')
# Used automatically when the main text model is rate-limited or down (only if its API key is set)
LLM_FALLBACK_PROVIDER = env('LLM_FALLBACK_PROVIDER', 'gemini')
LLM_FALLBACK_MODEL = env('LLM_FALLBACK_MODEL', 'gemini-flash-lite-latest')
VISION_PROVIDER = env('VISION_PROVIDER', 'gemini')
# Flash-Lite read real student handwriting more accurately than 2.5 Flash in our test (ml/train_ocr_router.py) and
# its free tier allows far more pages per day; 2.5 Flash ran out after about 20 pages.
VISION_MODEL = env('VISION_MODEL', 'gemini-flash-lite-latest')
# Search model: the version fine-tuned on contracts (ml/train_embeddings.py) when it is present, otherwise the
# general model it was trained from. Both make 384-number vectors; after switching, run `manage.py reembed`.
FINETUNED_EMBEDDING_DIR = BASE_DIR / 'ml' / 'models' / 'embed-cuad-minilm'
EMBEDDING_MODEL = env('EMBEDDING_MODEL', str(FINETUNED_EMBEDDING_DIR) if (FINETUNED_EMBEDDING_DIR / 'config.json').exists()
                      else 'all-MiniLM-L6-v2')
EMBEDDING_DIM = 384
# Optional cross-encoder that re-orders the best search candidates. Off by default: it helped the general search
# model but made results worse on top of the fine-tuned one (evaluation EV-2). Set e.g.
# RERANK_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2 to turn it on.
RERANK_MODEL = env('RERANK_MODEL', '')
RERANK_CANDIDATES = int(env('RERANK_CANDIDATES', '30'))
CLAUSE_MODEL_DIR = BASE_DIR / env('CLAUSE_MODEL_DIR', 'ml/models/clause-classifier')
TESSERACT_CMD = env('TESSERACT_CMD', r'C:\Program Files\Tesseract-OCR\tesseract.exe')
HANDWRITING_CONFIDENCE_THRESHOLD = float(env('HANDWRITING_CONFIDENCE_THRESHOLD', '70'))
# Field confidence below this goes to the human verification queue
REVIEW_CONFIDENCE_THRESHOLD = float(env('REVIEW_CONFIDENCE_THRESHOLD', '0.75'))
# Reminders: in-app always; e-mail only when REMINDER_EMAILS=1 (console backend prints mails in development)
REMINDER_EMAILS = env_bool('REMINDER_EMAILS', False)
APP_URL = env('APP_URL', 'http://localhost:5173')
EMAIL_BACKEND = env('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
DEFAULT_FROM_EMAIL = env('DEFAULT_FROM_EMAIL', 'DocuMind <noreply@documind.local>')
# When True, uploads are processed inside the request (tests / demos without a worker)
PROCESS_INLINE = env_bool('PROCESS_INLINE', False)

# Answer and change-summary cache in the database: shared by every web worker process and the management commands
# (so `manage.py demo_check --warm` warms what the web server serves) and kept across restarts.
# Created with `manage.py createcachetable` (the Docker start command runs it).
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.db.DatabaseCache', 'LOCATION': 'documind_cache',
                      'OPTIONS': {'MAX_ENTRIES': 5000}}}
