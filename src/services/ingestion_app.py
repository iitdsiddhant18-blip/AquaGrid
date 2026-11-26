"""FastAPI Ingestion Microservice: enforces security layer, logs verdicts to Postgres, queues valid telemetry."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import uuid4

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.config import Settings, get_settings
from src.messaging.rabbitmq import RabbitMQTelemetryPublisher, TelemetryPublisher
from src.security.schemas import (
    SignedTelemetryEnvelope,
    VerdictStatus,
    ViolationCode,
)
from src.security.tamper_simulator import (
    build_flatline_freeze_sequence,
    build_impossible_spike_attack,
    build_invalid_hmac_attack,
    build_out_of_range_attack,
    build_stale_timestamp_attack,
    build_unauthorized_gateway_attack,
    describe_attack_scenarios,
    make_valid_envelope,
)
from src.security.validator import TelemetrySecurityPipeline
from src.storage.postgres import AuditRepository, PostgresRepository

AUTH_VIOLATION_CODES = {
    ViolationCode.UNAUTHORIZED_GATEWAY,
    ViolationCode.TIMESTAMP_SKEW,
    ViolationCode.INVALID_HMAC,
    ViolationCode.REPLAY_NONCE,
}

TamperScenarioId = Literal[
    "invalid_hmac",
    "unauthorized_gateway",
    "stale_timestamp",
    "replay_nonce",
    "out_of_range_pressure",
    "impossible_spike",
    "flatline_freeze",
]


class TamperDemoRequest(BaseModel):
    scenario: TamperScenarioId
    target_sensor_id: str | None = Field(default=None)
    nonce_prefix: str = Field(default="tamper-demo", min_length=1, max_length=64)


def load_registered_pressure_sensors(settings: Settings) -> list[str]:
    """Read the verified 33 L-Town pressure sensor IDs from the processed 2019 Parquet schema."""
    pq_path = settings.processed_dir_path / "scada_2019_pressures.parquet"
    df_head = pd.read_parquet(pq_path).iloc[:1]
    return list(df_head.columns)


def _http_status_for_verdict(status: VerdictStatus, codes: Sequence[ViolationCode]) -> int:
    if status == VerdictStatus.ACCEPTED:
        return 202
    if any(code in AUTH_VIOLATION_CODES for code in codes):
        return 403
    return 422


def create_ingestion_app(
    settings: Settings | None = None,
    repository: AuditRepository | None = None,
    publisher: TelemetryPublisher | None = None,
    pipeline: TelemetrySecurityPipeline | None = None,
    expected_sensor_ids: Sequence[str] | None = None,
) -> FastAPI:
    """Factory creating the Ingestion Service FastAPI app with optional test dependency injection."""
    cfg = settings or get_settings()
    sensor_ids = (
        list(expected_sensor_ids)
        if expected_sensor_ids is not None
        else load_registered_pressure_sensors(cfg)
    )
    sec_pipeline = pipeline or TelemetrySecurityPipeline.from_settings(
        settings=cfg,
        expected_sensor_ids=sensor_ids,
    )
    repo: AuditRepository = repository or PostgresRepository(cfg.postgres_dsn)
    pub: TelemetryPublisher = publisher or RabbitMQTelemetryPublisher(
        amqp_url=cfg.rabbitmq_url,
        queue_name=cfg.rabbitmq_telemetry_queue,
    )

    state: dict[str, Any] = {
        "last_accepted_envelope": None,
        "sensor_ids": sensor_ids,
    }

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        repo.initialize()
        await pub.connect()
        try:
            yield
        finally:
            await pub.close()

    app = FastAPI(
        title="AquaGrid Ingestion Service",
        version="0.4.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "service": "aquagrid-ingestion",
            "status": "ok",
            "registered_sensors": len(sensor_ids),
            "flatline_exempt_sensors": sorted(sec_pipeline.flatline_exempt_sensors),
            "telemetry_queue": cfg.rabbitmq_telemetry_queue,
        }

    @app.post("/api/v1/telemetry")
    async def ingest_telemetry(envelope: SignedTelemetryEnvelope) -> JSONResponse:
        verdict = sec_pipeline.evaluate(envelope)
        audit_id = repo.record_verdict(verdict)

        queued = False
        if verdict.is_accepted:
            state["last_accepted_envelope"] = envelope
            await pub.publish_telemetry(
                {
                    "audit_id": audit_id,
                    "gateway_id": envelope.gateway_id,
                    "nonce": envelope.nonce,
                    "reading_timestamp": verdict.reading_timestamp.isoformat(),
                    "sent_at_utc": verdict.sent_at_utc.isoformat(),
                    "pressures": {k: float(v) for k, v in envelope.payload.pressures.items()},
                }
            )
            queued = True

        http_code = _http_status_for_verdict(
            verdict.status, [v.code for v in verdict.violations]
        )
        return JSONResponse(
            status_code=http_code,
            content={
                "audit_id": audit_id,
                "queued": queued,
                "verdict": verdict.model_dump(mode="json"),
            },
        )

    @app.get("/api/v1/audit/logs")
    async def get_audit_logs(
        limit: int = Query(default=50, ge=1, le=500),
        status: str | None = Query(default=None),
        nonce_prefix: str | None = Query(default=None),
    ) -> dict[str, Any]:
        logs = repo.list_audit_logs(limit=limit, status=status, nonce_prefix=nonce_prefix)
        return {"count": len(logs), "logs": logs}

    @app.get("/api/v1/audit/summary")
    async def get_audit_summary(
        nonce_prefix: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return repo.audit_summary(nonce_prefix=nonce_prefix)

    @app.get("/api/v1/security/scenarios")
    async def list_tamper_scenarios() -> dict[str, Any]:
        return {"scenarios": describe_attack_scenarios()}

    @app.post("/api/v1/security/tamper-demo")
    async def run_tamper_demo(req: TamperDemoRequest) -> dict[str, Any]:
        """Trigger a real tampering scenario against the security layer without polluting RabbitMQ."""
        non_exempt = [s for s in sensor_ids if s not in sec_pipeline.flatline_exempt_sensors]
        default_target = non_exempt[0] if non_exempt else sensor_ids[0]
        target = req.target_sensor_id or default_target
        if target not in sec_pipeline.expected_sensors:
            raise HTTPException(status_code=400, detail=f"Unknown target_sensor_id: {target}")

        now_utc = sec_pipeline.authenticator.current_utc()
        gateway = cfg.allowed_gateway_ids_list[0]
        live_last: SignedTelemetryEnvelope | None = state["last_accepted_envelope"]

        if live_last is not None:
            base_pressures = dict(live_last.payload.pressures)
            base_read_ts = live_last.payload.reading_timestamp
        else:
            base_pressures = {sid: 42.0 for sid in sensor_ids}
            base_read_ts = datetime(2019, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

        nonce = f"{req.nonce_prefix}-{req.scenario}-{uuid4().hex[:8]}"

        if req.scenario == "invalid_hmac":
            valid = make_valid_envelope(
                cfg.scada_hmac_secret, gateway, now_utc, nonce, base_read_ts, base_pressures
            )
            attack_env = build_invalid_hmac_attack(valid, target, delta_m=-6.0)
            verdict = sec_pipeline.evaluate(attack_env)

        elif req.scenario == "unauthorized_gateway":
            attack_env = build_unauthorized_gateway_attack(
                cfg.scada_hmac_secret, "rogue-gw-99", now_utc, nonce, base_read_ts, base_pressures
            )
            verdict = sec_pipeline.evaluate(attack_env)

        elif req.scenario == "stale_timestamp":
            attack_env = build_stale_timestamp_attack(
                cfg.scada_hmac_secret,
                gateway,
                now_utc,
                cfg.hmac_max_skew_seconds + 90,
                nonce,
                base_read_ts,
                base_pressures,
            )
            verdict = sec_pipeline.evaluate(attack_env)

        elif req.scenario == "out_of_range_pressure":
            attack_env = build_out_of_range_attack(
                cfg.scada_hmac_secret,
                gateway,
                now_utc,
                nonce,
                base_read_ts,
                base_pressures,
                target,
                impossible_pressure_m=-15.0,
            )
            verdict = sec_pipeline.evaluate(attack_env)

        elif req.scenario == "replay_nonce":
            if live_last is not None:
                verdict = sec_pipeline.evaluate(live_last)
                verdict = verdict.model_copy(update={"nonce": nonce})
            else:
                iso_pipe = TelemetrySecurityPipeline.from_settings(
                    settings=cfg, expected_sensor_ids=sensor_ids, now_fn=lambda: now_utc
                )
                probe = make_valid_envelope(
                    cfg.scada_hmac_secret, gateway, now_utc, nonce, base_read_ts, base_pressures
                )
                iso_pipe.evaluate(probe)
                verdict = iso_pipe.evaluate(probe)

        elif req.scenario == "impossible_spike":
            spike_delta = cfg.max_pressure_step_m + 10.0
            if live_last is not None:
                attack_env = build_impossible_spike_attack(
                    cfg.scada_hmac_secret,
                    gateway,
                    now_utc,
                    nonce,
                    base_read_ts + timedelta(minutes=5),
                    base_pressures,
                    target,
                    spike_delta_m=spike_delta,
                )
                verdict = sec_pipeline.evaluate(attack_env)
            else:
                iso_pipe = TelemetrySecurityPipeline.from_settings(
                    settings=cfg, expected_sensor_ids=sensor_ids, now_fn=lambda: now_utc
                )
                seed = make_valid_envelope(
                    cfg.scada_hmac_secret,
                    gateway,
                    now_utc,
                    f"{nonce}-seed",
                    base_read_ts,
                    base_pressures,
                )
                iso_pipe.evaluate(seed)
                attack_env = build_impossible_spike_attack(
                    cfg.scada_hmac_secret,
                    gateway,
                    now_utc,
                    nonce,
                    base_read_ts + timedelta(minutes=5),
                    base_pressures,
                    target,
                    spike_delta_m=spike_delta,
                )
                verdict = iso_pipe.evaluate(attack_env)

        else:  # flatline_freeze (isolated clone prevents publishing 23 dummy frames to RabbitMQ)
            clock_state = {"dt": now_utc}
            iso_pipe = TelemetrySecurityPipeline.from_settings(
                settings=cfg,
                expected_sensor_ids=sensor_ids,
                now_fn=lambda: clock_state["dt"],
            )
            seq = build_flatline_freeze_sequence(
                secret=cfg.scada_hmac_secret,
                gateway_id=gateway,
                start_sent_utc=now_utc,
                start_reading_ts=base_read_ts,
                frozen_pressures=base_pressures,
                target_sensor_id=target,
                num_steps=cfg.flatline_window_steps,
                nonce_prefix=nonce,
            )
            last_v = None
            for idx, env in enumerate(seq):
                clock_state["dt"] = now_utc + timedelta(seconds=idx)
                last_v = iso_pipe.evaluate(env)
            assert last_v is not None
            verdict = last_v

        audit_id = repo.record_verdict(verdict)
        return {
            "scenario": req.scenario,
            "target_sensor_id": target,
            "audit_id": audit_id,
            "queued": False,
            "verdict": verdict.model_dump(mode="json"),
        }

    return app


def get_app() -> FastAPI:
    """Lazy ASGI app factory for uvicorn (`uvicorn src.services.ingestion_app:get_app --factory`)."""
    return create_ingestion_app()
