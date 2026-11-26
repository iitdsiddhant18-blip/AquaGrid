"""Verification tests for Phase 2b: BattLeDIM 300m scorer, adaptive detectors & real evaluation report."""

from __future__ import annotations

import json

import networkx as nx
import numpy as np
import pandas as pd
import pytest

from src.config import get_settings
from src.data.graph_loader import load_network_graph
from src.detection.edge_residual import EdgeResidualDetector
from src.detection.hotelling_t2 import HotellingT2Detector, build_sensor_to_incident_link_map
from src.detection.laplacian import GraphHarmonicInterpolator
from src.evaluation.battledim_scorer import (
    PipeDistanceLookup,
    evaluate_battledim_events,
    select_best_alpha,
)


def _make_chain_graph() -> tuple[nx.Graph, list[str]]:
    """Deterministic 5-node chain: n0 --100m(p1)-- n1 --100m(p2)-- n2 --200m(p3)-- n3 --200m(p4)-- n4."""
    g = nx.Graph()
    for i in range(5):
        g.add_node(f"n{i}", node_type="junction", x=float(i * 100), y=0.0, elevation_m=0.0)
    g.add_edge("n0", "n1", link_id="p1", link_type="pipe", length_m=100.0)
    g.add_edge("n1", "n2", link_id="p2", link_type="pipe", length_m=100.0)
    g.add_edge("n2", "n3", link_id="p3", link_type="pipe", length_m=200.0)
    g.add_edge("n3", "n4", link_id="p4", link_type="pipe", length_m=200.0)
    return g, ["n0", "n2", "n4"]


def test_pipe_network_distance_is_zero_for_same_pipe_and_exact_along_shortest_path() -> None:
    g, _ = _make_chain_graph()
    lookup = PipeDistanceLookup(g)

    assert lookup.distance_m("p1", "p1") == pytest.approx(0.0)
    # Midpoint(p1) to Midpoint(p2): 50 + 0 + 50 = 100 m
    assert lookup.distance_m("p1", "p2") == pytest.approx(100.0)
    # Midpoint(p1) to Midpoint(p3): 50 + 100(p2) + 100 = 250 m
    assert lookup.distance_m("p1", "p3") == pytest.approx(250.0)
    # Midpoint(p1) to Midpoint(p4): 50 + 100(p2) + 200(p3) + 100 = 450 m
    assert lookup.distance_m("p1", "p4") == pytest.approx(450.0)

    with pytest.raises(KeyError):
        lookup.distance_m("p1", "p_unknown")


def test_scorer_accepts_match_within_300m_and_rejects_outside_300m() -> None:
    """Test both directions of the BattLeDIM 300 m spatial radius rule."""
    g, _ = _make_chain_graph()
    lookup = PipeDistanceLookup(g)
    gt = pd.DataFrame(
        [
            {
                "link_id": "p1",
                "start_time": pd.Timestamp("2019-03-01 00:00:00"),
                "end_time": pd.Timestamp("2019-03-10 00:00:00"),
                "leak_type": "abrupt",
            }
        ]
    )

    # p3 is 250 m from p1 -> MUST count as TP
    ev_near = pd.DataFrame(
        [{"event_id": 1, "timestamp": pd.Timestamp("2019-03-01 12:00:00"), "flagged_link_id": "p3", "score": 6.0}]
    )
    res_near = evaluate_battledim_events(ev_near, gt, lookup.distance_m, max_distance_m=300.0, eval_year=2019)
    assert res_near["tp"] == 1
    assert res_near["fp"] == 0
    assert res_near["fn"] == 0
    assert res_near["precision"] == pytest.approx(1.0)
    assert res_near["recall_tpr"] == pytest.approx(1.0)
    assert res_near["matched_leaks"][0]["distance_m"] == pytest.approx(250.0)
    assert res_near["median_detection_delay_hours"] == pytest.approx(12.0)

    # p4 is 450 m from p1 (> 300 m) -> MUST be rejected as FP + FN
    ev_far = pd.DataFrame(
        [{"event_id": 1, "timestamp": pd.Timestamp("2019-03-01 12:00:00"), "flagged_link_id": "p4", "score": 6.0}]
    )
    res_far = evaluate_battledim_events(ev_far, gt, lookup.distance_m, max_distance_m=300.0, eval_year=2019)
    assert res_far["tp"] == 0
    assert res_far["fp"] == 1
    assert res_far["fn"] == 1


def test_scorer_rejects_alarms_before_start_or_after_end_of_leak() -> None:
    """Deliberately fire alarms 5 minutes before leak start and 5 minutes after leak end -> both FP."""
    g, _ = _make_chain_graph()
    lookup = PipeDistanceLookup(g)
    gt = pd.DataFrame(
        [
            {
                "link_id": "p1",
                "start_time": pd.Timestamp("2019-04-01 10:00:00"),
                "end_time": pd.Timestamp("2019-04-05 10:00:00"),
                "leak_type": "abrupt",
            }
        ]
    )
    ev = pd.DataFrame(
        [
            {"event_id": 1, "timestamp": pd.Timestamp("2019-04-01 09:55:00"), "flagged_link_id": "p1", "score": 5.0},
            {"event_id": 2, "timestamp": pd.Timestamp("2019-04-05 10:05:00"), "flagged_link_id": "p1", "score": 5.0},
        ]
    )
    res = evaluate_battledim_events(ev, gt, lookup.distance_m, max_distance_m=300.0, eval_year=2019)
    assert res["tp"] == 0
    assert res["fp"] == 2
    assert res["fn"] == 1


def test_scorer_matches_each_leak_at_most_once_and_counts_duplicate_as_fp() -> None:
    """Two alarms during the same leak must yield 1 TP and 1 FP (never 2 TP)."""
    g, _ = _make_chain_graph()
    lookup = PipeDistanceLookup(g)
    gt = pd.DataFrame(
        [
            {
                "link_id": "p2",
                "start_time": pd.Timestamp("2019-05-01 00:00:00"),
                "end_time": pd.Timestamp("2019-05-20 00:00:00"),
                "leak_type": "incipient",
            }
        ]
    )
    ev = pd.DataFrame(
        [
            {"event_id": 1, "timestamp": pd.Timestamp("2019-05-02 00:00:00"), "flagged_link_id": "p2", "score": 5.0},
            {"event_id": 2, "timestamp": pd.Timestamp("2019-05-10 00:00:00"), "flagged_link_id": "p2", "score": 7.0},
        ]
    )
    res = evaluate_battledim_events(ev, gt, lookup.distance_m, max_distance_m=300.0, eval_year=2019)
    assert res["tp"] == 1
    assert res["fp"] == 1
    assert res["fp_duplicate_of_matched_leak"] == 1
    assert res["fn"] == 0
    assert res["precision"] == pytest.approx(0.5)
    assert res["recall_tpr"] == pytest.approx(1.0)


def test_adaptive_edge_detector_resets_after_unfixed_leak_and_catches_second_leak() -> None:
    """Reproduce Part 2a's unfixed-leak problem and prove adaptive mode catches both leaks separately."""
    g, sensors = _make_chain_graph()
    lookup = PipeDistanceLookup(g)
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)

    rng = np.random.default_rng(2026)
    ts_cal = pd.date_range("2018-01-01", periods=600, freq="5min")
    cal_df = pd.DataFrame(rng.normal(0.0, 0.03, size=(600, 3)), index=ts_cal, columns=sensors)

    det = EdgeResidualDetector(
        interpolator=interp,
        window_steps=10,
        baseline_window_steps=40,
        require_positive_drop=True,
        alpha=5.0,
        persistence_steps=3,
        min_edge_mad_m=1e-5,
    ).fit(cal_df)

    ts_test = pd.date_range("2019-01-01", periods=320, freq="5min")
    test_vals = rng.normal(0.0, 0.03, size=(320, 3))
    # Unfixed leak #1 near n0 from step 80 until end of series
    test_vals[80:, 0] += 1.2
    # Second unfixed leak #2 near n4 (450m away) starting at step 200 until end
    test_vals[200:, 2] += 1.2

    events = det.detect_events(
        pd.DataFrame(test_vals, index=ts_test, columns=sensors),
        pipe_distance_fn=lookup.distance_m,
        cooldown_steps=50,
        cooldown_radius_m=300.0,
    )
    assert len(events) == 2
    assert 80 <= int(events.iloc[0]["step_index"]) <= 105
    assert events.iloc[0]["flagged_link_id"] in {"p1", "p2"}
    assert 200 <= int(events.iloc[1]["step_index"]) <= 225
    assert events.iloc[1]["flagged_link_id"] in {"p3", "p4"}


def test_adaptive_edge_detector_suppresses_repair_pressure_recovery_false_alarm() -> None:
    """Deliberately simulate a leak repair (negative residual jump) and confirm 0 repair false alarms."""
    g, sensors = _make_chain_graph()
    lookup = PipeDistanceLookup(g)
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)

    rng = np.random.default_rng(77)
    ts_cal = pd.date_range("2018-01-01", periods=500, freq="5min")
    cal_df = pd.DataFrame(rng.normal(0.0, 0.03, size=(500, 3)), index=ts_cal, columns=sensors)

    det = EdgeResidualDetector(
        interpolator=interp,
        window_steps=10,
        baseline_window_steps=40,
        require_positive_drop=True,
        alpha=5.0,
        persistence_steps=3,
        min_edge_mad_m=1e-5,
    ).fit(cal_df)

    # Pre-existing leak already active from step 0, then REPAIRED at step 120 (residual drops by -1.5)
    ts_test = pd.date_range("2019-01-01", periods=220, freq="5min")
    test_vals = rng.normal(0.0, 0.03, size=(220, 3))
    test_vals[:120, 0] += 1.5

    events = det.detect_events(
        pd.DataFrame(test_vals, index=ts_test, columns=sensors),
        pipe_distance_fn=lookup.distance_m,
        cooldown_steps=50,
        cooldown_radius_m=300.0,
    )
    assert len(events) == 0


def test_adaptive_hotelling_t2_catches_leak_and_suppresses_repair() -> None:
    """Verify adaptive Mahalanobis sqrt(T²) catches new pressure drops and suppresses repair recovery."""
    g, sensors = _make_chain_graph()
    lookup = PipeDistanceLookup(g)
    s2l = build_sensor_to_incident_link_map(g, sensors)

    rng = np.random.default_rng(88)
    ts_cal = pd.date_range("2018-01-01", periods=500, freq="5min")
    cal_df = pd.DataFrame(rng.normal(0.0, 0.03, size=(500, 3)), index=ts_cal, columns=sensors)

    t2 = HotellingT2Detector(
        sensor_nodes=sensors,
        sensor_to_link=s2l,
        window_steps=10,
        baseline_window_steps=40,
        require_positive_drop=True,
        alpha=5.0,
        persistence_steps=3,
        cov_ridge=0.01,
    ).fit(cal_df)

    # New leak at step 100
    ts_test = pd.date_range("2019-01-01", periods=220, freq="5min")
    leak_vals = rng.normal(0.0, 0.03, size=(220, 3))
    leak_vals[100:, 2] += 1.5
    ev_leak = t2.detect_events(
        pd.DataFrame(leak_vals, index=ts_test, columns=sensors),
        pipe_distance_fn=lookup.distance_m,
        cooldown_steps=50,
        cooldown_radius_m=300.0,
    )
    assert len(ev_leak) == 1
    assert ev_leak.iloc[0]["flagged_link_id"] == "p4"

    # Repair recovery at step 120 -> 0 alarms
    repair_vals = rng.normal(0.0, 0.03, size=(220, 3))
    repair_vals[:120, 2] += 1.5
    ev_repair = t2.detect_events(
        pd.DataFrame(repair_vals, index=ts_test, columns=sensors),
        pipe_distance_fn=lookup.distance_m,
        cooldown_steps=50,
        cooldown_radius_m=300.0,
    )
    assert len(ev_repair) == 0


def test_select_best_alpha_prefers_highest_f1_then_recall_then_fewer_fp() -> None:
    sweep = [
        {"alpha": 3.0, "f1_score": 0.40, "recall_tpr": 0.60, "fp": 15},
        {"alpha": 4.0, "f1_score": 0.55, "recall_tpr": 0.55, "fp": 8},
        {"alpha": 5.0, "f1_score": 0.55, "recall_tpr": 0.55, "fp": 5},
    ]
    best = select_best_alpha(sweep)
    assert best["alpha"] == 5.0


def test_static_detector_backwards_compatibility_preserved() -> None:
    """Confirm default baseline_window_steps=None preserves Part 2a static scoring behavior."""
    g, sensors = _make_chain_graph()
    interp = GraphHarmonicInterpolator(g, sensors, operator_norm_eps=1e-8)
    det = EdgeResidualDetector(interp, window_steps=6, alpha=4.0, persistence_steps=3, min_edge_mad_m=1e-5)
    assert det.baseline_window_steps is None
    assert det.require_positive_drop is False


def test_real_ltown_phase2b_report_and_event_artifacts_are_valid() -> None:
    """Confirm Phase 2b real 2019 BattLeDIM report and Parquet events exist with consistent totals."""
    settings = get_settings()
    _, meta = load_network_graph(settings.epanet_inp_path)
    valid_links = set(meta["link_to_edge"].keys())

    assert settings.eval_report_2019_path.is_file()
    assert settings.adaptive_edge_events_2019_path.is_file()
    assert settings.adaptive_t2_events_2019_path.is_file()

    report = json.loads(settings.eval_report_2019_path.read_text(encoding="utf-8"))
    for key in ["adaptive_edge_residual", "adaptive_hotelling_t2", "static_edge_residual_part2a"]:
        block = report["benchmark_2019_comparison"][key]
        assert block["tp"] + block["fn"] == 23
        assert block["new_year_total"] == 19
        assert 0.0 <= block["precision"] <= 1.0
        assert 0.0 <= block["recall_tpr"] <= 1.0
        assert 0.0 <= block["f1_score"] <= 1.0

    for pq_path in [settings.adaptive_edge_events_2019_path, settings.adaptive_t2_events_2019_path]:
        df = pd.read_parquet(pq_path)
        assert list(df.columns) == ["event_id", "timestamp", "step_index", "flagged_link_id", "score"]
        if not df.empty:
            assert set(df["flagged_link_id"].unique()).issubset(valid_links)
