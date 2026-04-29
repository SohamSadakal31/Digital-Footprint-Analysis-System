import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

_CONFIG_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _CONFIG_DIR.parent

# The local setup stores `.env` at the repo root, but we also support a
# backend-local `.env` for flexibility. Explicit paths make loading reliable
# no matter which directory the app is started from.
load_dotenv(_PROJECT_ROOT / ".env")
load_dotenv(_CONFIG_DIR / ".env")


def _env_bool(name, default="false"):
    return os.getenv(name, default).strip().lower() == "true"


def _env_list(name, default=""):
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


class Config:
    """Application configuration."""

    SECRET_KEY = os.getenv("SECRET_KEY", "osint-footprint-secret-key-change-in-production")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "jwt-super-secret-key-change-in-production")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=24)
    JWT_TOKEN_LOCATION = ["headers", "cookies"]
    JWT_COOKIE_CSRF_PROTECT = True
    JWT_CSRF_CHECK_FORM = False
    JWT_ACCESS_CSRF_HEADER_NAME = "X-CSRF-TOKEN"
    JWT_COOKIE_SECURE = _env_bool("JWT_COOKIE_SECURE")
    JWT_COOKIE_SAMESITE = os.getenv("JWT_COOKIE_SAMESITE", "Strict")
    SESSION_COOKIE_SECURE = JWT_COOKIE_SECURE
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = JWT_COOKIE_SAMESITE

    # Database
    BASE_DIR = str(_CONFIG_DIR)
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(BASE_DIR, 'footprint.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Browser access control
    CORS_ORIGINS = _env_list(
        "CORS_ORIGINS",
        "http://localhost:5000,http://127.0.0.1:5000",
    )

    # SearxNG
    SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:8888/search")
    SEARXNG_ENABLED = os.getenv("SEARXNG_ENABLED", "false").lower() == "true"
    SEARXNG_TIME_RANGE = os.getenv("SEARXNG_TIME_RANGE", "month")

    # Task queue / workers
    TASK_QUEUE_ENABLED = os.getenv("TASK_QUEUE_ENABLED", "false").lower() == "true"
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/0")
    SCAN_QUEUE_NAME = os.getenv("SCAN_QUEUE_NAME", "scan-jobs")

    # DigiLocker OAuth2
    DIGILOCKER_CLIENT_ID = os.getenv("DIGILOCKER_CLIENT_ID", "")
    DIGILOCKER_CLIENT_SECRET = os.getenv("DIGILOCKER_CLIENT_SECRET", "")
    DIGILOCKER_REDIRECT_URI = os.getenv(
        "DIGILOCKER_REDIRECT_URI",
        "http://localhost:5000/api/auth/digilocker/callback",
    )
    DIGILOCKER_AUTH_URL = "https://digilocker.meripehchaan.gov.in/public/oauth2/1/authorize"
    DIGILOCKER_TOKEN_URL = "https://digilocker.meripehchaan.gov.in/public/oauth2/1/token"
    DIGILOCKER_USERINFO_URL = "https://digilocker.meripehchaan.gov.in/public/oauth2/1/user"

    # Google OAuth2 / OpenID Connect
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
    GOOGLE_REDIRECT_URI = os.getenv(
        "GOOGLE_REDIRECT_URI",
        "http://localhost:5000/api/auth/google/callback",
    )
    GOOGLE_DISCOVERY_URL = os.getenv(
        "GOOGLE_DISCOVERY_URL",
        "https://accounts.google.com/.well-known/openid-configuration",
    )

    # Authentication hardening
    AUTH_LOCKOUT_THRESHOLD = int(os.getenv("AUTH_LOCKOUT_THRESHOLD", "5"))
    AUTH_LOCKOUT_MINUTES = int(os.getenv("AUTH_LOCKOUT_MINUTES", "15"))
    PASSWORD_MIN_LENGTH = int(os.getenv("PASSWORD_MIN_LENGTH", "10"))
    SELF_SCAN_ONLY = _env_bool("SELF_SCAN_ONLY", "true")

    # Scan limits
    MAX_QUICK_SCAN_SITES = 100
    MAX_FULL_SCAN_URLS = 20
    REQUEST_TIMEOUT = 10
    REQUEST_JITTER_MIN = 0.1
    REQUEST_JITTER_MAX = 0.5

    # AI features
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # OSINT Plugin API Keys (all optional — plugins skip gracefully if empty)
    SHODAN_API_KEY = os.getenv("SHODAN_API_KEY", "")
    NUMVERIFY_API_KEY = os.getenv("NUMVERIFY_API_KEY", "")
    HUNTER_API_KEY = os.getenv("HUNTER_API_KEY", "")
    CLEARBIT_API_KEY = os.getenv("CLEARBIT_API_KEY", "")
    INTELX_API_KEY = os.getenv("INTELX_API_KEY", "")
    GOOGLE_VISION_KEY = os.getenv("GOOGLE_VISION_KEY", "")
    PIMEYES_API_KEY = os.getenv("PIMEYES_API_KEY", "")
    HIBP_API_KEY = os.getenv("HIBP_API_KEY", "")

    # Nitter instances for Twitter/X scraping
    NITTER_INSTANCES = _env_list("NITTER_INSTANCES", "nitter.net,nitter.poast.org")

    # Dataset upload
    MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "16"))
    MAX_DATASET_ROWS = int(os.getenv("MAX_DATASET_ROWS", "10000"))
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
