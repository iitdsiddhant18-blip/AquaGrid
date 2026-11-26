"""Live Phase 4b end-to-end integration verifier against the 5-container Docker Compose stack."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from uuid import uuid4

import httpx

from src.config import get_settings
from src.services.replayer import ScadaReplayer


async def run_live_verification() -> dict[str, object]:
    settings = get_settings()
    run_tag = f"verify4b-{uuid4().hex[:8]}"

    async with httpx.AsyncClient(timeout=15.0) as client:
        # 1. Verify all 3 live microservices respond healthy over real container ports
        ing_health = (await client.get(f"{settings.ingestion_base_url}/health")).json()
        det_health = (await client.get(f"{settings.detection_base_url}/health")).json()
        alt_health = (await client.get(f"{settings.alerting_base_url}/health")).json()

        # 2. Let any prior queue traffic drain, then reset Detection state cleanly
        await asyncio.sleep(1.5)
        reset_resp = await client.post(f"{settings.detection_base_url}/api/v1/detector/reset")
        reset_resp.raise_for_status()

        alerts_before_resp = await client.get(f"{settings.alerting_base_url}/api/v1/alerts?limit=500")
        alerts_before_resp.raise_for_status()
        prior_alert_ids = {a["id"] for a in alerts_before_resp.json()["alerts"]}

        # 3. Replay 80 real 2019 SCADA frames spanning the Jan 15-16 p523 burst over live HTTP
        replayer = ScadaReplayer(settings=settings)
        replay_summary = await replayer.replay(
            start_step=settings.burst_demo_start_step,
            limit=settings.burst_demo_steps,
            tick_delay_sec=0.0,
            nonce_prefix=run_tag,
        )

        # 4. Wait for Detection (:8002) and Alerting (:8003) to process all 80 frames via RabbitMQ
        deadline = time.monotonic() + 30.0
        det_status: dict[str, object] = {}
        new_alerts: list[dict[str, object]] = []
        while time.monotonic() < deadline:
            det_status = (
                await client.get(f"{settings.detection_base_url}/api/v1/detector/status")
            ).json()
            alerts_now = (
                await client.get(f"{settings.alerting_base_url}/api/v1/alerts?limit=50")
            ).json()["alerts"]
            new_alerts = [a for a in alerts_now if a["id"] not in prior_alert_ids]
            if int(det_status.get("frames_processed", 0)) >= settings.burst_demo_steps and len(new_alerts) >= 1:
                break
            await asyncio.sleep(0.5)

        # 5. Verify Alerting API topology, evaluation report, Dijkstra route & alert acknowledgment
        topo = (await client.get(f"{settings.alerting_base_url}/api/v1/network/topology")).json()
        eval_rep = (await client.get(f"{settings.alerting_base_url}/api/v1/evaluation/report")).json()
        latest_live = (await client.get(f"{settings.alerting_base_url}/api/v1/live/latest")).json()

        ack_ok = False
        first_alert = new_alerts[0] if new_alerts else None
        route_check: dict[str, object] = {}
        if first_alert is not None:
            ack_resp = await client.patch(
                f"{settings.alerting_base_url}/api/v1/alerts/{first_alert['id']}/acknowledge"
            )
            ack_resp.raise_for_status()
            ack_ok = bool(ack_resp.json()["alert"]["acknowledged"])
            route_resp = await client.get(
                f"{settings.alerting_base_url}/api/v1/route/{first_alert['flagged_link_id']}"
            )
            route_resp.raise_for_status()
            route_check = route_resp.json()["route"]

    checks = {
        "ingestion_healthy": ing_health.get("status") == "ok",
        "detection_healthy": det_health.get("status") == "ok",
        "alerting_healthy": alt_health.get("status") == "ok" and bool(alt_health.get("postgres_ok")),
        "all_burst_frames_accepted": replay_summary["status_counts"]["ACCEPTED"] == settings.burst_demo_steps,
        "detection_processed_all_frames": int(det_status.get("frames_processed", 0)) >= settings.burst_demo_steps,
        "real_p523_burst_alert_persisted": len(new_alerts) >= 1,
        "alert_contains_valid_dijkstra_route": bool(
            first_alert and first_alert.get("route", {}).get("total_distance_m", 0) > 0
        ),
        "alert_acknowledgment_persisted": ack_ok,
        "topology_exact_ltown_counts": topo.get("num_nodes") == 785 and topo.get("num_edges") == 909,
        "evaluation_report_served": eval_rep["benchmark_2019_comparison"]["adaptive_edge_residual"]["tp"] == 20,
        "live_frame_received_by_alerting": latest_live.get("latest_frame") is not None,
    }

    return {
        "run_tag": run_tag,
        "services_health": {
            "ingestion": ing_health,
            "detection": det_health,
            "alerting": alt_health,
        },
        "replay_summary": replay_summary,
        "detection_status_after_replay": det_status,
        "new_alerts_persisted_count": len(new_alerts),
        "first_persisted_alert": {
            "id": first_alert["id"],
            "reading_timestamp": first_alert["reading_timestamp"],
            "flagged_link_id": first_alert["flagged_link_id"],
            "score": first_alert["score"],
            "route_total_distance_m": first_alert["route"]["total_distance_m"],
            "route_arrival_node": first_alert["route"]["arrival_node_id"],
            "route_hops": first_alert["route"]["hop_count"],
        }
        if first_alert
        else None,
        "on_demand_route_distance_m": route_check.get("total_distance_m"),
        "topology_summary": {
            "num_nodes": topo.get("num_nodes"),
            "num_edges": topo.get("num_edges"),
            "num_sensors": topo.get("num_sensors"),
        },
        "checks": checks,
        "all_checks_passed": all(checks.values()),
    }


def main() -> int:
    report = asyncio.run(run_live_verification())
    print("=== PHASE 4B: LIVE 5-CONTAINER DOCKER COMPOSE END-TO-END VERIFICATION ===")
    print(json.dumps(report, indent=2))
    return 0 if report["all_checks_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
