"""PostgreSQL schema initialization and repositories for security audit logs & leak alerts."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row

from src.security.schemas import SecurityVerdict, VerdictStatus, ensure_utc

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS security_audit_logs (
    id BIGSERIAL PRIMARY KEY,
    evaluated_at_utc TIMESTAMPTZ NOT NULL,
    reading_timestamp TIMESTAMPTZ NOT NULL,
    sent_at_utc TIMESTAMPTZ NOT NULL,
    gateway_id TEXT NOT NULL,
    nonce TEXT NOT NULL,
    status TEXT NOT NULL,
    violation_codes TEXT[] NOT NULL DEFAULT '{}',
    details JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_audit_evaluated_at ON security_audit_logs (evaluated_at_utc DESC);
CREATE INDEX IF NOT EXISTS idx_audit_status ON security_audit_logs (status);

CREATE TABLE IF NOT EXISTS leak_alerts (
    id BIGSERIAL PRIMARY KEY,
    detected_at_utc TIMESTAMPTZ NOT NULL,
    reading_timestamp TIMESTAMPTZ NOT NULL,
    detector_name TEXT NOT NULL,
    flagged_link_id TEXT NOT NULL,
    score DOUBLE PRECISION NOT NULL,
    route_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    acknowledged BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_alerts_detected_at ON leak_alerts (detected_at_utc DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_reading_ts ON leak_alerts (reading_timestamp DESC);
"""


class AuditRepository(Protocol):
    """Repository interface for security audit logs and leak alerts."""

    def initialize(self) -> None: ...

    def ping(self) -> bool: ...

    def record_verdict(self, verdict: SecurityVerdict) -> int: ...

    def list_audit_logs(
        self,
        limit: int = 50,
        status: str | None = None,
        nonce_prefix: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def audit_summary(self, nonce_prefix: str | None = None) -> dict[str, Any]: ...

    def record_alert(
        self,
        detected_at_utc: datetime,
        reading_timestamp: datetime,
        detector_name: str,
        flagged_link_id: str,
        score: float,
        route: dict[str, Any],
    ) -> dict[str, Any]: ...

    def list_alerts(
        self,
        limit: int = 50,
        acknowledged: bool | None = None,
    ) -> list[dict[str, Any]]: ...

    def acknowledge_alert(self, alert_id: int) -> dict[str, Any] | None: ...

    def alert_summary(self) -> dict[str, Any]: ...


class PostgresRepository:
    """Synchronous psycopg3 repository (safe on Windows ProactorEventLoop and Linux Docker)."""

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.dsn, autocommit=True)

    def initialize(self) -> None:
        """Create AquaGrid tables and indexes idempotently."""
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA_SQL)

    def ping(self) -> bool:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                row = cur.fetchone()
                return bool(row and row[0] == 1)

    def record_verdict(self, verdict: SecurityVerdict) -> int:
        codes = [v.code.value for v in verdict.violations]
        details_json = json.dumps([v.model_dump(mode="json") for v in verdict.violations])
        sql = """
        INSERT INTO security_audit_logs (
            evaluated_at_utc, reading_timestamp, sent_at_utc,
            gateway_id, nonce, status, violation_codes, details
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        RETURNING id
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    sql,
                    (
                        verdict.evaluated_at_utc,
                        verdict.reading_timestamp,
                        verdict.sent_at_utc,
                        verdict.gateway_id,
                        verdict.nonce,
                        verdict.status.value,
                        codes,
                        details_json,
                    ),
                )
                row = cur.fetchone()
                assert row is not None
                return int(row[0])

    def list_audit_logs(
        self,
        limit: int = 50,
        status: str | None = None,
        nonce_prefix: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status = %s")
            params.append(status)
        if nonce_prefix:
            clauses.append("nonce LIKE %s")
            params.append(f"{nonce_prefix}%")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
        SELECT id, evaluated_at_utc, reading_timestamp, sent_at_utc,
               gateway_id, nonce, status, violation_codes, details
        FROM security_audit_logs
        {where_sql}
        ORDER BY id DESC
        LIMIT %s
        """
        params.append(int(limit))

        with self._connect() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(sql, tuple(params))
                rows = cur.fetchall()

        results: list[dict[str, Any]] = []
        for r in rows:
            results.append(
                {
                    "id": int(r["id"]),
                    "evaluated_at_utc": r["evaluated_at_utc"].isoformat(),
                    "reading_timestamp": r["reading_timestamp"].isoformat(),
                    "sent_at_utc": r["sent_at_utc"].isoformat(),
                    "gateway_id": str(r["gateway_id"]),
                    "nonce": str(r["nonce"]),
                    "status": str(r["status"]),
                    "violation_codes": list(r["violation_codes"] or []),
                    "details": r["details"] if isinstance(r["details"], list) else [],
                }
            )
        return results

    def audit_summary(self, nonce_prefix: str | None = None) -> dict[str, Any]:
        where_sql = "WHERE nonce LIKE %s" if nonce_prefix else ""
        params = (f"{nonce_prefix}%",) if nonce_prefix else ()

        status_counts = {s.value: 0 for s in VerdictStatus}
        violation_counts: dict[str, int] = {}

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT status, COUNT(*) FROM security_audit_logs {where_sql} GROUP BY status",
                    params,
                )
                for status_val, cnt in cur.fetchall():
                    status_counts[str(status_val)] = int(cnt)

                cur.execute(
                    f"""
                    SELECT code, COUNT(*)
                    FROM security_audit_logs, unnest(violation_codes) AS code
                    {where_sql}
                    GROUP BY code
                    """,
                    params,
                )
                for code_val, cnt in cur.fetchall():
                    violation_counts[str(code_val)] = int(cnt)

        return {
            "total": sum(status_counts.values()),
            "status_counts": status_counts,
            "violation_counts": violation_counts,
        }

    @staticmethod
    def _format_alert_row(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": int(r["id"]),
            "detected_at_utc": r["detected_at_utc"].isoformat(),
            "reading_timestamp": r["reading_timestamp"].isoformat(),
            "detector_name": str(r["detector_name"]),
            "flagged_link_id": str(r["flagged_link_id"]),
            "score": round(float(r["score"]), 4),
            "route": r["route_json"] if isinstance(r["route_json"], dict) else {},
            "acknowledged": bool(r["acknowledged"]),
        }

    def record_alert(
        self,
        detected_at_utc: datetime,
        reading_timestamp: datetime,
        detector_name: str,
        flagged_link_id: str,
        score: float,
        route: dict[str, Any],
    ) -> dict[str, Any]:
        sql = """
        INSERT INTO leak_alerts (
            detected_at_utc, reading_timestamp, detector_name,
            flagged_link_id, score, route_json, acknowledged
        )
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, FALSE)
        RETURNING id, detected_at_utc, reading_timestamp, detector_name,
                  flagged_link_id, score, route_json, acknowledged
        """
        with self._connect() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    sql,
                    (
                        ensure_utc(detected_at_utc),
                        ensure_utc(reading_timestamp),
                        str(detector_name),
                        str(flagged_link_id),
                        float(score),
                        json.dumps(route),
                    ),
                )
                row = cur.fetchone()
                assert row is not None
                return self._format_alert_row(row)

    def list_alerts(
        self,
        limit: int = 50,
        acknowledged: bool | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if acknowledged is not None:
            clauses.append("acknowledged = %s")
            params.append(bool(acknowledged))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
        SELECT id, detected_at_utc, reading_timestamp, detector_name,
               flagged_link_id, score, route_json, acknowledged
        FROM leak_alerts
        {where_sql}
        ORDER BY id DESC
        LIMIT %s
        """
        params.append(int(limit))
        with self._connect() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(sql, tuple(params))
                rows = cur.fetchall()
        return [self._format_alert_row(r) for r in rows]

    def acknowledge_alert(self, alert_id: int) -> dict[str, Any] | None:
        sql = """
        UPDATE leak_alerts
        SET acknowledged = TRUE
        WHERE id = %s
        RETURNING id, detected_at_utc, reading_timestamp, detector_name,
                  flagged_link_id, score, route_json, acknowledged
        """
        with self._connect() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(sql, (int(alert_id),))
                row = cur.fetchone()
        return self._format_alert_row(row) if row is not None else None

    def alert_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT acknowledged, COUNT(*) FROM leak_alerts GROUP BY acknowledged"
                )
                counts = {False: 0, True: 0}
                for ack_val, cnt in cur.fetchall():
                    counts[bool(ack_val)] = int(cnt)
        return {
            "total": counts[False] + counts[True],
            "unacknowledged": counts[False],
            "acknowledged": counts[True],
        }


class InMemoryAuditRepository:
    """In-memory repository used by fast, deterministic FastAPI unit tests."""

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []
        self._alerts: list[dict[str, Any]] = []

    def initialize(self) -> None:
        return None

    def ping(self) -> bool:
        return True

    def record_verdict(self, verdict: SecurityVerdict) -> int:
        row_id = len(self._rows) + 1
        self._rows.append(
            {
                "id": row_id,
                "evaluated_at_utc": verdict.evaluated_at_utc.isoformat(),
                "reading_timestamp": verdict.reading_timestamp.isoformat(),
                "sent_at_utc": verdict.sent_at_utc.isoformat(),
                "gateway_id": verdict.gateway_id,
                "nonce": verdict.nonce,
                "status": verdict.status.value,
                "violation_codes": [v.code.value for v in verdict.violations],
                "details": [v.model_dump(mode="json") for v in verdict.violations],
            }
        )
        return row_id

    def list_audit_logs(
        self,
        limit: int = 50,
        status: str | None = None,
        nonce_prefix: str | None = None,
    ) -> list[dict[str, Any]]:
        filtered = self._rows
        if status:
            filtered = [r for r in filtered if r["status"] == status]
        if nonce_prefix:
            filtered = [r for r in filtered if r["nonce"].startswith(nonce_prefix)]
        return list(reversed(filtered))[: int(limit)]

    def audit_summary(self, nonce_prefix: str | None = None) -> dict[str, Any]:
        filtered = self._rows
        if nonce_prefix:
            filtered = [r for r in filtered if r["nonce"].startswith(nonce_prefix)]
        status_counts = {s.value: 0 for s in VerdictStatus}
        v_counter: Counter[str] = Counter()
        for row in filtered:
            status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
            for code in row["violation_codes"]:
                v_counter[code] += 1
        return {
            "total": sum(status_counts.values()),
            "status_counts": status_counts,
            "violation_counts": dict(v_counter),
        }

    def record_alert(
        self,
        detected_at_utc: datetime,
        reading_timestamp: datetime,
        detector_name: str,
        flagged_link_id: str,
        score: float,
        route: dict[str, Any],
    ) -> dict[str, Any]:
        alert = {
            "id": len(self._alerts) + 1,
            "detected_at_utc": ensure_utc(detected_at_utc).isoformat(),
            "reading_timestamp": ensure_utc(reading_timestamp).isoformat(),
            "detector_name": str(detector_name),
            "flagged_link_id": str(flagged_link_id),
            "score": round(float(score), 4),
            "route": dict(route),
            "acknowledged": False,
        }
        self._alerts.append(alert)
        return dict(alert)

    def list_alerts(
        self,
        limit: int = 50,
        acknowledged: bool | None = None,
    ) -> list[dict[str, Any]]:
        filtered = self._alerts
        if acknowledged is not None:
            filtered = [a for a in filtered if a["acknowledged"] is bool(acknowledged)]
        return [dict(a) for a in reversed(filtered)][: int(limit)]

    def acknowledge_alert(self, alert_id: int) -> dict[str, Any] | None:
        for alert in self._alerts:
            if alert["id"] == int(alert_id):
                alert["acknowledged"] = True
                return dict(alert)
        return None

    def alert_summary(self) -> dict[str, Any]:
        ack = sum(1 for a in self._alerts if a["acknowledged"])
        total = len(self._alerts)
        return {"total": total, "unacknowledged": total - ack, "acknowledged": ack}
