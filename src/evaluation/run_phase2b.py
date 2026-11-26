"""CLI runner for Phase 2b: 2018 leak-free threshold selection + blind 2019 BattLeDIM evaluation."""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import pandas as pd

from src.config import Settings, get_settings
from src.data.graph_loader import load_network_graph
from src.data.hydraulic_baseline import get_verified_day_offset
from src.detection.calibration import SensorResidualCalibrator, compute_raw_sensor_residuals
from src.detection.edge_residual import EdgeResidualDetector, extract_alarm_episodes
from src.detection.hotelling_t2 import HotellingT2Detector, build_sensor_to_incident_link_map
from src.detection.laplacian import GraphHarmonicInterpolator
from src.evaluation.battledim_scorer import (
    PipeDistanceLookup,
    evaluate_battledim_events,
    select_best_alpha,
)


def _compact_metrics(result: dict[str, Any], alpha: float | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "total_events": result["total_predicted_events"],
        "tp": result["tp"],
        "fp": result["fp"],
        "fn": result["fn"],
        "precision": result["precision"],
        "recall_tpr": result["recall_tpr"],
        "f1_score": result["f1_score"],
        "median_delay_h": result["median_detection_delay_hours"],
        "new_year_tp": result["new_leaks_started_in_year"]["tp"],
        "new_year_total": result["new_leaks_started_in_year"]["total"],
        "new_year_recall": result["new_leaks_started_in_year"]["recall_tpr"],
    }
    if alpha is not None:
        row["alpha"] = float(alpha)
    return row


def run_phase2b_evaluation(settings: Settings | None = None) -> dict[str, Any]:
    """Select operating alpha strictly on 2018 leaks, then evaluate frozen detectors on 2019."""
    cfg = settings or get_settings()
    t0 = time.perf_counter()

    graph, _ = load_network_graph(
        cfg.epanet_inp_path,
        min_non_pipe_length_m=cfg.min_non_pipe_link_length_m,
        forbidden_patterns=cfg.forbidden_patterns_list,
    )
    dist_lookup = PipeDistanceLookup(graph)

    weekly_baseline = pd.read_parquet(cfg.baseline_weekly_path)
    p2018 = pd.read_parquet(cfg.processed_dir_path / "scada_2018_pressures.parquet")
    p2019 = pd.read_parquet(cfg.processed_dir_path / "scada_2019_pressures.parquet")
    leaks_all = pd.read_parquet(cfg.leak_events_parquet_path)

    gt_2018 = leaks_all[leaks_all["active_in_2018"]].reset_index(drop=True)
    gt_2019 = leaks_all[leaks_all["active_in_2019"]].reset_index(drop=True)

    offset_2018 = get_verified_day_offset(cfg.baseline_metadata_path, 2018)
    offset_2019 = get_verified_day_offset(cfg.baseline_metadata_path, 2019)

    raw_2018 = compute_raw_sensor_residuals(weekly_baseline, p2018, cfg.timestep_minutes, offset_2018)
    raw_2019 = compute_raw_sensor_residuals(weekly_baseline, p2019, cfg.timestep_minutes, offset_2019)

    calibrator = SensorResidualCalibrator(
        timestep_minutes=cfg.timestep_minutes,
        profile_period=cfg.calibration_profile_period,
    ).fit(raw_2018, day_offset=offset_2018)

    calib_2018 = calibrator.transform(raw_2018, day_offset=offset_2018)
    calib_2019 = calibrator.transform(raw_2019, day_offset=offset_2019)

    sensor_nodes = list(p2018.columns)
    interpolator = GraphHarmonicInterpolator(
        graph=graph,
        sensor_nodes=sensor_nodes,
        operator_norm_eps=cfg.laplacian_operator_norm_eps,
    )
    sensor_to_link = build_sensor_to_incident_link_map(graph, sensor_nodes)

    alpha_grid = cfg.eval_alpha_grid_list
    cooldown_steps = cfg.alarm_cooldown_steps
    max_dist_m = cfg.battledim_max_distance_m

    # 1. Fit Adaptive Edge-Residual Detector strictly on 2018 & select alpha on 2018 historical leaks
    adaptive_edge = EdgeResidualDetector(
        interpolator=interpolator,
        window_steps=cfg.adaptive_short_window_steps,
        baseline_window_steps=cfg.adaptive_baseline_window_steps,
        require_positive_drop=True,
        alpha=alpha_grid[0],
        persistence_steps=cfg.alarm_persistence_steps,
        min_edge_mad_m=cfg.min_edge_mad_m,
    ).fit(calib_2018)

    edge_sweep_2018: list[dict[str, Any]] = []
    for alpha in alpha_grid:
        ev_2018 = adaptive_edge.detect_events(
            calib_2018,
            pipe_distance_fn=dist_lookup.distance_m,
            cooldown_steps=cooldown_steps,
            cooldown_radius_m=max_dist_m,
            alpha=alpha,
        )
        res_2018 = evaluate_battledim_events(ev_2018, gt_2018, dist_lookup.distance_m, max_dist_m, 2018)
        edge_sweep_2018.append(_compact_metrics(res_2018, alpha=alpha))

    best_edge_2018 = select_best_alpha(edge_sweep_2018)
    selected_edge_alpha = float(best_edge_2018["alpha"])

    # 2. Fit Adaptive Hotelling's T² strictly on 2018 & select alpha on 2018 historical leaks
    adaptive_t2 = HotellingT2Detector(
        sensor_nodes=sensor_nodes,
        sensor_to_link=sensor_to_link,
        window_steps=cfg.adaptive_short_window_steps,
        baseline_window_steps=cfg.adaptive_baseline_window_steps,
        require_positive_drop=True,
        alpha=alpha_grid[0],
        persistence_steps=cfg.alarm_persistence_steps,
        cov_ridge=cfg.t2_cov_ridge,
    ).fit(calib_2018)

    t2_sweep_2018: list[dict[str, Any]] = []
    for alpha in alpha_grid:
        ev_2018 = adaptive_t2.detect_events(
            calib_2018,
            pipe_distance_fn=dist_lookup.distance_m,
            cooldown_steps=cooldown_steps,
            cooldown_radius_m=max_dist_m,
            alpha=alpha,
        )
        res_2018 = evaluate_battledim_events(ev_2018, gt_2018, dist_lookup.distance_m, max_dist_m, 2018)
        t2_sweep_2018.append(_compact_metrics(res_2018, alpha=alpha))

    best_t2_2018 = select_best_alpha(t2_sweep_2018)
    selected_t2_alpha = float(best_t2_2018["alpha"])

    # 3. Blind 2019 Evaluation using FROZEN 2018-selected operating points
    edge_events_2019 = adaptive_edge.detect_events(
        calib_2019,
        pipe_distance_fn=dist_lookup.distance_m,
        cooldown_steps=cooldown_steps,
        cooldown_radius_m=max_dist_m,
        alpha=selected_edge_alpha,
    )
    eval_edge_2019 = evaluate_battledim_events(
        edge_events_2019, gt_2019, dist_lookup.distance_m, max_dist_m, 2019
    )

    t2_events_2019 = adaptive_t2.detect_events(
        calib_2019,
        pipe_distance_fn=dist_lookup.distance_m,
        cooldown_steps=cooldown_steps,
        cooldown_radius_m=max_dist_m,
        alpha=selected_t2_alpha,
    )
    eval_t2_2019 = evaluate_battledim_events(
        t2_events_2019, gt_2019, dist_lookup.distance_m, max_dist_m, 2019
    )

    # 4. Ablation: evaluate Part 2a Static Edge-Residual episodes on 2019 for direct before/after comparison
    static_edge_df = pd.read_parquet(cfg.detections_edge_path)
    static_episodes = extract_alarm_episodes(static_edge_df, cfg.alarm_merge_gap_steps)
    static_events = pd.DataFrame(
        {
            "event_id": static_episodes["episode_id"] if not static_episodes.empty else [],
            "timestamp": static_episodes["start_time"] if not static_episodes.empty else [],
            "flagged_link_id": static_episodes["flagged_link_id"] if not static_episodes.empty else [],
            "score": static_episodes["peak_score"] if not static_episodes.empty else [],
        }
    )
    eval_static_edge_2019 = evaluate_battledim_events(
        static_events, gt_2019, dist_lookup.distance_m, max_dist_m, 2019
    )

    # Save 2019 alert events to Parquet for Phase 3 (Dijkstra) & Phase 5 (Dashboard)
    cfg.processed_dir_path.mkdir(parents=True, exist_ok=True)
    edge_events_2019.to_parquet(
        cfg.adaptive_edge_events_2019_path,
        engine="pyarrow",
        compression=cfg.parquet_compression,
        index=False,
    )
    t2_events_2019.to_parquet(
        cfg.adaptive_t2_events_2019_path,
        engine="pyarrow",
        compression=cfg.parquet_compression,
        index=False,
    )

    elapsed_s = time.perf_counter() - t0
    report: dict[str, Any] = {
        "protocol": "Zero-leakage validation: fit & select alpha strictly on 2018 (14 leaks), evaluate frozen model on 2019 (23 active leaks: 19 new + 4 carryover).",
        "config": {
            "adaptive_short_window_hours": cfg.adaptive_short_window_hours,
            "adaptive_baseline_window_hours": cfg.adaptive_baseline_window_hours,
            "alarm_persistence_steps": cfg.alarm_persistence_steps,
            "alarm_cooldown_hours": cfg.alarm_cooldown_hours,
            "battledim_max_distance_m": max_dist_m,
            "alpha_grid": alpha_grid,
        },
        "validation_2018_selection": {
            "adaptive_edge_residual": {
                "selected_alpha": selected_edge_alpha,
                "best_2018_metrics": best_edge_2018,
                "sweep": edge_sweep_2018,
            },
            "adaptive_hotelling_t2": {
                "selected_alpha": selected_t2_alpha,
                "best_2018_metrics": best_t2_2018,
                "sweep": t2_sweep_2018,
            },
        },
        "benchmark_2019_comparison": {
            "static_edge_residual_part2a": _compact_metrics(
                eval_static_edge_2019, alpha=cfg.edge_threshold_alpha
            ),
            "adaptive_edge_residual": _compact_metrics(eval_edge_2019, alpha=selected_edge_alpha),
            "adaptive_hotelling_t2": _compact_metrics(eval_t2_2019, alpha=selected_t2_alpha),
        },
        "detailed_2019_adaptive_edge_residual": eval_edge_2019,
        "detailed_2019_adaptive_hotelling_t2": eval_t2_2019,
        "elapsed_seconds": round(elapsed_s, 3),
    }

    cfg.eval_report_2019_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    report = run_phase2b_evaluation()
    print("=== PHASE 2B: 2018 VALIDATION SELECTION ===")
    print(json.dumps(report["validation_2018_selection"], indent=2))
    print("\n=== PHASE 2B: BLIND 2019 BATTLEDIM BENCHMARK COMPARISON ===")
    print(json.dumps(report["benchmark_2019_comparison"], indent=2))
    print("\n=== PHASE 2B: ADAPTIVE EDGE-RESIDUAL 2019 MATCHED LEAKS ===")
    print(json.dumps(report["detailed_2019_adaptive_edge_residual"]["matched_leaks"], indent=2))
    print("\n=== PHASE 2B: ADAPTIVE EDGE-RESIDUAL 2019 MISSED LEAKS ===")
    print(json.dumps(report["detailed_2019_adaptive_edge_residual"]["missed_leaks"], indent=2))
    print(f"\nElapsed seconds: {report['elapsed_seconds']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
