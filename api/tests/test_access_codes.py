from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.main import app
from flatmanager_api.models import AccessCode
from flatmanager_api.routes.guest import find_guest_code
from flatmanager_api.settings import settings


def test_replace_code_keeps_booking_and_usage_and_checks_final_window(tmp_path):
    settings.database_url = f"sqlite:///{tmp_path / 'codes.db'}"
    reset_engine_cache()
    init_db()
    client = TestClient(app)
    admin = {"X-Admin-Token": settings.admin_token}
    apartment = "flat"
    assert (
        client.post(
            "/api/admin/apartments", headers=admin, json={"apartment_id": apartment}
        ).status_code
        == 201
    )
    now = datetime.now(UTC)
    booking = {
        "apartment_id": apartment,
        "valid_from": (now - timedelta(hours=1)).isoformat(),
        "valid_until": (now + timedelta(hours=1)).isoformat(),
        "booking_reference": "booking-1",
        "guest_name": "Guest",
        "max_uses": 8,
    }
    path = "/api/admin/access-codes"
    created = client.post(path, headers=admin, json={**booking, "code": "123456"}).json()
    code_id = created["id"]
    url = f"{path}/{code_id}"
    with Session(get_engine()) as session:
        record = session.get(AccessCode, code_id)
        record.used_count = 2
        session.commit()

    assert client.post(path, headers=admin, json={**booking, "code": "6789"}).status_code == 201
    for code, status in [("abc1", 422), ("123", 422), ("43214321", 409), ("6789", 409)]:
        response = client.patch(url, headers=admin, json={"code": code, "guest_name": "Changed"})
        assert response.status_code == status
    assert (
        client.patch(url, headers=admin, json={"valid_until": booking["valid_from"]}).status_code
        == 422
    )
    with Session(get_engine()) as session:
        assert find_guest_code(session, apartment, "123456", now).id == code_id

    updated = client.patch(url, headers=admin, json={"code": "001234"})
    assert updated.status_code == 200
    assert updated.json()["used_count"] == 2
    assert "code" not in updated.json() and "code_hash" not in updated.json()
    for field in ("id", "active", "created_at", *booking):
        assert updated.json()[field] == created[field]

    assert client.patch(url, headers=admin, json={"guest_name": "New guest"}).status_code == 200
    with Session(get_engine()) as session:
        assert find_guest_code(session, apartment, "123456", now) is None
        assert find_guest_code(session, apartment, "001234", now).id == code_id

    later = {
        "code": "6789",
        "valid_from": (now + timedelta(hours=2)).isoformat(),
        "valid_until": (now + timedelta(hours=3)).isoformat(),
    }
    assert client.patch(url, headers=admin, json=later).status_code == 200
