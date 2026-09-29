from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import AlertDelivery, AlertRule
from app.security import Principal, utcnow
from app.schemas import MetricsQueryRequest, SearchRequest, TraceSearchRequest
from app.services.queries import query_metrics, search_logs, search_traces


def compare(operator: str, value: float, threshold: float) -> bool:
    return {
        "gt": value > threshold,
        "gte": value >= threshold,
        "lt": value < threshold,
        "lte": value <= threshold,
        "eq": value == threshold,
    }.get(operator, False)


def evaluate_alert_rule(db: Session, principal: Principal, alert: AlertRule) -> dict:
    condition = alert.condition
    operator = condition.get("operator", "gte")
    threshold = float(condition.get("threshold", 1))
    if alert.module == "logs":
        req = SearchRequest(
            start_time=datetime.fromisoformat(condition["start_time"]),
            end_time=datetime.fromisoformat(condition["end_time"]),
            stream=condition.get("stream"),
            text=condition.get("text"),
            filters=condition.get("filters", {}),
            limit=condition.get("limit", 100),
        )
        result = search_logs(db, principal, req, scan_cap=50_000, row_cap=1_000)
        value = float(len(result["results"]))
    elif alert.module == "metrics":
        req = MetricsQueryRequest(
            start_time=datetime.fromisoformat(condition["start_time"]),
            end_time=datetime.fromisoformat(condition["end_time"]),
            metric_name=condition["metric_name"],
            filters=condition.get("filters", {}),
            aggregate=condition.get("aggregate", "avg"),
            group_by=condition.get("group_by", []),
            step_seconds=condition.get("step_seconds", 60),
            limit=condition.get("limit", 500),
        )
        result = query_metrics(db, principal, req, scan_cap=50_000, row_cap=1_000)
        series = result["series"]
        value = float(series[-1]["value"] if series else 0.0)
    else:
        req = TraceSearchRequest(
            start_time=datetime.fromisoformat(condition["start_time"]),
            end_time=datetime.fromisoformat(condition["end_time"]),
            service_name=condition.get("service_name"),
            operation_name=condition.get("operation_name"),
            status=condition.get("status"),
            min_duration_ms=condition.get("min_duration_ms"),
            max_duration_ms=condition.get("max_duration_ms"),
            filters=condition.get("filters", {}),
            limit=condition.get("limit", 100),
        )
        result = search_traces(db, principal, req, scan_cap=50_000, row_cap=1_000)
        durations = [float(item["duration_ms"]) for item in result["results"]]
        value = max(durations) if durations else 0.0
    triggered = compare(operator, value, threshold)
    return {"triggered": triggered, "value": value, "threshold": threshold, "operator": operator}


def dispatch_notifications(db: Session, alert: AlertRule, evaluation: dict) -> dict:
    fingerprint = f"{alert.id}:{evaluation['value']}:{evaluation['threshold']}:{evaluation['operator']}"
    now = utcnow()
    last_fired_at = alert.last_fired_at
    if last_fired_at and last_fired_at.tzinfo is None:
        last_fired_at = last_fired_at.replace(tzinfo=timezone.utc)
    if (
        alert.last_fired_fingerprint == fingerprint
        and last_fired_at
        and (now - last_fired_at).total_seconds() <= alert.dedupe_window_seconds
    ):
        return {"deduped": True, "deliveries": []}
    deliveries = []
    payload = {"alert": alert.name, "evaluation": evaluation, "fired_at": now.isoformat()}
    for channel in alert.notifications:
        destination = channel.get("target", "unknown")
        status_value = "simulated"
        channel_type = channel.get("type", "webhook")
        if channel_type in {"webhook", "slack"} and destination.startswith("http"):
            req = urllib.request.Request(
                destination,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=2).read()
                status_value = "sent"
            except (urllib.error.URLError, TimeoutError):
                status_value = "failed"
        delivery = AlertDelivery(
            alert_rule_id=alert.id,
            status=status_value,
            destination=destination,
            fingerprint=fingerprint,
            payload=payload,
        )
        db.add(delivery)
        deliveries.append({"destination": destination, "status": status_value})
    alert.last_fired_fingerprint = fingerprint
    alert.last_fired_at = now
    db.commit()
    return {"deduped": False, "deliveries": deliveries}


def run_alert(db: Session, principal: Principal, alert: AlertRule) -> dict:
    evaluation = evaluate_alert_rule(db, principal, alert)
    if not evaluation["triggered"]:
        return {"triggered": False, "evaluation": evaluation, "deliveries": []}
    notification_result = dispatch_notifications(db, alert, evaluation)
    return {"triggered": True, "evaluation": evaluation, **notification_result}
