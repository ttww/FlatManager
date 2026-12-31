import asyncio
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import event
from sqlmodel import Session

from flatmanager_api.db import get_engine, reset_engine_cache
from flatmanager_api.main import app, lifespan
from flatmanager_api.models import AccessCode, AccessLog, Apartment, Device, DoorCommand
from flatmanager_api.monitor import Monitor
from flatmanager_api.settings import settings

URL = "/api/monitor/status"
DASHBOARD = "/api/admin/dashboard"
TOKEN = "test-monitor-" + "0" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
async def client(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path}/monitor.db")
    monkeypatch.setattr(settings, "monitor_token", SecretStr(TOKEN))
    monkeypatch.setattr("flatmanager_api.monitor.probe_ui", lambda host: "online")
    reset_engine_cache()
    async with lifespan(app):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test"
        ) as http:
            await app.state.monitor.check_services()
            yield http
    reset_engine_cache()


async def test_auth_and_initial_snapshot(client):
    assert (await client.get(URL)).status_code == 401
    assert (
        await client.get(URL, headers={"X-Admin-Token": settings.admin_token})
    ).status_code == 401
    assert (await client.get(URL, headers=AUTH, params={"timeout": 61})).status_code == 422
    response = await client.get(URL, headers=AUTH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["services"] == {
        "api": "online",
        "database": "online",
        "admin_ui": "online",
        "guest_ui": "online",
        "manager_ui": "online",
    }
    assert TOKEN not in response.text
    assert (await client.get("/api/admin/access-codes", headers=AUTH)).status_code == 401


async def test_waiters_do_no_sql_until_real_commit_and_wake_together(client):
    admin = {"X-Admin-Token": settings.admin_token}
    assert (
        await client.post("/api/admin/apartments", headers=admin, json={"apartment_id": "Luna"})
    ).status_code == 201
    monitor = app.state.monitor
    since = (await client.get(URL, headers=AUTH)).json()["revision"]
    statements = []

    def record(*args):
        statements.append(args[2])

    event.listen(get_engine(), "before_cursor_execute", record)
    try:
        tasks = [
            asyncio.create_task(client.get(url, headers=headers, params={"since": since}))
            for url, headers in ((URL, AUTH), (DASHBOARD, admin))
        ]
        await asyncio.sleep(0.1)
        assert len(monitor.subscribers) == 2
        assert statements == []
        assert get_engine().pool.checkedout() == 0
    finally:
        event.remove(get_engine(), "before_cursor_execute", record)
    with Session(get_engine()) as db:
        monitor.observe(db)
        db.add(Apartment(apartment_id="rollback"))
        db.flush()
        db.rollback()
        db.commit()
    await asyncio.sleep(0)
    assert monitor.revision == since
    response = await client.post("/api/guest/open", json={"apartment_id": "Luna", "code": "123493"})
    assert response.json()["status"] == "denied"
    replies = await asyncio.wait_for(asyncio.gather(*tasks), 2)
    assert not monitor.subscribers
    for reply in replies:
        data = reply.json()
        assert data["revision"] != since
        assert data["apartments"][0]["denied_today"] == 1
        assert "123493" not in reply.text and "ip_address" not in reply.text
    # A change in the gap between two requests must not be lost.
    await asyncio.wait_for(client.get(URL, headers=AUTH, params={"since": since}), 1)


async def test_heartbeat_only_rearms_offline_timer(client, monkeypatch):
    monitor = app.state.monitor
    monkeypatch.setattr(settings, "device_online_threshold_seconds", 1)
    with Session(get_engine()) as db:
        monitor.observe(db)
        device = Device(
            apartment_id="Luna",
            device_name="Test",
            device_token_hash="not-exported",
            last_seen=datetime.now(UTC),
        )
        db.add(device)
        db.commit()
        await asyncio.sleep(0)
        since = monitor.revision
        old_timer = monitor.devices[device.id]
        device.last_seen = datetime.now(UTC)
        db.commit()
        await asyncio.sleep(0)
        assert old_timer.cancelled()
        assert since == monitor.revision
    result = await asyncio.wait_for(client.get(URL, headers=AUTH, params={"since": since}), 2)
    assert result.json()["devices"][0]["state"] == "offline"
    assert result.json()["revision"] != since
    assert "not-exported" not in result.text
    assert result.json()["status"] == "degraded"
    with Session(get_engine()) as db:
        monitor.observe(db)
        device = db.get(Device, 1)
        device.last_seen = datetime.now(UTC)
        db.commit()
    online = await asyncio.wait_for(
        client.get(URL, headers=AUTH, params={"since": result.json()["revision"]}), 0.8
    )
    assert online.json()["devices"][0]["state"] == "online"


async def test_command_timeout_wakes_without_new_requests(client):
    with Session(get_engine()) as db:
        db.add(Apartment(apartment_id="Luna"))
        db.add(
            DoorCommand(
                apartment_id="Luna",
                device_id=1,
                expires_at=datetime.now(UTC) + timedelta(seconds=0.4),
            )
        )
        db.commit()
    first = (await client.get(URL, headers=AUTH)).json()
    assert first["apartments"][0]["last_command_state"] == "pending"
    response = await asyncio.wait_for(
        client.get(URL, headers=AUTH, params={"since": first["revision"]}), 2
    )
    access = response.json()["apartments"][0]
    assert access["last_command_state"] == "expired"
    assert access["last_opened"] is None
    assert access["last_timeout"] is not None


async def test_timeout_cancel_and_shutdown():
    monitor = Monitor()
    revision = monitor.revision
    await monitor.wait(revision, 0.01)
    assert not monitor.subscribers and monitor.revision == revision
    task = asyncio.create_task(monitor.wait(revision, 60))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not monitor.subscribers
    task = asyncio.create_task(monitor.wait(revision, 60))
    await asyncio.sleep(0)
    await monitor.close()
    await asyncio.wait_for(task, 1)
    assert not monitor.subscribers


async def test_ui_producer_wakes_only_on_transition(client, monkeypatch):
    monitor = app.state.monitor
    revision = monitor.revision
    await monitor.check_services()
    assert monitor.revision == revision
    monkeypatch.setattr(
        "flatmanager_api.monitor.probe_ui",
        lambda host: "offline" if host == "manager-ui" else "online",
    )
    waiting = asyncio.create_task(client.get(URL, headers=AUTH, params={"since": revision}))
    await monitor.check_services()
    response = await asyncio.wait_for(waiting, 1)
    assert response.json()["services"]["manager_ui"] == "offline"
    assert response.json()["status"] == "degraded"


async def test_dashboard_independent_admin_auth(client, monkeypatch):
    assert (await client.get(DASHBOARD)).status_code == 401
    assert (await client.get(DASHBOARD, headers=AUTH)).status_code == 401
    monkeypatch.setattr(settings, "monitor_token", SecretStr(""))
    assert (await client.get(URL, headers=AUTH)).status_code == 404
    response = await client.get(DASHBOARD, headers={"X-Admin-Token": settings.admin_token})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["activity"] == []


async def test_dashboard_counts_and_events(client):
    now = datetime.now(UTC)
    # Choose a zone away from midnight to keep the test independent of the clock.
    zone = "UTC" if 2 <= now.hour <= 21 else "Pacific/Honolulu"
    earlier = now - timedelta(minutes=10)
    with Session(get_engine()) as db:
        db.add(Apartment(apartment_id="Luna", timezone=zone))
        db.add(
            Device(
                id=1,
                apartment_id="Luna",
                device_name="Entrance",
                device_token_hash="secret",
                last_seen=earlier,
            )
        )
        for limit, used in [(20, 20), (10, 4)]:
            db.add(
                AccessCode(
                    apartment_id="Luna",
                    valid_from=earlier,
                    valid_until=now + timedelta(hours=1),
                    code_hash="private",
                    max_uses=limit,
                    used_count=used,
                )
            )
        for i, status in enumerate(["done", "pending", "delivered", "failed", "pending"], 1):
            db.add(
                DoorCommand(
                    id=i,
                    device_id=1,
                    apartment_id="Luna",
                    status=status,
                    acknowledged_at=earlier if i == 1 else None,
                    expires_at=now + timedelta(minutes=1) if i == 5 else earlier,
                )
            )
        for i, reason in [(1, "accepted"), (1, "pulse"), (2, "accepted"), (5, "accepted")]:
            db.add(
                AccessLog(
                    apartment_id="Luna",
                    command_id=i,
                    timestamp=earlier,
                    result="success",
                    reason=reason,
                    ip_address="private",
                )
            )
        db.add(
            AccessLog(
                apartment_id="Luna",
                timestamp=now - timedelta(days=1),
                result="denied",
                ip_address="private",
            )
        )
        db.commit()

    response = await client.get(DASHBOARD, headers={"X-Admin-Token": settings.admin_token})
    data = response.json()
    assert "private" not in response.text and "secret" not in response.text
    assert data["devices"][0]["name"] == "Entrance"
    assert data["devices"][0]["offline_since"]
    row = data["apartments"][0]
    assert row["timezone"] == zone
    assert row["denied_today"] == 0
    assert row["unconfirmed_today"] == 3
    assert row["current_codes"] == 2
    assert (row["remaining_uses"], row["max_uses"]) == (0, 20)
    assert datetime.fromisoformat(row["last_opened"]) == earlier
    assert [event["kind"] for event in data["activity"]] == [
        "requested",
        "timeout",
        "confirmed",
        "requested",
        "denied",
    ]
    external = (await client.get(URL, headers=AUTH)).json()
    assert "activity" not in external and "name" not in external["devices"][0]


async def test_dashboard_disconnect_releases_waiter(client, monkeypatch):
    monitor = app.state.monitor
    messages = asyncio.Queue()
    messages.put_nowait({"type": "http.request", "body": b"", "more_body": False})

    async def send(_message):
        pass

    def unexpected_snapshot(*args):
        pytest.fail("A disconnected tab should not cause a database read")

    monkeypatch.setattr("flatmanager_api.routes.monitor.read_snapshot", unexpected_snapshot)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "path": DASHBOARD,
        "query_string": f"since={monitor.revision}".encode(),
        "headers": [(b"x-admin-token", settings.admin_token.encode())],
    }
    task = asyncio.create_task(app(scope, messages.get, send))
    await asyncio.sleep(0.05)
    assert len(monitor.subscribers) == 1
    messages.put_nowait({"type": "http.disconnect"})
    await asyncio.wait_for(task, 1)
    assert not monitor.subscribers


async def test_monitoring_toggle_preserves_device_and_updates_both_snapshots(client):
    admin = {"X-Admin-Token": settings.admin_token}
    with Session(get_engine()) as db:
        db.add(Device(id=1, apartment_id="Test", device_name="Bench", device_token_hash="a"))
        db.add(Device(id=2, apartment_id="Luna", device_name="Door", device_token_hash="b",
                      last_seen=datetime.now(UTC)))
        db.commit()

    url = "/api/admin/devices/1"
    before = (await client.get(DASHBOARD, headers=admin)).json()
    assert before["status"] == "degraded"
    assert all(row["monitoring_enabled"] for row in before["devices"])
    toggle = {"monitoring_enabled": False}
    assert (await client.patch(url, json=toggle)).status_code == 401
    for invalid in [None, "false", 0]:
        bad = await client.patch(url, headers=admin, json={"monitoring_enabled": invalid})
        assert bad.status_code == 422
    response = await client.patch(url, headers=admin, json=toggle)
    assert response.json()["monitoring_enabled"] is False
    assert response.json()["status"] == "offline"
    for endpoint, headers in [(DASHBOARD, admin), (URL, AUTH)]:
        data = (await client.get(endpoint, headers=headers)).json()
        assert data["revision"] != before["revision"]
        assert data["status"] == "online"
        if endpoint == DASHBOARD:
            assert [d["id"] for d in data["devices"]] == [2]
        else:
            assert data["devices"][0]["monitoring_enabled"] is False
            assert data["devices"][0]["state"] == "offline"

    renamed = await client.patch(url, headers=admin, json={"device_name": "Bench 2"})
    assert renamed.json()["monitoring_enabled"] is False
    rows = (await client.get("/api/admin/devices", headers=admin)).json()
    assert {d["id"]: d["monitoring_enabled"] for d in rows} == {1: False, 2: True}
    await client.patch(url, headers=admin, json={"monitoring_enabled": True})
    assert (await client.get(DASHBOARD, headers=admin)).json()["status"] == "degraded"
    assert (await client.get(URL, headers=AUTH)).json()["status"] == "degraded"


@pytest.mark.parametrize(
    ("ack_delay", "reported", "expected"),
    [
        (7.1674, "done", "done"),
        (14.999, "done", "done"),
        (15, "done", "expired"),
        (16, "done", "expired"),
        (7, "expired", "expired"),
    ],
)
async def test_delivery_starts_ack_window(client, monkeypatch, ack_delay, reported, expected):
    """A slow pickup leaves the full acknowledgement window and the original cutoff."""
    from flatmanager_api.routes import deps, device_agent
    from flatmanager_api.security import hash_device_token

    admin = {"X-Admin-Token": settings.admin_token}
    auth = {"Authorization": "Bearer test-door"}
    now = datetime.now(UTC)
    created = now - timedelta(seconds=11.76)
    delivery = created + timedelta(seconds=4.5927)
    pickup = created + timedelta(seconds=10)
    deadline = delivery + timedelta(seconds=15)
    with Session(get_engine()) as db:
        db.add(Apartment(apartment_id="Luna"))
        db.add(
            Device(
                id=1,
                apartment_id="Luna",
                device_name="Door",
                device_token_hash=hash_device_token("test-door"),
            )
        )
        db.add(
            DoorCommand(
                id=1, apartment_id="Luna", device_id=1, created_at=created, expires_at=pickup
            )
        )
        db.add(
            AccessLog(
                apartment_id="Luna",
                command_id=1,
                timestamp=created,
                result="success",
                reason="accepted",
                ip_address="test",
            )
        )
        db.commit()

    with monkeypatch.context() as clock:
        clock.setattr(deps, "utc_now", lambda: delivery)
        response = await client.get("/api/device/wait-command", headers=auth)
    assert response.json()["command_id"] == 1
    assert deps.as_utc(datetime.fromisoformat(response.json()["expires_at"])) == pickup
    with Session(get_engine()) as db:
        command = db.get(DoorCommand, 1)
        assert deps.as_utc(command.ack_deadline) == deadline
        assert deps.as_utc(command.expires_at) == pickup

    dashboard = (await client.get(DASHBOARD, headers=admin)).json()
    assert dashboard["apartments"][0]["unconfirmed_today"] == 0
    assert dashboard["activity"][0]["kind"] == "requested"
    assert dashboard["apartments"][0]["last_timeout"] is None
    status_url = "/api/guest/command-status/1?apartment_id=Luna"
    assert (await client.get(status_url)).json()["status"] == "delivered"
    ack = delivery + timedelta(seconds=ack_delay)
    monkeypatch.setattr(device_agent, "utc_now", lambda: ack)
    result = await client.post(
        "/api/device/command-result", headers=auth, json={"command_id": 1, "status": reported}
    )
    assert result.status_code == 200
    assert (await client.get(status_url)).json()["status"] == expected
    access = (await client.get(URL, headers=AUTH)).json()["apartments"][0]
    assert access["last_command_state"] == expected
    if expected == "done":
        assert datetime.fromisoformat(access["last_opened"]) == ack
        assert access["last_result"] == "success"
        assert access["last_timeout"] is None
    else:
        assert access["last_opened"] is None
        assert access["last_result"] == "expired"
        if reported == "expired":
            assert datetime.fromisoformat(access["last_timeout"]) == ack


async def test_missing_ack_wakes_at_delivery_deadline(client):
    now = datetime.now(UTC)
    deadline = now + timedelta(seconds=0.5)
    with Session(get_engine()) as db:
        db.add(Apartment(apartment_id="Luna"))
        db.add(
            DoorCommand(
                apartment_id="Luna",
                device_id=1,
                status="delivered",
                created_at=now - timedelta(seconds=20),
                expires_at=now - timedelta(seconds=10),
                delivered_at=deadline - timedelta(seconds=15),
                ack_deadline=deadline,
            )
        )
        db.commit()
    first = (await client.get(URL, headers=AUTH)).json()
    assert first["apartments"][0]["last_command_state"] == "delivered"
    assert first["apartments"][0]["last_timeout"] is None
    response = await asyncio.wait_for(
        client.get(URL, headers=AUTH, params={"since": first["revision"]}), 2
    )
    access = response.json()["apartments"][0]
    assert access["last_command_state"] == "expired"
    assert datetime.fromisoformat(access["last_timeout"]) == deadline
    assert access["last_opened"] is None
