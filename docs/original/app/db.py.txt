from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, settings
from app.models import Base


def build_engine(app_settings: Settings | None = None):
    cfg = app_settings or settings
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    connect_args = {"check_same_thread": False} if cfg.database_url.startswith("sqlite") else {}
    return create_engine(cfg.database_url, connect_args=connect_args, future=True)


engine = build_engine(settings)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def build_sessionmaker(db_engine=None):
    return sessionmaker(bind=db_engine or engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def init_db(db_engine=None) -> None:
    Base.metadata.create_all(bind=db_engine or engine)


def session_scope() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
