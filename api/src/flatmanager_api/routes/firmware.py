"""Authenticated, signed application firmware distribution and device reporting."""

import base64
import hashlib
import hmac
import json
import re
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..db import get_session
from ..models import Device, DoorCommand, FirmwareRelease
from ..schemas import ControllerDiagnostics
from ..settings import settings
from .deps import command_deadline_sql, get_current_device, require_admin_token, utc_now
from .uptime import archive_previous_run

router = APIRouter(prefix="/api", tags=["firmware"])
PUBLIC_KEY = Path(__file__).parents[1].joinpath("ota-public.pem").read_bytes()
MAX_IMAGE_BYTES = 4 * 1024 * 1024


class ReleaseSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    version: str
    build_id: str
    target: str
    config_id: str
    sha256: str
    byte_size: int
    created_at: datetime


class FirmwareReport(BaseModel):
    diagnostics: ControllerDiagnostics | None = None
    version: str = Field(min_length=1, max_length=64)
    build_id: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=64)
    config_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    application_type: Literal["door-opener", "controller", "wifi-watcher"] | None = None
    wifi_ip: IPvAnyAddress | None = None
    wifi_ssid: str | None = Field(default=None, min_length=1, max_length=32)
    release_id: int | None = None
    status: Literal["idle", "downloading", "rebooting", "failed"] = "idle"
    error: str | None = Field(default=None, max_length=255)


def storage_path(digest: str) -> Path:
    return Path(settings.firmware_dir) / f"{digest}.bin"


def compatible(device: Device, release: FirmwareRelease) -> bool:
    return (
        device.firmware_target == release.target and device.firmware_config_id == release.config_id
    )


@router.get(
    "/admin/firmware",
    response_model=list[ReleaseSummary],
    dependencies=[Depends(require_admin_token)],
)
def list_releases(session: Annotated[Session, Depends(get_session)]):
    return session.exec(select(FirmwareRelease).order_by(FirmwareRelease.id.desc())).all()


@router.post(
    "/admin/firmware", response_model=ReleaseSummary, dependencies=[Depends(require_admin_token)]
)
async def upload_release(
    session: Annotated[Session, Depends(get_session)],
    file: Annotated[UploadFile, File()],
    signature: Annotated[UploadFile, File()],
):
    try:
        data = await file.read(MAX_IMAGE_BYTES + 1)
        sig = await signature.read(385)
    finally:
        await file.close()
        await signature.close()
    if not data or len(data) > MAX_IMAGE_BYTES or len(sig) != 384:
        raise HTTPException(400, "Invalid image or RSA-3072 signature size")
    public = serialization.load_pem_public_key(PUBLIC_KEY)
    try:
        public.verify(sig, data, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise HTTPException(400, "Invalid firmware signature") from exc
    try:
        if data[0] != 0xE9:
            raise ValueError("Not an ESP application image")
        markers = re.findall(rb"FMOTA_META_BEGIN(\{[^\x00]{1,2048}?\})FMOTA_META_END", data)
        if len(markers) != 1:
            raise ValueError("Expected one metadata record")
        meta = FirmwareReport.model_validate(json.loads(markers[0]))
    except (ValueError, IndexError) as exc:
        raise HTTPException(400, "Missing or invalid embedded firmware metadata") from exc
    digest = hashlib.sha256(data).hexdigest()
    directory = Path(settings.firmware_dir)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = storage_path(digest)
    # Publish atomically so an interrupted upload cannot leave a partial image.
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.flush()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)
    existing = session.exec(select(FirmwareRelease).where(FirmwareRelease.sha256 == digest)).first()
    if existing:
        return existing
    release = FirmwareRelease(
        version=meta.version,
        build_id=meta.build_id,
        target=meta.target,
        config_id=meta.config_id,
        sha256=digest,
        byte_size=len(data),
        signature=base64.b64encode(sig).decode(),
    )
    session.add(release)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Build ID already exists; create a new build") from exc
    session.refresh(release)
    return release


@router.post(
    "/admin/devices/{device_id}/firmware/{release_id}", dependencies=[Depends(require_admin_token)]
)
def install_release(
    device_id: int, release_id: int, session: Annotated[Session, Depends(get_session)]
):
    device = session.get(Device, device_id)
    release = session.get(FirmwareRelease, release_id)
    if device is None or release is None:
        raise HTTPException(404, "Device or release not found")
    if not compatible(device, release):
        raise HTTPException(409, "Hardware or device configuration does not match")
    if device.firmware_build == release.build_id:
        raise HTTPException(409, "This build is already installed")
    if device.update_status in {"queued", "downloading", "rebooting"}:
        raise HTTPException(409, "An update is already active")
    command = session.exec(
        select(DoorCommand).where(
            DoorCommand.device_id == device_id,
            DoorCommand.status.in_(["pending", "delivered"]),
            command_deadline_sql() > utc_now(),
        )
    ).first()
    if command:
        raise HTTPException(409, "Wait until the door command has completed")
    device.update_release_id = release.id
    device.update_status = "queued"
    device.update_error = None
    device.update_updated_at = utc_now()
    session.add(device)
    session.commit()
    return {"status": "queued"}


@router.post("/device/firmware")
def report_firmware(
    payload: FirmwareReport,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    device: Annotated[Device, Depends(get_current_device)],
):
    raw_token = request.headers["authorization"].partition(" ")[2]
    expected_binding = hashlib.sha256(raw_token.encode()).hexdigest()
    if not hmac.compare_digest(payload.config_id, expected_binding):
        raise HTTPException(409, "Firmware configuration does not match the authenticated device")
    now = utc_now()
    archive_previous_run(session, device, payload.diagnostics, now)
    device.firmware_version = payload.version
    device.firmware_build = payload.build_id
    device.firmware_target = payload.target
    device.firmware_config_id = payload.config_id
    device.firmware_seen_at = now
    device.application_type = payload.application_type
    device.wifi_ip = str(payload.wifi_ip) if payload.wifi_ip is not None else None
    device.wifi_ssid = payload.wifi_ssid
    device.diagnostics = payload.diagnostics.model_dump() if payload.diagnostics else None
    release = (
        session.get(FirmwareRelease, device.update_release_id) if device.update_release_id else None
    )
    if release and device.update_status in {"queued", "downloading", "rebooting"}:
        if payload.build_id == release.build_id and compatible(device, release):
            device.update_status = "succeeded"
            device.update_error = None
        elif payload.release_id == release.id and payload.status != "idle":
            device.update_status = payload.status
            device.update_error = payload.error
        elif device.update_status in {"downloading", "rebooting"} and payload.status == "idle":
            device.update_status = "failed"
            device.update_error = "Device restarted without activating the requested build"
        device.update_updated_at = utc_now()
    session.add(device)
    session.commit()
    if release and compatible(device, release) and device.update_status == "queued":
        return {
            "update": {
                "release_id": release.id,
                "version": release.version,
                "build_id": release.build_id,
                "sha256": release.sha256,
                "byte_size": release.byte_size,
                "signature": release.signature,
                "path": f"/api/device/firmware/{release.id}/binary",
            }
        }
    return {"update": None}


@router.get("/device/firmware/{release_id}/binary")
def download_firmware(
    release_id: int,
    session: Annotated[Session, Depends(get_session)],
    device: Annotated[Device, Depends(get_current_device)],
):
    release = session.get(FirmwareRelease, release_id)
    if (
        release is None
        or device.update_release_id != release_id
        or device.update_status not in {"queued", "downloading", "rebooting"}
        or not compatible(device, release)
    ):
        raise HTTPException(404, "Firmware not available for this device")
    path = storage_path(release.sha256)
    if not path.is_file():
        raise HTTPException(404, "Firmware binary missing")
    return FileResponse(
        path, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
    )


@router.delete("/admin/devices/{device_id}/firmware", dependencies=[Depends(require_admin_token)])
def cancel_update(device_id: int, session: Annotated[Session, Depends(get_session)]):
    device = session.get(Device, device_id)
    if device is None:
        raise HTTPException(404, "Device not found")
    if device.update_status != "queued":
        raise HTTPException(409, "Only a queued update can be cancelled")
    device.update_status = "cancelled"
    device.update_updated_at = utc_now()
    session.add(device)
    session.commit()
    return {"status": "cancelled"}
