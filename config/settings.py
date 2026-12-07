import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_flag(name, default):
    return os.environ.get(name, default).strip().lower() in ('1', 'true', 'yes', 'on')


# Local development defaults. See README before deploying publicly.
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'local-development-only-do-not-deploy')
DEBUG = env_flag('DJANGO_DEBUG', '1')
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1,[::1]').split(',')

INSTALLED_APPS = [
    'django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'django.contrib.messages',
    'django.contrib.staticfiles', 'pantry',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware', 'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request', 'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages', 'pantry.context_processors.pantrypal',
    ]},
}]
WSGI_APPLICATION = 'config.wsgi.application'

# Inventory Store. D3 proposes a 5 s timeout for database reads.
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.sqlite3',
    'NAME': os.environ.get('PANTRYPAL_DB_PATH', BASE_DIR / 'db.sqlite3'),
    'OPTIONS': {'timeout': 5},
}}
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'America/Los_Angeles'
USE_I18N = True
USE_TZ = True
STATIC_URL = 'static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'home'
LOGOUT_REDIRECT_URL = 'login'

# --- PantryPal external services (Deliverable 3) ------------------------------
# AI provider: "gemini" (Google Gemini; needs GEMINI_API_KEY), "demo" (local
# stand-in, nothing leaves the server), "anthropic" (Claude API; needs
# ANTHROPIC_API_KEY or `ant auth login`), or "off". Defaults to gemini when a
# Gemini key is set, otherwise demo.
_GEMINI_KEY_SET = bool(os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY'))
PANTRYPAL_AI_PROVIDER = os.environ.get('PANTRYPAL_AI_PROVIDER', 'gemini' if _GEMINI_KEY_SET else 'demo').strip().lower()
GEMINI_MODEL = os.environ.get('GEMINI_MODEL', 'gemini-3.8-flash')
PANTRYPAL_AI_MODEL = os.environ.get('PANTRYPAL_AI_MODEL', 'claude-opus-5-5')  # used by the anthropic provider
PANTRYPAL_AI_TIMEOUT_SECONDS = 30  # Proposed in D3; Product Owner approval pending.
PANTRYPAL_SCAN_MAX_BYTES = 3_500_000  # Keeps base64 photos under the provider's 5 MB image limit.
DATA_UPLOAD_MAX_MEMORY_SIZE = 5_000_000

# Google Analytics: fire-and-forget, only loaded when a measurement ID is set.
# What is collected and the consent notice still need Product Owner approval.
GA_MEASUREMENT_ID = os.environ.get('GA_MEASUREMENT_ID', '')

# Monitoring and error logging: provider failures and save errors go here.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'plain': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'formatter': 'plain'}},
    'loggers': {'pantry': {'handlers': ['console'], 'level': os.environ.get('PANTRYPAL_LOG_LEVEL', 'INFO')}},
}
