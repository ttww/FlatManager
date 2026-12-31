from datetime import UTC, datetime, timedelta

from sqlalchemy import JSON, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from .settings import settings


def default_command_expiration() -> datetime:
    return datetime.now(UTC) + timedelta(seconds=settings.command_expiration_seconds)


class Apartment(SQLModel, table=True):
    __tablename__ = "apartments"

    id: int | None = Field(default=None, primary_key=True)
    apartment_id: str = Field(unique=True, index=True, max_length=100)
    timezone: str = Field(default="UTC", max_length=100)
    address_line1: str | None = Field(default=None, max_length=160)
    address_line2: str | None = Field(default=None, max_length=160)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=120)
    country_code: str | None = Field(default=None, max_length=2)
    latitude: float | None = Field(default=None)
    longitude: float | None = Field(default=None)
    guest_background_filename: str | None = Field(default=None, max_length=255)
    guest_background_image_id: int | None = Field(default=None, foreign_key="apartment_images.id")
    guest_background_updated_at: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ApartmentImage(SQLModel, table=True):
    __tablename__ = "apartment_images"

    id: int | None = Field(default=None, primary_key=True)
    apartment_id: str = Field(foreign_key="apartments.apartment_id", index=True, max_length=100)
    storage_filename: str = Field(unique=True, index=True, max_length=255)
    original_filename: str = Field(max_length=255)
    content_type: str = Field(max_length=64)
    byte_size: int = Field(default=0)
    sha256: str = Field(max_length=64)
    sort_order: int = Field(default=0, index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AccessCode(SQLModel, table=True):
    __tablename__ = "access_codes"

    id: int | None = Field(default=None, primary_key=True)
    apartment_id: str = Field(index=True, max_length=100)
    code_hash: str = Field(max_length=255)
    valid_from: datetime = Field(index=True)
    valid_until: datetime = Field(index=True)
    max_uses: int = Field(default=20)
    used_count: int = Field(default=0)
    active: bool = Field(default=True, index=True)
    booking_reference: str | None = Field(default=None, max_length=120)
    guest_name: str | None = Field(default=None, max_length=120)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Manager(SQLModel, table=True):
    __tablename__ = "managers"

    id: int | None = Field(default=None, primary_key=True)
    apartment_id: str = Field(index=True, max_length=100)
    name: str = Field(max_length=100)
    key_hash: str = Field(unique=True, index=True, max_length=64)
    enabled: bool = Field(default=True)
    removed: bool = Field(default=False)
    expires_at: datetime = Field(index=True)
    last_login_at: datetime | None = None
    last_activity_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ManagerSession(SQLModel, table=True):
    __tablename__ = "manager_sessions"

    token_hash: str = Field(primary_key=True, max_length=64)
    manager_id: int = Field(foreign_key="managers.id", index=True)
    expires_at: datetime = Field(index=True)


class ManagerAudit(SQLModel, table=True):
    __tablename__ = "manager_audit"

    id: int | None = Field(default=None, primary_key=True)
    manager_id: int = Field(index=True)
    apartment_id: str = Field(index=True, max_length=100)
    action: str = Field(max_length=64)
    resource_id: int | None = None
    command_status: str | None = Field(default=None, max_length=32)
    command_removed: bool = Field(default=False)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)


class ManagerAuthFailure(SQLModel, table=True):
    __tablename__ = "manager_auth_failures"

    id: int | None = Field(default=None, primary_key=True)
    ip_address: str = Field(index=True, max_length=64)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)


class Device(SQLModel, table=True):
    __tablename__ = "devices"

    id: int | None = Field(default=None, primary_key=True)
    apartment_id: str = Field(index=True, max_length=100)
    device_name: str = Field(max_length=100)
    device_token_hash: str = Field(unique=True, index=True, max_length=255)
    last_seen: datetime | None = Field(default=None, index=True)
    firmware_version: str | None = None
    firmware_build: str | None = None
    firmware_target: str | None = None
    firmware_config_id: str | None = None
    firmware_seen_at: datetime | None = None
    application_type: str | None = Field(default=None, max_length=32)
    wifi_ip: str | None = Field(default=None, max_length=45)
    wifi_ssid: str | None = Field(default=None, max_length=32)
    monitoring_enabled: bool = Field(default=True, sa_column_kwargs={"server_default": "1"})
    diagnostics: dict | None = Field(default=None, sa_type=JSON)
    update_release_id: int | None = None
    update_status: str | None = None
    update_error: str | None = None
    update_updated_at: datetime | None = None
    last_ip: str | None = Field(default=None, max_length=64)
    online_status: str | None = Field(default=None, max_length=32)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DeviceRun(SQLModel, table=True):
    """Last reported uptime of an earlier boot. The latest one lives on Device."""

    __tablename__ = "device_runs"

    id: int | None = Field(default=None, primary_key=True)
    device_id: int = Field(foreign_key="devices.id", index=True)
    reported_at: datetime
    uptime_s: int
    reset_reason: str = Field(max_length=64)
    restart_count: int | None = None


class DeviceOutage(SQLModel, table=True):
    __tablename__ = "device_outages"

    id: int | None = Field(default=None, primary_key=True)
    device_id: int = Field(foreign_key="devices.id", index=True)
    offline_at: datetime
    recovered_at: datetime


class WifiScan(SQLModel, table=True):
    __tablename__ = "wifi_scans"
    __table_args__ = (
        UniqueConstraint("device_id", "boot_id", "scan_id", name="uq_wifi_scan_identity"),
    )

    id: int | None = Field(default=None, primary_key=True)
    device_id: int = Field(foreign_key="devices.id", index=True)
    boot_id: str = Field(max_length=32)
    scan_id: int
    received_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    report_json: str = Field(sa_type=Text)


class ChatGPTGuestGrant(SQLModel, table=True):
    __tablename__ = "chatgpt_guest_grants"

    authorization_code_hash: str = Field(primary_key=True, max_length=64)
    access_code_id: int = Field(index=True)
    access_code_fingerprint: str = Field(max_length=64)
    code_challenge: str = Field(max_length=43)
    client_id: str = Field(max_length=512)
    redirect_uri: str = Field(max_length=512)
    resource: str = Field(max_length=512)
    authorization_expires_at: datetime
    expires_at: datetime = Field(index=True)
    token_hash: str | None = Field(default=None, unique=True, max_length=64)
    open_ticket_hash: str | None = Field(default=None, max_length=64)
    open_ticket_expires_at: datetime | None = None


class DoorCommand(SQLModel, table=True):
    __tablename__ = "door_commands"

    id: int | None = Field(default=None, primary_key=True)
    device_id: int = Field(foreign_key="devices.id", index=True)
    apartment_id: str = Field(index=True, max_length=100)
    command: str = Field(default="open", max_length=32)
    duration_ms: int = Field(default=1500)
    status: str = Field(default="pending", index=True, max_length=32)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime = Field(default_factory=default_command_expiration, index=True)
    delivered_at: datetime | None = Field(default=None)
    # Only new deliveries have a separate deadline. Keep historical timeouts unchanged.
    ack_deadline: datetime | None = Field(default=None)
    acknowledged_at: datetime | None = Field(default=None)
    source: str = Field(default="guest", max_length=64)
    access_code_id: int | None = Field(default=None, foreign_key="access_codes.id")


class AccessLog(SQLModel, table=True):
    __tablename__ = "access_log"

    id: int | None = Field(default=None, primary_key=True)
    apartment_id: str = Field(index=True, max_length=100)
    access_code_id: int | None = Field(default=None, foreign_key="access_codes.id")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC), index=True)
    ip_address: str = Field(max_length=64)
    user_agent: str | None = Field(default=None, max_length=512)
    result: str = Field(index=True, max_length=32)
    reason: str | None = Field(default=None, max_length=255)
    command_id: int | None = Field(default=None, foreign_key="door_commands.id")


class FirmwareRelease(SQLModel, table=True):
    __tablename__ = "firmware_releases"

    id: int | None = Field(default=None, primary_key=True)
    version: str
    build_id: str = Field(unique=True, index=True)
    target: str
    config_id: str
    sha256: str = Field(unique=True)
    byte_size: int
    signature: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
