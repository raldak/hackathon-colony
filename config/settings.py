"""Django settings. Everything deployment-specific comes from environment variables."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    """
    Read KEY=VALUE lines from a local .env, if there is one.

    `.env.example` has always told people to copy it to `.env`, but nothing read the result, so a
    local setting silently did nothing. A real environment variable always wins: this only fills
    in what the environment has not already set, so running under systemd, Docker or an instance
    role behaves exactly as before. Values are never logged — some of them are secrets.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


_load_env_file(BASE_DIR / ".env")


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-secret")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# Add-ons are ordinary Django apps, listed comma-separated in COLONY_ADDONS.
COLONY_ADDONS = env_list("COLONY_ADDONS", "addons.example_addon,addons.importer,addons.external_sources,"
                                           "addons.assistant_core,addons.line_explorer,addons.experiments,"
                                           "addons.strain_finder,addons.pk_assistant,"
                                           "addons.intake,addons.public_site")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "colony",
    *COLONY_ADDONS,
]

MIDDLEWARE = [
    "config.health.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"

if os.environ.get("POSTGRES_DB"):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["POSTGRES_DB"],
        "USER": os.environ.get("POSTGRES_USER", "colony"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }}
else:  # zero-setup local development
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("TIME_ZONE", "America/Los_Angeles")  # facility-local: birth and wean dates are local
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        *(["rest_framework.authentication.BasicAuthentication"] if DEBUG else []),  # dev scripts only
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "colony.pagination.Pages",
    "PAGE_SIZE": 100,
    "EXCEPTION_HANDLER": "colony.api.exception_handler",
    # Login attempts per client IP. Behind a load balancer, set NUM_PROXIES so the
    # real client IP is used rather than the balancer's.
    "DEFAULT_THROTTLE_RATES": {"login": os.environ.get("COLONY_LOGIN_RATE", "10/min"),
                               # each assistant question costs model tokens and outside requests
                               "assistant": os.environ.get("COLONY_ASSISTANT_RATE", "30/hour"),
                               # Reporting a bug needs no account, so it is paced per IP.
                               "feedback": os.environ.get("COLONY_FEEDBACK_RATE", "20/hour")},
    "NUM_PROXIES": int(os.environ["DJANGO_NUM_PROXIES"]) if os.environ.get("DJANGO_NUM_PROXIES") else None,
}

if not DEBUG:  # behind an HTTPS load balancer
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True

COLONY_WEBHOOK_URL = os.environ.get("COLONY_WEBHOOK_URL", "")

# Re-sync alert tasks right after a workflow (wean, exit, move...) instead of only in the daily run.
COLONY_REFRESH_TASKS_ON_EVENT = os.environ.get("COLONY_REFRESH_TASKS_ON_EVENT", "1") == "1"

# Outside data sources (addons/external_sources): the only hosts the app may contact.
# What the public pages say about this deployment. Blank means nobody has filled it in, and the
# page says so rather than inventing a contact.
COLONY_SITE = {
    "name": os.environ.get("COLONY_SITE_NAME", "Colony"),
    "institution": os.environ.get("COLONY_SITE_INSTITUTION", ""),
    "contact_name": os.environ.get("COLONY_SITE_CONTACT_NAME", ""),
    "contact_email": os.environ.get("COLONY_SITE_CONTACT_EMAIL", ""),
    # Who handles accounts and workspace access for THIS deployment. Deliberately empty:
    # a hardcoded institution's help desk is wrong for every other deployment, and the
    # page says "not configured" rather than sending someone to the wrong inbox.
    "it_help": os.environ.get("COLONY_SITE_IT_HELP", ""),
    "ai_policy_url": os.environ.get("COLONY_SITE_AI_POLICY_URL", ""),
    # A URL the browser can fetch: "/logo.svg" for a file dropped in frontend/public/, or a full
    # URL. Empty means no logo, and the masthead shows the name as text — which is a finished
    # look, not a placeholder.
    "logo_url": os.environ.get("COLONY_SITE_LOGO_URL", ""),
}

COLONY_EXTERNAL_HOSTS = env_list("COLONY_EXTERNAL_HOSTS",
                                      "www.informatics.jax.org,www.ebi.ac.uk,pubchem.ncbi.nlm.nih.gov,rest.rgd.mcw.edu")
COLONY_EXTERNAL_TIMEOUT = float(os.environ.get("COLONY_EXTERNAL_TIMEOUT", "20"))      # seconds per request
COLONY_EXTERNAL_USER_AGENT = os.environ.get("COLONY_EXTERNAL_USER_AGENT", "colony-app/0.1 (research software)")

# In-app assistants (addons/assistant_core): Claude on Amazon Bedrock. Credentials come from the
# environment (AWS_PROFILE locally, the instance or task role on AWS), never from settings.
# This account can call the Claude 4.6 models; the Anthropic SDK is pinned below 2.0 for them.
# Tests must never touch the shared cache below: config.testing.Runner swaps in an in-memory one
# for the duration of a run, because tests call cache.clear() and the file cache is real.
TEST_RUNNER = "config.testing.Runner"

# The assistants cache their answers, and a PK lookup costs two to four minutes of model time.
# Django's default cache is per-process memory, so every restart threw that away and each worker
# kept its own copy. A file-backed cache survives a restart and is shared across workers, which is
# what makes a repeat lookup instant. Set COLONY_CACHE_DIR to somewhere writable in a deployment.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": os.environ.get("COLONY_CACHE_DIR", str(BASE_DIR / ".cache")),
        "TIMEOUT": 60 * 60 * 24 * 7,
        "OPTIONS": {"MAX_ENTRIES": 2000},
    }
}

COLONY_ASSISTANT_MODEL = os.environ.get("COLONY_ASSISTANT_MODEL", "us.anthropic.claude-opus-4-6-v1")
# A shared account gets throttled on one model while the others have capacity. When that
# happens the assistants move down this list rather than showing an error.
COLONY_ASSISTANT_FALLBACK_MODELS = env_list(
    "COLONY_ASSISTANT_FALLBACK_MODELS",
    "us.anthropic.claude-sonnet-4-6,us.anthropic.claude-opus-4-5-20251101-v1:0")
COLONY_ASSISTANT_REGION = os.environ.get("COLONY_ASSISTANT_REGION", "us-west-2")
COLONY_ASSISTANT_EFFORT = os.environ.get("COLONY_ASSISTANT_EFFORT", "medium")
COLONY_ASSISTANT_MAX_TURNS = int(os.environ.get("COLONY_ASSISTANT_MAX_TURNS", "12"))
COLONY_ASSISTANT_MAX_TOKENS = int(os.environ.get("COLONY_ASSISTANT_MAX_TOKENS", "16000"))
COLONY_ASSISTANT_TIMEOUT = float(os.environ.get("COLONY_ASSISTANT_TIMEOUT", "120"))   # seconds per model call

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
