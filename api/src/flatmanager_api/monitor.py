"""Process-local change notifications for the read-only status endpoint."""

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection, HTTPException
from secrets import token_hex

from sqlalchemy import event, inspect
from sqlmodel import Session

from .models import AccessCode, AccessLog, Apartment, Device, DoorCommand
from .settings import settings

UI_HOSTS = ("admin-ui", "guest-ui", "manager-ui")


def probe_ui(host: str) -> str:
    connection = HTTPConnection(host, timeout=3)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        if response.status == 200 and b"<html" in response.read(4096).lower():
            return "online"
    except (OSError, HTTPException):
        pass
    finally:
        connection.close()
    return "offline"


class Monitor:
    """All state transitions and subscriber operations run on the ASGI loop."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.revision = token_hex(12)
        self.subscribers: set[asyncio.Queue[None]] = set()
        self.services = {host.replace("-", "_"): "unknown" for host in UI_HOSTS}
        self.devices: dict[int, asyncio.TimerHandle] = {}
        self.boundary: asyncio.TimerHandle | None = None
        self.probes: asyncio.Task | None = None
        self.closed = False

    def notify(self) -> None:
        self.revision = token_hex(12)
        for queue in self.subscribers:
            if queue.empty():
                queue.put_nowait(None)

    async def wait(self, since: str | None, timeout: int) -> None:
        if self.closed or not timeout or since != self.revision:
            return
        # No await between the revision check and registration. Each subscriber
        # gets its own wake-up, even if several commits land in the same tick.
        queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        self.subscribers.add(queue)
        try:
            with suppress(TimeoutError):
                await asyncio.wait_for(queue.get(), timeout)
        finally:
            self.subscribers.discard(queue)

    def set_boundary(self, deadline: datetime | None) -> None:
        """Wake at the next code, command or local calendar boundary."""
        if self.boundary:
            self.boundary.cancel()
            self.boundary = None
        if deadline:
            delay = (deadline - datetime.now(UTC)).total_seconds()
            self.boundary = self.loop.call_later(max(0, delay), self.notify)

    def _expire_device(self, device_id: int) -> None:
        self.devices.pop(device_id, None)
        self.notify()

    def _committed(self, changed: bool, heartbeats: dict[int, datetime | None]) -> None:
        if self.closed:
            return
        for device_id, seen in heartbeats.items():
            previous = self.devices.pop(device_id, None)
            if previous:
                previous.cancel()
            if seen is not None:
                expires = seen.replace(tzinfo=UTC) + timedelta(
                    seconds=settings.device_online_threshold_seconds
                )
                delay = (expires - datetime.now(UTC)).total_seconds()
                if delay > 0:
                    self.devices[device_id] = self.loop.call_later(
                        delay, self._expire_device, device_id
                    )
            # A normal heartbeat only postpones the deadline.
            changed |= bool(previous) != (device_id in self.devices)
        if changed:
            self.notify()

    def observe(self, session: Session) -> None:
        """Collect changes on flush, signal only after a successful commit."""
        changed = False
        heartbeats: dict[int, datetime | None] = {}

        @event.listens_for(session, "after_flush")
        def collect(db, _context):
            nonlocal changed
            for row in db.new | db.deleted | db.dirty:
                if isinstance(row, (AccessCode, AccessLog, DoorCommand, Apartment)):
                    changed = True
                elif isinstance(row, Device):
                    attrs = inspect(row).attrs
                    if row in db.new or row in db.deleted:
                        changed = True
                        heartbeats[row.id] = None if row in db.deleted else row.last_seen
                    elif attrs.last_seen.history.has_changes():
                        heartbeats[row.id] = row.last_seen
                    if any(
                        attrs[field].history.has_changes()
                        for field in (
                            "apartment_id",
                            "application_type",
                            "firmware_version",
                            "device_name",
                            "monitoring_enabled",
                        )
                    ):
                        changed = True

        @event.listens_for(session, "after_rollback")
        def reset(_db):
            nonlocal changed
            changed = False
            heartbeats.clear()

        @event.listens_for(session, "after_commit")
        def publish(db):
            if (changed or heartbeats) and not self.closed:
                # FastAPI executes synchronous route handlers on worker threads.
                self.loop.call_soon_threadsafe(self._committed, changed, heartbeats.copy())
            reset(db)

    async def check_services(self) -> None:
        states = await asyncio.gather(*(asyncio.to_thread(probe_ui, h) for h in UI_HOSTS))
        services = dict(zip(self.services, states, strict=True))
        if self.services != services:
            self.services = services
            self.notify()

    async def _check_services(self) -> None:
        # One independent producer per application, irrespective of waiter count.
        while True:
            await self.check_services()
            await asyncio.sleep(30)

    def start(self, heartbeats: dict[int, datetime | None]) -> None:
        self._committed(False, heartbeats)
        self.probes = self.loop.create_task(self._check_services())

    async def close(self) -> None:
        self.closed = True
        self.notify()
        self.set_boundary(None)
        for handle in self.devices.values():
            handle.cancel()
        self.devices.clear()
        if self.probes:
            self.probes.cancel()
            with suppress(asyncio.CancelledError):
                await self.probes
