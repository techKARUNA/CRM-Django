import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
load_dotenv(BASE_DIR / ".env")

USE_TZ = True
TIME_ZONE = "Asia/Kolkata"

SECRET_KEY = "dev-secret"
DEBUG = True
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.admin","django.contrib.auth","django.contrib.contenttypes",
    "django.contrib.sessions","django.contrib.messages","django.contrib.staticfiles",
    "leads_app",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware","django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware","django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware","django.contrib.messages.middleware.MessageMiddleware",
]

ROOT_URLCONF = "mycrmproject.urls"
TEMPLATES = [{
    "BACKEND":"django.template.backends.django.DjangoTemplates",
    "DIRS":[BASE_DIR / "leads_app" / "templates"],
    "APP_DIRS":True,
    "OPTIONS":{"context_processors":[
        "django.template.context_processors.debug",
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.template.context_processors.csrf",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "mycrmproject.wsgi.application"

DATABASES = {
    'default': {
        'ENGINE': 'mssql',
        'NAME': 'IIECL',               
        'USER': 'db_analysis_user',   
        'PASSWORD': 'R2@dbr8',   
        'HOST': '192.168.1.102',
        'PORT': '1433',
        'OPTIONS': {
            'driver': 'ODBC Driver 17 for SQL Server',
        },
    }
}

STATIC_URL = "/static/"
STATICFILES_DIRS = [
    BASE_DIR / "leads_app" / "static",
]


LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "crm_dashboard"
LOGOUT_REDIRECT_URL = "login"

# Google Sheets
SHEET_KEY  = os.getenv("SHEET_KEY","")      
SHEET_TAB  = os.getenv("SHEET_TAB","Leads")
SERVICE_JSON = os.getenv("GOOGLE_SERVICE_JSON","credentials.json")
SHEET_TAB_DAILY_FOLLOWUP = os.getenv("SHEET_TAB_DAILY_FOLLOWUP","Daily Followup")
