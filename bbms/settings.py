"""
Django settings for BBMS (Build Brighton Member System).

Everything that differs between a laptop, staging and production comes from environment
variables (or a `.env` file in the project root when developing). See `.env.example`.
The defaults are safe for local development only.
"""

import base64
import hashlib
import sys
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    SECURE_SSL_REDIRECT=(bool, False),
)
# A .env file is optional; real deployments set environment variables instead.
environ.Env.read_env(BASE_DIR / ".env")

DEBUG = env("DEBUG")
# A demo site for trying BBMS out (made-up members, pretend payments and devices): every page says so, and the fakes
# that stand in for GoCardless, Stripe, PayPal, Discord, Moodle and the devices are on (apps/core/fakes.py), as they
# are when developing. Never on the live site.
DEMO_SITE = env.bool("DEMO_SITE", default=False)
# The shadow site (spec 08 §8.3): a nightly copy of the live legacy data, for comparing the two systems before cutover.
# It holds real members' data but must never reach anyone: no emails, payments, Discord, Moodle or heartbeats (their
# settings are blanked at the end of this file, whatever the environment says), the billing jobs always run as dry
# runs, and only admins can use its pages. Never on the live site, and never with DEMO_SITE or DEBUG.
SHADOW_SITE = env.bool("SHADOW_SITE", default=False)
# Where those fakes keep their state between requests: the project folder unless set (a demo site in a container sets
# it to a volume, so a redeploy keeps it).
FAKES_DIR = env("FAKES_DIR", default=str(BASE_DIR))
# True while `manage.py test` runs (the test runner turns DEBUG off, so code can't rely on it).
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

# Never use the development key in production: settings refuse to start without a real one.
SECRET_KEY = env("SECRET_KEY", default="dev-only-insecure-key" if DEBUG else None)
if not SECRET_KEY:
    raise environ.ImproperlyConfigured("Set the SECRET_KEY environment variable (or DEBUG=True for development).")

ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # BBMS apps
    "apps.core",
    "apps.members",
    "apps.access",
    "apps.equipment",
    "apps.payments",
    "apps.legacy",
    "apps.site_settings",
    "apps.storage",
    "apps.billing",
    "apps.profiles",
    "apps.discord",
    "apps.notifications",
    "apps.proposals",
    "apps.expenses",
    "apps.finance",
    "apps.signin",
    "oauth2_provider",
    "apps.moodle",
    "apps.group_email",
    "apps.vouching",
    "apps.shadow",
    "apps.firewatch",
]

MIDDLEWARE = [
    "apps.core.middleware.health_check",  # first: the platform calls it by IP address, over HTTP
    "apps.shadow.middleware.record_device_requests",  # does nothing unless SHADOW_SITE (08 §8.3)
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.htmx_login_redirect",  # a part of a page that refreshes itself after logging out
    "apps.core.middleware.shadow_site_admins_only",  # does nothing unless SHADOW_SITE
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.signin.middleware.SigninMiddleware",  # banned members logged out; two-factor for the admin site (06 §6.11)
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "bbms.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site",
                "apps.notifications.context_processors.unread",
                "apps.firewatch.context_processors.fire_watch",
            ],
        },
    },
]

WSGI_APPLICATION = "bbms.wsgi.application"

# Database: PostgreSQL in staging/production (DATABASE_URL=postgres://...),
# SQLite on a laptop if DATABASE_URL isn't set.
DATABASES = {"default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)

# Members log in with their email address (see apps/members/models.py).
AUTH_USER_MODEL = "members.Member"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"

# New passwords use Django's default (PBKDF2). Passwords migrated from the legacy system are
# bcrypt hashes; members can log in with them and are upgraded automatically (spec 08 §8.2).
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "apps.members.hashers.LegacyBcryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/London"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
# Uploaded files (member photos): a private DigitalOcean Spaces bucket in production (spec 01 §1.8), never public-read;
# links to them are signed and expire. Without SPACES_BUCKET, files go in MEDIA_ROOT (development only: App
# Platform's disk is wiped on every deploy).
MEDIA_URL = "media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
SPACES_BUCKET = env("SPACES_BUCKET", default="")
if SPACES_BUCKET:
    DEFAULT_STORAGE = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": SPACES_BUCKET,
            "endpoint_url": env("SPACES_ENDPOINT", default="https://lon1.digitaloceanspaces.com"),
            "region_name": env("SPACES_REGION", default="lon1"),
            "access_key": env("SPACES_KEY"),
            "secret_key": env("SPACES_SECRET"),
            "default_acl": "private",
            "querystring_auth": True,  # signed links
            "querystring_expire": 300,  # seconds
            "file_overwrite": False,
        },
    }
else:
    DEFAULT_STORAGE = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
STORAGES = {
    "default": DEFAULT_STORAGE,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Email: printed to the console when developing; a real provider's SMTP server in production (spec 01 §1.8).
# Set EMAIL_HOST (and usually the user and password) and mail goes by SMTP; leave it unset and emails are only printed
# to the log, which `check --deploy` warns about. Port 587 with STARTTLS is the usual; for a provider that wants
# port 465, set EMAIL_PORT=465 and EMAIL_USE_SSL=True (the two encryptions can't be used together).
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend",
)
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")  # a secret: set it as an encrypted variable
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=not EMAIL_USE_SSL)
# A slow mail server must not hold up a web request or a nightly job for long.
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="BBMS <noreply@bbms.buildbrighton.com>")

# Phone and browser notifications (Web Push, spec 06 §6.5). The private key is a secret: 32 bytes, base64url, made
# with `manage.py push_keys`. Blank means notifications stay on the site only. Changing it turns push off on every
# device until each member turns it on again.
WEB_PUSH_PRIVATE_KEY = env("WEB_PUSH_PRIVATE_KEY", default="")
# Who the push services can contact about this site's notifications (a mailto: or https: address).
WEB_PUSH_CONTACT = env("WEB_PUSH_CONTACT", default="mailto:noreply@bbms.buildbrighton.com")

# The space's name is an admin setting (apps/site_settings, 02 §2.8), not an environment variable.
# The site's public address, for links that leave the site: emails, QR codes on device screens.
SITE_URL = env("SITE_URL", default="http://localhost:8000").rstrip("/")

# Keys that encrypt proofs of identity in the database (spec 03 §3.1), so backups and dumps hold only ciphertext.
# One or more Fernet keys, comma-separated: the first encrypts, all of them decrypt (for changing keys; see
# `manage.py rotate_id_document_key`). Make one with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Keep it only in the app's environment: never in the repo, the database or the shadow site (08). Without it,
# production refuses uploads. When developing, a key is worked out from SECRET_KEY instead.
ID_DOCUMENT_KEYS = env.list("ID_DOCUMENT_KEYS", default=[])
if not ID_DOCUMENT_KEYS and DEBUG:
    ID_DOCUMENT_KEYS = [
        base64.urlsafe_b64encode(hashlib.sha256(b"bbms id documents, development only:" + SECRET_KEY.encode()).digest())
    ]

# GoCardless (Direct Debit, spec 04 §4.2). Without a token, development and tests use a fake that sends nothing.
# Use a sandbox token everywhere but the live site; the shadow site gets a read-only one (08).
GOCARDLESS_ACCESS_TOKEN = env("GOCARDLESS_ACCESS_TOKEN", default="")
GOCARDLESS_ENVIRONMENT = env("GOCARDLESS_ENVIRONMENT", default="sandbox")  # or "live"
# Webhook endpoint secret, from GoCardless's dashboard (Developers → Webhooks). Webhooks are refused without it.
GOCARDLESS_WEBHOOK_SECRET = env("GOCARDLESS_WEBHOOK_SECRET", default="")

# Heartbeats for the nightly billing jobs (spec 01 §1.8): each job's ping URL at a monitoring service such as
# Healthchecks.io (https://hc-ping.com/<uuid>). The job pings <url>/start, then <url> or <url>/fail. Empty: no pings.
JOB_HEARTBEATS = {
    job: env(f"HEARTBEAT_{job.upper()}", default="")
    for job in ("create_charges", "bill_members", "check_memberships", "retry_direct_debits")
}

# Stripe (card payments, spec 04 §4.3). Without a key, development and tests use a fake that sends nothing.
# Use a test-mode key (sk_test_...) everywhere but the live site.
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
# The webhook endpoint's signing secret (whsec_...), from Stripe's dashboard. Webhooks are refused without it.
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")

# Discord (spec 06 §6.14): members link their Discord account, and BBMS adds them to the server and keeps their
# member / former-member role right. From the Discord developer portal (the application's OAuth2 and Bot pages) and
# the server (with Developer Mode on, right-click → Copy ID). Without them, development and tests use a fake
# (/dev/discord/) and a live site doesn't ask members to link Discord.
DISCORD_CLIENT_ID = env("DISCORD_CLIENT_ID", default="")
DISCORD_CLIENT_SECRET = env("DISCORD_CLIENT_SECRET", default="")
DISCORD_BOT_TOKEN = env("DISCORD_BOT_TOKEN", default="")
DISCORD_GUILD_ID = env("DISCORD_GUILD_ID", default="")  # the server
DISCORD_MEMBER_ROLE_ID = env("DISCORD_MEMBER_ROLE_ID", default="")  # given while someone is a member
DISCORD_FORMER_MEMBER_ROLE_ID = env("DISCORD_FORMER_MEMBER_ROLE_ID", default="")  # given once they've left
# Where BBMS posts the welcome message (its text is in the admin's Settings). Empty: no welcome message.
DISCORD_WELCOME_CHANNEL_ID = env("DISCORD_WELCOME_CHANNEL_ID", default="")
DISCORD_ANNOUNCEMENT_CHANNEL_ID = env("DISCORD_ANNOUNCEMENT_CHANNEL_ID", default="")  # proposals (06 §6.3)

# PayPal (subscriptions and credit top-ups, spec 04 §4.4; not built yet). The space's PayPal account: every PayPal
# button pays it, and IPNs for any other account are refused. Old accounts, during a switch to a new one: their
# payments are still recorded, but members are never asked to pay them.
PAYPAL_ACCOUNT_EMAIL = env("PAYPAL_ACCOUNT_EMAIL", default="")
PAYPAL_OLD_ACCOUNT_EMAILS = env.list("PAYPAL_OLD_ACCOUNT_EMAILS", default=[])
PAYPAL_SANDBOX = env.bool("PAYPAL_SANDBOX", default=True)  # False only on the live and shadow sites

# Moodle (spec 06 §6.12). Its address is an admin setting. The web-service token lets BBMS ask Moodle whether a member
# has finished a course (a dedicated Moodle account with the least rights needed). Without it, development and tests use
# a fake, and a live site can't check courses.
MOODLE_TOKEN = env("MOODLE_TOKEN", default="")
# "Log in with BBMS": BBMS is an OpenID Connect provider for Moodle. Tokens are signed with this RSA private key (PEM;
# in an environment variable write each line break as \n). Without it the provider is switched off.
OIDC_RSA_PRIVATE_KEY = env("OIDC_RSA_PRIVATE_KEY", default="").replace("\\n", "\n")
OAUTH2_PROVIDER = {
    "OIDC_ENABLED": bool(OIDC_RSA_PRIVATE_KEY),
    "OIDC_RSA_PRIVATE_KEY": OIDC_RSA_PRIVATE_KEY,
    "OIDC_ISS_ENDPOINT": f"{SITE_URL}/o",
    "SCOPES": {"openid": "Know who you are", "profile": "Your name", "email": "Your email address"},
    "OAUTH2_VALIDATOR_CLASS": "apps.moodle.oidc.BBMSValidator",
    # Moodle's generic OAuth 2 login doesn't send PKCE. Its client has a secret, which is what protects the code.
    "PKCE_REQUIRED": False,
    "ACCESS_TOKEN_EXPIRE_SECONDS": 600,
    "ID_TOKEN_EXPIRE_SECONDS": 600,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 3600,
}

# Security settings for production (behind DigitalOcean App Platform's HTTPS proxy).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# The request header holding the visitor's own IP address, set by the hosting's proxy (spec 06 §6.11). Used only to
# rate-limit logins and password resets by address; empty turns those limits off (the limits by email still apply).
# On DigitalOcean App Platform: HTTP_DO_CONNECTING_IP. Never name a header the proxy doesn't overwrite: visitors could
# set it themselves.
CLIENT_IP_HEADER = env("CLIENT_IP_HEADER", default="")
SECURE_SSL_REDIRECT = env("SECURE_SSL_REDIRECT")
# /healthz is answered before this redirect and the host check (apps/core/middleware.py).
SESSION_COOKIE_SECURE = not DEBUG
# Cookies belong to a host name, not a port: two sites tried on the same host (say localhost through SSH tunnels) log
# each other out if their cookies share a name. A demo or test site sets its own names.
SESSION_COOKIE_NAME = env("SESSION_COOKIE_NAME", default="sessionid")
CSRF_COOKIE_NAME = env("CSRF_COOKIE_NAME", default="csrftoken")
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# HSTS: browsers always use HTTPS for this site. Starts at 1 hour in production; raise it once settled.
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=0 if DEBUG else 3600)
# Deliberately not applied to other buildbrighton.com subdomains (e.g. Moodle), so silence those two hints.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}

# The shadow site's nightly copy of the live data (apps/legacy/shadow.py): the private bucket the live server uploads
# encrypted dumps to (a key that can read it), and the certificate and private key the dumps are encrypted to (PEM; in
# an environment variable write each line break as \n). Only the shadow site sets these.
SHADOW_DUMPS_BUCKET = env("SHADOW_DUMPS_BUCKET", default="")
SHADOW_DUMPS_ENDPOINT = env("SHADOW_DUMPS_ENDPOINT", default="https://lon1.digitaloceanspaces.com")
SHADOW_DUMPS_REGION = env("SHADOW_DUMPS_REGION", default="lon1")
SHADOW_DUMPS_KEY = env("SHADOW_DUMPS_KEY", default="")
SHADOW_DUMPS_SECRET = env("SHADOW_DUMPS_SECRET", default="")
SHADOW_DUMP_CERT = env("SHADOW_DUMP_CERT", default="").replace("\\n", "\n")
SHADOW_DUMP_PRIVATE_KEY = env("SHADOW_DUMP_PRIVATE_KEY", default="").replace("\\n", "\n")
# Where the refresh copies photos and receipts from: legacy's public S3 folder, as `import_legacy --photos-from` takes
# it (https://s3-eu-west-1.amazonaws.com/<bucket>/production). Empty: no photos are copied.
SHADOW_PHOTOS_FROM = env("SHADOW_PHOTOS_FROM", default="")
# The daily comparison report (apps/shadow/report_email.py): the one email the shadow site sends, to these addresses
# only, through its own SMTP login (not EMAIL_HOST, which the shadow site never uses). Empty: not sent.
SHADOW_REPORT_TO = env.list("SHADOW_REPORT_TO", default=[])
SHADOW_REPORT_FROM = env("SHADOW_REPORT_FROM", default="")
SHADOW_REPORT_EMAIL_HOST = env("SHADOW_REPORT_EMAIL_HOST", default="")
SHADOW_REPORT_EMAIL_PORT = env.int("SHADOW_REPORT_EMAIL_PORT", default=587)
SHADOW_REPORT_EMAIL_USER = env("SHADOW_REPORT_EMAIL_USER", default="")
SHADOW_REPORT_EMAIL_PASSWORD = env("SHADOW_REPORT_EMAIL_PASSWORD", default="")  # a secret
SHADOW_REPORT_EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

# The shadow site sends nothing anywhere (see SHADOW_SITE above). Blanked here, last, so no environment variable can
# turn a service back on; a blank setting means "not configured" everywhere, and the fakes are off (no DEBUG/DEMO_SITE).
if SHADOW_SITE:
    if DEBUG or DEMO_SITE:
        raise environ.ImproperlyConfigured("SHADOW_SITE can't be used with DEBUG or DEMO_SITE.")
    EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"  # every email is dropped
    EMAIL_HOST = EMAIL_HOST_USER = EMAIL_HOST_PASSWORD = ""
    GOCARDLESS_ACCESS_TOKEN = ""  # a read-only token for checking payouts may come later (08); none yet
    STRIPE_SECRET_KEY = ""
    # The space's PayPal accounts are only accepted, for the notifications the live server copies here (08 §8.3);
    # checking one with PayPal is all that's sent. With no current account, no page offers PayPal.
    PAYPAL_OLD_ACCOUNT_EMAILS = [e for e in (PAYPAL_ACCOUNT_EMAIL, *PAYPAL_OLD_ACCOUNT_EMAILS) if e.strip()]
    PAYPAL_ACCOUNT_EMAIL = ""
    DISCORD_CLIENT_ID = DISCORD_CLIENT_SECRET = DISCORD_BOT_TOKEN = DISCORD_GUILD_ID = ""
    DISCORD_WELCOME_CHANNEL_ID = DISCORD_ANNOUNCEMENT_CHANNEL_ID = ""
    MOODLE_TOKEN = ""
    WEB_PUSH_PRIVATE_KEY = ""  # nothing reaches members' phones
    OIDC_RSA_PRIVATE_KEY = ""
    OAUTH2_PROVIDER.update(OIDC_ENABLED=False, OIDC_RSA_PRIVATE_KEY="")
    JOB_HEARTBEATS = dict.fromkeys(JOB_HEARTBEATS, "")
    ID_DOCUMENT_KEYS = []  # proofs of identity are never copied to the shadow site (08)
