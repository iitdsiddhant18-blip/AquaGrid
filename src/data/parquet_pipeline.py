"""Convert raw BattLeDIM 2020 CSVs and YAML leak metadata into verified Parquet files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from src.config import Settings, get_settings
from src.data.csv_utils import read_battledim_csv


def _processed_dataset_map(settings: Settings) -> dict[str, Path]:
    """Map output Parquet stem names to their configured raw CSV paths."""
    return {
        "scada_2018_pressures": settings.pressures_2018_path,
        "scada_2019_pressures": settings.pressures_2019_path,
        "scada_2018_flows": settings.flows_2018_path,
        "scada_2019_flows": settings.flows_2019_path,
        "scada_2018_levels": settings.levels_2018_path,
        "scada_2019_levels": settings.levels_2019_path,
        "scada_2018_demands": settings.demands_2018_path,
        "scada_2019_demands": settings.demands_2019_path,
        "leakages_2018": settings.leakages_2018_path,
        "leakages_2019": settings.leakages_2019_path,
    }


def convert_timeseries_csv_to_parquet(
    csv_path: Path,
    parquet_path: Path,
    timestep_minutes: int,
    expected_rows: int,
    compression: str,
) -> dict[str, Any]:
    """Read a raw BattLeDIM time-series CSV, validate timestamps & numeric dtypes, and write Parquet."""
    df, fmt = read_battledim_csv(csv_path)
    if df.empty:
        raise ValueError(f"Empty CSV cannot be converted: {csv_path}")

    time_col = df.columns[0]
    timestamps = pd.to_datetime(df[time_col], errors="raise")
    if timestamps.isna().any():
        raise ValueError(f"Found NaT timestamps in {csv_path.name}")
    if not timestamps.is_monotonic_increasing:
        raise ValueError(f"Timestamps are not strictly monotonic increasing in {csv_path.name}")

    expected_delta = pd.Timedelta(minutes=timestep_minutes)
    diffs = timestamps.diff().iloc[1:]
    if not diffs.eq(expected_delta).all():
        bad_deltas = diffs[diffs != expected_delta].unique().tolist()
        raise ValueError(
            f"Non-uniform timestep in {csv_path.name}: expected {expected_delta}, found {bad_deltas[:5]}"
        )

    if len(df) != expected_rows:
        raise ValueError(
            f"Row count mismatch in {csv_path.name}: expected {expected_rows}, got {len(df)}"
        )

    value_cols = list(df.columns[1:])
    numeric_data: dict[str, np.ndarray] = {}
    for col in value_cols:
        series = pd.to_numeric(df[col], errors="raise")
        arr = series.to_numpy(dtype=np.float32)
        if not np.isfinite(arr).all():
            raise ValueError(f"Non-finite values found in {csv_path.name}, column '{col}'")
        numeric_data[col] = arr

    clean_df = pd.DataFrame(numeric_data, index=pd.DatetimeIndex(timestamps, name="Timestamp"))
    parquet_path.parent.mkdir(parents=True, exist_ok=True)
    clean_df.to_parquet(parquet_path, engine="pyarrow", compression=compression)

    return {
        "source_csv": csv_path.name,
        "output_parquet": parquet_path.name,
        "delimiter": fmt.delimiter,
        "decimal": fmt.decimal,
        "rows": int(clean_df.shape[0]),
        "cols": int(clean_df.shape[1]),
        "start": str(clean_df.index[0]),
        "end": str(clean_df.index[-1]),
        "nan_count": int(clean_df.isna().sum().sum()),
        "size_mb": round(parquet_path.stat().st_size / (1024 * 1024), 3),
    }


def parse_leak_events_yaml(yaml_path: Path) -> pd.DataFrame:
    """Parse BattLeDIM dataset_configuration.yaml leak records for offline evaluation only."""
    if not yaml_path.is_file():
        raise FileNotFoundError(f"Dataset configuration YAML not found: {yaml_path}")

    with yaml_path.open("r", encoding="utf-8") as fh:
        raw_cfg = yaml.safe_load(fh)

    leakages = raw_cfg.get("leakages", [])
    if not isinstance(leakages, list):
        raise ValueError(f"Expected 'leakages' list in {yaml_path.name}")

    records: list[dict[str, Any]] = []
    year_2018_end = pd.Timestamp("2018-12-31 23:59:59")
    year_2019_start = pd.Timestamp("2019-01-01 00:00:00")

    for entry in leakages:
        if entry is None or not isinstance(entry, str):
            continue
        cleaned = entry.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        parts = [p.strip() for p in cleaned.split(",")]
        if len(parts) != 6:
            raise ValueError(f"Expected 6 fields in leakage entry, got {len(parts)}: {entry!r}")

        link_id, start_s, end_s, diam_s, leak_type, peak_s = parts
        start_ts = pd.Timestamp(start_s)
        end_ts = pd.Timestamp(end_s)
        peak_ts = pd.Timestamp(peak_s)
        if end_ts < start_ts:
            raise ValueError(f"Leak {link_id} has end_time < start_time ({end_ts} < {start_ts})")

        records.append(
            {
                "link_id": link_id,
                "start_time": start_ts,
                "end_time": end_ts,
                "leak_diameter_m": float(diam_s),
                "leak_type": leak_type.lower(),
                "peak_time": peak_ts,
                "active_in_2018": bool(start_ts <= year_2018_end),
                "active_in_2019": bool(end_ts >= year_2019_start),
            }
        )

    if not records:
        raise ValueError(f"No valid leakage records parsed from {yaml_path.name}")

    df = pd.DataFrame(records).sort_values("start_time").reset_index(drop=True)
    return df


def build_all_parquet_datasets(settings: Settings | None = None) -> dict[str, Any]:
    """Convert all BattLeDIM CSVs and leak-event ground-truth YAML into data/processed/."""
    cfg = settings or get_settings()
    cfg.processed_dir_path.mkdir(parents=True, exist_ok=True)

    summaries: list[dict[str, Any]] = []
    for name, csv_path in _processed_dataset_map(cfg).items():
        out_path = cfg.processed_dir_path / f"{name}.parquet"
        info = convert_timeseries_csv_to_parquet(
            csv_path=csv_path,
            parquet_path=out_path,
            timestep_minutes=cfg.timestep_minutes,
            expected_rows=cfg.expected_steps_per_year,
            compression=cfg.parquet_compression,
        )
        summaries.append(info)

    leak_events_df = parse_leak_events_yaml(cfg.dataset_config_path)
    leak_events_df.to_parquet(
        cfg.leak_events_parquet_path,
        engine="pyarrow",
        compression=cfg.parquet_compression,
        index=False,
    )

    leak_2018_cols = set(
        pd.read_parquet(cfg.processed_dir_path / "leakages_2018.parquet").columns
    )
    leak_2019_cols = set(
        pd.read_parquet(cfg.processed_dir_path / "leakages_2019.parquet").columns
    )
    yaml_2018 = set(leak_events_df.loc[leak_events_df["active_in_2018"], "link_id"])
    yaml_2019 = set(leak_events_df.loc[leak_events_df["active_in_2019"], "link_id"])

    if yaml_2018 != leak_2018_cols:
        raise ValueError(
            f"2018 leak mismatch between YAML and CSV: "
            f"only_yaml={sorted(yaml_2018 - leak_2018_cols)}, only_csv={sorted(leak_2018_cols - yaml_2018)}"
        )
    if yaml_2019 != leak_2019_cols:
        raise ValueError(
            f"2019 leak mismatch between YAML and CSV: "
            f"only_yaml={sorted(yaml_2019 - leak_2019_cols)}, only_csv={sorted(leak_2019_cols - yaml_2019)}"
        )

    return {
        "timeseries_files": summaries,
        "leak_events_total": int(len(leak_events_df)),
        "leak_events_active_2018": int(len(yaml_2018)),
        "leak_events_active_2019": int(len(yaml_2019)),
        "leak_events_parquet": cfg.leak_events_parquet_path.name,
    }
