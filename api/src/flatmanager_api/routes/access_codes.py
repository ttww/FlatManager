# ruff: noqa: F403,F405
from fastapi import APIRouter

from ..models import ManagerAudit
from .deps import *

router = APIRouter(prefix="/api")

@router.get(
    "/admin/access-codes",
    response_model=list[AdminAccessCodeSummaryResponse],
    tags=["access_codes"],
    summary="List access codes",
    description=(
        "Returns configured access codes with validity windows, use counters, and active status."
    ),
    dependencies=[Depends(require_admin_token)],
)
def admin_list_access_codes(
    session: Annotated[Session, Depends(get_session)],
    apartment_id: str | None = None,
) -> list[AdminAccessCodeSummaryResponse]:
    query = select(AccessCode).order_by(AccessCode.valid_until.desc())
    if apartment_id:
        query = query.where(AccessCode.apartment_id == apartment_id)
    access_codes = session.exec(query).all()
    timezone_map = get_apartment_timezone_map(
        session,
        {row.apartment_id for row in access_codes},
    )

    visible_access_codes = [
        row
        for row in access_codes
        if not is_dummy_access_code_record(row.apartment_id, row)
    ]

    return [
        access_code_to_summary(row, apartment_timezone_for(row.apartment_id, timezone_map))
        for row in visible_access_codes
    ]

@router.post(
    "/admin/access-codes",
    response_model=AdminAccessCodeSummaryResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["access_codes"],
    summary="Create access code",
    description=(
        "Creates an apartment access code with validity window and usage "
        "limits. Code must be numeric (digits only)."
    ),
    dependencies=[Depends(require_admin_token)],
)
def admin_create_access_code(
    payload: AdminAccessCodeCreateRequest,
    session: Annotated[Session, Depends(get_session)],
) -> AdminAccessCodeSummaryResponse:
    return create_access_code(payload, session)


def checked_code_hash(apartment_id: str, code: str) -> str:
    if is_dummy_access_code(code):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This code is reserved for non-opening UI and MCP tests.",
        )
    return hash_access_code(apartment_id, code)


def validate_code_window(
    session: Session,
    apartment_id: str,
    code_hash: str,
    valid_from: datetime,
    valid_until: datetime,
    exclude_id: int | None = None,
) -> None:
    if valid_until <= valid_from:
        raise HTTPException(status_code=422, detail="Valid until must be after valid from")
    query = select(AccessCode.id).where(
        AccessCode.apartment_id == apartment_id,
        AccessCode.code_hash == code_hash,
        AccessCode.valid_from <= valid_until,
        AccessCode.valid_until >= valid_from,
    )
    if exclude_id is not None:
        query = query.where(AccessCode.id != exclude_id)
    if session.exec(query).first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Code already exists in an overlapping time window for this apartment. "
                "Please choose a different code."
            ),
        )


def create_access_code(
    payload: AdminAccessCodeCreateRequest,
    session: Session,
    audit: ManagerAudit | None = None,
) -> AdminAccessCodeSummaryResponse:
    now = utc_now()
    apartment = get_apartment_or_404(session, payload.apartment_id)
    input_timezone = payload.input_timezone or apartment.timezone
    code_hash = checked_code_hash(payload.apartment_id, payload.code)
    valid_from = normalize_datetime_to_utc(payload.valid_from, input_timezone=input_timezone)
    valid_until = normalize_datetime_to_utc(payload.valid_until, input_timezone=input_timezone)

    validate_code_window(session, payload.apartment_id, code_hash, valid_from, valid_until)

    access_code = AccessCode(
        apartment_id=payload.apartment_id,
        code_hash=code_hash,
        valid_from=valid_from,
        valid_until=valid_until,
        max_uses=payload.max_uses,
        booking_reference=payload.booking_reference,
        guest_name=payload.guest_name,
        active=True,
        used_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add(access_code)
    if audit is not None:
        session.flush()
        audit.resource_id = access_code.id
        session.add(audit)
    session.commit()
    session.refresh(access_code)
    return access_code_to_summary(access_code, apartment.timezone)

@router.patch(
    "/admin/access-codes/{code_id}",
    response_model=AdminAccessCodeSummaryResponse,
    tags=["access_codes"],
    summary="Update access code",
    description=(
        "Optionally replaces the numeric code and updates the validity window, max uses, "
        "metadata, or active flag."
    ),
    dependencies=[Depends(require_admin_token)],
)
def admin_update_access_code(
    code_id: int,
    payload: AdminAccessCodeUpdateRequest,
    session: Annotated[Session, Depends(get_session)],
) -> AdminAccessCodeSummaryResponse:
    access_code = session.get(AccessCode, code_id)
    if access_code is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access code not found")
    if is_dummy_access_code_record(access_code.apartment_id, access_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The dummy test code cannot be changed.",
        )

    apartment = get_apartment_or_404(session, access_code.apartment_id)
    input_timezone = payload.input_timezone or apartment.timezone
    update_data = payload.model_dump(exclude_unset=True, exclude={"input_timezone", "code"})
    for field in ("valid_from", "valid_until", "max_uses", "active"):
        if field in update_data and update_data[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} cannot be null")
    for field in ("valid_from", "valid_until"):
        if field in update_data:
            update_data[field] = normalize_datetime_to_utc(
                update_data[field], input_timezone=input_timezone
            )

    if payload.code is not None:
        update_data["code_hash"] = checked_code_hash(access_code.apartment_id, payload.code)
    validate_code_window(
        session,
        access_code.apartment_id,
        update_data.get("code_hash", access_code.code_hash),
        update_data.get("valid_from", as_utc(access_code.valid_from)),
        update_data.get("valid_until", as_utc(access_code.valid_until)),
        exclude_id=code_id,
    )

    for field, value in update_data.items():
        setattr(access_code, field, value)
    access_code.updated_at = utc_now()

    session.add(access_code)
    session.commit()
    session.refresh(access_code)
    return access_code_to_summary(access_code, apartment.timezone)

@router.post(
    "/admin/access-codes/{code_id}/deactivate",
    response_model=AdminAccessCodeSummaryResponse,
    tags=["access_codes"],
    summary="Deactivate access code",
    description="Marks an access code as inactive so it can no longer be used by guests.",
    dependencies=[Depends(require_admin_token)],
)
def admin_deactivate_access_code(
    code_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> AdminAccessCodeSummaryResponse:
    access_code = session.get(AccessCode, code_id)
    if access_code is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access code not found")
    if is_dummy_access_code_record(access_code.apartment_id, access_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The dummy test code cannot be deactivated.",
        )

    access_code.active = False
    access_code.updated_at = utc_now()
    session.add(access_code)
    session.commit()
    session.refresh(access_code)
    timezone_map = get_apartment_timezone_map(session, {access_code.apartment_id})
    return access_code_to_summary(
        access_code,
        apartment_timezone_for(access_code.apartment_id, timezone_map),
    )

@router.delete(
    "/admin/access-codes/{code_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["access_codes"],
    summary="Delete access code",
    description="Permanently deletes an access code record.",
    dependencies=[Depends(require_admin_token)],
)
def admin_delete_access_code(
    code_id: int,
    session: Annotated[Session, Depends(get_session)],
) -> None:
    access_code = session.get(AccessCode, code_id)
    if access_code is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access code not found")
    if is_dummy_access_code_record(access_code.apartment_id, access_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The dummy test code cannot be deleted.",
        )

    session.delete(access_code)
    session.commit()
