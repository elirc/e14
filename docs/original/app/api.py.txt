from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.config import Settings, settings
from app.db import build_engine, build_sessionmaker, init_db
from app.deps import current_org, get_db, get_principal, permission_list, require_permission
from app.models import AlertDelivery, AlertRule, ApiToken, Dashboard, Pipeline, PipelineRun, SavedQuery, Stream
from app.schemas import AlertRequest, BootstrapRequest, DashboardRequest, LoginRequest, LogsIngestRequest, MetricsIngestRequest, MetricsQueryRequest, OrgCreateRequest, PipelineRequest, PromQLRequest, SQLQueryRequest, SavedQueryRequest, SearchRequest, StreamCreateRequest, TokenCreateRequest, TokenResponse, TraceSearchRequest, TracesIngestRequest, UserCreateRequest
from app.security import Principal
from app.services.alerts import run_alert
from app.services.auth import bootstrap_platform, create_organization, create_token_for_org, create_user_in_org, login_user, revoke_token
from app.services.common import write_audit_log
from app.services.dashboards import serialize_dashboard, upsert_dashboard
from app.services.ingestion import ingest_logs, ingest_metrics, ingest_traces
from app.services.pipelines import run_pipeline
from app.services.queries import execute_log_sql, execute_metric_sql, query_metrics, query_metrics_promql, search_logs, search_traces, trace_detail


def create_app(app_settings: Settings | None = None) -> FastAPI:
    cfg = app_settings or settings

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = cfg
        app.state.engine = build_engine(cfg)
        app.state.SessionLocal = build_sessionmaker(app.state.engine)
        app.state.rate_limits = {}
        app.state.retention_last_run = None
        init_db(app.state.engine)
        yield

    app = FastAPI(title="E14 Observability Platform", version="0.1.0", lifespan=lifespan)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.post("/api/v1/setup/bootstrap")
    def bootstrap(payload: BootstrapRequest, db=Depends(get_db)):
        try:
            org, user, token = bootstrap_platform(db, payload.org_name, payload.org_slug, payload.email, payload.password, payload.display_name)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "organization": {"id": org.id, "name": org.name, "slug": org.slug},
            "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
            "token": token,
        }

    @app.post("/api/v1/auth/login")
    def login(payload: LoginRequest, db=Depends(get_db)):
        try:
            org, user, token, role = login_user(db, payload.email, payload.password, payload.org_slug)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "organization": {"id": org.id, "name": org.name, "slug": org.slug},
            "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
            "role": role,
            "token": token,
        }

    @app.post("/api/v1/auth/logout")
    def logout(principal: Principal = Depends(get_principal), db=Depends(get_db)):
        try:
            revoke_token(db, principal, principal.token_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"revoked": True}

    @app.get("/api/v1/auth/me")
    def me(principal: Principal = Depends(get_principal), db=Depends(get_db)):
        org = current_org(db, principal)
        user = None
        if principal.user_id:
            from app.models import User

            user_model = db.get(User, principal.user_id)
            user = {"id": user_model.id, "email": user_model.email, "display_name": user_model.display_name}
        return {
            "organization": {"id": org.id, "name": org.name, "slug": org.slug},
            "user": user,
            "role": principal.role,
            "scopes": principal.scopes,
            "permissions": permission_list(principal),
        }

    @app.get("/api/v1/orgs/current")
    def org_detail(principal: Principal = Depends(get_principal), db=Depends(get_db)):
        org = current_org(db, principal)
        return {"id": org.id, "name": org.name, "slug": org.slug}

    @app.post("/api/v1/orgs")
    def create_org(payload: OrgCreateRequest, principal: Principal = Depends(require_permission("iam", "write")), db=Depends(get_db)):
        org, user, token = create_organization(db, payload.org_name, payload.org_slug, payload.admin_email, payload.admin_password, payload.admin_display_name)
        return {
            "organization": {"id": org.id, "name": org.name, "slug": org.slug},
            "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
            "token": token,
        }

    @app.get("/api/v1/orgs/users")
    def list_users(principal: Principal = Depends(require_permission("iam", "read")), db=Depends(get_db)):
        from app.models import Membership, User

        rows = db.execute(
            select(User, Membership.role)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.organization_id == principal.organization_id)
        ).all()
        return [
            {
                "id": user.id,
                "email": user.email,
                "display_name": user.display_name,
                "role": role,
                "is_active": user.is_active,
            }
            for user, role in rows
        ]

    @app.post("/api/v1/orgs/users")
    def create_user(payload: UserCreateRequest, principal: Principal = Depends(require_permission("iam", "write")), db=Depends(get_db)):
        user = create_user_in_org(db, principal, payload.email, payload.password, payload.display_name, payload.role)
        return {"id": user.id, "email": user.email, "display_name": user.display_name}

    @app.get("/api/v1/tokens")
    def list_tokens(principal: Principal = Depends(require_permission("iam", "read")), db=Depends(get_db)):
        tokens = db.scalars(select(ApiToken).where(ApiToken.organization_id == principal.organization_id)).all()
        return [
            {
                "id": token.id,
                "name": token.name,
                "token_prefix": token.token_prefix,
                "token_type": token.token_type.value,
                "role": token.role,
                "scopes": token.scopes,
                "created_at": token.created_at,
                "is_active": token.is_active,
            }
            for token in tokens
        ]

    @app.post("/api/v1/tokens")
    def create_token(payload: TokenCreateRequest, principal: Principal = Depends(require_permission("iam", "write")), db=Depends(get_db)):
        token, plain = create_token_for_org(db, principal, payload.name, payload.token_type, payload.role, payload.scopes, payload.expires_in_days)
        return TokenResponse(
            id=token.id,
            name=token.name,
            token_prefix=token.token_prefix,
            token_type=token.token_type.value,
            role=token.role,
            scopes=token.scopes,
            created_at=token.created_at,
            plain_token=plain,
        )

    @app.delete("/api/v1/tokens/{token_id}")
    def delete_token(token_id: int, principal: Principal = Depends(require_permission("iam", "write")), db=Depends(get_db)):
        try:
            revoke_token(db, principal, token_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"revoked": True}

    @app.get("/api/v1/streams")
    def list_streams(principal: Principal = Depends(require_permission("streams", "read")), db=Depends(get_db)):
        streams = db.scalars(select(Stream).where(Stream.organization_id == principal.organization_id)).all()
        return [
            {
                "id": stream.id,
                "name": stream.name,
                "type": stream.type.value,
                "retention_days": stream.retention_days,
                "indexing_options": stream.indexing_options,
                "max_payload_bytes": stream.max_payload_bytes,
            }
            for stream in streams
        ]

    @app.post("/api/v1/streams")
    def create_stream(payload: StreamCreateRequest, principal: Principal = Depends(require_permission("streams", "write")), db=Depends(get_db)):
        stream = Stream(
            organization_id=principal.organization_id,
            name=payload.name,
            type=payload.type,
            retention_days=payload.retention_days,
            indexing_options=payload.indexing_options,
            max_payload_bytes=payload.max_payload_bytes,
        )
        db.add(stream)
        write_audit_log(db, principal.organization_id, principal.user_id, "stream.create", "stream", payload.name, {"type": payload.type})
        db.commit()
        db.refresh(stream)
        return {
            "id": stream.id,
            "name": stream.name,
            "type": stream.type.value,
            "retention_days": stream.retention_days,
            "indexing_options": stream.indexing_options,
            "max_payload_bytes": stream.max_payload_bytes,
        }

    @app.post("/api/v1/ingest/logs/json")
    @app.post("/api/v1/otlp/logs")
    def ingest_logs_route(payload: LogsIngestRequest, request: Request, principal: Principal = Depends(require_permission("logs", "write")), db=Depends(get_db)):
        return ingest_logs(db, request, principal, payload.stream, [event.model_dump() for event in payload.events])

    @app.post("/api/v1/ingest/metrics")
    @app.post("/api/v1/otlp/metrics")
    def ingest_metrics_route(payload: MetricsIngestRequest, request: Request, principal: Principal = Depends(require_permission("metrics", "write")), db=Depends(get_db)):
        return ingest_metrics(db, request, principal, payload.stream, [point.model_dump() for point in payload.points])

    @app.post("/api/v1/ingest/traces")
    @app.post("/api/v1/otlp/traces")
    def ingest_traces_route(payload: TracesIngestRequest, request: Request, principal: Principal = Depends(require_permission("traces", "write")), db=Depends(get_db)):
        return ingest_traces(db, request, principal, payload.stream, [span.model_dump() for span in payload.spans])

    @app.post("/api/v1/logs/search")
    def logs_search(payload: SearchRequest, principal: Principal = Depends(require_permission("logs", "read")), db=Depends(get_db)):
        return search_logs(db, principal, payload, cfg.query_scan_limit, cfg.query_row_limit)

    @app.post("/api/v1/logs/sql")
    def logs_sql(payload: SQLQueryRequest, principal: Principal = Depends(require_permission("logs", "read")), db=Depends(get_db)):
        return execute_log_sql(db, principal, payload.start_time, payload.end_time, payload.query, payload.limit, cfg.query_scan_limit, cfg.query_row_limit)

    @app.post("/api/v1/metrics/query")
    def metrics_query(payload: MetricsQueryRequest, principal: Principal = Depends(require_permission("metrics", "read")), db=Depends(get_db)):
        return query_metrics(db, principal, payload, cfg.query_scan_limit, cfg.query_row_limit)

    @app.post("/api/v1/metrics/sql")
    def metrics_sql(payload: SQLQueryRequest, principal: Principal = Depends(require_permission("metrics", "read")), db=Depends(get_db)):
        return execute_metric_sql(db, principal, payload.start_time, payload.end_time, payload.query, payload.limit, cfg.query_scan_limit, cfg.query_row_limit)

    @app.post("/api/v1/metrics/promql")
    def metrics_promql(payload: PromQLRequest, principal: Principal = Depends(require_permission("metrics", "read")), db=Depends(get_db)):
        return query_metrics_promql(db, principal, payload.start_time, payload.end_time, payload.query, payload.step_seconds, cfg.query_scan_limit, cfg.query_row_limit)

    @app.post("/api/v1/traces/search")
    def traces_search(payload: TraceSearchRequest, principal: Principal = Depends(require_permission("traces", "read")), db=Depends(get_db)):
        return search_traces(db, principal, payload, cfg.query_scan_limit, cfg.query_row_limit)

    @app.get("/api/v1/traces/{trace_id}")
    def traces_detail(trace_id: str, principal: Principal = Depends(require_permission("traces", "read")), db=Depends(get_db)):
        return trace_detail(db, principal, trace_id)

    @app.get("/api/v1/dashboards")
    def dashboards_list(principal: Principal = Depends(require_permission("dashboards", "read")), db=Depends(get_db)):
        dashboards = db.scalars(select(Dashboard).options(selectinload(Dashboard.panels)).where(Dashboard.organization_id == principal.organization_id)).all()
        return [serialize_dashboard(dashboard) for dashboard in dashboards]

    @app.post("/api/v1/dashboards")
    def dashboards_create(payload: DashboardRequest, principal: Principal = Depends(require_permission("dashboards", "write")), db=Depends(get_db)):
        return serialize_dashboard(upsert_dashboard(db, principal, None, payload.model_dump()))

    @app.get("/api/v1/dashboards/{dashboard_id}")
    def dashboards_get(dashboard_id: int, principal: Principal = Depends(require_permission("dashboards", "read")), db=Depends(get_db)):
        dashboard = db.scalar(select(Dashboard).options(selectinload(Dashboard.panels)).where(Dashboard.id == dashboard_id, Dashboard.organization_id == principal.organization_id))
        if not dashboard:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        return serialize_dashboard(dashboard)

    @app.put("/api/v1/dashboards/{dashboard_id}")
    def dashboards_update(dashboard_id: int, payload: DashboardRequest, principal: Principal = Depends(require_permission("dashboards", "write")), db=Depends(get_db)):
        return serialize_dashboard(upsert_dashboard(db, principal, dashboard_id, payload.model_dump()))

    @app.delete("/api/v1/dashboards/{dashboard_id}")
    def dashboards_delete(dashboard_id: int, principal: Principal = Depends(require_permission("dashboards", "write")), db=Depends(get_db)):
        dashboard = db.get(Dashboard, dashboard_id)
        if not dashboard or dashboard.organization_id != principal.organization_id:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        db.delete(dashboard)
        write_audit_log(db, principal.organization_id, principal.user_id, "dashboard.delete", "dashboard", str(dashboard_id))
        db.commit()
        return {"deleted": True}

    @app.get("/api/v1/alerts")
    def alerts_list(principal: Principal = Depends(require_permission("alerts", "read")), db=Depends(get_db)):
        alerts = db.scalars(select(AlertRule).where(AlertRule.organization_id == principal.organization_id)).all()
        return [
            {
                "id": alert.id,
                "name": alert.name,
                "module": alert.module,
                "condition": alert.condition,
                "notifications": alert.notifications,
                "enabled": alert.enabled,
                "dedupe_window_seconds": alert.dedupe_window_seconds,
            }
            for alert in alerts
        ]

    @app.post("/api/v1/alerts")
    def alerts_create(payload: AlertRequest, principal: Principal = Depends(require_permission("alerts", "write")), db=Depends(get_db)):
        alert = AlertRule(
            organization_id=principal.organization_id,
            name=payload.name,
            module=payload.module,
            condition=payload.condition,
            notifications=payload.notifications,
            enabled=payload.enabled,
            dedupe_window_seconds=payload.dedupe_window_seconds,
        )
        db.add(alert)
        write_audit_log(db, principal.organization_id, principal.user_id, "alert.create", "alert", payload.name)
        db.commit()
        db.refresh(alert)
        return {"id": alert.id, "name": alert.name}

    @app.post("/api/v1/alerts/{alert_id}/test")
    def alerts_test(alert_id: int, principal: Principal = Depends(require_permission("alerts", "write")), db=Depends(get_db)):
        alert = db.get(AlertRule, alert_id)
        if not alert or alert.organization_id != principal.organization_id:
            raise HTTPException(status_code=404, detail="Alert not found")
        return run_alert(db, principal, alert)

    @app.post("/api/v1/alerts/evaluate")
    def alerts_evaluate(principal: Principal = Depends(require_permission("alerts", "write")), db=Depends(get_db)):
        alerts = db.scalars(select(AlertRule).where(AlertRule.organization_id == principal.organization_id, AlertRule.enabled.is_(True))).all()
        return [run_alert(db, principal, alert) for alert in alerts]

    @app.get("/api/v1/alerts/{alert_id}/deliveries")
    def alerts_deliveries(alert_id: int, principal: Principal = Depends(require_permission("alerts", "read")), db=Depends(get_db)):
        alert = db.get(AlertRule, alert_id)
        if not alert or alert.organization_id != principal.organization_id:
            raise HTTPException(status_code=404, detail="Alert not found")
        deliveries = db.scalars(select(AlertDelivery).where(AlertDelivery.alert_rule_id == alert_id)).all()
        return [
            {
                "id": delivery.id,
                "status": delivery.status,
                "destination": delivery.destination,
                "payload": delivery.payload,
                "fired_at": delivery.fired_at,
            }
            for delivery in deliveries
        ]

    @app.get("/api/v1/pipelines")
    def pipelines_list(principal: Principal = Depends(require_permission("pipelines", "read")), db=Depends(get_db)):
        pipelines = db.scalars(select(Pipeline).where(Pipeline.organization_id == principal.organization_id)).all()
        return [
            {
                "id": pipeline.id,
                "name": pipeline.name,
                "source_type": pipeline.source_type,
                "schedule": pipeline.schedule,
                "definition": pipeline.definition,
                "enabled": pipeline.enabled,
            }
            for pipeline in pipelines
        ]

    @app.post("/api/v1/pipelines")
    def pipelines_create(payload: PipelineRequest, principal: Principal = Depends(require_permission("pipelines", "write")), db=Depends(get_db)):
        pipeline = Pipeline(
            organization_id=principal.organization_id,
            name=payload.name,
            source_type=payload.source_type,
            schedule=payload.schedule,
            definition=payload.definition,
            enabled=payload.enabled,
        )
        db.add(pipeline)
        write_audit_log(db, principal.organization_id, principal.user_id, "pipeline.create", "pipeline", payload.name)
        db.commit()
        db.refresh(pipeline)
        return {"id": pipeline.id, "name": pipeline.name}

    @app.post("/api/v1/pipelines/{pipeline_id}/run")
    def pipelines_run(pipeline_id: int, payload: list[dict] | None = None, principal: Principal = Depends(require_permission("pipelines", "write")), db=Depends(get_db)):
        return run_pipeline(db, principal, pipeline_id, payload)

    @app.get("/api/v1/pipelines/{pipeline_id}/runs")
    def pipelines_runs(pipeline_id: int, principal: Principal = Depends(require_permission("pipelines", "read")), db=Depends(get_db)):
        pipeline = db.get(Pipeline, pipeline_id)
        if not pipeline or pipeline.organization_id != principal.organization_id:
            raise HTTPException(status_code=404, detail="Pipeline not found")
        runs = db.scalars(select(PipelineRun).where(PipelineRun.pipeline_id == pipeline_id).order_by(PipelineRun.started_at.desc())).all()
        return [
            {
                "id": run.id,
                "status": run.status,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "stats": run.stats,
                "error_message": run.error_message,
            }
            for run in runs
        ]

    @app.get("/api/v1/saved-queries")
    def saved_queries_list(principal: Principal = Depends(require_permission("logs", "read")), db=Depends(get_db)):
        queries = db.scalars(select(SavedQuery).where(SavedQuery.organization_id == principal.organization_id)).all()
        return [
            {
                "id": query.id,
                "module": query.module,
                "name": query.name,
                "query_text": query.query_text,
                "params": query.params,
                "created_at": query.created_at,
            }
            for query in queries
        ]

    @app.post("/api/v1/saved-queries")
    def saved_queries_create(payload: SavedQueryRequest, principal: Principal = Depends(require_permission("logs", "read")), db=Depends(get_db)):
        query = SavedQuery(
            organization_id=principal.organization_id,
            module=payload.module,
            name=payload.name,
            query_text=payload.query_text,
            params=payload.params,
        )
        db.add(query)
        db.commit()
        db.refresh(query)
        return {"id": query.id, "name": query.name}

    return app
