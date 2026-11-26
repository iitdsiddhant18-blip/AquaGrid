"""Live Phase 4a integration verifier against real Docker PostgreSQL and RabbitMQ containers."""

from __future__ import annotations

import asyncio
import json
import sys
from uuid import uuid4

import httpx

from src.config import get_settings
from src.messaging.rabbitmq import RabbitMQTelemetryPublisher
from src.security.tamper_simulator import describe_attack_scenarios
from src.services.ingestion_app import create_ingestion_app
from src.services.replayer import ScadaReplayer
from src.storage.postgres import PostgresRepository


async def run_live_verification() -> dict[str, object]:
    settings = get_settings()
    run_tag = f"verify4a-{uuid4().hex[:8]}"

    repo = PostgresRepository(settings.postgres_dsn)
    repo.initialize()
    pg_ok = repo.ping()
    if not pg_ok:
        raise RuntimeError("PostgreSQL ping failed.")

    pub = RabbitMQTelemetryPublisher(
        amqp_url=settings.rabbitmq_url,
        queue_name=settings.rabbitmq_telemetry_queue,
    )
    await pub.connect()
    purged_before = await pub.purge_queue()

    app = create_ingestion_app(
        settings=settings,
        repository=repo,
        publisher=pub,
    )
    transport = httpx.ASGITransport(app=app)

    # 1. Replay 50 real 2019 SCADA frames (includes PRV-regulated n215)
    replayer = ScadaReplayer(settings=settings, transport=transport)
    replay_summary = await replayer.replay(
        start_step=0,
        limit=settings.replayer_default_limit,
        tick_delay_sec=0.0,
        nonce_prefix=run_tag,
    )

    # 2. Trigger all 7 real tamper attacks against the live Ingestion Service
    tamper_results: list[dict[str, object]] = []
    async with httpx.AsyncClient(transport=transport, base_url=settings.ingestion_base_url) as client:
        health_resp = await client.get("/health")
        health_resp.raise_for_status()
        health_data = health_resp.json()

        for scenario_info in describe_attack_scenarios():
            resp = await client.post(
                "/api/v1/security/tamper-demo",
                json={"scenario": scenario_info["id"], "nonce_prefix": run_tag},
            )
            resp.raise_for_status()
            body = resp.json()
            actual = body["verdict"]["status"]
            tamper_results.append(
                {
                    "scenario": scenario_info["id"],
                    "expected_status": scenario_info["expected_status"],
                    "actual_status": actual,
                    "caught": actual == scenario_info["expected_status"],
                    "queued": body["queued"],
                    "audit_id": body["audit_id"],
                }
            )

    # 3. Inspect real PostgreSQL audit summary and real RabbitMQ queue depth
    pg_summary = repo.audit_summary(nonce_prefix=run_tag)
    pg_recent = repo.list_audit_logs(limit=5, nonce_prefix=run_tag)
    rmq_count = await pub.queue_message_count()
    await pub.close()

    expected_frames = settings.replayer_default_limit
    checks = {
        "postgres_ping": pg_ok,
        "all_replayed_frames_accepted": replay_summary["status_counts"]["ACCEPTED"] == expected_frames,
        "all_7_tamper_attacks_caught": all(r["caught"] for r in tamper_results),
        "zero_tamper_attacks_queued": all(r["queued"] is False for r in tamper_results),
        "postgres_recorded_exact_total": pg_summary["total"] == expected_frames + 7,
        "postgres_recorded_exact_accepted": pg_summary["status_counts"]["ACCEPTED"] == expected_frames,
        "postgres_recorded_exact_rejected": pg_summary["status_counts"]["REJECTED"] == 5,
        "postgres_recorded_exact_spoof": pg_summary["status_counts"]["FLAGGED_SPOOF"] == 2,
        "rabbitmq_holds_only_accepted_messages": rmq_count == expected_frames,
    }

    report = {
        "run_tag": run_tag,
        "health": health_data,
        "rabbitmq_purged_before": purged_before,
        "replay_summary": replay_summary,
        "tamper_demo_results": tamper_results,
        "postgres_audit_summary_for_run": pg_summary,
        "postgres_recent_sample_count": len(pg_recent),
        "rabbitmq_queue_message_count": rmq_count,
        "checks": checks,
        "all_checks_passed": all(checks.values()),
    }
    return report


def main() -> int:
    report = asyncio.run(run_live_verification())
    print("=== PHASE 4A: LIVE DOCKER POSTGRES + RABBITMQ + INGESTION VERIFICATION ===")
    print(json.dumps(report, indent=2))
    return 0 if report["all_checks_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
