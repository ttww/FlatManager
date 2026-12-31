import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.main import app
from flatmanager_api.models import Device, DeviceOutage, DeviceRun
from flatmanager_api.routes import device_agent, firmware, uptime
from flatmanager_api.security import hash_device_token
from flatmanager_api.settings import settings

URL = "/api/admin/devices/1/uptime"
AUTH = {"Authorization": "Bearer door"}
START = datetime(2026, 12, 31, 16, 16, tzinfo=UTC)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path}/uptime.db")
    monkeypatch.setattr(settings, "long_poll_timeout_seconds", 0)
    monkeypatch.setattr(settings, "device_online_threshold_seconds", 90)
    reset_engine_cache()
    init_db()
    with Session(get_engine()) as session:
        for token in ("door", "other"):
            session.add(
                Device(
                    apartment_id="test",
                    device_name=token,
                    device_token_hash=hash_device_token(token),
                )
            )
        session.commit()
    yield TestClient(app)
    reset_engine_cache()


def report(client, seconds, count, reason="Power on"):
    payload = {
        "version": "0.3.1",
        "build_id": "test",
        "target": "s2",
        "config_id": hashlib.sha256(b"door").hexdigest(),
    }
    if seconds is not None:
        payload["diagnostics"] = {
            "uptime_s": seconds,
            "restart_count": count,
            "reset_reason": reason,
            "rssi_dbm": -63,
            "free_heap": 85000,
            "min_free_heap": 54000,
            "watchdog_active": True,
        }
    response = client.post("/api/device/firmware", headers=AUTH, json=payload)
    assert response.status_code == 200


def history(client, url=URL):
    return client.get(url, headers={"X-Admin-Token": settings.admin_token}).json()


def test_admin_history_preserves_last_sample_and_counter_jumps(client, monkeypatch):
    assert client.get(URL, headers=AUTH).status_code == 401
    admin = {"X-Admin-Token": settings.admin_token}
    assert client.get("/api/admin/devices/123/uptime", headers=admin).status_code == 404
    assert history(client)["runs"] == []
    assert history(client)["outages"] == []
    now = START
    monkeypatch.setattr(firmware, "utc_now", lambda: now)
    report(client, 240, 2)
    now += timedelta(minutes=1)
    report(client, 300, 2)
    now += timedelta(minutes=10)
    report(client, 400, 5, "Task watchdog")
    report(client, 400, 5, "Task watchdog")
    runs = history(client)["runs"]
    assert [(r["uptime_s"], r["restart_count"], r["reset_reason"]) for r in runs] == [
        (300, 2, "Power on"),
        (400, 5, "Task watchdog"),
    ]
    assert datetime.fromisoformat(runs[0]["reported_at"]) == START + timedelta(minutes=1)
    assert history(client, "/api/admin/devices/2/uptime")["runs"] == []
    report(client, None, None)
    assert history(client)["runs"] == runs


def test_no_counter_and_bounded_history(client, monkeypatch):
    monkeypatch.setattr(uptime, "HISTORY_LIMIT", 2)
    now = START
    monkeypatch.setattr(firmware, "utc_now", lambda: now)
    report(client, 10, None)
    now += timedelta(seconds=62)
    report(client, 70, None)
    assert len(history(client)["runs"]) == 1
    now += timedelta(seconds=200)
    report(client, 100, None)
    assert len(history(client)["runs"]) == 2
    for seconds in (30, 20, 10):
        now += timedelta(seconds=60)
        report(client, seconds, None)
    assert [r["uptime_s"] for r in history(client)["runs"]] == [30, 20, 10]


def test_retention_at_one_thousand_per_device(client, monkeypatch):
    monkeypatch.setattr(uptime, "utc_now", lambda: START)
    monkeypatch.setattr(firmware, "utc_now", lambda: START)
    with Session(get_engine()) as session:
        for i in range(1001):
            at = START - timedelta(minutes=1001 - i)
            device_id = 2 if i == 0 else 1
            session.add(
                DeviceRun(
                    device_id=device_id,
                    reported_at=at,
                    uptime_s=15,
                    reset_reason="Power on",
                    restart_count=i,
                )
            )
            session.add(
                DeviceOutage(
                    device_id=device_id,
                    offline_at=at,
                    recovered_at=at + timedelta(seconds=5),
                )
            )
        session.commit()
        device = session.get(Device, 1)
        device.last_seen = START - timedelta(seconds=120)
        uptime.record_heartbeat(session, device, START)
        session.commit()
    report(client, 10, 1001)
    report(client, 12, 1002)
    result = history(client)
    assert len(result["runs"]) == 1001  # 1,000 archived runs plus the latest snapshot.
    assert result["runs"][0]["restart_count"] == 2
    assert len(result["outages"]) == 1000
    assert datetime.fromisoformat(result["outages"][0]["offline_at"]) == START - timedelta(
        minutes=999
    )
    other = history(client, "/api/admin/devices/2/uptime")
    assert len(other["runs"]) == len(other["outages"]) == 1


def test_outage_and_recovery_without_restart_and_device_deletion(client, monkeypatch):
    now = START
    for module in (uptime, device_agent, firmware):
        monkeypatch.setattr(module, "utc_now", lambda: now)

    def heartbeat():
        assert client.get("/api/device/wait-command", headers=AUTH).status_code == 200

    report(client, 800, 2)
    heartbeat()
    now += timedelta(seconds=89)
    assert history(client)["outages"] == []
    now += timedelta(seconds=1)
    (outage,) = history(client)["outages"]
    assert datetime.fromisoformat(outage["offline_at"]) == now
    assert outage["recovered_at"] is None
    now += timedelta(seconds=120)
    report(client, 1010, 2)
    heartbeat()
    heartbeat()
    (recovered,) = history(client)["outages"]
    assert recovered["offline_at"] == outage["offline_at"]
    assert datetime.fromisoformat(recovered["recovered_at"]) == now
    assert len(history(client)["runs"]) == 1
    report(client, 5, 3)
    deleted = client.delete("/api/admin/devices/1", headers={"X-Admin-Token": settings.admin_token})
    assert deleted.status_code == 204
    with Session(get_engine()) as session:
        assert not session.exec(select(DeviceRun)).all()
        assert not session.exec(select(DeviceOutage)).all()
