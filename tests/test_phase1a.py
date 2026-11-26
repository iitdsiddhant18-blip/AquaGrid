"""Verification tests for Phase 1a: config, anti-leakage guard, CSV dialect, graph & WNTR."""

from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest
from pydantic import ValidationError

from src.config import Settings, get_settings
from src.data.csv_utils import detect_csv_format, read_battledim_csv
from src.data.graph_loader import load_network_graph, run_wntr_sanity_check


def test_settings_load_from_env_without_hardcoded_defaults() -> None:
    settings = get_settings()
    assert settings.epanet_inp_path.is_file(), f"Missing nominal model: {settings.epanet_inp_path}"
    assert settings.raw_dir_path.is_dir()
    assert len(settings.forbidden_patterns_list) >= 1
    assert settings.wntr_sanity_check_hours > 0
    assert settings.min_non_pipe_link_length_m > 0.0


def test_settings_respect_env_var_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """Confirm runtime settings are driven by env vars, not hardcoded constants."""
    monkeypatch.setenv("WNTR_SANITY_CHECK_HOURS", "6")
    monkeypatch.setenv("MIN_NON_PIPE_LINK_LENGTH_M", "0.25")
    settings = get_settings()
    assert settings.wntr_sanity_check_hours == 6
    assert settings.min_non_pipe_link_length_m == pytest.approx(0.25)


def test_settings_reject_real_model_data_leakage() -> None:
    """Deliberately attempt to configure L-TOWN_Real.inp and confirm Settings rejects it."""
    with pytest.raises(ValidationError, match="data leakage"):
        Settings(epanet_inp_file="L-TOWN_Real.inp")


def test_load_graph_rejects_real_model_even_bypassing_settings() -> None:
    """Deliberately pass L-TOWN_Real.inp directly to load_network_graph and confirm rejection."""
    settings = get_settings()
    real_inp = settings.raw_dir_path / "L-TOWN_Real.inp"
    with pytest.raises(ValueError, match="data leakage"):
        load_network_graph(real_inp)


def test_load_graph_rejects_missing_inp_file(tmp_path: Path) -> None:
    missing_inp = tmp_path / "does_not_exist.inp"
    with pytest.raises(FileNotFoundError):
        load_network_graph(missing_inp)


def test_csv_dialect_detector_handles_european_and_standard_formats(tmp_path: Path) -> None:
    """Boundary check: verify both ';' + ',' decimal and ',' + '.' decimal parse cleanly."""
    euro_csv = tmp_path / "euro.csv"
    euro_csv.write_text(
        "Timestamp;n1;n4\n"
        "2018-01-01 00:00:00;34,52;41,10\n"
        "2018-01-01 00:05:00;34,48;41,05\n",
        encoding="utf-8",
    )
    std_csv = tmp_path / "std.csv"
    std_csv.write_text(
        "Timestamp,n1,n4\n"
        "2018-01-01 00:00:00,34.52,41.10\n"
        "2018-01-01 00:05:00,34.48,41.05\n",
        encoding="utf-8",
    )

    euro_fmt = detect_csv_format(euro_csv)
    assert euro_fmt.delimiter == ";"
    assert euro_fmt.decimal == ","
    euro_df, _ = read_battledim_csv(euro_csv)
    assert euro_df["n1"].iloc[0] == pytest.approx(34.52)
    assert euro_df["n4"].iloc[1] == pytest.approx(41.05)

    std_fmt = detect_csv_format(std_csv)
    assert std_fmt.delimiter == ","
    assert std_fmt.decimal == "."
    std_df, _ = read_battledim_csv(std_csv)
    assert std_df["n1"].iloc[0] == pytest.approx(34.52)
    assert std_df["n4"].iloc[1] == pytest.approx(41.05)


def test_csv_dialect_detector_rejects_empty_file(tmp_path: Path) -> None:
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        detect_csv_format(empty_csv)


def test_load_ltown_graph_structure_and_positive_weights() -> None:
    settings = get_settings()
    graph, meta = load_network_graph(settings.epanet_inp_path)

    assert graph.number_of_nodes() > 0
    assert graph.number_of_edges() > 0
    assert meta["node_counts"].get("junction", 0) > 0
    assert meta["link_counts"].get("pipe", 0) > 0
    assert meta["is_connected"] is True
    assert nx.is_connected(graph)
    assert meta["total_pipe_length_km"] > 0.0

    for node_id, attrs in graph.nodes(data=True):
        assert attrs["node_type"] in {"junction", "reservoir", "tank"}, node_id
        assert isinstance(attrs["x"], float) and isinstance(attrs["y"], float)

    for u, v, attrs in graph.edges(data=True):
        assert attrs["length_m"] > 0.0, f"Non-positive length on edge ({u}, {v})"
        assert attrs["link_type"] in {"pipe", "pump", "valve"}


def test_pressure_sensors_match_ltown_graph_nodes() -> None:
    settings = get_settings()
    graph, _ = load_network_graph(settings.epanet_inp_path)

    df_2018, _ = read_battledim_csv(settings.pressures_2018_path, nrows=5)
    df_2019, _ = read_battledim_csv(settings.pressures_2019_path, nrows=5)

    sensors_2018 = list(df_2018.columns[1:])
    sensors_2019 = list(df_2019.columns[1:])

    assert len(sensors_2018) > 0
    assert sensors_2018 == sensors_2019
    missing = [sensor for sensor in sensors_2018 if sensor not in graph.nodes]
    assert missing == [], f"Pressure sensors missing from nominal graph: {missing}"


def test_2019_leakages_file_is_present_and_nonempty() -> None:
    settings = get_settings()
    assert settings.leakages_2019_path.is_file()
    df, _ = read_battledim_csv(settings.leakages_2019_path, nrows=10)
    assert len(df) > 0
    assert len(df.columns) >= 2


def test_wntr_sanity_check_succeeds_without_nans() -> None:
    settings = get_settings()
    graph, _ = load_network_graph(settings.epanet_inp_path)
    report = run_wntr_sanity_check(settings.epanet_inp_path)
    assert report["status"] == "OK"
    assert report["nan_count"] == 0
    assert report["all_finite"] is True
    assert report["pressure_shape"][0] > 0
    assert report["pressure_shape"][1] == graph.number_of_nodes()
    assert report["max_pressure_m"] > 0.0
