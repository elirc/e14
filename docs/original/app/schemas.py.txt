from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class BootstrapRequest(BaseModel):
    org_name: str
    org_slug: str
    email: EmailStr
    password: str = Field(min_length=8)
    display_name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    org_slug: str


class OrgCreateRequest(BaseModel):
    org_name: str
    org_slug: str
    admin_email: EmailStr
    admin_password: str = Field(min_length=8)
    admin_display_name: str


class TokenCreateRequest(BaseModel):
    name: str
    token_type: Literal["user", "ingest", "service"] = "service"
    role: str = "viewer"
    scopes: list[str] = Field(default_factory=list)
    expires_in_days: int | None = None


class TokenResponse(BaseModel):
    id: int
    name: str
    token_prefix: str
    token_type: str
    role: str
    scopes: list[str]
    created_at: datetime
    plain_token: str | None = None


class UserCreateRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    display_name: str
    role: str


class SearchRequest(BaseModel):
    start_time: datetime
    end_time: datetime
    stream: str | None = None
    text: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    limit: int = 100


class SQLQueryRequest(BaseModel):
    start_time: datetime
    end_time: datetime
    query: str
    limit: int = 100


class MetricsQueryRequest(BaseModel):
    start_time: datetime
    end_time: datetime
    metric_name: str
    filters: dict[str, Any] = Field(default_factory=dict)
    aggregate: Literal["sum", "avg", "min", "max", "count"] = "avg"
    group_by: list[str] = Field(default_factory=list)
    step_seconds: int = 60
    limit: int = 500


class PromQLRequest(BaseModel):
    start_time: datetime
    end_time: datetime
    query: str
    step_seconds: int = 60


class TraceSearchRequest(BaseModel):
    start_time: datetime
    end_time: datetime
    stream: str | None = None
    service_name: str | None = None
    operation_name: str | None = None
    status: str | None = None
    min_duration_ms: float | None = None
    max_duration_ms: float | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    limit: int = 100


class StreamCreateRequest(BaseModel):
    name: str
    type: Literal["logs", "metrics", "traces"]
    retention_days: int = 14
    indexing_options: dict[str, Any] = Field(default_factory=dict)
    max_payload_bytes: int = 1_048_576


class DashboardRequest(BaseModel):
    name: str
    description: str | None = None
    layout: dict[str, Any] = Field(default_factory=dict)
    panels: list[dict[str, Any]] = Field(default_factory=list)


class AlertRequest(BaseModel):
    name: str
    module: Literal["logs", "metrics", "traces"]
    condition: dict[str, Any]
    notifications: list[dict[str, Any]] = Field(default_factory=list)
    enabled: bool = True
    dedupe_window_seconds: int = 300


class PipelineRequest(BaseModel):
    name: str
    source_type: Literal["logs", "metrics", "traces"]
    schedule: str | None = None
    definition: dict[str, Any]
    enabled: bool = True


class SavedQueryRequest(BaseModel):
    module: Literal["logs", "metrics", "traces"]
    name: str
    query_text: str
    params: dict[str, Any] = Field(default_factory=dict)


class LogEventIn(BaseModel):
    timestamp: datetime
    message: str
    level: str | None = None
    service: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    dedupe_key: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class LogsIngestRequest(BaseModel):
    stream: str
    events: list[LogEventIn]


class MetricPointIn(BaseModel):
    timestamp: datetime
    metric_name: str
    value: float
    unit: str | None = None
    dedupe_key: str | None = None
    labels: dict[str, Any] = Field(default_factory=dict)


class MetricsIngestRequest(BaseModel):
    stream: str
    points: list[MetricPointIn]


class TraceSpanIn(BaseModel):
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    service_name: str
    operation_name: str
    status: str = "ok"
    start_ts: datetime
    end_ts: datetime
    dedupe_key: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class TracesIngestRequest(BaseModel):
    stream: str
    spans: list[TraceSpanIn]
