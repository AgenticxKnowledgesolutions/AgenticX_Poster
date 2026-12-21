"""
Django settings for poster_studio project.

Secured & Production-Ready Configuration.
"""

import os
import sys
from pathlib import Path
from urllib.parse import urlparse, unquote
from django.core.exceptions import ImproperlyConfigured

# Helper to clean env vars pasted with quotes, whitespace, or accidental "KEY=" prefixes
def _clean_env_value(value, key_name=None):
    if not value:
        return ''
    cleaned = value.strip().strip("'\"")
    if key_name and cleaned.startswith(f'{key_name}='):
        cleaned = cleaned.split('=', 1)[1].strip().strip("'\"")
    return cleaned

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


# -----------------------------------------------------------------------------
# 1. LIGHTWEIGHT ZERO-DEPENDENCY .ENV LOADER
# -----------------------------------------------------------------------------
def load_dotenv(env_path):
    """Load environment variables from a .env file if present."""
    if not env_path.exists():
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, val = line.split('=', 1)
                key = key.strip()
                val = val.strip().strip("'\"")
                # Do not overwrite variables already provided by the host environment
                if key not in os.environ:
                    os.environ[key] = val
    except Exception as e:
        print(f"Notice: Could not load .env file: {e}", file=sys.stderr)

# Load .env file from project root
load_dotenv(BASE_DIR / '.env')


# -----------------------------------------------------------------------------
# 2. CORE SECURITY SETTINGS: DEBUG & SECRET_KEY
# -----------------------------------------------------------------------------
# DEBUG: Defaults to False in production for maximum security!
# Set DEBUG=True in your local .env file only during development.
DEBUG = os.environ.get('DEBUG', 'False').lower() in ('true', '1', 't', 'yes')

# SECRET_KEY: Must be provided via environment in production.
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY') or os.environ.get('SECRET_KEY')

if not SECRET_KEY:
    if DEBUG:
        # Development fallback (safe only for local developer testing)
        SECRET_KEY = 'django-insecure-dev-fallback-key-for-local-testing-only-change-in-production'
        print("[WARNING] Running with development fallback SECRET_KEY. Set DJANGO_SECRET_KEY in production!", file=sys.stderr)
    else:
        raise ImproperlyConfigured(
            "CRITICAL SECURITY ERROR: The DJANGO_SECRET_KEY environment variable is not set. "
            "You must generate and set a secret key in your environment or .env file before running in production with DEBUG=False."
        )
elif not DEBUG and SECRET_KEY.startswith('django-insecure-'):
    raise ImproperlyConfigured(
        "CRITICAL SECURITY ERROR: You are using an automatically generated 'django-insecure-' key in production. "
        "Generate a strong 50+ character random secret key and set it via DJANGO_SECRET_KEY."
    )


# -----------------------------------------------------------------------------
# 3. ALLOWED_HOSTS & CSRF TRUSTED ORIGINS
# -----------------------------------------------------------------------------
ALLOWED_HOSTS = [
    'localhost',
    '127.0.0.1',
    '[::1]',
    'agenticx-poster.onrender.com',
    '.onrender.com',
]

allowed_hosts_str = os.environ.get('ALLOWED_HOSTS', '')
if allowed_hosts_str:
    if allowed_hosts_str.strip() == '*':
        ALLOWED_HOSTS = ['*']
    else:
        for h in allowed_hosts_str.split(','):
            h = h.strip()
            if h and h not in ALLOWED_HOSTS:
                ALLOWED_HOSTS.append(h)

# Render provides RENDER_EXTERNAL_HOSTNAME automatically
render_external_hostname = os.environ.get('RENDER_EXTERNAL_HOSTNAME')
if render_external_hostname and render_external_hostname not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(render_external_hostname)

# CSRF Trusted Origins for HTTPS form submissions & AJAX
CSRF_TRUSTED_ORIGINS = [
    'http://localhost:8000',
    'http://127.0.0.1:8000',
    'https://agenticx-poster.onrender.com',
    'https://*.onrender.com',
]

csrf_trusted_str = os.environ.get('CSRF_TRUSTED_ORIGINS', '')
if csrf_trusted_str:
    for o in csrf_trusted_str.split(','):
        o = o.strip()
        if o and o not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(o)

if render_external_hostname:
    render_origin = f'https://{render_external_hostname}'
    if render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(render_origin)


# -----------------------------------------------------------------------------
# 4. APPLICATION & MIDDLEWARE DEFINITION
# -----------------------------------------------------------------------------
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'posters.apps.PostersConfig',
]

# Cloudinary cloud media storage (activated when CLOUDINARY_URL is present)
CLOUDINARY_URL_RAW = _clean_env_value(os.environ.get('CLOUDINARY_URL', ''), 'CLOUDINARY_URL')
CLOUDINARY_ACTIVE = False
CLOUDINARY_INIT_ERROR = None
CLOUDINARY_STORAGE = None

if CLOUDINARY_URL_RAW:
    try:
        parsed_cloudinary = urlparse(CLOUDINARY_URL_RAW)
        if parsed_cloudinary.scheme != 'cloudinary' or not parsed_cloudinary.hostname or not parsed_cloudinary.username or not parsed_cloudinary.password:
            raise ValueError("CLOUDINARY_URL must use format cloudinary://<api_key>:<api_secret>@<cloud_name>")
        cloud_name = parsed_cloudinary.hostname
        api_key = unquote(parsed_cloudinary.username)
        api_secret = unquote(parsed_cloudinary.password)

        # Keep normalized value in env for the cloudinary SDK (preserving URL-encoding)
        os.environ['CLOUDINARY_URL'] = CLOUDINARY_URL_RAW

        import cloudinary
        import cloudinary_storage

        cloudinary.config(
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
            secure=True,
        )

        # Append cloudinary_storage AFTER django.contrib.staticfiles because WhiteNoise handles static files
        INSTALLED_APPS.append('cloudinary_storage')
        INSTALLED_APPS.append('cloudinary')

        CLOUDINARY_STORAGE = {
            'CLOUD_NAME': cloud_name,
            'API_KEY': api_key,
            'API_SECRET': api_secret,
            'SECURE': True,
        }
        CLOUDINARY_ACTIVE = True
    except Exception as exc:
        CLOUDINARY_INIT_ERROR = f'{type(exc).__name__}: {exc}'
        print(f'[WARNING] Cloudinary disabled due to error: {CLOUDINARY_INIT_ERROR}', file=sys.stderr)

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# Integrate WhiteNoise for efficient static asset serving in production if installed
try:
    import whitenoise
    MIDDLEWARE.insert(1, 'whitenoise.middleware.WhiteNoiseMiddleware')
except ImportError:
    pass

ROOT_URLCONF = 'poster_studio.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'posters' / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.media',
            ],
        },
    },
]

WSGI_APPLICATION = 'poster_studio.wsgi.application'


# -----------------------------------------------------------------------------
# 5. DATABASE CONFIGURATION
# -----------------------------------------------------------------------------
# Supports standard SQLite locally, and DATABASE_URL for Postgres/MySQL in production
database_url = _clean_env_value(os.environ.get('DATABASE_URL', ''), 'DATABASE_URL')
DATABASE_URL_WARNING = None
if database_url:
    url = urlparse(database_url)
    scheme = (url.scheme or '').lower()
    engine = None
    if scheme in ('postgres', 'postgresql', 'postgresql+psycopg2', 'postgresql+psycopg'):
        engine = 'django.db.backends.postgresql'
    elif scheme in ('mysql', 'mysql+pymysql'):
        engine = 'django.db.backends.mysql'
    elif scheme in ('sqlite', 'sqlite3'):
        engine = 'django.db.backends.sqlite3'
    else:
        DATABASE_URL_WARNING = f'Unrecognized DATABASE_URL scheme "{scheme or "empty"}"; falling back to SQLite.'
        print(f'[WARNING] {DATABASE_URL_WARNING}', file=sys.stderr)
        engine = 'django.db.backends.sqlite3'

    if engine == 'django.db.backends.sqlite3':
        DATABASES = {
            'default': {
                'ENGINE': engine,
                'NAME': url.path[1:] if (scheme in ('sqlite', 'sqlite3') and url.path) else BASE_DIR / 'db.sqlite3',
            }
        }
    else:
        db_config = {
            'ENGINE': engine,
            'NAME': unquote(url.path[1:]),
            'USER': unquote(url.username) if url.username else '',
            'PASSWORD': unquote(url.password) if url.password else '',
            'HOST': url.hostname or '',
            'PORT': url.port or '',
            'CONN_MAX_AGE': 600,
        }
        # SSL Mode support for hosted Postgres (Render, Supabase, Neon, AWS RDS)
        if url.query:
            query_params = dict(param.split('=', 1) for param in url.query.split('&') if '=' in param)
            if 'sslmode' in query_params:
                db_config['OPTIONS'] = {'sslmode': query_params['sslmode']}
        elif engine == 'django.db.backends.postgresql' and url.hostname not in ('localhost', '127.0.0.1'):
            db_config['OPTIONS'] = {'sslmode': 'require'}

        DATABASES = {
            'default': db_config
        }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }


# -----------------------------------------------------------------------------
# 6. PASSWORD VALIDATION
# -----------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# -----------------------------------------------------------------------------
# 7. INTERNATIONALIZATION
# -----------------------------------------------------------------------------
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True


# -----------------------------------------------------------------------------
# 8. STATIC & MEDIA ASSETS
# -----------------------------------------------------------------------------
STATIC_URL = '/static/'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]
# STATIC_ROOT: Where collectstatic copies files for production serving
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Static and media asset storage configuration
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage" if 'whitenoise.middleware.WhiteNoiseMiddleware' in MIDDLEWARE else "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}
# Do not crash the build if optional asset source maps are omitted
WHITENOISE_MANIFEST_STRICT = False

# Activate Cloudinary for media uploads when CLOUDINARY_URL initialized cleanly
if CLOUDINARY_ACTIVE:
    STORAGES["default"] = {
        "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
    }

# Backward-compatibility shims for django-cloudinary-storage==0.3.0 on Django 5.1+/6.x
STATICFILES_STORAGE = STORAGES["staticfiles"]["BACKEND"]
DEFAULT_FILE_STORAGE = STORAGES["default"]["BACKEND"]

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'


# -----------------------------------------------------------------------------
# 9. PRODUCTION SECURITY HEADERS & SSL SETTINGS
# -----------------------------------------------------------------------------
if not DEBUG:
    # Reverse proxy header (essential for Render, Railway, Heroku, Nginx, AWS)
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

    # SSL / HTTPS Redirect: set SECURE_SSL_REDIRECT=True when running over HTTPS
    SECURE_SSL_REDIRECT = os.environ.get('SECURE_SSL_REDIRECT', 'False').lower() in ('true', '1', 't', 'yes')

    # Cookies only transmitted over secure HTTPS connections
    SESSION_COOKIE_SECURE = os.environ.get('SESSION_COOKIE_SECURE', 'True').lower() in ('true', '1', 't', 'yes')
    CSRF_COOKIE_SECURE = os.environ.get('CSRF_COOKIE_SECURE', 'True').lower() in ('true', '1', 't', 'yes')

    # Browser defense headers
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = 'DENY'

    # HTTP Strict Transport Security (HSTS)
    if SECURE_SSL_REDIRECT:
        SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '31536000'))
        SECURE_HSTS_INCLUDE_SUBDOMAINS = True
        SECURE_HSTS_PRELOAD = True
    else:
        SECURE_HSTS_SECONDS = int(os.environ.get('SECURE_HSTS_SECONDS', '0'))
