"""Verification tests for Phase 2a: calibration, harmonic Laplacian, edge residual & Hotelling's T²."""

from __future__ import annotations

import json
import warnings

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from src.config import get_settings
from src.data.graph_loader import load_network_graph
from src.data.hydraulic_baseline import expand_weekly_baseline, get_verified_day_offset
from src.detection.calibration import SensorResidualCalibrator
from src.detection.edge_residual import EdgeResidualDetector, extract_alarm_episodes
from src.detection.hotelling_t2 import HotellingT2Detector, build_sensor_to_incident_link_map
from src.detection.laplacian import GraphHarmonicInterpolator


def _make_mini_graph_with_dead_end() -> tuple[nx.Graph, list[str]]:
    """Deterministic 6-node graph: 4-node loop (sensors on n0, n2) + 2-node dead-end off n1."""
    g = nx.Graph()
    for nid in ["n0", "n1", "n2", "n3", "d1", "d2"]:
        g.add_node(nid, node_type="junction", x=0.0, y=0.0, elevation_m=0.0)
    g.add_edge("n0", "n1", link_id="p_01", link_type="pipe", length_m=100.0)
    g.add_edge("n1", "n2", link_id="p_12", link_type="pipe", length_m=100.0)
    g.add_edge("n2", "n3", link_id="p_23", link_type="pipe", length_m=100.0)
    g.add_edge("n3", "n0", link_id="p_30", link_type="pipe", length_m=100.0)
    g.add_edge("n1", "d1", link_id="p_dead1", link_type="pipe", length_m=50.0)
    g.add_edge("d1", "d2", link_id="p_dead2", link_type="pipe", length_m=50.0)
    return g, ["n0", "n2"]


def test_harmonic_interpolator_preserves_sensors_and_is_shift_invariant() -> None:
    """Confirm exact recovery at sensor nodes and zero edge-residual change under uniform shift."""
    settings = get_settings()
    graph, _ = load_network_graph(settings.epanet_inp_path)
    p2018_head = pd.read_parquet(settings.processed_dir_path / "scada_2018_pressures.parquet").iloc[:5]
    sensors = list(p2018_head.columns)

    interp = GraphHarmonicInterpolator(graph, sensors, operator_norm_eps=settings.laplacian_operator_norm_eps)
    rng = np.random.default_rng(42)
    base_readings = rng.normal(loc=0.0, scale=0.4, size=(5, len(sensors)))
    shifted_readings = base_readings + 2.5

    nodes_base = interp.reconstruct_nodes(base_readings)
    nodes_shifted = interp.reconstruct_nodes(shifted_readings)

    for j, s_id in enumerate(sensors):
        s_idx = interp.node_to_idx[s_id]
        np.testing.assert_allclose(nodes_base[:, s_idx], base_readings[:, j], atol=1e-5)

    np.testing.assert_allclose(nodes_shifted - nodes_base, 2.5, atol=1e-4)

    edges_base = interp.compute_edge_residuals(base_readings)
    edges_shifted = interp.compute_edge_residuals(shifted_readings)
    np.testing.assert_allclose(edges_shifted, edges_base, atol=1e-4)


def test_harmonic_interpolator_masks_unobservable_dead_end_edges() -> None:
    """Dead-end edges with no sensor must have zero gradient and observable_edge_mask == False."""
    g, sensors = _make_mini_graph_with_dead_end()
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)

    obs_by_link = dict(zip(interp.edge_ids, interp.observable_edge_mask.tolist()))
    assert obs_by_link["p_dead1"] is False
    assert obs_by_link["p_dead2"] is False
    for loop_link in ["p_01", "p_12", "p_23", "p_30"]:
        assert obs_by_link[loop_link] is True

    # With n0=10, n2=0 on a symmetric loop, n1=n3=d1=d2=5
    rec = interp.reconstruct_nodes(np.array([10.0, 0.0]))
    assert rec[interp.node_to_idx["n1"]] == pytest.approx(5.0, abs=1e-5)
    assert rec[interp.node_to_idx["d2"]] == pytest.approx(5.0, abs=1e-5)


def test_harmonic_interpolator_rejects_missing_sensor_and_unmonitored_component() -> None:
    """Deliberately violate sensor validity and graph connectivity rules and confirm rejection."""
    g, sensors = _make_mini_graph_with_dead_end()
    with pytest.raises(ValueError, match="missing from network graph"):
        GraphHarmonicInterpolator(g, ["n0", "NON_EXISTENT"])

    g.add_edge("iso1", "iso2", link_id="p_iso", link_type="pipe", length_m=50.0)
    with pytest.raises(ValueError, match="zero sensors"):
        GraphHarmonicInterpolator(g, sensors)


def test_rolling_mean_linearity_matches_naive_edge_rolling() -> None:
    """Verify rolling_mean(sensor) @ A_edge.T equals rolling_mean(reconstruct_nodes -> edge_diff)."""
    g, sensors = _make_mini_graph_with_dead_end()
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)

    rng = np.random.default_rng(7)
    ts = pd.date_range("2018-01-01", periods=60, freq="5min")
    df = pd.DataFrame(rng.normal(0.0, 1.0, size=(60, 2)), index=ts, columns=sensors)

    # Naive path: reconstruct nodes -> difference endpoints -> rolling mean
    nodes_all = interp.reconstruct_nodes(df.to_numpy())
    naive_edges = np.empty((len(df), interp.num_edges), dtype=np.float64)
    for e_i, rec in enumerate(interp.edges):
        naive_edges[:, e_i] = nodes_all[:, interp.node_to_idx[rec.v]] - nodes_all[:, interp.node_to_idx[rec.u]]
    naive_roll = pd.DataFrame(naive_edges).rolling(12, min_periods=12).mean().to_numpy()[11:]

    # Fast linear path: rolling mean on sensors -> multiply by edge_operator
    fast_roll_s = df.rolling(12, min_periods=12).mean().to_numpy()[11:]
    fast_edges = fast_roll_s @ interp.edge_operator.T

    np.testing.assert_allclose(fast_edges, naive_roll, atol=1e-5)


def test_calibrator_rejects_unfitted_transform_and_resists_burst_outliers() -> None:
    """Verify unfitted guardrail and confirm diurnal median ignores transient burst contamination."""
    cal = SensorResidualCalibrator(timestep_minutes=5, profile_period="daily")
    ts = pd.date_range("2018-01-01", periods=288 * 10, freq="5min")
    dummy = pd.DataFrame({"n1": np.zeros(len(ts))}, index=ts)
    with pytest.raises(RuntimeError, match="must be fitted"):
        cal.transform(dummy)

    diurnal = 0.8 * np.sin(2.0 * np.pi * np.arange(len(ts)) / 288.0)
    contaminated = diurnal.copy()
    contaminated[288 * 3 : 288 * 4] += 15.0  # 1 full day of huge burst contamination out of 10 days
    calib_df = pd.DataFrame({"n1": contaminated}, index=ts)

    cal.fit(calib_df)
    clean_test = pd.DataFrame({"n1": diurnal[:288]}, index=ts[:288])
    corrected = cal.transform(clean_test)
    assert float(np.max(np.abs(corrected["n1"].to_numpy()))) < 1e-5


def test_edge_residual_detector_catches_leak_and_blocks_single_tick_spike() -> None:
    """Confirm healthy signal gives 0 alarms, single spike is blocked by persistence, sustained leak is caught."""
    g, sensors = _make_mini_graph_with_dead_end()
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)

    rng = np.random.default_rng(123)
    n_calib = 400
    ts_calib = pd.date_range("2018-01-01", periods=n_calib, freq="5min")
    calib_df = pd.DataFrame(rng.normal(0.0, 0.05, size=(n_calib, 2)), index=ts_calib, columns=sensors)

    detector = EdgeResidualDetector(
        interpolator=interp,
        window_steps=6,
        alpha=4.0,
        persistence_steps=4,
        min_edge_mad_m=1e-5,
    ).fit(calib_df)

    # Test 1: healthy + single isolated spike shorter than persistence -> 0 alarms
    n_test = 120
    ts_test = pd.date_range("2019-01-01", periods=n_test, freq="5min")
    spike_data = rng.normal(0.0, 0.05, size=(n_test, 2))
    spike_data[40, 0] += 0.6  # short impulse that exceeds rolling mean briefly (< persistence=4)
    # Force a strict persistence check using window=1 on a single-step spike
    det_strict = EdgeResidualDetector(
        interpolator=interp, window_steps=1, alpha=4.0, persistence_steps=4, min_edge_mad_m=1e-5
    ).fit(calib_df)
    spike_res = det_strict.score(pd.DataFrame(spike_data, index=ts_test, columns=sensors))
    assert bool(spike_res["raw_exceed"].iloc[40]) is True
    assert int(spike_res["is_alarm"].sum()) == 0

    # Test 2: sustained localized pressure drop on sensor n0 -> alarm raised on an observable loop edge
    leak_data = rng.normal(0.0, 0.05, size=(n_test, 2))
    leak_data[60:, 0] += 1.5
    leak_res = detector.score(pd.DataFrame(leak_data, index=ts_test, columns=sensors))
    assert int(leak_res.iloc[:60]["is_alarm"].sum()) == 0
    assert int(leak_res.iloc[60:]["is_alarm"].sum()) > 20
    episodes = extract_alarm_episodes(leak_res, merge_gap_steps=20)
    assert len(episodes) == 1
    assert episodes["flagged_link_id"].iloc[0] in {"p_01", "p_12", "p_23", "p_30"}


def test_hotelling_t2_catches_sustained_anomaly_and_blocks_single_spike() -> None:
    """Verify Hotelling's T² rejects single-tick spikes and localises sustained drops to the right sensor."""
    g, sensors = _make_mini_graph_with_dead_end()
    sensor_to_link = build_sensor_to_incident_link_map(g, sensors)

    rng = np.random.default_rng(99)
    ts_calib = pd.date_range("2018-01-01", periods=400, freq="5min")
    calib_df = pd.DataFrame(rng.normal(0.0, 0.05, size=(400, 2)), index=ts_calib, columns=sensors)

    ts_test = pd.date_range("2019-01-01", periods=100, freq="5min")
    spike_data = rng.normal(0.0, 0.05, size=(100, 2))
    spike_data[30, 1] += 2.0
    t2_strict = HotellingT2Detector(
        sensor_nodes=sensors,
        sensor_to_link=sensor_to_link,
        window_steps=1,
        alpha=4.0,
        persistence_steps=4,
        cov_ridge=0.01,
    ).fit(calib_df)
    spike_res = t2_strict.score(pd.DataFrame(spike_data, index=ts_test, columns=sensors))
    assert bool(spike_res["raw_exceed"].iloc[30]) is True
    assert int(spike_res["is_alarm"].sum()) == 0

    leak_data = rng.normal(0.0, 0.05, size=(100, 2))
    leak_data[50:, 1] += 1.5  # drop on n2
    t2 = HotellingT2Detector(
        sensor_nodes=sensors,
        sensor_to_link=sensor_to_link,
        window_steps=6,
        alpha=4.0,
        persistence_steps=4,
        cov_ridge=0.01,
    ).fit(calib_df)
    leak_res = t2.score(pd.DataFrame(leak_data, index=ts_test, columns=sensors))
    assert int(leak_res.iloc[:50]["is_alarm"].sum()) == 0
    assert int(leak_res.iloc[50:]["is_alarm"].sum()) > 15
    assert leak_res.loc[leak_res["is_alarm"], "top_sensor_id"].mode().iloc[0] == "n2"


def test_baseline_offset_loader_and_zero_pandas4_warnings() -> None:
    """Verify verified day_offsets from baseline_metadata.json and zero warnings from expand_weekly_baseline."""
    settings = get_settings()
    assert get_verified_day_offset(settings.baseline_metadata_path, 2018) == 0
    assert get_verified_day_offset(settings.baseline_metadata_path, 2019) == 6
    with pytest.raises(KeyError):
        get_verified_day_offset(settings.baseline_metadata_path, 2099)

    weekly = pd.read_parquet(settings.baseline_weekly_path)
    ts = pd.DatetimeIndex(["2019-01-01 00:00:00", "2019-01-01 00:05:00"])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _ = expand_weekly_baseline(weekly, ts, settings.timestep_minutes, day_offset=6, columns=["n1"])
    assert caught == [], f"Unexpected warnings: {[str(w.message) for w in caught]}"


def test_real_ltown_phase2a_artifacts_are_clean_and_valid() -> None:
    """Confirm Phase 2a real-data Parquet outputs and diagnostics exist, have 105120 rows, and valid links."""
    settings = get_settings()
    _, meta = load_network_graph(settings.epanet_inp_path)
    valid_links = set(meta["link_to_edge"].keys())

    assert settings.detections_edge_path.is_file()
    assert settings.detections_t2_path.is_file()
    assert settings.phase2a_diagnostics_path.is_file()

    diag = json.loads(settings.phase2a_diagnostics_path.read_text(encoding="utf-8"))
    gi = diag["graph_interpolator"]
    assert gi["num_nodes"] == 785
    assert gi["num_edges"] == 909
    assert gi["num_observable_edges"] + gi["num_unobservable_dead_end_edges"] == 909
    assert gi["num_active_calibrated_edges"] > 0

    for path in [settings.detections_edge_path, settings.detections_t2_path]:
        df = pd.read_parquet(path)
        assert len(df) == settings.expected_steps_per_year
        assert isinstance(df.index, pd.DatetimeIndex)
        assert int(df["score"].isna().sum()) == 0
        assert np.isfinite(df["score"].to_numpy()).all()
        alarmed_links = set(df.loc[df["is_alarm"], "flagged_link_id"].unique())
        assert alarmed_links.issubset(valid_links), f"Invalid link IDs flagged: {alarmed_links - valid_links}"
