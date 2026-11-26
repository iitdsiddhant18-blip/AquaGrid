"""Offline nominal EPANET hydraulic baseline via WNTR with convergence and alignment checks."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import wntr

from src.config import Settings, get_settings
from src.data.graph_loader import validate_inp_path


def expand_weekly_baseline(
    weekly_baseline: pd.DataFrame,
    timestamps: pd.DatetimeIndex,
    timestep_minutes: int,
    day_offset: int = 0,
    columns: list[str] | None = None,
) -> pd.DataFrame:
    """Map any DatetimeIndex onto the steady-state 7-day nominal baseline with optional day_offset."""
    if not isinstance(timestamps, pd.DatetimeIndex):
        timestamps = pd.DatetimeIndex(timestamps)

    steps_per_day = 1440 // timestep_minutes
    steps_per_week = steps_per_day * 7
    if len(weekly_baseline) != steps_per_week:
        raise ValueError(
            f"Expected weekly_baseline with {steps_per_week} rows, got {len(weekly_baseline)}"
        )

    step_of_day = (timestamps.hour * 60 + timestamps.minute) // timestep_minutes
    step_of_week = (
        ((timestamps.day_of_week + day_offset) % 7) * steps_per_day + step_of_day
    ) % steps_per_week

    source = weekly_baseline[columns] if columns is not None else weekly_baseline
    expanded_values = source.iloc[step_of_week].to_numpy(dtype=np.float32)
    return pd.DataFrame(expanded_values, index=timestamps, columns=source.columns)


def get_verified_day_offset(metadata_path: Path, year: int) -> int:
    """Read the empirically verified best_day_offset for a dataset year from baseline_metadata.json."""
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Baseline metadata file not found: {metadata_path}")

    meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    alignment = meta.get("alignment_check", {})
    prefix = f"{year}_"
    for key, block in alignment.items():
        if key.startswith(prefix) and isinstance(block, dict) and "best_day_offset" in block:
            return int(block["best_day_offset"])

    raise KeyError(
        f"No verified alignment entry for year {year} found in {metadata_path.name}. "
        f"Available keys: {sorted(alignment.keys())}"
    )


def evaluate_day_offsets(
    weekly_baseline: pd.DataFrame,
    observed_pressures: pd.DataFrame,
    timestep_minutes: int,
) -> dict[str, Any]:
    """Score all 7 candidate day-of-week offsets (0..6) against observed pressure readings."""
    sensor_cols = list(observed_pressures.columns)
    missing = [col for col in sensor_cols if col not in weekly_baseline.columns]
    if missing:
        raise ValueError(f"Observed sensor columns missing from baseline: {missing}")

    obs_values = observed_pressures.to_numpy(dtype=np.float64)
    offset_scores: list[dict[str, Any]] = []

    for offset in range(7):
        expected = expand_weekly_baseline(
            weekly_baseline=weekly_baseline,
            timestamps=observed_pressures.index,
            timestep_minutes=timestep_minutes,
            day_offset=offset,
            columns=sensor_cols,
        )
        diff = expected.to_numpy(dtype=np.float64) - obs_values
        mae = float(np.mean(np.abs(diff)))
        rmse = float(np.sqrt(np.mean(diff * diff)))
        mean_bias = float(np.mean(diff))
        offset_scores.append(
            {
                "day_offset": offset,
                "mae_m": round(mae, 4),
                "rmse_m": round(rmse, 4),
                "mean_bias_m": round(mean_bias, 4),
            }
        )

    best = min(offset_scores, key=lambda row: row["rmse_m"])
    return {
        "best_day_offset": best["day_offset"],
        "best_mae_m": best["mae_m"],
        "best_rmse_m": best["rmse_m"],
        "best_mean_bias_m": best["mean_bias_m"],
        "all_offsets": offset_scores,
    }


def build_nominal_hydraulic_baseline(settings: Settings | None = None) -> dict[str, Any]:
    """Run multi-week nominal WNTR simulation, verify periodicity & alignment, and cache to Parquet."""
    cfg = settings or get_settings()
    valid_inp = validate_inp_path(cfg.epanet_inp_path, forbidden_patterns=cfg.forbidden_patterns_list)

    wn = wntr.network.WaterNetworkModel(str(valid_inp))
    pattern_lengths = {
        name: len(pattern.multipliers) for name, pattern in wn.patterns()
    }
    tank_names = list(wn.tank_name_list)

    steps_per_week = cfg.steps_per_week
    sim_seconds = cfg.baseline_sim_weeks * 7 * 86400
    wn.options.time.duration = sim_seconds
    wn.options.time.hydraulic_timestep = cfg.timestep_minutes * 60
    wn.options.time.report_timestep = cfg.timestep_minutes * 60

    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="aquagrid_baseline_") as tmpdir:
        prefix = str(Path(tmpdir) / "ltown_nominal")
        sim = wntr.sim.EpanetSimulator(wn)
        results = sim.run_sim(file_prefix=prefix)
    elapsed_s = time.perf_counter() - t0

    pressures = results.node["pressure"]
    required_rows = cfg.baseline_sim_weeks * steps_per_week
    if len(pressures) < required_rows:
        raise ValueError(
            f"WNTR produced {len(pressures)} rows, fewer than required {required_rows}"
        )

    if pressures.isna().any().any():
        raise ValueError("Nominal WNTR simulation produced NaN pressures.")

    prev_week = pressures.iloc[
        (cfg.baseline_sim_weeks - 2) * steps_per_week : (cfg.baseline_sim_weeks - 1) * steps_per_week
    ].to_numpy(dtype=np.float64)
    final_week_df = pressures.iloc[
        (cfg.baseline_sim_weeks - 1) * steps_per_week : cfg.baseline_sim_weeks * steps_per_week
    ].copy()
    final_week = final_week_df.to_numpy(dtype=np.float64)

    if not np.isfinite(final_week).all():
        raise ValueError("Nominal WNTR simulation produced non-finite pressures.")

    week_diff = np.abs(final_week - prev_week)
    max_week_diff_all = float(np.max(week_diff))
    mean_week_diff_all = float(np.mean(week_diff))

    tank_convergence: dict[str, dict[str, float]] = {}
    for tank in tank_names:
        if tank in pressures.columns:
            t_prev = pressures[tank].iloc[
                (cfg.baseline_sim_weeks - 2) * steps_per_week : (cfg.baseline_sim_weeks - 1) * steps_per_week
            ]
            t_final = pressures[tank].iloc[
                (cfg.baseline_sim_weeks - 1) * steps_per_week : cfg.baseline_sim_weeks * steps_per_week
            ]
            tank_convergence[tank] = {
                "prev_week_start_m": round(float(t_prev.iloc[0]), 4),
                "final_week_start_m": round(float(t_final.iloc[0]), 4),
                "final_week_end_m": round(float(t_final.iloc[-1]), 4),
                "max_abs_diff_m": round(float(np.max(np.abs(t_final.to_numpy() - t_prev.to_numpy()))), 6),
            }

    weekly_baseline = final_week_df.astype(np.float32)
    weekly_baseline.index = pd.RangeIndex(start=0, stop=steps_per_week, name="step_of_week")

    cfg.processed_dir_path.mkdir(parents=True, exist_ok=True)
    weekly_baseline.to_parquet(
        cfg.baseline_weekly_path,
        engine="pyarrow",
        compression=cfg.parquet_compression,
    )

    p2018_path = cfg.processed_dir_path / "scada_2018_pressures.parquet"
    p2019_path = cfg.processed_dir_path / "scada_2019_pressures.parquet"
    alignment: dict[str, Any] = {}

    if p2018_path.is_file():
        p2018_week1 = pd.read_parquet(p2018_path).iloc[:steps_per_week]
        alignment["2018_week1_leak_free"] = evaluate_day_offsets(
            weekly_baseline, p2018_week1, cfg.timestep_minutes
        )
        sensor_indices = [weekly_baseline.columns.get_loc(c) for c in p2018_week1.columns]
        max_week_diff_sensors = float(np.max(week_diff[:, sensor_indices]))
    else:
        max_week_diff_sensors = max_week_diff_all

    if p2019_path.is_file():
        p2019_week1 = pd.read_parquet(p2019_path).iloc[:steps_per_week]
        alignment["2019_week1"] = evaluate_day_offsets(
            weekly_baseline, p2019_week1, cfg.timestep_minutes
        )

    metadata: dict[str, Any] = {
        "inp_file": valid_inp.name,
        "wntr_version": getattr(wntr, "__version__", "unknown"),
        "baseline_sim_weeks": cfg.baseline_sim_weeks,
        "timestep_minutes": cfg.timestep_minutes,
        "steps_per_week": steps_per_week,
        "num_nodes": int(weekly_baseline.shape[1]),
        "pattern_lengths": pattern_lengths,
        "elapsed_seconds": round(elapsed_s, 3),
        "convergence_prev_vs_final_week": {
            "max_abs_diff_all_nodes_m": round(max_week_diff_all, 6),
            "mean_abs_diff_all_nodes_m": round(mean_week_diff_all, 6),
            "max_abs_diff_33_sensors_m": round(max_week_diff_sensors, 6),
            "tanks": tank_convergence,
        },
        "alignment_check": alignment,
        "output_parquet": cfg.baseline_weekly_path.name,
        "output_size_mb": round(cfg.baseline_weekly_path.stat().st_size / (1024 * 1024), 3),
    }

    cfg.baseline_metadata_path.write_text(
        json.dumps(metadata, indent=2),
        encoding="utf-8",
    )
    return metadata
