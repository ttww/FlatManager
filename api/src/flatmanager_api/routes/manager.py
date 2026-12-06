import hashlib
import hmac
from datetime import datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func
from sqlmodel import Session, select

from ..db import get_session
from ..models import (
    AccessCode,
    DoorCommand,
    Manager,
    ManagerAudit,
    ManagerAuthFailure,
    ManagerSession,
)
from ..schemas import (
    AdminAccessCodeCreateRequest,
    AdminAccessCodeUpdateRequest,
    AdminManualOpenRequest,
)
from ..settings import settings
from .access_codes import (
    admin_deactivate_access_code,
    admin_delete_access_code,
    admin_list_access_codes,
    admin_update_access_code,
    create_access_code,
)
from .commands import get_manual_open_device, queue_manual_open
from .deps import (
    as_utc,
    get_apartment_or_404,
    normalize_datetime_to_utc,
    require_admin_token,
    utc_now,
)

router = APIRouter(prefix="/api", tags=["managers"])
COOKIE = "__Host-flatmanager-manager"
SessionDep = Annotated[Session, Depends(get_session)]


class ManagerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    apartment_id: str = Field(min_length=1, max_length=100)
    expires_at: datetime


class ManagerUpdate(BaseModel):
    enabled: bool | None = None
    expires_at: datetime | None = None


class ManagerLogin(BaseModel):
    key: str = Field(min_length=1, max_length=256)


class ManagerOpenRequest(BaseModel):
    expected_device_id: int = Field(ge=1)


class ManagerCodeCreate(BaseModel):
    code: str = Field(min_length=4, max_length=12, pattern=r"^\d+$")
    valid_from: datetime
    valid_until: datetime
    input_timezone: str | None = Field(default=None, max_length=100)
    max_uses: int = Field(default=20, ge=1, le=10000)
    booking_reference: str | None = Field(default=None, max_length=120)
    guest_name: str | None = Field(default=None, max_length=120)


def digest(secret: str) -> str:
    return hmac.new(settings.security_pepper.encode(), secret.encode(), hashlib.sha256).hexdigest()


def manager_summary(manager: Manager) -> dict:
    return {
        "id": manager.id,
        "name": manager.name,
        "apartment_id": manager.apartment_id,
        "enabled": manager.enabled,
        "removed": manager.removed,
        "expired": as_utc(manager.expires_at) <= utc_now(),
        "expires_at": manager.expires_at,
        "last_login_at": manager.last_login_at,
        "last_activity_at": manager.last_activity_at,
        "created_at": manager.created_at,
    }


def require_future(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise HTTPException(status_code=422, detail="Expiry must include a timezone")
    normalized = as_utc(value)
    if normalized is None or normalized <= utc_now():
        raise HTTPException(status_code=422, detail="Expiry must be in the future")
    return normalized


def find_manager(session: Session, manager_id: int) -> Manager:
    manager = session.get(Manager, manager_id)
    if manager is None:
        raise HTTPException(status_code=404, detail="Manager not found")
    return manager


def revoke_sessions(session: Session, manager_id: int) -> None:
    session.exec(delete(ManagerSession).where(ManagerSession.manager_id == manager_id))


def valid_manager(manager: Manager | None) -> bool:
    return bool(
        manager
        and not manager.removed
        and manager.enabled
        and as_utc(manager.expires_at) > utc_now()
    )


def check_auth_limit(session: Session, request: Request) -> str:
    ip_address = request.client.host if request.client else "unknown"
    cutoff = utc_now() - timedelta(minutes=5)
    failures = session.exec(
        select(func.count(ManagerAuthFailure.id)).where(
            ManagerAuthFailure.ip_address == ip_address,
            ManagerAuthFailure.created_at >= cutoff,
        )
    ).one()
    if failures >= 20:
        raise HTTPException(status_code=429, detail="Too many authentication attempts")
    return ip_address


def record_auth_failure(session: Session, ip_address: str) -> None:
    cutoff = utc_now() - timedelta(minutes=5)
    session.exec(delete(ManagerAuthFailure).where(ManagerAuthFailure.created_at < cutoff))
    session.add(ManagerAuthFailure(ip_address=ip_address))
    session.commit()


def browser_request(request: Request) -> None:
    if not settings.manager_ui_origin:
        raise HTTPException(status_code=503, detail="Manager UI origin is not configured")
    if (
        request.headers.get("origin") != settings.manager_ui_origin
        or request.headers.get("x-manager-request") != "1"
    ):
        raise HTTPException(status_code=403, detail="Invalid request origin")


def current_manager(
    request: Request,
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Manager:
    manager = None
    if authorization:
        ip_address = check_auth_limit(session, request)
        scheme, _, key = authorization.partition(" ")
        if scheme.lower() == "bearer" and key:
            manager = session.exec(select(Manager).where(Manager.key_hash == digest(key))).first()
        if not valid_manager(manager):
            record_auth_failure(session, ip_address)
    else:
        token = request.cookies.get(COOKIE)
        if token:
            if request.headers.get("x-manager-request") != "1":
                raise HTTPException(status_code=403, detail="Invalid manager request")
            login = session.get(ManagerSession, digest(token))
            if login and as_utc(login.expires_at) > utc_now():
                manager = session.get(Manager, login.manager_id)
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                browser_request(request)
    if not valid_manager(manager):
        raise HTTPException(status_code=401, detail="Invalid manager credentials")
    if authorization:
        manager.last_login_at = utc_now()
        record(session, manager, "api_access")
        session.commit()
    return manager


ManagerDep = Annotated[Manager, Depends(current_manager)]


def record(
    session: Session, manager: Manager, action: str, resource_id: int | None = None
) -> ManagerAudit:
    manager.last_activity_at = utc_now()
    event = ManagerAudit(
        manager_id=manager.id,
        apartment_id=manager.apartment_id,
        action=action,
        resource_id=resource_id,
    )
    session.add(manager)
    session.add(event)
    return event


def owned_code(session: Session, manager: Manager, code_id: int) -> AccessCode:
    code = session.get(AccessCode, code_id)
    if not code or code.apartment_id != manager.apartment_id:
        raise HTTPException(status_code=404, detail="Access code not found")
    return code


@router.post("/admin/managers", status_code=201, dependencies=[Depends(require_admin_token)])
def create_manager(payload: ManagerCreate, session: SessionDep) -> dict:
    get_apartment_or_404(session, payload.apartment_id)
    expiry = require_future(payload.expires_at)
    key = token_urlsafe(32)
    manager = Manager(
        name=payload.name.strip(),
        apartment_id=payload.apartment_id,
        expires_at=expiry,
        key_hash=digest(key),
    )
    if not manager.name:
        raise HTTPException(status_code=422, detail="Name is required")
    session.add(manager)
    session.commit()
    session.refresh(manager)
    return {**manager_summary(manager), "raw_key": key}


@router.get("/admin/managers", dependencies=[Depends(require_admin_token)])
def list_managers(session: SessionDep) -> list[dict]:
    return [
        manager_summary(row) for row in session.exec(select(Manager).order_by(Manager.id)).all()
    ]


@router.get("/admin/manager-portal", dependencies=[Depends(require_admin_token)])
def manager_portal() -> dict[str, str | None]:
    origin = settings.manager_ui_origin
    return {"url": f"{origin}/manager/" if origin else None}


@router.patch("/admin/managers/{manager_id}", dependencies=[Depends(require_admin_token)])
def update_manager(manager_id: int, payload: ManagerUpdate, session: SessionDep) -> dict:
    manager = find_manager(session, manager_id)
    if manager.removed:
        raise HTTPException(status_code=409, detail="Manager has been removed")
    if payload.expires_at is not None:
        expiry = require_future(payload.expires_at)
        if expiry <= as_utc(manager.expires_at):
            raise HTTPException(status_code=422, detail="Renewal must extend the expiry")
        manager.expires_at = expiry
    if payload.enabled is not None:
        manager.enabled = payload.enabled
        if not payload.enabled:
            revoke_sessions(session, manager_id)
    manager.updated_at = utc_now()
    session.add(manager)
    session.commit()
    session.refresh(manager)
    return manager_summary(manager)


@router.post(
    "/admin/managers/{manager_id}/recreate-key", dependencies=[Depends(require_admin_token)]
)
def recreate_key(manager_id: int, session: SessionDep) -> dict:
    manager = find_manager(session, manager_id)
    if manager.removed:
        raise HTTPException(status_code=409, detail="Manager has been removed")
    key = token_urlsafe(32)
    manager.key_hash = digest(key)
    manager.updated_at = utc_now()
    revoke_sessions(session, manager_id)
    session.add(manager)
    session.commit()
    session.refresh(manager)
    return {**manager_summary(manager), "raw_key": key}


@router.delete(
    "/admin/managers/{manager_id}", status_code=204, dependencies=[Depends(require_admin_token)]
)
def delete_manager(manager_id: int, session: SessionDep) -> None:
    manager = find_manager(session, manager_id)
    revoke_sessions(session, manager_id)
    manager.enabled = False
    manager.removed = True
    manager.key_hash = digest(token_urlsafe(32))
    manager.updated_at = utc_now()
    session.add(manager)
    session.commit()


@router.get("/admin/managers/{manager_id}/audit", dependencies=[Depends(require_admin_token)])
def manager_audit(
    manager_id: int,
    session: SessionDep,
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[dict]:
    find_manager(session, manager_id)
    query = select(ManagerAudit).where(ManagerAudit.manager_id == manager_id)
    if before is not None:
        query = query.where(ManagerAudit.id < before)
    rows = session.exec(query.order_by(ManagerAudit.id.desc()).limit(limit)).all()
    result = []
    for row in rows:
        command = (
            session.get(DoorCommand, row.resource_id)
            if row.action == "open_requested" and row.resource_id and not row.command_removed
            else None
        )
        result.append(
            {
                "id": row.id,
                "action": row.action,
                "resource_id": row.resource_id,
                "created_at": row.created_at,
                "command_status": command.status if command else row.command_status,
            }
        )
    return result


@router.post("/manager/login")
def login(payload: ManagerLogin, request: Request, response: Response, session: SessionDep) -> dict:
    browser_request(request)
    ip_address = check_auth_limit(session, request)
    manager = session.exec(select(Manager).where(Manager.key_hash == digest(payload.key))).first()
    if not valid_manager(manager):
        record_auth_failure(session, ip_address)
        raise HTTPException(status_code=401, detail="Invalid manager credentials")
    token = token_urlsafe(32)
    now = utc_now()
    expires_at = min(now + timedelta(hours=8), as_utc(manager.expires_at))
    session.exec(delete(ManagerSession).where(ManagerSession.expires_at <= now))
    session.add(
        ManagerSession(token_hash=digest(token), manager_id=manager.id, expires_at=expires_at)
    )
    manager.last_login_at = now
    record(session, manager, "login")
    session.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=int((expires_at - now).total_seconds()),
        secure=True,
        httponly=True,
        samesite="strict",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return manager_summary(manager)


@router.post("/manager/logout")
def logout(request: Request, response: Response, session: SessionDep, manager: ManagerDep) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        login_session = session.get(ManagerSession, digest(token))
        if login_session and login_session.manager_id == manager.id:
            session.delete(login_session)
            session.commit()
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")


@router.get("/manager/me")
def me(session: SessionDep, manager: ManagerDep) -> dict:
    apartment = get_apartment_or_404(session, manager.apartment_id)
    device = get_manual_open_device(session, manager.apartment_id)
    return {
        **manager_summary(manager),
        "apartment_timezone": apartment.timezone,
        "door": {"id": device.id, "name": device.device_name} if device else None,
    }


@router.get("/manager/access-codes")
def list_codes(session: SessionDep, manager: ManagerDep) -> list:
    rows = admin_list_access_codes(session, manager.apartment_id)
    record(session, manager, "codes_viewed")
    session.commit()
    return rows


@router.post("/manager/access-codes", status_code=201)
def create_code(payload: ManagerCodeCreate, session: SessionDep, manager: ManagerDep):
    timezone = (
        payload.input_timezone or get_apartment_or_404(session, manager.apartment_id).timezone
    )
    if normalize_datetime_to_utc(payload.valid_until, input_timezone=timezone) <= (
        normalize_datetime_to_utc(payload.valid_from, input_timezone=timezone)
    ):
        raise HTTPException(status_code=422, detail="Valid until must be after valid from")
    event = record(session, manager, "code_created")
    return create_access_code(
        AdminAccessCodeCreateRequest(apartment_id=manager.apartment_id, **payload.model_dump()),
        session,
        event,
    )


@router.patch("/manager/access-codes/{code_id}")
def update_code(
    code_id: int, payload: AdminAccessCodeUpdateRequest, session: SessionDep, manager: ManagerDep
):
    code = owned_code(session, manager, code_id)
    values = payload.model_dump(exclude_unset=True)
    for field in ("valid_from", "valid_until", "max_uses", "active"):
        if field in values and values[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} cannot be null")
    timezone = (
        payload.input_timezone or get_apartment_or_404(session, manager.apartment_id).timezone
    )
    valid_from = (
        normalize_datetime_to_utc(payload.valid_from, input_timezone=timezone)
        if payload.valid_from is not None
        else as_utc(code.valid_from)
    )
    valid_until = (
        normalize_datetime_to_utc(payload.valid_until, input_timezone=timezone)
        if payload.valid_until is not None
        else as_utc(code.valid_until)
    )
    if valid_until <= valid_from:
        raise HTTPException(status_code=422, detail="Valid until must be after valid from")
    overlap = session.exec(
        select(AccessCode).where(
            AccessCode.id != code.id,
            AccessCode.apartment_id == manager.apartment_id,
            AccessCode.code_hash == code.code_hash,
            AccessCode.valid_from <= valid_until,
            AccessCode.valid_until >= valid_from,
        )
    ).first()
    if overlap:
        raise HTTPException(status_code=409, detail="Code overlaps an existing validity window")
    record(session, manager, "code_updated", code_id)
    return admin_update_access_code(code_id, payload, session)


@router.post("/manager/access-codes/{code_id}/deactivate")
def deactivate_code(code_id: int, session: SessionDep, manager: ManagerDep):
    owned_code(session, manager, code_id)
    record(session, manager, "code_deactivated", code_id)
    return admin_deactivate_access_code(code_id, session)


@router.delete("/manager/access-codes/{code_id}", status_code=204)
def delete_code(code_id: int, session: SessionDep, manager: ManagerDep) -> None:
    owned_code(session, manager, code_id)
    record(session, manager, "code_deleted", code_id)
    admin_delete_access_code(code_id, session)


@router.post("/manager/open")
def open_door(
    request: Request,
    session: SessionDep,
    manager: ManagerDep,
    payload: ManagerOpenRequest | None = None,
):
    event = record(session, manager, "open_requested")
    return queue_manual_open(
        AdminManualOpenRequest(apartment_id=manager.apartment_id),
        request,
        session,
        event,
        expected_device_id=payload.expected_device_id if payload else None,
    )


@router.get("/manager/commands/{command_id}")
def command_status(command_id: int, session: SessionDep, manager: ManagerDep) -> dict:
    command = session.get(DoorCommand, command_id)
    if not command or command.apartment_id != manager.apartment_id:
        raise HTTPException(status_code=404, detail="Command not found")
    return {"status": command.status}
