from datetime import timezone

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.config import Settings
from app.db import INDEXES, VERSION_TABLES, build_engine, build_sessionmaker, init_db
from app.migrate import migrate
from app.models import Base, Organization, Stream, StreamType


@pytest.fixture
def engine(tmp_path):
    cfg = Settings(f"sqlite:///{tmp_path / 'fresh.db'}", tmp_path, 100, 1000, 1000, 1048576, 600)
    engine = build_engine(cfg)
    try:
        yield engine
    finally:
        engine.dispose()


def test_foreign_keys_enabled(engine):
    init_db(engine)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    session = build_sessionmaker(engine)
    with session() as db:
        db.add(Stream(organization_id=987, name="orphan", type=StreamType.logs))
        with pytest.raises(IntegrityError):
            db.commit()


def test_utc_roundtrip_and_optimistic_version(engine):
    init_db(engine)
    session = build_sessionmaker(engine)
    with session() as db:
        org = Organization(name="Example", slug="example")
        db.add(org)
        db.flush()
        stream = Stream(organization_id=org.id, name="logs", type=StreamType.logs)
        db.add(stream)
        db.commit()
        stream_id = stream.id
    with session() as first, session() as second:
        one, two = first.get(Stream, stream_id), second.get(Stream, stream_id)
        assert one.created_at.tzinfo == timezone.utc
        one.retention_days = 30
        first.commit()
        assert one.version == 2
        two.retention_days = 60
        with pytest.raises(StaleDataError):
            second.commit()


def test_explicit_migration_is_additive_and_idempotent(engine):
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        for table in VERSION_TABLES:
            connection.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN version")
    with pytest.raises(RuntimeError, match="explicit migration"):
        init_db(engine)
    assert len(migrate(engine)) == 5
    assert migrate(engine) == []
    init_db(engine)
    with engine.connect() as connection:
        indexes = {
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type='index'"
            )
        }
        assert set(INDEXES) <= indexes


def test_duplicate_email_preflight_preserves_legacy_schema(engine):
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        for table in VERSION_TABLES:
            connection.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN version")
        for email in ["Owner@example.com", "owner@example.com"]:
            connection.exec_driver_sql(
                "INSERT INTO users(email,password_hash,display_name,is_active,created_at) VALUES (?, 'hash', 'User', 1, '2026-01-01 00:00:00')",
                (email,),
            )
    with pytest.raises(ValueError, match="duplicate emails"):
        migrate(engine)
    assert all(
        "version" not in {c["name"] for c in inspect(engine).get_columns(table)}
        for table in VERSION_TABLES
    )
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM users").scalar() == 2


def test_existing_missing_indexes_require_explicit_migration(engine):
    Base.metadata.create_all(engine)
    with pytest.raises(RuntimeError, match="explicit migration"):
        init_db(engine)
    assert migrate(engine) == []
    init_db(engine)


def test_incomplete_database_is_not_silently_repaired(engine):
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE unrelated(id INTEGER)")
    with pytest.raises(RuntimeError, match="Incomplete"):
        init_db(engine)
    assert inspect(engine).get_table_names() == ["unrelated"]
