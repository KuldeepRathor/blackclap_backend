import os
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

# Determine target environment from 'ENV' environment variable
env_name = os.getenv("ENV", "development")

# Default env file path is local '.env'
env_file_path = ".env"

# Compute absolute path to parent directory of the project
# File location: app/core/config/settings.py
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.abspath(os.path.join(current_dir, "..", "..", ".."))
parent_dir = os.path.dirname(project_root)

# Target SSOT file path in parent directory:
# /Users/kuldeeprathor/codes/backend/blackclap/ssot.{ENV}.env
ssot_env_file = os.path.join(parent_dir, f"ssot.{env_name}.env")

if os.path.exists(ssot_env_file):
    env_file_path = ssot_env_file
else:
    # Check if the SSOT env file exists in project root as a secondary fallback
    project_ssot_env = os.path.join(project_root, f"ssot.{env_name}.env")
    if os.path.exists(project_ssot_env):
        env_file_path = project_ssot_env

print(f"[*] Config: Loading env file from {env_file_path}")


class Settings(BaseSettings):
    # App Config
    APP_NAME: str = "BlackClap"
    DEBUG: bool = False  # set DEBUG=True explicitly in development env files
    DATABASE_URL: str = "postgresql+asyncpg://user:password@localhost:5432/blackclap"

    # CORS — comma-separated list of allowed browser origins. The mobile app is
    # unaffected (CORS is a browser-only mechanism); this only matters for a
    # future web client. Extra localhost origins are added automatically when
    # DEBUG is True.
    CORS_ALLOWED_ORIGINS: str = "https://blackclap.com,https://www.blackclap.com"

    # Firebase
    FIREBASE_PROJECT_ID: Optional[str] = None
    FIREBASE_SERVICE_ACCOUNT_PATH: Optional[str] = None

    # JWT Security Config — required, no default. Generate with:
    # python3 -c "import secrets; print(secrets.token_urlsafe(64))"
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    # Short-lived — this is the one token type that can't be revoked, so it
    # must expire fast. Session longevity comes from the refresh token instead.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    # Long-lived but rotating + revocable (see app/modules/auth/service.py),
    # so a longer window here doesn't carry the same risk as on the access token.
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # Admin panel — a SEPARATE signing key so an app-user token can never be
    # accepted as an admin token (and vice versa). Required for admin routes;
    # when unset, admin login is disabled. Generate the same way as above.
    ADMIN_JWT_SECRET_KEY: Optional[str] = None
    ADMIN_TOKEN_EXPIRE_MINUTES: int = 480  # no refresh token; admins re-login

    # Azure Blob Storage
    AZURE_STORAGE_CONNECTION_STRING: Optional[str] = None
    AZURE_STORAGE_ACCOUNT_NAME: Optional[str] = None
    AZURE_POST_MEDIA_CONTAINER: str = "post-media"
    AZURE_PROFILE_CONTAINER: str = "profile-images"
    AZURE_THUMBNAIL_CONTAINER: str = "thumbnails"
    AZURE_TEMP_CONTAINER: str = "temp"
    AZURE_SAS_EXPIRY_MINUTES: int = 15

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"

    # Email (SMTP) — used for password-reset OTP codes
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_USE_TLS: bool = True  # STARTTLS on port 587; set False for plain/local dev
    EMAIL_FROM: str = "BlackClap <no-reply@blackclap.com>"

    # Password reset (OTP) config
    PASSWORD_RESET_CODE_TTL_SECONDS: int = 600  # 10 minutes
    PASSWORD_RESET_MAX_ATTEMPTS: int = 5
    PASSWORD_RESET_MAX_SENDS: int = 3  # per email within the send window
    PASSWORD_RESET_SEND_WINDOW_SECONDS: int = 900  # 15 minutes

    model_config = SettingsConfigDict(env_file=env_file_path, extra="ignore")


settings = Settings()
