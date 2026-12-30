from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class GuestOpenRequest(BaseModel):
    apartment_id: str = Field(min_length=1, max_length=100)
    code: str = Field(min_length=4, max_length=12)


class GuestOpenResponse(BaseModel):
    status: str
    message: str
    command_id: int | None = None


class GuestCommandStatusResponse(BaseModel):
    status: str


class WaitCommandResponse(BaseModel):
    command: str
    command_id: int | None = None
    duration_ms: int | None = None
    expires_at: datetime | None = None


class CommandResultRequest(BaseModel):
    command_id: int
    status: str
    message: str | None = None


class CommandResultResponse(BaseModel):
    status: str
    message: str


class DeviceStatusResponse(BaseModel):
    id: int
    apartment_id: str
    apartment_timezone: str = "UTC"
    device_name: str
    status: str
    last_seen: datetime | None
    last_seen_seconds_ago: int | None
    last_ip: str | None


class AdminDeviceCreateRequest(BaseModel):
    apartment_id: str = Field(min_length=1, max_length=100)
    device_name: str = Field(min_length=1, max_length=100)


class AdminDeviceUpdateRequest(BaseModel):
    # PATCH uses exclude_unset so a name change preserves the current setting.
    monitoring_enabled: bool = Field(default=True, strict=True)
    apartment_id: str | None = Field(default=None, min_length=1, max_length=100)
    device_name: str | None = Field(default=None, min_length=1, max_length=100)


class AdminDeviceCreateResponse(BaseModel):
    id: int
    apartment_id: str
    device_name: str
    raw_token: str
    created_at: datetime


class ControllerDiagnostics(BaseModel):
    uptime_s: int = Field(ge=0, le=2**32 - 1)
    reset_reason: str = Field(min_length=1, max_length=64)
    restart_count: int | None = Field(default=None, ge=0, le=2**32 - 1)
    free_heap: int = Field(ge=0, le=2**32 - 1)
    min_free_heap: int = Field(ge=0, le=2**32 - 1)
    rssi_dbm: int = Field(ge=-128, le=127)
    watchdog_active: bool


class AdminDeviceSummaryResponse(BaseModel):
    monitoring_enabled: bool
    diagnostics: ControllerDiagnostics | None = None
    last_boot_at: datetime | None = None
    firmware_version: str | None = None
    firmware_build: str | None = None
    firmware_target: str | None = None
    firmware_config_id: str | None = None
    firmware_seen_at: datetime | None = None
    application_type: str | None = None
    wifi_ip: str | None = None
    wifi_ssid: str | None = None
    update_release_id: int | None = None
    update_status: str | None = None
    update_error: str | None = None
    update_updated_at: datetime | None = None
    id: int
    apartment_id: str
    apartment_timezone: str = "UTC"
    device_name: str
    status: str
    last_seen: datetime | None
    last_ip: str | None
    created_at: datetime
    updated_at: datetime


class AdminRotateTokenResponse(BaseModel):
    id: int
    raw_token: str
    updated_at: datetime


class CommandSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    apartment_id: str
    apartment_timezone: str = "UTC"
    device_id: int
    command: str
    status: str
    duration_ms: int
    created_at: datetime
    expires_at: datetime
    delivered_at: datetime | None
    acknowledged_at: datetime | None


class AccessLogSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    apartment_id: str
    apartment_timezone: str = "UTC"
    timestamp: datetime
    ip_address: str
    result: str
    reason: str | None
    command_id: int | None
    access_code_id: int | None


NumericAccessCode = Annotated[
    str,
    Field(min_length=4, max_length=12, pattern=r"^[0-9]+$", examples=["123456"]),
]


class AdminAccessCodeCreateRequest(BaseModel):
    apartment_id: str = Field(min_length=1, max_length=100)
    code: NumericAccessCode
    valid_from: datetime
    valid_until: datetime
    input_timezone: str | None = Field(default=None, max_length=100)
    max_uses: int = Field(default=20, ge=1, le=10000)
    booking_reference: str | None = Field(default=None, max_length=120)
    guest_name: str | None = Field(default=None, max_length=120)


class AdminAccessCodeUpdateRequest(BaseModel):
    code: NumericAccessCode | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    input_timezone: str | None = Field(default=None, max_length=100)
    max_uses: int | None = Field(default=None, ge=1, le=10000)
    booking_reference: str | None = None
    guest_name: str | None = None
    active: bool | None = None


class AdminAccessCodeSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    apartment_id: str
    apartment_timezone: str = "UTC"
    valid_from: datetime
    valid_until: datetime
    max_uses: int
    used_count: int
    active: bool
    booking_reference: str | None
    guest_name: str | None
    created_at: datetime
    updated_at: datetime


class AdminManualOpenRequest(BaseModel):
    apartment_id: str = Field(min_length=1, max_length=100)
    duration_ms: int | None = Field(default=None, ge=100, le=10000)


class AdminManualOpenResponse(BaseModel):
    status: str
    message: str
    command_id: int
    apartment_id: str
    device_id: int


class AdminApartmentTimezoneSummaryResponse(BaseModel):
    apartment_id: str
    timezone: str
    address_line1: str | None = None
    address_line2: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    has_guest_background: bool = False
    guest_background_image_id: int | None = None
    gallery_count: int = 0


class GuestBackgroundUrlResponse(BaseModel):
    image_url: str | None


class AdminApartmentCreateRequest(BaseModel):
    apartment_id: str = Field(min_length=1, max_length=100)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    address_line1: str | None = Field(default=None, max_length=160)
    address_line2: str | None = Field(default=None, max_length=160)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=120)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class AdminApartmentTimezoneUpdateRequest(BaseModel):
    timezone: str = Field(min_length=1, max_length=100)


class AdminApartmentUpdateRequest(BaseModel):
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    address_line1: str | None = Field(default=None, max_length=160)
    address_line2: str | None = Field(default=None, max_length=160)
    postal_code: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=120)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class ApartmentImageSummaryResponse(BaseModel):
    id: int
    apartment_id: str
    original_filename: str
    content_type: str
    byte_size: int
    sort_order: int
    image_url: str
    is_guest_background: bool
    created_at: datetime
    updated_at: datetime


class ApartmentImageBulkUploadResponse(BaseModel):
    uploaded: list[ApartmentImageSummaryResponse]
    skipped_existing: list[ApartmentImageSummaryResponse]


class ApartmentImageReorderEntry(BaseModel):
    image_id: int
    sort_order: int = Field(ge=0, le=100000)


class ApartmentImageReorderRequest(BaseModel):
    items: list[ApartmentImageReorderEntry] = Field(min_length=1, max_length=200)
