"""Verified 2019 BattLeDIM 20-burst catalog and live nominal WNTR What-If leak injector."""

from __future__ import annotations

import warnings
from scipy.optimize import OptimizeWarning
warnings.filterwarnings("ignore", category=OptimizeWarning)

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import wntr

from src.config import PROJECT_ROOT, get_settings
import src.data.graph_loader as _gl

if not hasattr(_gl, "load_ltown_graph"):
    def _load_ltown_graph() -> Any:
        cfg = get_settings()
        g, _ = _gl.load_network_graph(cfg.epanet_inp_path)
        pq_path = cfg.processed_dir_path / "scada_2019_pressures.parquet"
        sensor_set = set(pd.read_parquet(pq_path).iloc[:1].columns)
        for n in g.nodes:
            g.nodes[n]["is_sensor"] = n in sensor_set
        return g

    _gl.load_ltown_graph = _load_ltown_graph

from src.data.graph_loader import load_ltown_graph

TIMESTEP_SECONDS = 300
_BASELINE_PRESSURE_CACHE: dict[tuple[str, int], pd.DataFrame] = {}


@dataclass(frozen=True)
class WhatIfSimulationResult:
    link_id: str
    leak_diameter_mm: float
    duration_hours: int
    leak_onset_hour: float
    tariff_inr_per_m3: float
    peak_leak_rate_l_per_min: float
    total_leak_volume_m3: float
    estimated_cost_inr: float
    top_affected_sensors: list[dict[str, Any]]
    frames: list[dict[str, Any]]

    def to_summary_dict(self, *, streamed_to_pipeline: bool = False, frames_streamed: int = 0) -> dict[str, Any]:
        return {
            "link_id": self.link_id,
            "leak_diameter_mm": self.leak_diameter_mm,
            "duration_hours": self.duration_hours,
            "leak_onset_hour": self.leak_onset_hour,
            "tariff_inr_per_m3": self.tariff_inr_per_m3,
            "peak_leak_rate_l_per_min": self.peak_leak_rate_l_per_min,
            "total_leak_volume_m3": self.total_leak_volume_m3,
            "estimated_cost_inr": self.estimated_cost_inr,
            "top_affected_sensors": self.top_affected_sensors,
            "frame_count": len(self.frames),
            "streamed_to_pipeline": streamed_to_pipeline,
            "frames_streamed": frames_streamed,
        }


def _resolve_nominal_inp_path() -> Path:
    settings = get_settings()
    candidates = [
        getattr(settings, "inp_path", None),
        getattr(settings, "nominal_inp_path", None),
        PROJECT_ROOT / "data" / "raw" / "L-TOWN.inp",
    ]
    for cand in candidates:
        if cand is not None:
            path = Path(cand)
            if "L-TOWN_Real" in str(path):
                raise ValueError(f"Forbidden real model file referenced: {path}")
            if path.is_file():
                return path
    raise FileNotFoundError("Nominal L-TOWN.inp not found.")


def _extract_parquet_timestamps(parquet_path: Path) -> pd.DatetimeIndex:
    df = pd.read_parquet(parquet_path)
    if isinstance(df.index, pd.DatetimeIndex):
        return df.index
    for col in ("Timestamp", "timestamp", "datetime"):
        if col in df.columns:
            return pd.DatetimeIndex(pd.to_datetime(df[col]))
    return pd.DatetimeIndex(pd.to_datetime(df.index))


def load_2019_burst_catalog(
    report_path: Path | None = None,
    scada_2019_path: Path | None = None,
    lead_ticks: int = 24,
    recommended_limit: int = 80,
) -> list[dict[str, Any]]:
    """Load all 20 verified matched 2019 BattLeDIM leaks mapped to exact 2019 parquet step indices."""
    rep_file = report_path or (PROJECT_ROOT / "data" / "processed" / "evaluation_2019_report.json")
    pq_file = scada_2019_path or (PROJECT_ROOT / "data" / "processed" / "scada_2019_pressures.parquet")

    if not rep_file.is_file():
        raise FileNotFoundError(f"Missing evaluation report: {rep_file}")
    if not pq_file.is_file():
        raise FileNotFoundError(f"Missing 2019 SCADA parquet: {pq_file}")

    report = json.loads(rep_file.read_text(encoding="utf-8"))
    matched = report["detailed_2019_adaptive_edge_residual"]["matched_leaks"]
    timestamps = _extract_parquet_timestamps(pq_file)
    max_idx = max(len(timestamps) - 1, 0)

    catalog: list[dict[str, Any]] = []
    for item in matched:
        started_in_year = bool(item.get("started_in_eval_year", True))
        raw_ts = pd.Timestamp(item["leak_start_time"])
        if timestamps.tz is not None and raw_ts.tz is None:
            raw_ts = raw_ts.tz_localize(timestamps.tz)
        elif timestamps.tz is None and raw_ts.tz is not None:
            raw_ts = raw_ts.tz_convert(None)

        if not started_in_year:
            start_step = 0
        else:
            pos = int(timestamps.searchsorted(raw_ts, side="left"))
            start_step = max(0, min(max_idx, pos - int(lead_ticks)))

        catalog.append(
            {
                "true_link_id": str(item["true_link_id"]),
                "flagged_link_id": str(item["flagged_link_id"]),
                "leak_type": str(item["leak_type"]),
                "leak_start_time": str(item["leak_start_time"]),
                "started_in_eval_year": started_in_year,
                "distance_m": round(float(item["distance_m"]), 2),
                "delay_in_eval_year_hours": round(float(item["delay_in_eval_year_hours"]), 2),
                "start_step": int(start_step),
                "recommended_limit": int(recommended_limit),
            }
        )
    return catalog


def resolve_burst_scenario(
    link_id: str,
    report_path: Path | None = None,
    scada_2019_path: Path | None = None,
) -> dict[str, Any]:
    """Resolve a 2019 burst scenario by either true_link_id or flagged_link_id."""
    catalog = load_2019_burst_catalog(report_path=report_path, scada_2019_path=scada_2019_path)
    target = link_id.strip()
    for row in catalog:
        if row["true_link_id"] == target or row["flagged_link_id"] == target:
            return row
    raise KeyError(f"Scenario link_id '{link_id}' not found in verified 2019 burst catalog.")


def _get_verified_sensor_ids() -> list[str]:
    graph = load_ltown_graph()
    sensors = sorted(
        str(n) for n, d in graph.nodes(data=True) if bool(d.get("is_sensor", False))
    )
    if not sensors:
        raise RuntimeError("No pressure sensors flagged in loaded L-Town graph.")
    return sensors


def _run_nominal_baseline(inp_path: Path, duration_hours: int, sensor_ids: list[str]) -> pd.DataFrame:
    cache_key = (str(inp_path.resolve()), int(duration_hours))
    if cache_key in _BASELINE_PRESSURE_CACHE:
        return _BASELINE_PRESSURE_CACHE[cache_key]

    wn = wntr.network.WaterNetworkModel(str(inp_path))
    wn.options.time.duration = int(duration_hours * 3600)
    wn.options.time.hydraulic_timestep = TIMESTEP_SECONDS
    wn.options.time.report_timestep = TIMESTEP_SECONDS
    wn.options.hydraulic.demand_model = "PDD"

    sim = wntr.sim.WNTRSimulator(wn)
    res = sim.run_sim()
    pressures = res.node["pressure"][sensor_ids].copy()
    if pressures.isna().any().any():
        raise RuntimeError("Nominal baseline WNTR simulation produced NaN pressures.")

    _BASELINE_PRESSURE_CACHE[cache_key] = pressures
    return pressures


def simulate_whatif_leak(
    link_id: str,
    *,
    leak_diameter_mm: float = 25.0,
    duration_hours: int = 4,
    leak_onset_hour: float = 1.0,
    tariff_inr_per_m3: float = 25.0,
) -> WhatIfSimulationResult:
    """Run an in-memory pressure-driven WNTR What-If leak on nominal L-TOWN.inp."""
    if not math.isfinite(float(leak_diameter_mm)) or not (0.0 < float(leak_diameter_mm) <= 500.0):
        raise ValueError(f"leak_diameter_mm must be in (0, 500], got {leak_diameter_mm}")
    if not isinstance(duration_hours, int) or not (1 <= duration_hours <= 48):
        raise ValueError(f"duration_hours must be an integer in [1, 48], got {duration_hours}")
    if not math.isfinite(float(leak_onset_hour)) or not (0.0 <= float(leak_onset_hour) < duration_hours):
        raise ValueError(
            f"leak_onset_hour must be in [0, {duration_hours}), got {leak_onset_hour}"
        )
    if not math.isfinite(float(tariff_inr_per_m3)) or float(tariff_inr_per_m3) <= 0.0:
        raise ValueError(f"tariff_inr_per_m3 must be > 0, got {tariff_inr_per_m3}")

    inp_path = _resolve_nominal_inp_path()
    sensor_ids = _get_verified_sensor_ids()

    wn_leak = wntr.network.WaterNetworkModel(str(inp_path))
    if link_id not in wn_leak.link_name_list:
        raise KeyError(f"Unknown link_id in nominal L-TOWN.inp: '{link_id}'")
    if link_id not in wn_leak.pipe_name_list:
        raise ValueError(f"Link '{link_id}' is not a pipe; What-If leaks require a pipe link.")

    # Run (or fetch cached) nominal baseline
    base_pressures = _run_nominal_baseline(inp_path, duration_hours, sensor_ids)

    # Split target pipe at midpoint and attach pressure-driven orifice leak
    duration_sec = int(duration_hours * 3600)
    onset_sec = int(round(float(leak_onset_hour) * 3600))
    leak_node_name = f"{link_id}_whatif_leak"
    split_pipe_name = f"{link_id}_whatif_split"

    wn_leak = wntr.morph.split_pipe(
        wn_leak,
        pipe_name_to_split=link_id,
        new_pipe_name=split_pipe_name,
        new_junction_name=leak_node_name,
        split_at_point=0.5,
        return_copy=False,
    )
    area_m2 = math.pi * ((float(leak_diameter_mm) / 2000.0) ** 2)
    leak_node = wn_leak.get_node(leak_node_name)
    leak_node.add_leak(
        wn_leak,
        area=area_m2,
        discharge_coeff=0.75,
        start_time=onset_sec,
        end_time=duration_sec,
    )

    wn_leak.options.time.duration = duration_sec
    wn_leak.options.time.hydraulic_timestep = TIMESTEP_SECONDS
    wn_leak.options.time.report_timestep = TIMESTEP_SECONDS
    wn_leak.options.hydraulic.demand_model = "PDD"

    res_leak = wntr.sim.WNTRSimulator(wn_leak).run_sim()
    leak_pressures = res_leak.node["pressure"][sensor_ids].copy()
    if leak_pressures.isna().any().any():
        raise RuntimeError("What-If leak WNTR simulation produced NaN pressures.")

    # Compute exact simulated leak rate & volume via trapezoidal integration
    leak_series = res_leak.node["leak_demand"][leak_node_name].to_numpy(dtype=np.float64)
    times_sec = res_leak.node["leak_demand"].index.to_numpy(dtype=np.float64)
    if len(times_sec) >= 2:
        dt = np.diff(times_sec)
        total_vol_m3 = float(np.sum(0.5 * (leak_series[:-1] + leak_series[1:]) * dt))
    else:
        total_vol_m3 = 0.0
    peak_rate_l_min = float(np.max(leak_series) * 60000.0) if len(leak_series) > 0 else 0.0
    cost_inr = total_vol_m3 * float(tariff_inr_per_m3)

    # Per-sensor peak pressure drop during active leak window
    active_ticks = leak_pressures.index >= onset_sec
    drops_df = (base_pressures.loc[active_ticks] - leak_pressures.loc[active_ticks])
    peak_drops = drops_df.max(axis=0).sort_values(ascending=False)
    top_affected = [
        {
            "sensor_id": str(sid),
            "peak_pressure_drop_m": round(float(drop_val), 4),
            "min_pressure_m": round(float(leak_pressures.loc[active_ticks, sid].min()), 4),
        }
        for sid, drop_val in peak_drops.head(5).items()
    ]

    # Build SCADA-ready frames anchored at current UTC time
    start_utc = datetime.now(timezone.utc).replace(microsecond=0)
    frames: list[dict[str, Any]] = []
    for tick_sec, row in leak_pressures.iterrows():
        ts = start_utc + timedelta(seconds=int(tick_sec))
        frames.append(
            {
                "timestamp_utc": ts.isoformat(),
                "elapsed_seconds": int(tick_sec),
                "pressures": {sid: round(float(row[sid]), 4) for sid in sensor_ids},
            }
        )

    return WhatIfSimulationResult(
        link_id=link_id,
        leak_diameter_mm=round(float(leak_diameter_mm), 4),
        duration_hours=int(duration_hours),
        leak_onset_hour=round(float(leak_onset_hour), 4),
        tariff_inr_per_m3=round(float(tariff_inr_per_m3), 4),
        peak_leak_rate_l_per_min=round(peak_rate_l_min, 4),
        total_leak_volume_m3=round(total_vol_m3, 4),
        estimated_cost_inr=round(cost_inr, 2),
        top_affected_sensors=top_affected,
        frames=frames,
    )
