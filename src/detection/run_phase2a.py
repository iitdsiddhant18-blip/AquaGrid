"""CLI runner for Phase 2a: fit detectors on 2018 SCADA, score 2019 SCADA (no 2019 labels touched)."""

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


def run_phase2a_pipeline(settings: Settings | None = None) -> dict[str, Any]:
    """Fit both detectors strictly on 2018, score 2019 SCADA, save Parquet & diagnostics JSON."""
    cfg = settings or get_settings()
    t0 = time.perf_counter()

    graph, _ = load_network_graph(
        cfg.epanet_inp_path,
        min_non_pipe_length_m=cfg.min_non_pipe_link_length_m,
        forbidden_patterns=cfg.forbidden_patterns_list,
    )
    weekly_baseline = pd.read_parquet(cfg.baseline_weekly_path)
    p2018 = pd.read_parquet(cfg.processed_dir_path / "scada_2018_pressures.parquet")
    p2019 = pd.read_parquet(cfg.processed_dir_path / "scada_2019_pressures.parquet")

    offset_2018 = get_verified_day_offset(cfg.baseline_metadata_path, 2018)
    offset_2019 = get_verified_day_offset(cfg.baseline_metadata_path, 2019)

    raw_2018 = compute_raw_sensor_residuals(
        weekly_baseline, p2018, cfg.timestep_minutes, day_offset=offset_2018
    )
    raw_2019 = compute_raw_sensor_residuals(
        weekly_baseline, p2019, cfg.timestep_minutes, day_offset=offset_2019
    )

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

    edge_detector = EdgeResidualDetector(
        interpolator=interpolator,
        window_steps=cfg.detection_window_steps,
        alpha=cfg.edge_threshold_alpha,
        persistence_steps=cfg.alarm_persistence_steps,
        min_edge_mad_m=cfg.min_edge_mad_m,
    ).fit(calib_2018)
    edge_det_2019 = edge_detector.score(calib_2019)
    edge_episodes = extract_alarm_episodes(edge_det_2019, cfg.alarm_merge_gap_steps)

    sensor_to_link = build_sensor_to_incident_link_map(graph, sensor_nodes)
    t2_detector = HotellingT2Detector(
        sensor_nodes=sensor_nodes,
        sensor_to_link=sensor_to_link,
        window_steps=cfg.detection_window_steps,
        alpha=cfg.t2_threshold_alpha,
        persistence_steps=cfg.alarm_persistence_steps,
        cov_ridge=cfg.t2_cov_ridge,
    ).fit(calib_2018)
    t2_det_2019 = t2_detector.score(calib_2019)
    t2_episodes = extract_alarm_episodes(t2_det_2019, cfg.alarm_merge_gap_steps)

    cfg.processed_dir_path.mkdir(parents=True, exist_ok=True)
    edge_det_2019.to_parquet(
        cfg.detections_edge_path,
        engine="pyarrow",
        compression=cfg.parquet_compression,
    )
    t2_det_2019.to_parquet(
        cfg.detections_t2_path,
        engine="pyarrow",
        compression=cfg.parquet_compression,
    )

    elapsed_s = time.perf_counter() - t0
    diagnostics: dict[str, Any] = {
        "calibration_year": 2018,
        "scoring_year": 2019,
        "day_offset_2018": offset_2018,
        "day_offset_2019": offset_2019,
        "calibration_profile_period": cfg.calibration_profile_period,
        "detection_window_hours": cfg.detection_window_hours,
        "detection_window_steps": cfg.detection_window_steps,
        "alarm_persistence_steps": cfg.alarm_persistence_steps,
        "alarm_merge_gap_steps": cfg.alarm_merge_gap_steps,
        "graph_interpolator": {
            "num_nodes": interpolator.num_nodes,
            "num_edges": interpolator.num_edges,
            "num_observable_edges": interpolator.num_observable_edges,
            "num_unobservable_dead_end_edges": interpolator.num_unobservable_edges,
            "num_active_calibrated_edges": edge_detector.num_active_edges,
        },
        "edge_residual_detector": {
            "alpha": cfg.edge_threshold_alpha,
            "rows_scored": int(len(edge_det_2019)),
            "valid_rows": int(edge_det_2019["is_valid"].sum()),
            "alarm_steps": int(edge_det_2019["is_alarm"].sum()),
            "alarm_episodes_count": int(len(edge_episodes)),
            "max_score": round(float(edge_det_2019["score"].max()), 4),
            "median_valid_score": round(
                float(edge_det_2019.loc[edge_det_2019["is_valid"], "score"].median()), 4
            ),
            "top_flagged_links": edge_episodes["flagged_link_id"].value_counts().head(10).to_dict()
            if not edge_episodes.empty
            else {},
        },
        "hotelling_t2_detector": {
            "alpha": cfg.t2_threshold_alpha,
            "cov_ridge": cfg.t2_cov_ridge,
            "chi2_ucl_999": round(t2_detector.chi2_ucl_999, 4),
            "rows_scored": int(len(t2_det_2019)),
            "valid_rows": int(t2_det_2019["is_valid"].sum()),
            "alarm_steps": int(t2_det_2019["is_alarm"].sum()),
            "alarm_episodes_count": int(len(t2_episodes)),
            "max_score": round(float(t2_det_2019["score"].max()), 4),
            "median_valid_score": round(
                float(t2_det_2019.loc[t2_det_2019["is_valid"], "score"].median()), 4
            ),
            "top_flagged_links": t2_episodes["flagged_link_id"].value_counts().head(10).to_dict()
            if not t2_episodes.empty
            else {},
        },
        "elapsed_seconds": round(elapsed_s, 3),
    }

    cfg.phase2a_diagnostics_path.write_text(
        json.dumps(diagnostics, indent=2),
        encoding="utf-8",
    )
    return diagnostics


def main() -> int:
    diagnostics = run_phase2a_pipeline()
    print("=== PHASE 2A DETECTION DIAGNOSTICS (UNLABELLED 2019 RUN) ===")
    print(json.dumps(diagnostics, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
