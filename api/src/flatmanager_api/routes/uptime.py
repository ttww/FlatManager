"""Keep controller runtime independent of API reachability."""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, delete, select

from ..db import get_session
from ..models import Device, DeviceOutage, DeviceRun
from ..schemas import ControllerDiagnostics
from ..settings import settings
from .deps import as_utc, require_admin_token, utc_now

router = APIRouter(prefix="/api", tags=["devices"])
HISTORY_LIMIT = 1000


class Run(BaseModel):
    reported_at: datetime
    uptime_s: int
    reset_reason: str
    restart_count: int | None


class Outage(BaseModel):
    offline_at: datetime
    recovered_at: datetime | None


class UptimeHistory(BaseModel):
    as_of: datetime
    runs: list[Run]
    outages: list[Outage]


def _append(session: Session, entry: DeviceRun | DeviceOutage) -> None:
    model = type(entry)
    cutoff = session.exec(
        select(model.id)
        .where(model.device_id == entry.device_id)
        .order_by(model.id.desc())
        .offset(HISTORY_LIMIT - 1)
        .limit(1)
    ).first()
    if cutoff is not None:
        session.exec(delete(model).where(model.device_id == entry.device_id, model.id <= cutoff))
    session.add(entry)


def _latest_run(device: Device) -> Run | None:
    if not device.diagnostics or not device.firmware_seen_at:
        return None
    return Run(reported_at=as_utc(device.firmware_seen_at), **device.diagnostics)


def archive_previous_run(
    session: Session, device: Device, report: ControllerDiagnostics | None, now: datetime
) -> None:
    previous = _latest_run(device)
    if previous is None:
        return
    if report is not None:
        if previous.restart_count is not None and report.restart_count is not None:
            restarted = report.restart_count != previous.restart_count
        else:
            # Without a counter, allow for network jitter and whole-second uptime.
            boot = now - timedelta(seconds=report.uptime_s)
            prior_boot = previous.reported_at - timedelta(seconds=previous.uptime_s)
            restarted = boot >= previous.reported_at and boot - prior_boot > timedelta(seconds=10)
        if not restarted and report.uptime_s >= previous.uptime_s:
            return
    # Preserve the snapshot even if a firmware downgrade stops diagnostics.
    _append(session, DeviceRun(device_id=device.id, **previous.model_dump()))


def _offline_since(device: Device, now: datetime) -> datetime | None:
    seen = as_utc(device.last_seen)
    if seen is None:
        return None
    deadline = seen + timedelta(seconds=settings.device_online_threshold_seconds)
    return deadline if now >= deadline else None


def record_heartbeat(session: Session, device: Device, now: datetime) -> None:
    offline = _offline_since(device, now)
    if offline is not None:
        _append(session, DeviceOutage(device_id=device.id, offline_at=offline, recovered_at=now))
    device.last_seen = now


@router.get(
    "/admin/devices/{device_id}/uptime",
    dependencies=[Depends(require_admin_token)],
)
def device_uptime(
    device_id: int, session: Annotated[Session, Depends(get_session)]
) -> UptimeHistory:
    device = session.get(Device, device_id)
    if device is None:
        raise HTTPException(404, "Device not found")
    now = utc_now()
    runs = [
        Run(
            reported_at=as_utc(row.reported_at),
            uptime_s=row.uptime_s,
            reset_reason=row.reset_reason,
            restart_count=row.restart_count,
        )
        for row in session.exec(
            select(DeviceRun).where(DeviceRun.device_id == device_id).order_by(DeviceRun.id)
        )
    ]
    if latest := _latest_run(device):
        runs.append(latest)
    outages = [
        Outage(offline_at=as_utc(row.offline_at), recovered_at=as_utc(row.recovered_at))
        for row in session.exec(
            select(DeviceOutage)
            .where(DeviceOutage.device_id == device_id)
            .order_by(DeviceOutage.id)
        )
    ]
    if offline := _offline_since(device, now):
        outages.append(Outage(offline_at=offline, recovered_at=None))
    return UptimeHistory(as_of=now, runs=runs, outages=outages)
