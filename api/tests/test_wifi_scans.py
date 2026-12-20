import copy

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.models import Device, WifiScan
from flatmanager_api.routes import wifi_scans
from flatmanager_api.security import hash_device_token
from flatmanager_api.settings import settings


@pytest.fixture
def scanner(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'scans.db'}")
    reset_engine_cache()
    init_db()
    with Session(get_engine()) as session:
        for token, app in [
            ("watcher", "wifi-watcher"),
            ("other", "wifi-watcher"),
            ("door", "door-opener"),
        ]:
            session.add(
                Device(
                    apartment_id=token,
                    device_name=token,
                    device_token_hash=hash_device_token(token),
                    application_type=app,
                )
            )
        session.commit()
    from flatmanager_api.main import app

    with TestClient(app) as client:
        yield client
    reset_engine_cache()


def report(scan_id=1):
    return {
        "boot_id": "a" * 32,
        "scan_id": scan_id,
        "local_ip": "192.168.0.129",
        "subnet_mask": "255.255.255.0",
        "gateway": "192.168.0.1",
        "wifi_ssid": "Test LAN",
        "complete": True,
        "probed": 253,
        "probe_errors": 0,
        "duration_ms": 41000,
        "hosts": [
            {"ip": "192.168.0.149", "mac": None, "dns_name": "roomba.fritz.box", "evidence": "icmp"}
        ],
    }


def post(client, payload, token="watcher"):
    return client.post(
        "/api/device/wifi-scans", headers={"Authorization": f"Bearer {token}"}, json=payload
    )


def history(client, device_id=1):
    return client.get(
        f"/api/admin/devices/{device_id}/wifi-scans",
        headers={"X-Admin-Token": settings.admin_token},
    )


def test_authentication_scope_and_idempotent_snapshots(scanner):
    client = scanner
    payload = report()
    assert client.post("/api/device/wifi-scans", json=payload).status_code == 401
    assert post(client, payload, "invalid").status_code == 401
    assert post(client, payload, "door").status_code == 403
    assert client.get("/api/admin/devices/1/wifi-scans").status_code == 401
    assert (
        client.get(
            "/api/admin/devices/1/wifi-scans", headers={"Authorization": "Bearer watcher"}
        ).status_code
        == 401
    )
    first = post(client, payload)
    assert first.status_code == 200, first.text
    assert post(client, payload).json() == first.json()
    assert len(history(client).json()) == 1
    saved = history(client).json()[0]
    assert saved["received_at"]
    assert saved["report"]["hosts"][0]["dns_name"] == "roomba.fritz.box"
    assert post(client, {**payload, "duration_ms": 42000}).status_code == 409
    assert post(client, {**payload, "device_id": 2}).status_code == 422
    assert history(client, 2).json() == []
    assert history(client, 999).status_code == 404


@pytest.mark.parametrize(
    "patch",
    [
        {"subnet_mask": "255.0.255.0"},
        {"subnet_mask": "255.255.0.0"},
        {"probed": 20},
        {"probe_errors": 1},
        {"truncated": True},
        {"gateway": "10.0.0.1"},
        {"local_ip": "192.168.0.0"},
        {"hosts": [{"ip": "10.0.0.1", "evidence": "icmp"}]},
        {"hosts": [{"ip": "192.168.0.255", "evidence": "icmp"}]},
        {"hosts": [{"ip": "192.168.0.129", "evidence": "icmp"}]},
        {"hosts": [{"ip": "192.168.0.3", "evidence": "invented"}]},
        {"hosts": [{"ip": "192.168.0.3", "evidence": "icmp", "dns_name": "bad\nname"}]},
        {"hosts": [{"ip": "192.168.0.3", "evidence": "icmp"}] * 2},
        {"hosts": [{"ip": "192.168.0.3", "evidence": "icmp"}] * 257},
    ],
)
def test_invalid_or_misleading_reports_are_rejected(scanner, patch):
    response = post(scanner, {**report(), **patch})
    assert response.status_code == 422, response.text
    assert history(scanner).json() == []


def test_partial_empty_cache_only_and_network_changes_are_preserved(scanner):
    payload = report()
    payload.update(complete=False, probed=10, probe_errors=1)
    payload["hosts"][0]["evidence"] = "arp_cache_only"
    assert post(scanner, payload).status_code == 200
    saved = history(scanner).json()[0]["report"]
    assert not saved["complete"]
    assert saved["hosts"][0]["evidence"] == "arp_cache_only"
    second = report(2)
    second.update(wifi_ssid="Luna-Intern", hosts=[])
    assert post(scanner, second).status_code == 200
    rows = history(scanner).json()
    assert rows[0]["report"]["hosts"] == []
    assert rows[0]["report"]["wifi_ssid"] != rows[1]["report"]["wifi_ssid"]


def test_storage_limits_isolation_and_boot_identity(scanner, monkeypatch):
    monkeypatch.setattr(wifi_scans, "RETAIN_SCANS", 3)
    assert post(scanner, report(), "other").status_code == 200
    for i in range(1, 6):
        assert post(scanner, report(i)).status_code == 200
    assert [r["report"]["scan_id"] for r in history(scanner).json()] == [5, 4, 3]
    assert len(history(scanner, 2).json()) == 1
    reboot = copy.deepcopy(report())
    reboot["boot_id"] = "b" * 32
    assert post(scanner, reboot).status_code == 200
    assert history(scanner).json()[0]["report"]["boot_id"] == "b" * 32
    oversized = scanner.post(
        "/api/device/wifi-scans",
        content=b"x" * (64 * 1024 + 1),
        headers={"Authorization": "Bearer watcher"},
    )
    assert oversized.status_code == 413
    assert len(history(scanner).json()) == 3


def test_deleting_device_removes_its_snapshots(scanner):
    assert post(scanner, report()).status_code == 200
    response = scanner.delete(
        "/api/admin/devices/1", headers={"X-Admin-Token": settings.admin_token}
    )
    assert response.status_code == 204
    assert history(scanner).status_code == 404
    with Session(get_engine()) as session:
        assert session.exec(select(WifiScan).where(WifiScan.device_id == 1)).all() == []
