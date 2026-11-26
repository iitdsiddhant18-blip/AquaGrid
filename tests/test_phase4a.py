"""Verification tests for Phase 4a: Ingestion FastAPI service, PRV exemption, audit logs & Replayer."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import warnings
warnings.filterwarnings("ignore", message=".*starlette.testclient.*")

import httpx
import pandas as pd
from fastapi.testclient import TestClient

from src.config import get_settings
from src.messaging.rabbitmq import InMemoryTelemetryPublisher
from src.security.auth import HmacReplayAuthenticator
from src.security.schemas import VerdictStatus, ViolationCode
from src.security.tamper_simulator import (
    build_flatline_freeze_sequence,
    build_impossible_spike_attack,
    build_invalid_hmac_attack,
    build_out_of_range_attack,
    describe_attack_scenarios,
    make_valid_envelope,
)
from src.security.validator import TelemetrySecurityPipeline
from src.services.ingestion_app import create_ingestion_app
from src.services.replayer import ScadaReplayer
from src.storage.postgres import InMemoryAuditRepository

TEST_SENSORS = ["n1", "n4", "n215"]
BASE_READ_TS = datetime(2019, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
BASE_PRESSURES = {"n1": 31.2, "n4": 35.8, "n215": 39.09}


def _make_test_app() -> tuple[TestClient, InMemoryAuditRepository, InMemoryTelemetryPublisher, object]:
    settings = get_settings()
    repo = InMemoryAuditRepository()
    pub = InMemoryTelemetryPublisher()
    app = create_ingestion_app(
        settings=settings,
        repository=repo,
        publisher=pub,
        expected_sensor_ids=TEST_SENSORS,
    )
    client = TestClient(app)
    return client, repo, pub, settings


def test_prv_exempt_sensor_n215_allows_flatline_while_non_exempt_sensor_still_flags() -> None:
    """Confirm PRV exemption works on n215 while flatline spoof detection remains enforced on n1."""
    base_now = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)
    clock = {"dt": base_now}
    secret = "test-secret-key-at-least-16-chars"

    def _build_pipe() -> TelemetrySecurityPipeline:
        auth = HmacReplayAuthenticator(
            secret=secret,
            allowed_gateway_ids=["gw-1"],
            max_skew_seconds=300,
            nonce_ttl_seconds=600,
            nonce_max_cache_size=100,
            now_fn=lambda: clock["dt"],
        )
        return TelemetrySecurityPipeline(
            authenticator=auth,
            expected_sensor_ids=TEST_SENSORS,
            pressure_min_valid_m=0.0,
            pressure_max_valid_m=120.0,
            max_pressure_step_m=15.0,
            flatline_window_steps=4,
            flatline_tolerance_m=1e-6,
            flatline_exempt_sensor_ids=["n215"],
        )

    # 1. Exempt PRV sensor n215 frozen for 4 steps -> all 4 ACCEPTED
    pipe_exempt = _build_pipe()
    seq_n215 = build_flatline_freeze_sequence(
        secret, "gw-1", base_now, BASE_READ_TS, BASE_PRESSURES, "n215", num_steps=4, nonce_prefix="ex"
    )
    verdicts_exempt = []
    for idx, env in enumerate(seq_n215):
        clock["dt"] = base_now + timedelta(seconds=idx)
        verdicts_exempt.append(pipe_exempt.evaluate(env))
    assert all(v.status == VerdictStatus.ACCEPTED for v in verdicts_exempt)

    # 2. Non-exempt sensor n1 frozen for 4 steps -> step 4 FLAGGED_SPOOF (FLATLINE_SENSOR)
    pipe_strict = _build_pipe()
    seq_n1 = build_flatline_freeze_sequence(
        secret, "gw-1", base_now, BASE_READ_TS, BASE_PRESSURES, "n1", num_steps=4, nonce_prefix="st"
    )
    verdicts_strict = []
    for idx, env in enumerate(seq_n1):
        clock["dt"] = base_now + timedelta(seconds=idx)
        verdicts_strict.append(pipe_strict.evaluate(env))
    assert verdicts_strict[3].status == VerdictStatus.FLAGGED_SPOOF
    assert [v.code for v in verdicts_strict[3].violations] == [ViolationCode.FLATLINE_SENSOR]


def test_ingestion_health_endpoint_reports_ready_status() -> None:
    client, _, _, settings = _make_test_app()
    with client:
        resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["registered_sensors"] == len(TEST_SENSORS)
    assert body["telemetry_queue"] == settings.rabbitmq_telemetry_queue
    assert "n215" in body["flatline_exempt_sensors"]


def test_ingestion_accepts_valid_signed_packet_logs_audit_and_publishes_to_queue() -> None:
    client, repo, pub, settings = _make_test_app()
    now_utc = datetime.now(timezone.utc)
    env = make_valid_envelope(
        settings.scada_hmac_secret,
        settings.allowed_gateway_ids_list[0],
        now_utc,
        "valid-nonce-0001",
        BASE_READ_TS,
        BASE_PRESSURES,
    )
    with client:
        resp = client.post("/api/v1/telemetry", json=env.model_dump(mode="json"))

    assert resp.status_code == 202
    body = resp.json()
    assert body["queued"] is True
    assert body["verdict"]["status"] == "ACCEPTED"
    assert len(pub.published) == 1
    assert pub.published[0]["nonce"] == "valid-nonce-0001"
    assert repo.audit_summary()["status_counts"]["ACCEPTED"] == 1


def test_ingestion_rejects_tampered_hmac_with_403_logs_audit_and_blocks_queue() -> None:
    client, repo, pub, settings = _make_test_app()
    now_utc = datetime.now(timezone.utc)
    valid = make_valid_envelope(
        settings.scada_hmac_secret,
        settings.allowed_gateway_ids_list[0],
        now_utc,
        "hmac-nonce-0001",
        BASE_READ_TS,
        BASE_PRESSURES,
    )
    tampered = build_invalid_hmac_attack(valid, "n1", delta_m=-5.0)
    with client:
        resp = client.post("/api/v1/telemetry", json=tampered.model_dump(mode="json"))

    assert resp.status_code == 403
    body = resp.json()
    assert body["queued"] is False
    assert body["verdict"]["status"] == "REJECTED"
    assert body["verdict"]["violations"][0]["code"] == "INVALID_HMAC"
    assert len(pub.published) == 0
    assert repo.audit_summary()["status_counts"]["REJECTED"] == 1


def test_ingestion_rejects_replayed_nonce_with_403_and_blocks_queue() -> None:
    client, repo, pub, settings = _make_test_app()
    now_utc = datetime.now(timezone.utc)
    env = make_valid_envelope(
        settings.scada_hmac_secret,
        settings.allowed_gateway_ids_list[0],
        now_utc,
        "replay-nonce-0001",
        BASE_READ_TS,
        BASE_PRESSURES,
    )
    payload = env.model_dump(mode="json")
    with client:
        r1 = client.post("/api/v1/telemetry", json=payload)
        r2 = client.post("/api/v1/telemetry", json=payload)

    assert r1.status_code == 202
    assert r2.status_code == 403
    assert r2.json()["queued"] is False
    assert r2.json()["verdict"]["violations"][0]["code"] == "REPLAY_NONCE"
    assert len(pub.published) == 1
    assert repo.audit_summary()["status_counts"]["REJECTED"] == 1


def test_ingestion_rejects_out_of_range_pressure_with_422_and_blocks_queue() -> None:
    client, repo, pub, settings = _make_test_app()
    now_utc = datetime.now(timezone.utc)
    bad = build_out_of_range_attack(
        settings.scada_hmac_secret,
        settings.allowed_gateway_ids_list[0],
        now_utc,
        "range-nonce-0001",
        BASE_READ_TS,
        BASE_PRESSURES,
        "n4",
        impossible_pressure_m=-9.0,
    )
    with client:
        resp = client.post("/api/v1/telemetry", json=bad.model_dump(mode="json"))

    assert resp.status_code == 422
    assert resp.json()["queued"] is False
    assert resp.json()["verdict"]["violations"][0]["code"] == "OUT_OF_RANGE_PRESSURE"
    assert len(pub.published) == 0
    assert repo.audit_summary()["status_counts"]["REJECTED"] == 1


def test_ingestion_flags_impossible_spike_with_422_and_blocks_queue() -> None:
    client, repo, pub, settings = _make_test_app()
    now_utc = datetime.now(timezone.utc)
    gw = settings.allowed_gateway_ids_list[0]
    seed = make_valid_envelope(
        settings.scada_hmac_secret, gw, now_utc, "spike-seed-0001", BASE_READ_TS, BASE_PRESSURES
    )
    spike = build_impossible_spike_attack(
        settings.scada_hmac_secret,
        gw,
        now_utc,
        "spike-atk-0001",
        BASE_READ_TS + timedelta(minutes=5),
        BASE_PRESSURES,
        "n1",
        spike_delta_m=settings.max_pressure_step_m + 10.0,
    )
    with client:
        r1 = client.post("/api/v1/telemetry", json=seed.model_dump(mode="json"))
        r2 = client.post("/api/v1/telemetry", json=spike.model_dump(mode="json"))

    assert r1.status_code == 202
    assert r2.status_code == 422
    assert r2.json()["queued"] is False
    assert r2.json()["verdict"]["status"] == "FLAGGED_SPOOF"
    assert r2.json()["verdict"]["violations"][0]["code"] == "IMPOSSIBLE_SPIKE"
    assert len(pub.published) == 1
    assert repo.audit_summary()["status_counts"]["FLAGGED_SPOOF"] == 1


def test_tamper_demo_endpoint_catches_all_7_attacks_without_polluting_queue() -> None:
    client, repo, pub, _ = _make_test_app()
    with client:
        for scenario in describe_attack_scenarios():
            resp = client.post(
                "/api/v1/security/tamper-demo",
                json={"scenario": scenario["id"], "nonce_prefix": "unit-demo"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["queued"] is False
            assert body["verdict"]["status"] == scenario["expected_status"]

    assert len(pub.published) == 0
    summary = repo.audit_summary(nonce_prefix="unit-demo")
    assert summary["total"] == 7
    assert summary["status_counts"]["REJECTED"] == 5
    assert summary["status_counts"]["FLAGGED_SPOOF"] == 2


def test_audit_logs_and_summary_endpoints_reflect_recorded_verdicts() -> None:
    client, _, _, settings = _make_test_app()
    now_utc = datetime.now(timezone.utc)
    gw = settings.allowed_gateway_ids_list[0]
    env_ok = make_valid_envelope(
        settings.scada_hmac_secret, gw, now_utc, "audit-ok-0001", BASE_READ_TS, BASE_PRESSURES
    )
    env_bad = build_invalid_hmac_attack(
        make_valid_envelope(
            settings.scada_hmac_secret, gw, now_utc, "audit-bad-0001", BASE_READ_TS, BASE_PRESSURES
        ),
        "n1",
    )
    with client:
        client.post("/api/v1/telemetry", json=env_ok.model_dump(mode="json"))
        client.post("/api/v1/telemetry", json=env_bad.model_dump(mode="json"))

        logs_resp = client.get("/api/v1/audit/logs?limit=10&status=REJECTED")
        sum_resp = client.get("/api/v1/audit/summary")

    assert logs_resp.status_code == 200
    assert logs_resp.json()["count"] == 1
    assert logs_resp.json()["logs"][0]["nonce"] == "audit-bad-0001"
    assert sum_resp.status_code == 200
    assert sum_resp.json()["total"] == 2
    assert sum_resp.json()["status_counts"]["ACCEPTED"] == 1
    assert sum_resp.json()["status_counts"]["REJECTED"] == 1


def test_scada_replayer_streams_real_2019_frames_to_ingestion_api() -> None:
    """Stream 30 real 2019 BattLeDIM frames (33 sensors, incl. n215) through Replayer -> Ingestion."""
    settings = get_settings()
    p2019_head = pd.read_parquet(settings.processed_dir_path / "scada_2019_pressures.parquet").iloc[:30]
    repo = InMemoryAuditRepository()
    pub = InMemoryTelemetryPublisher()
    app = create_ingestion_app(
        settings=settings,
        repository=repo,
        publisher=pub,
        expected_sensor_ids=list(p2019_head.columns),
    )

    replayer = ScadaReplayer(
        settings=settings,
        pressures_df=p2019_head,
        transport=httpx.ASGITransport(app=app),
    )
    summary = asyncio.run(replayer.replay(start_step=0, limit=30, tick_delay_sec=0.0, nonce_prefix="rp-test"))

    assert summary["frames_sent"] == 30
    assert summary["queued_count"] == 30
    assert summary["status_counts"]["ACCEPTED"] == 30
    assert summary["status_counts"]["REJECTED"] == 0
    assert summary["status_counts"]["FLAGGED_SPOOF"] == 0
    assert len(pub.published) == 30
    assert repo.audit_summary(nonce_prefix="rp-test")["total"] == 30
