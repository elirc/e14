from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Settings:
    database_url: str
    data_dir: Path
    query_row_limit: int
    query_scan_limit: int
    query_timeout_ms: int
    ingest_max_payload_bytes: int
    rate_limit_per_minute: int

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("OBS_DATA_DIR", "./data")).resolve()
        return cls(
            database_url=os.getenv("OBS_DATABASE_URL", f"sqlite:///{data_dir / 'e14.db'}"),
            data_dir=data_dir,
            query_row_limit=int(os.getenv("OBS_QUERY_ROW_LIMIT", "1000")),
            query_scan_limit=int(os.getenv("OBS_QUERY_SCAN_LIMIT", "50000")),
            query_timeout_ms=int(os.getenv("OBS_QUERY_TIMEOUT_MS", "5000")),
            ingest_max_payload_bytes=int(os.getenv("OBS_INGEST_MAX_PAYLOAD_BYTES", "1048576")),
            rate_limit_per_minute=int(os.getenv("OBS_RATE_LIMIT_PER_MINUTE", "600")),
        )


settings = Settings.from_env()
