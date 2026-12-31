from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlmodel import Session

from flatmanager_api.db import get_engine, init_db, reset_engine_cache
from flatmanager_api.settings import settings


def test_init_db_adds_missing_apartment_background_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    settings.database_url = f"sqlite:///{db_path}"
    reset_engine_cache()

    with Session(get_engine()) as session:
        session.exec(
            text(
                """
            CREATE TABLE apartments (
                id INTEGER PRIMARY KEY,
                apartment_id VARCHAR(100) NOT NULL UNIQUE,
                timezone VARCHAR(100) NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
            )
        )
        session.commit()

    init_db()

    with Session(get_engine()) as session:
        rows = session.exec(text("PRAGMA table_info(apartments)")).all()
        column_names = {row[1] for row in rows}

    assert "guest_background_filename" in column_names
    assert "guest_background_updated_at" in column_names


def test_init_db_adds_wifi_ssid_to_existing_devices(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'legacy.db'}")
    reset_engine_cache()

    with Session(get_engine()) as session:
        session.exec(text("CREATE TABLE devices (id INTEGER PRIMARY KEY)"))
        session.exec(text("INSERT INTO devices (id) VALUES (1)"))
        session.commit()

    init_db()
    init_db()
    with Session(get_engine()) as session:
        columns = {row[1] for row in session.exec(text("PRAGMA table_info(devices)")).all()}
        assert session.exec(text("SELECT monitoring_enabled FROM devices")).scalar_one() == 1
    assert "monitoring_enabled" in columns
    assert {"wifi_ssid", "application_type", "wifi_ip", "diagnostics"} <= columns
    reset_engine_cache()


@pytest.mark.parametrize("init_before_upgrade", [False, True])
def test_wifi_ssid_migration_on_existing_database(tmp_path: Path, monkeypatch, init_before_upgrade):
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'legacy.db'}")
    reset_engine_cache()
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "8d21f7a93c10")
    if init_before_upgrade:
        init_db()

    command.upgrade(config, "head")
    assert "ack_deadline" in {
        column["name"] for column in inspect(get_engine()).get_columns("door_commands")
    }
    assert "wifi_scans" in inspect(get_engine()).get_table_names()
    assert {"device_runs", "device_outages"} <= set(inspect(get_engine()).get_table_names())
    columns = {column["name"] for column in inspect(get_engine()).get_columns("devices")}
    assert "monitoring_enabled" in columns
    assert {"wifi_ssid", "application_type", "wifi_ip", "diagnostics"} <= columns
    reset_engine_cache()
