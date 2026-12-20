"""Bounded, device-authenticated network snapshots and admin-only scan history."""

import json
from datetime import datetime
from ipaddress import IPv4Address, IPv4Network
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..db import get_session
from ..models import Device, WifiScan
from .deps import get_current_device, require_admin_token

router = APIRouter(prefix="/api", tags=["wifi_scans"])
MAX_REPORT_BYTES = 64 * 1024
RETAIN_SCANS = 100


class HostObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ip: IPv4Address
    mac: str | None = Field(default=None, pattern=r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
    dns_name: str | None = Field(
        default=None, min_length=1, max_length=253, pattern=r"^[A-Za-z0-9_.-]+$"
    )
    evidence: Literal["icmp", "new_arp_entry", "arp_cache_only"]


class WifiScanReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    boot_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    scan_id: int = Field(ge=1, le=4294967295)
    local_ip: IPv4Address
    subnet_mask: IPv4Address
    gateway: IPv4Address
    wifi_ssid: str = Field(min_length=1, max_length=32)
    complete: bool
    truncated: bool = False
    probed: int = Field(ge=0, le=1021)
    probe_errors: int = Field(ge=0, le=4096)
    duration_ms: int = Field(ge=0, le=3600000)
    hosts: list[HostObservation] = Field(max_length=256)

    @model_validator(mode="after")
    def validate_network(self):
        inverse = 0xFFFFFFFF ^ int(self.subnet_mask)
        if not int(self.subnet_mask) or inverse & (inverse + 1) or not 3 <= inverse <= 1023:
            raise ValueError("Unsupported subnet mask")
        network = IPv4Network(f"{self.local_ip}/{self.subnet_mask}", strict=False)
        reserved = {network.network_address, network.broadcast_address}
        if self.local_ip in reserved or self.gateway not in network or self.gateway in reserved:
            raise ValueError("Invalid local address or gateway")
        if self.probed > network.num_addresses - 3:
            raise ValueError("Too many probes for subnet")
        if self.complete and (
            self.truncated or self.probe_errors or self.probed != network.num_addresses - 3
        ):
            raise ValueError("Complete scans must cover the subnet without errors or truncation")
        seen = set()
        for host in self.hosts:
            if host.ip not in network or host.ip in reserved or host.ip == self.local_ip:
                raise ValueError("Observation is outside the usable peer range")
            if host.ip in seen:
                raise ValueError("Duplicate IP observation")
            seen.add(host.ip)
        return self


class WifiScanView(BaseModel):
    id: int
    received_at: datetime
    report: WifiScanReport


def view(scan: WifiScan) -> WifiScanView:
    return WifiScanView(
        id=scan.id,
        received_at=scan.received_at,
        report=WifiScanReport.model_validate_json(scan.report_json),
    )


@router.post("/device/wifi-scans")
async def report_scan(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    device: Annotated[Device, Depends(get_current_device)],
):
    if device.application_type != "wifi-watcher":
        raise HTTPException(403, "This device is not reporting wifi-watcher firmware")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_REPORT_BYTES:
            raise HTTPException(413, "Scan report exceeds 64 KiB")
        body.extend(chunk)
    try:
        report = WifiScanReport.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc
    canonical = json.dumps(report.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    def existing():
        return session.exec(
            select(WifiScan).where(
                WifiScan.device_id == device.id,
                WifiScan.boot_id == report.boot_id,
                WifiScan.scan_id == report.scan_id,
            )
        ).first()

    def receipt(scan):
        if scan.report_json != canonical:
            raise HTTPException(409, "Scan identity already used for a different report")
        return {"id": scan.id, "status": "stored"}

    previous = existing()
    if previous:
        return receipt(previous)
    scan = WifiScan(
        device_id=device.id, boot_id=report.boot_id, scan_id=report.scan_id, report_json=canonical
    )
    session.add(scan)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        previous = existing()
        if previous:
            return receipt(previous)
        raise
    # Keep storage bounded and never remove another device's snapshots.
    old = session.exec(
        select(WifiScan)
        .where(WifiScan.device_id == device.id)
        .order_by(WifiScan.id.desc())
        .offset(RETAIN_SCANS)
    ).all()
    for row in old:
        session.delete(row)
    session.commit()
    return {"id": scan.id, "status": "stored"}


@router.get(
    "/admin/devices/{device_id}/wifi-scans",
    response_model=list[WifiScanView],
    dependencies=[Depends(require_admin_token)],
)
def list_scans(
    device_id: int,
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    if session.get(Device, device_id) is None:
        raise HTTPException(404, "Device not found")
    scans = session.exec(
        select(WifiScan)
        .where(WifiScan.device_id == device_id)
        .order_by(WifiScan.id.desc())
        .limit(limit)
    ).all()
    return [view(scan) for scan in scans]
