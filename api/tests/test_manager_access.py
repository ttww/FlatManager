from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.main import app
from flatmanager_api.models import Device, DoorCommand, Manager, ManagerAudit
from flatmanager_api.security import hash_device_token
from flatmanager_api.settings import settings


def test_manager_door_matches_open_target_and_rejects_stale_selection(tmp_path):
    settings.database_url = f"sqlite:///{tmp_path / 'door.db'}"
    reset_engine_cache()
    init_db()
    client = TestClient(app, base_url="https://testserver")
    admin = {"X-Admin-Token": settings.admin_token}
    for apartment in ("flat-a", "flat-b"):
        assert client.post(
            "/api/admin/apartments", headers=admin, json={"apartment_id": apartment}
        ).status_code == 201
    manager = client.post(
        "/api/admin/managers",
        headers=admin,
        json={
            "name": "Manager",
            "apartment_id": "flat-a",
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    ).json()
    auth = {"Authorization": f"Bearer {manager['raw_key']}"}
    assert client.get("/api/manager/me", headers=auth).json()["door"] is None
    assert client.post("/api/manager/open", headers=auth).status_code == 404

    with Session(get_engine()) as session:
        other = Device(
            apartment_id="flat-b", device_name="Other", device_token_hash=hash_device_token("other")
        )
        first = Device(
            apartment_id="flat-a",
            device_name="Front Door",
            device_token_hash=hash_device_token("first"),
        )
        second = Device(
            apartment_id="flat-a",
            device_name="Back Door",
            device_token_hash=hash_device_token("second"),
        )
        session.add_all([other, first, second])
        session.commit()
        session.refresh(first)
        session.refresh(second)
        first_id, second_id = first.id, second.id
    assert client.get("/api/manager/me", headers=auth).json()["door"] == {
        "id": first_id,
        "name": "Front Door",
    }
    response = client.post(
        "/api/admin/commands/manual-open", headers=admin, json={"apartment_id": "flat-a"}
    )
    assert response.status_code == 200
    assert response.json()["device_id"] == first_id
    assert client.delete("/api/admin/commands", headers=admin).status_code == 204
    with Session(get_engine()) as session:
        selected = session.get(Device, first_id)
        assert selected is not None
        session.delete(selected)
        session.commit()
    response = client.post(
        "/api/manager/open", headers=auth, json={"expected_device_id": first_id}
    )
    assert response.status_code == 409
    with Session(get_engine()) as session:
        assert session.exec(select(DoorCommand)).all() == []
    response = client.post(
        "/api/manager/open", headers=auth, json={"expected_device_id": second_id}
    )
    assert response.status_code == 200
    assert response.json()["device_id"] == second_id


def test_admin_manager_portal_url_requires_admin_auth(tmp_path, monkeypatch):
    settings.database_url = f"sqlite:///{tmp_path / 'portal.db'}"
    monkeypatch.setattr(settings, "manager_ui_origin", "https://manager.example.com")
    reset_engine_cache()
    init_db()
    client = TestClient(app)
    assert client.get("/api/admin/manager-portal").status_code == 401
    response = client.get(
        "/api/admin/manager-portal", headers={"X-Admin-Token": settings.admin_token}
    )
    assert response.json() == {"url": "https://manager.example.com/manager/"}
    monkeypatch.setattr(settings, "manager_ui_origin", "")
    assert client.get(
        "/api/admin/manager-portal", headers={"X-Admin-Token": settings.admin_token}
    ).json() == {"url": None}


def test_manager_isolation_and_key_lifecycle(tmp_path):
    settings.database_url = f"sqlite:///{tmp_path / 'manager.db'}"
    reset_engine_cache()
    init_db()
    client = TestClient(app, base_url="https://testserver")
    admin = {"X-Admin-Token": settings.admin_token}
    for apartment in ("flat-a", "flat-b"):
        assert (
            client.post(
                "/api/admin/apartments", headers=admin, json={"apartment_id": apartment}
            ).status_code
            == 201
        )
    expiry = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    created = client.post(
        "/api/admin/managers",
        headers=admin,
        json={"name": "Manager", "apartment_id": "flat-a", "expires_at": expiry},
    )
    assert created.status_code == 201
    manager = created.json()
    key = manager["raw_key"]
    bearer = {"Authorization": f"Bearer {key}"}
    assert "raw_key" not in client.get("/api/admin/managers", headers=admin).json()[0]
    assert client.get("/api/admin/apartments", headers=bearer).status_code == 401
    assert client.get("/api/manager/me", headers=bearer).json()["apartment_id"] == "flat-a"

    code = {
        "code": "123456",
        "valid_from": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        "valid_until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "max_uses": 10,
    }
    other = client.post(
        "/api/admin/access-codes",
        headers=admin,
        json={**code, "apartment_id": "flat-b"},
    ).json()
    own = client.post("/api/manager/access-codes", headers=bearer, json=code)
    assert own.status_code == 201
    assert [
        row["id"] for row in client.get("/api/manager/access-codes", headers=bearer).json()
    ] == [own.json()["id"]]
    assert (
        client.post(
            f"/api/manager/access-codes/{other['id']}/deactivate", headers=bearer
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/manager/access-codes/{other['id']}", headers=bearer, json={"active": False}
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/manager/access-codes/{other['id']}", headers=bearer).status_code == 404
    )
    own_id = own.json()["id"]
    replaced = client.patch(
        f"/api/manager/access-codes/{own_id}", headers=bearer, json={"code": "001234"}
    )
    assert replaced.status_code == 200
    assert "code" not in replaced.json() and "code_hash" not in replaced.json()
    assert client.post(
        "/api/manager/access-codes", headers=bearer, json={**code, "code": "001234"}
    ).status_code == 409
    assert (
        client.patch(
            f"/api/manager/access-codes/{own_id}", headers=bearer, json={"max_uses": 5}
        ).status_code
        == 200
    )
    assert (
        client.post(f"/api/manager/access-codes/{own_id}/deactivate", headers=bearer).status_code
        == 200
    )
    assert client.delete(f"/api/manager/access-codes/{own_id}", headers=bearer).status_code == 204
    assert (
        client.post(
            "/api/manager/access-codes",
            headers=bearer,
            json={**code, "valid_from": code["valid_until"], "valid_until": code["valid_from"]},
        ).status_code
        == 422
    )

    disabled = client.patch(
        f"/api/admin/managers/{manager['id']}", headers=admin, json={"enabled": False}
    )
    assert disabled.status_code == 200
    assert client.get("/api/manager/me", headers=bearer).status_code == 401
    assert (
        client.patch(
            f"/api/admin/managers/{manager['id']}", headers=admin, json={"enabled": True}
        ).status_code
        == 200
    )
    rotated = client.post(f"/api/admin/managers/{manager['id']}/recreate-key", headers=admin)
    assert rotated.status_code == 200
    assert client.get("/api/manager/me", headers=bearer).status_code == 401
    new_bearer = {"Authorization": f"Bearer {rotated.json()['raw_key']}"}
    assert client.get("/api/manager/me", headers=new_bearer).status_code == 200
    audit = client.get(f"/api/admin/managers/{manager['id']}/audit", headers=admin).json()
    assert any(event["action"] == "code_created" for event in audit)
    first = client.get(f"/api/admin/managers/{manager['id']}/audit?limit=1", headers=admin).json()
    second = client.get(
        f"/api/admin/managers/{manager['id']}/audit?limit=1&before={first[0]['id']}",
        headers=admin,
    ).json()
    assert first[0]["id"] > second[0]["id"]
    with Session(get_engine()) as session:
        assert session.exec(select(Manager)).one().key_hash not in (key, rotated.json()["raw_key"])
        session.add(
            Device(
                apartment_id="flat-a",
                device_name="Door",
                device_token_hash=hash_device_token("device-test"),
            )
        )
        session.commit()
    opened = client.post("/api/manager/open", headers=new_bearer)
    assert opened.status_code == 200
    assert (
        client.get(
            f"/api/manager/commands/{opened.json()['command_id']}", headers=new_bearer
        ).json()["status"]
        == "pending"
    )
    events = client.get(f"/api/admin/managers/{manager['id']}/audit", headers=admin).json()
    open_event = next(event for event in events if event["action"] == "open_requested")
    assert open_event["resource_id"] == opened.json()["command_id"]
    assert open_event["command_status"] == "pending"
    assert (
        client.post(
            "/api/device/command-result",
            headers={"Authorization": "Bearer device-test"},
            json={"command_id": opened.json()["command_id"], "status": "done"},
        ).status_code
        == 200
    )
    assert client.delete("/api/admin/commands", headers=admin).status_code == 204
    reopened = client.post("/api/manager/open", headers=new_bearer)
    assert reopened.status_code == 200
    assert reopened.json()["command_id"] == opened.json()["command_id"]
    events = client.get(f"/api/admin/managers/{manager['id']}/audit", headers=admin).json()
    assert (
        next(event for event in events if event["id"] == open_event["id"])["command_status"]
        == "done"
    )
    assert client.delete("/api/admin/commands", headers=admin).status_code == 204
    events = client.get(f"/api/admin/managers/{manager['id']}/audit", headers=admin).json()
    assert (
        next(event for event in events if event["id"] == open_event["id"])["command_status"]
        == "done"
    )
    assert client.delete(f"/api/admin/managers/{manager['id']}", headers=admin).status_code == 204
    assert client.get("/api/manager/me", headers=new_bearer).status_code == 401
    assert (
        client.get(f"/api/admin/managers/{manager['id']}/audit", headers=admin).status_code == 200
    )
    with Session(get_engine()) as session:
        assert session.exec(select(ManagerAudit).where(ManagerAudit.id == open_event["id"])).one()


def test_browser_session_requires_origin_and_is_revoked(tmp_path, monkeypatch):
    settings.database_url = f"sqlite:///{tmp_path / 'session.db'}"
    monkeypatch.setattr(settings, "manager_ui_origin", "https://testserver")
    reset_engine_cache()
    init_db()
    client = TestClient(app, base_url="https://testserver")
    admin = {"X-Admin-Token": settings.admin_token}
    client.post("/api/admin/apartments", headers=admin, json={"apartment_id": "flat"})
    created = client.post(
        "/api/admin/managers",
        headers=admin,
        json={
            "name": "Manager",
            "apartment_id": "flat",
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    ).json()
    browser = {"Origin": settings.manager_ui_origin, "X-Manager-Request": "1"}
    assert (
        client.post(
            "/api/manager/login", headers=browser, json={"key": created["raw_key"]}
        ).status_code
        == 200
    )
    assert client.get("/api/manager/me", headers=browser).status_code == 200
    assert client.get("/api/manager/me").status_code == 403
    assert client.post("/api/manager/open").status_code == 403
    assert (
        client.post(
            "/api/manager/open",
            headers={"Origin": "https://evil.example", "X-Manager-Request": "1"},
        ).status_code
        == 403
    )
    client.patch(f"/api/admin/managers/{created['id']}", headers=admin, json={"enabled": False})
    assert client.get("/api/manager/me", headers=browser).status_code == 401
    client.patch(f"/api/admin/managers/{created['id']}", headers=admin, json={"enabled": True})
    assert client.get("/api/manager/me", headers=browser).status_code == 401
    assert (
        client.post(
            "/api/manager/login", headers=browser, json={"key": created["raw_key"]}
        ).status_code
        == 200
    )
    replacement = client.post(
        f"/api/admin/managers/{created['id']}/recreate-key", headers=admin
    ).json()
    assert client.get("/api/manager/me", headers=browser).status_code == 401
    assert (
        client.post(
            "/api/manager/login", headers=browser, json={"key": replacement["raw_key"]}
        ).status_code
        == 200
    )
    assert client.post("/api/manager/logout", headers=browser).status_code == 200
    assert client.get("/api/manager/me", headers=browser).status_code == 401


def test_expiry_renewal_and_rate_limit(tmp_path):
    settings.database_url = f"sqlite:///{tmp_path / 'expiry.db'}"
    reset_engine_cache()
    init_db()
    client = TestClient(app, base_url="https://testserver")
    admin = {"X-Admin-Token": settings.admin_token}
    client.post("/api/admin/apartments", headers=admin, json={"apartment_id": "flat"})
    created = client.post(
        "/api/admin/managers",
        headers=admin,
        json={
            "name": "Manager",
            "apartment_id": "flat",
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    ).json()
    auth = {"Authorization": f"Bearer {created['raw_key']}"}
    with Session(get_engine()) as session:
        row = session.get(Manager, created["id"])
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(row)
        session.commit()
    assert client.get("/api/manager/me", headers=auth).status_code == 401
    renewed = client.patch(
        f"/api/admin/managers/{created['id']}",
        headers=admin,
        json={
            "expires_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
        },
    )
    assert renewed.status_code == 200
    assert client.get("/api/manager/me", headers=auth).status_code == 200
    assert (
        client.patch(
            f"/api/admin/managers/{created['id']}",
            headers=admin,
            json={"expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
        ).status_code
        == 422
    )
    bad = {"Authorization": "Bearer wrong"}
    for _ in range(19):
        assert client.get("/api/manager/me", headers=bad).status_code == 401
    assert client.get("/api/manager/me", headers=bad).status_code == 429
