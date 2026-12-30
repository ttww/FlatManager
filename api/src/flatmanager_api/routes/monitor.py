"""Authenticated monitoring snapshots. No database session is held during a wait."""

import asyncio
import logging
from datetime import UTC, datetime, time, timedelta
from secrets import compare_digest
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from ..db import get_engine
from ..models import AccessCode, AccessLog, Apartment, Device, DoorCommand
from ..monitor import Monitor
from ..settings import settings
from .deps import as_utc, derive_device_status, is_dummy_access_code_record, require_admin_token

router = APIRouter(prefix="/api", tags=["system"])
bearer = HTTPBearer(auto_error=False, scheme_name="MonitorToken")
logger = logging.getLogger(__name__)


def apartment_status(
    db: Session, apartment: Apartment, now: datetime, deadlines: list[datetime], *, admin: bool
) -> dict:
    key = apartment.apartment_id
    tz = ZoneInfo(apartment.timezone)
    today = now.astimezone(tz).date()
    midnight = datetime.combine(today, time.min, tz)
    deadlines.append((midnight + timedelta(days=1)).astimezone(UTC))
    denied = db.exec(
        select(func.count(AccessLog.id)).where(
            AccessLog.apartment_id == key,
            AccessLog.result == "denied",
            AccessLog.timestamp >= midnight.astimezone(UTC),
        )
    ).one()
    last = db.exec(
        select(AccessLog.timestamp, AccessLog.result)
        .where(AccessLog.apartment_id == key)
        .order_by(AccessLog.id.desc())
        .limit(1)
    ).first()
    opened = db.exec(
        select(func.max(DoorCommand.acknowledged_at)).where(
            DoorCommand.apartment_id == key, DoorCommand.status == "done"
        )
    ).one()
    command = db.exec(
        select(DoorCommand)
        .where(DoorCommand.apartment_id == key)
        .order_by(DoorCommand.id.desc())
        .limit(1)
    ).first()
    command_state = command.status if command else None
    if command_state in ("pending", "delivered") and as_utc(command.expires_at) <= now:
        command_state = "expired"

    # Several guests can request the door before the first command expires.
    outstanding = select(DoorCommand.expires_at).where(
        DoorCommand.apartment_id == key, DoorCommand.status.in_(("pending", "delivered"))
    )
    next_expiry = db.exec(
        outstanding.where(DoorCommand.expires_at > now).order_by(DoorCommand.expires_at).limit(1)
    ).first()
    if next_expiry:
        deadlines.append(as_utc(next_expiry))
    last_timeout = db.exec(
        select(func.max(DoorCommand.expires_at)).where(
            DoorCommand.apartment_id == key,
            DoorCommand.status.in_(("pending", "delivered", "expired")),
            DoorCommand.expires_at <= now,
        )
    ).one()

    # Report the lowest remaining allowance if several real codes are valid.
    remaining = []
    for code in db.exec(
        select(AccessCode).where(
            AccessCode.apartment_id == key, AccessCode.active, AccessCode.valid_until >= now
        )
    ):
        if is_dummy_access_code_record(key, code):
            continue
        start = as_utc(code.valid_from)
        if start > now:
            deadlines.append(start)
        else:
            deadlines.append(as_utc(code.valid_until) + timedelta(microseconds=1))
            remaining.append((max(0, code.max_uses - code.used_count), code.max_uses))

    uses, limit = min(remaining, default=(None, None))
    result = {
        "apartment": key,
        "last_requested": as_utc(command.created_at) if command else None,
        "last_command_state": command_state,
        "last_timeout": as_utc(last_timeout),
        "last_opened": as_utc(opened),
        "last_result": last.result if last else None,
        "last_event": as_utc(last.timestamp) if last else None,
        "denied_today": denied,
        "remaining_uses": uses,
    }
    if admin:
        unconfirmed = db.exec(
            select(func.count(DoorCommand.id)).where(
                DoorCommand.apartment_id == key,
                DoorCommand.created_at >= midnight.astimezone(UTC),
                or_(
                    DoorCommand.status.in_(("failed", "ignored", "expired")),
                    and_(
                        DoorCommand.status.in_(("pending", "delivered")),
                        DoorCommand.expires_at <= now,
                    ),
                ),
            )
        ).one()
        result.update(
            timezone=apartment.timezone,
            max_uses=limit,
            current_codes=len(remaining),
            unconfirmed_today=unconfirmed,
        )
    return result


def recent_activity(db: Session, now: datetime) -> list[dict]:
    rows = db.exec(
        select(AccessLog, DoorCommand)
        .outerjoin(DoorCommand, AccessLog.command_id == DoorCommand.id)
        .order_by(AccessLog.timestamp.desc(), AccessLog.id.desc())
        .limit(8)
    )
    activity = []
    for log, command in rows:
        kind = log.result
        if log.result == "success":
            if log.reason in ("accepted", "manual_open_requested"):
                kind = "requested"
                if command and (
                    command.status == "expired"
                    or (
                        command.status in ("pending", "delivered")
                        and as_utc(command.expires_at) <= now
                    )
                ):
                    kind = "timeout"
            elif command and command.status == "done":
                kind = "confirmed"
        activity.append(
            {
                "id": log.id,
                "apartment": log.apartment_id,
                "timestamp": as_utc(log.timestamp),
                "kind": kind,
                "source": command.source if command else None,
            }
        )
    return activity


def read_snapshot(admin: bool) -> tuple[dict, datetime | None]:
    now = datetime.now(UTC)
    deadlines: list[datetime] = []
    with Session(get_engine()) as db:
        devices = []
        for device in db.exec(select(Device).order_by(Device.id)):
            # Keep raw states for clients with independent, device-specific alarms.
            if admin and not device.monitoring_enabled:
                continue
            seen = as_utc(device.last_seen)
            state = derive_device_status(seen)
            item = {
                "id": device.id,
                "apartment": device.apartment_id,
                "type": device.application_type,
                "state": state,
                "monitoring_enabled": device.monitoring_enabled,
                "last_seen": seen,
                "firmware": device.firmware_version,
            }
            if admin:
                item.update(
                    name=device.device_name,
                    offline_since=(
                        seen + timedelta(seconds=settings.device_online_threshold_seconds)
                        if seen and state == "offline"
                        else None
                    ),
                )
            devices.append(item)
        apartments = [
            apartment_status(db, row, now, deadlines, admin=admin)
            for row in db.exec(select(Apartment).order_by(Apartment.id))
        ]
        data = {"devices": devices, "apartments": apartments}
        if admin:
            data["activity"] = recent_activity(db, now)
    return data, min(deadlines, default=None)


@router.get(
    "/monitor/status", summary="Wait for a monitoring change or return the current snapshot"
)
async def monitor_status(
    request: Request,
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    since: Annotated[str | None, Query(max_length=64)] = None,
    timeout: Annotated[int, Query(ge=0, le=60)] = 60,
) -> dict:
    monitor: Monitor | None = getattr(request.app.state, "monitor", None)
    token = settings.monitor_token.get_secret_value()
    if monitor is None or not token:
        raise HTTPException(404, "Monitoring is disabled")
    if not credentials or not compare_digest(credentials.credentials.encode(), token.encode()):
        raise HTTPException(401, "Invalid monitor token", headers={"WWW-Authenticate": "Bearer"})

    return await status_response(request, response, since, timeout, admin=False)


@router.get("/admin/dashboard", dependencies=[Depends(require_admin_token)])
async def admin_dashboard(
    request: Request,
    response: Response,
    since: Annotated[str | None, Query(max_length=64)] = None,
    timeout: Annotated[int, Query(ge=0, le=60)] = 60,
) -> dict:
    return await status_response(request, response, since, timeout, admin=True)


async def wait_for_disconnect(request: Request) -> None:
    # ASGI delivers the initial request body before the disconnect event.
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def status_response(
    request: Request, response: Response, since: str | None, timeout: int, *, admin: bool
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    monitor: Monitor = request.app.state.monitor
    if timeout and since == monitor.revision:
        async with asyncio.TaskGroup() as group:
            change = group.create_task(monitor.wait(since, timeout))
            disconnect = group.create_task(wait_for_disconnect(request))
            done, pending = await asyncio.wait(
                (change, disconnect), return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
        if disconnect in done:
            raise HTTPException(499, "Client disconnected")
    # Capture the revision before reading. A concurrent commit will cause the next
    # request with this cursor to return immediately, never skipping a change.
    revision = monitor.revision
    services = {"api": "online", "database": "online", **monitor.services}
    try:
        data, deadline = await asyncio.to_thread(read_snapshot, admin)
        if monitor.revision == revision and not monitor.closed:
            monitor.set_boundary(deadline)
    except SQLAlchemyError:
        logger.error("Monitoring database snapshot failed")
        services["database"] = "offline"
        data = {"devices": [], "apartments": []}
        if admin:
            data["activity"] = []

    healthy = all(v == "online" for v in services.values()) and all(
        d["state"] == "online" for d in data["devices"] if d["monitoring_enabled"]
    )
    return {
        "revision": revision,
        "timestamp": datetime.now(UTC),
        "status": "online" if healthy else "degraded",
        "services": services,
        **data,
    }
