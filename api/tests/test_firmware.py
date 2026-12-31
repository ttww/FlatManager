import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from sqlmodel import Session

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.models import Device, DoorCommand
from flatmanager_api.routes import firmware
from flatmanager_api.security import hash_device_token
from flatmanager_api.settings import settings


@pytest.fixture
def ota(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setattr(settings, "firmware_dir", str(tmp_path / "firmware"))
    reset_engine_cache()
    init_db()
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    monkeypatch.setattr(firmware, "PUBLIC_KEY", public)
    with Session(get_engine()) as session:
        device = Device(
            apartment_id="test",
            device_name="Test",
            device_token_hash=hash_device_token("test-device"),
        )
        session.add(device)
        session.commit()
        session.refresh(device)
        device_id = device.id
    from flatmanager_api.main import app

    client = TestClient(app)
    meta = {
        "version": "1.1.0",
        "build_id": "new-build",
        "target": "esp32_c6_test",
        "config_id": hashlib.sha256(b"test-device").hexdigest(),
    }
    image = (
        b"\xe9FMOTA_META_BEGIN\x00FMOTA_META_END\x00"
        + b"FMOTA_META_BEGIN"
        + json.dumps(meta).encode()
        + b"FMOTA_META_END"
    )
    signature = key.sign(image, padding.PKCS1v15(), hashes.SHA256())
    admin = {"X-Admin-Token": settings.admin_token}
    device = {"Authorization": "Bearer test-device"}
    report = {**meta, "version": "1.0.0", "build_id": "old-build"}
    yield client, device_id, admin, device, report, image, signature
    reset_engine_cache()


def upload(client, admin, image, signature):
    return client.post(
        "/api/admin/firmware",
        headers=admin,
        files={"file": ("firmware.bin", image), "signature": ("firmware.bin.sig", signature)},
    )


def test_firmware_reports_last_wifi_ssid_and_accepts_older_firmware(ota):
    client, _, admin, device, report, _, _ = ota
    endpoint = "/api/device/firmware"

    assert client.post(endpoint, json={**report, "wifi_ssid": "First Wi-Fi"}).status_code == 401
    response = client.post(endpoint, headers=device, json={**report, "wifi_ssid": "First Wi-Fi"})
    assert response.status_code == 200
    assert client.get("/api/admin/devices", headers=admin).json()[0]["wifi_ssid"] == "First Wi-Fi"

    response = client.post(endpoint, headers=device, json={**report, "wifi_ssid": "Second Wi-Fi"})
    assert response.status_code == 200
    assert client.get("/api/admin/devices", headers=admin).json()[0]["wifi_ssid"] == "Second Wi-Fi"
    response = client.post(endpoint, headers=device, json={**report, "wifi_ssid": "x" * 33})
    assert response.status_code == 422
    assert client.get("/api/admin/devices", headers=admin).json()[0]["wifi_ssid"] == "Second Wi-Fi"

    assert client.post(endpoint, headers=device, json=report).status_code == 200
    assert client.get("/api/admin/devices", headers=admin).json()[0]["wifi_ssid"] is None


def test_signed_ota_lifecycle_and_authorization(ota):
    client, device_id, admin, device, report, image, signature = ota
    assert client.get("/api/admin/firmware").status_code == 401
    assert upload(client, {}, image, signature).status_code == 401
    assert upload(client, admin, image + b"tampered", signature).status_code == 400
    uploaded = upload(client, admin, image, signature)
    assert uploaded.status_code == 200, uploaded.text
    release = uploaded.json()
    release_id = release["id"]
    install = f"/api/admin/devices/{device_id}/firmware/{release_id}"
    download = f"/api/device/firmware/{release_id}/binary"
    assert client.post(install, headers=admin).status_code == 409
    assert client.post("/api/device/firmware", headers=device, json=report).json() == {
        "update": None
    }
    assert client.get(download, headers=device).status_code == 404
    assert client.post(install, headers=admin).status_code == 200
    assert client.post(install, headers=admin).status_code == 409
    response = client.post("/api/device/firmware", headers=device, json=report)
    assert response.json()["update"]["sha256"] == hashlib.sha256(image).hexdigest()
    assert client.get(download).status_code == 401
    assert client.get(download, headers=device).content == image
    for state in ["downloading", "rebooting"]:
        client.post(
            "/api/device/firmware",
            headers=device,
            json={**report, "release_id": release_id, "status": state},
        )
        with Session(get_engine()) as session:
            assert session.get(Device, device_id).update_status == state
    client.post(
        "/api/device/firmware",
        headers=device,
        json={**report, "build_id": "new-build", "version": "1.1.0"},
    )
    summary = client.get("/api/admin/devices", headers=admin).json()[0]
    assert summary["firmware_version"] == "1.1.0"
    assert summary["update_status"] == "succeeded"
    assert client.get(download, headers=device).status_code == 404


def test_wrong_device_and_failed_updates_are_not_retried(ota):
    client, device_id, admin, device, report, image, signature = ota
    release_id = upload(client, admin, image, signature).json()["id"]
    endpoint = "/api/device/firmware"
    install = f"/api/admin/devices/{device_id}/firmware/{release_id}"
    client.post(endpoint, headers=device, json={**report, "target": "lolin_s2_mini"})
    assert client.post(install, headers=admin).status_code == 409
    client.post(endpoint, headers=device, json={**report, "config_id": "0" * 64})
    assert client.post(install, headers=admin).status_code == 409
    client.post(endpoint, headers=device, json=report)
    assert client.post(install, headers=admin).status_code == 200
    client.post(
        endpoint,
        headers=device,
        json={**report, "status": "failed", "release_id": release_id, "error": "Invalid signature"},
    )
    assert client.post(endpoint, headers=device, json=report).json()["update"] is None
    summary = client.get("/api/admin/devices", headers=admin).json()[0]
    assert summary["update_status"] == "failed"
    assert summary["update_error"] == "Invalid signature"


def test_restart_without_activation_is_failure_and_pending_door_blocks_update(ota):
    client, device_id, admin, device, report, image, signature = ota
    release_id = upload(client, admin, image, signature).json()["id"]
    client.post("/api/device/firmware", headers=device, json=report)
    install = f"/api/admin/devices/{device_id}/firmware/{release_id}"
    with Session(get_engine()) as session:
        command = DoorCommand(
            device_id=device_id,
            apartment_id="test",
            command="open",
            status="pending",
            duration_ms=1000,
            expires_at=datetime.now(UTC) + timedelta(seconds=30),
        )
        session.add(command)
        session.commit()
    assert client.post(install, headers=admin).status_code == 409
    with Session(get_engine()) as session:
        command = session.get(DoorCommand, 1)
        command.status = "delivered"
        command.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        command.ack_deadline = datetime.now(UTC) + timedelta(seconds=5)
        session.commit()
    assert client.post(install, headers=admin).status_code == 409
    with Session(get_engine()) as session:
        session.delete(session.get(DoorCommand, 1))
        session.commit()
    assert client.post(install, headers=admin).status_code == 200
    client.post(
        "/api/device/firmware",
        headers=device,
        json={**report, "status": "downloading", "release_id": release_id},
    )
    client.post("/api/device/firmware", headers=device, json=report)
    with Session(get_engine()) as session:
        assert session.get(Device, device_id).update_status == "failed"


def test_queued_update_can_be_cancelled(ota):
    client, device_id, admin, device, report, image, signature = ota
    release_id = upload(client, admin, image, signature).json()["id"]
    client.post("/api/device/firmware", headers=device, json=report)
    client.post(f"/api/admin/devices/{device_id}/firmware/{release_id}", headers=admin)
    response = client.delete(f"/api/admin/devices/{device_id}/firmware", headers=admin)
    assert response.status_code == 200
    assert client.post("/api/device/firmware", headers=device, json=report).json()["update"] is None
    summary = client.get("/api/admin/devices", headers=admin).json()[0]
    assert summary["update_status"] == "cancelled"


@pytest.mark.parametrize("application_type", ["door-opener", "controller", "wifi-watcher"])
def test_application_type_and_local_ip_reporting(ota, application_type):
    client, _, admin, device, report, _, _ = ota
    endpoint = "/api/device/firmware"
    payload = {**report, "application_type": application_type, "wifi_ip": "192.168.0.129"}
    assert client.post(endpoint, json=payload).status_code == 401
    assert client.post(endpoint, headers=device, json=payload).status_code == 200
    summary = client.get("/api/admin/devices", headers=admin).json()[0]
    assert summary["application_type"] == application_type
    assert summary["wifi_ip"] == "192.168.0.129"
    assert summary["last_ip"] is None

    for invalid in [{"wifi_ip": "not-an-ip"}, {"application_type": "unknown-app"}]:
        assert client.post(endpoint, headers=device, json={**payload, **invalid}).status_code == 422
    summary = client.get("/api/admin/devices", headers=admin).json()[0]
    assert summary["wifi_ip"] == "192.168.0.129"
    assert summary["application_type"] == application_type

    assert (
        client.post(
            endpoint, headers=device, json={**payload, "wifi_ip": "192.168.1.50"}
        ).status_code
        == 200
    )
    assert client.get("/api/admin/devices", headers=admin).json()[0]["wifi_ip"] == "192.168.1.50"
    assert client.post(endpoint, headers=device, json=report).status_code == 200
    summary = client.get("/api/admin/devices", headers=admin).json()[0]
    assert summary["application_type"] is None
    assert summary["wifi_ip"] is None


def test_device_health_snapshot_and_legacy_firmware(ota):
    client, _, admin, device, report, _, _ = ota
    endpoint = "/api/device/firmware"
    health = {
        "uptime_s": 5012345,
        "reset_reason": "Task watchdog",
        "restart_count": 8,
        "free_heap": 120000,
        "min_free_heap": 53000,
        "rssi_dbm": -63,
        "watchdog_active": True,
    }
    payload = {**report, "diagnostics": health}
    assert client.post(endpoint, headers=device, json=payload).status_code == 200
    invalid = {**report, "diagnostics": {**health, "uptime_s": -1}}
    assert client.post(endpoint, headers=device, json=invalid).status_code == 422
    row = client.get("/api/admin/devices", headers=admin).json()[0]
    assert row["diagnostics"] == health
    boot = datetime.fromisoformat(row["last_boot_at"])
    seen = datetime.fromisoformat(row["firmware_seen_at"])
    assert seen - boot == timedelta(seconds=health["uptime_s"])
    assert client.post(endpoint, headers=device, json=report).status_code == 200
    row = client.get("/api/admin/devices", headers=admin).json()[0]
    assert row["diagnostics"] is None and row["last_boot_at"] is None
