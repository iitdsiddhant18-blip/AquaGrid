"""Verification tests for Phase 1b: sparse-CSV bugfix, Parquet artifacts, YAML leaks & WNTR baseline."""

from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config import get_settings
from src.data.csv_utils import detect_csv_format, read_battledim_csv
from src.data.graph_loader import load_network_graph
from src.data.hydraulic_baseline import expand_weekly_baseline
from src.data.parquet_pipeline import convert_timeseries_csv_to_parquet, parse_leak_events_yaml


def test_sparse_leading_zeros_csv_detects_european_decimal_without_warning(tmp_path: Path) -> None:
    """Regression test for Part 1a bug: leading zero rows must not fool decimal detection."""
    csv_path = tmp_path / "sparse_leaks.csv"
    lines = ["Timestamp;p1;p2"]
    ts = pd.date_range("2018-01-01 00:00:00", periods=60, freq="5min")
    for i, stamp in enumerate(ts):
        if i < 50:
            lines.append(f"{stamp};0;0")
        else:
            lines.append(f"{stamp};6,79;12,34")
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    fmt = detect_csv_format(csv_path, max_scan_lines=200, min_decimal_hits=5)
    assert fmt.delimiter == ";"
    assert fmt.decimal == ","

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        df, _ = read_battledim_csv(csv_path)

    dtype_warnings = [w for w in caught if issubclass(w.category, pd.errors.DtypeWarning)]
    assert dtype_warnings == []
    assert pd.api.types.is_numeric_dtype(df["p1"])
    assert pd.api.types.is_numeric_dtype(df["p2"])
    assert df["p1"].iloc[50] == pytest.approx(6.79)
    assert df["p2"].iloc[59] == pytest.approx(12.34)


def test_real_2018_leakages_csv_reads_as_numeric_with_zero_dtype_warning() -> None:
    """Verify the real 2018_Leakages.csv now detects dec=',' with zero DtypeWarning."""
    settings = get_settings()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        df, fmt = read_battledim_csv(settings.leakages_2018_path)

    dtype_warnings = [w for w in caught if issubclass(w.category, pd.errors.DtypeWarning)]
    assert dtype_warnings == [], f"Unexpected DtypeWarning: {dtype_warnings}"
    assert fmt.delimiter == ";"
    assert fmt.decimal == ","
    for col in df.columns[1:]:
        assert pd.api.types.is_numeric_dtype(df[col]), f"Column {col} is not numeric: {df[col].dtype}"


def test_parquet_converter_rejects_non_uniform_timestamps(tmp_path: Path) -> None:
    """Deliberately inject a timestamp gap and confirm the Parquet converter rejects it."""
    bad_csv = tmp_path / "gapped.csv"
    bad_csv.write_text(
        "Timestamp;n1\n"
        "2018-01-01 00:00:00;30,5\n"
        "2018-01-01 00:05:00;30,6\n"
        "2018-01-01 00:15:00;30,7\n",
        encoding="utf-8",
    )
    out_pq = tmp_path / "gapped.parquet"
    with pytest.raises(ValueError, match="Non-uniform timestep"):
        convert_timeseries_csv_to_parquet(
            csv_path=bad_csv,
            parquet_path=out_pq,
            timestep_minutes=5,
            expected_rows=3,
            compression="snappy",
        )


def test_parquet_converter_rejects_unparseable_non_numeric_value(tmp_path: Path) -> None:
    """Deliberately inject a corrupted string sensor value and confirm strict rejection."""
    bad_csv = tmp_path / "corrupt.csv"
    bad_csv.write_text(
        "Timestamp;n1\n"
        "2018-01-01 00:00:00;30,5\n"
        "2018-01-01 00:05:00;BAD_SENSOR\n",
        encoding="utf-8",
    )
    out_pq = tmp_path / "corrupt.parquet"
    with pytest.raises(ValueError):
        convert_timeseries_csv_to_parquet(
            csv_path=bad_csv,
            parquet_path=out_pq,
            timestep_minutes=5,
            expected_rows=2,
            compression="snappy",
        )


def test_verified_ltown_counts_match_part1a_audit() -> None:
    """Lock in the exact node/pipe/sensor counts verified by Part 1a's dataset audit."""
    settings = get_settings()
    graph, meta = load_network_graph(settings.epanet_inp_path)
    assert meta["node_counts"]["junction"] == settings.expected_junctions
    assert meta["link_counts"]["pipe"] == settings.expected_pipes
    assert graph.number_of_nodes() == 785
    assert graph.number_of_edges() == 909


def test_processed_parquet_scada_and_leakage_artifacts_exist_and_are_clean() -> None:
    settings = get_settings()
    expected_shapes = {
        "scada_2018_pressures.parquet": (settings.expected_steps_per_year, settings.expected_pressure_sensors),
        "scada_2019_pressures.parquet": (settings.expected_steps_per_year, settings.expected_pressure_sensors),
        "scada_2018_flows.parquet": (settings.expected_steps_per_year, 3),
        "scada_2019_flows.parquet": (settings.expected_steps_per_year, 3),
        "scada_2018_levels.parquet": (settings.expected_steps_per_year, 1),
        "scada_2019_levels.parquet": (settings.expected_steps_per_year, 1),
        "scada_2018_demands.parquet": (settings.expected_steps_per_year, 82),
        "scada_2019_demands.parquet": (settings.expected_steps_per_year, 82),
        "leakages_2018.parquet": (settings.expected_steps_per_year, 14),
        "leakages_2019.parquet": (settings.expected_steps_per_year, 23),
    }

    for fname, shape in expected_shapes.items():
        pq_path = settings.processed_dir_path / fname
        assert pq_path.is_file(), f"Missing processed Parquet artifact: {pq_path}"
        df = pd.read_parquet(pq_path)
        assert df.shape == shape, f"{fname}: expected {shape}, got {df.shape}"
        assert isinstance(df.index, pd.DatetimeIndex)
        assert df.index.is_monotonic_increasing
        assert int(df.isna().sum().sum()) == 0
        assert all(dt == np.float32 for dt in df.dtypes), f"Non-float32 dtype in {fname}"


def test_leak_events_ground_truth_matches_yaml_and_leakage_csvs() -> None:
    settings = get_settings()
    yaml_df = parse_leak_events_yaml(settings.dataset_config_path)
    pq_df = pd.read_parquet(settings.leak_events_parquet_path)

    assert len(yaml_df) == 33
    assert len(pq_df) == 33
    assert int(pq_df["active_in_2018"].sum()) == 14
    assert int(pq_df["active_in_2019"].sum()) == 23

    cols_2018 = set(pd.read_parquet(settings.processed_dir_path / "leakages_2018.parquet").columns)
    cols_2019 = set(pd.read_parquet(settings.processed_dir_path / "leakages_2019.parquet").columns)
    assert set(pq_df.loc[pq_df["active_in_2018"], "link_id"]) == cols_2018
    assert set(pq_df.loc[pq_df["active_in_2019"], "link_id"]) == cols_2019


def test_nominal_baseline_parquet_and_metadata_exist_and_are_finite() -> None:
    settings = get_settings()
    assert settings.baseline_weekly_path.is_file()
    assert settings.baseline_metadata_path.is_file()

    weekly_df = pd.read_parquet(settings.baseline_weekly_path)
    assert weekly_df.shape == (settings.steps_per_week, 785)
    assert int(weekly_df.isna().sum().sum()) == 0
    assert np.isfinite(weekly_df.to_numpy()).all()
    assert all(dt == np.float32 for dt in weekly_df.dtypes)


def test_expand_weekly_baseline_maps_monday_and_tuesday_offsets_accurately() -> None:
    """Boundary check: verify exact step_of_week indexing for Monday (2018-01-01) and Tuesday (2019-01-01)."""
    settings = get_settings()
    steps_per_week = settings.steps_per_week
    steps_per_day = settings.steps_per_day

    dummy_weekly = pd.DataFrame(
        {"n1": np.arange(steps_per_week, dtype=np.float32)},
        index=pd.RangeIndex(steps_per_week, name="step_of_week"),
    )

    ts_mon = pd.DatetimeIndex(["2018-01-01 00:00:00", "2018-01-01 00:05:00"])
    exp_mon = expand_weekly_baseline(dummy_weekly, ts_mon, settings.timestep_minutes, day_offset=0)
    assert exp_mon["n1"].tolist() == [0.0, 1.0]

    ts_tue = pd.DatetimeIndex(["2019-01-01 00:00:00", "2019-01-01 00:05:00"])
    exp_tue_0 = expand_weekly_baseline(dummy_weekly, ts_tue, settings.timestep_minutes, day_offset=0)
    assert exp_tue_0["n1"].tolist() == [float(steps_per_day), float(steps_per_day + 1)]

    exp_tue_6 = expand_weekly_baseline(dummy_weekly, ts_tue, settings.timestep_minutes, day_offset=6)
    assert exp_tue_6["n1"].tolist() == [0.0, 1.0]


def test_expand_weekly_baseline_rejects_wrong_weekly_row_count() -> None:
    """Deliberately pass a truncated baseline table and confirm rejection."""
    bad_weekly = pd.DataFrame({"n1": np.zeros(100, dtype=np.float32)})
    ts = pd.DatetimeIndex(["2018-01-01 00:00:00"])
    with pytest.raises(ValueError, match="Expected weekly_baseline"):
        expand_weekly_baseline(bad_weekly, ts, timestep_minutes=5, day_offset=0)
