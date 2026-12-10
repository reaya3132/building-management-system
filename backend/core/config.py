import logging
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pydantic import BaseModel, Field, model_validator, ConfigDict
import os
from dotenv import load_dotenv

# Load environment variables from a .env file if present
# Try to load from backend directory first, then root directory
import pathlib
backend_dir = pathlib.Path(__file__).parent.parent
env_path = backend_dir / ".env"
if not env_path.exists():
    # Try root directory
    root_dir = backend_dir.parent
    env_path = root_dir / ".env"

if env_path.exists():
    load_dotenv(dotenv_path=env_path, encoding='utf-8')
else:
    load_dotenv()  # Try default location


def _normalize_database_uri(uri: str) -> str:
    """Ensure async driver is used. Render and others provide postgres://."""
    if "asyncpg" in uri:
        return uri
    if uri.startswith("postgres://"):
        return "postgresql+asyncpg://" + uri[len("postgres://") :]
    if uri.startswith("postgresql://"):
        return "postgresql+asyncpg://" + uri[len("postgresql://") :]
    return uri


def parse_vat_rate(raw: str | None) -> Decimal:
    """VAT_RATE: the current VAT rate as a fraction, e.g. ``0.18`` for 18%.

    Required, with no silent default: the server refuses to start when it is unset
    or invalid. Read as a Decimal (never a float), 0 <= rate < 1, at most four
    decimal places (it is stored with every collection amount as NUMERIC(5,4), so a
    later change never alters an amount already saved).
    """
    if raw is None or not raw.strip():
        raise ValueError("VAT_RATE is not set. Set it to the current VAT rate as a fraction, e.g. VAT_RATE=0.18")
    try:
        value = Decimal(raw.strip())
    except InvalidOperation:
        raise ValueError(f"VAT_RATE is not a number: {raw!r}") from None
    if not value.is_finite() or value < 0 or value >= 1:
        raise ValueError(f"VAT_RATE must be a fraction between 0 and 1 (e.g. 0.18): {raw!r}")
    if value != value.quantize(Decimal("0.0001")):
        raise ValueError(f"VAT_RATE may have at most four decimal places: {raw!r}")
    return value.quantize(Decimal("0.0001"))


def parse_email_list(raw: str | None) -> list[str]:
    """A comma-separated list of e-mail addresses (e.g. COLLECTION_DEFAULT_ASSIGNEE_EMAILS).

    Optional: unset or empty is an empty list. Addresses are trimmed and lower-cased,
    duplicates dropped (first occurrence wins, so the configured order is kept) and
    anything that is not an address is ignored with a warning — a typo here must not
    stop the server from starting.
    """
    emails: list[str] = []
    for part in (raw or "").split(","):
        email = part.strip().lower()
        if not email:
            continue
        if "@" not in email:
            logging.getLogger(__name__).warning("Ignoring %r: not an e-mail address", part.strip())
            continue
        if email not in emails:
            emails.append(email)
    return emails


def parse_notification_center_start(raw: str | None) -> datetime | None:
    """NOTIFICATION_CENTER_START: the fixed, global moment the notification center
    starts from (notifications created before it are not shown there; they stay in
    the database). An ISO-8601 time WITH a zone, e.g. ``2026-11-20T06:00:00Z``;
    returned as naive UTC, the way created_at is stored. Unset / empty: None.

    It is a configured value, never derived from the clock or the process start, so
    restarts, redeploys and more instances all use the same moment.
    """
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    try:
        value = datetime.fromisoformat(text[:-1] + "+00:00" if text[-1] in "zZ" else text)
    except ValueError:
        raise ValueError(f"NOTIFICATION_CENTER_START is not an ISO-8601 time: {raw!r}") from None
    if value.tzinfo is None:
        raise ValueError(
            f"NOTIFICATION_CENTER_START must include a time zone (e.g. 2026-11-20T06:00:00Z): {raw!r}")
    return value.astimezone(timezone.utc).replace(tzinfo=None)


class Settings(BaseModel):
    API_V1_STR: str = "/api/v1"
    SQLALCHEMY_DATABASE_URI: str = Field(
        default=_normalize_database_uri(
            os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/bms")
        )
    )
    JWT_SECRET_KEY: str = Field(default=os.getenv("JWT_SECRET_KEY", "change_me"))
    
    @property
    def is_production(self) -> bool:
        return os.getenv("ENVIRONMENT", "development").lower() == "production"

    # The notification center's start (see parse_notification_center_start).
    # An invalid value fails here, at startup.
    NOTIFICATION_CENTER_START: datetime | None = Field(
        default_factory=lambda: parse_notification_center_start(os.getenv("NOTIFICATION_CENTER_START")))

    # The current VAT rate (see parse_vat_rate). Unset or invalid fails here, at startup.
    VAT_RATE: Decimal = Field(default_factory=lambda: parse_vat_rate(os.getenv("VAT_RATE")))

    # Users pre-selected as assignees in the new-collection-task form (see parse_email_list).
    # Optional; they are a suggestion only — the form lets the user remove them.
    COLLECTION_DEFAULT_ASSIGNEE_EMAILS: list[str] = Field(
        default_factory=lambda: parse_email_list(os.getenv("COLLECTION_DEFAULT_ASSIGNEE_EMAILS")))
    @property
    def requires_notification_center_start(self) -> bool:
        """Production (ENVIRONMENT=production) or any Render service (Render sets
        RENDER=true): there the start must be configured — the server refuses to
        start without it rather than show every old notification."""
        return self.is_production or os.getenv("RENDER", "").lower() == "true"

    def validate_notification_center(self) -> None:
        if self.NOTIFICATION_CENTER_START is None and self.requires_notification_center_start:
            raise ValueError(
                "NOTIFICATION_CENTER_START is not set. Set it (UTC, e.g. 2026-11-20T06:00:00Z) "
                "to the moment the notification center starts; older notifications are not shown.")

    @property
    def external_alerts_enabled(self) -> bool:
        """External error alerts: as configured, but never under ENVIRONMENT=test."""
        return self.ERROR_ALERTS_ENABLED and os.getenv("ENVIRONMENT", "development").lower() != "test"

    def validate_security(self):
        """Validate that security-critical settings are properly configured."""
        import logging
        logger = logging.getLogger(__name__)

        if self.is_production:
            if self.JWT_SECRET_KEY == "change_me":
                raise ValueError("CRITICAL: JWT_SECRET_KEY must be changed in production!")
            if self.SUPER_ADMIN_PASSWORD == "c98C98@98":
                raise ValueError("CRITICAL: Default SUPER_ADMIN_PASSWORD must be changed in production!")
            if len(self.JWT_SECRET_KEY) < 32:
                logger.warning("JWT_SECRET_KEY is shorter than 32 characters. Consider using a longer key.")
        else:
            if self.JWT_SECRET_KEY == "change_me":
                logger.warning("Using default JWT_SECRET_KEY. Change this before deploying to production.")

    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24

    CORS_ORIGINS: list[str] = [
        origin.strip().rstrip("/") for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,https://www.ziposystem.co.il,https://ziposystem.co.il,https://bms-project-frontend.onrender.com"
        ).split(",") if origin.strip()
    ]

    @model_validator(mode='after')
    def ensure_dev_origins(self):
        """Ensure localhost dev origins are allowed when using default CORS (e.g. local dev against Render)."""
        dev_origins = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"]
        for origin in dev_origins:
            if origin not in self.CORS_ORIGINS:
                self.CORS_ORIGINS.append(origin)
        return self

    @model_validator(mode='after')
    def ensure_ziposystem_domains(self):
        """Ensure both www and non-www versions of ziposystem.co.il are included"""
        ziposystem_domains = ["https://www.ziposystem.co.il", "https://ziposystem.co.il"]
        # Use simple string checks to avoid codec issues during list comprehension/append
        for domain in ziposystem_domains:
             if domain not in self.CORS_ORIGINS:
                 self.CORS_ORIGINS.append(domain)
        return self

    @model_validator(mode='after')
    def check_security_settings(self):
        """Warn if using default insecure settings"""
        import logging
        logger = logging.getLogger(__name__)

        if self.JWT_SECRET_KEY == "change_me":
            logger.warning("Using default JWT_SECRET_KEY. This is insecure for production!")
        
        if self.SUPER_ADMIN_PASSWORD == "c98C98@98":
            logger.warning("Using default SUPER_ADMIN_PASSWORD. Change this for production!")
            
        return self

    FILE_UPLOAD_DIR: str = os.getenv("FILE_UPLOAD_DIR", "./uploads")

    # Contact phone printed at the bottom of the collection statement PDF
    COMPANY_PHONE: str = os.getenv("COMPANY_PHONE", "")
    # S3 key of the company stamp (private object); empty: the local assets file
    COMPANY_STAMP_S3_KEY: str = os.getenv("COMPANY_STAMP_S3_KEY", "")
    # S3 key of the company logo; empty: the local assets file
    COMPANY_LOGO_S3_KEY: str = os.getenv("COMPANY_LOGO_S3_KEY", "")

    # AWS S3 configuration (for documents and project images)
    AWS_ACCESS_KEY_ID: str | None = os.getenv("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY: str | None = os.getenv("AWS_SECRET_ACCESS_KEY")
    AWS_REGION: str = os.getenv("AWS_REGION", "eu-central-1")
    AWS_S3_BUCKET: str | None = os.getenv("AWS_S3_BUCKET")
    # Optional custom base URL (e.g. CloudFront). If not set, default S3 URL will be used.
    AWS_S3_BASE_URL: str | None = os.getenv("AWS_S3_BASE_URL")
    # Lifetime of the signed attachment links handed to the browser. Objects are
    # private, so links are signed at read time rather than stored public. Long
    # enough to open/download a file, short enough that a leaked link goes stale.
    AWS_S3_PRESIGNED_URL_TTL_SECONDS: int = int(
        os.getenv("AWS_S3_PRESIGNED_URL_TTL_SECONDS", "3600")
    )
    
    # Super Admin Configuration
    SUPER_ADMIN_EMAIL: str = Field(default=os.getenv("SUPER_ADMIN_EMAIL", "c0548508540@gmail.com"))
    SUPER_ADMIN_PASSWORD: str = Field(default=os.getenv("SUPER_ADMIN_PASSWORD", "c98C98@98"))
    SUPER_ADMIN_NAME: str = Field(default=os.getenv("SUPER_ADMIN_NAME", "Super Administrator"))
    
    # Email Configuration
    SMTP_SERVER: str = Field(default=os.getenv("SMTP_SERVER", "smtp.gmail.com"))
    SMTP_PORT: int = Field(default=int(os.getenv("SMTP_PORT", "") or "587"))
    SMTP_USERNAME: str = Field(default=os.getenv("SMTP_USERNAME", ""))
    SMTP_PASSWORD: str = Field(default=os.getenv("SMTP_PASSWORD", ""))
    # FROM_EMAIL defaults to SMTP_USERNAME if not set (handled in EmailService)
    FROM_EMAIL: str = Field(default=os.getenv("FROM_EMAIL", ""))
    FRONTEND_URL: str = Field(default=os.getenv("FRONTEND_URL", "https://ziposystem.co.il"))
    
    # Google OAuth Configuration
    GOOGLE_CLIENT_ID: str = Field(default=os.getenv("GOOGLE_CLIENT_ID", ""))
    GOOGLE_CLIENT_SECRET: str = Field(default=os.getenv("GOOGLE_CLIENT_SECRET", ""))
    GOOGLE_REDIRECT_URI: str = Field(default=os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/google/callback"))

    # Microsoft / Outlook Calendar Sync (Azure AD app)
    MICROSOFT_CLIENT_ID: str = Field(default=os.getenv("MICROSOFT_CLIENT_ID", ""))
    MICROSOFT_CLIENT_SECRET: str = Field(default=os.getenv("MICROSOFT_CLIENT_SECRET", ""))
    MICROSOFT_REDIRECT_URI: str = Field(default=os.getenv("MICROSOFT_REDIRECT_URI", "http://localhost:8000/api/v1/outlook/callback"))

    # ── Error alerting via WhatsApp (Green API) + Claude AI ─────────────────
    ERROR_ALERTS_ENABLED: bool = Field(
        default=os.getenv("ERROR_ALERTS_ENABLED", "false").lower() == "true"
    )
    # Green API instance ID (from green-api.com dashboard)
    GREEN_API_INSTANCE_ID: str = Field(default=os.getenv("GREEN_API_INSTANCE_ID", ""))
    # Green API token (from green-api.com dashboard)
    GREEN_API_TOKEN: str = Field(default=os.getenv("GREEN_API_TOKEN", ""))
    # Your WhatsApp number to receive alerts (international format, no +)
    ALERT_PHONE: str = Field(default=os.getenv("ALERT_PHONE", ""))
    # Anthropic API key for Claude-based error analysis
    ANTHROPIC_API_KEY: str = Field(default=os.getenv("ANTHROPIC_API_KEY", ""))

    model_config = ConfigDict(arbitrary_types_allowed=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
