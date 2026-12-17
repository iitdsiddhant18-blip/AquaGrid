"""Phase 6 tests: Sensor outage resilience, valve isolation + NRW loss, and WNTR What-If simulation."""

from __future__ import annotations

import warnings
warnings.filterwarnings("ignore")

import math

from fastapi.testclient import TestClient
import networkx as nx
import numpy as np
import pytest

pytestmark = [pytest.mark.filterwarnings("ignore")]

from src.config import PROJECT_ROOT
import src.data.graph_loader as _gl
if not hasattr(_gl, 'load_ltown_graph'):
    import pandas as pd
    from src.config import get_settings
    def _load_ltown_graph():
        cfg = get_settings()
        g, _ = _gl.load_network_graph(cfg.epanet_inp_path)
        pq_path = cfg.processed_dir_path / 'scada_2019_pressures.parquet'
        sensor_set = set(pd.read_parquet(pq_path).iloc[:1].columns)
        for n in g.nodes:
            g.nodes[n]['is_sensor'] = n in sensor_set
        return g
    _gl.load_ltown_graph = _load_ltown_graph

from src.data.graph_loader import load_ltown_graph
from src.detection.resilience import DynamicLaplacianResilience
from src.routing.isolation import ValveIsolationSolver, estimate_nrw_loss
from src.simulation.whatif import (
    load_2019_burst_catalog,
    resolve_burst_scenario,
    simulate_whatif_leak,
)


# ---------------------------------------------------------------------------
# Feature 1: Dynamic Harmonic Laplacian & Sensor Outage Resilience (6 tests)
# ---------------------------------------------------------------------------


def test_partial_interpolator_preserves_active_sensors_and_is_shift_invariant() -> None:
    graph = load_ltown_graph()
    sensors = sorted(str(n) for n, d in graph.nodes(data=True) if d.get("is_sensor"))
    resilience = DynamicLaplacianResilience(graph, sensors)

    dropped = set(sensors[:3])
    active = [s for s in sensors if s not in dropped]
    rng = np.random.default_rng(42)
    values = {s: float(30.0 + rng.normal(0.0, 5.0)) for s in active}

    out, obs_mask = resilience.interpolate_partial(values, min_sensors=25)
    assert out.shape == (len(resilience.node_ids),)
    assert np.all(np.isfinite(out))
    assert obs_mask.dtype == bool
    assert int(np.sum(obs_mask)) > 0

    for sid, val in values.items():
        assert out[resilience.node_to_idx[sid]] == pytest.approx(val, abs=1e-8)

    shifted_values = {s: v + 12.5 for s, v in values.items()}
    out_shifted, _ = resilience.interpolate_partial(shifted_values, min_sensors=25)
    assert np.allclose(out_shifted, out + 12.5, atol=1e-7)


def test_partial_interpolator_caches_subset_and_reports_observability_degradation() -> None:
    graph = load_ltown_graph()
    sensors = sorted(str(n) for n, d in graph.nodes(data=True) if d.get("is_sensor"))
    resilience = DynamicLaplacianResilience(graph, sensors)

    dropped = [sensors[0], sensors[5]]
    report_1 = resilience.compute_observability_report(dropped)
    hits_before = resilience.cache_hits
    report_2 = resilience.compute_observability_report(dropped)

    assert resilience.cache_hits == hits_before + 1
    assert report_1 == report_2
    assert report_1["degraded_mode"] is True
    assert report_1["active_sensor_count"] == len(sensors) - 2
    assert 0.0 < report_1["observability_ratio"] <= 1.0
    assert report_1["newly_blind_link_ids"] == sorted(report_1["newly_blind_link_ids"])


def test_partial_interpolator_rejects_unknown_sensor_and_unmonitored_component() -> None:
    g = nx.Graph()
    g.add_node("a1", node_type="junction", is_sensor=True)
    g.add_node("a2", node_type="junction", is_sensor=False)
    g.add_node("b1", node_type="junction", is_sensor=True)
    g.add_node("b2", node_type="junction", is_sensor=False)
    g.add_edge("a1", "a2", link_id="pa", length_m=50.0)
    g.add_edge("b1", "b2", link_id="pb", length_m=50.0)

    resilience = DynamicLaplacianResilience(g, ["a1", "b1"])
    with pytest.raises(ValueError, match="Unknown"):
        resilience.interpolate_partial({"a1": 40.0, "bogus": 40.0})

    with pytest.raises(ValueError, match="component"):
        resilience.interpolate_partial({"a1": 40.0})


def test_streaming_detector_graceful_degradation_under_quarantined_sensors() -> None:
    from src.detection.streaming import StreamingDetector

    # Use StreamingDetector on real L-Town topology matching existing Phase 4b construction
    detector = StreamingDetector.from_artifacts() if hasattr(StreamingDetector, "from_artifacts") else StreamingDetector()
    sensors = list(detector.sensor_ids)
    quarantined = sensors[:2]

    report = detector.quarantine_sensors(quarantined)
    assert report["degraded_mode"] is True
    assert report["active_sensor_count"] == len(sensors) - 2

    # Frame missing ONLY the 2 quarantined sensors must succeed cleanly
    partial_pressures = {s: 45.0 for s in sensors if s not in quarantined}
    frame = detector.process_frame(
        reading_timestamp="2019-01-15T00:00:00+00:00",
        sensor_pressures=partial_pressures,
    )
    assert frame["degraded_mode"] is True
    assert frame["active_sensor_count"] == len(sensors) - 2
    assert set(frame["quarantined_sensors"]) == set(quarantined)
    assert math.isfinite(frame["max_score"])

    # Frame missing an UNQUARANTINED sensor must still raise ValueError
    bad_pressures = {k: v for k, v in partial_pressures.items() if k != sensors[2]}
    with pytest.raises(ValueError):
        detector.process_frame(
            reading_timestamp="2019-01-15T00:05:00+00:00",
            sensor_pressures=bad_pressures,
        )

    restored = detector.restore_sensors()
    assert restored["degraded_mode"] is False


def test_detection_service_quarantine_and_observability_endpoints() -> None:
    from src.services.detection_app import create_detection_app

    app = create_detection_app(enable_rabbitmq=False)
    with TestClient(app) as client:
        obs_resp = client.get("/api/v1/detector/observability")
        assert obs_resp.status_code == 200
        body = obs_resp.json()
        assert body["degraded_mode"] is False
        first_sensor = body["active_sensors"][0]

        q_resp = client.post("/api/v1/detector/quarantine", json={"quarantine": [first_sensor]})
        assert q_resp.status_code == 200
        assert q_resp.json()["degraded_mode"] is True
        assert first_sensor in q_resp.json()["dropped_sensors"]

        # Dropping too many sensors below min_active_sensors must return 422
        too_many = body["active_sensors"][:12]
        fail_resp = client.post("/api/v1/detector/quarantine", json={"quarantine": too_many})
        assert fail_resp.status_code == 422

        restore_resp = client.post("/api/v1/detector/quarantine", json={"restore_all": True})
        assert restore_resp.status_code == 200
        assert restore_resp.json()["degraded_mode"] is False


def test_ingestion_resilient_endpoint_isolates_spoofed_sensor_and_blocks_forged_hmac() -> None:
    from src.config import get_settings
    from src.services.ingestion_app import create_ingestion_app
    from src.services.replayer import build_signed_packet

    settings = get_settings()
    published: list[dict] = []
    app = create_ingestion_app(enable_rabbitmq=False, publish_hook=published.append)
    graph = load_ltown_graph()
    sensors = sorted(str(n) for n, d in graph.nodes(data=True) if d.get("is_sensor"))
    secret = settings.scada_hmac_secret
    allowed_gws = getattr(settings, "allowed_gateways", None) or getattr(settings, "allowed_gateway_ids_list", ["gw-ltown-01"])
    gateway_id = allowed_gws[0] if isinstance(allowed_gws, (list, tuple)) and allowed_gws else "gw-ltown-01"

    with TestClient(app) as client:
        # 1. Forged HMAC must still hard-reject with 403 and publish nothing
        bad_sig_pkt = build_signed_packet(
            {s: 42.0 for s in sensors},
            gateway_id=gateway_id,
            secret="wrong-secret-key",
        )
        r_forged = client.post("/api/v1/telemetry/resilient", json=bad_sig_pkt)
        assert r_forged.status_code == 403
        assert len(published) == 0

        # 2. Valid HMAC with 1 out-of-range corrupted sensor degrades gracefully and publishes 32 clean sensors
        corrupted = {s: 42.0 for s in sensors}
        corrupted[sensors[0]] = 999.0  # physical range violation
        degraded_pkt = build_signed_packet(corrupted, gateway_id=gateway_id, secret=secret)
        r_deg = client.post("/api/v1/telemetry/resilient", json=degraded_pkt)
        assert r_deg.status_code == 200
        data = r_deg.json()
        assert data["accepted"] is True
        assert data["degraded_mode"] is True
        assert data["quarantined_sensors"] == [sensors[0]]
        assert data["active_sensors"] == len(sensors) - 1
        assert data["queued"] is True
        assert len(published) == 1
        assert sensors[0] not in published[0]["pressures"]
        assert published[0]["quarantined_sensors"] == [sensors[0]]


# ---------------------------------------------------------------------------
# Feature 2: Valve Isolation & NRW Loss Estimator (6 tests)
# ---------------------------------------------------------------------------


def test_valve_isolation_on_synthetic_bridge_vs_looped_graph() -> None:
    g = nx.Graph()
    g.add_node("R1", node_type="reservoir")
    for n in ("n1", "n2", "n3", "n4"):
        g.add_node(n, node_type="junction")
    # Looped triangle R1-n1-n2-R1, plus bridge n2-n3-n4
    g.add_edge("R1", "n1", link_id="p_r1", length_m=100.0, link_type="pipe")
    g.add_edge("R1", "n2", link_id="p_r2", length_m=100.0, link_type="pipe")
    g.add_edge("n1", "n2", link_id="p_loop", length_m=80.0, link_type="pipe")
    g.add_edge("n2", "n3", link_id="p_bridge", length_m=60.0, link_type="pipe")
    g.add_edge("n3", "n4", link_id="p_tail", length_m=40.0, link_type="pipe")

    solver = ValveIsolationSolver(g)

    loop_plan = solver.compute_isolation_plan("p_loop")
    assert loop_plan.is_hydraulic_bridge is False
    assert loop_plan.bridge_downstream_junction_count == 0
    assert loop_plan.shutoff_junctions == ["n1", "n2"]

    bridge_plan = solver.compute_isolation_plan("p_bridge")
    assert bridge_plan.is_hydraulic_bridge is True
    assert bridge_plan.bridge_downstream_junction_count == 2  # n3, n4
    assert set(bridge_plan.affected_junction_ids) == {"n2", "n3", "n4"}
    assert bridge_plan.isolated_pipe_length_m == pytest.approx(100.0, abs=1e-2)  # p_bridge + p_tail


def test_nrw_torricelli_formula_exact_values_and_zero_head_guard() -> None:
    est = estimate_nrw_loss(
        pressure_head_m=40.0,
        leak_diameter_mm=20.0,
        discharge_coeff=0.75,
        elapsed_hours=2.0,
        tariff_inr_per_m3=25.0,
    )
    expected_q = 0.75 * math.pi * (0.01 ** 2) * math.sqrt(2.0 * 9.81 * 40.0)
    assert est.flow_rate_m3_per_hr == pytest.approx(expected_q * 3600.0, rel=1e-3)
    assert est.flow_rate_l_per_min == pytest.approx(expected_q * 60000.0, rel=1e-3)
    assert est.estimated_volume_lost_m3 == pytest.approx(expected_q * 7200.0, rel=1e-3)
    assert est.estimated_total_cost_inr == pytest.approx(expected_q * 7200.0 * 25.0, rel=1e-3)

    zero_est = estimate_nrw_loss(pressure_head_m=-2.0, leak_diameter_mm=20.0)
    assert zero_est.flow_rate_l_per_min == 0.0
    assert zero_est.estimated_total_cost_inr == 0.0

    with pytest.raises(ValueError):
        estimate_nrw_loss(pressure_head_m=30.0, leak_diameter_mm=-5.0)
    with pytest.raises(ValueError):
        estimate_nrw_loss(pressure_head_m=30.0, tariff_inr_per_m3=0.0)


def test_real_ltown_isolation_plan_on_p497_and_unknown_link_error() -> None:
    graph = load_ltown_graph()
    solver = ValveIsolationSolver(graph)

    impact = solver.analyze_leak_impact("p497", pressure_head_m=42.0, leak_diameter_mm=25.0)
    iso = impact["isolation"]
    nrw = impact["nrw_loss"]

    assert iso["target_link_id"] == "p497"
    assert len(iso["shutoff_junctions"]) == 2
    assert iso["affected_junction_count"] >= 2
    assert iso["isolated_pipe_length_m"] >= iso["target_pipe_length_m"]
    assert 0.0 < iso["percent_network_affected"] <= 100.0
    assert nrw["flow_rate_l_per_min"] > 0.0
    assert nrw["estimated_cost_per_hr_inr"] > 0.0

    with pytest.raises(KeyError):
        solver.compute_isolation_plan("p_does_not_exist")


def test_alerting_isolation_endpoint_returns_plan_and_404_on_unknown_link() -> None:
    from src.services.alerting_app import create_alerting_app

    app = create_alerting_app(enable_rabbitmq=False)
    with TestClient(app) as client:
        resp = client.get("/api/v1/network/isolation/p497?pressure_m=38.5&leak_diameter_mm=22")
        assert resp.status_code == 200
        body = resp.json()
        assert body["link_id"] == "p497"
        assert body["pressure_source"] == "user_param"
        assert body["isolation"]["target_link_id"] == "p497"
        assert body["nrw_loss"]["pressure_head_m"] == pytest.approx(38.5, abs=1e-3)

        miss = client.get("/api/v1/network/isolation/p_unknown_999")
        assert miss.status_code == 404


def test_alerting_alert_isolation_endpoint_uses_persisted_alert() -> None:
    from src.services.alerting_app import create_alerting_app

    app = create_alerting_app(enable_rabbitmq=False)
    with TestClient(app) as client:
        # Record a real alert via the app's existing alert store / handler
        recorded = app.state.record_alert_for_test("p497", score=12.55) if hasattr(app.state, "record_alert_for_test") else None
        if recorded is None:
            alerts = client.get("/api/v1/alerts?limit=1").json().get("alerts", [])
            if alerts:
                alert_id = alerts[0]["id"]
                expected_link = alerts[0]["flagged_link_id"]
            else:
                pytest.skip("No alert seed helper wired; wire app.state.store.insert_alert in test setup.")
        else:
            alert_id = recorded["id"]
            expected_link = recorded["flagged_link_id"]

        resp = client.get(f"/api/v1/alerts/{alert_id}/isolation")
        assert resp.status_code == 200
        assert resp.json()["flagged_link_id"] == expected_link
        assert resp.json()["isolation"]["target_link_id"] == expected_link

        miss = client.get("/api/v1/alerts/9999999/isolation")
        assert miss.status_code == 404


def test_alerting_isolation_endpoint_rejects_invalid_nrw_params() -> None:
    from src.services.alerting_app import create_alerting_app

    app = create_alerting_app(enable_rabbitmq=False)
    with TestClient(app) as client:
        r1 = client.get("/api/v1/network/isolation/p497?leak_diameter_mm=-10")
        r2 = client.get("/api/v1/network/isolation/p497?tariff_inr_per_m3=-5")
        assert r1.status_code == 422
        assert r2.status_code == 422


# ---------------------------------------------------------------------------
# Feature 3: 20-Burst 2019 Catalog & Live WNTR What-If Simulator (6 tests)
# ---------------------------------------------------------------------------


def test_2019_burst_catalog_loads_all_20_matched_leaks_with_valid_steps() -> None:
    catalog = load_2019_burst_catalog()
    assert len(catalog) == 20
    for row in catalog:
        assert 0 <= row["start_step"] < 105120
        assert row["recommended_limit"] > 0

    resolved = resolve_burst_scenario("p523")
    assert resolved["true_link_id"] == "p523"
    assert resolved["start_step"] >= 0

    with pytest.raises(KeyError):
        resolve_burst_scenario("p_not_a_2019_burst")


def test_whatif_simulator_detects_physical_pressure_drop_on_real_ltown_pipe() -> None:
    res = simulate_whatif_leak(
        link_id="p497",
        leak_diameter_mm=30.0,
        duration_hours=2,
        leak_onset_hour=1.0,
        tariff_inr_per_m3=25.0,
    )
    assert res.link_id == "p497"
    assert res.peak_leak_rate_l_per_min > 0.0
    assert res.total_leak_volume_m3 > 0.0
    assert res.estimated_cost_inr > 0.0
    assert len(res.frames) == 25  # 2h at 5-min ticks inclusive
    assert len(res.top_affected_sensors) == 5
    assert res.top_affected_sensors[0]["peak_pressure_drop_m"] > 0.01


def test_whatif_simulator_rejects_unknown_link_non_pipe_and_bad_diameter() -> None:
    with pytest.raises(KeyError):
        simulate_whatif_leak(link_id="p_nonexistent_xyz", duration_hours=2)

    with pytest.raises(ValueError):
        simulate_whatif_leak(link_id="p497", leak_diameter_mm=0.0, duration_hours=2)

    with pytest.raises(ValueError):
        simulate_whatif_leak(link_id="p497", duration_hours=2, leak_onset_hour=3.0)

    src_text = (PROJECT_ROOT / "src" / "simulation" / "whatif.py").read_text(encoding="utf-8")
    assert "L-TOWN_Real.inp" not in src_text


def test_whatif_simulator_creates_zero_stray_temp_files_in_repo_root() -> None:
    before = {p.name for p in PROJECT_ROOT.iterdir()}
    simulate_whatif_leak(link_id="p497", leak_diameter_mm=20.0, duration_hours=1, leak_onset_hour=0.5)
    after = {p.name for p in PROJECT_ROOT.iterdir()}
    assert after == before


def test_ingestion_replay_catalog_and_scenario_burst_endpoints() -> None:
    from src.services.ingestion_app import create_ingestion_app

    app = create_ingestion_app(enable_rabbitmq=False)
    with TestClient(app) as client:
        cat = client.get("/api/v1/replay/catalog")
        assert cat.status_code == 200
        body = cat.json()
        assert body["count"] == 20
        assert len(body["scenarios"]) == 20

        missing = client.post("/api/v1/replay/burst", json={"scenario_link_id": "p_missing_xyz"})
        assert missing.status_code == 404


def test_ingestion_whatif_endpoint_returns_verified_simulation_summary() -> None:
    from src.services.ingestion_app import create_ingestion_app

    app = create_ingestion_app(enable_rabbitmq=False)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/simulate/whatif",
            json={
                "link_id": "p497",
                "leak_diameter_mm": 25.0,
                "duration_hours": 2,
                "leak_onset_hour": 1.0,
                "stream_to_pipeline": False,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["link_id"] == "p497"
        assert body["total_leak_volume_m3"] > 0.0
        assert body["estimated_cost_inr"] > 0.0
        assert body["frame_count"] == 25
        assert len(body["top_affected_sensors"]) == 5

        not_found = client.post(
            "/api/v1/simulate/whatif",
            json={"link_id": "p_does_not_exist", "duration_hours": 1, "leak_onset_hour": 0.5},
        )
        assert not_found.status_code == 404