from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DB_PATH = "./data/flatmanager.db"
DEFAULT_SECURITY_PEPPER = "flatmanager-dev-change-me"
DEFAULT_ADMIN_TOKEN = "flatmanager-admin-dev-token"


class Settings(BaseSettings):
    app_name: str = Field(default="FlatManager API")
    app_env: str = Field(default="development")
    app_debug: bool = Field(default=True)
    logging_timezone: str = Field(default="UTC")

    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8000)
    docs_url: str = Field(default="/api/docs")
    redoc_url: str = Field(default="/api/redoc")
    openapi_url: str = Field(default="/api/openapi.json")

    database_url: str = Field(default=f"sqlite:///{DEFAULT_DB_PATH}")

    security_pepper: str = Field(default=DEFAULT_SECURITY_PEPPER)
    code_hash_algorithm: str = Field(default="sha256")
    token_hash_algorithm: str = Field(default="sha256")

    admin_token: str = Field(default=DEFAULT_ADMIN_TOKEN)
    monitor_token: SecretStr = SecretStr("")
    manager_ui_origin: str = Field(default="")

    command_expiration_seconds: int = Field(default=10)
    command_ack_timeout_seconds: int = Field(default=15, gt=0)
    default_open_duration_ms: int = Field(default=1500)

    long_poll_timeout_seconds: int = Field(default=60)
    long_poll_poll_interval_ms: int = Field(default=250)

    device_online_threshold_seconds: int = Field(default=90)

    cors_allowed_origins: list[str] = Field(
        default=[
            "http://localhost:7979",
            "http://localhost:8081",
            "http://localhost:5173",
            "http://localhost:5174",
        ]
    )

    rate_limit_window_seconds: int = Field(default=300)
    rate_limit_ip_max_attempts: int = Field(default=20)
    rate_limit_apartment_max_attempts: int = Field(default=50)

    lockout_window_seconds: int = Field(default=600)
    lockout_failed_attempts_threshold: int = Field(default=5)
    lockout_ip_failed_attempts_threshold: int = Field(default=12)
    lockout_apartment_failed_attempts_threshold: int = Field(default=24)
    guest_min_retry_interval_seconds: float = Field(default=1.5)
    guest_min_retry_failures_threshold: int = Field(default=3)

    firmware_dir: str = "./data/firmware"

    guest_backgrounds_dir: str = Field(default="./data/guest-backgrounds")
    guest_background_max_bytes: int = Field(default=5 * 1024 * 1024)
    guest_background_url_ttl_seconds: int = Field(default=120)
    apartment_gallery_dir: str = Field(default="./data/apartment-gallery")
    apartment_gallery_max_images: int = Field(default=20)

    trusted_ip_allowlist: str = Field(default="")

    chatgpt_guest_public_url: str = ""
    chatgpt_guest_mcp_url: str = ""
    chatgpt_guest_mtls_intermediate: str = ""
    chatgpt_guest_mtls_proxy_token: SecretStr = SecretStr("")
    chatgpt_guest_apartment_id: str = "Luna"
    chatgpt_guest_client_id: str = "https://chatgpt.com/oauth/client.json"
    chatgpt_guest_redirect_uri: str = "https://chatgpt.com/connector_platform_oauth_redirect"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    @field_validator("logging_timezone")
    @classmethod
    def validate_logging_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as error:
            raise ValueError(
                f"Invalid logging timezone '{value}'. Use IANA names like Europe/Berlin."
            ) from error
        return value

    def trusted_ip_set(self) -> set[str]:
        return {
            candidate.strip()
            for candidate in self.trusted_ip_allowlist.split(",")
            if candidate.strip()
        }

    @field_validator("chatgpt_guest_public_url", "chatgpt_guest_mcp_url")
    @classmethod
    def validate_chatgpt_guest_origin(cls, value: str) -> str:
        if not value:
            return value
        origin = urlsplit(value)
        if (
            origin.scheme != "https"
            or not origin.hostname
            or origin.username is not None
            or origin.path
            or origin.query
            or origin.fragment
        ):
            raise ValueError("The URL must be an HTTPS origin without a trailing slash.")
        return value

    @model_validator(mode="after")
    def validate_non_dev_secrets(self) -> "Settings":
        monitor_token = self.monitor_token.get_secret_value()
        if monitor_token and (len(monitor_token) < 32 or monitor_token == self.admin_token):
            raise ValueError(
                "MONITOR_TOKEN must be separate from ADMIN_TOKEN and at least 32 characters."
            )
        if self.manager_ui_origin:
            origin = urlsplit(self.manager_ui_origin)
            if (
                not origin.hostname
                or origin.username is not None
                or origin.path
                or origin.query
                or origin.fragment
                or origin.scheme not in {"https", "http"}
                or (
                    origin.scheme == "http"
                    and (
                        self.app_env != "development"
                        or origin.hostname not in {"localhost", "127.0.0.1"}
                    )
                )
            ):
                raise ValueError(
                    "MANAGER_UI_ORIGIN must be an HTTPS origin without a trailing slash "
                    "(HTTP localhost is allowed in development)."
                )
        if self.chatgpt_guest_mcp_url and not self.chatgpt_guest_public_url:
            raise ValueError("CHATGPT_GUEST_MCP_URL requires CHATGPT_GUEST_PUBLIC_URL.")
        proxy_token = self.chatgpt_guest_mtls_proxy_token.get_secret_value()
        if self.chatgpt_guest_mtls_intermediate or proxy_token:
            if not self.chatgpt_guest_mtls_intermediate or len(proxy_token) < 32:
                raise ValueError(
                    "MCP mTLS requires an intermediate certificate and a proxy token "
                    "of at least 32 characters."
                )
        if self.chatgpt_guest_public_url and self.security_pepper == DEFAULT_SECURITY_PEPPER:
            raise ValueError("CHATGPT_GUEST_PUBLIC_URL requires a non-default SECURITY_PEPPER.")

        if self.app_env == "development":
            return self

        if self.admin_token == DEFAULT_ADMIN_TOKEN:
            raise ValueError(
                "Invalid configuration for APP_ENV != development: "
                "ADMIN_TOKEN must not use the default value."
            )
        if self.security_pepper == DEFAULT_SECURITY_PEPPER:
            raise ValueError(
                "Invalid configuration for APP_ENV != development: "
                "SECURITY_PEPPER must not use the default value."
            )
        return self


settings = Settings()
