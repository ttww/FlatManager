from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.main import app
from flatmanager_api.models import AccessCode, AccessLog, Device, DoorCommand
from flatmanager_api.security import hash_access_code, hash_device_token
from flatmanager_api.settings import settings


def _iso_now(offset_seconds: int = 0) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=offset_seconds)


def _seed_access_code(
    session: Session,
    *,
    apartment_id: str,
    code: str,
) -> AccessCode:
    access_code = AccessCode(
        apartment_id=apartment_id,
        code_hash=hash_access_code(apartment_id, code),
        valid_from=_iso_now(-3600),
        valid_until=_iso_now(3600),
        max_uses=10,
        used_count=0,
        active=True,
    )
    session.add(access_code)
    session.commit()
    session.refresh(access_code)
    return access_code


def _seed_device(session: Session, *, apartment_id: str, token: str) -> Device:
    device = Device(
        apartment_id=apartment_id,
        device_name="Front Door",
        device_token_hash=hash_device_token(token),
    )
    session.add(device)
    session.commit()
    session.refresh(device)
    return device


def _prepare_test_db(tmp_path: Path) -> None:
    settings.database_url = f"sqlite:///{tmp_path / 'test.db'}"
    reset_engine_cache()
    init_db()


def test_guest_open_success_creates_pending_command_and_logs(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        _seed_device(session, apartment_id="apartment-01", token="device-token-1")

    client = TestClient(app)
    response = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "123456"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert isinstance(response.json()["command_id"], int)

    with Session(get_engine()) as session:
        command = session.exec(select(DoorCommand)).first()
        assert command is not None
        assert command.status == "pending"

        logs = session.exec(select(AccessLog)).all()
        assert any(row.result == "success" for row in logs)


def test_dummy_guest_code_is_simulated_without_queueing_a_command(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    response = TestClient(app).post(
        "/api/guest/open",
        json={"apartment_id": "unknown-apartment", "code": "43214321"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "simulated",
        "message": "Test code accepted. No door was opened.",
        "command_id": None,
    }
    with Session(get_engine()) as session:
        assert session.exec(select(DoorCommand)).all() == []
        log = session.exec(select(AccessLog)).one()
        assert log.result == "simulated"
        assert log.command_id is None


def test_guest_can_read_own_command_status(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        device = _seed_device(session, apartment_id="apartment-01", token="device-token-1")
        command = DoorCommand(
            device_id=device.id,
            apartment_id="apartment-01",
            command="open",
            duration_ms=1500,
            status="delivered",
            expires_at=_iso_now(60),
            source="guest",
        )
        session.add(command)
        session.commit()
        session.refresh(command)

    client = TestClient(app)
    response = client.get(
        f"/api/guest/command-status/{command.id}", params={"apartment_id": "apartment-01"}
    )

    assert response.status_code == 200
    assert response.json() == {"status": "delivered"}


def test_guest_command_status_requires_matching_apartment(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        device = _seed_device(session, apartment_id="apartment-01", token="device-token-1")
        command = DoorCommand(
            device_id=device.id,
            apartment_id="apartment-01",
            command="open",
            duration_ms=1500,
            status="pending",
            expires_at=_iso_now(60),
            source="guest",
        )
        session.add(command)
        session.commit()
        session.refresh(command)

    client = TestClient(app)
    response = client.get(
        f"/api/guest/command-status/{command.id}", params={"apartment_id": "apartment-99"}
    )

    assert response.status_code == 404


def test_guest_open_denied_invalid_code_is_neutral(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        _seed_device(session, apartment_id="apartment-01", token="device-token-1")

    client = TestClient(app)
    response = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "999999"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "denied"
    assert response.json()["message"] == "Code invalid or not valid."


def test_device_wait_command_requires_bearer_auth(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    response = client.get("/api/device/wait-command")

    assert response.status_code == 401


def test_device_wait_command_delivers_pending_command(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    settings.long_poll_timeout_seconds = 1
    settings.long_poll_poll_interval_ms = 10

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        device = _seed_device(session, apartment_id="apartment-01", token="device-token-1")
        session.add(
            DoorCommand(
                device_id=device.id,
                apartment_id="apartment-01",
                command="open",
                duration_ms=1500,
                status="pending",
                expires_at=_iso_now(60),
                source="guest",
            )
        )
        session.commit()

    client = TestClient(app)
    response = client.get(
        "/api/device/wait-command",
        headers={"Authorization": "Bearer device-token-1"},
    )

    assert response.status_code == 200
    assert response.json()["command"] == "open"


def test_command_result_updates_status(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        device = _seed_device(session, apartment_id="apartment-01", token="device-token-1")
        command = DoorCommand(
            device_id=device.id,
            apartment_id="apartment-01",
            command="open",
            duration_ms=1500,
            status="delivered",
            expires_at=_iso_now(60),
            source="guest",
        )
        session.add(command)
        session.commit()
        session.refresh(command)

    client = TestClient(app)
    response = client.post(
        "/api/device/command-result",
        headers={"Authorization": "Bearer device-token-1"},
        json={"command_id": command.id, "status": "done", "message": "ok"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"

    with Session(get_engine()) as session:
        updated = session.get(DoorCommand, command.id)
        assert updated is not None
        assert updated.status == "done"


def test_rate_limit_denies_after_threshold(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    settings.rate_limit_ip_max_attempts = 1
    settings.rate_limit_apartment_max_attempts = 100

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        _seed_device(session, apartment_id="apartment-01", token="device-token-1")

    client = TestClient(app)

    first = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "999999"},
    )
    second = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "999999"},
    )

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["status"] == "denied"

    with Session(get_engine()) as session:
        rows = session.exec(select(AccessLog).where(AccessLog.result == "rate_limited")).all()
        assert len(rows) >= 1


def test_trusted_ip_bypasses_guest_rate_limit(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    previous_allowlist = settings.trusted_ip_allowlist
    previous_ip_limit = settings.rate_limit_ip_max_attempts
    previous_apartment_limit = settings.rate_limit_apartment_max_attempts

    settings.trusted_ip_allowlist = "testclient"
    settings.rate_limit_ip_max_attempts = 1
    settings.rate_limit_apartment_max_attempts = 1

    try:
        with Session(get_engine()) as session:
            _seed_access_code(session, apartment_id="apartment-01", code="123456")
            _seed_device(session, apartment_id="apartment-01", token="device-token-1")

        client = TestClient(app)
        first = client.post(
            "/api/guest/open",
            json={"apartment_id": "apartment-01", "code": "000000"},
        )
        second = client.post(
            "/api/guest/open",
            json={"apartment_id": "apartment-01", "code": "000000"},
        )

        assert first.status_code == 200
        assert second.status_code == 200
        assert second.json()["status"] == "denied"
    finally:
        settings.trusted_ip_allowlist = previous_allowlist
        settings.rate_limit_ip_max_attempts = previous_ip_limit
        settings.rate_limit_apartment_max_attempts = previous_apartment_limit


def test_rate_limit_isolated_per_apartment_for_same_ip(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    settings.rate_limit_ip_max_attempts = 1
    settings.rate_limit_apartment_max_attempts = 100

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        _seed_access_code(session, apartment_id="apartment-02", code="123456")
        _seed_device(session, apartment_id="apartment-01", token="device-token-1")
        _seed_device(session, apartment_id="apartment-02", token="device-token-2")

    client = TestClient(app)

    first_apartment_attempt = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "000000"},
    )
    second_apartment_attempt = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-02", "code": "000000"},
    )

    assert first_apartment_attempt.status_code == 200
    assert second_apartment_attempt.status_code == 200
    assert second_apartment_attempt.json()["status"] == "denied"


def test_retry_too_fast_denies_with_429(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    settings.guest_min_retry_failures_threshold = 1
    settings.guest_min_retry_interval_seconds = 60
    settings.rate_limit_ip_max_attempts = 100
    settings.rate_limit_apartment_max_attempts = 100

    with Session(get_engine()) as session:
        _seed_access_code(session, apartment_id="apartment-01", code="123456")
        _seed_device(session, apartment_id="apartment-01", token="device-token-1")

    client = TestClient(app)
    first = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "000000"},
    )
    second = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-01", "code": "000001"},
    )

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["status"] == "denied"


def test_admin_can_upload_guest_background_and_guest_can_fetch_with_signed_url(
    tmp_path: Path,
) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-15", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    upload_response = client.post(
        "/api/admin/apartments/apartment-15/guest-background",
        headers={"X-Admin-Token": settings.admin_token},
        files={"file": ("bg.png", b"png-bytes", "image/png")},
    )
    assert upload_response.status_code == 200
    assert upload_response.json()["has_guest_background"] is True

    signed_url_response = client.get(
        "/api/guest/background-url",
        params={"apartment_id": "apartment-15"},
    )
    assert signed_url_response.status_code == 200
    signed_url = signed_url_response.json()["image_url"]
    assert isinstance(signed_url, str)
    assert "/api/guest/background/apartment-15" in signed_url

    image_response = client.get(signed_url)
    assert image_response.status_code == 200
    assert image_response.content == b"png-bytes"


def test_guest_background_rejects_invalid_signature(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-16", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    upload_response = client.post(
        "/api/admin/apartments/apartment-16/guest-background",
        headers={"X-Admin-Token": settings.admin_token},
        files={"file": ("bg.png", b"png-bytes", "image/png")},
    )
    assert upload_response.status_code == 200

    response = client.get(
        "/api/guest/background/apartment-16",
        params={"exp": int(datetime.now(UTC).timestamp()) + 120, "sig": "invalid"},
    )
    assert response.status_code == 404


def test_admin_endpoints_require_token(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    response = client.get("/api/admin/devices/status")

    assert response.status_code == 401


def test_admin_query_token_is_rejected_for_non_media_endpoints(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    response = client.get(
        "/api/admin/devices/status",
        params={"admin_token": settings.admin_token},
    )

    assert response.status_code == 401


def test_trusted_ip_cannot_access_admin_without_token(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    previous_allowlist = settings.trusted_ip_allowlist
    settings.trusted_ip_allowlist = "testclient"

    try:
        client = TestClient(app)
        response = client.get("/api/admin/devices/status")
        assert response.status_code == 401
    finally:
        settings.trusted_ip_allowlist = previous_allowlist


def test_admin_can_read_device_status(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        _seed_device(session, apartment_id="apartment-01", token="device-token-1")

    client = TestClient(app)
    response = client.get(
        "/api/admin/devices/status",
        headers={"X-Admin-Token": settings.admin_token},
    )

    assert response.status_code == 200
    assert isinstance(response.json(), list)
    assert len(response.json()) == 1


def test_admin_can_create_and_list_device(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-02", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    create_response = client.post(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-02", "device_name": "Lobby Door"},
    )

    assert create_response.status_code == 200
    payload = create_response.json()
    assert payload["apartment_id"] == "apartment-02"
    assert payload["device_name"] == "Lobby Door"
    assert isinstance(payload["raw_token"], str)
    assert len(payload["raw_token"]) > 20

    list_response = client.get(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
    )

    assert list_response.status_code == 200
    devices = list_response.json()
    assert len(devices) == 1
    assert devices[0]["apartment_id"] == "apartment-02"


def test_admin_can_rotate_token_and_old_token_stops_working(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    settings.long_poll_timeout_seconds = 0
    settings.long_poll_poll_interval_ms = 10

    client = TestClient(app)
    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-03", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    create_response = client.post(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-03", "device_name": "Back Door"},
    )
    assert create_response.status_code == 200
    created = create_response.json()
    device_id = created["id"]
    old_token = created["raw_token"]

    rotate_response = client.post(
        f"/api/admin/devices/{device_id}/rotate-token",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert rotate_response.status_code == 200
    new_token = rotate_response.json()["raw_token"]
    assert new_token != old_token

    old_auth = client.get(
        "/api/device/wait-command",
        headers={"Authorization": f"Bearer {old_token}"},
    )
    assert old_auth.status_code == 401

    new_auth = client.get(
        "/api/device/wait-command",
        headers={"Authorization": f"Bearer {new_token}"},
    )
    assert new_auth.status_code == 200
    assert new_auth.json()["command"] == "none"


def test_admin_can_delete_device(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-04", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    create_response = client.post(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-04", "device_name": "Garage"},
    )
    device_id = create_response.json()["id"]

    delete_response = client.delete(
        f"/api/admin/devices/{device_id}",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert delete_response.status_code == 204

    list_response = client.get(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_admin_can_update_device_fields(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_a_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-04", "timezone": "UTC"},
    )
    assert apartment_a_response.status_code == 201

    apartment_b_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-08", "timezone": "UTC"},
    )
    assert apartment_b_response.status_code == 201

    create_response = client.post(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-04", "device_name": "Garage"},
    )
    assert create_response.status_code == 200
    device_id = create_response.json()["id"]

    update_response = client.patch(
        f"/api/admin/devices/{device_id}",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-08", "device_name": "Main Gate"},
    )

    assert update_response.status_code == 200
    payload = update_response.json()
    assert payload["apartment_id"] == "apartment-08"
    assert payload["device_name"] == "Main Gate"
    assert payload["apartment_timezone"] == "UTC"


def test_admin_can_manage_apartment_timezone(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    create_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-05", "timezone": "UTC"},
    )
    assert create_response.status_code == 201

    get_response = client.get(
        "/api/admin/apartments/apartment-05",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert get_response.status_code == 200
    assert get_response.json()["apartment_id"] == "apartment-05"
    assert get_response.json()["timezone"] == "UTC"
    assert get_response.json()["has_guest_background"] is False

    update_response = client.put(
        "/api/admin/apartments/apartment-05/timezone",
        headers={"X-Admin-Token": settings.admin_token},
        json={"timezone": "Europe/Berlin"},
    )
    assert update_response.status_code == 200
    assert update_response.json()["apartment_id"] == "apartment-05"
    assert update_response.json()["timezone"] == "Europe/Berlin"
    assert update_response.json()["has_guest_background"] is False

    list_response = client.get(
        "/api/admin/apartments?apartment_id=apartment-05",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert list_response.status_code == 200
    assert list_response.json() == [
        {
            "apartment_id": "apartment-05",
            "timezone": "Europe/Berlin",
            "address_line1": None,
            "address_line2": None,
            "postal_code": None,
            "city": None,
            "country_code": None,
            "latitude": None,
            "longitude": None,
            "has_guest_background": False,
            "guest_background_image_id": None,
            "gallery_count": 0,
        }
    ]


def test_admin_can_update_apartment_metadata(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    create_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-meta", "timezone": "UTC"},
    )
    assert create_response.status_code == 201

    update_response = client.patch(
        "/api/admin/apartments/apartment-meta",
        headers={"X-Admin-Token": settings.admin_token},
        json={
            "address_line1": "Main Street 1",
            "postal_code": "10115",
            "city": "Berlin",
            "country_code": "de",
            "latitude": 52.53,
            "longitude": 13.38,
        },
    )

    assert update_response.status_code == 200
    payload = update_response.json()
    assert payload["address_line1"] == "Main Street 1"
    assert payload["postal_code"] == "10115"
    assert payload["city"] == "Berlin"
    assert payload["country_code"] == "DE"
    assert payload["latitude"] == 52.53
    assert payload["longitude"] == 13.38


def test_admin_can_manage_apartment_gallery_images(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    create_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-gallery", "timezone": "UTC"},
    )
    assert create_response.status_code == 201

    upload_response = client.post(
        "/api/admin/apartments/apartment-gallery/images",
        headers={"X-Admin-Token": settings.admin_token},
        files={"file": ("one.png", b"png-bytes", "image/png")},
    )
    assert upload_response.status_code == 201
    image_id = upload_response.json()["id"]

    list_response = client.get(
        "/api/admin/apartments/apartment-gallery/images",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1
    image_file_url = list_response.json()[0]["image_url"]

    media_query_response = client.get(
        image_file_url,
        params={"admin_token": settings.admin_token},
    )
    assert media_query_response.status_code == 401

    media_response = client.get(
        image_file_url,
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert media_response.status_code == 200
    assert media_response.content == b"png-bytes"
    assert media_response.headers["cache-control"] == "no-store"

    set_bg_response = client.post(
        f"/api/admin/apartments/apartment-gallery/images/{image_id}/set-guest-background",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert set_bg_response.status_code == 200
    assert set_bg_response.json()["guest_background_image_id"] == image_id

    guest_bg_url_response = client.get(
        "/api/guest/background-url",
        params={"apartment_id": "apartment-gallery"},
    )
    assert guest_bg_url_response.status_code == 200
    assert isinstance(guest_bg_url_response.json()["image_url"], str)


def test_admin_bulk_upload_ignores_existing_gallery_images(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    create_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-gallery-bulk", "timezone": "UTC"},
    )
    assert create_response.status_code == 201

    bulk_response = client.post(
        "/api/admin/apartments/apartment-gallery-bulk/images/bulk",
        headers={"X-Admin-Token": settings.admin_token},
        files=[
            ("files", ("one.png", b"same-bytes", "image/png")),
            ("files", ("two.png", b"different-bytes", "image/png")),
            ("files", ("one-copy.png", b"same-bytes", "image/png")),
        ],
    )

    assert bulk_response.status_code == 201
    payload = bulk_response.json()
    assert len(payload["uploaded"]) == 2
    assert len(payload["skipped_existing"]) == 1

    list_response = client.get(
        "/api/admin/apartments/apartment-gallery-bulk/images",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert list_response.status_code == 200
    assert len(list_response.json()) == 2


def test_admin_rejects_invalid_apartment_timezone(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    create_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-06", "timezone": "UTC"},
    )
    assert create_response.status_code == 201

    response = client.put(
        "/api/admin/apartments/apartment-06/timezone",
        headers={"X-Admin-Token": settings.admin_token},
        json={"timezone": "Not/A-Real-Timezone"},
    )

    assert response.status_code == 400


def test_single_use_access_code_cannot_be_used_twice(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)

    with Session(get_engine()) as session:
        access_code = AccessCode(
            apartment_id="apartment-one-use",
            code_hash=hash_access_code("apartment-one-use", "123456"),
            valid_from=_iso_now(-3600),
            valid_until=_iso_now(3600),
            max_uses=1,
            used_count=0,
            active=True,
        )
        session.add(access_code)
        session.commit()
        _seed_device(session, apartment_id="apartment-one-use", token="device-token-one-use")

    client = TestClient(app)

    first = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-one-use", "code": "123456"},
    )
    second = client.post(
        "/api/guest/open",
        json={"apartment_id": "apartment-one-use", "code": "123456"},
    )

    assert first.status_code == 200
    assert first.json()["status"] == "accepted"
    assert second.status_code == 200
    assert second.json()["status"] == "denied"


def test_admin_can_delete_apartment_without_dependencies(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    create_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-delete-ok", "timezone": "UTC"},
    )
    assert create_response.status_code == 201

    delete_response = client.delete(
        "/api/admin/apartments/apartment-delete-ok",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert delete_response.status_code == 204

    get_response = client.get(
        "/api/admin/apartments/apartment-delete-ok",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert get_response.status_code == 404


def test_admin_cannot_delete_apartment_with_device(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-delete-device", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    device_response = client.post(
        "/api/admin/devices",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-delete-device", "device_name": "Lobby"},
    )
    assert device_response.status_code == 200

    delete_response = client.delete(
        "/api/admin/apartments/apartment-delete-device",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert delete_response.status_code == 409


def test_admin_cannot_delete_apartment_with_access_code(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-delete-code", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    code_response = client.post(
        "/api/admin/access-codes",
        headers={"X-Admin-Token": settings.admin_token},
        json={
            "apartment_id": "apartment-delete-code",
            "code": "123456",
            "valid_from": "2026-01-15T10:00:00",
            "valid_until": "2026-01-15T12:00:00",
            "input_timezone": "UTC",
            "max_uses": 20,
        },
    )
    assert code_response.status_code == 201

    delete_response = client.delete(
        "/api/admin/apartments/apartment-delete-code",
        headers={"X-Admin-Token": settings.admin_token},
    )
    assert delete_response.status_code == 409


def test_admin_create_access_code_converts_naive_input_timezone_to_utc(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-07", "timezone": "Europe/Berlin"},
    )
    assert apartment_response.status_code == 201

    response = client.post(
        "/api/admin/access-codes",
        headers={"X-Admin-Token": settings.admin_token},
        json={
            "apartment_id": "apartment-07",
            "code": "123456",
            "valid_from": "2026-01-15T10:00:00",
            "valid_until": "2026-01-15T12:00:00",
            "input_timezone": "Europe/Berlin",
            "max_uses": 20,
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["apartment_timezone"] == "Europe/Berlin"

    with Session(get_engine()) as session:
        access_code = session.exec(
            select(AccessCode).where(AccessCode.apartment_id == "apartment-07")
        ).first()
        assert access_code is not None
        assert access_code.valid_from.hour == 9
        assert access_code.valid_until.hour == 11


def test_admin_create_access_code_requires_existing_apartment(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    response = client.post(
        "/api/admin/access-codes",
        headers={"X-Admin-Token": settings.admin_token},
        json={
            "apartment_id": "missing-apartment",
            "code": "123456",
            "valid_from": "2026-01-15T10:00:00",
            "valid_until": "2026-01-15T12:00:00",
            "input_timezone": "UTC",
            "max_uses": 20,
        },
    )

    assert response.status_code == 404


def test_admin_create_access_code_rejects_non_numeric_code(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    apartment_response = client.post(
        "/api/admin/apartments",
        headers={"X-Admin-Token": settings.admin_token},
        json={"apartment_id": "apartment-11", "timezone": "UTC"},
    )
    assert apartment_response.status_code == 201

    response = client.post(
        "/api/admin/access-codes",
        headers={"X-Admin-Token": settings.admin_token},
        json={
            "apartment_id": "apartment-11",
            "code": "12AB34",
            "valid_from": "2026-01-15T10:00:00",
            "valid_until": "2026-01-15T12:00:00",
            "input_timezone": "UTC",
            "max_uses": 20,
        },
    )

    assert response.status_code == 422


def test_admin_get_missing_apartment_returns_not_found(tmp_path: Path) -> None:
    _prepare_test_db(tmp_path)
    client = TestClient(app)

    response = client.get(
        "/api/admin/apartments/missing-apartment",
        headers={"X-Admin-Token": settings.admin_token},
    )

    assert response.status_code == 404


def test_pickup_cutoff_and_single_claim(tmp_path: Path, monkeypatch) -> None:
    from flatmanager_api.routes import deps

    _prepare_test_db(tmp_path)
    now = datetime.now(UTC)
    monkeypatch.setattr(deps, "utc_now", lambda: now)
    with Session(get_engine()) as db:
        db.add(DoorCommand(id=1, device_id=1, apartment_id="Luna", expires_at=now))
        db.add(
            DoorCommand(
                id=2, device_id=1, apartment_id="Luna", expires_at=now + timedelta(seconds=1)
            )
        )
        db.commit()
        assert deps.try_claim_command(db, command_id=1, device_id=1) is None
        assert db.get(DoorCommand, 1).ack_deadline is None
        assert deps.try_claim_command(db, command_id=2, device_id=1) is not None
        assert deps.try_claim_command(db, command_id=2, device_id=1) is None
