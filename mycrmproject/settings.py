import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

USE_TZ = True
TIME_ZONE = "Asia/Kolkata"

SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret")
DEBUG = os.getenv("DEBUG", "True").lower() == "true"
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "*").split(",")

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "leads_app",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]

ROOT_URLCONF = "mycrmproject.urls"

# IMPORTANT:
# Admin branding (templates/admin/base_site.html) will be picked from BASE_DIR/templates first
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",                 # <-- for admin override templates/admin/*
            BASE_DIR / "leads_app" / "templates",   # <-- your existing app templates
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.csrf",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

WSGI_APPLICATION = "mycrmproject.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

STATIC_URL = "/static/"

# Keep your existing static, plus global static for admin logo if you want
STATICFILES_DIRS = [
    BASE_DIR / "leads_app" / "static",
    BASE_DIR / "static",   # <-- put admin logo here: static/admin/img/logo.png (optional)
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "crm_dashboard"
LOGOUT_REDIRECT_URL = "login"

# Google Sheet (portfolio mode: disabled / optional)
SHEET_KEY = os.getenv("SHEET_KEY", "")
SHEET_TAB = os.getenv("SHEET_TAB", "Leads")
SERVICE_JSON = os.getenv("GOOGLE_SERVICE_JSON", "")
SHEET_TAB_DAILY_FOLLOWUP = os.getenv("SHEET_TAB_DAILY_FOLLOWUP", "Daily Followup")
SHEET_TAB_CLIENT = os.getenv("SHEET_TAB_CLIENT", "CLIENT DATA")
SHEET_TAB_ENQ = os.getenv("SHEET_TAB_ENQ", "Enq")
