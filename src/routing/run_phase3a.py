"""CLI runner for Phase 3a: compute Dijkstra repair routes for all 2019 flagged leak alerts."""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

from src.config import Settings, get_settings
from src.data.graph_loader import load_network_graph
from src.routing.dijkstra import RepairDispatchRouter


def run_phase3a_routing(settings: Settings | None = None) -> dict[str, Any]:
    """Load L-TOWN.inp + 2019 adaptive edge alerts, compute Dijkstra routes, and save JSON."""
    cfg = settings or get_settings()
    t0 = time.perf_counter()

    graph, _ = load_network_graph(
        cfg.epanet_inp_path,
        min_non_pipe_length_m=cfg.min_non_pipe_link_length_m,
        forbidden_patterns=cfg.forbidden_patterns_list,
    )
    events_df = pd.read_parquet(cfg.adaptive_edge_events_2019_path)

    router = RepairDispatchRouter(
        graph=graph,
        default_depot_node_id=cfg.repair_depot_node_id,
        crew_speed_kmh=cfg.repair_crew_speed_kmh,
    )

    routed_events: list[dict[str, Any]] = []
    unique_links: set[str] = set()
    total_distances: list[float] = []
    etas: list[float] = []
    hops: list[int] = []

    for _, row in events_df.iterrows():
        link_id = str(row["flagged_link_id"])
        route = router.route_to_link(link_id)
        unique_links.add(link_id)
        total_distances.append(route.total_distance_m)
        etas.append(route.estimated_travel_minutes)
        hops.append(route.hop_count)
        routed_events.append(
            {
                "event_id": int(row["event_id"]),
                "timestamp": str(row["timestamp"]),
                "flagged_link_id": link_id,
                "score": round(float(row["score"]), 4),
                "route": route.to_dict(),
            }
        )

    elapsed_s = time.perf_counter() - t0
    summary: dict[str, Any] = {
        "depot_node_id": cfg.repair_depot_node_id,
        "crew_speed_kmh": cfg.repair_crew_speed_kmh,
        "total_events_routed": len(routed_events),
        "unique_flagged_links_routed": len(unique_links),
        "distance_m": {
            "min": round(float(np.min(total_distances)), 2) if total_distances else None,
            "median": round(float(np.median(total_distances)), 2) if total_distances else None,
            "max": round(float(np.max(total_distances)), 2) if total_distances else None,
        },
        "eta_minutes": {
            "min": round(float(np.min(etas)), 3) if etas else None,
            "median": round(float(np.median(etas)), 3) if etas else None,
            "max": round(float(np.max(etas)), 3) if etas else None,
        },
        "hop_count": {
            "min": int(np.min(hops)) if hops else None,
            "median": round(float(np.median(hops)), 1) if hops else None,
            "max": int(np.max(hops)) if hops else None,
        },
        "elapsed_seconds": round(elapsed_s, 4),
    }

    payload = {
        "summary": summary,
        "routes": routed_events,
    }
    cfg.processed_dir_path.mkdir(parents=True, exist_ok=True)
    cfg.dispatch_routes_2019_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    payload = run_phase3a_routing()
    print("=== PHASE 3A: DIJKSTRA REPAIR-DISPATCH SUMMARY (2019 ALERTS) ===")
    print(json.dumps(payload["summary"], indent=2))
    print("\n=== SAMPLE DISPATCH ROUTES (FIRST 3 EVENTS, COMPACT) ===")
    samples = []
    for item in payload["routes"][:3]:
        r = item["route"]
        samples.append(
            {
                "event_id": item["event_id"],
                "timestamp": item["timestamp"],
                "flagged_link_id": item["flagged_link_id"],
                "depot_node_id": r["depot_node_id"],
                "arrival_node_id": r["arrival_node_id"],
                "hop_count": r["hop_count"],
                "distance_to_endpoint_m": r["distance_to_endpoint_m"],
                "pipe_length_m": r["pipe_length_m"],
                "total_distance_m": r["total_distance_m"],
                "estimated_travel_minutes": r["estimated_travel_minutes"],
                "first_3_nodes": r["node_path"][:3],
                "last_3_nodes": r["node_path"][-3:],
            }
        )
    print(json.dumps(samples, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
