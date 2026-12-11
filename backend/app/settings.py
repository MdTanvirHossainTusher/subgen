"""All runtime configuration, read once from the environment (and an optional .env file).

Every value has a development default so `uvicorn app.main:app` runs out of the box; production
sets the secrets through deploy/.env (see deploy/scripts/init-env.sh). `validate_for_production`
refuses to start with the development secret when APP_ENV=production.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-insecure-secret-change-me-0123456789abcdef"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"  # development | production | test
    app_version: str = "dev"
    # Public base URL of the site (scheme + host), used in emails, OAuth and Stripe redirects.
    public_url: str = "http://localhost:3000"
    secret_key: str = DEV_SECRET

    database_url: str = "sqlite+aiosqlite:///./subgen-dev.db"
    # Alternative to DATABASE_URL: with POSTGRES_HOST set, the URL is built from these parts (the
    # password is escaped), so compose files and .env never hold a URL with a password in it.
    postgres_host: str = ""
    postgres_port: int = 5432
    postgres_user: str = "subgen"
    postgres_password: str = ""
    postgres_db: str = "subgen"
    data_dir: Path = Path("/tmp/subgen-data")

    # Optional S3-compatible object storage (e.g. OCI Object Storage's S3 API). Empty = local disk.
    s3_bucket: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""

    # Uploads and processing
    max_upload_mb: int = 4096
    max_files_per_request: int = 20
    worker_concurrency: int = 4          # jobs one worker process runs at the same time
    chunk_concurrency: int = 3           # chunks of one job transcribed in parallel
    job_lease_seconds: int = 120         # a job whose worker stops heart-beating is picked up again
    max_job_attempts: int = 3
    # A video is deleted as soon as its .srt is written; failed/canceled jobs keep theirs this long
    # so the user can retry. Subtitles are kept until the user deletes them.
    video_retention_hours: int = 24

    # Plans
    free_max_active_jobs: int = 3        # bring-your-own-key users
    pro_max_active_jobs: int = 10
    pro_monthly_minutes: int = 1200      # minutes of audio a Pro user can transcribe on our keys

    # Hosted-model keys (used only for Pro users).
    gemini_api_key: str = ""
    openai_api_key: str = ""
    default_hosted_model: str = "gemini-4-hydrogen"

    # Auth
    # The admin account (Admin page: plan prices and limits). Created or updated by `python -m
    # app.bootstrap` after each migration; keep the password only in .env / deploy/.env.
    admin_email: str = ""
    admin_password: str = ""

    session_days: int = 30
    require_email_verification: bool = True
    cookie_secure: bool = False
    login_max_failures: int = 5
    login_lock_minutes: int = 15

    google_client_id: str = ""
    google_client_secret: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""

    # Email (SMTP). Empty host = emails are written to the log (development).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    mail_from: str = "SubGen <noreply@getsubgen.com>"

    # Stripe: a Payment Link for the Pro subscription + webhook; the secret key opens the portal.
    stripe_payment_link: str = ""
    stripe_webhook_secret: str = ""
    stripe_secret_key: str = ""
    pro_price_label: str = "9 USD / month"

    # Public links shown in the UI.
    donate_url: str = ""
    author_name: str = "Snow"
    author_linkedin_url: str = ""
    author_github_url: str = "https://github.com/MdTanvirHossainTusher"
    author_website_url: str = "https://designfly24.com"
    company_name: str = "designfly24.com"
    company_url: str = "https://designfly24.com"

    cors_origins: list[str] = Field(default_factory=list)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @model_validator(mode="after")
    def _postgres_parts(self) -> Settings:
        if self.postgres_host:
            from sqlalchemy.engine import URL

            self.database_url = URL.create(
                "postgresql+asyncpg", username=self.postgres_user, password=self.postgres_password or None,
                host=self.postgres_host, port=self.postgres_port, database=self.postgres_db,
            ).render_as_string(hide_password=False)
        return self

    def validate_for_production(self) -> None:
        if not self.is_production:
            return
        problems = []
        if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be a random value of at least 32 characters")
        if self.database_url.startswith("sqlite"):
            problems.append("DATABASE_URL must point to PostgreSQL")
        if not self.public_url.startswith("https://"):
            problems.append("PUBLIC_URL must be https:// in production")
        if problems:
            raise RuntimeError("Refusing to start: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
